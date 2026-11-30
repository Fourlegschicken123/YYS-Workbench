"""Device settings and nonblocking capture UI. Workers never access Tk."""
import base64
import json
import math
import os
import queue
import re
import threading
import tkinter as tk
from datetime import datetime
from tkinter import ttk, filedialog, messagebox
from core.adb import Adb
from core.store import data_path

DEFAULT = {'adb': r'D:\mumu\MuMuPlayer\nx_main\adb.exe',
           'targets': '实例 0 | 127.0.0.1:16384\n实例 1 | 127.0.0.1:16416'}

def parse_targets(text):
    result = []
    for line in text.splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split('|')]
        if len(parts) != 2 or not parts[0] or not re.fullmatch(r'127\.0\.0\.1:\d{1,5}', parts[1]):
            raise ValueError('每行格式：账号标签 | 127.0.0.1:端口（本版仅连接本机）')
        if not 1 <= int(parts[1].split(':')[1]) <= 65535:
            raise ValueError('端口必须在 1–65535 之间。')
        if any(p[0] == parts[0] or p[1] == parts[1] for p in result):
            raise ValueError('标签和连接地址不能重复。')
        result.append(tuple(parts))
    if not result:
        raise ValueError('请至少填写一个实例。')
    return result

class Devices(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.pack(fill='both', expand=True)
        self.path = data_path().parent / 'devices.json'
        self.events = queue.Queue()
        self.alive = True
        self.timer = None
        self.images = []
        config = dict(DEFAULT)
        load_error = None
        if self.path.exists():
            try:
                config = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(config.get('adb'), str) or not isinstance(config.get('targets'), str):
                    raise ValueError('配置格式不正确')
            except Exception as exc:
                config = dict(DEFAULT)
                load_error = str(exc)
        ttk.Label(self, text='设备管理', style='Title.TLabel').pack(anchor='w', pady=(0, 10))
        ttk.Label(self, text='连接本机 MuMu · 获取截图预览').pack(anchor='w')
        row = ttk.Frame(self)
        row.pack(fill='x', pady=10)
        self.adb = tk.StringVar(value=config['adb'])
        ttk.Entry(row, textvariable=self.adb).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='选择 ADB', command=self.browse).pack(side='left')
        ttk.Label(self, text='每行一个实例：账号标签 | 连接地址（可修改标签或增加第三行）').pack(anchor='w')
        self.targets = tk.Text(self, height=4, font=('Microsoft YaHei', 11), wrap='none')
        self.targets.pack(fill='x', pady=8)
        self.targets.insert('1.0', config['targets'])
        bar = ttk.Frame(self)
        bar.pack(fill='x')
        self.buttons = []
        for title, command in [('保存配置', self.save), ('连接全部', lambda: self.start('connect')), ('获取全部截图', lambda: self.start('capture'))]:
            button = ttk.Button(bar, text=title, command=command)
            button.pack(side='left', padx=(0, 8))
            self.buttons.append(button)
        self.status = tk.StringVar(value='尚未验证连接；请点击“连接全部”。')
        ttk.Label(self, textvariable=self.status, wraplength=600).pack(anchor='w', pady=12)
        self.log = tk.Text(self, height=10, state='disabled', wrap='word', font=('Microsoft YaHei', 10))
        self.log.pack(fill='both', expand=True)
        ttk.Label(self, text='截图仅用于预览，不会自动点击游戏；截图预览窗口关闭后不会自动保存。', wraplength=600).pack(anchor='w', pady=10)
        self.bind('<Destroy>', self.on_destroy)
        self.timer = self.after(100, self.poll)
        if load_error:
            self.status.set('原配置读取失败；已显示默认值。保存前请检查。' + load_error)

    def browse(self):
        path = filedialog.askopenfilename(filetypes=[('ADB 程序', '*.exe'), ('所有文件', '*')])
        if path:
            self.adb.set(path)

    def snapshot(self):
        text = self.targets.get('1.0', 'end-1c')
        return self.adb.get(), text, parse_targets(text)

    def save(self):
        try:
            exe, text, _ = self.snapshot()
            Adb(exe)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix('.tmp')
            temp.write_text(json.dumps({'adb': exe, 'targets': text}, ensure_ascii=False, indent=2), encoding='utf-8')
            os.replace(temp, self.path)
            self.status.set('配置已保存。')
        except Exception as exc:
            messagebox.showerror('无法保存', str(exc), parent=self)

    def start(self, operation):
        try:
            exe, _, targets = self.snapshot()
            client = Adb(exe)
        except Exception as exc:
            messagebox.showerror('配置错误', str(exc), parent=self)
            return
        for button in self.buttons:
            button.config(state='disabled')
        self.status.set('正在处理；每个实例最多等待 20 秒/条命令。')
        def worker():
            for label, serial in targets:
                if not self.alive:
                    break
                try:
                    result = client.connect(serial) if operation == 'connect' else client.capture(serial)
                    self.events.put(('result', label, serial, result))
                except Exception as exc:
                    self.events.put(('error', label, serial, str(exc)))
            self.events.put(('done', '', '', ''))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        if not self.alive:
            return
        while True:
            try:
                kind, label, serial, result = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'done':
                for button in self.buttons:
                    button.config(state='normal')
                self.status.set('本次操作结束；各实例结果见下方记录。')
                continue
            if isinstance(result, bytes):
                try:
                    self.preview(label, serial, result)
                    result = '截图成功（预览窗口已打开）'
                except Exception as exc:
                    result = '截图显示失败：' + str(exc)
            self.log.config(state='normal')
            self.log.insert('end', f'{datetime.now():%H:%M:%S}  {label} [{serial}]：{result}\n')
            self.log.see('end')
            self.log.config(state='disabled')
        self.timer = self.after(100, self.poll)

    def preview(self, label, serial, data):
        win = tk.Toplevel(self)
        win.title(f'{label} — {serial} — {datetime.now():%H:%M:%S}')
        original = tk.PhotoImage(master=win, data=base64.b64encode(data), format='png')
        scale = max(1, math.ceil(original.width() / 900), math.ceil(original.height() / 600))
        photo = original.subsample(scale)
        widget = ttk.Label(win, image=photo)
        widget.image = photo
        widget.pack()
        ttk.Label(win, text=f'原图：{original.width()} × {original.height()}；这是单次截图。').pack()
        def save_image():
            path = filedialog.asksaveasfilename(parent=win, defaultextension='.png', filetypes=[('PNG 图片', '*.png')])
            if path:
                try:
                    with open(path, 'wb') as stream:
                        stream.write(data)
                except OSError as exc:
                    messagebox.showerror('保存失败', str(exc), parent=win)
        ttk.Button(win, text='保存原始截图', command=save_image).pack(pady=8)

    def on_destroy(self, event):
        if event.widget is self:
            self.alive = False
            if self.timer:
                self.after_cancel(self.timer)
