"""御魂神罚双人专版。所有输入使用当前窗口的客户区坐标。"""
import json
import time
import threading
from pathlib import Path

import numpy as np
from PIL import Image

from core import window_backend as windows
from core.boss_vision import Vision as FriendOCR
from core.spirit_window import drag

ASSETS = Path(__file__).resolve().parents[1] / 'plugins/souls/templates'
LOCK = threading.Lock()


class Vision(FriendOCR):
    def __init__(self):
        self.ocr = None
        self.np = np
        self.anchors = {}
        for key, xy in json.loads((ASSETS / 'anchors.json').read_text()).items():
            with Image.open(ASSETS / (key + '.png')) as im:
                self.anchors[key] = (*xy, np.asarray(im.convert('L')))

    def observe(self, image):
        width, height = image.size
        if abs(width / height - 16 / 9) > .05:
            raise RuntimeError('需要完整的横屏游戏窗口')
        rgb = np.asarray(image.convert('RGB').resize((1024, 576), Image.Resampling.LANCZOS))
        gray = np.asarray(Image.fromarray(rgb).convert('L'))

        def locate(key, dx=6, dy=5):
            x, y, template = self.anchors[key]
            h, w = template.shape
            left, top = max(0, x-dx), max(0, y-dy)
            area = gray[top:y+h+dy, left:x+w+dx]
            # Compare a sparse grid over every possible position in this small region.
            patches = np.lib.stride_tricks.sliding_window_view(area, (h,w))
            samples = patches[:,:,::4,::4].astype(np.float32)
            reference = template[::4,::4].astype(np.float32)
            reference -= reference.mean()
            samples -= samples.mean(axis=(-1,-2), keepdims=True)
            numerator = np.einsum('ijkl,kl->ij', samples, reference)
            norm = np.sqrt(np.einsum('ijkl,ijkl->ij',samples,samples)) * np.linalg.norm(reference)
            scores = numerator / np.maximum(norm, 1)
            sy, sx = np.unravel_index(scores.argmax(), scores.shape)
            score = scores[sy,sx]
            patch = area[sy:sy+h, sx:sx+w]
            if score < .76 or np.abs(patch.astype(float)-template).mean() > 42:
                return None
            return ((left+sx+w/2)/1024, (top+sy+h/2)/576)

        confirm = locate('confirm')
        if confirm and locate('again'):
            if locate('checked'):
                return 'checked', confirm
            checkbox = locate('unchecked')
            if checkbox:
                return 'unchecked', checkbox
            return 'unknown', None
        if locate('friends') and locate('invite'):
            return 'friends', (.606,.80)
        green = locate('accept', 40, 18)
        if green and locate('invite_goal', 125, 18):
            gear = locate('gear', 30, 18)
            return ('offer_gear' if gear else 'offer'), (green,gear)
        if locate('room') and locate('room_goal'):
            button = rgb[483:541,945:1007].astype(int)
            if locate('start') and (button[:,:,0]-button[:,:,2] > 55).mean() > .18:
                return 'ready', (.95,.884)
            if locate('empty'):
                return 'empty', (.504,.352)
        if locate('difficulty') and locate('create'):
            return 'create', (.684,.82)
        if locate('listing') and locate('make_team'):
            return 'listing', (.837,.87)
        if locate('penalty') and locate('team'):
            return 'dungeon', (.789,.87)
        if locate('chest') and locate('beads'):
            return 'chest', (.505,.758)
        if locate('win') and locate('stats'):
            return 'victory', (.83,.86)
        return 'unknown', None


def run(leader, member, mode, count, nickname, stop, report):
    if not LOCK.acquire(False):
        raise RuntimeError('上一组御魂任务仍在运行')
    try:
        play(leader, member, mode, count, nickname, stop, report)
    finally:
        LOCK.release()


def play(leader, member, mode, count, nickname, stop, report):
    if leader['hwnd'] == member['hwnd'] or mode not in ('前台','后台'):
        raise ValueError('请选择两个不同的专版窗口及运行模式')
    if not nickname.strip() or not 1 <= count <= 9999:
        raise ValueError('请填写队友完整昵称及目标场数（1–9999）')
    vision = Vision()

    def frame(target):
        image = windows.capture(target, mode+'截图', cancelled=stop, report=report)
        state, point = vision.observe(image)
        return image, state, point

    def tap(target, im, point):
        xy = tuple(round(a*b) for a,b in zip(im.size,point))
        return windows.click(target, xy, im.size, mode+'点击', stop)

    report('队长从神罚页开始，队友在庭院等待。')
    if stop.wait(2):
        return
    setup = iter(('dungeon','listing','create','empty','friends'))
    for expected in setup:
        deadline = time.monotonic()+60
        while not stop.is_set():
            im, state, point = frame(leader)
            if state == expected:
                if state == 'friends':
                    visited = set()
                    while not stop.is_set():
                        friend, names = vision.friend(im, nickname)
                        if friend:
                            tap(leader, im, friend)
                            if stop.wait(.45):
                                return
                            im, state, point = frame(leader)
                            if state != 'friends':
                                raise RuntimeError('选择队友后邀请面板发生变化')
                            break
                        if names in visited or len(visited)>=12:
                            raise RuntimeError('好友列表未识别到队友：'+nickname)
                        visited.add(names)
                        w,h = im.size
                        drag(leader, im.size, mode, stop, (int(.63*w),int(.69*h)),
                             (int(.63*w),int(.35*h)), 430)
                        if stop.wait(.65):
                            return
                        im, state, point = frame(leader)
                        if state != 'friends':
                            raise RuntimeError('滚动后好友面板已关闭')
                if stop.is_set() or not tap(leader, im, point):
                    return
                report({'dungeon':'队长点击组队','listing':'进入创建队伍','create':'创建神罚队伍',
                        'empty':'打开队友列表','friends':'已邀请 '+nickname}[expected])
                break
            if time.monotonic()>deadline:
                raise RuntimeError('组队步骤超时：'+expected)
            if stop.wait(.5):
                return
        if stop.is_set():
            return

    for index in range(count):
        # Both accounts must leave their reward page before another challenge.
        launched = False
        opened = [False, False]
        finished = [False, False]
        cancelled_rematch = False
        member_clear = 0
        next_click = [0., 0.]
        attempts = {}
        deadline = time.monotonic()+180
        while not stop.is_set() and not all(finished):
            for role, target in enumerate((leader,member)):
                if stop.is_set():
                    return
                im, state, point = frame(target)
                now = time.monotonic()
                if opened[role]:
                    if role == 0:
                        finished[0] = state in ('empty','ready','dungeon','listing') or (
                            cancelled_rematch and state not in ('checked','unchecked','victory','chest'))
                    else:
                        member_clear = member_clear+1 if state not in ('chest','victory') else 0
                        finished[1] = member_clear >= 2
                action = None
                if role == 0 and state in ('checked','unchecked') and opened[0]:
                    # For the final run dismiss the optional prompt without a new invitation.
                    if index+1 == count:
                        action, point = '取消续战', (.411,.61)
                    else:
                        action = '勾选默认邀请' if state=='unchecked' else '确认续战'
                    finished[0] = False
                elif finished[role]:
                    continue
                elif not launched and role==1 and state in ('offer','offer_gear'):
                    green, gear = point
                    point = gear if index and gear else green
                    action = '自动接受邀请' if index and gear else '接受邀请'
                elif not launched and role==0 and state=='ready':
                    action = '挑战'
                elif launched and state in ('victory','chest'):
                    action = '胜利页继续' if state=='victory' else '领取宝箱'
                if action and now >= next_click[role]:
                    key = (role, action)
                    attempts[key] = attempts.get(key,0)+1
                    if attempts[key]>5:
                        raise RuntimeError('画面未切换：'+action)
                    if not tap(target, im, point):
                        return
                    report(('队长' if role==0 else '队友')+'：'+action)
                    next_click[role] = now+1.4
                    if action=='挑战':
                        launched = True
                        deadline = now+600
                    elif action=='取消续战':
                        cancelled_rematch = True
                    elif state=='chest':
                        opened[role] = True
            if time.monotonic()>deadline:
                raise RuntimeError('等待入队或结算超时，请检查两个游戏窗口')
            if stop.wait(.4):
                return
        if stop.is_set():
            return
        report(f'双方已完成 {index+1}/{count} 场')
