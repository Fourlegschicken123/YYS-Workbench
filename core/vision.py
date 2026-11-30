"""Template matcher v1.1: bounded rotation search for animated lantern text.
Existing JSON files and classify() callers remain compatible.
Scores are similarity, not probabilities; other skins are not guaranteed.
"""
import base64
import json
from pathlib import Path
import cv2
import numpy as np

class Recognizer:
    def __init__(self, config_path):
        config = json.loads(Path(config_path).read_text(encoding='utf-8'))
        self.size = tuple(config['reference_size'])
        self.states = config['states']
        self.templates = {}
        self.variants = {}
        for state in self.states:
            for feature in state['features']:
                image = cv2.imdecode(np.frombuffer(base64.b64decode(feature['png']), np.uint8), cv2.IMREAD_GRAYSCALE)
                if image is None or image.std() < 1:
                    raise ValueError('参考图片无效：' + feature['id'])
                self.templates[feature['id']] = image
                variants = [image]
                if feature['id'] in ('explore_lantern', 'summon_lantern'):
                    h, w = image.shape
                    pad = 6
                    if min(h, w) > 2 * pad + 10:
                        for angle in range(-24, 25, 2):
                            matrix = cv2.getRotationMatrix2D(((w-1)/2, (h-1)/2), angle, 1)
                            # Match only pixels whose interpolation stays inside the source.
                            valid = cv2.warpAffine(np.ones((h, w), np.float32), matrix, (w, h))
                            if np.min(valid[pad:h-pad, pad:w-pad]) < .999:
                                continue
                            rotated = cv2.warpAffine(image, matrix, (w, h))
                            variants.append(rotated[pad:h-pad, pad:w-pad])
                self.variants[feature['id']] = variants

    def classify(self, png):
        frame = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError('无法读取截图。')
        h, w = frame.shape[:2]
        rw, rh = self.size
        if abs((w / h) / (rw / rh) - 1) > .015:
            raise ValueError('当前截图宽高比不受支持；请使用 16:9，优先 1920×1080。')
        gray = cv2.cvtColor(cv2.resize(frame, self.size), cv2.COLOR_BGR2GRAY)
        candidates, details = [], {}
        for state in self.states:
            matches = {}
            for feature in state['features']:
                x1, y1, x2, y2 = feature['search']
                best = None
                for template in self.variants[feature['id']]:
                    scores = cv2.matchTemplate(gray[y1:y2, x1:x2], template, cv2.TM_CCOEFF_NORMED)
                    _, score, _, pos = cv2.minMaxLoc(scores)
                    if best is None or score > best[0]:
                        best = (score, pos, template.shape)
                score, pos, (th, tw) = best
                px, py = pos[0] + x1, pos[1] + y1
                matches[feature['id']] = {'score': float(score),
                    'center': (round((px + tw/2)*w/rw), round((py + th/2)*h/rh)),
                    'box': (round(px*w/rw), round(py*h/rh), round((px+tw)*w/rw), round((py+th)*h/rh))}
            details[state['id']] = matches
            if all(matches[f['id']]['score'] >= f['threshold'] for f in state['features']):
                candidates.append(state)
        if len(candidates) != 1:
            return {'state': 'unknown', 'name': '未知界面', 'click': None, 'details': details}
        state = candidates[0]
        click = details[state['id']][state['action']]['center'] if state.get('action') else None
        return {'state': state['id'], 'name': state['name'], 'click': click, 'details': details}
