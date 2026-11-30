"""Run with Python 3.10+ and Tkinter: python main.py."""
import logging
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from core.store import Store, data_path
from core.plugins import ROOT as PLUGIN_ROOT, build_plugin
from core.devices import Devices

BG = '#f4f3ef'
INK = '#253b3c'

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('阴阳师 · 工作台')
        self.geometry('1080x720')
        self.minsize(820, 560)
        self.configure(bg=BG)
        self.store = Store()
        self.current = None
        self.notes = None
        self.section_ids = []
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG, foreground=INK, font=('Microsoft YaHei', 11))
        style.configure('Title.TLabel', font=('Microsoft YaHei', 26, 'bold'))
        style.configure('TButton', font=('Microsoft YaHei', 11), padding=10)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        side = tk.Frame(self, bg=INK, width=215, padx=18, pady=24)
        side.grid(row=0, column=0, sticky='nsew')
        tk.Label(side, text='阴阳师\n工作台', bg=INK, fg='white', font=('Microsoft YaHei', 23, 'bold'), justify='left').pack(anchor='w', pady=(0, 28))
        tk.Label(side, text='板块导航', bg=INK, fg='#bac9c2').pack(anchor='w', pady=(0, 8))
        self.nav = tk.Listbox(side, bg=INK, fg='white', selectbackground='#486461', selectforeground='white', borderwidth=0, highlightthickness=0, font=('Microsoft YaHei', 13), width=16, activestyle='none', exportselection=False)
        self.nav.pack(fill='both', expand=True)
        self.nav.bind('<<ListboxSelect>>', self.select)
        ttk.Button(side, text='设备管理', command=self.open_devices).pack(fill='x', pady=(10, 0))
        ttk.Button(side, text='专版窗口测试', command=self.open_window_probe).pack(fill='x', pady=(10, 0))
        ttk.Button(side, text='＋ 新建板块', command=self.add).pack(fill='x', pady=(20, 0))
        self.body = ttk.Frame(self, padding=32)
        self.body.grid(row=0, column=1, sticky='nsew')
        self.status = tk.StringVar(value='工作台就绪')
        ttk.Label(self, textvariable=self.status, padding=10).grid(row=1, column=0, columnspan=2, sticky='ew')
        self.refresh()
        self.open_section(self.section_ids[0])
        self.protocol('WM_DELETE_WINDOW', self.close)

    def open_devices(self):
        if not self.persist():
            return
        for child in self.body.winfo_children():
            child.destroy()
        self.current = None
        self.notes = None
        self.nav.selection_clear(0, 'end')
        Devices(self.body)
        self.status.set('设备管理 · 本机 ADB 连接与截图')

    def open_window_probe(self):
        if not self.persist():
            return
        for child in self.body.winfo_children():
            child.destroy()
        self.current = self.notes = None
        self.nav.selection_clear(0, 'end')
        from core.window_probe import WindowProbe
        WindowProbe(self.body)
        self.status.set('专版窗口测试 · 截图和点击验证')

    def refresh(self, selected=None):
        rows = [
            row for row in self.store.sections()
            if row['id'] not in ('scroll', 'events') or row['notes']
            or (PLUGIN_ROOT / row['id'] / 'view.py').is_file()
        ]
        self.section_ids = [r['id'] for r in rows]
        self.nav.delete(0, 'end')
        for row in rows:
            self.nav.insert('end', row['name'])
        index = self.section_ids.index(selected) if selected in self.section_ids else 0
        self.nav.selection_set(index)
        self.nav.see(index)

    def persist(self):
        if self.current and self.notes:
            try:
                self.store.save_notes(self.current, self.notes.get('1.0', 'end-1c'))
            except Exception as exc:
                logging.exception('Saving notes failed')
                messagebox.showerror('保存失败', str(exc))
                return False
        return True

    def select(self, _event=None):
        selected = self.nav.curselection()
        if selected:
            self.open_section(self.section_ids[selected[0]])

    def open_section(self, key):
        if not self.persist():
            self.refresh(self.current)
            return
        for child in self.body.winfo_children():
            child.destroy()
        self.current = key
        self.notes = None
        section = next(r for r in self.store.sections() if r['id'] == key)
        ttk.Label(self.body, text='YYS  /  MODULE', foreground='#7b827b').pack(anchor='w')
        ttk.Label(self.body, text=section['name'], style='Title.TLabel').pack(anchor='w', pady=(8, 12))
        panel = ttk.Frame(self.body)
        panel.pack(fill='both', expand=True)
        try:
            loaded = build_plugin(key, panel, {'section': dict(section), 'set_status': self.status.set})
            if not loaded:
                ttk.Label(panel, text='此板块可用于记录备注。', wraplength=550).pack(anchor='w')
        except Exception:
            logging.exception('Plugin failed: %s', key)
            for child in panel.winfo_children():
                child.destroy()
            ttk.Label(panel, text='板块加载失败，其他板块仍可使用。\n详细原因已记录到程序日志。').pack(anchor='w')
        ttk.Separator(self.body).pack(fill='x', pady=18)
        ttk.Label(self.body, text='开发备注（切换板块、关闭窗口时自动保存）').pack(anchor='w', pady=(0, 8))
        self.notes = tk.Text(self.body, height=5, wrap='word', font=('Microsoft YaHei', 11), relief='flat', padx=12, pady=12, undo=True)
        self.notes.pack(fill='x')
        self.notes.insert('1.0', section['notes'])
        ttk.Button(self.body, text='保存备注', command=self.save).pack(anchor='e', pady=(10, 0))
        self.status.set('当前板块：' + section['name'] + '  ·  ID：' + key)

    def save(self):
        if self.persist():
            self.status.set('备注已保存')

    def add(self):
        name = simpledialog.askstring('新建板块', '输入板块名称（最多 24 个字符）：', parent=self)
        if name is None:
            return
        try:
            key = self.store.add(name)
        except (ValueError, OSError) as exc:
            messagebox.showerror('无法创建', str(exc))
            return
        except Exception as exc:
            logging.exception('Creating section failed')
            messagebox.showerror('无法保存新板块', str(exc))
            return
        self.refresh(key)
        self.open_section(key)

    def close(self):
        if self.persist():
            self.store.close()
            self.destroy()

if __name__ == '__main__':
    folder = data_path().parent
    folder.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=folder / 'app.log', level=logging.INFO, encoding='utf-8')
    App().mainloop()
