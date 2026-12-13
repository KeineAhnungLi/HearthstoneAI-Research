"""Post-hoc replay on TWO known deterministic trees, no engine calls.
A beam only receives a node once it has paid for it. Tie ordering uses public labels.
Infeasible or stochastic siblings cause an explicit stop. No result-based tuning.
"""
from summarize import HERE,read,save
from collections import defaultdict
OUT=HERE/'diagnostics'
WIDTH=4
def run(file):
    d=read(OUT/file)
    assert not d['n_pending'] and not d['cuts']
    children=defaultdict(list)
    for r in d['paths']:children[tuple(r['path'][:-1])].append(r)
    def order(r):return (-r['value'],len(r['labels']),tuple(r['labels']))
    q=[()];count=0;ended=[];stats=[]
    while q:
        nxt=[];used=0
        for p in q:
            assert children[p]
            for r in children[p]:
                used+=1
                if r['status']=='ended':ended.append(r)
                elif r['status']=='progress':nxt.append(r)
                else:raise RuntimeError('Only complete deterministic archived trees')
        count+=used
        q=[tuple(r['path']) for r in sorted(nxt,key=order)[:WIDTH]]
        stats.append(dict(probes=used,kept=[list(p) for p in q]))
    selected=min(ended,key=order)
    best=max(r['value'] for r in d['paths'] if r['status']=='ended')
    return dict(case=d['case'],count=count,full=d['n_probes'],selected=selected,best_full=best,regret=best-selected['value'],layer=stats)
if __name__=='__main__':
    result=dict(post_hoc=True,width=WIDTH,actual_elapsed_time_measured=False,
                cases=[run('Q03_to_end.json'),run('Q06.json')])
    for r in result['cases']:print(r['case'],r['count'],r['full'],r['regret'],r['selected']['labels'])
    save(OUT/'budget_replay.json',result)
