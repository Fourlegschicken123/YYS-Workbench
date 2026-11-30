"""Special-edition boss anchors and deliberately strict numeric/name OCR."""
from dataclasses import dataclass, field
from pathlib import Path
import json
import re

BASE = (1024, 578)
ASSETS = Path(__file__).resolve().parent.parent/'plugins'/'boss'/'templates'

def normalize_name(text):
    return ''.join(str(text).split())

def parse_fatigue(text):
    # Numerator may exceed the denominator. Never substitute an unreadable zero.
    s = normalize_name(text).replace('／','/')
    match = re.fullmatch(r'(\d{1,3})/100', s)
    return int(match[1]) if match else None

@dataclass
class Observation:
    state: str = 'unknown'
    shared: bool = False
    own_empty: bool = False
    fatigue: object = None
    cost: object = None
    scores: dict = field(default_factory=dict)

class Vision:
    def __init__(self, ocr=None):
        import numpy as np
        from PIL import Image
        self.np = np
        self.spec = json.loads((ASSETS/'anchors.json').read_text())
        self.templates = {}
        self.masks = {}
        for key in self.spec:
            with Image.open(ASSETS/(key+'.png')) as im:
                a = np.asarray(im.convert('L'), dtype=np.float32)
            self.templates[key] = a
            self.masks[key] = np.ones(a.shape,dtype=bool)
        self.ocr = ocr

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

    def texts(self, image, box):
        import numpy as np
        from PIL import Image, ImageOps
        if self.ocr is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
                self.ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
            except ImportError as exc:
                raise RuntimeError('缺少OCR组件，请先运行 install.bat。') from exc
        # Work in 2048-wide coordinates for OCR, independent of physical DPI.
        im = image.convert('RGB').resize((2048,1156),Image.Resampling.LANCZOS)
        crop = ImageOps.expand(im.crop(box),border=12,fill=(100,100,100))
        result,_ = self.ocr(np.asarray(crop)[:,:,::-1].copy())
        rows=[]
        for corners,text,score in result or []:
            if float(score) < .85: continue
            point=np.asarray(corners).mean(axis=0)
            rows.append((normalize_name(text), ((point[0]+box[0]-12)/2048,
                         (point[1]+box[1]-12)/1156), float(score)))
        return rows

    def line(self,image,box):
        from PIL import Image, ImageOps
        # Single-line recognition avoids splitting 18 and /100 into two boxes.
        if self.ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            self.ocr = RapidOCR(intra_op_num_threads=2,inter_op_num_threads=1)
        im=image.convert('RGB').resize((2048,1156),Image.Resampling.LANCZOS).crop(box)
        im=ImageOps.expand(im.resize((im.width*2,im.height*2),Image.Resampling.LANCZOS),border=10,fill='black')
        result,_=self.ocr(self.np.asarray(im)[:,:,::-1].copy(),use_det=False,use_cls=False)
        if not result or float(result[0][1])<.90: return ''
        return normalize_name(result[0][0])

    def fatigue(self,image,settlement=False):
        box=(1505,847,1680,903) if settlement else (1765,35,1960,95)
        return parse_fatigue(self.line(image,box))

    def cost(self,image):
        text=self.line(image,(476,475,520,511))
        return int(text) if text in ('10','30','50') else None

    def friend(self,image,nickname):
        # Exclude avatars and the buttons. Each row is split into name columns.
        rows=[]
        for box in ((697,285,1008,840),(1168,285,1478,840)):
            rows.extend(self.texts(image,box))
        matches=[p for t,p,_ in rows if t==normalize_name(nickname)]
        if len(matches)>1: raise RuntimeError('好友列表中昵称重复，无法唯一选择主账号。')
        return (matches[0] if matches else None), tuple(sorted(t for t,_,_ in rows))

    def observe(self,image,read_numbers=False):
        from PIL import Image
        w,h=image.size
        if abs(w/h-1024/578)>.04:
            raise RuntimeError('游戏客户区比例异常，请还原为完整横屏画面。')
        frame=self.np.asarray(image.convert('L').resize(BASE,Image.Resampling.LANCZOS),dtype=self.np.float32)
        scores={k:self.match(frame,k) for k in self.spec}
        ok=lambda k:scores[k]>=self.spec[k]['threshold']
        o=Observation(scores=scores)
        if ok('friends_title') and ok('invite'): o.state='friends'
        elif ok('victory_damage') and ok('victory_total'): o.state='victory'
        elif ok('event_title'):
            o.shared=ok('shared');o.own_empty=ok('own_empty')
            if ok('assemble'): o.state='own_boss'
            elif ok('challenge'): o.state='detail'
            elif ok('summon'): o.state='home'
        if read_numbers and o.state in ('home','detail','own_boss'):
            o.fatigue=self.fatigue(image);o.cost=self.cost(image)
        return o
