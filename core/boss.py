"""Two-account handshake. The alt only summons/shares; the main fights."""
import json
import threading
import time
from pathlib import Path
from core.boss_vision import Vision, normalize_name

_RUN_LOCK=threading.Lock()

def can_challenge(fatigue):
    return type(fatigue) is int and 0 <= fatigue < 100

def recovery_minutes(fatigue):
    return max(0,fatigue-99) if type(fatigue) is int else None

class Stopped(Exception): pass

class Runner:
    def __init__(self,main,alt,mode,count,nickname,stop,report,
                 capture=None,click=None,vision=None,clock=time.monotonic,wait=None,drag=None):
        from core import window_backend
        if mode not in ('前台','后台'): raise ValueError('未知运行模式')
        if not 1 <= count <= 9999: raise ValueError('鬼王数量需要为1–9999。')
        if main['hwnd']==alt['hwnd']: raise ValueError('主账号与副账号必须选择不同窗口。')
        if not normalize_name(nickname): raise ValueError('请输入主账号在好友列表中的完整昵称。')
        self.targets={'main':main,'alt':alt};self.mode=mode;self.count=count
        self.nickname=nickname;self.stop=stop;self.report=report
        self.capture=capture or (lambda target, method: window_backend.capture(target, method, cancelled=stop, report=report))
        self.click=click or window_backend.click
        self.vision=vision or Vision();self.clock=clock;self.wait=wait or stop.wait
        self.drag=drag;self.frames={};self.observations={};self.completed=0
        self.phase='准备';self.history=[];self.last_recovery=None
        self.stamp=time.strftime('%Y%m%d-%H%M%S')

    def check(self):
        if self.stop.is_set(): raise Stopped()

    def pause(self,seconds):
        if self.wait(seconds): raise Stopped()
        self.check()

    def stage(self,text):
        self.phase=text;self.report(text)

    def read(self,role,numbers=False):
        self.check()
        frame=self.capture(self.targets[role],self.mode+'截图')
        self.check();self.frames[role]=frame
        o=self.vision.observe(frame,read_numbers=numbers)
        self.check();self.observations[role]=o
        return o

    def tap(self,role,point):
        self.check();frame=self.frames[role];w,h=frame.size
        if not self.click(self.targets[role],(round(w*point[0]),round(h*point[1])),
                          frame.size,self.mode+'点击',self.stop): raise Stopped()
        self.pause(.7)

    def until(self,role,predicate,seconds=45,numbers=False):
        deadline=self.clock()+seconds
        while self.clock()<deadline:
            o=self.read(role,numbers)
            if predicate(o): return o
            self.pause(.8)
        raise RuntimeError(self.phase+'超时；已停止，未继续发送邀请或召唤。')

    def fatigue_ready(self,allow_shared=False):
        deadline=self.clock()+45;previous=None
        while True:
            o=self.read('main',True)
            if o.state not in ('home','detail'):
                if self.clock()>deadline: raise RuntimeError('主账号未回到超鬼王界面。')
                self.pause(1);continue
            if o.shared and not allow_shared:
                raise RuntimeError('主账号已有好友鬼王，请清理后从双方空闲页面开始，避免误选其他分享。')
            if o.fatigue is None:
                previous=None
                if self.clock()>deadline: raise RuntimeError('疲劳数值识别失败，未按0处理。请查看诊断截图。')
                self.pause(1);continue
            if not can_challenge(o.fatigue):
                minutes=recovery_minutes(o.fatigue)
                if self.last_recovery != o.fatigue:
                    self.report(f'主账号疲劳 {o.fatigue}/100，预计约 {minutes} 分钟恢复至99；等待期间不召唤。')
                    self.last_recovery=o.fatigue
                # Estimate is informational only. Re-read the game every 30s.
                previous=None;self.pause(30);deadline=self.clock()+45;continue
            if previous==o.fatigue:
                self.report(f'主账号疲劳 {o.fatigue}/100，可挑战；每次增加：{o.cost if o.cost is not None else "未读出（不影响当前疲劳门槛）"}。')
                self.last_recovery=None
                return o
            previous=o.fatigue;self.pause(.8)

    def invite(self):
        self.stage('副账号：集结并查找主账号昵称')
        self.tap('alt',(.214,.254))
        self.until('alt',lambda o:o.state=='friends')
        seen=set();point=None
        for page in range(12):
            point,fingerprint=self.vision.friend(self.frames['alt'],self.nickname)
            if point is not None: break
            if not fingerprint: raise RuntimeError('好友昵称识别失败，请检查截图清晰度。')
            if fingerprint in seen: break
            seen.add(fingerprint)
            from core.boss_input import drag_list
            drag=self.drag or drag_list
            self.check()
            if not drag(self.targets['alt'],self.frames['alt'].size,self.mode,self.stop): raise Stopped()
            self.pause(1)
            self.until('alt',lambda o:o.state=='friends',seconds=10)
        if point is None: raise RuntimeError('好友列表未找到唯一昵称：'+self.nickname+'。没有选择其他好友。')
        self.tap('alt',point)
        self.until('alt',lambda o:o.state=='friends',seconds=10)
        confirmed,_=self.vision.friend(self.frames['alt'],self.nickname)
        if confirmed is None or max(abs(a-b) for a,b in zip(confirmed,point))>.025:
            raise RuntimeError('点击后好友位置或昵称发生变化，未发送邀请。')
        self.stage('副账号：发送一次邀请，等待主账号出现分享')
        self.tap('alt',(.606,.800))
        self.until('alt',lambda o:o.state=='own_boss',seconds=20)
        self.until('main',lambda o:o.state in ('home','detail') and o.shared,seconds=45)

    def fight(self):
        self.stage('主账号：选择已分享鬼王并挑战')
        self.fatigue_ready(allow_shared=True)
        o=self.until('main',lambda o:o.state in ('home','detail') and o.shared)
        if o.state=='home':
            self.tap('main',(.145,.585))
            o=self.until('main',lambda o:o.state=='detail' and o.shared)
        # Recheck after selecting: no predicted consumption sum and no 2.5x toggle.
        o=self.until('main',lambda o:o.state=='detail' and o.shared and o.fatigue is not None,numbers=True)
        if not can_challenge(o.fatigue):
            self.fatigue_ready(allow_shared=True)
        before=self.observations['main']
        self.tap('main',(.924,.865))
        self.stage('主账号：等待自动战斗和伤害结算')
        self.until('main',lambda o:o.state=='victory',seconds=600)
        value=self.vision.fatigue(self.frames['main'],settlement=True)
        self.report('本次结算疲劳：'+(f'{value}/100' if value is not None else '未读出，返回主页后重读'))
        self.history.append({'time':time.strftime('%Y-%m-%d %H:%M:%S'),
            'boss':self.completed+1,'before_fatigue':before.fatigue,
            'displayed_increment':before.cost,'settlement_fatigue':value})
        self.stage('主账号：退出结算；副账号等待自动结算')
        deadline=self.clock()+45
        while self.clock()<deadline:
            o=self.read('main')
            if o.state in ('home','detail'): break
            if o.state=='victory': self.tap('main',(.85,.93))
            else: self.pause(1)
        else: raise RuntimeError('退出伤害结算超时。')
        # Home fatigue is authoritative; settlement may include recovery rewards.
        o=self.until('main',lambda o:o.state in ('home','detail') and o.fatigue is not None,numbers=True)
        self.history[-1]['home_fatigue']=o.fatigue
        self.report(f'返回主页，实际疲劳 {o.fatigue}/100。')
        self.save()
        return o

    def execute(self):
        self.stage('超鬼王 v1.0：双方停在空闲活动页，主账号开启自动战斗；3秒后开始')
        self.pause(3)
        self.until('alt',lambda o:o.state=='home' and o.own_empty)
        while self.completed<self.count:
            self.stage(f'准备第 {self.completed+1}/{self.count} 只：检查主账号疲劳')
            self.fatigue_ready()
            self.until('alt',lambda o:o.state=='home' and o.own_empty)
            self.stage('副账号：召唤鬼王（一次）')
            self.tap('alt',(.923,.864))
            self.until('alt',lambda o:o.state=='own_boss')
            self.invite()
            while True:
                self.fight()
                deadline=self.clock()+90
                stable=0
                while self.clock()<deadline:
                    alt=self.read('alt');main=self.read('main')
                    if alt.state=='home' and alt.own_empty and main.state=='home' and not main.shared:
                        stable+=1
                        if stable>=2: break
                    else: stable=0
                    # A victory damage page can represent a surviving boss.
                    if alt.state=='own_boss' and main.shared and self.clock()>deadline-80:
                        self.report('上一只鬼王仍在，继续挑战同一只，不重复召唤或计数。')
                        break
                    self.pause(1)
                else: raise RuntimeError('副账号结算或鬼王消失未确认，未召唤下一只。')
                if stable>=2: break
            self.completed+=1
            self.report(f'已确认击败 {self.completed}/{self.count} 只鬼王。')
        self.report('目标鬼王数量已完成。')

    def save(self,error=None):
        try:
            from core.store import data_path
            folder=data_path().parent/'boss_diagnostics'
            folder.mkdir(parents=True,exist_ok=True)
            stamp=self.stamp
            record={'version':'1.0','mode':self.mode,'phase':self.phase,'completed':self.completed,
                    'target':self.count,'error':str(error) if error else None,'history':self.history,
                    'observations':{k:vars(v) for k,v in self.observations.items()}}
            (folder/(stamp+'.json')).write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf8')
            if error:
                for role,frame in self.frames.items(): frame.save(folder/(stamp+'-'+role+'.png'))
            self.report('运行记录：'+str(folder/(stamp+'.json')))
        except Exception as exc: self.report('运行记录保存失败：'+str(exc))

def run(*args,**kwargs):
    if not _RUN_LOCK.acquire(False): raise RuntimeError('上一次超鬼王任务正在退出，请稍后再开始。')
    runner=None;error=None
    try:
        runner=Runner(*args,**kwargs)
        runner.execute()
    except Stopped:
        if runner: runner.report('已停止。')
    except Exception as exc:
        error=exc
        raise
    finally:
        if runner: runner.save(error)
        _RUN_LOCK.release()
