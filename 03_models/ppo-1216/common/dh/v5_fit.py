"""Small contextual, pairwise value model for the frozen V4 turn-policy interface.
All features bound once per decision are derived from the acting player's public root.
No deck identities, future state, opposing hidden cards or seed enter the scoring call.
"""
from pilot_entry import HERE
from run_pilot import read,write,code_id
from rank_fit import SCALE,CAP,WEIGHTS as OLD,load_scorer
from rank_panel import brief
import math,hashlib,json,sys,csv
from collections import Counter
V4=HERE/'diagnostics/rank_v4'
D=HERE/'diagnostics/rank_v5'
OLD_D=OLD.parent
WEIGHT=D/'conditional.json'
CONTROL=D/'refit_constant.json'
INDEX=V4/'training_index.json'
KEYS=('face_damage','life_change','our_attack','their_attack','durability_edge','keyword_edge',
      'free_trade_risk','delayed','hand_edge','coin','unused_mana','next_curve','reach','exposure','counter_pressure')
FACTORS={
 'danger':('life_change','their_attack','keyword_edge','exposure'),
 'race':('face_damage','reach','our_attack','delayed','counter_pressure'),
 'deficit':('our_attack','their_attack','durability_edge','free_trade_risk'),
 'resource':('hand_edge','next_curve','coin','reach'),
 'late':('face_damage','life_change','hand_edge','delayed','unused_mana','counter_pressure')
}
TRIALS=[3.,12.,48.,192.]
def sat(x):return min(1.,max(-1.,x))
def context(start,late):
    a,b=start['self'],start['opponent']
    def attack(p):return sum(max(0,x[1] or 0) for x in p['board'] if not x[3] and (x[2] or 0)>0)
    aa,bb=attack(a),attack(b)
    return dict(danger=sat((14.-a['hp']+bb)/14.),race=sat((18.-b['hp']+aa)/12.),
                deficit=sat((bb-aa)/6.),resource=sat((4.-a['hand'])/3.),late=1. if late else -1.)
def vecdiff(row,dynamic):
    a,b=row['paths']
    g=context(row['start'],row['stage']=='closing')
    x={k:b['x'][k]-a['x'][k] for k in KEYS}
    return list(x.values())+([g[f]*x[k] for f in FACTORS for k in FACTORS[f]] if dynamic else [])
def local_weights(model,g):
    w=dict(model['fixed'])
    for factor,betas in model['modulation'].items():
        for k,v in betas.items():w[k]+=v*g[factor]
    return w
class Conditional:
    def __init__(self,model):
        self.model=model
        self.g=None
    def bind(self,view):
        self.start=brief(view['context']);self.g=None
    def __call__(self,x,base,late):
        if self.g is None or self.last!=late:
            self.last=late;self.g=context(self.start,late)
            self.weights=local_weights(self.model,self.g)
        return adjustment(self.weights,x,base,late)
def adjustment(w,x,base,late):
    cap=CAP['closing' if late else 'tempo']
    return max(-cap,min(cap,sum(w[k]*(x[k]-base[k]) for k in KEYS)/SCALE))
def train(rows,lam,dynamic):
    import numpy as np
    X=np.array([vecdiff(r,dynamic) for r in rows],dtype=float)
    y=np.array([r['delta']-SCALE*(r['paths'][1]['score']-r['paths'][0]['score']) for r in rows])
    mass=np.array([1. if r['delta']!=0 else .25 for r in rows])
    co=iter(map(float,np.linalg.solve(X.T@(mass[:,None]*X)+lam*np.eye(X.shape[1]),X.T@(mass*y))))
    fixed={k:next(co) for k in KEYS}
    mods={f:{k:next(co) for k in keys} for f,keys in FACTORS.items()} if dynamic else {}
    return dict(kind='public_root_modulated_ridge' if dynamic else 'fixed_ridge',reg=lam,
                fixed=fixed,modulation=mods,scale=SCALE,caps=CAP,n_train=len(rows))
def validated(r):
    assert r['status']=='done' and len(r['paths'])==2 and len(r['runs'])==8
    a,b=r['paths']
    assert a['score']>=b['score'] and all(all(k in p['x'] for k in KEYS) for p in (a,b))
    raw={(t['future'],t['which']):t['score'] for t in r['runs']}
    assert len(raw)==8 and len(set(r['futures']))==4 and set(raw.values())<={0,.5,1}
    assert [sum(raw[f,i] for f in r['futures'])/4 for i in (0,1)]==r['rates']
    assert r['rates'][1]-r['rates'][0]==r['delta']
    return r
def get_train():
    items=read(INDEX)
    held={r['seed'] for r in read(OLD_D/'protocol.json')['roots'] if r['split']!='train'}
    extra={r['seed'] for r in read(V4/'train_protocol.json')['roots'] if r['split']=='new_train'}
    rows=[]
    for entry in items:
        r=validated(read(V4.parent/entry['file']))
        assert r['seed']==entry['seed'] and r['split'] in ('train','new_train') and r['seed'] not in held
        assert (r['seed'] in extra)==(r['split']=='new_train')
        rows.append(r)
    assert len(rows)==len({r['seed'] for r in rows})==len({r['root'] for r in rows})==167
    assert len({f for r in rows for f in r['futures']})==4*len(rows)
    return rows
def predict(r,model):
    a,b=r['paths'];late=r['stage']=='closing';g=context(r['start'],late)
    adj=0 if model is None else adjustment(local_weights(model,g),b['x'],a['x'],late)
    return (b['score']-a['score']+adj)*SCALE
def metrics(rows,preds):
    n=len(rows);nonzero=sum(bool(r['delta']) for r in rows)
    return dict(n=n,informative=nonzero,hits=sum(r['delta']!=0 and (r['delta']>0)==(p>0) for r,p in zip(rows,preds)),
                changed=sum(p>0 for p in preds),changed_nonzero=sum(p>0 and r['delta']!=0 for r,p in zip(rows,preds)),
                chosen_rate=sum(r['rates'][int(p>0)] for r,p in zip(rows,preds))/n,
                regret=sum(max(r['rates'])-r['rates'][int(p>0)] for r,p in zip(rows,preds))/n,
                mse=sum((p-r['delta'])**2 for r,p in zip(rows,preds))/n)
def choose(rows,dyn):
    def fold(r):return int(r['root'][:10],16)%5
    cv=[]
    for lam in TRIALS:
        models={k:train([r for r in rows if fold(r)!=k],lam,dyn) for k in range(5)}
        scores=[predict(r,models[fold(r)]) for r in rows]
        cv.append(dict(lam=lam,**metrics(rows,scores)))
    lam=min(cv,key=lambda m:(m['mse'],-m['lam']))['lam']
    return dict(train(rows,lam,dyn),selection=cv,training_ids=[x['seed'] for x in rows],
        training_digest=hashlib.sha256(json.dumps([(r['root'],r['start'],r['paths'],r['rates']) for r in rows],
           sort_keys=True).encode()).hexdigest(),inputs=code_id([INDEX,HERE/'v5_fit.py',OLD,HERE/'turn_rank_features.py']))
def freeze(path,payload):
    if not path.exists():write(path,payload)
    if read(path)!=payload:raise RuntimeError('immutable artifact mismatch: '+str(path))
def oldmodel():
    old=read(OLD)
    assert tuple(old['weights'])==KEYS and old['manual_scale']==SCALE and old['cap']==CAP
    return dict(fixed=old['weights'],modulation={})
def fit():
    D.mkdir(exist_ok=True)
    rows=get_train();load_scorer()
    for dynamic,path in [(True,WEIGHT),(False,CONTROL)]:
        m=choose(rows,dynamic);freeze(path,m)
        print(path.name,len(rows),m['reg'],next(x for x in m['selection'] if x['lam']==m['reg']))
    old=load_scorer()
    for r in rows:
        a,b=r['paths']
        assert abs(predict(r,oldmodel())/SCALE-(b['score']-a['score']+old(b['x'],a['x'],r['stage']=='closing')))<1e-8
def offline():
    models={'manual':None,'old':oldmodel(),'refit':read(CONTROL),'new':read(WEIGHT)}
    rows=get_train();held={'validation':[],'test':[]}
    for j in read(OLD_D/'protocol.json')['roots']:
        if j['split']=='train':continue
        f=OLD_D/'forks'/f"{j['seed']}.json"
        r=read(f)
        if r['status']=='no_pair':continue
        if r['status']!='done':r=read(V4/'recovered'/f.name)
        assert r['split']==j['split'] and r['seed']==j['seed']
        held[j['split']].append(validated(r))
    pool=rows+held['validation']+held['test']
    for key in ('root','seed'):assert len({r[key] for r in pool})==len(pool)
    assert len({i for r in pool for i in r['futures']})==4*len(pool)
    result={};outputs=[]
    for group,rs in [('train',rows),*held.items()]:
        result[group]={}
        for name,m in models.items():
            vals=[predict(r,m) for r in rs]
            result[group][name]=metrics(rs,vals)
        for r in rs:
            outputs.append(dict(group=group,seed=r['seed'],stage=r['stage'],delta=r['delta'],
                **{name:predict(r,m) for name,m in models.items()}))
        print(group,[(k,v['hits'],v['informative'],v['changed'],round(v['mse'],4)) for k,v in result[group].items()])
    write(D/'offline.json',result)
    with (D/'offline.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(outputs[0]));w.writeheader();w.writerows(outputs)
if __name__=='__main__':
    fit();offline()
