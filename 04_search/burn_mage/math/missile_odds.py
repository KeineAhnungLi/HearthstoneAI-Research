"""Exact discrete face damage for a specified packet sequence, in an isolated board model.
Uniform target per missile. Pass *only* active, damageable minions, using hp+1
for a Divine Shield. Death, hit and aura triggers, immunity, secrets and damage
modifiers must already be excluded. Does not select actions in the paired run.
"""
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
import json

def forecast(shots, targets, effective_hp, max_states=25000):
    """Accumulate probability mass rather than counting distinct final boards."""
    targets=tuple(sorted(targets))
    if (any(type(v)!=int or v<=0 for v in (*targets,effective_hp)) or
        type(shots)!=int or not 0<=shots<=100 or len(targets)>7 or max_states<1):
        raise ValueError("Outside supported packet model")
    states={(0,targets):Fraction(1)}
    for _ in range(shots):
        nxt=defaultdict(Fraction)
        for (face,units),p in states.items():
            if face==effective_hp:
                nxt[(face,units)]+=p
                continue
            weight=p/(len(units)+1)
            nxt[(face+1,units)]+=weight
            for i,hp in enumerate(units):
                rest=units[:i]+units[i+1:]+((hp-1,) if hp>1 else ())
                nxt[(face,tuple(sorted(rest)))]+=weight
            if len(nxt)>max_states:
                return {'status':'budget_exceeded'}
        states=nxt
    dist=defaultdict(Fraction)
    for (face,_),p in states.items():dist[face]+=p
    assert sum(dist.values())==1
    return dict(status='complete',shots=shots,health=effective_hp,targets=targets,
                damage=dict(sorted(dist.items())),lethal=dist.get(effective_hp,Fraction(0)),
                mean=sum(face*p for face,p in dist.items()))

if __name__=='__main__':
    raw=[forecast(3,t,3) for t in ((),(1,),(1,1),(2,),(3,))]
    assert raw[0]['lethal']==1
    assert raw[1]['damage']=={2:Fraction(7,8),3:Fraction(1,8)}
    assert raw[2]['damage']=={1:Fraction(11,18),2:Fraction(19,54),3:Fraction(1,27)}
    assert raw[3]['damage']=={1:Fraction(1,2),2:Fraction(3,8),3:Fraction(1,8)}
    assert raw[4]['damage'][0]==Fraction(1,8)
    assert forecast(3,[1],2)['lethal']==1 and forecast(0,[1],1)['lethal']==0
    assert forecast(3,[1,1],3,1)=={'status':'budget_exceeded'}
    target=Path(__file__).with_name('missile_odds.json')
    target.write_text(json.dumps(raw,default=str,indent=2),encoding='utf8')
    print([str(r['lethal']) for r in raw])
