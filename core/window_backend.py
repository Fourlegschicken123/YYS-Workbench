"""Windows client-area probe; independent of the ADB farming transport."""
import contextlib
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def apis():
    if sys.platform != 'win32':
        raise RuntimeError('专版窗口测试仅支持 Windows。')
    try:
        import win32api, win32con, win32gui, win32process, win32ui
    except ImportError as exc:
        raise RuntimeError('缺少窗口测试组件，请关闭工作台并运行 install.bat 后重试。') from exc
    return win32api, win32con, win32gui, win32process, win32ui


@contextlib.contextmanager
def physical_pixels():
    """Keep Tk's DPI policy unchanged; only this worker uses physical pixels."""
    if sys.platform != 'win32':
        raise RuntimeError('需要 Windows 10 或以上。')
    u = ctypes.WinDLL('user32', use_last_error=True)
    fn = u.SetThreadDpiAwarenessContext
    fn.argtypes = [ctypes.c_void_p]; fn.restype = ctypes.c_void_p
    old = fn(ctypes.c_void_p(-4))
    if not old:
        raise RuntimeError('无法设置截图线程 DPI，未继续操作。')
    try:
        yield
    finally:
        fn(old)


def list_windows():
    _, _, gui, proc, _ = apis()
    found = []
    def visit(hwnd, _):
        title = gui.GetWindowText(hwnd)
        process_id = proc.GetWindowThreadProcessId(hwnd)[1]
        if gui.IsWindowVisible(hwnd) and '阴阳师' in title and process_id != os.getpid():
            found.append({'hwnd': hwnd, 'pid': process_id, 'title': title})
    gui.EnumWindows(visit, None)
    return found


def geometry(target):
    _, _, gui, proc, _ = apis()
    hwnd = target['hwnd']
    if not gui.IsWindow(hwnd) or proc.GetWindowThreadProcessId(hwnd)[1] != target['pid']:
        raise RuntimeError('游戏窗口已关闭或重启，请刷新窗口列表。')
    if '阴阳师' not in gui.GetWindowText(hwnd):
        raise RuntimeError('窗口标题已改变，请重新选择窗口。')
    if gui.IsIconic(hwnd) or not gui.IsWindowVisible(hwnd):
        raise RuntimeError('请先还原游戏窗口，不要最小化。')
    _, _, w, h = gui.GetClientRect(hwnd)
    if not (100 <= w <= 8192 and 100 <= h <= 8192):
        raise RuntimeError('游戏画面尺寸异常。')
    x, y = gui.ClientToScreen(hwnd, (0, 0))
    return x, y, w, h


def activate(target):
    _, _, gui, _, _ = apis()
    geometry(target)
    try:
        gui.SetForegroundWindow(target['hwnd'])
    except Exception:
        pass
    time.sleep(.25)
    if gui.GetForegroundWindow() != target['hwnd']:
        raise RuntimeError('无法切到游戏前台。请在倒计时期间手动点击游戏标题栏后重试。')


def preview_point(x, y, preview_size, image_size):
    pw, ph = preview_size; w, h = image_size
    if min(pw, ph, w, h) <= 0 or not (0 <= x < pw and 0 <= y < ph):
        raise ValueError('请在预览图内选择位置。')
    return min(w-1, int(x*w/pw)), min(h-1, int(y*h/ph))


def validate_point(point, size):
    x, y = point; w, h = size
    if not (0 <= x < w and 0 <= y < h and x <= 32767 and y <= 32767):
        raise ValueError('点击位置超出游戏画面。')


def _gdi_apis():
    """Explicit pointer-sized signatures; no PyCDC ownership wrappers."""
    user = ctypes.WinDLL('user32', use_last_error=True)
    gdi = ctypes.WinDLL('gdi32', use_last_error=True)
    ptr, integer, uint = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint
    signatures = (
        (user, 'GetDC', [ptr], ptr),
        (user, 'ReleaseDC', [ptr, ptr], integer),
        (user, 'PrintWindow', [ptr, ptr, uint], integer),
        (gdi, 'CreateCompatibleDC', [ptr], ptr),
        (gdi, 'CreateCompatibleBitmap', [ptr, integer, integer], ptr),
        (gdi, 'SelectObject', [ptr, ptr], ptr),
        (gdi, 'PatBlt', [ptr, integer, integer, integer, integer, uint], integer),
        (gdi, 'GetDIBits', [ptr, ptr, uint, uint, ptr, ptr, uint], integer),
        (gdi, 'DeleteObject', [ptr], integer),
        (gdi, 'DeleteDC', [ptr], integer),
    )
    for library, name, args, result in signatures:
        function = getattr(library, name)
        function.argtypes, function.restype = args, result
    return user, gdi


class _BitmapHeader(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('width', ctypes.c_int32),
                ('height', ctypes.c_int32), ('planes', ctypes.c_uint16),
                ('bits', ctypes.c_uint16), ('compression', ctypes.c_uint32),
                ('image_size', ctypes.c_uint32), ('xppm', ctypes.c_int32),
                ('yppm', ctypes.c_int32), ('used', ctypes.c_uint32),
                ('important', ctypes.c_uint32)]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [('header', _BitmapHeader), ('color', ctypes.c_uint32)]


def _print_capture(target, output):
    from PIL import Image
    user, gdi = _gdi_apis()
    with physical_pixels():
        before = geometry(target); w, h = before[2:]
        dc = user.GetDC(target['hwnd'])
        if not dc:raise RuntimeError('无法获取窗口画布。')
        memory = bitmap = old = None
        selected = False
        try:
            memory = gdi.CreateCompatibleDC(dc)
            if not memory:raise RuntimeError('无法创建截图画布。')
            bitmap = gdi.CreateCompatibleBitmap(dc, w, h)
            if not bitmap:raise RuntimeError('无法创建截图位图。')
            old = gdi.SelectObject(memory, bitmap)
            if not old or old == ctypes.c_void_p(-1).value:
                raise RuntimeError('无法选入截图位图。')
            selected = True
            if not gdi.PatBlt(memory, 0, 0, w, h, 0x00000042):
                raise RuntimeError('无法初始化截图画布。')
            if not user.PrintWindow(target['hwnd'], memory, 3):
                raise RuntimeError('游戏未提供可用的后台截图。')
            # GetDIBits requires the bitmap to be deselected first.
            restored = gdi.SelectObject(memory, old)
            if not restored or restored == ctypes.c_void_p(-1).value:
                raise RuntimeError('无法还原截图画布。')
            selected = False
            info = _BitmapInfo()
            info.header.size = ctypes.sizeof(_BitmapHeader)
            info.header.width, info.header.height = w, -h  # top-down rows
            info.header.planes, info.header.bits = 1, 32
            info.header.image_size = w*h*4
            pixels = ctypes.create_string_buffer(w*h*4)
            if gdi.GetDIBits(dc, bitmap, 0, h, pixels, ctypes.byref(info), 0) != h:
                raise RuntimeError('读取后台截图像素失败。')
            image = Image.frombytes('RGB', (w, h), pixels.raw, 'raw', 'BGRX', 0, 1)
            if geometry(target) != before:raise RuntimeError('截图时窗口位置或大小改变，请重试。')
            image.save(output)
        finally:
            # Try every cleanup operation, without replacing the capture error.
            actions = []
            if selected:actions.append((gdi.SelectObject, (memory, old)))
            if memory:actions.append((gdi.DeleteDC, (memory,)))
            if bitmap:actions.append((gdi.DeleteObject, (bitmap,)))
            actions.append((user.ReleaseDC, (target['hwnd'], dc)))
            for function, args in actions:
                try:function(*args)
                except Exception as exc:
                    print('截图资源释放警告：'+str(exc), file=sys.stderr)


def normalize_background_frame(image):
    """Compatibility for the confirmed 250% PrintWindow padded-frame case.

    Output stays in physical client pixels, as required by preview/click.
    This is image resampling, not recovery of native-resolution detail.
    Only accept a dense top-left rectangle with exact black padding and
    the measured 2.5 ratio; never stretch arbitrary dark game scenes.
    """
    from PIL import Image, ImageChops
    image = image.convert('RGB')
    box = image.getbbox()
    w, h = image.size
    if box is None:
        raise RuntimeError('后台截图为全黑，请保持游戏窗口非最小化后重试。')
    if box == (0, 0, w, h):
        return image
    left, top, right, bottom = box
    if left != 0 or top != 0 or right < 320 or bottom < 180:
        return image
    # One source pixel of tolerance for window sizes rounded by Windows.
    if abs(right-w/2.5) > 1 or abs(bottom-h/2.5) > 1:
        return image
    crop = image.crop(box)
    red, green, blue = crop.split()
    mask = ImageChops.lighter(ImageChops.lighter(red, green), blue).point(lambda v: 255 if v else 0)
    bands = [mask, mask.crop((0,0,right,2)), mask.crop((0,bottom-2,right,bottom)),
             mask.crop((0,0,2,bottom)), mask.crop((right-2,0,right,bottom))]
    if any(band.histogram()[255] < band.width*band.height*.85 for band in bands):
        return image
    result = crop.resize((w,h), Image.Resampling.LANCZOS)
    result.info['yys_capture_correction'] = f'250% padding correction: {right}x{bottom} -> {w}x{h}'
    return result


def capture_raw(target, method):
    from PIL import Image, ImageGrab
    apis()
    if method == '后台截图':
        # PrintWindow is synchronous. Isolate it so a hung game cannot hang the UI.
        with tempfile.TemporaryDirectory(prefix='yys-window-') as folder:
            output = str(Path(folder)/'frame.png')
            cmd = [sys.executable, '-m', 'core.window_backend', str(target['hwnd']), str(target['pid']), output]
            try:
                result = subprocess.run(cmd, cwd=Path(__file__).resolve().parent.parent,
                    capture_output=True, timeout=6, creationflags=0x08000000)
            except subprocess.TimeoutExpired:
                raise RuntimeError('后台截图超过6秒，已终止截图进程。请尝试前台截图。') from None
            if result.returncode:
                raise RuntimeError('后台截图失败：'+result.stderr.decode('utf8', errors='replace')[-1000:])
            with Image.open(output) as im:
                return normalize_background_frame(im)
    if method != '前台截图':raise ValueError('未知截图方式')
    with physical_pixels():
        activate(target)
        _, _, gui, _, _ = apis()
        x, y, w, h = geometry(target)
        # Reject visible overlays at a grid of points, including window edges.
        for dx in (1, w//2, w-2):
            for dy in (1, h//2, h-2):
                if gui.GetAncestor(gui.WindowFromPoint((x+dx, y+dy)), 2) != target['hwnd']:
                    raise RuntimeError('游戏画面被遮挡或超出屏幕，请完整显示后重试。')
        image = ImageGrab.grab(bbox=(x, y, x+w, y+h), all_screens=True)
        if geometry(target) != (x,y,w,h):raise RuntimeError('截图期间窗口改变，请重试。')
        return image


def capture(target, method, cancelled=None, report=None, intercept_click_method=None):
    """All native-window modules share cooperation-invitation rejection."""
    import threading
    from core.window_guard import clean_capture
    token = cancelled if cancelled is not None else threading.Event()
    return clean_capture(target, method, capture_raw, click, token, report,
                         click_method=intercept_click_method)


def click(target, point, expected_size, method, cancelled):
    api, con, gui, _, _ = apis()
    with physical_pixels():
        if cancelled.is_set():return False
        if method == '前台点击':activate(target)
        gx, gy, w, h = geometry(target)
        if (w,h) != tuple(expected_size):raise RuntimeError('窗口大小已改变，请重新截图选点。')
        validate_point(point, (w,h)); x,y = point
        if cancelled.is_set():return False
        if method == '前台点击':
            if gui.GetForegroundWindow()!=target['hwnd'] or gui.GetAncestor(gui.WindowFromPoint((gx+x,gy+y)),2)!=target['hwnd']:
                raise RuntimeError('目标位置被其他窗口遮挡，未点击。')
            api.SetCursorPos((gx+x,gy+y))
            if cancelled.is_set():return False
            api.mouse_event(con.MOUSEEVENTF_LEFTDOWN,0,0,0,0)
            try:time.sleep(.05)
            finally:api.mouse_event(con.MOUSEEVENTF_LEFTUP,0,0,0,0)
        elif method == '后台点击':
            # Route to the render child, if present. Never force a foreground fallback.
            hwnd = target['hwnd']; local = (x,y)
            for _ in range(16):
                child = gui.ChildWindowFromPointEx(hwnd,local,7)
                if not child or child==hwnd:break
                local = gui.ScreenToClient(child, gui.ClientToScreen(hwnd,local)); hwnd=child
            packed=(local[1]&0xffff)<<16 | (local[0]&0xffff)
            gui.PostMessage(hwnd,con.WM_MOUSEMOVE,0,packed)
            gui.PostMessage(hwnd,con.WM_LBUTTONDOWN,con.MK_LBUTTON,packed)
            # Always release a sent down message, even if Cancel arrives now.
            gui.PostMessage(hwnd,con.WM_LBUTTONUP,0,packed)
        else:raise ValueError('未知点击方式')
        return True


if __name__ == '__main__':
    try:
        _print_capture({'hwnd':int(sys.argv[1]),'pid':int(sys.argv[2])}, sys.argv[3])
    except Exception as exc:
        sys.stderr.buffer.write(str(exc).encode('utf8'));sys.exit(1)
