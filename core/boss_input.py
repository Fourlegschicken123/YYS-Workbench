"""Bounded friend-list drag, using the existing verified client coordinate path."""
from core import window_backend as wb

def drag_list(target,size,mode,stop):
    api,con,gui,_,_=wb.apis()
    with wb.physical_pixels():
        if stop.is_set(): return False
        if mode=='前台': wb.activate(target)
        gx,gy,w,h=wb.geometry(target)
        if (w,h)!=tuple(size): raise RuntimeError('好友列表滚动时窗口大小改变。')
        # Drag inside the empty central gutter, avoiding card selection/buttons.
        start=(round(w*.50),round(h*.67));end=(start[0],round(h*.37))
        hwnd=target['hwnd']
        if mode=='后台':
            local=start
            for _ in range(16):
                child=gui.ChildWindowFromPointEx(hwnd,local,7)
                if not child or child==hwnd: break
                local=gui.ScreenToClient(child,gui.ClientToScreen(hwnd,local));hwnd=child
            def send(message,p,buttons):
                x,y=gui.ScreenToClient(hwnd,(gx+p[0],gy+p[1]))
                gui.PostMessage(hwnd,message,buttons,((y&65535)<<16)|(x&65535))
        elif mode=='前台':
            if gui.GetForegroundWindow()!=target['hwnd'] or gui.GetAncestor(gui.WindowFromPoint((gx+start[0],gy+start[1])),2)!=target['hwnd']:
                raise RuntimeError('好友列表被其他窗口遮挡，未拖动。')
            def send(message,p,buttons):
                api.SetCursorPos((gx+p[0],gy+p[1]))
                if message==con.WM_LBUTTONDOWN:api.mouse_event(con.MOUSEEVENTF_LEFTDOWN,0,0,0,0)
                if message==con.WM_LBUTTONUP:api.mouse_event(con.MOUSEEVENTF_LEFTUP,0,0,0,0)
        else: raise ValueError('未知运行模式')
        if stop.is_set(): return False
        p=start;send(con.WM_MOUSEMOVE,p,0);send(con.WM_LBUTTONDOWN,p,con.MK_LBUTTON)
        try:
            for i in range(1,13):
                if stop.wait(.025): return False
                if wb.geometry(target)!=(gx,gy,w,h): raise RuntimeError('滚动时窗口移动，已停止。')
                if mode=='前台' and gui.GetForegroundWindow()!=target['hwnd']:
                    raise RuntimeError('滚动期间游戏失去焦点，已停止。')
                p=(start[0],round(start[1]+(end[1]-start[1])*i/12))
                send(con.WM_MOUSEMOVE,p,con.MK_LBUTTON)
        finally: send(con.WM_LBUTTONUP,p,0)
        return True
