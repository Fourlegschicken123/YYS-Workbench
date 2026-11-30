from concurrent.futures import ThreadPoolExecutor
import threading,time,unittest
from unittest.mock import patch
from PIL import Image
from core.spirit_window import WindowTransport,window_id
from core.spirit_farm import Stopped

class TransportTests(unittest.TestCase):
 def setUp(self):
  self.targets=[dict(hwnd=10,pid=20,title='阴阳师'),dict(hwnd=11,pid=21,title='阴阳师')]
  self.stop=threading.Event();self.client=WindowTransport(self.targets,'后台',self.stop,lambda _:None);self.serial=window_id(self.targets[0])
 def test_frame_and_guard(self):
  with patch('core.spirit_window.wb.capture',return_value=Image.new('RGB',(1660,935),(10,20,30))) as cap:
   self.assertEqual(self.client.capture_bgr(self.serial)[0,0].tolist(),[30,20,10])
   self.assertEqual(self.client.sizes[self.serial],(1660,935))
   self.assertTrue(self.client.capture(self.serial).startswith(b'\x89PNG'))
   self.assertIs(cap.call_args.kwargs['cancelled'],self.stop)
 def test_readonly(self):
  self.client.intercept=False
  with patch('core.spirit_window.wb.capture_raw',return_value=Image.new('RGB',(1280,720))) as raw,patch('core.spirit_window.wb.capture') as guard:
   self.client.capture(self.serial);raw.assert_called_once();guard.assert_not_called()
 def test_click(self):
  self.client.sizes[self.serial]=(1660,935)
  with patch('core.spirit_window.wb.click') as click:
   self.client.run(['-s',self.serial,'shell','input','tap','1000','900'])
   self.assertEqual(click.call_args.args,(self.targets[0],(1000,900),(1660,935),'后台点击',self.stop))
 def test_swipe_and_unsupported(self):
  self.client.sizes[self.serial]=(1920,1080)
  with patch('core.spirit_window.drag') as gesture:
   self.client.run(['-s',self.serial,'shell','input','swipe','1260','730','1260','365','450'])
   self.assertEqual(gesture.call_args.args[-3:],((1260,730),(1260,365),450))
  with self.assertRaises(ValueError):self.client.run(['-s',self.serial,'shell','input','keyevent','4'])
 def test_stop_and_missing_capture(self):
  with patch('core.spirit_window.wb.click') as click:
   with self.assertRaises(RuntimeError):self.client.run(['-s',self.serial,'shell','input','tap','1','1'])
   self.stop.set()
   with self.assertRaises(Stopped):self.client.capture_bgr(self.serial)
   click.assert_not_called()
 def test_parallel_policy(self):
  for mode,expected in [('前台',1),('后台',2)]:
   client=WindowTransport(self.targets,mode,self.stop,lambda _:None);lock=threading.Lock();active=0;maximum=0
   def capture(*args,**kwargs):
    nonlocal active,maximum
    with lock:active+=1;maximum=max(maximum,active)
    time.sleep(.05)
    with lock:active-=1
    return Image.new('RGB',(1280,720))
   with patch('core.spirit_window.wb.capture',side_effect=capture):
    with ThreadPoolExecutor(2) as pool:list(pool.map(client.capture_bgr,list(client.targets)))
   self.assertEqual(maximum,expected)
 def test_buy_close(self):
  self.client.sizes[self.serial]=(960,540)
  with patch('core.spirit_window.wb.click') as click:
   self.client.close_buy(self.serial);self.assertEqual(click.call_args.args[1],(750,500))

class GestureTests(unittest.TestCase):
 def test_cancel_drag_releases(self):
  import contextlib
  from types import SimpleNamespace
  from core.spirit_window import drag
  class Stop:
   def is_set(self):return False
   def wait(self,_):return True
  messages=[]
  gui=SimpleNamespace(ChildWindowFromPointEx=lambda hwnd,point,flags:hwnd,ScreenToClient=lambda hwnd,point:point,PostMessage=lambda *args:messages.append(args))
  con=SimpleNamespace(WM_MOUSEMOVE=1,WM_LBUTTONDOWN=2,WM_LBUTTONUP=3,MK_LBUTTON=1)
  with patch('core.spirit_window.wb.apis',return_value=(None,con,gui,None,None)),patch('core.spirit_window.wb.physical_pixels',contextlib.nullcontext),patch('core.spirit_window.wb.geometry',return_value=(0,0,1920,1080)):
   drag(dict(hwnd=10,pid=20),(1920,1080),'后台',Stop(),(1260,730),(1260,365),450)
  self.assertEqual([m[1] for m in messages],[1,2,3])
