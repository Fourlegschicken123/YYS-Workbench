"""Shared special-edition interruption handling; never accepts invitations."""
from functools import lru_cache
from pathlib import Path
import json

BASE=(1024,578)
ASSETS=Path(__file__).with_name('window_guard_assets')

class CooperationMatcher:
    def __init__(self):
        import numpy as np
        from PIL import Image
        self.np=np
        self.spec=json.loads((ASSETS/'anchors.json').read_text())
        self.templates={}
        for key in self.spec:
            with Image.open(ASSETS/(key+'.png')) as im:
                values=np.asarray(im.convert('L'),dtype=np.float32)
            centered=values-values.mean()
            self.templates[key]=(values,centered,float(np.linalg.norm(centered)))

    def locate(self,image):
        from PIL import Image
        np=self.np;w,h=image.size
        if abs(w/h-BASE[0]/BASE[1])>.04: return None
        frame=np.asarray(image.convert('L').resize(BASE,Image.Resampling.LANCZOS),dtype=np.float32)
        offsets={}
        for key,spec in self.spec.items():
            values,centered,norm=self.templates[key];th,tw=values.shape;x,y=spec['xy']
            best=0.;offset=None
            for dy in range(-6,7):
                for dx in range(-6,7):
                    part=frame[y+dy:y+dy+th,x+dx:x+dx+tw]
                    if part.shape!=values.shape:continue
                    c=part-part.mean()
                    corr=float((c*centered).sum())/max(1.,float(np.linalg.norm(c))*norm)
                    score=corr*(1-float(np.abs(part-values).mean())/255)
                    if score>best:best=score;offset=(dx,dy)
            if best<spec['threshold']:return None
            offsets[key]=offset
        # All three anchors must describe the same overlay, not unrelated controls.
        if any(max(v[i] for v in offsets.values())-min(v[i] for v in offsets.values())>5 for i in (0,1)):
            return None
        dx,dy=offsets['reject_icon']
        return round((697+dx)*w/BASE[0]),round((471.5+dy)*h/BASE[1])

@lru_cache(maxsize=1)
def matcher():return CooperationMatcher()

def clean_capture(target,method,raw_capture,click,stop,report=None,click_method=None):
    """Return a fresh unobstructed frame, or stop after three failed dismissals.

    This runs inside the module worker, not an independent click thread. A
    rejection therefore cannot race with that worker's normal game action.
    """
    report=report or (lambda message:None)
    click_method=click_method or {'前台截图':'前台点击','后台截图':'后台点击'}[method]
    if click_method not in ('前台点击','后台点击'):raise ValueError('未知点击方式')
    if stop.is_set():raise InterruptedError('任务已停止，未截图或点击。')
    image=raw_capture(target,method)
    for attempt in range(4):
        if stop.is_set():return image
        point=matcher().locate(image)
        if point is None:return image
        if stop.is_set():return image
        if attempt==3:
            path=save_failure(image,target,method)
            raise RuntimeError('协作悬赏弹窗拒绝3次后仍未关闭，已停止。'+path)
        report(f"全局拦截：PID {target.get('pid','?')} 检测到协助悬赏封印，点击拒绝。")
        if not click(target,point,image.size,click_method,stop):
            stop.set();return image
        if stop.wait(.65):return image
        image=raw_capture(target,method)
        if stop.is_set():return image
        # The original popup frame is never passed to normal scene recognition.
    raise AssertionError('unreachable')

def save_failure(image,target,method):
    try:
        import time
        from core.store import data_path
        folder=data_path().parent/'window_guard_diagnostics';folder.mkdir(parents=True,exist_ok=True)
        path=folder/(time.strftime('%Y%m%d-%H%M%S')+'-'+str(target.get('pid','unknown'))+'.png')
        image.save(path)
        return '诊断截图：'+str(path)
    except Exception:return ''
