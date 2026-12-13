"""Local paired diagnostic. Separate from the original frozen pilot."""
import argparse,json,hashlib,time,sys,traceback
from collections import Counter
from pathlib import Path
from hybrid_build import BIN
from hybrid_policy import Strategy
from hybrid_proof import public,digest,token
from pilot_entry import load_pilot,HERE,CHECKPOINTS,VERSION
import turn_diagnostic as sim
from watfin_faces import rules
from run_pilot import write,code_id,read
OUT=HERE/'diagnostics/hybrid_v2'
SEEDS=[12128101,12128102,12128103,12128104]
ARMS=['base','proof','hybrid']
def setup(folder):
    folder.mkdir(exist_ok=True,parents=True)
    meta=dict(version=VERSION,weights=CHECKPOINTS,inputs=code_id([BIN]+[HERE/k for k in (
        'hybrid_match.py','hybrid_policy.py','hybrid_proof.py','early_value_v2.py','closing_value.py',
        'hybrid_build.py','watfin_faces.py','tempo_search.py','pilot_entry.py')]),
        opponent='blood+proof32',seeds=SEEDS,arms=ARMS,seats=[1,2],max_steps=500)
    path=folder/'protocol.json'
    if path.exists():assert read(path)==json.loads(json.dumps(meta)), 'use a new run name for changed code'
    else:write(path,meta)
def play(b,m,cat,seed,seat,arm,folder):
    from ai_contract import EngineSession
    from play_burn_mage import deck_spec,rank_actions
    roles=['dh','blood'] if seat==1 else ['blood','dh']
    ds={k:deck_spec(m[k]) for k in roles}
    state=b.send(dict(command='new',seed=seed,decks=[ds[k][0] for k in roles]))
    owners={p['entity']:role for role,p in zip(roles,state['players'])}
    players={role:Strategy(ds[role][0]['cards'],role,arm if role=='dh' else 'proof',cat) for role in roles}
    f=folder/f'{seed}_{seat}_{arm}.jsonl';t0=time.perf_counter();counts=Counter();times=[]
    with f.open('w',encoding='utf8') as stream:
        for j in range(500):
            if state['over']:break
            actor=state['current'];role=owners[actor]
            raw=EngineSession(b).observe(snapshot=state)
            if raw['turn_layer']['context_limitations'] or state['faulted']:raise ValueError('invalid input')
            v=public(b,state)
            pref=rank_actions(m[role],raw,ds[role][1],preview=True)[0]
            obj=players[role]
            st=time.perf_counter()
            i,info=obj.act(b,state,v,pref)
            dt=round((time.perf_counter()-st)*1000,2)
            obj.record(v,i)
            counts[role+'.'+info['reason']]+=1
            if i!=pref:counts[role+'.changed']+=1
            if info.get('comparison',{}).get('cuts',{}).get('budget'):counts['exhausted']+=1
            times.append(dt)
            record=dict(step=j,seed=seed,seat=seat,arm=arm,turn=state['turn'],role=role,
                key=digest(v),action_key=v['legal_actions'][i]['key'],index=i,model=token(v,pref),selected=token(v,i),
                different=i!=pref,detail=info,ms=dt)
            stream.write(json.dumps(record,ensure_ascii=False)+'\n')
            state=b.send(dict(command='act',revision=state['revision'],index=i))
    if not state['over']:raise RuntimeError('unfinished at 500 actions')
    out=dict(seed=seed,seat=seat,arm=arm,turn=state['turn'],n=len(times),result=state['players'][seat-1]['result'],
        counts=dict(counts),sec=round(time.perf_counter()-t0,2),max_ms=max(times))
    write(f.with_suffix('.json'),out)
    print(seed,seat,arm,out['turn'],out['result'],out['sec'],counts['dh.changed'],counts['blood.changed'],flush=True)
    return out
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('name')
    parser.add_argument('--shard',type=int,default=0)
    parser.add_argument('--shards',type=int,default=1)
    parser.add_argument('--init',action='store_true')
    args=parser.parse_args()
    folder=OUT/args.name;setup(folder)
    if args.init:return
    models,_,be=load_pilot();sim.DLL=BIN
    with sim.quiet_bridge(be.DOTNET) as b:
        cat,_=rules(b)
        for k,seed in enumerate(SEEDS):
            if k%args.shards!=args.shard:continue
            for seat in (1,2):
                for arm in ARMS:
                    if (folder/f'{seed}_{seat}_{arm}.json').exists():continue
                    try:play(b,models,cat,seed,seat,arm,folder)
                    except Exception as exc:
                        traceback.print_exc(limit=5)
                        write(folder/f'{seed}_{seat}_{arm}.fault',dict(error=repr(exc)[:320]))
if __name__=='__main__':main()
