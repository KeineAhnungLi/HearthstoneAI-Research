"""Rebuild one stored active root and verify one paired world against the actual engine."""
import sys,json
from v6_sample import D,BIN,load_pilot,sim,read,load,mark,restore,step,public,digest,run_path,owner,token
def replay(seed,turn,world):
    assert 0<=world<4
    g=read(D/'sources'/f'{seed}.json')
    r=next(x for x in g['rows'] if x['turn']==turn and x['status']=='done')
    models,_,backend=load_pilot()
    from play_burn_mage import deck_spec
    sim.DLL=BIN;deck=deck_spec(models['dh'])[0]
    with sim.quiet_bridge(backend.DOTNET) as b:
        s=b.send(dict(command='new',seed=seed,decks=[deck]*2))
        for i in r['prefix']:
            v=public(b,s)
            print(s['turn'],owner(s)+1,token(v,i))
            s=step(b,s,i)
        assert digest(public(b,s))==r['root'] and s['turn']==turn
        print('root',r['root'],json.dumps(r['start'],ensure_ascii=False))
        d=r['decks'][world];f=r['futures'][world];m=mark(b,s)
        try:
            assert m['deckDigest']==r['initial_order'] and m['inventoryDigest']==r['inventory']
            for j in (0,1):
                branch=load(b,d,f);v=public(b,branch['state'])
                assert digest(v)==r['root'] and branch['inventoryDigest']==r['inventory']
                out=run_path(b,branch,r,j)
                assert dict(deck=d,future=f,**out)==r['runs'][2*world+j]
                path=r['paths'][j]
                print('AB'[j],path['votes'],' / '.join(a[2] for a in path['actions']),' / 结束回合',
                '得分',out['score'],'终局回合',out['turn'],'牌序',out['order'])
        finally:
            restored=restore(b)
            assert restored['deckDigest']==m['deckDigest'] and digest(public(b,restored['state']))==r['root']
        print('两条路线、终局动作、得分和原存档都已核对。')
if __name__=='__main__':replay(*map(int,sys.argv[1:]))
