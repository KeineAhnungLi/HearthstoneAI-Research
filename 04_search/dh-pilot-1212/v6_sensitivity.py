"""Blinded reliability check on unseen active seeds, never fed back into the fit.
Keep a first, seed-ordered sample of 64 test roots having a nonzero reference delta.
For each, repeat 4 identical worlds with greedy frozen B, plus 8 *new* worlds
with ReferenceScore. No adaptation on the test outcomes. Compare directions.
"""
from v6_sample import D,read,write,owner,step,public,digest,load,mark,restore,load_pilot,sim,BIN,preference,run_path,PlanView,match
from v6_fit import FROM,group,check,PLAN
import csv,sys,time,traceback
from collections import Counter
OUT=D/'sensitivity'
def same(b,r,j,env,ds,models):
    s=env['state'];view=public(b,s)
    assert digest(view)==r['root']
    path=r['paths'][j];ref=PlanView(b,s,view)
    steps=[]
    for a in path['actions']+[[path['end_key'],path['stop_key'],'END']]:
        i=match(view,a)
        if i is None:
            alias=ref.view(b,s)
            assert alias['legal_actions']==view['legal_actions']
            i=match(alias,a)
        assert i is not None and owner(s)==r['seat']-1 and s['turn']==r['turn']
        s=step(b,s,i);steps.append(i)
        if a[2]!='END':view=public(b,s)
    forced=steps[:]
    while not s['over']:
        if len(steps)>500:raise ValueError('did not finish')
        i=0 if len(public(b,s)['legal_actions'])==1 else preference(b,s,ds,models,'dh')
        s=step(b,s,i);steps.append(i)
    return dict(score={'WON':1,'LOST':0,'TIED':.5}[s['players'][r['seat']-1]['result']],
         indices=steps[len(forced):],forced=forced,order=env['deckDigest'],turn=s['turn'],which=j)
def trial(b,r,ds,models):
    s=b.send(dict(command='new',seed=r['seed'],decks=[ds['dh'][0]]*2))
    for i in r['prefix']:s=step(b,s,i)
    assert digest(public(b,s))==r['root']
    m=mark(b,s)
    try:
        assert m['inventoryDigest']==r['inventory'] and m['deckDigest']==r['initial_order']
        result=dict(seed=r['seed'],turn=r['turn'],root=r['root'],top=r['top_split'],delta=r['delta'],rates=r['rates'])
        seen={m['deckDigest']}
        for n,tag in [(4,'greedy'),(8,'redraw')]:
            runs=[]
            for w in range(n):
                loc=((r['seed']-FROM)*32+r['turn'])*8+w
                d,f=(r['decks'][w],r['futures'][w]) if tag=='greedy' else (140000000+loc,210000000+loc)
                for j in (0,1):
                    env=load(b,d,f)
                    assert env['inventoryDigest']==r['inventory']
                    if j==0:
                        assert env['deckDigest'] not in seen
                        seen.add(env['deckDigest'])
                    else:assert env['deckDigest']==runs[-1]['order']
                    if tag=='greedy':
                        original=r['runs'][w*2+j]
                        assert original['order']==env['deckDigest']
                        t=same(b,r,j,env,ds,models)
                        assert t['forced']==original['forced']
                    else:t=run_path(b,env,r,j)
                    runs.append(dict(future=f,deck=d,**t))
            rates=[sum(t['score'] for t in runs if t['which']==i)/n for i in (0,1)]
            result[tag]=dict(runs=runs,rates=rates,delta=rates[1]-rates[0])
        return result
    finally:restore(b)
def first(wait):
    seen=set();count=0
    for seed in range(FROM,FROM+10000):
        if group(seed)!='test':continue
        f=D/'sources'/f'{seed}.json'
        while not f.exists() and wait and not PLAN.exists() and not f.with_suffix('.fault').exists():time.sleep(4)
        if not f.exists():
            if f.with_suffix('.fault').exists():continue
            break
        for r in read(f)['rows']:
            if r['status']!='done' or not r['delta'] or r['root'] in seen:continue
            check(r,seed);seen.add(r['root'])
            yield count,r
            count+=1
            if count==64:return
def run(k,m):
    models,_,backend=load_pilot()
    from play_burn_mage import deck_spec
    ds={'dh':deck_spec(models['dh'])}
    sim.DLL=BIN;OUT.mkdir(exist_ok=True)
    start=time.time()
    with sim.quiet_bridge(backend.DOTNET) as b:
        for ix,r in first(True):
            if ix%m!=k:continue
            dst=OUT/(r['root']+'.json')
            if dst.exists():continue
            try:
                result=trial(b,r,ds,models)
                write(dst,result)
                print('checked',ix,r['seed'],r['turn'],round(time.time()-start,1),flush=True)
            except Exception:
                traceback.print_exc(limit=5)
                write(dst.with_suffix('.fault'),dict(seed=r['seed'],turn=r['turn'],reason=traceback.format_exc(limit=4)))
def report():
    plan=read(PLAN);ok={r[2] for r in plan['entries'] if r[-1]=='test'}
    items=[];faults=[];names=['greedy','redraw']
    for ix,r in first(False):
        assert r['root'] in ok
        f=OUT/(r['root']+'.json')
        if not f.exists():faults.append([r['seed'],r['turn']]);continue
        a=read(f);assert r['delta']==a['delta'] and a['root']==r['root']
        items.append(dict(seed=r['seed'],turn=r['turn'],root=r['root'],top=r['top_split'],delta=r['delta'],
          **{name:a[name]['delta'] for name in names},
          **{n:' / '.join(x[2] for x in p['actions']) for n,p in zip('AB',r['paths'])}))
    result=dict(complete=len(items),missing=faults)
    for name in names:
        def summary(rr):
            return dict(n=len(rr),same=sum(a[name]*a['delta']>0 for a in rr),tie=sum(a[name]==0 for a in rr),
                 opposite=sum(a[name]*a['delta']<0 for a in rr),
                 mean_signed_delta=sum(a[name]*(1 if a['delta']>0 else -1) for a in rr)/max(1,len(rr)))
        result[name]=dict(all=summary(items),strong=summary([a for a in items if abs(a['delta'])>=.5]))
    write(D/'sensitivity.json',result)
    with (D/'sensitivity.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(items[0]));w.writeheader();w.writerows(items)
    print(result)
if __name__=='__main__':
    if sys.argv[1]=='report':report()
    else:run(int(sys.argv[1]),int(sys.argv[2]))
