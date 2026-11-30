"""Replay both roles through two runs, with delayed member settlement."""
import unittest
from unittest.mock import patch

from core import souls


class Replay(unittest.TestCase):
    def test_automatic_rematch(self):
        captain = iter('dungeon listing create empty friends friends empty ready victory chest unknown unchecked checked empty empty empty ready victory chest empty empty empty'.split())
        partner = iter('offer_gear unknown unknown victory chest unknown unknown offer_gear offer_gear offer_gear unknown victory chest unknown unknown'.split())
        click_log = []
        logs = []

        class Frame:
            size = (1000, 1000)

        def capture(target, *args, **kwargs):
            im = Frame()
            im.state = next(captain if target['hwnd']==1 else partner)
            return im

        class Vision:
            def observe(self, im):
                if im.state == 'offer_gear':
                    return im.state, ((.1,.3),(.2,.3))
                return im.state, (.5,.5)

            def friend(self, im, nickname):
                return (.4,.4), (nickname,)

        class Stop:
            def is_set(self):
                return False
            def wait(self, duration):
                return False

        def click(target, xy, *args):
            click_log.append((target['hwnd'],xy))
            return True

        with patch.object(souls, 'Vision', Vision), patch.object(souls.windows,'capture',capture), \
             patch.object(souls.windows,'click',click), patch.object(souls.time,'monotonic', side_effect=iter(range(0,2000,2))):
            souls.play({'hwnd':1},{'hwnd':2},'后台',2,'目标昵称',Stop(),logs.append)
        self.assertIn((2,(100,300)),click_log)
        self.assertIn((2,(200,300)),click_log)
        self.assertEqual(logs.count('队长：挑战'),2)
        self.assertEqual(logs.count('队长：领取宝箱'),2)
        self.assertEqual(logs.count('队友：领取宝箱'),2)
        self.assertEqual(logs.count('已邀请 目标昵称'),1)
        self.assertEqual(logs[-1],'双方已完成 2/2 场')
