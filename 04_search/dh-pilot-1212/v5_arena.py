"""Three scorers, identical V4 controller. Real games for all six seat assignments."""
from v5_fit import D,HERE,OLD,INDEX,WEIGHT,CONTROL,Conditional,load_scorer,freeze
from v4_policy import Gate,RoutePolicy
from v4_fair import BIN
from rank_data import read,write,code_id,sim,owner,preference,public,step,load_pilot,rules,lock
from hybrid_proof import token,digest
import time,json,sys,hashlib,traceback,os
from dataclasses import asdict
from collections import Counter
OUT=D/'arena'
def protocol():
    lock();OUT.mkdir(parents=True,exist_ok=True)
    seeds=list(range(12210001,12210081))
    pairs=[['new','manual'],['new','old'],['old','manual']]
    source=code_id([HERE/name for name in ['v5_fit.py','v5_arena.py','v4_policy.py','v4_view.py','v4_fair.py','rank_data.py',
        'rank_compare.py','rank_fit.py','rank_panel.py','turn_rank_features.py','hybrid_policy.py','hybrid_selective.py',
        'hybrid_proof.py','early_value_v2.py','closing_value.py','pilot_entry.py']]+[BIN,INDEX,WEIGHT,CONTROL,OLD])
    assert read(WEIGHT)['inputs']==code_id([INDEX,HERE/'v5_fit.py',OLD,HERE/'turn_rank_features.py'])
    meta=dict(seeds=seeds,pairs=pairs,seats=[1,2],gate=asdict(Gate()),hashes=source,deck='33b9e1385a35',
      primary='new vs old, whole-seed paired net outcome',others='new vs manual, old vs manual',
      pairing='all six seat assignments for each seed; actual engine steps throughout; cache only identical-prefix probes',
      preview='per-seed, keyed by complete public input and action prefix plus command, path, and random choices',
      controls='same fixed policy B and proof search; V4 full route gate, visible Watfin handling, no PPO updates')
    freeze(D/'protocol.json',meta)
    return meta

class ProbeMemo:
    """Memoize only deterministic preview calls on the exact same history of a seed.
    All actual actions and state transitions run in the engine. No decisions cached.
    """
    def __init__(self,bridge,enabled=True):
        self.bridge=bridge;self.enabled=enabled;self.cache={};self.size=0;self.hits=0;self.calls=0
        self.prefix=None
    def send(self,req):
        cmd=req.get('command')
        if not self.enabled or cmd not in ('plan_preview','ai_turn_preview'):return self.bridge.send(req)
        assert self.prefix and req['revision']==self.rev
        key=(self.prefix,json.dumps({k:v for k,v in req.items() if k!='revision'},sort_keys=True,separators=(',',':')))
        self.calls+=1
        if key in self.cache:
            self.hits+=1
            value=json.loads(self.cache[key])
            if isinstance(value.get('state'),dict) and 'revision' in value['state']:value['state']['revision']=self.rev
            return value
        value=self.bridge.send(req)
        if self.size<72*1024**2:
            data=json.dumps(value,separators=(',',':'),ensure_ascii=False).encode()
            self.cache[key]=data;self.size+=len(data)
        return value

def play(b,ds,m,catalog,scores,seed,left,right,seat):
    order=[left,right] if seat==1 else [right,left]
    agents={key:RoutePolicy(ds['dh'][0]['cards'],catalog,scores[key],Gate()) for key in order}
    start=time.perf_counter();s=b.send(dict(command='new',seed=seed,decks=[ds['dh'][0]]*2))
    trace=[];h=hashlib.sha256(str(seed).encode());prevhits=b.hits;prevcalls=b.calls
    while not s['over']:
        if len(trace)>=500:raise ValueError('game did not terminate')
        idx=owner(s);k=order[idx];agent=agents[k]
        v=public(b,s);key=digest(v)
        h.update(key.encode());b.prefix=h.digest();b.rev=s['revision']
        pref=preference(b,s,ds,m,'dh')
        if k=='new':scores[k].bind(v)
        i,info=agent.act(b,s,v,pref)
        if 'comparison' in info and k=='new' and scores[k].g is not None:
            info['context_weights']=scores[k].g
        if not 0<=i<len(v['legal_actions']):raise RuntimeError('Bad action')
        agent.record(v,i)
        action=v['legal_actions'][i]['key'];h.update(str((i,action)).encode())
        trace.append(dict(turn=s['turn'],step=len(trace),actor_seat=idx+1,player=k,action_key=action,
            key=key,selected=token(v,i),model=token(v,pref),index=i,detail=info))
        s=step(b,s,i)
    result=s['players'][seat-1]['result']
    points={'WON':1,'LOST':0,'TIED':.5}
    assert points[result]+points[s['players'][2-seat]['result']]==1
    return dict(seed=seed,left=left,right=right,seat=seat,order=order,root=trace[0]['key'],result=result,
        score=points[result],trace=trace,n=len(trace),turn=s['turn'],probes=b.calls-prevcalls,
        cache_hits=b.hits-prevhits,sec=round(time.perf_counter()-start,3))
def game_path(seed,l,r,seat):return OUT/f'{seed}_{l}_{r}_{seat}.json'
def run():
    meta=protocol()
    if sys.argv[1]=='init':return
    check=sys.argv[1]=='verify'
    m,_,backend=load_pilot();sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={'dh':deck_spec(m['dh'])};scores={'manual':None,'old':load_scorer(),'new':Conditional(read(WEIGHT))}
    seeds=[int(sys.argv[2])] if check else meta['seeds'][int(sys.argv[1])::int(sys.argv[2])]
    failures=[]
    with sim.quiet_bridge(backend.DOTNET) as bridge:
        cat,_=rules(bridge)
        for seed in seeds:
            memo=ProbeMemo(bridge,enabled=not check);root=None
            for left,right in meta['pairs']:
                for seat in (1,2):
                    path=game_path(seed,left,right,seat)
                    if check and not path.exists():continue
                    try:
                        if path.exists():
                            g=read(path)
                            assert (g['seed'],g['left'],g['right'],g['seat'])==(seed,left,right,seat)
                            if check:
                                rerun=play(memo,ds,m,cat,scores,seed,left,right,seat)
                                assert g['result']==rerun['result'] and [(x['key'],x['action_key']) for x in g['trace']]==[(x['key'],x['action_key']) for x in rerun['trace']]
                                print('verified',path.name,len(g['trace']),flush=True)
                        else:
                            g=play(memo,ds,m,cat,scores,seed,left,right,seat)
                            if root is not None:assert root==g['root']
                            write(path,g)
                            print(seed,left,right,seat,g['result'],g['sec'],g['cache_hits'],g['probes'],flush=True)
                        if root is None:root=g['root']
                        assert root==g['root']
                    except Exception as e:
                        traceback.print_exc(limit=7)
                        failures.append(path.name)
                        write(path.with_suffix('.fault'),dict(error=repr(e),where=traceback.format_exc(limit=5)))
            del memo
    if failures:raise RuntimeError('incomplete '+str(failures))
if __name__=='__main__':run()
