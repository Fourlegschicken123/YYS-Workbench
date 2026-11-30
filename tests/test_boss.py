import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageEnhance
from core.boss import Runner,Stopped,can_challenge,recovery_minutes
from core.boss_vision import Vision,Observation,parse_fatigue

FIXTURES=Path(__file__).parent/'fixtures'/'boss'

class RuleTests(unittest.TestCase):
    def test_threshold_uses_current_value_not_sum(self):
        for f in (0,49,89,99): self.assertTrue(can_challenge(f))
        for f in (100,101,149,None,-1,'99',True): self.assertFalse(can_challenge(f))
        self.assertEqual(recovery_minutes(149),50)
        self.assertEqual(recovery_minutes(100),1)
    def test_fraction_can_exceed_one_hundred(self):
        self.assertEqual(parse_fatigue('149/100'),149)
        self.assertEqual(parse_fatigue(' 99 ／ 100 '),99)
        for s in ('0','99/10','18/100-10','O/100','/100',''):self.assertIsNone(parse_fatigue(s))

class VisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.v=Vision()
    def test_all_supplied_screen_states_at_background_resolution(self):
        cases={'window(5).png':'home','window(6).png':'home','window(7).png':'detail',
               'window(8).png':'victory','window(9).png':'home','window(10).png':'own_boss',
               'window(20261115-054247).png':'friends'}
        for name,state in cases.items():
            im=Image.open(FIXTURES/name).convert('RGB')
            for size in ((1024,578),(1660,935),(664,374)):
                with self.subTest(name=name,size=size):
                    small=im.resize(size,Image.Resampling.LANCZOS)
                    self.assertEqual(self.v.observe(small).state,state)
        self.assertTrue(self.v.observe(Image.open(FIXTURES/'window(6).png')).shared)
        self.assertFalse(self.v.observe(Image.open(FIXTURES/'window(5).png')).shared)
    def test_unknown_and_unrelated_awakening_cannot_be_boss(self):
        self.assertEqual(self.v.observe(Image.new('RGB',(1024,578))).state,'unknown')
        for p in (FIXTURES.parent).glob('*.png'):
            self.assertEqual(self.v.observe(Image.open(p)).state,'unknown')
    def test_fatigue_and_increment_ocr_on_supplied_images(self):
        for name,cost in [('window(5).png',30),('window(10).png',10)]:
            im=Image.open(FIXTURES/name)
            self.assertEqual(self.v.fatigue(im),0)
            self.assertEqual(self.v.cost(im),cost)
        self.assertEqual(self.v.fatigue(Image.open(FIXTURES/'window(8).png'),True),18)
        for name in ('window(5).png','window(9).png','window(10).png'):
            im=Image.open(FIXTURES/name).resize((664,374),Image.Resampling.LANCZOS).resize((1660,935),Image.Resampling.LANCZOS)
            self.assertEqual(self.v.fatigue(im),0)
    def test_nickname_exact_not_substring(self):
        im=Image.open(FIXTURES/'window(20261115-054247).png')
        self.assertIsNotNone(self.v.friend(im,'无敌包包大王')[0])
        self.assertIsNone(self.v.friend(im,'包包')[0])

class FlowTests(unittest.TestCase):
    def world(self,mode='后台',count=2,initial=99,survives=False):
        # A stateful game double, separate from the runner's state machine.
        state={'main':'home','alt':'home','shared':False,'fatigue':initial,'ticks':0,
               'summons':0,'fights':0,'invites':0,'selected':False,'victory':False}
        stop=threading.Event();now=[0];actions=[];logs=[]
        def capture(target,method):
            self.assertEqual(method,mode+'截图')
            role=target['role']
            if state[role]=='combat':
                state['ticks']+=1
                if state['ticks']>=2:state[role]='victory'
            im=Image.new('RGB',(1660,935));im.info['role']=role
            return im
        class FakeVision:
            def observe(v,im,read_numbers=False):
                role=im.info['role'];s=state[role]
                return Observation(s,shared=state['shared'] if role=='main' else False,
                    own_empty=(role=='main' or s=='home'),
                    fatigue=state['fatigue'] if read_numbers else None,cost=50)
            def fatigue(v,im,settlement=False):return state['fatigue']
            def friend(v,im,nickname):return ((.4,.3),('主账号',))
        def click(target,p,size,method,cancelled):
            self.assertEqual(method,mode+'点击')
            self.assertFalse(cancelled.is_set())
            role=target['role'];s=state[role];actions.append((role,s,p))
            if role=='alt' and s=='home':state['alt']='own_boss';state['summons']+=1
            elif role=='alt' and s=='own_boss':state['alt']='friends'
            elif role=='alt' and s=='friends':
                if not state['selected']:state['selected']=True
                else:
                    state['invites']+=1;state['shared']=True;state['alt']='own_boss';state['selected']=False
            elif role=='main' and s=='home':
                self.assertTrue(state['shared']);state['main']='detail'
            elif role=='main' and s=='detail':
                self.assertLess(state['fatigue'],100)
                state['main']='combat';state['ticks']=0;state['fights']+=1;state['fatigue']+=50
            elif role=='main' and s=='victory':
                state['main']='home'
                if not survives or state['fights']%2==0:state['shared']=False;state['alt']='home'
            else:self.fail('Unexpected click '+str((role,s)))
            return True
        def wait(sec):
            now[0]+=sec
            if sec==30:state['fatigue']=max(0,state['fatigue']-1)
            return False
        r=Runner({'hwnd':1,'role':'main'},{'hwnd':2,'role':'alt'},mode,count,'主账号',stop,logs.append,
            capture=capture,click=click,vision=FakeVision(),clock=lambda:now[0],wait=wait)
        return r,state,actions,logs
    def test_full_loop_both_modes_including_recovery_and_count(self):
        for mode in ('前台','后台'):
            r,s,actions,logs=self.world(mode)
            with patch.object(r,'save'):r.execute()
            self.assertEqual(r.completed,2);self.assertEqual(s['summons'],2)
            self.assertEqual(s['invites'],2);self.assertEqual(s['fights'],2)
            self.assertEqual(r.history[0]['home_fatigue'],149)
            self.assertTrue(any('等待期间不召唤' in t for t in logs))
    def test_surviving_boss_reuses_share_without_counting_twice(self):
        r,s,_,_=self.world(count=1,initial=0,survives=True)
        with patch.object(r,'save'):r.execute()
        self.assertEqual(r.completed,1);self.assertEqual(s['summons'],1)
        self.assertEqual(s['invites'],1);self.assertEqual(s['fights'],2)
    def test_existing_share_stops_before_summon(self):
        r,s,actions,_=self.world();s['shared']=True
        with self.assertRaisesRegex(RuntimeError,'已有好友鬼王'):r.execute()
        self.assertFalse(actions)
    def test_cancel_after_capture_never_clicks(self):
        r,s,actions,_=self.world()
        old=r.capture
        def cap(*args):
            im=old(*args);r.stop.set();return im
        r.capture=cap
        with self.assertRaises(Stopped):r.execute()
        self.assertFalse(actions)
    def test_missing_fatigue_times_out_without_summon(self):
        r,s,actions,_=self.world();s['fatigue']=None
        with self.assertRaisesRegex(RuntimeError,'疲劳数值识别失败'):r.execute()
        self.assertFalse(actions)
    def test_same_window_and_empty_name_rejected(self):
        with self.assertRaises(ValueError):Runner({'hwnd':1},{'hwnd':1},'后台',1,'x',threading.Event(),print)
        with self.assertRaises(ValueError):Runner({'hwnd':1},{'hwnd':2},'后台',1,' ',threading.Event(),print)

class InputTests(unittest.TestCase):
    def test_background_drag_cancel_always_releases_without_focus(self):
        import contextlib
        from unittest.mock import Mock
        from core.boss_input import drag_list
        from core import window_backend as b
        api,con,gui,proc,ui=[Mock() for _ in range(5)]
        con.WM_MOUSEMOVE=512;con.WM_LBUTTONDOWN=513;con.WM_LBUTTONUP=514;con.MK_LBUTTON=1
        gui.ChildWindowFromPointEx.return_value=1
        gui.ScreenToClient.side_effect=lambda hwnd,p:p
        token=Mock();token.is_set.return_value=False;token.wait.return_value=True
        with patch.object(b,'apis',return_value=(api,con,gui,proc,ui)),patch.object(b,'physical_pixels',contextlib.nullcontext),patch.object(b,'geometry',return_value=(0,0,1920,1080)):
            self.assertFalse(drag_list({'hwnd':1},(1920,1080),'后台',token))
        self.assertEqual(gui.PostMessage.call_args_list[-1].args[1],514)
        api.mouse_event.assert_not_called();gui.SetForegroundWindow.assert_not_called()

if __name__=='__main__':unittest.main()
