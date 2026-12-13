"""Replay the exact V6 split and fit without engine or PPO. Never change published coefficients."""
from pathlib import Path
import hashlib,json,sys,zipfile,os
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
os.environ.setdefault("OPENBLAS_NUM_THREADS","1")
from v5_fit import train,metrics,predict,validated
from v6_fit import fold,light,group,check
src=here/'diagnostics/rank_v6'
def obj(p):return json.loads(p.read_bytes())
def fit():
    index=obj(src/'active_index.json')
    rows={'train':[],'test':[]}
    with zipfile.ZipFile(src/'sources.zip')as data:
        last,found=None,set()
        for seed,j,rid,split in index['entries']:
            if seed!=last:
                payload=data.read(f'{seed}.json')
                assert hashlib.sha256(payload).hexdigest()==index['source_sha256'][str(seed)]
                seq=json.loads(payload)['rows'];last=seed
            row=seq[j]
            assert rid==row['root'] and rid not in found and group(seed)==split
            found.add(rid);check(row,seed);rows[split].append(light(row))
    rs=rows['train'];test=rows['test']
    assert len(rs)==3813 and len(test)==395 and not {x['seed'] for x in rs}&{x['seed']for x in test}
    for kind in ('fixed','adaptive'):
        old=obj(src/f'{kind}.json')
        sig=hashlib.sha256(json.dumps(rs,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        assert sig==old['training_digest']
        model=train(rs,old['reg'],kind=='adaptive')
        def flatten(m):
            return list(m['fixed'].values())+[x for w in m['modulation'].values()for x in w.values()]
        a,b=flatten(model),flatten(old)
        assert len(a)==len(b)
        err=max(abs(x-y)for x,y in zip(a,b))
        assert err<1e-8,err
        print(kind,model['reg'],'parameters',len(a),'max_abs_error',err)
        print('test',metrics(test,[predict(r,model) for r in test]))
        out=here.parents[1]/'.work'/'refit';out.mkdir(parents=True,exist_ok=True)
        (out/(kind+'.json')).write_text(json.dumps(model,indent=2),encoding='utf-8')
if __name__=='__main__':fit()
