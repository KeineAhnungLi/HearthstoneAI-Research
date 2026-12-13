"""Independent direct replication requested as a larger sample.
Frozen after the first 32 seeds. No weight, policy, or budget changes.
"""
from rank_arena import ROOT,OUT,play,_verified,_base,games,lock
from rank_fit import load_scorer,WEIGHTS
from run_pilot import read,write,code_id
from rank_confirm import case,CONF
import sys,traceback
def extra():
    lock()
    ids=list(range(12153000,12153048))
    f=ROOT/'replication.json'
    meta=dict(mirror_seeds=ids,inputs=code_id([WEIGHTS,games.HERE/'rank_extra.py',games.HERE/'rank_arena.py']),
        note='fixed 48 new mirror pairs after reading first 32 pairs; no stopping by outcome')
    if not f.exists():write(f,meta)
    assert read(f)==meta
    return ids
def rows():
    output=[]
    for seed in extra():
        a,b=[_verified(seed,i,'mirror') for i in (1,2)]
        assert a['root_key']==b['root_key']
        output.extend([dict(seed=seed,seat=k['seat'],learned=k['score']) for k in (a,b)])
    return output
def run():
    ids=extra()
    if sys.argv[1]=='init':return
    jobs=list(enumerate(ids))[int(sys.argv[1])::int(sys.argv[2])]
    m,_,be=games.load_pilot();games.sim.DLL=games.BIN;scorer=load_scorer()
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k]) for k in m}
    with games.sim.quiet_bridge(be.DOTNET) as b:
        cat,_=games.rules(b)
        for n,seed in jobs:
            for seat in (1,2):
                dest=_base(seed,seat,'mirror')
                if dest.with_suffix('.json').exists():_verified(seed,seat,'mirror');continue
                try:play(b,m,cat,scorer,seed,seat,'mirror')
                except Exception as ex:
                    traceback.print_exc(limit=5);write(dest.with_suffix('.fault'),dict(error=repr(ex)))
            if not (CONF/f'{seed}_0.json').exists():
                try:
                    ret=case(b,ds,m,100+n,seed,0,[(1,'mirror'),(2,'mirror')])
                    write(CONF/f'{seed}_0.json',ret)
                except Exception as ex:
                    traceback.print_exc(limit=5);write(CONF/f'{seed}_0.fault',dict(error=repr(ex)))
if __name__=='__main__':run()
