import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core.adb import Adb
from core.devices import parse_targets

class AdbTests(unittest.TestCase):
    def test_targets(self):
        self.assertEqual(len(parse_targets('大号 | 127.0.0.1:16384\n小号 | 127.0.0.1:16416')), 2)
        for text in ['', 'x | 127.0.0.1:99999', 'x | remote:5555', 'x | 127.0.0.1:1\ny | 127.0.0.1:1']:
            with self.assertRaises(ValueError):
                parse_targets(text)

    def test_capture_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'adb.exe'
            path.touch()
            client = Adb(str(path))
            png = b'\x89PNG\r\n\x1a\nexample'
            with patch('core.adb.subprocess.run', return_value=subprocess.CompletedProcess([], 0, png, b'')) as run:
                self.assertEqual(client.capture('127.0.0.1:16384'), png)
                self.assertEqual(run.call_args.args[0][1:], ['-s', '127.0.0.1:16384', 'exec-out', 'screencap', '-p'])
            with patch('core.adb.subprocess.run', return_value=subprocess.CompletedProcess([], 0, b'bad', b'')):
                with self.assertRaises(RuntimeError):
                    client.capture('127.0.0.1:16416')
            with patch('core.adb.subprocess.run', side_effect=subprocess.TimeoutExpired('adb', 20)):
                with self.assertRaises(RuntimeError):
                    client.capture('127.0.0.1:16416')
            with patch('core.adb.subprocess.run', side_effect=[subprocess.CompletedProcess([], 0, b'connected', b''), subprocess.CompletedProcess([], 0, b'device\n', b'')]):
                self.assertEqual(client.connect('127.0.0.1:16384'), '连接成功')
