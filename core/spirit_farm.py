"""Two-device Fengmo farming controller. Tk-free and cancellable.
A single worker owns both ADB transports. Every transition is observed, not timed blindly.
"""
from dataclasses import dataclass
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import time
import json
import cv2
import numpy as np
from core.spirit_farm_vision import normalize


class Stopped(Exception):
    pass


@dataclass(frozen=True)
class FarmSettings:
    driver: str
    fighter: str
    driver_name: str
    fighter_name: str
    boss: str
    batch: int
    rounds: int
    buy: bool = True
    max_buy: int = 10
    friend_scope: str = '自动查找'
    play_mode: str = '双人模式'

    def validate(self):
        if self.play_mode not in ('单人模式','双人模式'):
            raise ValueError('请选择单人或双人模式。')
        if not self.driver:
            raise ValueError('请选择主设备。')
        if self.play_mode=='双人模式' and (not self.fighter or self.driver == self.fighter):
            raise ValueError('司机和打手必须选择不同的设备。')
        if self.play_mode=='双人模式' and (not normalize(self.driver_name) or not normalize(self.fighter_name)):
            raise ValueError('请输入两个账号完整、准确的游戏昵称。')
        if self.boss not in ('针女','薙魂','月魔兔','狐火'):
            raise ValueError('未知 Boss')
        if not 1 <= self.batch <= 99 or not 1 <= self.rounds <= 10000:
            raise ValueError('每批召唤为 1–99，总战斗场数为 1–10000。')
        if not 0 <= self.max_buy <= 999:
            raise ValueError('本次购买上限为 0–999。')
        if self.friend_scope not in ('自动查找','同区好友','跨区好友'):
            raise ValueError('请选择有效的打手好友类型。')


def summon_plan(batch, remaining_rounds, stock, limit=99):
    if min(batch, remaining_rounds, limit) <= 0 or stock < 0:
        raise ValueError('召唤计划数据无效')
    target=min(batch, remaining_rounds, limit)
    return target, max(0,target-stock)


def purchase_plan(needed, available, currency, stock, capacity, budget, unit_price=30):
    if unit_price <= 0 or min(needed,available,currency,stock,capacity,budget) < 0:
        raise ValueError('购买计划数据无效')
    return max(0,min(needed,available,currency//unit_price,capacity-stock,budget))


class FarmRunner:
    def __init__(self, adb, vision, settings, cancel, report, diagnostic_dir, capture_source=None):
        settings.validate()
        self.adb,self.v,self.s = adb,vision,settings
        self.capture_source=capture_source or adb.capture
        self.cancel,self.report = cancel,report
        self.diagnostic_dir=Path(diagnostic_dir)
        self.observations={}
        self.completed=0
        self.successes=0
        self.purchased=0
        self.auto_invite=False
        self.auto_accept=False
        self.accept_pending=False
        self.last_accept=0
        self.room_deadline=None
        self.armed=False
        self.outcome=None
        self.clock=time.monotonic
        self.started_at=self.clock()
        self.timing={'截图':0.0,'界面识别':0.0,'点击指令':0.0,'主动等待':0.0,'OCR':0.0}
        self.capture_count=0
        self.cache_hits=0
        self.parallel_batches=0

    def performance_report(self):
        elapsed=self.clock()-self.started_at
        parts='；'.join(f'{key} {value:.1f}s' for key,value in self.timing.items())
        self.report(f'耗时统计（累计）：总计 {elapsed:.1f}s；{parts}；截图 {self.capture_count} 次；复用 {self.cache_hits} 次；并行截图 {self.parallel_batches} 轮。截图计时为实际等待时间，不累加重叠部分。')

    def read_ocr(self, method, *args):
        started=self.clock()
        try:
            return getattr(self.v,method)(*args)
        finally:
            self.timing['OCR']+=self.clock()-started

    def check(self):
        if self.cancel.is_set():
            raise Stopped('已停止；不会继续发送点击。')

    def pause(self, seconds=.12):
        started=self.clock()
        if self.cancel.wait(seconds):
            self.check()
        self.timing['主动等待']+=self.clock()-started

    def capture(self, role):
        self.check()
        serial=getattr(self.s,role)
        started=self.clock()
        png=self.capture_source(serial)
        self.timing['截图']+=self.clock()-started
        self.capture_count+=1
        self.check()
        return self.observe(role,png)

    def capture_many(self, roles):
        roles=tuple(roles)
        self.check()
        if len(set(roles))!=len(roles):
            raise ValueError('同一设备不能同时重复截图')
        if len(roles)<2 or not getattr(self.adb,'parallel_capture',True):
            return {role:self.capture(role) for role in roles}
        started=self.clock()
        # Workers only fetch bytes. All recognition, state updates and clicks
        # stay on the controller thread. No pending frame crosses an action.
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures={role:pool.submit(self.capture_source,getattr(self.s,role)) for role in roles}
                frames={role:future.result() for role,future in futures.items()}
        finally:
            self.timing['截图']+=self.clock()-started
        self.capture_count+=len(roles)
        self.parallel_batches+=1
        self.check()
        return {role:self.observe(role,frames[role]) for role in roles}

    def observe(self,role,png):
        self.check()
        started=self.clock()
        if isinstance(png,np.ndarray):
            h,w=png.shape[:2]
            if png.dtype!=np.uint8 or png.ndim!=3 or png.shape[2]!=3 or abs(w/h/(16/9)-1)>.015:
                raise ValueError('原始截图格式或比例异常')
            size=(w,h)
            image=cv2.resize(png,(1920,1080),interpolation=cv2.INTER_AREA)
            png=None
        else:
            image,size=self.v.frame(png)
        state=self.v.classify(image)
        old=self.observations.get(role)
        stable=old['stable']+1 if old and old['state']==state else 1
        self.timing['界面识别']+=self.clock()-started
        obs={'image':image,'size':size,'state':state,'stable':stable,'png':png,'captured_at':self.clock()}
        self.observations[role]=obs
        if not old or state!=old['state']:
            self.report(f'{"司机" if role=="driver" else "打手"}：{state}')
        return obs

    def tap(self,role,point):
        self.check()
        if isinstance(point,str):point=self.v.config['points'][point]
        size=self.observations[role]['size']
        x,y=round(point[0]*size[0]/1920),round(point[1]*size[1]/1080)
        started=self.clock()
        self.adb.run(['-s',getattr(self.s,role),'shell','input','tap',str(x),str(y)])
        self.timing['点击指令']+=self.clock()-started
        self.check()
        # A new observation is required before another decision.
        self.observations[role]['stable']=0
        self.pause(.12)

    def wait(self,role,states,timeout=30, pump=False):
        deadline=self.clock()+timeout
        while self.clock()<deadline:
            obs=self.capture(role)
            if pump:self.pump_invite()
            if obs['state'] in states and obs['stable']>=2:
                return obs
            self.pause()
        raise RuntimeError(f'{role} 等待 {sorted(states)} 超时，当前为 {self.observations[role]["state"]}')

    def parallel_continue(self):
        """Only independent, confirmed reward/end screens may be clicked together."""
        self.check()
        commands=[]
        for role in ('driver','fighter'):
            obs=self.observations[role]
            if obs['state'] not in ('reward','ended') or obs['stable']<2:
                raise RuntimeError('并行继续要求两个设备均已确认进入结算界面。')
            x,y=self.v.config['points']['blank'];w,h=obs['size']
            commands.append(['-s',getattr(self.s,role),'shell','input','tap',str(round(x*w/1920)),str(round(y*h/1080))])
        started=self.clock()
        def send(command):
            self.check()
            return self.adb.run(command)
        # Invalidate both even if one command fails; never retry this batch.
        for role in ('driver','fighter'):self.observations[role]['stable']=0
        try:
            if not getattr(self.adb,'parallel_capture',True):
                for command in commands:send(command)
            else:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures=[pool.submit(send,command) for command in commands]
                    for future in futures:future.result()
        finally:
            self.timing['点击指令']+=self.clock()-started
        self.check();self.pause(.12)

    def require(self,role,states):
        self.check()
        obs=self.observations.get(role)
        # Reuse only a recently confirmed frame, never one preceding a click.
        if (obs and obs['state'] in states and obs['stable']>=2
                and self.clock()-obs.get('captured_at',float('-inf'))<=.20):
            self.cache_hits+=1
            return obs
        return self.wait(role,set(states),timeout=8)

    def stable_number(self,role,region,states,fraction=False):
        previous=None
        for _ in range(4):
            # Consecutive numeric readings must come from distinct captures.
            obs=self.wait(role,set(states),timeout=8)
            value=self.read_ocr('number',obs['image'],region,fraction)
            if value==previous:return value
            previous=value
            self.pause(.12)
        raise RuntimeError('数字连续读取不一致：'+region)

    def pump_invite(self, obs=None):
        if not self.armed:return
        if obs is None:obs=self.capture('fighter')
        if obs['stable']<2:return
        if obs['state']=='lobby':
            self.accept_pending=False
            return
        if obs['state'] not in ('invite','invite_auto'):return
        # Do not click a transient invitation repeatedly while joining.
        if self.accept_pending:
            if self.clock()-self.last_accept>20:
                raise RuntimeError('打手接受邀请后仍未入队，已停止，请检查游戏提示。')
            return
        image=obs['image'];auto=obs['state']=='invite_auto'
        prefix='invite_auto' if auto else 'invite_first'
        if not self.read_ocr('exact_name',image,prefix+'_name',self.s.driver_name):
            raise RuntimeError('邀请者与配置的司机昵称不一致，未接受邀请。')
        if self.s.boss not in self.read_ocr('text',image,prefix+'_boss'):
            raise RuntimeError('邀请中的 Boss 与设置不一致，未接受邀请。')
        if auto and not self.auto_accept:
            self.tap('fighter','gear')
            self.auto_accept=True
            self.report('已点击自动接受；等待确认打手入队。')
        else:
            self.tap('fighter','accept')
        self.accept_pending=True
        self.last_accept=self.clock()

    def find_friend(self):
        tabs={'自动查找':('friends_tab','cross_tab'),
              '同区好友':('friends_tab',),'跨区好友':('cross_tab',)}[self.s.friend_scope]
        self.report('查找打手好友：'+self.s.friend_scope)
        for tab in tabs:
            self.require('driver',{'friends'})
            self.tap('driver',tab)
            previous=None;unchanged=0
            for page in range(35):
                if self.room_deadline and self.clock()>=self.room_deadline:
                    raise RuntimeError('查找好友超过房间等待时限。')
                obs=self.require('driver',{'friends'})
                point=self.read_ocr('friend',obs['image'],self.s.fighter_name)
                if point:
                    # Verify exact name again after selection; do not use list row index.
                    self.tap('driver',point)
                    selected=self.require('driver',{'friends'})
                    if not self.read_ocr('friend',selected['image'],self.s.fighter_name) or not self.v.friend_selected(selected['image'],point):
                        raise RuntimeError('未确认指定好友被选中，未发送邀请。')
                    self.tap('driver','invite')
                    self.report('已邀请指定打手：'+self.s.fighter_name)
                    return
                crop=cv2.cvtColor(obs['image'][280:790,650:1375],cv2.COLOR_BGR2GRAY)
                crop=cv2.resize(crop,(145,102))
                if previous is not None and np.mean(cv2.absdiff(crop,previous))<2.5:
                    unchanged+=1
                else:unchanged=0
                if unchanged>=2:break
                previous=crop
                w,h=obs['size'];self.check()
                coords=[round(1260*w/1920),round(730*h/1080),round(1260*w/1920),round(365*h/1080)]
                self.adb.run(['-s',self.s.driver,'shell','input','swipe',*map(str,coords),'450'])
                self.pause(.65)
        raise RuntimeError(self.s.friend_scope+'未找到指定打手（或到达滚动上限），请检查好友类型和昵称。')

    def new_team(self):
        self.armed=True
        self.accept_pending=False
        self.require('driver',{'boss'})
        self.verify_boss()
        self.tap('driver','help')
        obs=self.wait('driver',{'create'})
        if not self.v.has(obs['image'],'private_on'):
            self.tap('driver','private')
            obs=self.require('driver',{'create'})
            if not self.v.has(obs['image'],'private_on'):
                raise RuntimeError('未确认仅邀请权限。')
        self.tap('driver','create')
        obs=self.wait('driver',{'lobby'})
        self.room_deadline=self.clock()+150
        self.wait_empty_slot(obs)
        self.tap('driver','empty')
        self.wait('driver',{'friends'})
        self.find_friend()
        self.join_and_start()

    def wait_empty_slot(self, obs, timeout=8):
        # The creation toast overlays the plus icon while the lobby title
        # remains visible. Missing plus is uncertain, not an occupied slot.
        deadline=self.clock()+timeout
        consecutive=0
        announced=False
        while True:
            self.check()
            visible=obs['state']=='lobby' and self.v.has(obs['image'],'empty')
            consecutive=consecutive+1 if visible else 0
            if consecutive>=2:return obs
            if not visible and not announced:
                self.report('等待组队提示消失并确认邀请加号……')
                announced=True
            if self.clock()>=deadline:
                raise RuntimeError('等待邀请加号超时：提示可能仍在遮挡，或房间已有队友；未点击邀请或挑战。')
            self.pause(.15)
            obs=self.capture('driver')

    def join_and_start(self):
        deadline=min(self.clock()+75,self.room_deadline or float('inf'))
        while self.clock()<deadline:
            frames=self.capture_many(('driver','fighter'))
            driver=frames['driver']
            self.pump_invite(frames['fighter'])
            fighter=self.observations.get('fighter')
            if driver['state']=='lobby' and driver['stable']>=2 and fighter and fighter['state']=='lobby' and fighter['stable']>=2:
                if self.v.has(driver['image'],'empty'):
                    self.pause();continue
                if not self.read_ocr('exact_name',driver['image'],'member_name',self.s.fighter_name):
                    raise RuntimeError('司机房间中的队友昵称不是指定打手。')
                if not self.read_ocr('exact_name',driver['image'],'leader_name',self.s.driver_name):
                    raise RuntimeError('司机房间的队长昵称与设置不符。')
                self.armed=False
                self.tap('driver','challenge')
                # Must leave lobby: never keep clicking challenge.
                self.wait('driver',{'unknown','failure','success','ended','reward'},timeout=25)
                return
            self.pause()
        # Room has an automatic-start countdown: leave well before its 5-minute limit.
        if self.capture('driver')['state']=='lobby':self.tap('driver','back')
        raise RuntimeError('等待打手入队超时，已尝试离开房间。请检查是否有退出确认弹窗。')

    def verify_boss(self):
        image=self.require('driver',{'boss'})['image']
        name=self.read_ocr('text',image,'boss_name')
        if self.s.boss not in name:
            raise RuntimeError(f'Boss 名称不匹配：读到 {name!r}，期望 {self.s.boss}。')

    def set_quantity(self,kind,target):
        region=kind+'_quantity';states={kind}
        current=self.stable_number('driver',region,states)
        if not 1<=current<=999:raise RuntimeError('数量读数超出范围。')
        for _ in range(110):
            if current==target:return
            self.require('driver',states)
            self.tap('driver',kind+('_plus' if current<target else '_minus'))
            new=self.stable_number('driver',region,states)
            if new != current+(1 if current<target else -1):
                raise RuntimeError('数量按钮未按预期变化，可能达到上限或点击未生效。')
            current=new
        raise RuntimeError('数量调整超过步数上限。')

    def buy_stones(self,needed):
        obs=self.require('driver',{'summon'})
        self.tap('driver','summon_close')
        obs=self.wait('driver',{'map','boss'})
        if obs['state']=='boss':
            self.tap('driver','back');self.wait('driver',{'map'})
        self.tap('driver','shop');self.wait('driver',{'shop'})
        self.tap('driver','stone_exchange');self.wait('driver',{'buy'})
        available=self.stable_number('driver','buy_remaining',{'buy'})
        currency,_=self.stable_number('driver','currency',{'buy'},True)
        stock,capacity=self.stable_number('driver','stones',{'buy'},True)
        self.set_quantity('buy',1)
        price=self.stable_number('driver','buy_price',{'buy'})
        if price!=30:raise RuntimeError(f'鸣契石单价与样本不符（{price}），未购买。')
        n=purchase_plan(needed,available,currency,stock,capacity,self.s.max_buy-self.purchased,price)
        if n<=0:
            if stock<=0:
                raise RuntimeError('无法补充鸣契石：检查货币、周限购、库存容量及本次购买上限。')
            self.report('当前不能兑换，先使用已有鸣契石。')
            self.check()
            self.adb.close_buy(self.s.driver) if hasattr(self.adb,'close_buy') else self.adb.run(['-s',self.s.driver,'shell','input','keyevent','4'])
            self.wait('driver',{'shop'})
            self.tap('driver','back');self.wait('driver',{'map'})
            self.tap('driver',self.v.config['bosses'][self.s.boss])
            state=self.wait('driver',{'summon','boss'})['state']
            if state=='boss':
                self.verify_boss();self.tap('driver','summon_open');self.wait('driver',{'summon'})
            return
        self.set_quantity('buy',n)
        total=self.stable_number('driver','buy_price',{'buy'})
        if total!=n*price:raise RuntimeError('兑换总价与数量不一致，未购买。')
        self.report(f'司机兑换鸣契石 {n} 个，消耗 {total}。')
        self.tap('driver','buy_confirm')
        # Never repeat purchase when result is uncertain.
        self.wait('driver',{'shop'},timeout=20)
        after,_=self.stable_number('driver','stones',{'shop'},True)
        if after-stock!=n:raise RuntimeError('兑换后库存变化未确认，已停止，不重复购买。')
        self.purchased+=n
        self.tap('driver','back');self.wait('driver',{'map'})
        self.tap('driver',self.v.config['bosses'][self.s.boss])
        state=self.wait('driver',{'summon','boss'})['state']
        if state=='boss':
            self.verify_boss();self.tap('driver','summon_open');self.wait('driver',{'summon'})

    def ensure_boss(self):
        obs=self.require('driver',{'map','boss','summon'})
        if obs['state']=='map':
            self.tap('driver',self.v.config['bosses'][self.s.boss])
            obs=self.wait('driver',{'boss','summon'})
        if obs['state']=='boss':
            self.verify_boss()
            remaining,_=self.stable_number('driver','remaining',{'boss'},True)
            if remaining>0:return
            self.tap('driver','summon_open');self.wait('driver',{'summon'})
        # Identity must also match before spending stones.
        name=self.read_ocr('text',self.require('driver',{'summon'})['image'],'boss_name')
        if self.s.boss not in name:raise RuntimeError('召唤窗口的 Boss 与所选目标不符：'+name)
        stock,capacity=self.stable_number('driver','summon_stones',{'summon'},True)
        target,needed=summon_plan(self.s.batch,self.s.rounds-self.completed,stock)
        if needed and self.s.buy and self.purchased<self.s.max_buy:
            self.buy_stones(needed)
            stock,capacity=self.stable_number('driver','summon_stones',{'summon'},True)
        n=min(target,stock)
        if n<=0:raise RuntimeError('鸣契石不足，且无法继续补充。')
        self.set_quantity('summon',n)
        self.report(f'召唤 {self.s.boss} × {n}')
        self.tap('driver','summon_confirm')
        obs=self.wait('driver',{'map','boss'},timeout=25)
        if obs['state']=='map':
            self.tap('driver',self.v.config['bosses'][self.s.boss]);self.wait('driver',{'boss'})
        self.verify_boss()
        remaining,_=self.stable_number('driver','remaining',{'boss'},True)
        if remaining<=0:raise RuntimeError('召唤后未确认有可挑战的 Boss，不重复召唤。')

    def settle(self):
        deadline=self.clock()+600
        roles=('driver',) if self.s.play_mode=='单人模式' else ('driver','fighter')
        reward_seen={role:False for role in roles}
        done={role:False for role in roles}
        last_action={'driver':('',0),'fighter':('',0)}
        # Keep per-stage budgets across transient unknown frames/state flicker.
        continuation={}
        success_clicks=0
        success_started=None
        self.outcome=None
        while self.clock()<deadline:
            frames=self.capture_many(role for role in roles if not done[role])
            parallel_done=set()
            if len(frames)==2 and all(obs['state'] in ('reward','ended') and obs['stable']>=2
                    and (role,obs['state']) not in continuation for role,obs in frames.items()):
                self.parallel_continue()
                for role,obs in frames.items():
                    if obs['state']=='reward':reward_seen[role]=True
                    now=self.clock()
                    continuation[(role,obs['state'])]=[1,now,now]
                    last_action[role]=(obs['state'],now)
                    parallel_done.add(role)
            for role in roles:
                if done[role] or role in parallel_done:continue
                obs=frames[role];state=obs['state']
                if obs['stable']<2:continue
                destinations={'map','boss'} if self.s.play_mode=='单人模式' else {'map','boss','reinvite','lobby'}
                if reward_seen[role] and state in destinations:
                    done[role]=True;continue
                if role=='driver' and state=='success':
                    # Entry animations may swallow the first tap. Retry only
                    # after fresh, stable recognition of this exact screen.
                    self.outcome='success'
                    if success_started is None:success_started=self.clock()
                    if self.clock()-success_started>8:
                        raise RuntimeError('结契成功页点击后未退出，已停止；请查看诊断截图。')
                    if success_clicks<4 and (success_clicks==0 or self.clock()-last_action[role][1]>=1):
                        point=(1700,1030) if success_clicks%2==0 else (750,1000)
                        self.tap(role,point)
                        success_clicks+=1
                        last_action[role]=(state,self.clock())
                        self.report(f'结契成功：点击底部空白处继续（{success_clicks}/4）。')
                    continue
                key=None
                if role=='driver' and state=='failure' and self.v.has(obs['image'],'abandon'):
                    self.outcome='failure';key='abandon'
                elif state=='ended':key='blank'
                elif state=='reward':
                    reward_seen[role]=True;key='blank'
                if key:
                    if state in ('reward','ended'):
                        # Each retry needs two fresh matching observations after
                        # the previous tap. Never retry against an unknown frame
                        # or a map/Boss page; never start the next round here.
                        budget=continuation.get((role,state))
                        now=self.clock()
                        if budget:
                            count,first,last=budget
                            if now-first>25:
                                raise RuntimeError(f'{role} {state} 页面点击 {count} 次后仍未退出，已停止；请查看诊断截图。')
                            if count>=4 or now-last<1.5:
                                continue
                        else:
                            count,first=0,now
                        point='blank' if count%2==0 else (750,1000)
                        self.tap(role,point)
                        continuation[(role,state)]=[count+1,first,self.clock()]
                        last_action[role]=(state,self.clock())
                        label='奖励结算' if state=='reward' else '战斗结束'
                        self.report(f'{role} {label}：点击空白处继续（{count+1}/4）。')
                    else:
                        prior,when=last_action[role]
                        if prior==state:
                            if self.clock()-when>25:
                                raise RuntimeError(f'{role} 点击后仍停在 {state}，未重复点击。')
                            continue
                        self.tap(role,key);last_action[role]=(state,self.clock())
            if all(done.values()):
                if self.outcome is None:raise RuntimeError('没有观察到司机结契结果，无法确定下一轮邀请状态。')
                self.completed+=1
                if self.outcome=='success':
                    self.successes+=1;self.auto_invite=False;self.auto_accept=False
                self.report(f'已完成 {self.completed}/{self.s.rounds} 场；结契成功 {self.successes} 只；已购买 {self.purchased} 个鸣契石。')
                self.performance_report()
                return
            self.pause(.18)
        raise RuntimeError('战斗或结算等待超过 10 分钟，任务停止。')

    def repeat_team(self):
        obs=self.wait('driver',{'reinvite','lobby'},timeout=30)
        if obs['state']=='reinvite':
            if not self.v.has(obs['image'],'check_on'):
                if not self.v.has(obs['image'],'check_off'):raise RuntimeError('默认邀请复选框状态不明。')
                self.tap('driver','checkbox')
                obs=self.require('driver',{'reinvite'})
                if not self.v.has(obs['image'],'check_on'):raise RuntimeError('默认邀请勾选未生效。')
            self.auto_invite=True
            self.tap('driver','confirm')
        self.armed=True;self.accept_pending=False
        self.room_deadline=self.clock()+75
        self.join_and_start()

    def diagnostics(self,error):
        stamp=time.strftime('%Y%m%d-%H%M%S')
        folder=self.diagnostic_dir/stamp
        folder.mkdir(parents=True,exist_ok=True)
        for role,obs in self.observations.items():
            png=obs['png']
            if png is None:
                ok,encoded=cv2.imencode('.png',obs['image'])
                if not ok:raise RuntimeError('诊断截图编码失败')
                png=encoded.tobytes()
            (folder/(role+'.png')).write_bytes(png)
        (folder/'error.txt').write_text(str(error)+'\n'+json.dumps({'completed':self.completed,'outcome':self.outcome,'states':{r:o['state'] for r,o in self.observations.items()}},ensure_ascii=False,indent=2),encoding='utf8')
        self.report('诊断截图已保存：'+str(folder))

    def run(self):
        try:
            self.adb.connect(self.s.driver);self.check()
            if self.s.play_mode=='双人模式':
                self.adb.connect(self.s.fighter);self.check()
                self.require('fighter',{'map'})
            self.require('driver',{'map','boss'})
            self.report('开始逢魔之原'+self.s.play_mode+'任务。')
            while self.completed<self.s.rounds:
                self.check()
                if self.s.play_mode=='单人模式':
                    self.ensure_boss()
                    self.require('driver',{'boss'})
                    self.verify_boss()
                    # Boss-page challenge differs from the team-room button.
                    self.tap('driver',(1785,925))
                    self.wait('driver',{'unknown','failure','success','ended','reward'},timeout=25)
                elif self.outcome=='failure':self.repeat_team()
                else:
                    self.ensure_boss();self.new_team()
                self.settle()
            obs=self.capture('driver')
            if obs['state']=='reinvite':
                self.require('driver',{'reinvite'});self.tap('driver','reinvite_cancel')
            elif obs['state']=='lobby':
                self.require('driver',{'lobby'});self.tap('driver','back')
            self.report('已达到目标场数，任务完成。')
        except Stopped as exc:
            self.report(str(exc))
        except Exception as exc:
            self.report('任务已停止：'+str(exc))
            self.diagnostics(exc)
            # Leave a known room on errors before its automatic-start countdown.
            # A user's Stop request sends no additional clicks.
            if not self.cancel.is_set():
                try:
                    obs=self.capture('driver')
                    if obs['state']=='friends':
                        self.tap('driver',(757,864))
                        obs=self.wait('driver',{'lobby'},timeout=5)
                    if obs['state']=='lobby':
                        self.tap('driver','back')
                        self.report('已请求离开队伍；若游戏弹出退出确认，请手动处理。')
                except Exception:
                    pass
            raise
