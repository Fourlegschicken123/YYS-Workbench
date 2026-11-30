import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core.store import Store, DEFAULTS
from core.plugins import build_plugin

class FrameworkTests(unittest.TestCase):
    def test_persistence_and_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'data.sqlite3'
            s = Store(path)
            self.assertEqual(len(s.sections()), len(DEFAULTS))
            key = s.add('测试板块')
            s.save_notes(key, '下一步功能')
            s.close()
            s = Store(path)
            self.assertEqual(len(s.sections()), len(DEFAULTS)+1)
            self.assertEqual(s.sections()[-1]['notes'], '下一步功能')
            self.assertTrue(all(r['notes'] == '' for r in s.sections()[:-1]))
            for name in ('测试板块', '   ', 'a' * 25):
                with self.assertRaises(ValueError):
                    s.add(name)
            s.close()

    def test_plugin_contract(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch('core.plugins.ROOT', root):
                self.assertFalse(build_plugin('souls', None, {}))
                folder = root / 'souls'
                folder.mkdir()
                view = folder / 'view.py'
                view.write_text('API_VERSION = 1\ndef build(parent, context):\n    context["called"] = True\n')
                context = {}
                self.assertTrue(build_plugin('souls', None, context))
                self.assertTrue(context['called'])
                with self.assertRaises(ValueError):
                    build_plugin('../bad', None, {})
                (root / 'bad').mkdir()
                (root / 'bad' / 'view.py').write_text('API_VERSION = 2\n')
                with self.assertRaises(RuntimeError):
                    build_plugin('bad', None, {})

if __name__ == '__main__':
    unittest.main()
