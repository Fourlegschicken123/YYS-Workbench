"""User data is independent of application files; schema changes are versioned."""
import os
import sqlite3
from pathlib import Path
from uuid import uuid4

DEFAULTS = [('spirit', '契灵'),
            ('boss', '超鬼王'), ('souls', '御魂副本'), ('awakening', '觉醒副本'), ('hero', '英杰')]

def data_path():
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home())
    return base / 'YYSWorkbench' / 'data.sqlite3'

class Store:
    def __init__(self, path=None):
        self.path = Path(path) if path else data_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        version = self.db.execute('PRAGMA user_version').fetchone()[0]
        if version > 1:
            self.db.close()
            raise RuntimeError('数据来自更新版本，请使用新版程序。')
        if version == 0:
            with self.db:
                self.db.execute('CREATE TABLE sections (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, notes TEXT NOT NULL DEFAULT "")')
                self.db.executemany('INSERT INTO sections(id,name) VALUES (?,?)', DEFAULTS)
                self.db.execute('PRAGMA user_version=1')

        # Add a built-in module to existing databases without changing notes.
        if not self.db.execute("SELECT 1 FROM sections WHERE id='awakening'").fetchone():
            name = '觉醒副本'
            suffix = 1
            while self.db.execute('SELECT 1 FROM sections WHERE name=?', (name,)).fetchone():
                name = '觉醒副本（专版%d）' % suffix
                suffix += 1
            with self.db:
                self.db.execute('INSERT INTO sections(id,name) VALUES (?,?)', ('awakening', name))

        # Register on existing databases, retaining custom sections and notes.
        if not self.db.execute("SELECT 1 FROM sections WHERE id='hero'").fetchone():
            name='英杰';suffix=1
            while self.db.execute('SELECT 1 FROM sections WHERE name=?',(name,)).fetchone():
                name=f'英杰（专版{suffix}）';suffix+=1
            with self.db:
                self.db.execute('INSERT INTO sections(id,name) VALUES (?,?)',('hero',name))

    def sections(self):
        return [dict(r) for r in self.db.execute('SELECT * FROM sections ORDER BY rowid')]

    def add(self, name):
        name = name.strip()
        if not name or len(name) > 24:
            raise ValueError('板块名称需要为 1–24 个字符。')
        key = 'custom_' + uuid4().hex
        try:
            with self.db:
                self.db.execute('INSERT INTO sections(id,name) VALUES (?,?)', (key, name))
        except sqlite3.IntegrityError:
            raise ValueError('这个板块名称已经存在。') from None
        return key

    def save_notes(self, key, notes):
        with self.db:
            self.db.execute('UPDATE sections SET notes=? WHERE id=?', (notes, key))

    def close(self):
        self.db.close()
