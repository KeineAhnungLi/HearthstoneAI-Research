"""Classify first mismatched field in excluded forks; never relax the gate."""
from rank_data import *
def compare(a,b,path=''):
    if type(a)!=type(b):return [path]
    if isinstance(a,dict):
        return [d for k in a.keys()|b.keys() for d in compare(a.get(k),b.get(k),path+'/'+str(k))]
    if isinstance(a,list):
        if len(a)!=len(b):return [path+'#length']
        return [d for i,(x,y) in enumerate(zip(a,b)) for d in compare(x,y,path+'/'+str(i))]
    return [] if a==b else [path]
def inspect(b,r):
    idx=len(r['runs']);future=r['futures'][idx//2];chosen=idx%2
    path=r['paths'][chosen]
    def load():
        return b.send(dict(command='ai_rollout_load',saveId=r['saveId'],futureSeed=future))
    s=load();seq=[]
    for a in path['actions']+[[path['end_key'],path['stop_key'],'END']]:
        v=public(b,s);i=match(v,a)
        if i is None:
            rt=load()
            p=b.send(dict(command='plan_preview',revision=rt['revision'],path=seq,randomChoices=[]))
            assert p['status']=='progress'
            view=public(b,p['state'])
            diffs=sorted(compare(view,v)); ids=[]
            for field in diffs:
                if field.startswith('/context/entities/') and field.endswith('/id'):
                    j=int(field.split('/')[3])
                    ids.append([c['context']['entities'][j]['id'] for c in (view,v)])
            return dict(seed=r['seed'],split=r['split'],branch=chosen,forced=seq,action=a[2],preview_reproduced=digest(view)==a[0],
                legal_same=v['legal_actions']==view['legal_actions'],different=diffs[:15],count=len(diffs),ids=ids,
                only_watfin_id=len(diffs)>0 and len(diffs)==len(ids) and all('JAIL_EVENT_100t' in change for change in ids))
        seq.append(i);s=step(b,s,i)
    raise AssertionError(r['seed'])
if __name__=='__main__':
    m,_,be=load_pilot();sim.DLL=BIN
    with sim.quiet_bridge(be.DOTNET) as b:
        info=[inspect(b,read(f.with_suffix('.json'))) for f in sorted(SOURCE.glob('*.fault'))]
    write(ROOT/'mismatches.json',info)
    print('excluded',len(info),'only watfin',sum(x['only_watfin_id'] for x in info),'legal same',sum(x['legal_same'] for x in info))
