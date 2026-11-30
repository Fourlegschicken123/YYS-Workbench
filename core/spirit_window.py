"""Native-window transport for the existing Contract Spirit controller.

Only explicitly supported gestures are translated; no ADB command is executed.
Foreground operations share one lock, background operations one lock per window.
"""
from io import BytesIO
from statistics import median
import threading
import time
import numpy as np
from core import window_backend as wb

_FOREGROUND = threading.RLock()


def window_id(target):
    return f"window:{target['pid']}:{target['hwnd']}"


class WindowTransport:
    def __init__(self, targets, mode, cancel, report, intercept=True):
        if mode not in ('前台', '后台'):
            raise ValueError('未知专版运行模式')
        self.targets = {window_id(t): dict(t) for t in targets}
        self.mode, self.cancel, self.report = mode, cancel, report
        self.intercept = intercept
        self.parallel_capture = mode == '后台'
        self.locks = {s: threading.RLock() for s in self.targets}
        self.sizes = {}

    def check(self):
        if self.cancel.is_set():
            from core.spirit_farm import Stopped
            raise Stopped('专版任务已停止')

    def lock(self, serial):
        if serial not in self.targets:
            raise ValueError('窗口不在本次选择范围内，请刷新窗口列表')
        return _FOREGROUND if self.mode == '前台' else self.locks[serial]

    def connect(self, serial):
        with self.lock(serial), wb.physical_pixels():
            self.check()
            wb.geometry(self.targets[serial])

    def image(self, serial):
        with self.lock(serial):
            self.check()
            target = self.targets[serial]
            if self.intercept:
                im = wb.capture(target, self.mode+'截图', cancelled=self.cancel, report=self.report)
            else:
                im = wb.capture_raw(target, self.mode+'截图')
            self.check()
            self.sizes[serial] = im.size
            return im.convert('RGB')

    def capture(self, serial):
        stream = BytesIO()
        self.image(serial).save(stream, format='PNG')
        return stream.getvalue()

    def capture_bgr(self, serial):
        return np.asarray(self.image(serial))[:, :, ::-1].copy()

    def run(self, args):
        if len(args) < 6 or args[0] != '-s' or args[2:4] != ['shell','input']:
            raise ValueError('不支持的专版操作')
        serial, action = args[1], args[4]
        with self.lock(serial):
            self.check()
            target = self.targets[serial]
            if serial not in self.sizes:
                raise RuntimeError('点击前必须先取得该窗口截图')
            size = self.sizes[serial]
            if action == 'tap' and len(args) == 7:
                wb.click(target, tuple(map(int,args[5:])), size, self.mode+'点击', self.cancel)
            elif action == 'swipe' and len(args) == 10:
                coords = list(map(int,args[5:]))
                drag(target, size, self.mode, self.cancel, tuple(coords[:2]), tuple(coords[2:4]), coords[4])
            else:
                raise ValueError('不支持的专版输入指令：'+action)
            self.check()
        return b''

    def close_buy(self, serial):
        # This is called only after FarmRunner confirmed the purchase dialog.
        # Close via the empty area outside its card; the runner then verifies shop.
        w,h = self.sizes[serial]
        return self.run(['-s',serial,'shell','input','tap',str(round(w*1500/1920)),str(round(h*1000/1080))])


def drag(target, size, mode, stop, start, end, duration):
    if not 50 <= duration <= 3000:
        raise ValueError('拖动时长异常')
    wb.validate_point(start,size); wb.validate_point(end,size)
    api,con,gui,_,_ = wb.apis()
    with wb.physical_pixels():
        if stop.is_set(): return
        if mode == '前台': wb.activate(target)
        gx,gy,w,h = wb.geometry(target)
        if (w,h) != tuple(size): raise RuntimeError('滚动前窗口尺寸改变，请重新开始')
        hwnd = target['hwnd']
        if mode == '后台':
            local = start
            for _ in range(16):
                child = gui.ChildWindowFromPointEx(hwnd,local,7)
                if not child or child == hwnd: break
                local = gui.ScreenToClient(child,gui.ClientToScreen(hwnd,local)); hwnd=child
            def send(message,point,buttons):
                x,y = gui.ScreenToClient(hwnd,(gx+point[0],gy+point[1]))
                gui.PostMessage(hwnd,message,buttons,((y&65535)<<16)|(x&65535))
        else:
            def send(message,point,buttons):
                api.SetCursorPos((gx+point[0],gy+point[1]))
                if message == con.WM_LBUTTONDOWN: api.mouse_event(con.MOUSEEVENTF_LEFTDOWN,0,0,0,0)
                if message == con.WM_LBUTTONUP: api.mouse_event(con.MOUSEEVENTF_LEFTUP,0,0,0,0)
        point=start
        def verify(point):
            if wb.geometry(target) != (gx,gy,w,h): raise RuntimeError('滚动时窗口位置或大小改变')
            if mode == '前台' and (gui.GetForegroundWindow()!=target['hwnd'] or gui.GetAncestor(gui.WindowFromPoint((gx+point[0],gy+point[1])),2)!=target['hwnd']):
                raise RuntimeError('好友列表被遮挡或游戏失去焦点')
        verify(start)
        if stop.is_set(): return
        send(con.WM_MOUSEMOVE,point,0); send(con.WM_LBUTTONDOWN,point,con.MK_LBUTTON)
        try:
            for step in range(1,13):
                if stop.wait(duration/12000): return
                point=tuple(round(a+(b-a)*step/12) for a,b in zip(start,end))
                verify(point); send(con.WM_MOUSEMOVE,point,con.MK_LBUTTON)
        finally:
            send(con.WM_LBUTTONUP,point,0)


def benchmark(client, roles, vision, cancel, report):
    for role,serial in roles:
        samples=[]; matches=[]
        for _ in range(5):
            client.check()
            begin=time.monotonic(); frame=client.capture_bgr(serial)
            samples.append((time.monotonic()-begin)*1000)
            import cv2
            begin=time.monotonic()
            vision.classify(cv2.resize(frame,(1920,1080)))
            matches.append((time.monotonic()-begin)*1000)
        report(f'{role} {client.mode}截图到识别图像：中位数 {median(samples):.0f}ms；最慢 {max(samples):.0f}ms')
        report(f'{role} 缩放及界面识别：中位数 {median(matches):.0f}ms；最慢 {max(matches):.0f}ms')
