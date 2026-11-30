"""Awakening recognition and single-window loop; no ADB or Tk dependencies."""
from pathlib import Path
import time
import json
import threading

_RUN_LOCK = threading.Lock()

BASE = (1024, 578)
ASSETS = Path(__file__).resolve().parent.parent / 'plugins' / 'awakening' / 'templates'

class Recognizer:
    def __init__(self):
        import numpy as np
        from PIL import Image
        self.np = np
        self.spec = json.loads((ASSETS / 'anchors.json').read_text(encoding='utf8'))
        self.templates = {}
        self.masks = {}
        for key in self.spec:
            with Image.open(ASSETS / (key + '.png')) as image:
                self.templates[key] = np.asarray(image.convert('L'), dtype=np.float32)
            h, w = self.templates[key].shape
            if self.spec[key].get('mask') == 'diamond_border':
                yy, xx = np.mgrid[:h, :w]
                # Exclude the animated eye inside the static golden diamond.
                self.masks[key] = (abs(xx-(w-1)/2)/(w/2) + abs(yy-(h-1)/2)/(h/2)) >= .72
            else:
                self.masks[key] = np.ones((h,w), dtype=bool)

    def match(self, frame, key):
        np = self.np
        template = self.templates[key]
        x, y = self.spec[key]['xy']; h, w = template.shape
        mask = self.masks[key]
        values = template[mask]
        centered = values - values.mean()
        norm = float(np.linalg.norm(centered))
        best = 0.0
        # Search every pixel: stride=2 misses odd shifts after DPI resizing.
        for dy in range(-5, 6):
            for dx in range(-5, 6):
                part = frame[y+dy:y+dy+h, x+dx:x+dx+w]
                if part.shape != template.shape: continue
                part = part[mask]
                c = part - part.mean()
                corr = float((c * centered).sum()) / max(1.0, float(np.linalg.norm(c)) * norm)
                error = float(np.abs(part-values).mean()) / 255
                score = corr * (1-error)
                best = max(best, score)
        return best

    def classify(self, image):
        from PIL import Image
        w,h = image.size
        if abs(w/h-BASE[0]/BASE[1]) > .04:
            raise RuntimeError('游戏窗口比例异常，请使用完整的横屏游戏画面。')
        frame = self.np.asarray(image.convert('L').resize(BASE, Image.Resampling.LANCZOS), dtype=self.np.float32)
        scores = {key: self.match(frame,key) for key in self.spec}
        ok = lambda k: scores[k] >= self.spec[k]['threshold']
        if ok('popup_eye') and ok('popup_label'): state = 'popup'
        elif ok('challenge_title') and ok('challenge_button'): state = 'challenge'
        # The continue prompt fades/blinks and may be missing in background frames.
        # Keep two independent anchors: loot bag + prompt OR clear-time label.
        elif ok('rewards_bag') and (ok('rewards_continue') or ok('rewards_time')): state = 'rewards'
        else: state = 'unknown'
        return state, scores

class Cycle:
    """Commit a run only after rewards were observed AND the boss page returns."""
    def __init__(self, count, now, timeout=180):
        if not 1 <= count <= 9999: raise ValueError('场数需要为1–9999。')
        self.target = count
        self.completed = 0
        self.phase = 'ready'
        self.since = now
        self.last_action = -1e9
        self.last_state = None
        self.retries = 0
        self.timeout = timeout

    def step(self, state, now):
        if self.phase == 'done': return 'done'
        if now-self.since > (20 if self.phase == 'ready' else self.timeout):
            raise RuntimeError('等待画面超时，已停止。请检查战斗、体力或截图识别。')
        changed = state != self.last_state
        self.last_state = state
        if state == 'challenge':
            if self.phase == 'settling':
                self.completed += 1
                self.phase = 'ready'; self.since = now; self.retries = 0
                if self.completed >= self.target:
                    self.phase = 'done'; return 'done'
            if self.phase == 'ready':
                self.phase = 'running'; self.since = now
                self.last_action = now; self.retries = 1
                return 'challenge'
            # Allow a lost start click, but never hammer the challenge button.
            if self.phase == 'running' and now-self.last_action >= 5:
                if self.retries >= 3:
                    raise RuntimeError('挑战后仍停留在副本界面，请检查体力、弹窗或点击是否生效。')
                self.retries += 1; self.last_action = now
                return 'challenge'
        elif state in ('popup', 'rewards') and self.phase != 'ready':
            self.phase = 'settling'
            if now-self.last_action >= (.5 if changed else 1.2):
                self.last_action = now
                return 'continue'
        return 'wait'


def _run(target, mode, count, stop, report, capture=None, click=None, recognizer=None,
        clock=time.monotonic, wait=None):
    from core import window_backend
    capture = capture or (lambda target, method: window_backend.capture(target, method, cancelled=stop, report=report))
    click = click or window_backend.click
    recognizer = recognizer or Recognizer()
    wait = wait or stop.wait
    if mode not in ('前台', '后台'): raise ValueError('未知运行模式')
    cycle = Cycle(count, clock())
    last_state = None
    frame = None
    popup_followup_until = 0.0
    followup_hits = 0
    followup_clicks = 0
    try:
        report('觉醒模块 v1.3：弹窗关闭后单独确认奖励结算。')
        report('请停在已选好层数的觉醒挑战页；3秒后开始。')
        if wait(3) or stop.is_set(): return
        cycle.since = clock()
        while not stop.is_set():
            frame = capture(target, mode+'截图')
            if stop.is_set(): break
            state, scores = recognizer.classify(frame)
            if stop.is_set(): break
            now = clock()
            # Only a successfully clicked popup authorizes this narrow fallback.
            # Two fresh frames must still show a strong loot-bag match. Never
            # blindly double-click: a new boss page bypasses this branch.
            if state == 'unknown' and cycle.phase == 'settling' and now <= popup_followup_until and followup_clicks < 2:
                followup_hits = followup_hits + 1 if scores.get('rewards_bag', 0) >= .88 else 0
                if followup_hits >= 2:
                    state = 'rewards'
                    report('弹窗已关闭，连续两帧确认福袋，继续退出结算。')
            else:
                followup_hits = 0
            if state == 'challenge':
                popup_followup_until = 0.0
                followup_clicks = 0
            if state != last_state:
                report('画面：'+{'challenge':'觉醒挑战','popup':'裂隙之眼弹窗','rewards':'奖励结算','unknown':'战斗中/暂未识别'}[state])
                last_state = state
            previous = cycle.completed
            action = cycle.step(state, clock())
            if cycle.completed != previous: report(f'已完成 {cycle.completed}/{count} 场')
            if action == 'done':
                report('目标场数已完成。'); return
            if action in ('challenge','continue'):
                # Blank lower-right area, away from loot, statistics and bag.
                rx,ry = (.933,.87) if action == 'challenge' else (.86,.92)
                w,h = frame.size
                if stop.is_set(): break
                if not click(target,(round(w*rx),round(h*ry)),frame.size,mode+'点击',stop): break
                if state == 'popup':
                    popup_followup_until = clock() + 12
                    followup_hits = 0
                    followup_clicks = 0
                    report('点击关闭弹窗；接下来等待奖励页，再点击空白处退出。')
                else:
                    if state == 'rewards' and popup_followup_until:
                        followup_clicks += 1
                        followup_hits = 0
                    report('点击挑战' if action == 'challenge' else '点击空白处退出奖励结算')
            if wait(.6 if state != 'unknown' else 1.0): break
    except Exception:
        if frame is not None:
            try:
                from core.store import data_path
                folder = data_path().parent / 'awakening_diagnostics'
                folder.mkdir(parents=True,exist_ok=True)
                stamp = time.strftime('%Y%m%d-%H%M%S')
                frame.save(folder / (stamp+'.png'))
                (folder/(stamp+'.json')).write_text(json.dumps({'state':last_state,'phase':cycle.phase,
                    'completed':cycle.completed,'mode':mode,'size':frame.size,
                    'scores':locals().get('scores',{}),'version':'1.3','module_path':str(Path(__file__).resolve())},ensure_ascii=False,indent=2),encoding='utf8')
                report('诊断已保存：'+str(folder))
            except Exception: pass
        raise
    finally:
        if stop.is_set(): report('已停止。')


def run(*args, **kwargs):
    # A closing panel can still be waiting for a capture subprocess to return.
    if not _RUN_LOCK.acquire(blocking=False):
        raise RuntimeError('上一次觉醒任务正在退出，请稍后再开始。')
    try:
        return _run(*args, **kwargs)
    finally:
        _RUN_LOCK.release()
