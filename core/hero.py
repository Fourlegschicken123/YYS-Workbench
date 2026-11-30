"""Hero single-window farming, with local image recognition and bounded retries."""
from pathlib import Path
import time,json,threading
BASE=(1024,578)
ASSETS=Path(__file__).resolve().parent.parent/'plugins/hero/templates'
_RUN_LOCK=threading.Lock()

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
        if ok('challenge_title') and ok('challenge_button'): state = 'challenge'
        elif ok('rewards_bag') and ok('rewards_continue'): state = 'rewards'
        else: state = 'unknown'
        return state, scores


class Cycle:
    def __init__(self,count,now):
        if isinstance(count,bool) or not isinstance(count,int) or not 1<=count<=9999:
            raise ValueError('目标场数需要为1–9999。')
        self.target=count;self.completed=0;self.phase='ready';self.since=now
        self.last_action=-1e9;self.attempts=0

    def step(self,state,now):
        if self.phase=='done':return 'done'
        limit={'ready':20,'running':600,'settling':30}[self.phase]
        if now-self.since>limit:raise RuntimeError('等待画面超时，请检查体力、战斗或截图；已停止。')
        if state=='challenge':
            if self.phase=='settling':
                self.completed+=1;self.phase='ready';self.since=now;self.attempts=0
                if self.completed==self.target:
                    self.phase='done';return 'done'
            if self.phase=='ready':
                self.phase='running';self.since=now;self.last_action=now;self.attempts=1
                return 'challenge'
            if self.phase=='running' and now-self.last_action>=5:
                if self.attempts>=3:raise RuntimeError('挑战点击3次后未进入战斗，已停止。')
                self.attempts+=1;self.last_action=now;return 'challenge'
        elif state=='rewards' and self.phase in ('running','settling'):
            if self.phase=='running':
                self.phase='settling';self.since=now;self.attempts=0
            if self.attempts==0 or now-self.last_action>=1.5:
                if self.attempts>=4:raise RuntimeError('结算点击4次后仍未退出，已停止。')
                self.attempts+=1;self.last_action=now;return 'continue'
        return 'wait'


def _run(target,mode,count,stop,report,capture=None,click=None,recognizer=None,clock=time.monotonic,wait=None):
    from core import window_backend as wb
    if mode not in ('前台','后台'):raise ValueError('未知运行方式')
    cycle=Cycle(count,clock())
    capture=capture or (lambda t,m:wb.capture(t,m,cancelled=stop,report=report))
    click=click or wb.click;recognizer=recognizer or Recognizer();wait=wait or stop.wait
    frame=None;state='unknown';scores={};last=None;hits=0
    try:
        report('英杰 v1.0：请停在鬼兵演武挑战页，并开启自动战斗；3秒后开始。')
        if wait(3) or stop.is_set():return
        cycle.since=clock()
        while not stop.is_set():
            frame=capture(target,mode+'截图')
            if stop.is_set():break
            state,scores=recognizer.classify(frame)
            if stop.is_set():break
            hits=hits+1 if state==last else 1
            if state!=last:
                report('画面：'+{'challenge':'英杰挑战','rewards':'奖励结算','unknown':'战斗中/暂未识别'}[state])
            last=state
            before=cycle.completed
            action=cycle.step(state if hits>=2 else 'unknown',clock())
            if cycle.completed!=before:report(f'已完成 {cycle.completed}/{count} 场')
            if action=='done':report('目标场数已完成。');return
            if action in ('challenge','continue'):
                if stop.is_set():break
                rx,ry=(.925,.86) if action=='challenge' else ((.86,.93) if cycle.attempts%2 else (.37,.93))
                w,h=frame.size
                if not click(target,(round(w*rx),round(h*ry)),frame.size,mode+'点击',stop):return
                report('点击挑战' if action=='challenge' else f'点击空白处退出结算（{cycle.attempts}/4）')
                # Two new observations must follow every click.
                last=None;hits=0
            if wait(.6 if state!='unknown' else 1):break
    except Exception as exc:
        if frame is not None:
            try:
                from core.store import data_path
                folder=data_path().parent/'hero_diagnostics';folder.mkdir(parents=True,exist_ok=True)
                stamp=time.strftime('%Y%m%d-%H%M%S')
                frame.save(folder/(stamp+'.png'))
                (folder/(stamp+'.json')).write_text(json.dumps({'error':str(exc),'state':state,'scores':scores,'phase':cycle.phase,'completed':cycle.completed,'target':count,'mode':mode,'size':frame.size},ensure_ascii=False,indent=2),encoding='utf8')
                report('诊断已保存：'+str(folder))
            except Exception:pass
        raise
    finally:
        if stop.is_set():report('已停止。')


def run(*args,**kwargs):
    if not _RUN_LOCK.acquire(blocking=False):raise RuntimeError('上一次英杰任务正在退出，请稍后再开始。')
    try:return _run(*args,**kwargs)
    finally:_RUN_LOCK.release()
