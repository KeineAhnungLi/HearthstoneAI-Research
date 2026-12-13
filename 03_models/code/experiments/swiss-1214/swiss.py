"""Ten rounds with exact maximum-cardinality matching and swapped-seat fixtures."""
import argparse,concurrent.futures,random,statistics,shutil,sys,time
from match import HOME,load,save,hashfile,digest,engine_hashes,scan,mage_entries,work,init,D,B,BRIDGE,RULE,Counter
from pathlib import Path
import networkx as nx
ROUND_COUNT=10;SEED=64121401
def freeze():
    src=[HOME/(n+'.json')for n in ('dh','druid','legacy','dh_search')]
    candidates=mage_entries()+[r for f in src for r in load(f)]
    roster,aliases,errors=scan(candidates)
    save(HOME/'eligibility.json',dict(candidates=len(candidates),duplicates=aliases,invalid=errors))
    if errors:raise ValueError(str(errors)[:900])
    for k,r in roster.items():
        # Disambiguate old experimental labels with treatment and seed, if needed.
        p=r['path'].replace('\\','/')
        if 'dh-scale-ppo-1124' in p and 'policy-4096' in p:r['name']='寻罪克瞎 PPO 4096 · '+p.split('/')[-2]
        if 'retrain-3702-amber' in p and r['hero']=='demonhunter' and 'ppo' in p:r['name']='寻罪克瞎 PPO 37.0.2 · '+('10016' if '10016'in p else '4096')
        if 'dh-next-1130/initial' in p:r['name']='寻罪克瞎 BC · '+Path(p).stem.upper()+' 初始'
        if r['adapter']=='dh-search':r['name']=r['name'].replace('DH','瞎')
    keys=sorted(roster);random.Random(SEED).shuffle(keys)
    files=[*src,HOME/'match.py',HOME/'swiss.py',HOME/'legacy.py',HOME/'dh_search_adapter.py',HOME/'druid_adapter.py',B/'model/deck_policy.py',*(B/'tactics'/k for k in ('policy.py','precise.py','shatter.py','instant.py','horizon.py')),*(D/k for k in ('arena.py','limited.py','improved.py','strategy.py'))]
    from dh_search_adapter import SCORERS,PILOT
    files+=[PILOT/'diagnostics'/x for x in SCORERS.values() if isinstance(x,str)]
    obj=dict(seed=SEED,rounds=ROUND_COUNT,rule=RULE,engine=engine_hashes(),entrants=roster,order=keys,
             scripts={str(f):hashfile(f)for f in files if f.exists()})
    obj['run']=digest(obj);save(HOME/'frozen.json',obj)
    print('roster',len(keys),'weights',len(set(x['weights'] for x in roster.values())),'decks',len(set(x['deck_hash']for x in roster.values())),Counter(r['hero']for r in roster.values()),flush=True)
    return obj
def score(data,records):
    rows={k:dict(id=k,rank0=i,points=0.,opp=[],bye=0,mw=0,mt=0,ml=0,w=0,l=0,t=0,cross=[0,0,0],own=[0,0,0],start=[0,0,0],coin=[0,0,0],changes=0) for i,k in enumerate(data['order'])}
    roster=data['entrants']
    for f in records:
        a,b=f['a'],f['b']
        if b is None:
            rows[a]['bye']+=1;rows[a]['points']+=1
            continue
        for k,rival in ((a,b),(b,a)):
            r=rows[k];r['opp'].append(rival);delta=0
            for g in f['games']:
                tag=0 if g['winner']==k else 1 if g['winner']==rival else 2
                r['wlt'[tag]]+=1;delta+=[1,-1,0][tag]
                r['start' if g['first']==k else 'coin'][tag]+=1
                r['own'if roster[k]['hero']==roster[rival]['hero']else 'cross'][tag]+=1
                r['changes']+=g['overrides'][g['order'].index(k)]
            r['points']+=1 if delta>0 else .5 if delta==0 else 0
            r['mw'if delta>0 else 'ml'if delta<0 else 'mt']+=1
    for r in rows.values():
        r['bh']=sum(rows[k]['points']for k in r['opp'])
        r['diff']=r['w']-r['l']
    return sorted(rows.values(),key=lambda r:(-r['points'],-r['bh'],-r['diff'],r['rank0']))
def schedule(data,records,n):
    roster=data['entrants'];ranked=score(data,records);pairs=[];bye=None
    if len(ranked)%2:
        minbye=min(x['bye']for x in ranked)
        x=next(i for i in range(len(ranked)-1,-1,-1)if ranked[i]['bye']==minbye)
        bye=ranked.pop(x)['id']
    graph=nx.Graph();rng=random.Random(SEED+n)
    for i,r in enumerate(ranked):
        a=r['id'];x=roster[a];div=Counter(roster[k]['hero'] for k in r['opp'])
        for j in range(i+1,len(ranked)):
            q=ranked[j];b=q['id'];y=roster[b]
            if b in r['opp']:continue
            gap=int(2*abs(r['points']-q['points']))
            freq=div[y['hero']]+sum(roster[k]['hero']==x['hero']for k in q['opp'])
            cost=gap**2*10**10+(x['hero']==y['hero'])*10**7+freq*5000+abs(i-j)*3+rng.randint(0,150)
            graph.add_edge(i,j,weight=cost)
    matches=sorted(tuple(sorted(p))for p in nx.min_weight_matching(graph,weight='weight'))
    assert len(matches)*2==len(ranked)
    for idx,(i,j)in enumerate(matches):
        a,b=ranked[i]['id'],ranked[j]['id']
        pairs.append((a,b,SEED+n*10000+idx*10))
    if bye:pairs.append((bye,None,None))
    return pairs
def play_all(data,workers,count):
    roster=data['entrants'];run=data['run'];out=HOME/'league';out.mkdir(exist_ok=True)
    matches=[];tt=time.perf_counter()
    if engine_hashes()!=data['engine']:raise ValueError('engine changed')
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers,initializer=init,initargs=(roster,)) as pool:
        for n in range(1,count+1):
            rd=out/f'r{n:02d}';file=rd/'complete.json'
            if file.exists():
                obj=load(file);assert obj['run']==run and obj['round']==n
                matches+=obj['games'];continue
            pairs=schedule(data,matches,n);save(rd/'draw.json',pairs)
            players=[p for pair in pairs for p in pair[:2]if p]
            assert sorted(players)==sorted(roster)
            def speed(pair):
                return sum(roster[p]['adapter']in ('dh-search','druid')for p in pair[:2] if p)
            pending={};results={}
            for a,b,seed in sorted(pairs,key=speed,reverse=True):
                if b is None:results[a]=dict(a=a,b=b,round=n);continue
                task=(a,b,seed,str(rd),run);pending[pool.submit(work,task)]=task
            print('round',n,'tables',len(pending),'elapsed',round(time.perf_counter()-tt),flush=True)
            failures=[]
            for future in concurrent.futures.as_completed(pending):
                task=pending[future];rec=future.result();rec['round']=n
                if 'error'in rec:
                    save(rd/f"issue-{task[2]}.json",rec);failures.append(task)
                    print('problem',task[:3],rec['error'][-300:],flush=True);continue
                results[rec['a']]=rec
                if len(results)%10==0:print('progress',n,len(results),round(time.perf_counter()-tt),flush=True)
            for task in failures:
                rec=pool.submit(work,task).result()
                if 'error'in rec:raise RuntimeError(rec)
                rec['round']=n;results[rec['a']]=rec
            games=[results[a]for a,b,_ in pairs]
            matches+=games;table=score(data,matches)
            save(file,dict(run=run,round=n,games=games,standings=table))
            save(out/'progress.json',dict(run=run,round=n,standings=table))
            print('complete',n,len(matches),'elapsed',round(time.perf_counter()-tt),'top',[(r['id'],r['points'])for r in table[:4]],flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--workers',type=int,default=5);p.add_argument('--through',type=int,default=10)
    a=p.parse_args();f=HOME/'frozen.json'
    data=load(f)if f.exists()else freeze()
    assert digest({k:v for k,v in data.items()if k!='run'})==data['run']
    assert all(hashfile(path)==h for path,h in data['scripts'].items())
    play_all(data,a.workers,a.through)
