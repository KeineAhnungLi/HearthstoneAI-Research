"""Active learning on newly generated, independent DH mirror games, fixed r302.
Only deterministic, public, complete end-of-turn alternatives can enter the pool.
A checkpoint is local to the worker. Persist all branches by seed, never update PPO.
"""
from rank_data import load_pilot,sim,owner,step,preference,read,write,code_id,public,digest,match,token,HERE
from v6_bridge import D,BIN,mark,load,restore,finish
from v5_fit import oldmodel,WEIGHT,OLD,local_weights,adjustment,context,freeze
from v4_view import PlanView
from hybrid_proof import panels,move
from hybrid_policy import ranked_edges,value
from rank_panel import Panel,signature,dist,brief
from closing_value import late,PublicTracker
import sys,os,json,traceback,time,hashlib,random
from collections import Counter
from itertools import combinations
MODELS=[oldmodel(),read(WEIGHT)]
SAFE={'GAME_005','TLC_630t','EDR_820a','EDR_820b'}
PRIVATE={'JAIL_EVENT_100','EDR_820a','EDR_840','CORE_YOP_001','EDR_856','JAIL_719','BE_013'}
def select(panel):
    items=[];seen=set()
    for row in sorted(panel.leaves.values(),key=lambda x:-x['score']):
        key=signature(row['x'])
        if key in seen:continue
        seen.add(key);items.append(row)
    if len(items)<2:return
    start=brief(panel.root['context']);mode=panel.mode
    ws=[local_weights(m,context(start,mode)) for m in MODELS]
    for r in items:
        r['votes']=[r['score']]+[round(r['score']+adjustment(w,r['x'],items[0]['x'],mode),6) for w in ws]
    top=[max(range(len(items)),key=lambda j:items[j]['votes'][f]) for f in range(3)]
    best=None
    for i,j in combinations(range(len(items)),2):
        if items[0]['score']-items[j]['score']>(20 if mode else 10):continue
        a,c=items[i],items[j]
        gaps=[x-y for x,y in zip(a['votes'],c['votes'])]
        if min(gaps)>=-.005 or max(gaps)<=.005 or dist(a,c)<.3:continue
        if a['end']==c['end']:continue
        priority=(int(i in top and j in top),int(i in top or j in top),-i,min(max(gaps),-min(gaps)),dist(a,c))
        if best is None or priority>best[0]:best=priority,[a,c]
    if best:return dict(start=start,paths=best[1],n_options=len(items),top=top,top_split=bool(best[0][0]),stage='closing' if mode else 'tempo')
def probe(b,s,v,pref,tracker,counters):
    ctx=v['context'];actor=s['current'];fatigue=s['players'][owner(s)].get('nextFatigue',1)
    mode=late(ctx,fatigue);panel=Panel(v,mode,None);void=tracker.void(v)
    # Narrow public beam. Force two different attack/placement lines to completion.
    queue=[(v,(),[],0.,None)]
    for depth in range(6):
        children=[];seen=set()
        for parent,path,moves,bonus,wash in queue:
            e,u,m=panels(parent['context'])
            edges=[(i,cid,sel) for _,i,cid,sel in ranked_edges(parent,pref if not path else None,mode)
                   if not (parent['legal_actions'][i]['kind']=='play' and cid in PRIVATE)]
            if not path and len(edges)<2:return
            if depth>=2:
                # Complete divergent prefixes by a few affordable public follow-ups.
                edges=edges[:2]
            for i,cid,sel in edges[:3 if depth else 7]:
                a=parent['legal_actions'][i];pp=path+(i,)
                pr=b.send(dict(command='plan_preview',revision=s['revision'],path=pp,randomChoices=[]))
                counters['probes']+=1
                if pr['status']!='progress':continue
                rr=pr['state']
                if rr['turn']!=s['turn'] or rr['current']!=actor:continue
                nxt=public(b,rr);nc=nxt['context']
                if not nxt['legal_actions'] or nc['activeSide']!='self':continue
                g=bonus+(.001/(1+depth) if a['kind']=='attack' and e[a['target']]['zone']=='hero' else 0)
                nw=wash
                if a['kind']=='choose' and sel.get('zone')=='hand' and panels(nc)[1]['self']['deck']==u['self']['deck']+1:
                    nw=sel['id'],max(0,sel['cost']-1)
                score,terms=value(nc,ctx,mode,fatigue,void,nw)
                line=moves+[move(parent,i)]
                item=dict(path=pp,moves=line,score=round(score+g,5),terms=terms)
                if nc['phase']=='action':panel.leaf(nxt,item,score,fatigue)
                if depth<5 and any(act['kind']!='end_turn' for act in nxt['legal_actions']):
                    sig=digest([nc['players'],nc['entities'],nc['offers'],nc['phase'],nw,[x['card'] for x in nc['history'] if x['turn']==s['turn'] and x['kind']=='play']])
                    if sig not in seen:
                        seen.add(sig);children.append((score+(5 if nc['phase']=='choice' else 0),nxt,pp,line,g,nw))
        if len(panel.leaves)>=2 and (out:=select(panel)):return out
        if not children:break
        queue=[];used=Counter()
        for cost,nxt,pp,line,g,nw in sorted(children,key=lambda k:-k[0]):
            if used[pp[0]]>=2:continue
            queue.append((nxt,pp,line,g,nw));used[pp[0]]+=1
            if len(queue)==3:break
def run_path(b,env,r,j):
    s=env['state'];v=public(b,s);assert digest(v)==r['root']
    ref=PlanView(b,s,v);path=r['paths'][j];indices=[]
    for a in path['actions']+[[path['end_key'],path['stop_key'],'END']]:
        i=match(v,a)
        if i is None:
            proj=ref.view(b,s)
            if proj['legal_actions']==v['legal_actions']:i=match(proj,a)
        if i is None or owner(s)+1!=r['seat'] or s['turn']!=r['turn']:raise ValueError('prefix mismatch '+str(a[2]))
        s=step(b,s,i);indices.append(i)
        if a[2]!='END':v=public(b,s)
    if not s['over'] and (s['turn']==r['turn'] or owner(s)+1==r['seat']):raise ValueError('no turn handoff')
    t=finish(b)
    if not t['completed']:raise ValueError('nonterminal')
    score={'WON':1,'LOST':0,'TIED':.5}[t['results'][r['seat']-1]]
    return dict(which=j,order=env['deckDigest'],score=score,turn=t['turn'],forced=indices,indices=t['indices'])
def label(b,s,r):
    meta=mark(b,s)
    try:
        assert digest(public(b,meta['state']))==r['root']
        r.update(counts=meta['counts'],inventory=meta['inventoryDigest'],initial_order=meta['deckDigest'],runs=[])
        for d,f in zip(r['decks'],r['futures']):
            for j in range(2):
                env=load(b,d,f)
                if env['inventoryDigest']!=r['inventory']:raise ValueError('inventory')
                if j and env['deckDigest']!=r['runs'][-1]['order']:raise ValueError('unpaired order')
                if not j and env['deckDigest'] in [r['initial_order']]+[p['order'] for p in r['runs']]:raise ValueError('repeat order')
                r['runs'].append(dict(deck=d,future=f,**run_path(b,env,r,j)))
        r['rates']=[sum(x['score'] for x in r['runs'] if x['which']==i)/4 for i in (0,1)]
        r.update(status='done',delta=r['rates'][1]-r['rates'][0])
    except Exception as ex:
        r.update(status='excluded',reason=repr(ex)[:240])
    finally:
        result=restore(b)
        assert result['deckDigest']==meta['deckDigest'] and digest(public(b,result['state']))==r['root']
    return result['state']
def sample(b,deck,models,ds,seed):
    counters=Counter();rows=[];prefix=[];used=set();began=time.time()
    s=b.send(dict(command='new',seed=seed,decks=[deck]*2))
    trackers=[PublicTracker(deck['cards']) for _ in range(2)]
    safe=set(deck['cards'])|SAFE
    for _ in range(180):
        if s['over'] or s['turn']>20:break
        idx=owner(s);v=public(b,s);tracker=trackers[idx];tracker.see(v)
        ctx=v['context'];e,p,bd=panels(ctx)
        if min(t['deck'] for t in p.values())<2:break
        legal=v['legal_actions']
        pref=preference(b,s,ds,models,'dh') if len(legal)>1 else 0
        if s['turn']>=3 and len(legal)>=3 and ctx['phase']=='action' and s['turn'] not in used:
            if (p['self']['mana']<=2 or len(legal)<=6) and (any(a['kind']=='attack' for a in legal) or len(legal)>=4):
                counters['searched']+=1
                if pair:=probe(b,s,v,pref,tracker,counters):
                    used.add(s['turn']);counters['split']+=1
                    num=(seed-13000000)*32+s['turn']
                    r=dict(seed=seed,split='active_train',turn=s['turn'],seat=idx+1,root=digest(v),prefix=list(prefix),
                         decks=[40000000+4*num+i for i in range(4)],futures=[80000000+4*num+i for i in range(4)],**pair)
                    s=label(b,s,r)
                    if r['status']=='done':
                        counters['labeled']+=1;counters['gap']+=int(bool(r['delta']))
                    else:counters['excluded']+=1
                    rows.append(r)
        a=legal[pref]
        if a['kind']=='play':
            cid=e[a['source']]['id']
            if cid not in safe or cid in ('JAIL_719','EDR_856'):
                counters['stop_'+cid]+=1;break
        tracker.acted(v,pref);prefix.append(pref)
        s=step(b,s,pref)
    return dict(seed=seed,rows=rows,prefix=prefix,sec=round(time.time()-began,3),stats=dict(counters))
def init():
    f=D/'sources';f.mkdir(exist_ok=True)
    meta=dict(sources='13000000 + game_index',limit=200000,paired_worlds=4,seed_plan='world index = ((game_index * 32 + halfturn) * 4 + world); deck = 40000000 + index; effects = 80000000 + index',
       strategy='fresh DH B mirror prefixes. narrow public beam, at most one material inversion per halfturn. post-END frozen ReferenceScore on both seats',
       scorers=['manual','fixed_67','v5_dynamic'],target='at least 1000 distinct nonzero fully paired roots before any fit',arena_seeds=[16000000,16000079],
       hashes=code_id([BIN,WEIGHT,OLD]+[HERE/k for k in ('v6_sample.py','v6_bridge.py','v6_bridge.cs','v5_fit.py','rank_data.py','rank_panel.py','turn_rank_features.py','v4_view.py','hybrid_policy.py','early_value_v2.py','closing_value.py')]))
    freeze(D/'sampling.json',meta)
def run(shard,count,until,trial):
    models,_,backend=load_pilot()
    from play_burn_mage import deck_spec
    sim.DLL=BIN;ds={k:deck_spec(models[k]) for k in models}
    base=D/('pilot' if trial else 'sources');base.mkdir(exist_ok=True)
    totals=Counter();start=time.time()
    for k in range(shard,until,count):
        if not trial and (D/'end_sampling').exists():break
        seed=13000000+k+(350000 if trial else 0);dst=base/f'{seed}.json'
        if dst.exists() and not trial:continue
        try:
            if 'session' not in locals() or session is None:
                session=sim.quiet_bridge(backend.DOTNET);b=session.__enter__()
            g=sample(b,ds['dh'][0],models,ds,seed)
            write(dst,g);totals.update(g['stats']);totals['n']+=1
            print(k,round(time.time()-start,2),dict(totals),flush=True)
        except Exception as ex:
            traceback.print_exc(limit=5);write(dst.with_suffix('.fault'),dict(seed=seed,error=repr(ex)))
            if trial:raise
            if session is not None:session.__exit__(None,None,None);session=None
    if 'session' in locals() and session is not None:session.__exit__(None,None,None)
if __name__=='__main__':
    if sys.argv[1]=='init':init()
    else:run(*map(int,sys.argv[1:4]),'trial' in sys.argv)
