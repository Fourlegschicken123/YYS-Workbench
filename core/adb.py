"""Shared, UI-independent ADB capture service."""
import os
import subprocess

class Adb:
    def __init__(self, executable):
        self.executable = executable.strip().strip('"')
        if not os.path.isfile(self.executable):
            raise ValueError('找不到 ADB 文件，请重新选择 adb.exe。')

    def run(self, args):
        try:
            p = subprocess.run([self.executable, *args], capture_output=True,
                               timeout=20, creationflags=0x08000000 if os.name == 'nt' else 0)
        except subprocess.TimeoutExpired:
            raise RuntimeError('ADB 等待超过 20 秒，请确认模拟器仍在运行。') from None
        if p.returncode:
            raise RuntimeError(p.stderr.decode('utf-8', errors='replace').strip() or 'ADB 执行失败')
        return p.stdout

    def connect(self, serial):
        self.run(['connect', serial])
        state = self.run(['-s', serial, 'get-state']).decode().strip()
        if state != 'device':
            raise RuntimeError('设备未就绪：' + state)
        return '连接成功'

    def capture(self, serial):
        data = self.run(['-s', serial, 'exec-out', 'screencap', '-p'])
        if not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise RuntimeError('未收到 PNG 截图，请重新连接设备。')
        return data
