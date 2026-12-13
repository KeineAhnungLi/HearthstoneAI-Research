"""SoloStone local match host. Only already-projected observations cross the decision boundary."""
import os,sys,time,json,re,sqlite3
from pathlib import Path
from collections import Counter
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"07_evaluation/swiss"))
import match as m
from ai_contract import EngineSession
import torch
from contextlib import closing
OP='dh-v6-refit-fixed'
def persist(path,data):
    for attempt in range(120):
        try:
            m.save(path,data)
            return
        except PermissionError:
            if attempt==119:raise
            time.sleep(.05)
DECK=['dh-ppo-b-20032','m24','old-blood-c21bc8aea3cb']
SUITES=['DH','M','K']
SEEDS=[7271413,7271414,7271415]
R=m.load(m.HOME/'frozen.json')['entrants']
with closing(sqlite3.connect((m.BUILD/'data/catalog.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
    DB={x['id']:x for blob, in db.execute('select data from cards')for x in [json.loads(blob)]}
def nm(k):
    return DB.get(k,{}).get('name') or k or '?'
def cardtext(k,alt=''):
    return re.sub(r'<[^>]+>|\[x\]|_|\n|\$','',DB.get(k,{}).get('text')or alt or '').strip()
def caption(c):
    k=c.get('id','')
    return DB.get(k,{}).get('name')or c.get('name')or k
def projection(v,legacy=False):
    c=v['context'];es={a['ref']:a for a in c['entities']}
    def public_name(e):
        if legacy:return caption(e)
        return {'CATA_489':'奥术涌流·完整','CATA_489t':'奥术涌流·单体裂片','CATA_489t2':'奥术涌流·群体裂片'}.get(e.get('id'),caption(e))
    def tag(ref):
        if not ref:return ''
        e=es.get(ref,{})
        return ref+('敌' if e.get('owner')=='opponent'else '')+public_name(e)
    fields='taunt shield frozen dormant elusive prepared preparing rush charge windfury lifesteal poisonous reborn silenced exhausted'.split()
    def show(e):
        ref=e['ref'];z=e['zone']
        h=e.get('health')
        stats=(str(e.get('atk')or 0)+'/'+str(h)) if h is not None else ''
        if e.get('armor'):stats+='+'+str(e['armor'])+'甲'
        if e.get('durability') is not None:stats+=str(e.get('atk')or 0)+'/'+str(e['durability'])+'耐'
        if e.get('spellpower'):stats+='法强'+str(e['spellpower'])
        if e.get('objectiveRemaining')!=None:stats+='剩'+str(e['objectiveRemaining'])
        if z in ('hand','offer','power','secondaryPower'):stats=str(e.get('cost'))+'费'+stats
        return tag(ref)+' '+stats+' ' +' '.join(k for k in fields if e.get(k))
    sides=[]
    for p in c['players']:
        side=p['side']
        line=f"{'我' if side=='self' else '敌'} {p['mana']}/{p['maxMana']}费 手牌{p['handCount']} 库{p['deck']} 残骸{p.get('corpses',0)} 奥秘{p['secretCount']}"
        for zone in dict.fromkeys(e['zone'] for e in es.values() if e['owner']==side):
            group=[e for e in es.values()if e['owner']==side and e['zone']==zone]
            assert not (side=='opponent' and zone in ('hand','deck','secret','offer'))
            line+=' '+zone+'['+'|'.join(show(e).strip()for e in group)+']'
        sides.append(line)
    texts={(caption(e) if legacy else tag(e['ref'])):cardtext(e.get('id'),e.get('text')) for e in es.values() if e.get('text') or cardtext(e.get('id'))}
    options=[]
    for j,a in enumerate(v['legal_actions']):
        assert v['legal_mask'][j]
        item=a['kind']
        if item=='mulligan':item='换掉' if a['selected']else '全留'
        if a.get('source'): item+=' '+tag(a['source'])
        if a.get('target'):item+=' → '+tag(a['target'])
        if a.get('selected'):item+=' '+','.join(map(tag,a['selected']))
        if a.get('branch')is not None:item+=' 分支'+str(a['branch'])
        if a.get('placement')is not None:item+=' 位置'+str(a['placement'])
        options.append({'action_id':str(j),'move':item})
    hist=[f"{a['turn']}{'我' if a['side']=='self' else '敌'}{a['kind']}"+(nm(a.get('card')) if a.get('card') else '') for a in c['history'][-14:]]
    public=dict(turn=(c['turn']+1)//2,phase=c['phase'],state=sides,text=texts,history=hist,
                starting_list=[nm(x['id'])+'×'+str(x['count'])for x in c['knownDeck']])
    return dict(public=public,options=options)
class Game:
    def __init__(self,name,h,folder):
        self.folder=folder;self.h=h;self.name=name;self.slot=SUITES.index(name)
        self.me=DECK[self.slot];self.seed=SEEDS[self.slot]
        self.order=[self.me,OP] if h==0 else [OP,self.me]
        self.dest=folder/(name+'.json')
        self.br=m.engine();self.ss=EngineSession(self.br)
        self.bot,_,_=m.seated(OP);self.tool=m.adapter(R[OP])
        self.known=[m.arena.bound(None,R[k]['hero'],R[k]['cards'])[2] for k in self.order]
        self.raw=self.br.send(dict(command='new',decks=[m.newdeck(R[k])for k in self.order],seed=self.seed))
        self.seats={p['entity']:i for i,p in enumerate(self.raw['players'])}
        self.out=dict(seed=self.seed,deck=self.me,seat=h,opening=m.digest([[c.get('id') for c in p['hand']] for p in self.raw['players']]),opponent=OP,trace=[])
        self.prior=m.load(self.dest)['trace']if self.dest.exists()else []
        self.pending=None
    def advance(self,answer=None):
        while not self.raw['over']:
            raw=self.raw;trace=self.out['trace'];step=len(trace)
            assert len(trace)<700 and raw['ruleset']==m.RULE and not raw['faulted']
            i=self.seats[raw['current']]
            obs=self.ss.observe(snapshot=raw);assert not obs['turn_layer']['context_limitations']
            v=m.arena.project(obs['input'],self.known[i]);acts=v['legal_actions'];c=v['context']
            if c['phase']!='mulligan':self.out.setdefault('astra_first',self.seats[raw['turnOwner']]==self.h)
            x=projection(v,legacy=self.folder.name.startswith('side'))
            hashv=m.digest(v)
            moved=False
            if i==self.h:
                if len(acts)==1:reply={'index':0,'source':'forced','why':'唯一合法动作'}
                elif step<len(self.prior):
                    assert self.prior[step]['digest']==hashv
                    reply=self.prior[step]['reply']
                elif answer is not None:
                    reply=answer;answer=None
                else:
                    self.pending=x
                    return x
            else:
                if len(acts)==1:p={'action_index':0,'action':acts[0],'ranking':[dict(action_index=0,probability=1.)],'deck_fingerprint':self.bot.deck.get('fingerprint','')}
                else:p=self.bot.choose(v)
                oo=dict(input=v,schema_version=1,turn_layer=dict(context_limitations=[]))
                from dh_search_adapter import preview_for
                method=R[OP]['adapter']
                if self.tool is None:selected=dict(index=p['action_index'],reason='model')
                elif method in ('druid','dh-search'):
                    if method=='druid':from druid_adapter import preview_for
                    selected=self.tool.choose(oo,p,preview=preview_for(self.br,raw,self.known[i]),runner=self.bot)
                else:selected=self.tool.choose(oo,p)
                reply=dict(index=int(selected['index']),source='V6',why=selected['reason'],base=int(p['action_index']))
                moved=True
            j=reply['index'];assert 0<=j<len(acts) and v['legal_mask'][j]
            if step<len(self.prior):assert self.prior[step]['digest']==hashv and self.prior[step]['reply']['index']==j
            row=dict(half=raw['turn'],side='Astra' if i==self.h else 'V6',digest=hashv,reply=reply,
                     move=x['options'][j]['move'],**x)
            self.raw=self.br.send(dict(command='act',revision=raw['revision'],index=j))
            if moved and hasattr(self.tool,"observe"):self.tool.observe(oo,j)
            trace.append(row)
            if step>=len(self.prior):persist(self.dest,self.out)
        assert not self.raw['faulted'] and answer is None
        self.out['result']=self.raw['players'][self.h]['result'];self.out['last']=self.raw['turn']
        persist(self.dest,self.out);self.br.close();self.pending=None
        print(self.name,self.h,self.out['result'],len(self.out['trace']),flush=True)
    def done(self):return 'result'in self.out
def run(host):
    folder=HERE/host;folder.mkdir(exist_ok=True)
    games=[Game(name,int(host[-1]),folder)for name in SUITES]
    try:
        for g in games:g.advance()
        while True:
            waiting={g.name:g.pending for g in games if not g.done()}
            token='.'.join(str(len(g.out['trace'])) for g in games)
            for attempt in range(120):
                try:
                    m.save(folder/'turn.json',{'turn':token,'tables':waiting})
                    break
                except PermissionError:
                    if attempt==119:raise
                    time.sleep(.05)
            if not waiting:return
            print(host,token,flush=True)
            f=folder/(token+'.play')
            while not f.exists():time.sleep(.18)
            answers=m.load(f)
            for g in games:
                if g.name in answers:g.advance(answers[g.name])
    finally:
        for g in games:
            if not g.done():g.br.close()
def controls():
    for q,name in enumerate(SUITES):
        for h in (0,1):
            me=DECK[q];order=[me,OP] if h==0 else [OP,me]
            g=m.match_game(order,SEEDS[q]);m.save(HERE/'control'/f'{name}{h}.json',g)
            print(name,h,g['first'],g['winner'],flush=True)
if __name__=='__main__':
    m.init(R)
    with torch.inference_mode():
        if sys.argv[1]=='control':controls()
        else:run(sys.argv[1])
