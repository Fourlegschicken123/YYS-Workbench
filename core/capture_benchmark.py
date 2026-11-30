"""Read-only capture benchmark; never changes the active capture backend."""
import statistics
import struct
import time
from concurrent.futures import ThreadPoolExecutor
import cv2
import numpy as np


def decode_raw(data):
    if len(data)<12:raise ValueError('原始截图头部不完整')
    w,h,fmt=struct.unpack_from('<III',data)
    if not (1<=w<=8192 and 1<=h<=8192):raise ValueError('原始截图尺寸异常')
    channels={1:4,2:4,3:3,5:4}.get(fmt)
    if channels is None:raise ValueError(f'暂不支持原始像素格式 {fmt}')
    offset=len(data)-w*h*channels
    if offset not in (12,16):raise ValueError('原始截图长度或行跨度不兼容')
    pixels=np.frombuffer(data,np.uint8,offset=offset).reshape(h,w,channels)
    code={1:cv2.COLOR_RGBA2BGR,2:cv2.COLOR_RGBA2BGR,3:cv2.COLOR_RGB2BGR,5:cv2.COLOR_BGRA2BGR}[fmt]
    return cv2.cvtColor(pixels,code)


def benchmark(client, serials, vision, cancel, report, samples=5):
    def check():
        if cancel.is_set():raise RuntimeError('截图测速已停止，未点击游戏。')
    def summary(label,values):
        report(f'{label}：中位数 {statistics.median(values)*1000:.0f}ms；最慢 {max(values)*1000:.0f}ms')
    for role,serial in serials:
        check();client.connect(serial)
        # Warm up once; exclude model/connection startup from measured samples.
        image,size=vision.frame(client.capture(serial));vision.classify(image)
        capture=[];decode=[];compare=[];raw=[]
        raw_enabled=True
        for _ in range(samples):
            check();t=time.perf_counter();png=client.capture(serial);capture.append(time.perf_counter()-t)
            check();t=time.perf_counter();image,size=vision.frame(png);decode.append(time.perf_counter()-t)
            t=time.perf_counter();vision.classify(image);compare.append(time.perf_counter()-t)
            if raw_enabled:
                check()
                try:
                    t=time.perf_counter();data=client.run(['-s',serial,'exec-out','screencap'])
                    frame=decode_raw(data)
                    if (frame.shape[1],frame.shape[0])!=size:raise ValueError('原始截图与 PNG 尺寸不同')
                    cv2.resize(frame,(1920,1080),interpolation=cv2.INTER_AREA)
                    raw.append(time.perf_counter()-t)
                except Exception as exc:
                    raw_enabled=False;report(f'{role} 原始截图测试不可用：{exc}；继续测试 PNG。')
        summary(role+' PNG 获取',capture)
        summary(role+' PNG 解码及缩放',decode)
        summary(role+' 界面模板对比',compare)
        summary(role+' PNG 获取到可识别图像',[a+b for a,b in zip(capture,decode)])
        if raw_enabled:summary(role+' 原始图像获取、解码及缩放',raw)
    timings=[]
    with ThreadPoolExecutor(max_workers=len(serials)) as pool:
        for _ in range(samples):
            check();t=time.perf_counter()
            futures=[pool.submit(client.capture,serial) for _,serial in serials]
            frames=[f.result() for f in futures]
            timings.append(time.perf_counter()-t);check()
            for png in frames:vision.frame(png)
    summary(('双设备并行' if len(serials)>1 else '单设备')+' PNG 获取（每轮）',timings)
    report('测速完成：未点击游戏，未切换截图方式。原始图像仅检查格式和尺寸，启用前还需验证颜色及识别结果。')
