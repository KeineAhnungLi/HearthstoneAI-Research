"""Local Q04, step 98. Restrict the counterplay to publicly identified attacks and power.
Compute attack envelopes analytically; replay witness sequences on the frozen engine.
"""
from fractions import Fraction
from functools import lru_cache
from collections import defaultdict
from pathlib import Path
import json
from turn_diagnostic import quiet_bridge,load_pilot,OUT,check
from summarize import RUN,read,save
from tempo_search import public,digest,cn

folder=RUN/'Q04'
meta=read(OUT/'Q04_A_step98_visible.json')
me=read(folder/'A.json')['seat']-1
OLD='BE_287'; HUSK='EDR_810'; LEECH='EDR_810t'
CROW='BE_013t5'
LINE={
 'A':'aoe spawn drain husk neophyte worm shuffle',
 'A_no_wash':'aoe spawn drain husk neophyte',
 'B':'aoe spawn wall neophyte worm shuffle',
 'C_heal_wall':'spawn drain husk lash face wall worm shuffle',
 'C_double_wall':'spawn wall lash face wall worm shuffle',
 'C_double_drain':'spawn drain husk lash face drain old worm shuffle',
 'C_husk_baron':'spawn drain husk lash face drain baron worm shuffle',
 'C_husk_baron_hp':'spawn drain husk lash power face drain baron',
 'C_husk_leech':'spawn drain husk lash face drain leech worm shuffle',
 'C_double_buff':'lash face wall spawn buff worm shuffle',
 'C_baron_wall':'spawn drain baron lash face wall worm shuffle',
 'C_heal_old_wall':'spawn drain old lash face wall worm shuffle',
 'C_double_wall_hp':'spawn wall lash power face wall',
 'D_lash':'aoe lash face drain husk worm shuffle',
 'D_wall_lash':'aoe lash face wall worm shuffle',
}
def restore(b,models):
    from play_burn_mage import deck_spec
    specs=[deck_spec(models[n])[0] for n in ['dh','blood']]
    if me==1: specs.reverse()
    s=b.send(dict(command='new',seed=read(folder/'A.json')['seed'],decks=specs))
    with (folder/'A.jsonl').open(encoding='utf8') as f:
        for i in range(meta['step']):
            r=json.loads(next(f))
            indices=[j for j,x in enumerate(s['actions']) if x==r['engine_action']]
            assert r['turn']==s['turn'] and len(indices)==1,(i,r['turn'])
            s=step(b,s,indices[0])
    assert digest(public(b,s))==meta['root_key']
    return s
def step(b,s,i):
    return b.send(dict(command='act',index=i,revision=s['revision']))
def state(s):
    def compact(p):
        return dict(hp=p['hero']['health'],armor=p['hero']['armor'],mana=p['mana'],deck=p['deck'],handCount=p['handCount'],
                    board=[[x['id'],x['atk'],x['health'],x['taunt']] for x in p['field']],
                    weapon=[p['weapon'][k] for k in ('id','atk','durability')] if p['weapon'] else None,
                    result=p['result'])
    return dict(dh=compact(s['players'][me]),dk=compact(s['players'][1-me]),turn=s['turn'],over=s['over'])
def take(b,s,t):
    assert s['current']==s['players'][me]['entity']
    v=public(b,s)
    ent={e['ref']:e for e in v['context']['entities']}
    plays={'spawn':'BE_014','worm':'BE_566','neophyte':'CORE_SCH_713','lash':'BE_771','aoe':'EDR_820'}
    targets={'drain':'BE_013t3','wall':'BE_013t4','husk':HUSK,'old':OLD,'baron':'RLK_708','leech':LEECH,'buff':'BE_013t2','shuffle':'EDR_820','volley':'BE_013t1'}
    def ok(a):
        if t in plays:return (a['kind']=='play' and ent[a['source']]['id']==plays[t] and (t!='aoe' or a['branch']=='EDR_820b'))
        if t in targets:return a['kind']=='choose' and any(ent[r]['id']==targets[t] for r in a['selected'])
        if t=='power':return a['kind']=='hero_power'
        if t=='face':return a['kind']=='attack' and ent[a['source']]['zone']=='hero' and ent[a['target']]['zone']=='hero'
        if t=='end':return a['kind']=='end_turn'
        raise KeyError(t)
    ids=[i for i,a in enumerate(v['legal_actions']) if ok(a)]
    if not ids:raise ValueError((t,[(r,x['id'],x['zone']) for r,x in ent.items() if x['owner']=='self'],v['legal_actions'][:3]))
    return step(b,s,ids[0])
def run_dh(b,models,line):
    st=restore(b,models)
    for t in line.split():
        st=take(b,st,t)
        if st['over']:break
    assert not st.get('choice')
    return st

def dk_move(b,s,name,target):
    # Ignore the opponent's hand, hand action list and draw identities.
    p=s['players'][1-me]; q=s['players'][me]
    assert s['current']==p['entity']
    if name in ('power','end'):indices=[i for i,a in enumerate(s['actions']) if a['kind']==name]
    else:
        sources=[p['hero']] if name=='hero' else [x for x in p['field'] if (x['id']==name or (name=='ghoul' and x['charge'] and x['atk']==1))]
        targets=[q['hero']] if target=='face' else [x for x in q['field'] if x['id']==target]
        indices=[i for i,a in enumerate(s['actions']) if a['kind']=='attack' and a['source'] in [x['entity'] for x in sources] and a['target'] in [x['entity'] for x in targets]]
    if not indices:raise ValueError((name,target,state(s),[a for a in s['actions'] if a['kind'] in ('attack','power','end')]))
    return step(b,s,indices[0])

def combat(start):
    """Exact for these public boards: no deathrattles changing combat.
    Only basic attacks and a single ghoul. All our bodies have at least 2 attack.
    Resolve each end-of-turn leech against the current lowest HP, each tie branch.
    """
    dh=start['dh'];dk=start['dk']
    assert dk['weapon']==['TLC_EVENT_402',1,4] and not dh['armor']
    assert all(x[0] in (CROW,'BE_014','BE_566','CORE_SCH_713') and x[1]>=2 for x in dh['board'])
    assert all(x[0] in (OLD,HUSK,LEECH,'RLK_708') for x in dk['board'])
    # Two leeches are 0/2 and cannot attack. Defender exchange can never toggle
    # the leech bonus here unless the 3/5 husk dies to retaliation.
    attack=tuple((cid,a,h) for cid,a,h,_ in dk['board'] if a)+(('hero',1,dk['hp']),('ghoul',1,1))
    leeches=sum(x[0]==LEECH for x in dk['board'])
    @lru_cache(None)
    def drain(h,units,husk,n):
        if n==0 or h<=0:return h
        low=min([h]+list(units))
        q=1+int(husk)
        opts=[]
        if h==low:opts.append(drain(max(0,h-q),units,husk,n-1))
        if low in units:
            x=list(units);x.remove(low)
            if low>q:x.append(low-q)
            opts.append(drain(h,tuple(sorted(x)),husk,n-1))
        return min(opts)
    @lru_cache(None)
    def visit(hp,friends,left,husk):
        if hp<=0:return (0,())
        after=drain(hp,tuple(sorted(x[2] for x in friends)),husk,leeches)
        best=(after,())
        targets=[i for i,x in enumerate(friends) if x[3]]
        if not targets:targets=[-1]+list(range(len(friends)))
        for j,(cid,atk,health) in enumerate(left):
            rest=left[:j]+left[j+1:]
            for k in targets:
                next_hp=hp
                next_own=list(friends)
                next_husk=husk
                target='face'
                if k==-1:next_hp-=atk
                else:
                    target,dmg,h,taunt=friends[k]
                    if cid=='hero' and health<=dmg:continue
                    if cid==HUSK and health<=dmg:next_husk=False
                    if h<=atk:next_own.pop(k)
                    else:next_own[k]=(target,dmg,h-atk,taunt)
                a,tail=visit(next_hp,tuple(sorted(next_own)),rest,next_husk)
                candidate=(a,((cid,target),)+tail)
                # For equal survival choose an active reply over a pass.
                if (a,-len(candidate[1]))<(best[0],-len(best[1])):best=candidate
        return best
    health,line=visit(dh['hp'],tuple(sorted(map(tuple,dh['board']))),attack,any(x[0]==HUSK for x in dk['board']))
    return dict(worst_hp_before_draw=health,states=visit.cache_info().currsize,attacks=line)

def run(b,models,name,line):
    st=run_dh(b,models,line)
    pre=state(st)
    st=take(b,st,'end')
    start=state(st)
    proof=combat(start)
    if any(src=='ghoul' for src,tgt in proof['attacks']):st=dk_move(b,st,'power',None)
    for src,tgt in proof['attacks']:
        if st['over']:break
        st=dk_move(b,st,src,tgt)
    attacked=state(st)
    if not st['over']:st=dk_move(b,st,'end',None)
    result=state(st)
    washed=None
    if 'shuffle' in line and not st['over']:
        washed=[(m['id'],m['cost']) for m in st['players'][me]['hand'] if m['id']=='EDR_820']
    print(name,pre['dh']['hp'],pre['dh']['deck'],proof['worst_hp_before_draw'],attacked['dh']['hp'],result['dh']['hp'],result['dh']['board'],proof['attacks'],flush=True)
    return dict(name=name,sequence=line,pre=pre,start=start,proof=proof,after_attacks=attacked,next=result,drawn_wyverns=washed)

def main():
    import sys
    models,_,backend=load_pilot()
    dst=OUT/'Q04_response'
    dst.mkdir(exist_ok=True)
    with quiet_bridge(backend.DOTNET) as b:
        for name in sys.argv[1:] or list(LINE):
            save(dst/(name+'.json'),run(b,models,name,LINE[name]))
if __name__=='__main__':main()
