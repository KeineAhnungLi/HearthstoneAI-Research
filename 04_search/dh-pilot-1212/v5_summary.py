"""Cross-check the 27 real policy splits with same-observation re-pricing."""
from v5_forks import *
from v5_fit import SCALE
import csv
def run():
    protocol()
    with (D/'pairs.csv').open('r',encoding='utf-8-sig') as src:
        need=[r for r in csv.DictReader(src) if r['left']=='new' and r['right']=='old' and r['first_step']!='']
    checks=[];different=0
    for entry in need:
        k=int(entry['seed']);case=read(FORK/f'{k}.json')
        assert case['reproduced'] and case['root']==entry['key'] and int(entry['first_step'])==case['diff']
        assert case['status']=='done' and len(case['runs'])==8
        assert len({z['future'] for z in case['runs']})==8
        costs=case['shadow']
        assert (costs['refit']['action_keys']!=costs['new']['action_keys'])==case['context_changed']
        n=case['points']['new'];o=case['points']['old']
        if case['context_changed']:
            assert costs['refit']['action_keys']==costs['old']['action_keys']
        q=dict(seed=k,turn=case['turn'],first_step=case['diff'],new_mirror_points=case['mirror'],
               adaptive_vs_refit_changed=case['context_changed'],new_points=n,old_points=o,
               new_suffix=' / '.join(case['moves']['new']),old_suffix=' / '.join(case['moves']['old']))
        for name,res in costs.items():
            q[name+'_plan']=' / '.join(res['labels'])
        checks.append(q)
    with (D/'forks.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(checks[0]));w.writeheader();w.writerows(checks)
    def summary(items):
        return dict(n=len(items),new_better=sum(r['new_points']>r['old_points'] for r in items),
          old_better=sum(r['new_points']<r['old_points'] for r in items),
          equal=sum(r['new_points']==r['old_points'] for r in items),
          new_points=sum(r['new_points'] for r in items),old_points=sum(r['old_points'] for r in items))
    counts=Counter();failed=[];mod=read(WEIGHT);examples={}
    for f in OUT.glob('*.json'):
        game=read(f)
        counts.update({k:game[k] for k in ['n','cache_hits','probes','sec']})
        for r in game['trace']:
            if r['detail'].get('projection_error'):
                failed.append(dict(file=f.name,step=r['step'],turn=r['turn'],key=r['key'],reason=r['detail']['projection_error'],selected=r['selected']))
    for race in (-1.,1.):
        g=dict(race=race,late=-1.,resource=0.,danger=0.,deficit=0.)
        examples[str(race)]=.52+local_weights(mod,g)['face_damage']/SCALE/4
    result=dict(all=summary(checks),adaptive_vs_refit=summary([r for r in checks if r['adaptive_vs_refit_changed']]),
                counters=counts,projection_errors=failed,early_face_coefficients=examples)
    write(D/'fork_summary.json',result)
    print(result['all'],result['adaptive_vs_refit'],counts,len(failed))
if __name__=='__main__':run()
