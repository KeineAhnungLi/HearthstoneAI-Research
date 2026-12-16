"""Short horizon estimates from public information only, not a game simulator.
Compare surviving and killing after different replies. Weights are scenario
preferences, NOT estimated population probabilities. No access to hidden RNG."""
from collections import Counter
from functools import lru_cache
from math import comb
from hybrid_proof import panels,live,life
from early_value_v2 import early_value

class PublicTracker:
    def __init__(self,deck):
        self.deck=Counter(deck); self.played=Counter(); self.void_n=None; self.last=None
    def see(self,v):
        ctx=v['context']
        if ctx['phase']=='mulligan' or ctx['activeSide']!='self':return
        if self.last!=ctx['turn'] and self.void_n is not None:self.void_n=max(0,self.void_n-2)
        self.last=ctx['turn']
    def acted(self,v,i):
        ctx=v['context'];e,p,b=panels(ctx);a=v['legal_actions'][i]
        if a['kind']=='play':
            cid=e[a['source']]['id']
            if cid=='JAIL_719':self.void_n=max(0,p['self']['deck']-1)
            self.played[cid]+=1
    def void(self,v):
        if not self.void_n:return None
        e,p,b=panels(v['context'])
        if p['self']['deck']!=0:return None
        left=self.deck-self.played-Counter(e[k]['id'] for k in p['self']['hand'])
        if sum(left.values())!=self.void_n:return None
        return (self.void_n,left['JAIL_892'],left['TLC_902'])

@lru_cache(maxsize=4096)
def volley(need,hp,n=6):
    if need<=0:return 1.
    if need>n:return 0.
    tot=volley(need-1,hp,n-1)
    for k,h in enumerate(hp):
        tail=hp[:k]+hp[k+1:]+((h-1,) if h>1 else ())
        tot+=volley(need,tuple(sorted(tail)),n-1)
    return tot/(1+len(hp))
def void_mix(info):
    # Conservative schedules: right-edge Cosmic needs the rightmost drawn card
    # moved first. A left Cosmic is valued at its base 2. No new discoveries.
    if not info:return [(0,1.)]
    n,c,b=info
    if n<2:return [(0,1-(c+b)/n),(2,c/n),(4,b/n)]
    den=n*(n-1)
    none=(n-c-b)*(n-c-b-1)
    two=c*(n-c-b)
    return [(0,none/den),(2,two/den),(4,1-(none+two)/den)]
def late(ctx,fatigue):
    e,p,b=panels(ctx)
    return (ctx['turn']>=9 and (life(e[p['opponent']['hero']])<=16
        or life(e[p['self']['hero']])<=sum(x['atk'] for x in live(b['opponent']))+6
        or p['self']['deck']==0 and fatigue>=2))

@lru_cache(maxsize=8192)
def wall_cost(walls,hits):
    """Minimize damage spent breaking taunts. A pair of 1s can clear a
    2-health taunt and preserve the 8 attack hit. Each attack is indivisible."""
    if not walls:return 0
    if sum(hits)<sum(walls) or len(hits)<len(walls):return sum(hits)
    best=sum(hits)
    for j,z in enumerate(hits):
        if j and hits[j-1]==z:continue
        rest=walls[1:] if z>=walls[0] else (walls[0]-z,)+walls[1:]
        best=min(best,z+wall_cost(rest,hits[:j]+hits[j+1:]))
        if best==sum(walls):break
    return best

def exposure(ctx):
    e,p,b=panels(ctx);me,op=p['self'],p['opponent']
    hero=e[op['hero']]
    wep=e.get(op.get('weapon'),{})
    power=e.get(op.get('power'),{})
    mana=min(10,op['maxMana']+1)-(op.get('overloadPending') or 0)
    wall=live(b['self']);enemy=live(b['opponent'])
    attackers=[x['atk'] for x in enemy if not x['frozen'] and x['atk']>0 for _ in range(2 if x['windfury'] else 1)]
    swing=0 if hero['frozen'] else wep.get('atk',0)
    if power.get('cost',11)<=mana:
        if power.get('id')=='HERO_11bp' and len(b['opponent'])<7:attackers.append(1)
        if power.get('id')=='CATA_190p' and not hero['frozen']:swing+=5
    if swing>0:attackers.append(swing)
    walls=tuple(sorted(y for x in wall if x['taunt'] for y in
        ([x['health']]+[1]*int(x['shield'])+[1]*int(x['reborn']))))
    hits=sum(attackers)-wall_cost(walls,tuple(sorted(attackers)))
    leeches=sum(x['id']=='EDR_810t' and not x.get('silenced') for x in enemy)
    drain=1+sum(x['id']=='EDR_810' and not x.get('silenced') for x in enemy)
    hp=life(e[me['hero']])-hits
    bodies=sorted(x['health'] for x in wall if not x['taunt'])
    for _ in range(leeches):
        if not bodies or hp<=bodies[0]:hp-=drain
        else:
            h=bodies.pop(0)-drain
            if h>0:bodies.insert(0,h)
    return hp,leeches*drain,sum(attackers)
def closing(ctx,root,fatigue,void,washed=None):
    e,p,b=panels(ctx);us,them=p['self'],p['opponent']
    ours=live(b['self']);foes=live(b['opponent'])
    before,heal,danger=exposure(ctx)
    risk=before-(fatigue if us['deck']==0 else 0)
    effective=life(e[them['hero']])+heal
    bodies=sorted((m['atk'] for m in ours if not m['frozen'] and m['atk']>0
                   and not (m['taunt'] and danger>=sum(z['health'] for z in ours if z['taunt']))),reverse=True)
    targets=tuple(sorted(m['health']+int(m['shield']) for m in foes))
    hand=[(e[x]['id'],e[x]['cost']) for x in us['hand']]
    if washed and us['deck']==1:hand.append(washed)
    mana=min(10,us['maxMana']+1)-(us.get('overloadPending') or 0)
    weap=e.get(us.get('weapon'),{})
    equipped=weap.get('id')=='BE_771' and weap.get('durability',0)>0
    lash=0 if equipped else min((k for c,k in hand if c=='BE_771'),default=100)
    sp=0 if not any(m['taunt'] for m in foes) else sum(m['health'] for m in foes if m['taunt'])
    charge=sum(1 for c,k in hand if c=='CORE_BT_187' and k<=mana)
    # Compare face, one clean trade, and removal. Opponent hand is not used.
    def strike(left):
        power=1 if mana>0 else 0
        if lash<=mana:power=int(mana>lash)
        attack=power+(1 if lash<=mana else weap.get('atk',0))
        need=effective-max(0,sum(left)+attack-(0 if charge and lash>mana else sp))
        rem=mana-power-(lash if lash<=mana else 0)
        known=0
        for cid,cost in sorted(hand,key=lambda x:x[1]):
            if cid=='JAIL_892' and rem>=cost:known+=2;rem-=cost
            if cid=='TLC_902' and rem>=cost+1:
                cnt=min(2,rem-cost);known+=2*cnt;rem-=cost+cnt
        value=0
        for dmg,w in void_mix(void):
            if dmg==4 and rem<4:dmg=2 if rem>=3 else 0
            if dmg==2 and rem<2:dmg=0
            required=need-known-dmg
            if required<=0:chance=1.
            elif lash>mana or sp>0:chance=0.
            elif required<=2*min(2,len(left)):chance=1.
            else:chance=volley(required,targets)
            value+=w*chance
        return value
    a=strike(bodies);b1=strike(bodies[1:] if danger else bodies);c=strike([])
    pressure=.38*a+.42*b1+.20*c
    _,f=early_value(ctx,root)
    # Retain board/hand value as a tiebreaker, discount extra life in a race.
    base=sum(v for k,v in f.items() if k not in ('risk','health','pressure','lifesteal_recovery'))
    value=(.48*base+28*pressure+1.05*min(risk,5)-.95*effective
        -45*int(risk<=0)-3*max(0,-risk)+.7*min(3,us['deck']))
    return value,dict(survival_margin=risk,face=a,trade=b1,wipe=c,pressure=pressure,
                      base=round(base,2),fatigue=0 if us['deck'] else fatigue,dk_life=effective,
                      void=void,washed=washed)
