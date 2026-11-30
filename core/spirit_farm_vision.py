"""Local template/OCR adapter. All coordinates use a 1920x1080 reference canvas."""
import base64
import json
import re
from pathlib import Path
import cv2
import numpy as np


def normalize(text):
    return re.sub(r'\s+', '', text or '')


class FarmVision:
    def __init__(self, path, use_ocr=True, native=False):
        self.config = json.loads(Path(path).read_text(encoding='utf-8'))
        self.templates = {key: cv2.imdecode(np.frombuffer(base64.b64decode(v['png']), np.uint8), 0)
                          for key, v in self.config['features'].items()}
        self.low_resolution_templates = {}
        if native:
            # PrintWindow at 250% yields a smaller render image, then resampling.
            # Preserve all required scene anchors and original thresholds, rather than
            # globally weakening recognition for all scenes.
            for key in ('map_shop','continue'):
                original=self.templates[key];h,w=original.shape
                small=cv2.resize(original,(max(1,round(w*.35)),max(1,round(h*.35))),interpolation=cv2.INTER_AREA)
                self.low_resolution_templates[key]=cv2.resize(small,(w,h),interpolation=cv2.INTER_LANCZOS4)
        self.ocr = None
        if use_ocr:
            from rapidocr_onnxruntime import RapidOCR
            self.ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)

    def frame(self, png):
        image = cv2.imdecode(np.frombuffer(png, np.uint8), 1)
        if image is None:
            raise ValueError('截图不是有效图片')
        h, w = image.shape[:2]
        if abs(w/h/(16/9)-1) > .015:
            raise ValueError('当前只支持 16:9 游戏画面，请将两台模拟器设为 1920×1080 或 1280×720。')
        return cv2.resize(image, (1920, 1080), interpolation=cv2.INTER_AREA), (w, h)

    def match(self, image, key):
        score=self._match(image,key,self.templates[key])
        alternative=self.low_resolution_templates.get(key)
        if alternative is not None:
            score=max(score,self._match(image,key,alternative))
        return score

    def _match(self, image, key, template):
        spec = self.config['features'][key]
        x1, y1, x2, y2 = spec['box']
        margin = 14
        left, top = max(0, x1-margin), max(0, y1-margin)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        roi = gray[top:min(1080,y2+margin), left:min(1920,x2+margin)]
        _, score, _, location = cv2.minMaxLoc(cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED))
        x, y = location; h,w = template.shape
        patch = roi[y:y+h,x:x+w]
        # NCC alone accepts darkened backgrounds behind dialogs. Require similar luminance too.
        delta = abs(float(patch.mean())-float(template.mean()))
        return score if delta <= spec['brightness_tolerance'] else 0.0

    def has(self, image, key):
        return self.match(image, key) >= self.config['features'][key]['threshold']

    def classify(self, image):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        cache = {}
        for state, keys in self.config['states']:
            good = True
            for key in keys:
                if key not in cache:
                    cache[key] = self.match(gray, key)
                if cache[key] < self.config['features'][key]['threshold']:
                    good = False
                    break
            if good:
                return state
        return 'unknown'

    def texts(self, image, region):
        if self.ocr is None:
            raise RuntimeError('OCR 未启用')
        box = self.config['regions'][region] if isinstance(region,str) else region
        x1,y1,x2,y2 = box
        crop = image[y1:y2,x1:x2]
        # Padding stops characters at the crop boundary from being dropped.
        crop = cv2.copyMakeBorder(crop,12,12,12,12,cv2.BORDER_REPLICATE)
        result, _ = self.ocr(crop)
        rows=[]
        for corners, text, score in result or []:
            if score < .80:
                continue
            xs=[p[0] for p in corners]; ys=[p[1] for p in corners]
            rows.append((normalize(text),(int(sum(xs)/len(xs)+x1-12),int(sum(ys)/len(ys)+y1-12)),float(score)))
        return rows

    def text(self, image, region):
        if region == 'boss_name':
            rows = sorted(self.texts(image, region), key=lambda row: row[1][1])
            name = ''.join(row[0] for row in rows)
            if name in ('针女', '薙魂', '月魔兔', '狐火'):
                return name
            # Vertical detection can drop the isolated bottom character 火.
            # Reflow the two full glyph cells without rotating their strokes.
            # Boss and summon panels place the name at different x positions.
            # Accept only a complete, high-confidence reading, never a prefix.
            state = self.classify(image)
            if state in ('boss', 'summon'):
                left = 496 if state == 'boss' else 540
                strip = cv2.hconcat([image[366:410, left:left+51],
                                    image[410:454, left:left+51]])
                strip = cv2.copyMakeBorder(strip, 8, 8, 8, 8, cv2.BORDER_REPLICATE)
                result, _ = self.ocr(strip, use_det=False, use_cls=False)
                if result and normalize(result[0][0]) == '狐火' and result[0][1] >= .95:
                    return '狐火'
            return name
        if region not in ('invite_auto_name', 'invite_first_name', 'invite_auto_boss', 'invite_first_boss', 'leader_name', 'member_name'):
            return ''.join(row[0] for row in self.texts(image,region))
        x1,y1,x2,y2 = self.config['regions'][region]
        result, _ = self.ocr(image[y1:y2,x1:x2], use_det=False, use_cls=False)
        if not result or result[0][1] < .85:
            raise RuntimeError('文字识别置信度不足：'+region)
        return normalize(result[0][0])

    def number(self, image, region, fraction=False):
        text = self.text(image,region).replace('／','/')
        pattern = r'(\d+)\s*/\s*(\d+)' if fraction else r'(\d+)'
        values = re.findall(pattern,text)
        if len(values) != 1:
            raise RuntimeError(f'无法可靠读取数字 {region}：{text!r}；已停止，未猜测数值。')
        if fraction:
            numerator,denominator=map(int,values[0])
            if denominator<=0 or numerator>denominator:
                raise RuntimeError('库存/上限读数异常：'+text)
            return numerator,denominator
        return int(values[0])

    def exact_name(self, image, region, name):
        return self.text(image,region) == normalize(name)

    def friend(self, image, name):
        hits = [point for text,point,score in self.texts(image,'friends') if text == normalize(name)]
        if len(hits) > 1:
            raise RuntimeError('好友列表存在多个同名结果，请使用唯一的游戏昵称。')
        return hits[0] if hits else None

    @staticmethod
    def friend_selected(image, point):
        # The selected row changes to cyan and contains a tick on its right edge.
        x,y=point
        left,right = (970,1390) if x>=960 else (530,951)
        crop=image[max(274,y-20):min(796,y+48),left+130:right-25]
        hsv=cv2.cvtColor(crop,cv2.COLOR_BGR2HSV)
        return float(np.mean(cv2.inRange(hsv,(75,35,95),(105,180,255))>0)) > .30
