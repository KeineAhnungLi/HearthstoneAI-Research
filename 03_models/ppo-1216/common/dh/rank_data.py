"""One precommitted contrast per source game. Explicit END, paired future RNG."""
import sys,traceback,time,json
from pilot_entry import HERE,load_pilot
from hybrid_build import BIN
from hybrid_selective import Selective
from hybrid_proof import digest,public,match,token
from hybrid_fresh import lock
from run_pilot import read,write,code_id
from rank_panel import capture,brief
from watfin_faces import rules
import turn_diagnostic as sim
ROOT=HERE/'diagnostics/turnrank'
SOURCE=ROOT/'forks'
def manifest():
    lock()
    SOURCE.mkdir(exist_ok=True,parents=True)
    roots=[dict(seed=12131000+n,seat=n%2+1,other='blood' if n//2%2 else 'dh',
        split='train' if n<80 else 'validation' if n<96 else 'test',min_turn=[2,3,2,4][n//4%4],
        futures=[12140000+10*n+i for i in range(4)]) for n in range(112)]
    meta=dict(roots=roots,mirror_seeds=list(range(12151000,12151032)),dk_seeds=list(range(12152000,12152010)),
        prefix='v3 selective vs selective / blood proof',continuation='frozen greedy policies with preview, no search after explicit END',
        inputs=code_id([HERE/name for name in ['rank_panel.py','rank_compare.py','rank_data.py','turn_rank_features.py']]),
        baseline=read(HERE/'diagnostics/hybrid_v2/pair2/protocol.json'),
        target='paired score(B) - score(A), tie = 0.5. Four pairs or exclude; one root/game',
        fit='ridge on win differences with shrinkage toward manual; regularization by validation only',
        test='fixed after selection. Mirror primary two seats; blood secondary each policy both seats.')
    f=ROOT/'protocol.json'
    if not f.exists():write(f,meta)
    assert read(f)==meta
    return meta
def owner(s):return next(i for i,p in enumerate(s['players']) if p['entity']==s['current'])
def step(b,s,i):
    nxt=b.send(dict(command='act',revision=s['revision'],index=i))
    if nxt['faulted']:raise RuntimeError('engine fault')
    return nxt
def preference(b,s,ds,m,k):
    from play_burn_mage import rank_actions
    from ai_contract import EngineSession
    raw=EngineSession(b).observe(snapshot=s)
    if raw['turn_layer']['context_limitations'] or s['faulted']:raise ValueError('invalid input')
    return rank_actions(m[k],raw,ds[k][1],preview=True)[0]
def sample(b,ds,m,cat,r):
    roles=[r['other']]*2;target=r['seat']-1;roles[target]='dh'
    s=b.send(dict(command='new',seed=r['seed'],decks=[ds[k][0] for k in roles]))
    players=[Selective(ds[k][0]['cards'],k,'selective' if k=='dh' else 'proof',cat) for k in roles]
    prefix=[]
    for j in range(500):
        if s['over']:return dict(**r,status='no_pair',n_steps=j)
        who=owner(s);k=roles[who];obj=players[who]
        v=public(b,s);p=preference(b,s,ds,m,k)
        if who==target and (s['turn']+1)//2>=r['min_turn']:
            with capture() as seen:i,info=obj.act(b,s,v,p)
            if seen and (pair:=seen[0].pair()):
                return dict(**r,status='ready',turn=s['turn'],stage='closing' if seen[0].mode else 'tempo',
                    roles=roles,saveId=b.send(dict(command='save'))['saveId'],root=digest(v),start=brief(v['context']),
                    prefix=prefix,baseline=token(v,i),paths=pair,runs=[])
        else:i,info=obj.act(b,s,v,p)
        obj.record(v,i);prefix.append([digest(v),v['legal_actions'][i]['key'],i]);s=step(b,s,i)
    raise ValueError('prefix cap')
def rollout(b,ds,m,r,which,future):
    path=r['paths'][which];target=r['seat']-1
    s=b.send(dict(command='ai_rollout_load',saveId=r['saveId'],futureSeed=future))
    if digest(public(b,s))!=r['root']:raise ValueError('bad load')
    keys=[]
    for a in path['actions']+[[path['end_key'],path['stop_key'],'END']]:
        v=public(b,s);i=match(v,a)
        if i is None or owner(s)!=target or s['turn']!=r['turn']:raise ValueError('path mismatch '+str(a[2]))
        s=step(b,s,i);keys.append(i)
    for _ in range(500):
        if s['over']:
            result=s['players'][target]['result']
            return dict(future=future,which=which,score={'WON':1,'LOST':0,'TIED':.5}[result],
                        turn=s['turn'],indices=keys)
        who=owner(s);k=r['roles'][who]
        i=preference(b,s,ds,m,k)
        keys.append(i);s=step(b,s,i)
    raise ValueError('continuation cap')
def run():
    from time import perf_counter
    protocol=manifest()
    if sys.argv[1]=='init':return
    m,_,be=load_pilot();sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k]) for k in m}
    with sim.quiet_bridge(be.DOTNET) as b:
        cat,_=rules(b)
        for index,src in enumerate(protocol['roots']):
            if index%int(sys.argv[2])!=int(sys.argv[1]):continue
            f=SOURCE/(str(src['seed'])+'.json');start=perf_counter()
            r=read(f) if f.exists() else None
            if r and r['status'] in ('done','no_pair'):continue
            try:
                if not r:
                    r=sample(b,ds,m,cat,src);write(f,r)
                if r['status']=='ready':
                    for future in r['futures']:
                        for which in (0,1):
                            if any(x['future']==future and x['which']==which for x in r['runs']):continue
                            r['runs'].append(rollout(b,ds,m,r,which,future));write(f,r)
                    assert len(r['runs'])==8
                    r['rates']=[sum(x['score'] for x in r['runs'] if x['which']==z)/4 for z in (0,1)]
                    r['delta']=r['rates'][1]-r['rates'][0];r['status']='done'
                r['sec']=round(perf_counter()-start,2);write(f,r)
                print(src['seed'],r['status'],r.get('stage'),r.get('delta'),r['sec'],flush=True)
            except Exception as ex:
                traceback.print_exc(limit=6);write(f.with_suffix('.fault'),dict(seed=src['seed'],error=repr(ex)))
                if index<6:raise
if __name__=='__main__':run()
