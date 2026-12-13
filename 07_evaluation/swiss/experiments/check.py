"""Two independent policy interventions on all early-game wins and losses of the 32 BC variants."""
import sys,os,collections,json,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import match as m
from ai_contract import EngineSession
from concurrent.futures import ProcessPoolExecutor
from tactics.policy import BLAST
R=m.load(m.HOME/'frozen.json')['entrants']
def init():
    m.init(R)
    import torch
    torch.set_grad_enabled(False)
def evaluate(job):
    path,mode,who,op=job
    f=HERE/mode/path.name
    if f.exists():return m.load(f)['delta']
    game=m.load(path);ids=game['order']
    if m.br is None:m.br=m.engine()
    br=m.br
    bound=[m.seated(k)for k in ids]
    tools=[m.adapter(R[k])for k in ids]
    raw=br.send(dict(command='new',seed=game['seed'],decks=[p[1]for p in bound]))
    assert m.digest([[c.get('id')for c in p['hand']]for p in raw['players']])==game['opening']
    seats={p['entity']:i for i,p in enumerate(raw['players'])}
    ss=EngineSession(br);changes=[];step=0;after=[]
    while not raw['over']:
        assert raw['ruleset']==m.RULE and not raw['faulted'] and step<800
        i=seats[raw['current']];runner,_,known=bound[i]
        ob=ss.observe(snapshot=raw);assert not ob['turn_layer']['context_limitations']
        v=m.arena.project(ob['input'],known);c=v['context'];acts=v['legal_actions']
        obs=dict(input=v,schema_version=1,turn_layer=dict(context_limitations=[]))
        if not changes:
            t=game['trace'][step];assert t[-1]==m.digest(v)[:20]and t[1]==i
        tool=tools[i]
        if not changes and not tool:
            j=t[3][0]
            prop=None
        else:
            prop=runner.choose(v)if len(acts)>1 else dict(action_index=0,action=acts[0],ranking=[dict(action_index=0,probability=1.)],deck_fingerprint=runner.deck.get('fingerprint',''))
            j=int(prop['action_index'])
            if tool:
                assert R[ids[i]]['adapter']=='dh-search'
                from dh_search_adapter import preview_for
                j=int(tool.choose(obs,prop,preview=preview_for(br,raw,known),runner=runner)['index'])
            if not changes:assert j==t[3][0]
        e={x['ref']:x for x in c['entities']};p,q=c['players']
        def data(k):
            a=acts[k];src=e.get(a.get('source'),{})
            return [k,a['kind'],src.get('id'),e.get(a.get('target'),{}).get('id'),src.get('cost')]
        def early(k):
            a=acts[k]
            return a['kind']=='play' and ((data(k)[2]in BLAST and a['target']==q['hero']) or
                (data(k)[2]=='EX1_277' and not q['field']))
        if i==who and len(acts)>1 and c['phase']=='action':
            alt=None
            if mode=='ping' and acts[j]['kind']=='end_turn' and p['mana']>=2:
                alt=next((k for k,a in enumerate(acts) if a['kind']=='hero_power' and a['target']==q['hero'] and data(k)[2] in ('HERO_08bp','CS2_034')),None)
            if mode=='hold' and c['turn']<=10 and early(j):
                if not prop:prop=runner.choose(v);assert prop['action_index']==j
                alt=next((x['action_index']for x in prop['ranking'] if not early(x['action_index'])),None)
            if alt is not None:
                changes.append(dict(step=step,half=c['turn'],original=data(j),alternate=data(alt),mana=p['mana'],health=[e[t['hero']]['health'] for t in (p,q)]))
                j=alt
        assert v['legal_mask'][j]
        if changes:after.append([c['turn'],i,data(j),p['mana'],e[p['hero']]['health'],e[q['hero']]['health']])
        raw=br.send(dict(command='act',revision=raw['revision'],index=j))
        if tool:tool.observe(obs,j)
        step+=1
    assert not raw['faulted'];original=int(game['winner']==ids[who])
    result=raw['players'][who]['result'];delta=m.arena.POINTS[result]-original
    if not changes:assert not delta and step==len(game['trace'])
    row=dict(game=path.name,round=path.parent.name,order=ids,who=who,op=op,mode=mode,original=original,result=result,delta=delta,changes=changes,continuation=after,steps=step)
    m.save(f,row)
    return delta
def jobs():
    res=[];counts=collections.Counter()
    for row in m.load(m.HOME/'fixtures.json'):
        for g in row['games']:
            for i,mid in enumerate(g['order']):
                if not (mid.startswith('m')and mid[1:].isdigit()and 1<=int(mid[1:])<=32):continue
                op=R[g['order'][1-i]]['hero']
                if op not in ('demonhunter','deathknight'):continue
                path=m.HOME/'league'/('r%02d'%row['round'])/g['file'];trace=m.load(path)['trace']
                counts[op,g['winner']==mid]+=1
                for mode in ('hold','ping'):
                    if mode=='ping':hit=any(t[1]==i and t[3][1]=='end_turn' and t[8]>=2 and t[9]>1 for t in trace)
                    else:hit=any(t[1]==i and t[0]<=10 and t[3][1]=='play'and ((t[3][2]in BLAST and t[3][3]in ('HERO_10','HERO_11')) or t[3][2]=='EX1_277')for t in trace)
                    if hit:res.append((path,mode,i,op))
    print('eligible games',counts,'candidates',collections.Counter(x[1]for x in res),flush=True)
    return res
if __name__=='__main__':
    tasks=jobs()
    with ProcessPoolExecutor(3,initializer=init)as pool:
        for i,r in enumerate(pool.map(evaluate,tasks)):
            if (i+1)%25==0:print(i+1,time.strftime('%H:%M:%S'),flush=True)
    for mode in ('ping','hold'):
        for op in ('deathknight','demonhunter'):
            rows=[m.load(HERE/md/p.name)for p,md,who,x in tasks if op==x and md==mode]
            changed=[r for r in rows if r['changes']]
            print(mode,op,len(changed),collections.Counter(r['delta'] for r in changed),flush=True)
