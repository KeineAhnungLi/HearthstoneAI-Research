"""Q04: restore only through the public turning point. Redraw DK latent cards;
roll ONE DK response with its own raw policy. Save public endpoints only."""
import random, sys, time
from collections import Counter
import turn_diagnostic as diag
from q04_build_reply import BIN
from q04_public_lines import *
dd=OUT/'Q04_response'
pool=read(dd/'dk_pool.json')
rune=pool['runes']
blood=sorted(set(rune['blood'])-set(rune['frost'])-set(rune['unholy']))
assert len(blood)==17
def draw(i,case):
    rng=random.Random(1212000+i)
    scenario=pool['scenarios'][case]
    orig=list(scenario['unseen'])
    rng.shuffle(orig)
    weap=rng.choice(pool['weapons'])
    spell=rng.choice(blood)
    hand=orig[:-13]+([] if scenario['weapon_played'] else [weap])+([] if scenario['rune_played'] else [spell])
    rng.shuffle(hand)
    return hand+orig[-13:]
def fork(b,ds,i,case):
    cs=draw(i,case)
    t=b.send(dict(command='q04_sample',sample=1212000+i,cards=cs,dkDeck=ds['blood'],dhDeck=ds['dh']))
    for tok in ('neophyte','worm','shuffle','end'):t=take(b,t,tok)
    dk,dh=t['players']
    assert t['turn']==21 and dk['hero']['health']==12 and dh['hero']['health']==11 and dk['handCount']==5 and dk['deck']==12
    synthetic=[x['id'] for x in dk['hand']]
    assert Counter(synthetic[:4])==Counter(cs[:4]) and synthetic[4]==cs[-1]
    return t,synthetic
def public_end(t):
    st=state(t)
    for who,p in zip(('dk','dh'),t['players']):
        for g,c in zip([st[who]], [p]):
            g['frozen']=c['hero']['frozen']
            g['flags']=[{k:x.get(k) for k in ('frozen','shield','dormant','exhausted','lifesteal','reborn','spellpower','windfury') if x.get(k)} for x in c['field']]
            g['heroBuffs']=[x['id'] for x in (c['hero'].get('effects') or [])]
            g['secrets']=len(c.get('secrets') or [])
    return st
def reply(b,m,ds,i,case):
    from play_burn_mage import deck_spec,rank_actions
    from ai_contract import EngineSession
    t,syn=fork(b,ds,i,case)
    acts=[]
    for _ in range(38):
        if t['turn']!=21 or t['over']:break
        assert t['current']==t['players'][0]['entity']
        obs=EngineSession(b).observe(snapshot=t)
        j=rank_actions(m['blood'],obs,deck_spec(m['blood'])[1],preview=True)[0]
        action=t['actions'][j]
        acts.append(action['label'] if action['kind']!='choose' else 'choose')
        t=step(b,t,j)
    assert t['over'] or t['turn']==22
    st=public_end(t)
    status='survived' if not t['over'] else ('dk_dead' if st['dk']['hp']<=0<st['dh']['hp'] else 'dead')
    return dict(status=status,actions=acts,end=st,synthetic_prior=syn)
def forced():
    # Replacing Staff destroys all opposing minions before Lash attacks.
    return {c for c,d in read(dd/'dk_proofs.json').items() if d['ok']}
def run(n,case,offset=0,conditional=0):
    from time import perf_counter
    m,_,be=load_pilot();diag.DLL=BIN
    from play_burn_mage import deck_spec
    ds={name:deck_spec(x)[0]['cards'] for name,x in m.items()}
    stats=Counter()
    with quiet_bridge(be.DOTNET) as b:
        s=run_dh(b,m,'aoe spawn drain husk')
        z=b.send(dict(command='q04_freeze'))
        assert z['hand']==z['masked']==4 and z['deck']==z['maskedDeck']==13
        print(z,flush=True)
        start=perf_counter()
        with (dd/f'replies_{case}_{offset}.jsonl').open('w',encoding='utf8') as f:
            mask=forced() if conditional else set()
            i=offset-1
            while sum(stats.values())<n:
                i+=1
                cs=draw(i,case)
                if mask.intersection(cs[:4]+cs[-1:]):continue
                try:
                    d=reply(b,m,ds,i,case)
                except Exception as ex:
                    import traceback
                    if stats['fault']<2:traceback.print_exc(limit=3)
                    d=dict(status='fault',reason=type(ex).__name__,location=traceback.extract_tb(ex.__traceback__)[-1].lineno)
                d.update(i=i,case=case,conditional=bool(conditional))
                stats[d['status']]+=1
                f.write(json.dumps(d,ensure_ascii=False)+'\n');f.flush()
                if sum(stats.values())%50==0:print(i,stats,round(perf_counter()-start,1),flush=True)
                if stats['fault']>=5 and stats['fault']>sum(stats.values())*.2:break
    print(stats,flush=True)
if __name__=='__main__':run(*map(int,sys.argv[1:]))
