"""Local spot-checks of public-state invariance, stop conditions and plan commitment."""
import sys,json
from hybrid_build import BIN
from hybrid_proof import public,digest,move,match,Proof
from hybrid_policy import compare
from closing_value import wall_cost
from q04_rollouts import draw
from q04_public_lines import run_dh
import turn_diagnostic as sim
from summarize import save
from pilot_entry import load_pilot,HERE
from copy import deepcopy
out=HERE/'diagnostics/hybrid_v2'
def checks(b,m):
    from play_burn_mage import deck_spec
    mds={k:deck_spec(m[k])[0]['cards'] for k in ('blood','dh')}
    run_dh(b,m,'aoe spawn drain husk')
    mask=b.send({'command':'q04_freeze'})
    assert mask['hand']==mask['masked']==4 and mask['deck']==mask['maskedDeck']==13
    tests=[]
    for i in (201,214):
        s=b.send(dict(command='q04_sample',sample=i,cards=draw(i,0),dkDeck=mds['blood'],dhDeck=mds['dh']))
        v=public(b,s);before=digest(b.send(dict(command='ai_state')))
        j=next(j for j,a in enumerate(v['legal_actions']) if a['kind']=='end_turn')
        seq,rep=compare(b,s,v,j,(11,2,1),True)
        assert seq and rep['accepted']
        short,limited=compare(b,s,v,j,(11,2,1),True,cap=1)
        assert not short and not limited['accepted'] and limited['cuts']['budget']==1
        assert not Proof(b,s,0).prove(v)
        assert match(v,seq[0]) is not None
        altered=deepcopy(v);altered['context']['players'][0]['mana']+=1
        assert match(altered,seq[0]) is None
        assert before==digest(b.send(dict(command='ai_state')))
        tests.append(dict(root=digest(v),selection=seq[0][2],candidate_hash=digest(rep['options']),calls=rep['calls']))
    assert tests[0]==tests[1]
    assert wall_cost((2,2),(1,1,3,8))==5
    return dict(masks=mask,distinct_synthetic_hands=True,results=tests,masked_root_equal=True,
        same_candidates=True,budget_abstain=True,stale_plan_rejected=True,unchanged=True,wall_damage_blocked=5)
def verify(b,m,path):
    from play_burn_mage import deck_spec
    info=json.loads(path.with_suffix('.json').read_text('utf8'))
    seat=info['seat'];ds=[deck_spec(m[k])[0] for k in ('dh','blood')]
    if seat==2:ds.reverse()
    s=b.send(dict(command='new',seed=info['seed'],decks=ds))
    lines=[]
    for j,row in enumerate(map(json.loads,path.read_text('utf8').splitlines())):
        v=public(b,s);assert digest(v)==row['key'] and j==row['step']
        a=row['index']
        assert v['legal_actions'][a]['key']==row['action_key']
        s=b.send(dict(command='act',revision=s['revision'],index=a))
        lines.append(row['selected'])
    assert s['over'] and s['players'][seat-1]['result']==info['result']
    return dict(file=path.name,public_states=len(lines),result=info['result'])
if __name__=='__main__':
    m,_,be=load_pilot();sim.DLL=BIN
    with sim.quiet_bridge(be.DOTNET) as b:
        results={} if '--replay-only' in sys.argv else checks(b,m)
        if results:save(out/'isolation_check.json',results);print(results,flush=True)
        for name in sys.argv[1:]:
            if name!='--replay-only':print(verify(b,m,out/name),flush=True)
