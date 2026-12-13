"""Build a split-preserving index. No update to either network or old artifacts."""
from v4_fair import OUT
from rank_data import SOURCE,read,write,code_id,HERE
from collections import Counter
from pathlib import Path
import csv
gates=[]
for f in sorted((OUT/'gate_cases').glob('*.json')):
    r=read(f);other=OUT/'gate_keep'/f.name
    k=read(other) if other.is_file() else r
    assert k['status']==r['status']=='done'
    assert [x['future'] for x in k['runs']]==[x['future'] for x in r['runs']]
    assert k['root']==r['root'] and k['points']['before']==r['points']['before']
    if k is r:assert r['arms']['both']['kind']=='keep_route'
    gates.append(dict(seed=r['seed'],gap=r['old_gap'],old_threshold=r['old_threshold'],
        threshold=r['arms']['both']['threshold'],choice=r['arms']['both']['kind'],
        old=r['points']['before'],keep=k['points']['after'],both=r['points']['after'],
        original=' / '.join(x['selected'] for x in r['before']),
        revised=' / '.join(x['selected'] for x in r['after'])))
assert len(gates)==9
with (OUT/'gate.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(gates[0]));w.writeheader();w.writerows(gates)
train=[];seeds=set();roots=set();counts=Counter();decisive=Counter()
for group,d in [('old',SOURCE),('recovered',OUT/'recovered'),('extra',OUT/'labeled')]:
    for f in sorted(d.glob('*.json')):
        r=read(f)
        if r['status']!='done':continue
        assert r['seed'] not in seeds and r['root'] not in roots
        seeds.add(r['seed']);roots.add(r['root'])
        if r['split'] not in ('train','new_train'):continue
        assert (group=='extra')==(r['split']=='new_train')
        a={(x['future'],x['which']):x['score'] for x in r['runs']}
        assert len(a)==8
        assert all(r['rates'][j]==sum(a[k,j] for k in r['futures'])/4 for j in (0,1))
        assert r['rates'][1]-r['rates'][0]==r['delta']
        counts[group]+=1;decisive[group]+=int(bool(r['delta']))
        train.append(dict(seed=r['seed'],group=group,file=f.relative_to(OUT.parent).as_posix()))
write(OUT/'training_index.json',train)
allnew=sorted((OUT/'train_only').glob('*.json'))
no_pairs=[read(f)['seed'] for f in allnew if read(f)['status']=='no_pair']
missing=[read(f)['seed'] for f in allnew if read(f)['seed'] not in no_pairs and read(f)['seed'] not in seeds]
assert counts['extra']+len(no_pairs)+len(missing)==96
write(OUT/'summary.json',dict(counts=dict(counts),different=dict(decisive),train=len(train),
    missing=missing,no_pair=no_pairs,gates=gates,totals={k:sum(x[k] for x in gates) for k in ('old','keep','both')},
    inputs=code_id(list(HERE.glob('v4_*.py'))+[SOURCE.parent/'weights.json'])))
print(counts,decisive,len(train),missing,no_pairs,read(OUT/'summary.json')['totals'])
