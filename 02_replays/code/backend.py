"""Existing Match interface backed by one isolated SoloStone process per game."""
import atexit,copy,json,queue,subprocess,threading,weakref
import os
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parent
DOTNET=os.environ.get('SOLOSTONE_DOTNET', 'dotnet')
DLL=ROOT.parents[1]/'01_engine/runtime/Bridge.dll'
LIVE=weakref.WeakSet()

class Bridge:
    def __init__(self, dll=DLL, timeout=40):
        (ROOT/'local').mkdir(exist_ok=True)
        self.log=(ROOT/'local/engine.log').open('a',encoding='utf-8')
        self.process=subprocess.Popen([str(DOTNET),str(dll)],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=self.log,text=True,encoding='utf-8',bufsize=1,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.responses=queue.Queue();responses=self.responses;stream=self.process.stdout
        self.timeout=timeout
        def collect():
            try:
                for line in stream:responses.put(line)
            finally:responses.put(None)
        threading.Thread(target=collect,daemon=True).start()
        self.finalizer=weakref.finalize(self,Bridge.dispose,self.process,self.log)
        LIVE.add(self)
    @staticmethod
    def dispose(process,log):
        if process.poll() is None:
            process.terminate()
            try:process.wait(timeout=3)
            except subprocess.TimeoutExpired:process.kill()
        log.close()
    def close(self):self.finalizer()
    def send(self,payload):
        if self.process.poll() is not None:raise RuntimeError('SoloStone 已停止，请重新开局；详情见引擎日志')
        self.process.stdin.write(json.dumps(payload)+'\n');self.process.stdin.flush()
        try:line=self.responses.get(timeout=self.timeout)
        except queue.Empty:self.close();raise RuntimeError('SoloStone 结算超时，已停止本局；请重新开局')
        if line is None:raise RuntimeError('SoloStone 进程退出，请查看引擎日志')
        result=json.loads(line)
        if not result.get('ok'):raise ValueError(result.get('error','引擎操作失败'))
        return result['state']

@atexit.register
def shutdown():
    for bridge in list(LIVE):bridge.close()

NAMES=None
ASSEMBLE_PARTS={r['dbfId']:r for r in json.loads((ROOT.parent/'data/assemble-components.json').read_text('utf-8'))['records']}
ASSEMBLE_BY_ID={r['id']:r for r in ASSEMBLE_PARTS.values()}
POWER_ALIASES={'CS1h_001':'HERO_09bp','CS2_017':'HERO_06bp','CS2_034':'HERO_08bp',
 'CS2_049':'HERO_02bp','CS2_056':'HERO_07bp','CS2_083b':'HERO_03bp',
 'CS2_101':'HERO_04bp','CS2_102':'HERO_01bp','DS1h_292':'HERO_05bp'}
def translated(card):
    global NAMES
    if card is None:return None
    if NAMES is None:
        NAMES={r['id']:r for r in json.loads((ROOT.parent/'data/card-rule-normalized.json').read_text('utf-8'))['records']}
    row=NAMES.get(card['id'])
    if card['id'] not in NAMES:
        import catalog
        item=catalog.detail(POWER_ALIASES.get(card['id'],card['id']))
        row={'name':item['name'],'original_text':item.get('text','')} if item else None
        NAMES[card['id']]=row
    if row:
        card['name']=row['name']
        # Dynamic assembled text must remain the engine's combined definition.
        if not card.get('assembled'):card['text']=row['original_text']
    if card.get('assembled'):
        _,first,second=card['assembleRecipe']
        top,bottom=ASSEMBLE_PARTS.get(first),ASSEMBLE_PARTS.get(second)
        if top and bottom:card['text']=top['firstHalf']+bottom['secondHalf']
        option=card.get('assembleOption')
        if option and (part:=ASSEMBLE_BY_ID.get(option['donor'])):
            option['name']=part['name'];option['text']=part['secondHalf' if option['half'] else 'firstHalf']
    card['baseText']=card['text']
    card['limitedPool']=card['id'] in LIMITED
    card['ruleLimitations']=[LIMITED[card['id']]] if card['id'] in LIMITED else []
    card['rulePolicy']=POLICIES.get(card['id'])
    return card

POLICIES={'JAIL_515': '已按用户确认：每次暗影轮次施放最多执行 50 次伤害。', 'EDR_464': '2026-11-18 用户人工确认并已修正：与地母同时适用共两次；两次之间不检查死亡。', 'BE_337': '2026-11-18 用户人工确认：泰兰德与地母效果同时适用时，总共施放两次。', 'JAIL_446': '2026-11-18 用户人工确认：同回合再次触发萨安娜战吼，刷新已使用的第二英雄技能使用次数。', 'BE_997': '2026-11-18 用户人工确认：同类来源互相排除；我方两个熊猫人、对方没有时，正常抽牌使双方各额外获得两张法术（手牌空间足够）。', 'EDR_780': '2026-11-18 用户人工确认：打出血蓟幻术师占满第七格、无法召唤复制体时，本体不会被标记为受伤即死的幻象。', 'TLC_231': '2026-11-18 用户人工确认：班纳布斯的故事抽到攻击力至少5的随从但被烧毁时，不获得护甲。', 'CATA_615': '2026-11-18 用户人工确认：吉恩减费后的英雄技能被替换时，新技能使用自身费用，不继承1费。'}
POLICIES.update({
 'BE_EVENT_103':'盗宝邪魔：绑定本次实际抽入手牌的两个实体，使用一张结算后弃掉仍在原手牌驻留记录中的另一张；源随从离场不取消。已检查独立同名牌、烧牌、存档及克隆。固定随机生成池本轮不扩充。',
 'JAIL_802':'1118 人工确认：自身战吼变为无战吼随从或回手均不获得 +1/+1；已加结算时资格检查。',
 'TIME_017':'1118 项目约定：沿用 GVG_079 强袭坦克（7/7 圣盾），不声明官方身份已核实。',
 'EDR_847p':'1118 项目约定：只用 EDR_847pt2 基础外观，不处理外观阶段；数值仍随灌注成长。',
})
LIMITED={
 'BE_004':'已接入原项目 14 张拉夏视频成员；正式服完整名单和权重仍待核实。',
}
from standard_assemble_manifest import SOURCES as ASSEMBLE_SOURCES
for cid in ASSEMBLE_SOURCES:
    LIMITED[cid]='253 个组件及 80 条视频禁配已接入。事件发现可手选、存档恢复和精确克隆；对手回合随机。恢复会从当前动作检查点确定性重放，需相同引擎/卡池，不支持选择中途重新播种随机数。正式服完整池及权重未确认。'

class Match:
    def __init__(self,seed=42,decks=None):
        import decks as deck_api
        from standard_support import HEROES
        chosen=[deck_api.require(d) for d in (decks or [deck_api.preset('MAGE'),deck_api.preset('WARRIOR')])]
        self.seed=int(seed)%2147483647;self.bridge=Bridge()
        try:self.raw=self.bridge.send({'command':'new','seed':self.seed,'decks':[
            {'hero':HEROES[d['heroClass']][1],'name':HEROES[d['heroClass']][0],'cards':d['cards'],
             'sideboards':d.get('sideboards',{})} for d in chosen]})
        except: self.bridge.close();raise
        self.game=SimpleNamespace(players=[SimpleNamespace(entity_id=p['entity']) for p in self.raw['players']])
        self.names={p['entity']:HEROES[d['heroClass']][0] for p,d in zip(self.raw['players'],chosen)}
    @property
    def revision(self):return self.raw['revision']
    @property
    def events(self):return self.state()['events']
    @property
    def over(self):return self.raw['over']
    def act(self,index,revision):
        if type(index) is not int or type(revision) is not int:raise ValueError('操作序号和版本必须为整数')
        try:self.raw=self.bridge.send({'command':'act','index':index,'revision':revision})
        except ValueError:
            self.raw=self.bridge.send({'command':'state'});raise
        return self.state()
    def save_local(self,clone=False):
        return self.bridge.send({'command':'clone' if clone else 'save'})
    def load_local(self,save_id):
        self.raw=self.bridge.send({'command':'load','saveId':save_id})
        self.seed=self.raw['seed']
        self.game=SimpleNamespace(players=[SimpleNamespace(entity_id=p['entity']) for p in self.raw['players']])
        self.names={p['entity']:p['name'] for p in self.raw['players']}
        return self.state()
    def state(self,viewer=None):
        s=copy.deepcopy(self.raw);s['viewer']=viewer
        recipient=viewer if viewer is not None else s['current']
        if recipient!=s['current']:s['actions']=[]
        for p in s['players']:
            p['name']=self.names[p['entity']]
            if not p['hero']['id'].startswith('HERO_11') and not p['secondaryPower']:p['corpses']=None
            own=p['entity']==recipient
            if not own:p['hand']=[];p['secrets']=[]
            for c in [p['hero'],p['power'],p['secondaryPower'],p['weapon'],*p['hand'],*p['field'],*p['secrets']]:
                if c:
                    translated(c)
                    if not own and c.get('illusionStatus'):c['illusionStatus']='unknown'
        if s['choice']:
            if s['choice']['player']!=recipient:s['choice']['cards']=[];s['choice']['baseCard']=None
            else:
                s['choice']['cards']=[translated(c) for c in s['choice']['cards'] if c]
                if s['choice'].get('baseCard'):s['choice']['baseCard']=translated(s['choice']['baseCard'])
        s['events']=[{'turn':e['turn'],'kind':'secret','label':'设置一个奥秘'} if e.get('_secretOwner') not in (None,recipient)
                     else {k:v for k,v in e.items() if not k.startswith('_')} for e in s['events']]
        s['backendNotice']='SoloStone 后端 · 标准卡池固定快照 · 卡牌实现待试玩'
        if s.get('faulted'):s['backendNotice']='本局结算异常，已停止操作；请导出记录并重新开局'
        return s
