import threading
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
from core.window_guard import CooperationMatcher,clean_capture
from core import window_backend

FIXTURES=Path(__file__).parent/'fixtures'

class RecognitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.matcher=CooperationMatcher()
    def test_popup_at_normal_and_background_sizes(self):
        with Image.open(FIXTURES/'coop_invite.png') as src:
            for size in ((1024,578),(1660,935),(664,374)):
                with self.subTest(size=size):
                    im=src.resize(size,Image.Resampling.LANCZOS)
                    point=self.matcher.locate(im)
                    self.assertIsNotNone(point)
                    self.assertAlmostEqual(point[0]/size[0],697/1024,delta=.01)
                    self.assertAlmostEqual(point[1]/size[1],471.5/578,delta=.01)
    def test_each_anchor_is_required(self):
        for box in ((410,30,630,80),(735,450,800,490),(666,445,727,500)):
            im=Image.open(FIXTURES/'coop_invite.png').convert('RGB')
            ImageDraw.Draw(im).rectangle(box,fill='black')
            self.assertIsNone(self.matcher.locate(im))
    def test_other_game_screens_not_rejected(self):
        for path in FIXTURES.rglob('*.png'):
            if path.name=='coop_invite.png':continue
            with Image.open(path) as im:
                self.assertIsNone(self.matcher.locate(im),str(path))
    def test_odd_shift(self):
        im=Image.open(FIXTURES/'coop_invite.png').convert('RGB')
        shifted=Image.new('RGB',im.size);shifted.paste(im,(3,1))
        p=self.matcher.locate(shifted)
        self.assertIsNotNone(p);self.assertEqual(p[0],700)

class GuardTests(unittest.TestCase):
    def setUp(self):
        self.popup=Image.open(FIXTURES/'coop_invite.png').convert('RGB')
        self.clear=Image.new('RGB',(1024,578))
        self.target={'hwnd':1,'pid':2}
        self.token=Mock();self.token.is_set.return_value=False;self.token.wait.return_value=False
    def test_both_modes_return_only_fresh_clear_frame(self):
        for mode in ('前台','后台'):
            raw=Mock(side_effect=[self.popup,self.clear]);click=Mock(return_value=True);report=Mock()
            result=clean_capture(self.target,mode+'截图',raw,click,self.token,report)
            self.assertIs(result,self.clear);self.assertEqual(raw.call_count,2)
            self.assertEqual(click.call_args.args[3],mode+'点击')
            self.assertLess(click.call_args.args[1][0],730)  # reject cross, not accept
            self.assertGreater(click.call_args.args[1][1],450)
            report.assert_called_once()
    def test_no_popup_no_click_and_single_capture(self):
        raw=Mock(return_value=self.clear);click=Mock()
        self.assertIs(clean_capture(self.target,'后台截图',raw,click,self.token),self.clear)
        raw.assert_called_once();click.assert_not_called()
    def test_stop_after_capture_prevents_rejection(self):
        stop=threading.Event()
        def raw(*a):stop.set();return self.popup
        click=Mock();clean_capture(self.target,'后台截图',raw,click,stop)
        click.assert_not_called()
    def test_cancel_during_pause_no_recapture(self):
        self.token.wait.return_value=True
        raw=Mock(return_value=self.popup);click=Mock(return_value=True)
        clean_capture(self.target,'后台截图',raw,click,self.token)
        raw.assert_called_once();click.assert_called_once()
    def test_stuck_popup_is_bounded(self):
        raw=Mock(return_value=self.popup);click=Mock(return_value=True)
        with patch('core.window_guard.save_failure',return_value=''),self.assertRaisesRegex(RuntimeError,'3次'):
            clean_capture(self.target,'后台截图',raw,click,self.token)
        self.assertEqual(click.call_count,3);self.assertEqual(raw.call_count,4)
    def test_default_shared_backend_intercepts(self):
        with patch.object(window_backend,'capture_raw',side_effect=[self.popup,self.clear]),patch.object(window_backend,'click',return_value=True) as click:
            result=window_backend.capture(self.target,'后台截图',cancelled=self.token)
        self.assertIs(result,self.clear);click.assert_called_once()
    def test_two_accounts_keep_own_targets(self):
        for target in (self.target,{'hwnd':3,'pid':4}):
            raw=Mock(side_effect=[self.popup,self.clear]);click=Mock(return_value=True)
            clean_capture(target,'后台截图',raw,click,self.token)
            self.assertEqual(click.call_args.args[0],target)
    def test_probe_respects_selected_click_mode(self):
        raw=Mock(side_effect=[self.popup,self.clear]);click=Mock(return_value=True)
        clean_capture(self.target,'前台截图',raw,click,self.token,click_method='后台点击')
        self.assertEqual(click.call_args.args[3],'后台点击')

class ResumeTests(unittest.TestCase):
    def test_awakening_resumes_without_extra_challenge_or_count(self):
        from core.awakening import run
        popup=Image.open(FIXTURES/'coop_invite.png').convert('RGB')
        challenge=Image.new('RGB',(1024,578));challenge.info['state']='challenge'
        rewards=Image.new('RGB',(1024,578));rewards.info['state']='rewards'
        class Vision:
            def classify(self,image):return image.info['state'],{}
        token=Mock();token.is_set.return_value=False;token.wait.return_value=False
        now=[0];logs=[]
        def wait(sec):now[0]+=2;return False
        with patch.object(window_backend,'capture_raw',side_effect=[popup,challenge,popup,rewards,challenge]),patch.object(window_backend,'click',return_value=True) as click:
            run({'hwnd':1,'pid':2},'后台',1,token,logs.append,recognizer=Vision(),clock=lambda:now[0],wait=wait)
        points=[c.args[1] for c in click.call_args_list]
        self.assertEqual(len(points),4)
        self.assertAlmostEqual(points[0][0],697,delta=2)
        self.assertEqual(points[1],(955,503))
        self.assertAlmostEqual(points[2][0],697,delta=2)
        self.assertEqual(points[3],(881,532))
        self.assertIn('已完成 1/1 场',logs)
        self.assertEqual(logs[-1],'目标场数已完成。')

if __name__=='__main__':unittest.main()
