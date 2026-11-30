"""v1 plugin contract: plugins/<section id>/view.py exports build(parent, context)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / 'plugins'

def build_plugin(key, parent, context):
    # Only canonical internal identifiers may become paths.
    if not key.replace('_', '').isalnum():
        raise ValueError('Invalid section id')
    path = ROOT / key / 'view.py'
    if not path.is_file():
        return False
    spec = importlib.util.spec_from_file_location('yys_plugin_' + key, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if getattr(module, 'API_VERSION', None) != 1:
        raise RuntimeError('板块接口版本不兼容，需要 API_VERSION = 1。')
    module.build(parent, context)
    return True
