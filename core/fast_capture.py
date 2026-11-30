"""Per-device raw capture with conservative PNG comparison and sticky fallback."""
import cv2
import numpy as np
from core.capture_benchmark import decode_raw


class FastCapture:
    def __init__(self, adb, check, report):
        self.adb,self.check,self.report=adb,check,report
        self.modes={}
        self.sizes={}

    @staticmethod
    def compatible(reference, candidate):
        if reference is None or reference.shape != candidate.shape:return False
        # Preserve spatial layout and BGR channels. Animation differences are
        # tolerated only on a small portion of the image; uncertain => PNG.
        a=cv2.resize(reference,(320,180),interpolation=cv2.INTER_AREA)
        b=cv2.resize(candidate,(320,180),interpolation=cv2.INTER_AREA)
        if float(a.std())<10:return False
        delta=np.max(cv2.absdiff(a,b),axis=2)
        return float(np.median(delta))<=6 and float(np.mean(delta<=20))>=.85

    def raw(self, serial):
        self.check()
        data=self.adb.run(['-s',serial,'exec-out','screencap'])
        self.check()
        image=decode_raw(data)
        h,w=image.shape[:2]
        if abs(w/h/(16/9)-1)>.015:raise ValueError('原始截图不是16:9画面')
        if serial in self.sizes and self.sizes[serial]!=(w,h):raise ValueError('截图分辨率发生变化')
        return image

    def __call__(self, serial):
        self.check()
        if self.modes.get(serial)=='png':return self.adb.capture(serial)
        if serial not in self.modes:
            png=self.adb.capture(serial)
            self.check()
            reference=cv2.imdecode(np.frombuffer(png,np.uint8),cv2.IMREAD_COLOR)
            if reference is None:raise ValueError('PNG 校验截图解码失败')
            h,w=reference.shape[:2];self.sizes[serial]=(w,h)
            try:
                image=self.raw(serial)
                if not self.compatible(reference,image):raise ValueError('与 PNG 的颜色或空间布局差异过大（也可能是动画或转场）')
            except Exception as exc:
                self.check()
                self.modes[serial]='png'
                self.report(f'{serial}：原始截图校验未通过，本次使用 PNG：{exc}')
                # Do not return the older validation image after a slow failure.
                return self.adb.capture(serial)
            self.modes[serial]='raw'
            self.report(f'{serial}：原始截图校验通过，已启用直接图像识别。')
            return image
        try:return self.raw(serial)
        except Exception as exc:
            self.check()
            self.modes[serial]='png'
            self.report(f'{serial}：原始截图异常，本次后续改用 PNG：{exc}')
            return self.adb.capture(serial)
