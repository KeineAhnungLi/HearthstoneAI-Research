"""Out-of-policy probes using only synthetic DK hands and the public A position."""
from collections import Counter
from time import perf_counter
import turn_diagnostic as t
from hybrid_build import BIN
from hybrid_proof import Proof,match
from q04_rollouts import dd,draw
from q04_rollouts import fork,forced
from q04_public_lines import *
out=OUT/'hybrid_v2'
def run(n=64):
    m,_,be=load_pilot();t.DLL=BIN
    from play_burn_mage import deck_spec
    ds={name:deck_spec(x)[0]['cards'] for name,x in m.items()}
    # Previously generated ids for a development audit, not fresh games.
    rows=[json.loads(line) for line in (dd/'replies_0_0.jsonl').read_text('utf8').splitlines()][:n]
    stats=Counter();results=[]
    with quiet_bridge(be.DOTNET) as b:
        run_dh(b,m,'aoe spawn drain husk')
        z=b.send(dict(command='q04_freeze'))
        assert z['hand']==z['masked']==4 and z['deck']==z['maskedDeck']==13
        for r in rows:
            if r['status']=='fault':continue
            s,syn=fork(b,ds,r['i'],0)
            assert syn==r['synthetic_prior']
            v=public(b,s);before=digest(b.send(dict(command='ai_state')))
            t0=perf_counter()
            proof=Proof(b,s,32)
            plan=proof.prove(v)
            ms=round((perf_counter()-t0)*1000,2)
            assert before==digest(b.send(dict(command='ai_state')))
            yes=bool(set(syn)&forced())
            original=r['status']=='dead'
            labels=[]
            if plan:
                for _ in range(12):
                    v=public(b,s);action=plan[digest(v)]
                    idx=match(v,action)
                    assert idx is not None
                    labels.append(action[-1])
                    s=step(b,s,idx)
                    if s['over']:break
                assert s['over'] and s['players'][0]['result']=='WON',(r['i'],state(s),labels)
            a=dict(i=r['i'],old=original,witness=yes,new=True if plan else original,proved=bool(plan),actions=labels,
                   nodes=proof.calls,cuts=dict(proof.cuts),ms=ms)
            results.append(a)
            stats[(yes,original,bool(plan))]+=1
            if r['i']%20==0:print(r['i'],stats,flush=True)
    print(stats,flush=True)
    save(out/f'witness_{n}.json',results)
if __name__=='__main__':
    import sys
    run(*map(int,sys.argv[1:]))
