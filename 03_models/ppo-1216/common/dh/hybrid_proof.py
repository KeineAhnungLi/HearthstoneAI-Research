"""Tactical proof search. Hand-written priorities generate hypotheses only.
The original, unmodified r302 engine must prove every continuation. Unknown branches
do not vote. Never commit a path index without matching the current public input."""
from collections import Counter
from tempo_search import public,panels,describe,digest,cn

FACE={'EDR_814':2,'JAIL_892':4,'TLC_630t':2,'TLC_902':4,'BE_013':24,'BE_014':6,
      'EDR_810':4,'EDR_817':2,'JAIL_446':3,'JAIL_441':1,'CATA_190h':5}
def live(xs):
    return [c for c in xs if c.get('type')=='MINION' and not c.get('dormant') and (c.get('health') or 0)>0]
def life(c):return c['health']+(c.get('armor') or 0)
def token(v,i):
    a=v['legal_actions'][i];e={x['ref']:x for x in v['context']['entities']}
    if a['kind']=='choose':return '选 '+' / '.join(cn(e[x]['id']) or e[x]['id'] for x in a['selected'])
    return describe(v,a)
def move(v,i):
    return (digest(v),v['legal_actions'][i]['key'],token(v,i))
def match(v,m):
    if digest(v)!=m[0]:return None
    hit=[i for i,a in enumerate(v['legal_actions']) if a['key']==m[1]]
    return hit[0] if len(hit)==1 else None
def unique(v):
    # Keep one placement when position is a heuristic duplicate. Different
    # cards/targets, outcast positions, choose-one branches remain distinct.
    seen=set()
    for i,a in enumerate(v['legal_actions']):
        k=(a['kind'],a['source'],a['target'],a.get('branch'),tuple(a['selected']))
        if k not in seen:
            seen.add(k);yield i,a

def worth(v):
    ctx=v['context']
    if ctx['phase']=='mulligan' or ctx['activeSide']!='self':return False
    e,p,b=panels(ctx)
    us,them=p['self'],p['opponent']
    if them.get('secretCount'):return False
    target=life(e[them['hero']])
    # Scheduling proxy, never a proof of impossibility.
    attack=sum(x['atk']*(2 if x.get('windfury') else 1) for x in live(b['self']) if not x.get('frozen'))
    attack+=max(e[us['hero']]['atk'],e.get(us.get('weapon'),{}).get('atk',0))
    attack+=sum(2 for x in live(b['self']) if x['id']=='EDR_810t')
    best={}
    for _,a in unique(v):
        x=e.get(a['source'],{});cid=x.get('id')
        if a['kind']=='hero_power':attack+=5 if cid=='CATA_190p' else 3 if cid=='JAIL_446hp' else 1
        if a['kind']=='choose' and any(e[ref]['id'] in ('BE_013t1','BE_013t2') for ref in a['selected']):attack+=6
        if a['kind']=='play':
            n=FACE.get(cid,0)
            if x['type']=='WEAPON':n+=x['atk']+(6 if cid=='BE_771' else 1)
            if x.get('charge') or cid=='CORE_BT_187':n+=x['atk']
            best[a['source']]=n
    return target<=attack+sum(best.values())+1

def order(v):
    ctx=v['context'];e,p,b=panels(ctx)
    us,them=p['self'],p['opponent']
    mine=e[us['hero']];hp=life(e[them['hero']])
    foes=live(b['opponent']);friends=live(b['self'])
    attackers=[x for x in friends if not (x.get('frozen') or x.get('exhausted')) and x['atk']>0]
    wall=any(x.get('taunt') for x in foes)
    attacks=sum(x['atk'] for x in attackers)
    weapon=e.get(us.get('weapon'),{})
    ready=not mine['frozen'] and not mine.get('attacksThisTurn')
    hold_lash=ready and (weapon.get('id')=='BE_771' or any(e[k]['id']=='BE_771' and e[k]['cost']<=us['mana'] for k in us['hand']))
    try_buff=hold_lash and len(attackers)>=2 and bool(foes) and attacks+6>=hp and attacks<hp
    actions=[]
    for i,a in unique(v):
        kind=a['kind'];x=e.get(a['source'],{});cid=x.get('id')
        dest=e.get(a['target'],{});face=a['target']==them['hero'];w=-1
        if kind=='attack' and face:
            if x['atk']>=hp:w=2000
            elif x['zone']=='field':w=(120 if try_buff else 810)+x['atk']
            elif ready:w=590 if weapon.get('id')=='BE_771' else 255
        elif kind=='attack' and dest.get('taunt'):w=350-min(12,abs(x['atk']-dest['health']))
        elif kind=='hero_power':
            if cid=='JAIL_446hp' and dest in attackers:w=950
            elif face:w=630
            elif not dest and (cid not in ('HERO_10bp','CATA_190p') or ready):w=605
        elif kind=='play':
            if face:w=1250 if (x.get('id') in ('TLC_630t','EDR_814') and hp<=2) else 785
            elif dest.get('taunt') and dest['owner']=='opponent':w=337
            elif cid=='JAIL_446' and attackers and (us.get('corpses') or 0)>=3:w=910
            elif x.get('type')=='WEAPON' and ready:
                if weapon.get('id')=='TLC_EVENT_402' or x['atk']>weapon.get('atk',0) or cid=='BE_771':
                    w=700+min(5,x['atk'])
            elif cid=='CATA_190h' and ready:w=736
            elif cid in ('BE_013','BE_014','TLC_902','EDR_810','EDR_817'):w=655
            elif cid in ('CORE_BT_187','BT_187') or x.get('charge'):w=860 if wall else 560
            elif cid=='JAIL_441' and us['mana']>=x['cost']+2 and dest.get('health',0)>0:w=300
            elif cid=='GAME_005':w=90
            elif a.get('branch')=='EDR_820b' and (foes or wall):w=100
        elif kind=='choose' and len(a['selected'])==1:
            z=e[a['selected'][0]]
            if z['id']=='BE_013t1':w=1000 if not foes else 660
            elif z['id']=='BE_013t2' and attackers:w=950
            elif z['id']=='BE_013t3' and wall:w=735
            elif z['id'].startswith('CATA_190t'):w={'CATA_190t12':750,'CATA_190t11':740,'CATA_190t10':700}.get(z['id'],100)
            elif z.get('taunt') and z['owner']=='opponent':w=750
            elif z['zone']=='offer' and z['id'].startswith('JAIL_458t'):w=600
        elif kind=='end_turn' and any(x['id']=='EDR_810t' for x in friends) and hp<=4:w=210
        if w>0:actions.append((-w,i))
    return [i for _,i in sorted(actions)]

class Proof:
    """A success is an AND over random outcomes and an OR over legal actions.
    A public observation must map to the same decision on all matching branches."""
    def __init__(self,b,s,limit=28):
        self.b=b;self.rev=s['revision'];self.actor=s['current'];self.turn=s['turn'];self.limit=limit
        self.calls=0;self.cuts=Counter();self.seen=set()
    def prove(self,v):
        if not worth(v):return None
        return self._node(v,(),())
    def _node(self,v,path,tape):
        if len(path)>=12 or self.calls>=self.limit:return None
        for i in order(v):
            if self.calls>=self.limit:break
            plan=self._edge(path+(i,),tape)
            if plan is not None:
                k,action,label=move(v,i)
                if k in plan and plan[k][1]!=action:continue
                return {k:(k,action,label),**plan}
        return None
    def _edge(self,path,tape):
        if self.calls>=self.limit:return None
        self.calls+=1
        r=self.b.send(dict(command='ai_turn_preview',revision=self.rev,path=path,randomChoices=tape))
        status=r['status']
        if status=='win':return {}
        if status=='chance':
            n=r['bound']
            if n>3 or len(tape)>=3 or n>self.limit-self.calls:
                self.cuts['chance_limit']+=1;return None
            union={}
            for j in range(n):
                child=self._edge(path,tape+(j,))
                if child is None or any(k in union and union[k][1]!=m[1] for k,m in child.items()):return None
                union.update(child)
            return union
        if status!='progress':
            self.cuts[r.get('reason',status)]+=1;return None
        raw=r['state']
        if (raw['current'],raw['turn'])!=(self.actor,self.turn):return None
        try:child=public(self.b,raw)
        except ValueError:
            self.cuts['incomplete']+=1;return None
        return self._node(child,path,tape)
