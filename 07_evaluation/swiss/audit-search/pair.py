"""Locked opponents, decks, positions and seeds. Replace only DH search with its base."""
import sys,time,os,statistics
from pathlib import Path
import match as m
from match import HOME,save,load
ALT='pure-benchmark-mage';PPO='m01'
OUT=HOME/'audit-search'
for k in ('TEMP','TMP','TMPDIR','DOTNET_CLI_HOME'):os.environ[k]=str(OUT)
m.engine=lambda: m.Engine(m.RUN,open(OUT/f'bridge-{os.getpid()}.log','a',encoding='utf8'))
def run(wait):
    frozen=load(HOME/'frozen.json');entrants=frozen['entrants']
    search={k for k,r in entrants.items() if r['adapter'] in ('mage1','mage2','mage3')}
    assert len(search)==3 and all(entrants[k]['weights']==entrants[PPO]['weights']and entrants[k]['deck_hash']==entrants[PPO]['deck_hash'] for k in search)
    m.init(dict(entrants,**{ALT:entrants[PPO]}))
    import torch
    rows=[]
    with torch.inference_mode():
        for n in range(1,11):
            d=HOME/'league'/f'r{n:02d}'
            stop=time.monotonic()+500
            while wait and not (d/'complete.json').exists() and time.monotonic()<stop:time.sleep(4)
            if not (d/'complete.json').exists():break
            rd=load(d/'complete.json');assert rd['run']==frozen['run']
            for pair in rd['games']:
                for k in sorted(search.intersection([pair['a'],pair['b']])):
                    for g in pair['games']:
                        orig=load(d/g['file']);i=g['order'].index(k);op=g['order'][1-i]
                        cp=OUT/k/g['file']
                        bench=list(g['order']);bench[i]=ALT
                        if cp.exists():ctrl=load(cp)
                        else:
                            ctrl=m.match_game(bench,g['seed'])
                            ctrl['run']=frozen['run'];save(cp,ctrl)
                        assert ctrl['run']==frozen['run'] and ctrl['order']==bench and ctrl['opening']==orig['opening'] and ctrl['seed']==orig['seed']
                        assert (ctrl['first']==ALT)==(orig['first']==k)
                        step=None;reason=None
                        for j,(x,y)in enumerate(zip(orig['trace'],ctrl['trace'])):
                            assert x[10]==y[10] and x[:3]==y[:3],(k,g['file'],j)
                            if x[3]!=y[3]:
                                assert x[1]==i and x[4]==y[3],(k,g['file'],j,x[3:6],y[3:6])
                                step=j+1;reason=x[5];break
                        def point(w,me):return .5 if not w else int(w==me)
                        base=point(ctrl['winner'],ALT);actual=point(orig['winner'],k)
                        if not step:assert base==actual and len(orig['trace'])==len(ctrl['trace'])
                        rows.append(dict(id=k,op=op,round=n,seed=g['seed'],file=g['file'],seat=i,first=orig['first']==k,step=step,reason=reason,base=base,actual=actual,delta=actual-base))
            save(OUT/'matches.json',rows)
            print('round',n,'pairs',len(rows),'difference',sum(r['delta']for r in rows),flush=True)
    m.close()
if __name__=='__main__':run('--wait' in sys.argv)
