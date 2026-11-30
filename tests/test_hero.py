import unittest, tempfile, threading
from pathlib import Path
from PIL import Image
from core.hero import Cycle, Recognizer, _run
from core.store import Store

class HeroTests(unittest.TestCase):
    def test_round_count_and_second_settlement_click(self):
        c=Cycle(2,0)
        self.assertEqual(c.step('challenge',1),'challenge')
        self.assertEqual(c.step('rewards',10),'continue')
        self.assertEqual(c.step('unknown',11),'wait')
        self.assertEqual(c.step('rewards',12),'continue')
        self.assertEqual(c.completed,0)
        self.assertEqual(c.step('challenge',14),'challenge')
        self.assertEqual(c.completed,1)
        self.assertEqual(c.step('rewards',20),'continue')
        self.assertEqual(c.step('challenge',22),'done')
        self.assertEqual(c.completed,2)
        self.assertEqual(c.step('challenge',23),'done')
    def test_bounded_retries(self):
        c=Cycle(1,0)
        for t in (1,7,13):self.assertEqual(c.step('challenge',t),'challenge')
        with self.assertRaises(RuntimeError):c.step('challenge',19)
        c=Cycle(1,0);c.step('challenge',1)
        for t in (10,12,14,16):self.assertEqual(c.step('rewards',t),'continue')
        with self.assertRaises(RuntimeError):c.step('rewards',18)
    def test_timeout_and_validation(self):
        for n in (0,-1,10000,True,1.5):
            with self.assertRaises(ValueError):Cycle(n,0)
        c=Cycle(1,0)
        with self.assertRaises(RuntimeError):c.step('unknown',21)
        c=Cycle(1,0);c.step('challenge',1)
        with self.assertRaises(RuntimeError):c.step('unknown',602)
    def test_black_and_partial_not_detected(self):
        r=Recognizer()
        self.assertEqual(r.classify(Image.new('RGB',(1024,578)))[0],'unknown')
        for key,t in r.templates.items():
            im=Image.new('L',(1024,578));im.paste(Image.fromarray(t.astype('uint8')),tuple(r.spec[key]['xy']))
            self.assertEqual(r.classify(im)[0],'unknown')
        with self.assertRaises(RuntimeError):r.classify(Image.new('RGB',(500,500)))
    def test_migration_preserves_custom_name(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db'
            s=Store(path);s.db.execute("DELETE FROM sections WHERE id='hero'");s.db.commit()
            k=s.add('英杰');s.save_notes(k,'keep');s.close()
            for _ in range(2):
                s=Store(path);rows=s.sections()
                self.assertEqual(sum(x['id']=='hero' for x in rows),1)
                self.assertEqual(next(x['notes'] for x in rows if x['id']==k),'keep');s.close()
    def test_foreground_background_and_stop(self):
        for mode in ('前台','后台'):
            states=iter(['challenge']*2+['unknown']*2+['rewards']*5+['challenge']*2)
            class R:
                def classify(self,im):return next(states),{}
            ticks=[0];calls=[];logs=[];stop=threading.Event()
            def wait(n):ticks[0]+=n;return False
            def click(*args):calls.append(args);return True
            _run({},mode,1,stop,logs.append,capture=lambda *a:Image.new('RGB',(1024,578)),click=click,recognizer=R(),clock=lambda:ticks[0],wait=wait)
            self.assertEqual(len(calls),3)
            self.assertTrue(all(c[3]==mode+'点击' for c in calls))
            self.assertIn('已完成 1/1 场',logs)
        stop=threading.Event();stop.set()
        _run({},'后台',1,stop,lambda x:None,capture=lambda *a:self.fail('capture after stop'),recognizer=object(),wait=lambda n:True)

if __name__=='__main__':unittest.main()
