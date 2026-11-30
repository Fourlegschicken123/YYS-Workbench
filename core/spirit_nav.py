"""Bounded navigation: courtyard -> explore -> spirit; never starts a battle."""
import threading
import time

_registry_guard = threading.Lock()
_active = set()

def acquire(serial):
    with _registry_guard:
        if serial in _active:
            return False
        _active.add(serial)
        return True

def release(serial):
    with _registry_guard:
        _active.discard(serial)

def navigate(client, serial, recognizer, cancel, report, timeout=45, clock=time.monotonic):
    deadline = clock() + timeout
    previous = None
    stable = 0
    clicked = set()
    furthest = -1
    ranks = {'courtyard': 0, 'explore': 1, 'spirit': 2}
    while not cancel.is_set() and clock() < deadline:
        png = client.capture(serial)
        if cancel.is_set() or clock() >= deadline:
            break
        result = recognizer.classify(png)
        state = result['state']
        report('观察到：' + result['name'])
        stable = stable + 1 if state == previous else 1
        previous = state
        if state != 'unknown' and stable >= 2:
            if state == 'spirit':
                return '已确认到达契灵地图；导航结束。'
            rank = ranks[state]
            if rank < furthest:
                return '界面退回到前一阶段，已停止，请检查弹窗或手动操作。'
            furthest = rank
            if state not in clicked:
                if cancel.is_set() or clock() >= deadline:
                    break
                x, y = result['click']
                client.run(['-s', serial, 'shell', 'input', 'tap', str(x), str(y)])
                clicked.add(state)
                report(f'已点击入口 ({x}, {y})，等待界面变化。')
                previous, stable = None, 0
                if cancel.wait(1.5):
                    break
        if cancel.wait(.7):
            break
    return '已停止。' if cancel.is_set() else '导航超时，已停止。未重复点击，请检查界面后重试。'
