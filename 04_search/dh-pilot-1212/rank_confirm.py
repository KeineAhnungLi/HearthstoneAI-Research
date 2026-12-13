"""After evaluation only. Re-fork every changed turn at the first different action.
Play both recorded suffixes from the common observed state; never force a decision
through a changed public observation. Fixed downstream policies, new random streams.
"""
import sys,json,traceback
from rank_data import ROOT,read,write,sim,BIN,load_pilot,step,owner,preference,public,digest,brief
from rank_arena import OUT,POINTS,_verified
from hybrid_proof import match
CONF=ROOT/'confirm'
def schedule():
    p=read(ROOT/'protocol.json')
    for i,k in enumerate(p['mirror_seeds']):yield i,k,0,[(1,'mirror'),(2,'mirror')]
    for i,k in enumerate(p['dk_seeds']):
        for seat in (1,2):yield len(p['mirror_seeds'])+2*i+seat-1,k,seat,[(seat,'learned'),(seat,'manual')]
def traces(seed,group):
    return [[json.loads(x) for x in (OUT/f'{seed}_{seat}_{arm}.jsonl').read_text('utf8').splitlines()] for seat,arm in group]
def first(tr):
    for j,(a,b) in enumerate(zip(*tr)):
        if a['key']!=b['key']:raise ValueError('public states differ before first action change')
        if a['action_key']!=b['action_key']:
            assert a['actor_seat']==b['actor_seat'] and {a['player'],b['player']}=={'learned','manual'}
            return j
    assert len(tr[0])==len(tr[1])
    return None
def force(b,s,row):
    v=public(b,s)
    i=match(v,[row['key'],row['action_key']])
    if i is None or i!=row['index'] or owner(s)+1!=row['actor_seat']:raise ValueError(f"changed visible input at {row['step']}")
    return step(b,s,i)
def case(b,ds,m,index,seed,seat,group):
    rec=[_verified(seed,j,k) for j,k in group]
    tr=traces(seed,group);j=first(tr)
    out=dict(seed=seed,seat=seat,step=j,arm='mirror' if not seat else 'dk')
    if j is None:return dict(**out,status='identical')
    actor=tr[0][j]['actor_seat']-1
    roles=['blood' if x=='blood' else 'dh' for x in rec[0]['participants']]
    s=b.send(dict(command='new',seed=seed,decks=[ds[k][0] for k in roles]))
    for row in tr[0][:j]:s=force(b,s,row)
    v=public(b,s);assert digest(v)==tr[0][j]['key']
    root=b.send(dict(command='save'))['saveId']
    t=s['turn'];lines={a[j]['player']:[x for x in a[j:] if x['turn']==t] for a in tr}
    out.update(saveId=root,roles=roles,actor=actor+1,turn=t,start=brief(v['context']),root=digest(v),
        lines={k:[r['selected'] for r in line] for k,line in lines.items()},runs=[])
    for i in range(4):
        future=12160000+10*index+i
        pair=dict(future=future)
        for k in ('manual','learned'):
            s=b.send(dict(command='ai_rollout_load',saveId=root,futureSeed=future))
            try:
                for row in lines[k]:s=force(b,s,row)
            except ValueError as err:
                return dict(**out,status='unmatched',error=str(err))
            if not s['over'] and (owner(s)==actor or s['turn']==t):return dict(**out,status='no_handoff')
            actions=[]
            while not s['over']:
                if len(actions)>=500:raise RuntimeError('no terminal result')
                a=preference(b,s,ds,m,roles[owner(s)])
                actions.append(a);s=step(b,s,a)
            pair[k]=dict(score=POINTS[s['players'][actor]['result']],turn=s['turn'],indices=actions)
        out['runs'].append(pair)
    out.update(status='done',rates={k:sum(rr[k]['score'] for rr in out['runs'])/4 for k in lines})
    return out
def run():
    CONF.mkdir(exist_ok=True)
    m,_,be=load_pilot();sim.DLL=BIN
    from play_burn_mage import deck_spec
    ds={k:deck_spec(m[k]) for k in m}
    with sim.quiet_bridge(be.DOTNET) as b:
        for item in schedule():
            index,seed,seat,group=item
            if index%int(sys.argv[2])!=int(sys.argv[1]):continue
            f=CONF/f'{seed}_{seat}.json'
            if f.is_file() or not all((OUT/f'{seed}_{j}_{k}.json').exists() for j,k in group):continue
            try:
                out=case(b,ds,m,*item);write(f,out)
                print(seed,seat,out['status'],out.get('rates'),flush=True)
            except Exception as e:
                traceback.print_exc(limit=4);write(f.with_suffix('.fault'),dict(error=repr(e)))
if __name__=='__main__':run()
