"""A difference-of-values model. One observation per game, not per rollout."""
import json,math,hashlib
from collections import Counter
from rank_data import ROOT,SOURCE,manifest
from run_pilot import read,write,code_id
from pilot_entry import HERE
WEIGHTS=ROOT/'weights.json'
SCALE=.025  # prior conversion: 4 manual points ~ 10 percentage points
CAP={'closing':12.,'tempo':6.}
LAMBDAS=[.75,3.,12.,48.]
def delta_x(a,b,keys):
    return [b['x'][k]-a['x'][k] for k in keys]
def fit(rows,reg):
    import numpy as np
    keys=[k for k in rows[0]['paths'][0]['x'] if k!='manual']
    x=np.array([delta_x(*r['paths'],keys) for r in rows])
    y=np.array([r['delta']-SCALE*(r['paths'][1]['score']-r['paths'][0]['score']) for r in rows])
    w=np.array([1. if r['delta'] else .25 for r in rows])
    beta=np.linalg.solve(x.T@(x*w[:,None])+reg*np.eye(x.shape[1]),x.T@(w*y))
    return dict(weights=dict(zip(keys,map(float,beta))),reg=reg,manual_scale=SCALE,cap=CAP,
        kind='pairwise_ridge_public_difference_v1',train_ids=[r['seed'] for r in rows])
def make_scorer(model):
    def score(x,ref,late):
        c=model['cap']['closing' if late else 'tempo']
        adjust=sum(v*(x[k]-ref[k]) for k,v in model['weights'].items())/model['manual_scale']
        return max(-c,min(c,adjust))
    return score
def load_scorer():
    model=read(WEIGHTS)
    assert model['inputs']==source_hash()
    return make_scorer(model)
def source_hash():
    return code_id([HERE/k for k in ('rank_data.py','rank_fit.py','rank_arena.py','rank_panel.py','rank_compare.py',
        'turn_rank_features.py','hybrid_selective.py','hybrid_policy.py')]+[ROOT/'protocol.json'])
def evaluate(model,rows):
    scorer=make_scorer(model)
    pairs=[]
    for r in rows:
        a,b=r['paths']
        adj=scorer(b['x'],a['x'],r['stage']=='closing')
        diff=b['score']-a['score']
        pred=diff+adj
        pairs.append(dict(seed=r['seed'],stage=r['stage'],split=r['split'],opponent=r['other'],
          gap=r['delta'],rate_A=r['rates'][0],rate_B=r['rates'][1],manual_diff=diff,correction=adj,
          predicted_gap=pred*SCALE,choose_B=pred>0,turn=r['turn'],a=' / '.join(z[2] for z in a['actions']),
          b=' / '.join(z[2] for z in b['actions'])))
    nz=[p for p in pairs if p['gap']]
    def avg(fn):return sum(map(fn,pairs))/len(pairs) if pairs else 0.
    metrics=dict(n=len(pairs),informative=len(nz),ties=len(pairs)-len(nz),changed=sum(p['choose_B'] for p in pairs),
       manual_hits=sum(p['gap']<0 for p in nz),learned_hits=sum((p['gap']>0)==p['choose_B'] for p in nz),
       manual_rate=avg(lambda x:x['rate_A']),learned_rate=avg(lambda x:x['rate_B'] if x['choose_B'] else x['rate_A']),
       manual_regret=avg(lambda x:max(0,x['gap'])),learned_regret=avg(lambda x:max(0,-x['gap'] if x['choose_B'] else x['gap'])),
       mse=avg(lambda x:(x['predicted_gap']-x['gap'])**2))
    return metrics,pairs
def collect(meta,split):
    rows=[];faults=[];missing=[]
    for item in meta['roots']:
        if item['split']!=split:continue
        f=SOURCE/(str(item['seed'])+'.json')
        r=read(f) if f.exists() else {}
        if r.get('status')!='done':
            if f.with_suffix('.fault').exists():faults.append(read(f.with_suffix('.fault')))
            elif r.get('status')=='no_pair':missing.append(item['seed'])
            else:raise ValueError('in progress: '+str(item['seed']))
            continue
        assert all(r[k]==v for k,v in item.items())
        assert len(r['paths'])==2 and len(r['runs'])==8
        lookup={(x['future'],x['which']):x['score'] for x in r['runs']}
        scores=[sum(lookup[k,j] for k in item['futures'])/4 for j in (0,1)]
        assert scores==r['rates'] and scores[1]-scores[0]==r['delta']
        assert r['paths'][0]['score']>=r['paths'][1]['score']
        rows.append(r)
    return rows,dict(excluded=faults,missing=missing)
def run():
    meta=manifest()
    seeds=meta['mirror_seeds']+meta['dk_seeds']+[s for r in meta['roots'] for s in [r['seed']]+r['futures']]
    assert len(set(seeds))==len(seeds)
    train,t=collect(meta,'train')
    val,v=collect(meta,'validation')
    assert train and val
    # pick a ridge coefficient by validation MSE, never by the arena
    candidates=[fit(train,l) for l in LAMBDAS]
    validation=[dict(reg=m['reg'],**evaluate(m,val)[0]) for m in candidates]
    model=min(zip(candidates,validation),key=lambda r:(r[1]['mse'],-r[1]['reg']))[0]
    model.update(validation_ids=[r['seed'] for r in val],selection=validation,inputs=source_hash(),
        label_digest=hashlib.sha256(json.dumps([(r['seed'],r['root'],r['paths'],r['rates']) for r in train+val],
                              sort_keys=True).encode()).hexdigest())
    if WEIGHTS.exists():assert model==read(WEIGHTS),'do not overwrite an evaluated model'
    else:write(WEIGHTS,model)
    test,h=collect(meta,'test')
    roots=[x['root'] for x in train+val+test]
    assert len(roots)==len(set(roots)), 'duplicate root'
    data={};pairs=[]
    for split,rs,missing in [('train',train,t),('validation',val,v),('test',test,h)]:
        stat,p=evaluate(model,rs)
        data[split]=dict(**stat,**missing,phase=dict(Counter(r['stage'] for r in rs)))
        pairs.extend(p);print(split,stat,flush=True)
    print('lambda',model['reg'])
    write(ROOT/'offline.json',data);write(ROOT/'decisions.json',pairs)
if __name__=='__main__':run()
