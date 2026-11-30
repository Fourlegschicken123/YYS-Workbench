"""Manual Windows transport probe; never starts a farming task."""
import json
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from . import window_backend as backend


class WindowProbe(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.pack(fill='both', expand=True)
        self.windows = []
        self.snapshot = self.point = self.photo = None
        self.busy = self.closed = False
        self.cancelled = threading.Event()
        self.events = queue.Queue()
        self.controls = []
        self.history = []
        self.after_id = None
        ttk.Label(self, text='专版窗口测试', style='Title.TLabel').pack(anchor='w')
        ttk.Label(self, text='先截图，再在预览中选点，最后发送一次测试点击。此页面不会启动刷取。', wraplength=660).pack(anchor='w', pady=6)
        row = ttk.Frame(self); row.pack(fill='x')
        self.selector = ttk.Combobox(row, state='readonly', width=45)
        self.selector.pack(side='left', fill='x', expand=True)
        self.selector.bind('<<ComboboxSelected>>', self.invalidate)
        self.controls.append(self.selector)
        self.button(row, '刷新窗口', self.refresh).pack(side='left')
        row = ttk.Frame(self); row.pack(fill='x', pady=5)
        self.capture_mode = ttk.Combobox(row, state='readonly', values=('前台截图', '后台截图'), width=10)
        self.capture_mode.set('前台截图'); self.capture_mode.pack(side='left')
        self.capture_mode.bind('<<ComboboxSelected>>', self.invalidate)
        self.controls.append(self.capture_mode)
        self.button(row, '截图预览', self.take_picture).pack(side='left')
        self.click_mode = ttk.Combobox(row, state='readonly', values=('前台点击', '后台点击'), width=10)
        self.click_mode.set('前台点击'); self.click_mode.pack(side='left')
        self.controls.append(self.click_mode)
        self.button(row, '点击选定位置一次', self.test_click).pack(side='left')
        ttk.Button(row, text='取消', command=self.cancel).pack(side='left')
        self.info = tk.StringVar(value='保持游戏窗口正常显示。前台测试倒计时期间可手动切到游戏。')
        ttk.Label(self, textvariable=self.info, wraplength=680).pack(anchor='w', pady=4)
        self.canvas = tk.Canvas(self, background='#202b2d', highlightthickness=0, height=240)
        self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<Button-1>', self.select_point)
        self.canvas.bind('<Configure>', lambda e: self.draw())
        row = ttk.Frame(self); row.pack(fill='x')
        self.button(row, '保存诊断截图与记录', self.save_diagnostic).pack(side='left')
        ttk.Label(row, text='请选邮件等可返回的按钮测试。').pack(side='left')
        self.log_widget = tk.Text(self, height=4, wrap='word', state='disabled')
        self.log_widget.pack(fill='x', pady=4)
        self.bind('<Destroy>', self.on_destroy)
        self.after_id = self.after(100, self.poll)
        self.refresh()

    def button(self, parent, label, command):
        button = ttk.Button(parent, text=label, command=command)
        self.controls.append(button)
        return button

    def log(self, message):
        line = time.strftime('%H:%M:%S ') + message
        self.history.append(line)
        self.log_widget.configure(state='normal')
        self.log_widget.insert('end', line+'\n'); self.log_widget.see('end')
        self.log_widget.configure(state='disabled')
        self.info.set(message)

    def set_busy(self, value):
        self.busy = value
        for widget in self.controls:
            widget.configure(state='disabled' if value else ('readonly' if isinstance(widget, ttk.Combobox) else 'normal'))

    def run(self, job, delay=0):
        if self.busy:return
        self.cancelled = threading.Event()
        token = self.cancelled
        self.set_busy(True)
        def worker():
            try:
                for remaining in range(delay, 0, -1):
                    self.events.put(('log', f'{remaining} 秒后执行；可切到游戏，点击取消可中止。'))
                    if token.wait(1):
                        self.events.put(('log', '已取消。')); return
                if not token.is_set():
                    result = job(token)
                    if not token.is_set():self.events.put(result)
                    else:self.events.put(('log', '已取消；已发出的点击无法撤回。'))
            except Exception as exc:
                self.events.put(('log', str(exc)))
            finally:
                self.events.put(('done', None))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        if self.closed:return
        while True:
            try:kind, value = self.events.get_nowait()
            except queue.Empty:break
            if kind == 'done':self.set_busy(False)
            elif kind == 'log':self.log(value)
            elif kind == 'windows':
                self.windows = value
                self.selector['values'] = [f"{w['title']}  PID {w['pid']}  HWND {w['hwnd']}" for w in value]
                if value:self.selector.current(0)
                else:self.selector.set('')
                self.log(f'找到 {len(value)} 个游戏窗口。' if value else '没有找到阴阳师窗口，请先启动专版游戏。')
            elif kind == 'picture':
                self.snapshot = value; self.point = None; self.draw()
                im = value['image']
                self.log(f"{value['method']}：{im.width}×{im.height}，耗时 {value['elapsed']:.2f}s。请检查是否为完整游戏画面，再选点。")
        self.after_id = self.after(100, self.poll)

    def invalidate(self, _event=None):
        self.snapshot = self.point = self.photo = None
        self.canvas.delete('all')

    def refresh(self):
        if self.busy:return
        self.invalidate()
        self.run(lambda token: ('windows', backend.list_windows()))

    def target(self):
        index = self.selector.current()
        if not 0 <= index < len(self.windows):raise ValueError('请先选择游戏窗口。')
        return dict(self.windows[index])

    def take_picture(self):
        try:target = self.target()
        except ValueError as exc:self.log(str(exc));return
        method = self.capture_mode.get()
        intercept_method = self.click_mode.get()
        self.invalidate()
        def job(token):
            start = time.monotonic()
            image = backend.capture(target, method, cancelled=token,
                report=lambda message: self.events.put(('log', message)),
                intercept_click_method=intercept_method)
            return 'picture', dict(image=image, target=target, method=method,
                elapsed=time.monotonic()-start, created=time.monotonic())
        self.run(job, 3)

    def draw(self):
        if not self.snapshot:return
        from PIL import Image, ImageTk
        image = self.snapshot['image']
        cw, ch = max(1,self.canvas.winfo_width()), max(1,self.canvas.winfo_height())
        ratio = min(cw/image.width, ch/image.height, 1)
        size = max(1,int(image.width*ratio)), max(1,int(image.height*ratio))
        self.offset = ((cw-size[0])//2, (ch-size[1])//2)
        self.preview_size = size
        self.photo = ImageTk.PhotoImage(image.resize(size, Image.Resampling.LANCZOS))
        self.canvas.delete('all')
        self.canvas.create_image(*self.offset, anchor='nw', image=self.photo)
        if self.point:
            x = self.offset[0]+(self.point[0]+.5)*size[0]/image.width
            y = self.offset[1]+(self.point[1]+.5)*size[1]/image.height
            self.canvas.create_line(x-8,y,x+8,y,fill='#ff483f',width=2)
            self.canvas.create_line(x,y-8,x,y+8,fill='#ff483f',width=2)

    def select_point(self, event):
        if self.busy or not self.snapshot:return
        try:self.point = backend.preview_point(event.x-self.offset[0], event.y-self.offset[1], self.preview_size, self.snapshot['image'].size)
        except ValueError:return
        self.draw();self.log(f'已选择游戏坐标 {self.point}，尚未点击游戏。')

    def test_click(self):
        if not self.snapshot or self.point is None:
            self.log('请先截图，并在预览图中选择位置。');return
        if time.monotonic()-self.snapshot['created'] > 60:
            self.log('预览已超过60秒，请重新截图选点。');return
        target, size = dict(self.snapshot['target']), self.snapshot['image'].size
        point, method = self.point, self.click_mode.get()
        # A snapshot authorizes just one test; another requires a fresh frame.
        self.point = None;self.draw()
        def job(token):
            sent = backend.click(target, point, size, method, token)
            return 'log', (f'已发送一次{method} {point}。请观察游戏是否响应；重新截图可核对结果。' if sent else '已取消，未发送点击。')
        self.run(job, 3)

    def cancel(self):
        self.cancelled.set()
        self.log('已请求取消。截图中的操作结束后会恢复按钮。' if self.busy else '当前没有待执行操作。')

    def save_diagnostic(self):
        if not self.snapshot:self.log('请先获取截图。');return
        try:
            root = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'YYSWorkbench' / 'window_diagnostics'
            folder = root / (time.strftime('%Y%m%d-%H%M%S') + '-' + str(time.time_ns()%1000000))
            folder.mkdir(parents=True)
            self.snapshot['image'].save(folder/'window.png')
            record = {k:v for k,v in self.snapshot.items() if k not in ('image','created')}
            record.update(size=self.snapshot['image'].size, point=self.point, click_method=self.click_mode.get(), logs=self.history)
            (folder/'diagnostic.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')
            self.log('诊断已保存：'+str(folder))
            messagebox.showinfo('诊断已保存', str(folder), parent=self)
        except Exception as exc:self.log('保存失败：'+str(exc))

    def on_destroy(self, event):
        if event.widget is not self:return
        self.closed = True;self.cancelled.set()
        if self.after_id:
            self.after_cancel(self.after_id);self.after_id=None
