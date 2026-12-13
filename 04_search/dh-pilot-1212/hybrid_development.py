"""Expert-labelled development cases; not independent tests."""
from pathlib import Path
from collections import Counter
from time import perf_counter
import turn_diagnostic as sim
from pilot_entry import HERE,load_pilot
from hybrid_policy import Strategy,compare
from hybrid_proof import token,public,digest,match
from hybrid_build import BIN
from summarize import read,save
from watfin_faces import rules
import json
OUT=HERE/'diagnostics/hybrid_v2'

def inspect(b,m,case,cat):
    from play_burn_mage import deck_spec,rank_actions
    from ai_contract import EngineSession
    path=sim.RUN/case[:3];meta=read(path/'A.json')
    ds=[deck_spec(m[k])[0] for k in ('dh','blood')]
    if meta['seat']==2:ds.reverse()
    s=b.send(dict(command='new',seed=meta['seed'],decks=ds))
    owner=s['players'][meta['seat']-1]['entity']
    agent=Strategy(deck_spec(m['dh'])[0]['cards'],'dh',catalog=cat)
    end=98 if case=='Q04' else meta['root_step']
    with (path/'A.jsonl').open(encoding='utf8') as f:
        for j in range(125):
            if j>=end and (case[-1]!='b' or s['turn']==meta['turn']+2):break
            assert case!='Q04' or j<98
            row=json.loads(next(f))
            hit=[i for i,a in enumerate(s['actions']) if a==row['engine_action']]
            assert len(hit)==1
            if s['current']==owner and s['turnOwner']==owner:
                view=public(b,s);agent.m.see(view);agent.m.acted(view,hit[0])
            s=b.send(dict(command='act',revision=s['revision'],index=hit[0]))
    assert s['current']==owner
    root=public(b,s)
    key=read(sim.OUT/'Q04_A_step98_visible.json')['root_key'] if case=='Q04' else read(sim.OUT/'chat_next_turns.json')[case[:3]]['next_key'] if case.endswith('b') else meta['root_key']
    assert digest(root)==key
    start=s['turn'];steps=[]
    for _ in range(12):
        if s['over'] or start!=s['turn'] or s['current']!=owner:break
        v=public(b,s);base=rank_actions(m['dh'],EngineSession(b).observe(snapshot=s),deck_spec(m['dh'])[1],preview=True)[0]
        before=digest(b.send(dict(command='ai_state')))
        i,d=agent.act(b,s,v,base)
        assert digest(b.send(dict(command='ai_state')))==before
        steps.append(dict(base=token(v,base),selected=token(v,i),decision=d,void=agent.m.void(v)))
        agent.record(v,i)
        if v['legal_actions'][i]['kind']=='end_turn':break
        s=b.send(dict(command='act',revision=s['revision'],index=i))
    result=dict(case=case,key=key,steps=steps,root_unchanged=True)
    save(OUT/(case+'.json'),result)
    print(case,steps[0]['base'],'=>',[(x['decision']['reason'],x['selected']) for x in steps],steps[0]['decision'].get('comparison',{}).get('cuts'),flush=True)
    return result
if __name__=='__main__':
    import sys
    m,_,be=load_pilot();sim.DLL=BIN
    with sim.quiet_bridge(be.DOTNET) as b:
        cat,_=rules(b)
        for case in sys.argv[1:] or ['Q01','Q02','Q02b','Q03','Q06','Q06b','Q04']:
            inspect(b,m,case,cat)
