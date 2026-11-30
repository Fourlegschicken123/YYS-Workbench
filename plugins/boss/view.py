"""Boss dual-window panel. UI operations stay on Tk thread."""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

API_VERSION = 1

class Panel:
    def __init__(self, parent):
        self.parent = parent
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.thread = None
        self.closed = False
        self.windows = []
        self.mode = tk.StringVar(value='后台')
        self.count = tk.StringVar(value='10')
        self.nickname = tk.StringVar()
        row = ttk.Frame(parent); row.pack(fill='x')
        ttk.Label(row,text='主账号').pack(side='left')
        self.window = ttk.Combobox(row,state='readonly',width=30)
        self.window.pack(side='left',fill='x',expand=True)
        self.refresh_button = ttk.Button(row,text='刷新窗口',command=self.refresh)
        self.refresh_button.pack(side='left')
        row = ttk.Frame(parent); row.pack(fill='x',pady=3)
        ttk.Label(row,text='副账号').pack(side='left')
        self.alt_window = ttk.Combobox(row,state='readonly',width=30)
        self.alt_window.pack(side='left',fill='x',expand=True)
        ttk.Label(row,text='主账号昵称').pack(side='left',padx=5)
        self.nickname_box = ttk.Entry(row,textvariable=self.nickname,width=18)
        self.nickname_box.pack(side='left')
        row = ttk.Frame(parent); row.pack(fill='x',pady=4)
        ttk.Label(row,text='运行模式').pack(side='left')
        self.mode_box = ttk.Combobox(row,textvariable=self.mode,values=['后台','前台'],state='readonly',width=6)
        self.mode_box.pack(side='left',padx=6)
        ttk.Label(row,text='鬼王数量').pack(side='left')
        self.count_box = ttk.Entry(row,textvariable=self.count,width=6)
        self.count_box.pack(side='left',padx=6)
        self.start_button = ttk.Button(row,text='开始',command=self.start)
        self.start_button.pack(side='left')
        self.stop_button = ttk.Button(row,text='停止',command=self.cancel,state='disabled')
        self.stop_button.pack(side='left')
        ttk.Label(parent,text='双方从无鬼王的活动页开始；主账号开启自动战斗。后台勿最小化，前台需允许切换窗口。',wraplength=640).pack(anchor='w')
        self.log = tk.Text(parent,height=5,wrap='word',state='disabled')
        self.log.pack(fill='both',expand=True,pady=4)
        parent.bind('<Destroy>',self.destroy,add='+')
        self.timer = parent.after(100,self.poll)
        self.refresh()

    def write(self,text):
        self.log.configure(state='normal')
        self.log.insert('end',time.strftime('%H:%M:%S ')+text+'\n')
        if int(self.log.index('end-1c').split('.')[0]) > 600: self.log.delete('1.0','100.0')
        self.log.see('end'); self.log.configure(state='disabled')

    def refresh(self):
        if self.thread and self.thread.is_alive(): return
        try:
            from core.window_backend import list_windows
            self.windows = list_windows()
            self.window['values'] = [f"{w['title']} · PID {w['pid']}" for w in self.windows]
            self.alt_window['values'] = self.window['values']
            if self.windows:
                self.window.current(0)
                self.alt_window.current(min(1,len(self.windows)-1))
            else: self.window.set(''); self.alt_window.set(''); self.write('未找到游戏窗口，请先打开专版。')
        except Exception as exc: self.write(str(exc))

    def busy(self,value):
        for widget in (self.refresh_button,self.start_button,self.count_box,self.nickname_box): widget.configure(state='disabled' if value else 'normal')
        for widget in (self.window,self.alt_window,self.mode_box): widget.configure(state='disabled' if value else 'readonly')
        self.stop_button.configure(state='normal' if value else 'disabled')

    def start(self):
        if self.thread and self.thread.is_alive(): return
        try:
            count = int(self.count.get())
            if not 1 <= count <= 9999: raise ValueError('鬼王数量需要为1–9999。')
            index = self.window.current()
            if index < 0 or index >= len(self.windows): raise ValueError('请先选择游戏窗口。')
            target = dict(self.windows[index]); mode = self.mode.get()
            alt_index = self.alt_window.current()
            if alt_index < 0 or alt_index >= len(self.windows): raise ValueError('请选择副账号窗口。')
            alt = dict(self.windows[alt_index])
            if alt['hwnd'] == target['hwnd']: raise ValueError('主副账号不能选择同一窗口。')
            nickname = self.nickname.get().strip()
            if not nickname: raise ValueError('请输入主账号完整昵称。')
        except ValueError as exc: messagebox.showerror('无法开始',str(exc),parent=self.parent); return
        self.stop.clear(); self.busy(True)
        def worker():
            try:
                from core.boss import run
                run(target,alt,mode,count,nickname,self.stop,lambda text:self.events.put(('log',text)))
            except Exception as exc: self.events.put(('log','任务已停止：'+str(exc)))
            finally: self.events.put(('done',''))
        self.thread = threading.Thread(target=worker,daemon=True)
        self.thread.start()

    def cancel(self):
        self.stop.set(); self.stop_button.configure(state='disabled')
        self.write('正在停止；当前截图返回后退出，不再发送新的点击。')

    def poll(self):
        if self.closed: return
        while True:
            try: kind,text = self.events.get_nowait()
            except queue.Empty: break
            if kind == 'log': self.write(text)
            else: self.busy(False)
        self.timer = self.parent.after(100,self.poll)

    def destroy(self,event):
        if event.widget is self.parent:
            self.closed = True; self.stop.set()
            try: self.parent.after_cancel(self.timer)
            except tk.TclError: pass

def build(parent,context):
    Panel(parent)
