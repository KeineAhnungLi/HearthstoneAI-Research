"""Verify two recorded games directly through the frozen bridge, without search."""
import sys
from rank_confirm import traces,force
from rank_arena import _verified
from rank_data import sim,BIN,load_pilot
def replay(seed,seat=0):
    group=[(seat,'learned'),(seat,'manual')] if seat else [(1,'mirror'),(2,'mirror')]
    rec=[_verified(seed,k,arm) for k,arm in group]
    m,_,be=load_pilot();sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k])[0] for k in m}
    with sim.quiet_bridge(be.DOTNET) as b:
        for trace,game in zip(traces(seed,group),rec):
            s=b.send(dict(command='new',seed=seed,decks=[ds['blood' if x=='blood' else 'dh'] for x in game['participants']]))
            for row in trace:s=force(b,s,row)
            assert s['over'] and s['turn']==game['turn'] and game['results']=={
                name:p['result'] for name,p in zip(game['participants'],s['players'])}
            print(seed,game['arm'],game['seat'],len(trace),'actions verified',game['results'])
if __name__=='__main__': replay(*map(int,sys.argv[1:]))
