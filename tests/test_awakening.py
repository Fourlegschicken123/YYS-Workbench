import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from core.awakening import Cycle, Recognizer, run, ASSETS
from core.store import Store

class CycleTests(unittest.TestCase):
    def test_optional_popup_and_count_once(self):
        c=Cycle(2,0)
        self.assertEqual(c.step('challenge',0),'challenge')
        self.assertEqual(c.step('challenge',1),'wait')
        self.assertEqual(c.step('unknown',2),'wait')
        self.assertEqual(c.step('popup',10),'continue')
        self.assertEqual(c.step('popup',10.1),'wait')
        self.assertEqual(c.step('rewards',11),'continue')
        self.assertEqual(c.step('rewards',13),'continue')
        self.assertEqual(c.completed,0)
        self.assertEqual(c.step('challenge',14),'challenge')
        self.assertEqual(c.completed,1)
        self.assertEqual(c.step('rewards',25),'continue')
        self.assertEqual(c.step('challenge',26),'done')
        self.assertEqual(c.step('challenge',27),'done')
        self.assertEqual(c.completed,2)

    def test_does_not_count_without_rewards(self):
        c=Cycle(2,0);c.step('challenge',0);c.step('unknown',2)
        c.step('challenge',6)
        self.assertEqual(c.completed,0)

    def test_lost_click_retries_are_bounded(self):
        c=Cycle(1,0)
        for t in (0,5,10):self.assertEqual(c.step('challenge',t),'challenge')
        with self.assertRaises(RuntimeError):c.step('challenge',15)

    def test_timeout_even_if_popup_remains(self):
        c=Cycle(1,0);c.step('challenge',0);c.step('popup',10)
        with self.assertRaises(RuntimeError):c.step('popup',181)

    def test_unknown_and_starting_at_rewards_no_click(self):
        c=Cycle(1,0)
        self.assertEqual(c.step('rewards',0),'wait')
        self.assertEqual(c.step('unknown',10),'wait')
        with self.assertRaises(RuntimeError):c.step('unknown',21)

    def test_invalid_count(self):
        for n in (0,-1,10000):
            with self.assertRaises(ValueError):Cycle(n,0)

class RunnerTests(unittest.TestCase):
    def simulate(self,mode):
        stop=threading.Event(); clicks=[];logs=[];now=[0]
        states=iter(['challenge','unknown','popup','rewards','challenge'])
        class FakeRecognizer:
            def classify(self,image):return next(states),{}
        def wait(sec):now[0]+=max(sec,2);return False
        def click(*args):clicks.append(args);return True
        captures=[]
        def capture(target,method):
            captures.append(method);return Image.new('RGB',(1660,935))
        run({'hwnd':1,'pid':2},mode,1,stop,logs.append,capture=capture,click=click,
            recognizer=FakeRecognizer(),clock=lambda:now[0],wait=wait)
        self.assertEqual(len(clicks),3)
        self.assertEqual(clicks[0][1],(1549,813))
        self.assertTrue(all(c[3]==mode+'点击' for c in clicks))
        self.assertTrue(all(c==mode+'截图' for c in captures))
        self.assertEqual(logs[-1],'目标场数已完成。')
    def test_foreground(self):self.simulate('前台')
    def test_background(self):self.simulate('后台')
    def test_stop_after_capture_prevents_click(self):
        stop=threading.Event()
        def capture(*args):stop.set();return Image.new('RGB',(1660,935))
        with patch('core.window_backend.click') as click:
            run({},'后台',1,stop,lambda s:None,capture=capture,recognizer=object(),wait=lambda s:False)
            click.assert_not_called()
    def test_popup_followup_weak_text_clicks_rewards(self):
        stop=threading.Event(); now=[0]; clicks=[]; logs=[]
        states=iter([('challenge',{}),('popup',{}),
                     ('unknown',{'rewards_bag':.95}),('unknown',{'rewards_bag':.95}),
                     ('challenge',{})])
        class Fake:
            def classify(self,image):return next(states)
        def wait(sec):now[0]+=2;return False
        def click(*args):clicks.append(args);return True
        run({},'后台',1,stop,logs.append,capture=lambda *a:Image.new('RGB',(1660,935)),
            click=click,recognizer=Fake(),clock=lambda:now[0],wait=wait)
        self.assertEqual(len(clicks),3)  # start, dismiss popup, dismiss rewards
        self.assertEqual(logs[-1],'目标场数已完成。')

    def test_popup_followup_requires_two_strong_frames(self):
        stop=threading.Event();now=[0];clicks=[]
        states=iter([('challenge',{}),('popup',{}),('unknown',{'rewards_bag':.95}),
                     ('unknown',{'rewards_bag':.3}),('unknown',{'rewards_bag':.95})])
        class Fake:
            def classify(self,image):
                try:return next(states)
                except StopIteration:stop.set();return 'unknown',{}
        def wait(sec):now[0]+=1;return False
        def click(*args):clicks.append(args);return True
        run({},'后台',1,stop,lambda s:None,capture=lambda *a:Image.new('RGB',(1660,935)),
            click=click,recognizer=Fake(),clock=lambda:now[0],wait=wait)
        self.assertEqual(len(clicks),2)

    def test_popup_direct_return_no_extra_click(self):
        stop=threading.Event();now=[0];clicks=[]
        states=iter([('challenge',{}),('popup',{}),('challenge',{})])
        class Fake:
            def classify(self,image):return next(states)
        def wait(sec):now[0]+=2;return False
        def click(*args):clicks.append(args);return True
        run({},'后台',1,stop,lambda s:None,capture=lambda *a:Image.new('RGB',(1660,935)),
            click=click,recognizer=Fake(),clock=lambda:now[0],wait=wait)
        self.assertEqual(len(clicks),2)

    def test_real_diagnostic_sequence_sends_two_settlement_clicks(self):
        r=Recognizer();challenge=Image.new('RGB',(1024,578))
        for key in ('challenge_title','challenge_button'):
            with Image.open(ASSETS/(key+'.png')) as anchor:
                challenge.paste(anchor,tuple(r.spec[key]['xy']))
        folder=Path(__file__).parent/'fixtures'/'awakening'
        with Image.open(folder/'194752.png') as p, Image.open(folder/'200233.png') as q:
            frames=iter([challenge,p.copy(),q.copy(),challenge])
        now=[0];clicks=[];logs=[]
        def wait(sec):now[0]+=2;return False
        def click(*args):clicks.append(args);return True
        run({},'后台',1,threading.Event(),logs.append,capture=lambda *a:next(frames),
            click=click,recognizer=r,clock=lambda:now[0],wait=wait)
        self.assertEqual(len(clicks),3)
        self.assertEqual(logs[-1],'目标场数已完成。')

    def test_single_worker_guard(self):
        from core.awakening import _RUN_LOCK
        with _RUN_LOCK:
            with self.assertRaises(RuntimeError):run({},'后台',1,threading.Event(),print)

class ImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.r=Recognizer()
    def test_black_unknown(self):
        self.assertEqual(self.r.classify(Image.new('RGB',(1660,935)))[0],'unknown')
    def test_bad_aspect(self):
        with self.assertRaises(RuntimeError):self.r.classify(Image.new('RGB',(500,500)))
    def test_anchors_combinations_and_resize(self):
        # Packaged assets provide portable regression tests without full screenshots.
        for state,keys in [('challenge',['challenge_title','challenge_button']),
                           ('popup',['popup_eye','popup_label']),
                           ('rewards',['rewards_bag','rewards_continue'])]:
            im=Image.new('RGB',(1024,578))
            for key in keys:
                with Image.open(ASSETS/(key+'.png')) as anchor:im.paste(anchor,tuple(self.r.spec[key]['xy']))
            for size in [(1024,578),(664,374),(1660,935)]:
                self.assertEqual(self.r.classify(im.resize(size))[0],state)
    def test_rewards_without_continue_prompt(self):
        im=Image.new('RGB',(1024,578))
        for key in ('rewards_bag','rewards_time'):
            with Image.open(ASSETS/(key+'.png')) as anchor:
                im.paste(anchor,tuple(self.r.spec[key]['xy']))
        for size in [(1024,578),(664,374),(1660,935)]:
            self.assertEqual(self.r.classify(im.resize(size))[0],'rewards')

    def test_bag_alone_not_rewards(self):
        im=Image.new('RGB',(1024,578))
        with Image.open(ASSETS/'rewards_bag.png') as anchor:
            im.paste(anchor,tuple(self.r.spec['rewards_bag']['xy']))
        self.assertEqual(self.r.classify(im)[0],'unknown')

    def test_popup_priority_with_time_fallback(self):
        im=Image.new('RGB',(1024,578))
        for key in ('rewards_bag','rewards_time','popup_eye','popup_label'):
            with Image.open(ASSETS/(key+'.png')) as anchor:
                im.paste(anchor,tuple(self.r.spec[key]['xy']))
        self.assertEqual(self.r.classify(im)[0],'popup')

    def test_actual_background_diagnostics(self):
        folder=Path(__file__).parent/'fixtures'/'awakening'
        for name,expected in [('194752','popup'),('200233','rewards')]:
            with Image.open(folder/(name+'.png')) as image:
                for size in [(1024,578),(664,374),(2622,1480)]:
                    self.assertEqual(self.r.classify(image.resize(size))[0],expected)

    def test_odd_pixel_offset(self):
        im=Image.new('RGB',(1024,578))
        for key in ('rewards_bag','rewards_time'):
            x,y=self.r.spec[key]['xy']
            with Image.open(ASSETS/(key+'.png')) as anchor:
                im.paste(anchor,(x+1,y+1))
        self.assertEqual(self.r.classify(im)[0],'rewards')

    def test_animated_eye_interior_ignored(self):
        import numpy as np
        im=Image.new('RGB',(1024,578))
        for key in ('popup_eye','popup_label'):
            with Image.open(ASSETS/(key+'.png')) as anchor:
                if key=='popup_eye':
                    pixels=np.array(anchor.convert('RGB'))
                    pixels[~self.r.masks[key]]=[255,0,255]
                    anchor=Image.fromarray(pixels)
                im.paste(anchor,tuple(self.r.spec[key]['xy']))
        self.assertEqual(self.r.classify(im)[0],'popup')

    def test_title_alone_not_challenge(self):
        im=Image.new('RGB',(1024,578))
        with Image.open(ASSETS/'challenge_title.png') as anchor:im.paste(anchor,tuple(self.r.spec['challenge_title']['xy']))
        self.assertEqual(self.r.classify(im)[0],'unknown')

class MigrationTests(unittest.TestCase):
    def test_existing_database_and_name_collision(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'data.db';s=Store(path)
            with s.db:s.db.execute("DELETE FROM sections WHERE id='awakening'")
            key=s.add('觉醒副本');s.save_notes(key,'保留备注');s.close()
            for _ in range(2):
                s=Store(path);rows=s.sections()
                self.assertEqual(sum(r['id']=='awakening' for r in rows),1)
                self.assertEqual(next(r for r in rows if r['id']==key)['notes'],'保留备注')
                s.close()
