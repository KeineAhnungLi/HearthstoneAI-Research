"""Replay a matched control manifest using the same offline loop and frozen models."""
import sys,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tactics.duel import H,R,ac,read,write,sha,play
import concurrent.futures
from tactics.precise import Precise
def run(job):
    label,pattern,mode,slot,n=job
    import torch,arena
    from ai_contract import EngineSession
    from deck_policy import PolicyRunner
    torch.set_num_threads(1);arena.ROOT=ac.BUILD/'bridge';arena.HERO['mage']='HERO_08'
    conf=read(ac.OUT/'manifest.json')
    assert all(sha(arena.ROOT/k)==v for k,v in conf['engine'].items())
    rivals={}
    for name,(hero,slug)in ac.RIVALS.items():
        f=ac.OTHER/(slug+'.pt')
        assert sha(f)==conf['opponents'][name]['checkpoint_sha256']
        rivals[name]=arena.bound(PolicyRunner(f),hero,conf['opponents'][name]['cards'])
    dest=H/label/mode;dest.mkdir(exist_ok=True,parents=True)
    files=[H/f for f in ('policy.py','instant.py','horizon.py','precise.py','rerun.py','duel.py')]+[R/'math/burn_planner.py',R/'math/finish_window.py',R/'model/deck_policy.py',ac.OTHER/'arena.py']
    hashes={f.name:sha(f) for f in files}
    targets={x['id']:x for x in read(R/'variants/targets.json')}
    control=H/label/'plain'
    with (dest/f'engine-{slot}.log').open('a',encoding='utf8') as log,torch.inference_mode():
        br=arena.Bridge(ac.RUNTIME,log);idx=None;count=0
        try:
            for f in sorted(control.glob(pattern))[slot::n]:
                spec=read(f)['spec']
                assert spec['mode']=='plain' and spec['base']==arena.digest(conf)
                assert all(hashes[k]==v for k,v in spec['files'].items())
                spec.update(mode=mode,files=hashes)
                out=dest/f.name
                if out.exists():
                    assert read(out)['spec']==spec
                    continue
                if idx!=spec['deck']:
                    idx=spec['deck'];runner,mhash,why=ac.candidate_checkpoint(idx,PolicyRunner)
                    assert why is None and spec['mage']==mhash and spec['deck_hash']==arena.digest(targets[idx]['cards'])
                    mage=arena.bound(runner,'mage',targets[idx]['cards'])
                g=play(br,arena,EngineSession,spec,mage,rivals[spec['opponent']],Precise,'full')
                write(out,g);count+=1
                print(f.name,g['result'],round(g['planner_s'],3),flush=True)
        finally:br.close()
        return count
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--label',default='independent',choices=['confirmation','independent'])
    p.add_argument('--pattern',default='m*.json')
    p.add_argument('--workers',default=3,type=int,choices=[1,2,3,4])
    a=p.parse_args()
    if a.pattern=='m*.json':assert len(list((H/a.label/'plain').glob(a.pattern)))==384
    with concurrent.futures.ProcessPoolExecutor(max_workers=a.workers) as pool:
        print('Saved',sum(pool.map(run,[(a.label,a.pattern,'precise',i,a.workers)for i in range(a.workers)])))
