"""Seal a complete, seed-ordered prefix. No training until 1,000 distinct informative training roots.
All labels used for fitting have four independently shuffled paired continuations.
"""
from v6_sample import init, D,BIN,read,write,code_id,freeze,HERE,OLD,WEIGHT
from v5_fit import KEYS,TRIALS,train,predict,metrics,oldmodel,validated,OLD_D,load_scorer
from collections import Counter
from hashlib import sha256
import json,time,sys,csv
FROM=13000000
N_MIN=1000
SPLIT=D/'fit_protocol.json'
PLAN=D/'active_index.json'
def group(seed):
    return 'test' if seed%11==0 else 'train'
def fold(seed):
    return int(sha256(str(seed).encode()).hexdigest()[:10],16)%5
def require(x,message):
    if not x:raise ValueError(message)
def check(r,seed):
    validated(r)
    assert r['seed']==seed and r['split']=='active_train'
    assert min(r['counts'])>=2 and r['turn'] in range(3,21)
    assert r['seat'] in (1,2) and r['root'] and r['inventory']
    assert r['decks']==[40000000+4*((seed-FROM)*32+r['turn'])+i for i in range(4)]
    assert r['futures']==[d+40000000 for d in r['decks']]
    assert all(p['actions'] and p['end_key'] and p['stop_key'] for p in r['paths'])
    assert r['paths'][0]['end']!=r['paths'][1]['end']
    gaps=[x-y for x,y in zip(*[p['votes'] for p in r['paths']])]
    assert len(gaps)==3 and min(gaps)<-.005 and max(gaps)>.005
    assert len({p['order'] for p in r['runs']}|{r['initial_order']})==5
    for j,(deck,future) in enumerate(zip(r['decks'],r['futures'])):
        x,y=r['runs'][2*j:2*j+2]
        assert x['order']==y['order'] and x['deck']==y['deck']==deck and x['future']==y['future']==future
        assert x['which']==0 and y['which']==1
        assert all(len(z['forced'])==len(r['paths'][z['which']]['actions'])+1 for z in (x,y))
def plan():
    init();load_scorer()
    freeze(SPLIT,dict(source=code_id([HERE/'v6_fit.py',D/'sampling.json',HERE/'v5_fit.py',BIN,WEIGHT,OLD]),
       sample='first contiguous block of fresh seeds including whole last game; deduplicate public root digests',
       min_nonzero_train=N_MIN,test='seed divisible by 11. No fitting, tuning or stopping on test outcomes',
       split='grouped by source game seed for test and CV. No legacy data. Ties 0.25 weight, same as v5',
       candidates=TRIALS,loss='v5 residual paired delta ridge; 5-fold MSE; same held-out score scale and caps',
       primary=['fixed vs old','adaptive vs old'],sensitivity='adaptive vs fixed',
       criterion='pairwise rank inversion (min gap > 0.005 each way); split top choices also reported separately'))
def light(r):
    return {k:r[k] for k in ('root','seed','stage','turn','seat','start','paths','rates','delta','top_split')}
def tally(rows):
    return dict(n=len(rows),origins=len({r['seed'] for r in rows}),nonzero=sum(bool(r['delta']) for r in rows),
                top=sum(r['top_split'] for r in rows),top_nonzero=sum(r['top_split'] and bool(r['delta']) for r in rows),
                stages=dict(Counter(r['stage'] for r in rows)),turns=dict(Counter(str(r['turn']) for r in rows)),
                gaps=dict(Counter(str(abs(r['delta'])) for r in rows)))
def ledger(wait=False):
    plan();seed=FROM;seen=set();entries=[];train_n=0;counts=Counter();reasons=Counter()
    dup=0;last=0;files={};roots={'train':[],'test':[]}
    while train_n<N_MIN:
        file=D/'sources'/f'{seed}.json'
        if not file.is_file():
            if file.with_suffix('.fault').exists():
                reasons['source fault']+=1;seed+=1;continue
            if time.monotonic()-last>=20 or not wait:
                print(seed-FROM,'source games,',len(entries),'unique,',train_n,'train nonzero,',
                      counts['top_nz'],'top-choice train nonzero,',dict(reasons),flush=True)
                last=time.monotonic()
            if not wait:return
            time.sleep(2);continue
        g=read(file);assert g['seed']==seed
        files[str(seed)]=sha256(file.read_bytes()).hexdigest()
        counts.update(g['stats']);which=group(seed)
        for j,r in enumerate(g['rows']):
            if r['status']!='done':reasons[r['reason']]+=1;continue
            check(r,seed)
            if r['root'] in seen:dup+=1;continue
            seen.add(r['root'])
            entries.append([seed,j,r['root'],which]);roots[which].append(light(r))
            if which=='train' and r['delta']:
                train_n+=1;counts['top_nz']+=r['top_split']
        seed+=1
    (D/'end_sampling').touch(exist_ok=True)
    summary={k:tally(v) for k,v in roots.items()}
    freeze(PLAN,dict(games=seed-FROM,last=seed-1,stats=dict(counts),unusable=dict(reasons),duplicates=dup,summary=summary,
                       source_sha256=files,entries=entries))
    print('Sealed',summary,flush=True)
    return roots
def cv(rs,dyn,stamp):
    folds=[fold(r['seed']) for r in rs];results=[]
    for lam in TRIALS:
        fits={i:train([r for r,f in zip(rs,folds) if i!=f],lam,dyn) for i in range(5)}
        preds=[predict(r,fits[f]) for r,f in zip(rs,folds)]
        results.append(dict(lam=lam,**metrics(rs,preds)))
    selected=min(results,key=lambda x:(x['mse'],-x['lam']))['lam']
    return dict(train(rs,selected,dyn),selection=results,training_ids=[r['seed'] for r in rs],
                training_digest=stamp,informative=sum(bool(r['delta']) for r in rs),
                inputs=code_id([SPLIT,PLAN,HERE/'v6_fit.py',HERE/'v5_fit.py',HERE/'turn_rank_features.py']))
def evaluate(held,models):
    def describe(rs):
        out={}
        for name,m in models.items():
            vals=[predict(r,m) for r in rs]
            d=metrics(rs,vals)
            d['pair_order_hits']=sum((r['delta']>0)==(p>0) for r,p in zip(rs,vals) if r['delta'])
            out[name]=d
        return out
    summary={k:describe(rs) for k,rs in [('all',held),('top',[r for r in held if r['top_split']]),('nonzero',[r for r in held if r['delta']])] if rs}
    write(D/'offline.json',summary)
    print('untouched fresh evaluation',[(k,v['hits'],v['informative'],round(v['mse'],5)) for k,v in summary['all'].items()],flush=True)
    with (D/'offline.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(['seed','turn','seat','root','top_split','delta_B_minus_A','A','B',*models])
        for r in held:writer.writerow([r['seed'],r['turn'],r['seat'],r['root'],r['top_split'],r['delta'],
              *[' / '.join(a[2] for a in p['actions']) for p in r['paths']],*[predict(r,m) for m in models.values()]])
def fit(roots):
    if not roots:raise RuntimeError('Insufficient informative train roots')
    rs=roots['train'];held=roots['test']
    assert len({r['root'] for r in rs if r['delta']})>=N_MIN
    assert not set(r['seed'] for r in rs).intersection(r['seed'] for r in held)
    oldseeds={r['seed'] for r in read(OLD_D/'protocol.json')['roots']}
    assert not set(r['seed'] for r in rs+held).intersection(oldseeds|set(range(16000000,16000080)))
    stamp=sha256(json.dumps(rs,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    models=dict(manual=None,old=oldmodel(),v5=read(WEIGHT))
    for name in ['fixed','adaptive']:
        model=cv(rs,name=='adaptive',stamp)
        freeze(D/(name+'.json'),model);models[name]=model
        print(name,model['n_train'],model['reg'],model['informative'],flush=True)
    evaluate(held,models)
if __name__=='__main__':
    if sys.argv[1]=='status':ledger()
    elif sys.argv[1] in ('wait','fit'):fit(ledger(sys.argv[1]=='wait'))
    else:raise ValueError('use status / wait / fit')
