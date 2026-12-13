"""Post-hoc deterministic extension on the known human example. No new seed or weight changes."""
import turn_diagnostic as diag
from time import perf_counter
from summarize import read,save
from tempo_search import digest

def main():
    d=diag.RUN/'Q03'; sealed=read(d/'A.json')
    previous=read(diag.OUT/'Q03.json')
    assert diag.COEFF==previous['coefficients']
    diag.CAP=600
    models,_,backend=diag.load_pilot()
    with diag.quiet_bridge(backend.DOTNET) as b:
        state,root=diag.restore(b,models,d,sealed)
        t=perf_counter()
        report=diag.enumerate_turn(b,state,root,sealed)
        report['elapsed_ms']=round((perf_counter()-t)*1000,1)
    assert report['paths'][:len(previous['paths'])]==previous['paths']
    complete=[r for r in report['paths'] if r['status']=='ended']
    best=max(r['value'] for r in complete)
    winners=[r for r in complete if r['value']==best]
    report.update(case='Q03',prior_paths_reproduced=len(previous['paths']),best=best,best_ended=winners,
                  unique_public_endpoints=len({r['context_excluding_history'] for r in complete}))
    save(diag.OUT/'Q03_to_end.json',report)
    print({k:report[k] for k in ('elapsed_ms','best','n_probes','n_complete','n_pending','cuts','max_depth','unique_public_endpoints')})
    for r in winners[:3]:print(r['labels'],r['terms'])
if __name__=='__main__':main()
