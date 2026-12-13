"""Collect strategic route preferences from paired, full SoloStone continuations."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import combinations
import io
from functools import lru_cache
from threading import local
import json
from pathlib import Path
import random

from expanded_turn_study import act, material
from play_burn_mage import Bridge, PolicyRunner, deck_spec, play
from train_match_value import frame, models
from train_ranked_policies import LOCAL, read, write
from turn_outcome_experiment import afterstate

OUT=LOCAL/'route-ranking-1123'
SOURCE=LOCAL/'swiss-ranked-1122'
DLL=OUT/'bridge/Bridge.dll'
FUTURE_SEEDS=(523021,523022,523023,523024)
# Known cards with direct hero reach or deterministic reach potential in these
# deck families. Other hand retention is left unclassified.
BURN={'EX1_277','CORE_EX1_277','CATA_489','CATA_489t','CATA_489t2','CATA_485',
      'TIME_855','FIR_910','CS2_029','CORE_CS2_029','DINO_406','JAIL_801',
      'EDR_814','JAIL_892','BE_771','TLC_902','CORE_BT_187','BT_187','TLC_833'}
REVIEW_SEEDS={288221,288261,291271}
POINTS={'WON':1.,'LOST':0.,'TIED':.5}
WORKER=local()


@lru_cache(maxsize=32)
def load_policy(path):
    return PolicyRunner(path)


def tasks(limit):
    paths=sorted(SOURCE.glob('round-*/table-*/result.json'))
    random.Random(401123).shuffle(paths)
    result=[]
    seen=set()
    for file in paths:
        t=read(file)
        if t['status']!='completed' or t['seed'] in seen|REVIEW_SEEDS:
            continue
        seed=t['seed']; seen.add(seed)
        block=random.Random(f'split-1123:{seed}').random()
        split='train' if block<.62 else 'validation' if block<.80 else 'test'
        selected=random.Random(f'seat:{seed}').choice(t['games'])
        result.append((str(file), selected['trace'], split, seed))
        if len(result)==limit:
            break
    return result


def strategic_routes(raw, owner, outcomes):
    before=afterstate(raw,owner)
    old=before['players'][0]
    known_burn=Counter(c['id'] for c in old['hand'] if c['id'] in BURN)
    def effective(a,side):
        h=a['players'][side]['hero']
        return (h.get('health') or 0)+(h.get('armor') or 0)
    options=[]
    for outcome in outcomes:
        route=outcome['deterministic_path']
        if outcome['status']!='ended' or not route:
            continue
        a=outcome['afterstate']
        options.append(dict(path=route,afterstate=a,
            damage=effective(before,1)-effective(a,1),
            board_removed=round(material({'afterstate':before},1)-material(outcome,1),2),
            board_delta=round(material(outcome,0)-material(outcome,1),2),
            retained_burn=(Counter(c['id'] for c in a['players'][0]['hand'])&known_burn).total(),
            own_effective=effective(a,0)))
    if not options:
        return []
    face=max(options,key=lambda x:(x['damage'],x['retained_burn'],x['board_delta'],-len(x['path'])))
    if face['damage']<2:
        return []
    selected=[('face',face)]
    clear=[x for x in options if x['board_removed']>=max(2.,face['board_removed']+2.)
           and x['damage']<=face['damage']-1 and x['path']!=face['path']]
    if clear:
        chosen=max(clear,key=lambda x:(x['board_removed'],x['board_delta'],x['own_effective'],-len(x['path'])))
        selected.append(('clear',chosen))
    if known_burn and raw['players'] and (
        len(selected)==1 or any(p['entity']==owner and p['hero']['id'].startswith('HERO_08') for p in raw['players'])
    ):
        used=[x['path'] for _,x in selected]
        reserve=[x for x in options if x['retained_burn']>face['retained_burn'] and
                 x['damage']<=face['damage']-2 and x['path'] not in used]
        if reserve:
            selected.append(('reserve',max(reserve,key=lambda x:(x['retained_burn'],x['board_delta'],
                x['own_effective'],-len(x['path'])))))
    return selected if len(selected)>=2 else []


def targeted_endpoints(bridge,root):
    """Test tactical alternatives first, leaving broad exhaustive search separate."""
    owner=root['current']
    rival=next(p for p in root['players'] if p['entity']!=owner)
    enemy_hero=rival['hero']['entity']
    enemies={c['entity'] for c in rival['field'] if c}
    count=0
    frontier=Counter()
    final=[]
    earlier=[]
    def query(path):
        nonlocal count
        count+=1
        return bridge.send({'command':'ai_turn_preview','revision':root['revision'],'path':path})
    def actions(state,limit):
        seen=set()
        result=[]
        def priority(a):
            if a['kind']=='end':return 0
            if a['target']==enemy_hero:return 1
            if a['target'] in enemies:return 2
            if a['card'] in BURN:return 3
            if a['kind'] in ('activate','power'):return 4
            return 5
        for i,a in sorted(enumerate(state['actions']),key=lambda x:priority(x[1])):
            key=tuple(a.get(k) for k in ('kind','card','source','target','option','choose'))
            if key not in seen:
                seen.add(key);result.append((i,a))
            if len(result)>=limit:break
        return result
    def probe(path):
        result=query(path); status=result['status']
        if status=='ended':
            final.append({'status':status,'afterstate':afterstate(result['state'],owner),'deterministic_path':path})
        elif status=='progress':
            child=result['state']
            end=next((i for i,a in enumerate(child['actions']) if a['kind']=='end'),None)
            if end is not None:
                finish=query(path+[end])
                if finish['status']=='ended':
                    final.append({'status':'ended','afterstate':afterstate(finish['state'],owner),'deterministic_path':path+[end]})
                else:
                    frontier[finish.get('reason',finish['status'])]+=1
            return child
        else:
            frontier[result.get('reason',status)]+=1
    visible=actions(root,32)
    for i,a in visible:
        child=probe([i])
        if child and a['kind'] in ('play','activate','attack','power'):
            earlier.append((i,child))
    if not strategic_routes(root,owner,final):
        for ix,child in earlier[:8]:
            for j,a in actions(child,6):
                if a['kind']!='end':
                    probe([ix,j])
    frontier['targeted_search_nonexhaustive']=1
    return {'outcomes':final,'frontier':dict(frontier),'probes':count}


def discover(task):
    table_path,trace_name,split,seed=task
    cache=OUT/'roots-tactical'/f'{seed}.json'
    if cache.exists():
        return read(cache)
    table=read(Path(table_path))
    meta=next(r for r in table['games'] if r['trace']==trace_name)
    roster=read(SOURCE/'config.json')['roster']
    seats=table['players'] if meta['model_seat']==1 else table['players'][::-1]
    checkpoints=[roster[k]['checkpoint'] for k in seats]
    runners=[PolicyRunner(c) for c in checkpoints]
    rows=[json.loads(line) for line in Path(table_path).with_name(trace_name).read_text('utf-8').splitlines()]
    base=dict(source_game=seed,source_trace=str(Path(table_path).with_name(trace_name)),split=split,
              checkpoint_paths=checkpoints,candidates=[])
    b=Bridge(DLL,timeout=65)
    try:
        state=b.send({'command':'new','seed':seed,'decks':[deck_spec(p)[0] for p in runners]})
        history={}
        tested=0
        for row in rows:
            turn=state['turn']
            new=turn not in history and state['actions'] and state['actions'][0]['kind']!='mulligan'
            if new:
                history[turn]=state
            if new and 8<=turn<=19 and tested<5 and not state.get('choice') and len(state['actions'])>=3:
                owner=state['current']
                point=afterstate(state,owner)
                enemy=point['players'][1]; own=point['players'][0]
                if ((enemy['field'] or any(c['id'] in BURN for c in own['hand']))
                    and not enemy['secretCount'] and enemy['hero']['health']>=6):
                    tested+=1
                    result=targeted_endpoints(b,state)
                    routes=strategic_routes(state,owner,result['outcomes'])
                    if routes:
                        root=b.send({'command':'save'})['saveId']
                        prefix=[frame(x,owner) for x in history.values()]
                        local=[]
                        for name,r in routes:
                            cursor=b.send({'command':'load','saveId':root})
                            labels=[]
                            for ix in r['path']:
                                labels.append(cursor['actions'][ix]['label'])
                                cursor=act(b,cursor,ix)
                            assert not cursor['over'] and cursor['turnOwner']!=owner and afterstate(cursor,owner)==r['afterstate']
                            save=b.send({'command':'save'})['saveId']
                            local.append({**{key:r[key] for key in ('damage','board_removed','retained_burn','board_delta')},
                               'type':name,'actions':labels,'save':save,'sequence':prefix+[frame(cursor,owner)]})
                        seat=next(i for i,p in enumerate(state['players']) if p['entity']==owner)
                        base.update(turn=turn,root_step=row['step'],seat=seat,player_name=roster[seats[seat]]['name'],
                                    class_name=roster[seats[seat]]['class_name'],remaining_search=result['frontier'],
                                    probes=result['probes'],reachable_afterstates=len(result['outcomes']),
                                    candidates=local)
                        break
            if turn>19:
                break
            state=act(b,state,state['actions'].index(row['engine_action']))
            assert [{k:p['hero'][k] for k in ('health','armor')} for p in state['players']]==row['heroes_after']
    except (ValueError,KeyError,RuntimeError,AssertionError) as e:
        base['error']=str(e) or type(e).__name__
    finally:
        b.close()
    write(cache,base)
    return base


def continuation(root,index,seed):
    file=OUT/'games-policy-only'/f"{root['source_game']}-{index}-{seed}.json"
    if file.exists():
        cached=read(file)
        if cached['status'] in POINTS:
            return cached
    seat=root['seat']; route=root['candidates'][index]
    runners=[load_policy(c) for c in root['checkpoint_paths']]
    result={}
    for attempt in range(2):
        try:
            if not hasattr(WORKER,'bridge'):
                WORKER.bridge=Bridge(DLL,timeout=70)
            game=play(runners[seat],root['source_game'],seat,580,io.StringIO(),
                      opponent_policy=runners[1-seat],resume_save=route['save'],rollout_seed=seed,
                      rollout_engine_seed=seed,bridge_dll=DLL,compact=True,auto_rank_tools=False,
                      lethal=False,opponent_lethal=False,turn_safety=False,
                      engine_timeout=70,bridge_instance=WORKER.bridge)
            result={'status':game['model_result'],'final_turn':game['turn']}
            break
        except (ValueError,KeyError,RuntimeError) as e:
            result={'status':'error','error':str(e)}
            bridge=getattr(WORKER,'bridge',None)
            if bridge is not None:
                bridge.close()
                del WORKER.bridge
    result.update(source_game=root['source_game'],route_index=index,seed=seed,
                  scope='frozen_policy_continuation_without_search_tools')
    write(file,result)
    return result


def collect(limit,workers,seeds):
    import torch
    torch.set_num_threads(1)
    chosen=tasks(limit)
    write(OUT/'split-plan.json',[dict(source_game=t[3],split=t[2],path=t[0],trace=t[1]) for t in chosen])
    valid=[];seen=0
    with ThreadPoolExecutor(workers) as pool:
        queue=[pool.submit(discover,t) for t in chosen]
        for task in as_completed(queue):
            root=task.result();seen+=1
            if root['candidates']:
                valid.append(root)
                print('root',root['source_game'],root['split'],root['player_name'],
                      [(c['type'],c['damage'],c['board_removed'],c['retained_burn']) for c in root['candidates']],flush=True)
            if seen%10==0 or seen==len(chosen):
                print('inspected',seen,'/',len(chosen),'eligible',len(valid),flush=True)
    valid.sort(key=lambda r:r['source_game'])
    write(OUT/'accepted-roots.json',valid)
    active={r['source_game']:r for r in valid}
    jobs=[(r,i,s) for r in valid for i in range(len(r['candidates'])) for s in seeds]
    with ThreadPoolExecutor(workers) as pool:
        pending=[pool.submit(continuation,*j) for j in jobs]
        for i,task in enumerate(as_completed(pending),1):
            game=task.result()
            active[game['source_game']].setdefault('games', {}).setdefault(str(game['seed']),{})[str(game['route_index'])]=game
            if i%25==0 or i==len(jobs):
                print('continued',i,'/',len(jobs),flush=True)
    write(OUT/'rollout-roots.json',valid)


def reference_continuation(root, index, seed):
    file = OUT/'games-reference'/f"{root['source_game']}-{index}-{seed}.json"
    if file.exists():
        cached = read(file)
        if cached['status'] in POINTS:
            return cached
    payload = dict(command='ai_rollout_finish', saveId=root['candidates'][index]['save'],
                   futureSeed=seed, maxActions=650)
    for attempt in range(2):
        try:
            if not hasattr(WORKER, 'reference'):
                WORKER.reference = Bridge(OUT/'fast-bridge/Bridge.dll', timeout=65)
            game = WORKER.reference.send(payload)
            result = dict(status=game['results'][root['seat']] if game['completed'] else 'incomplete',
                          final_turn=game['turn'], actions=game['actions'])
            break
        except (ValueError, KeyError, RuntimeError, OSError) as e:
            result = dict(status='error', error=str(e))
            if hasattr(WORKER, 'reference'):
                WORKER.reference.close()
                del WORKER.reference
    result.update(source_game=root['source_game'], route_index=index, seed=seed,
                  scope='engine_reference_v1')
    write(file, result)
    return result


def collect_reference(workers):
    roots = read(OUT/'accepted-roots.json')
    by_id = {r['source_game']: r for r in roots}
    jobs = [(r, i, s) for r in roots for s in FUTURE_SEEDS for i in range(len(r['candidates']))]
    statuses = Counter()
    with ThreadPoolExecutor(workers) as pool:
        pending = [pool.submit(reference_continuation, *job) for job in jobs]
        for count, task in enumerate(as_completed(pending), 1):
            game = task.result()
            root = by_id[game['source_game']]
            root.setdefault('games', {}).setdefault(str(game['seed']), {})[str(game['route_index'])] = game
            statuses[game['status']] += 1
            if count in (1, 5) or count%25 == 0 or count == len(jobs):
                print('reference', count, '/', len(jobs), dict(statuses), flush=True)
    write(OUT/'rollout-reference-roots.json', roots)


def labels(source_file, output):
    data=[]
    roots=read(OUT/source_file)
    for r in roots:
        routes=r['candidates']
        good={s:g for s,g in r.get('games',{}).items() if len(g)==len(routes)
              and all(x['status'] in POINTS for x in g.values())}
        if len(good)<3:
            continue
        wins=[sum(POINTS[g[str(i)]['status']] for g in good.values())/len(good) for i in range(len(routes))]
        for i,j in combinations(range(len(routes)),2):
            gap=wins[i]-wins[j]
            if not gap:
                continue
            stronger,weaker=(i,j) if gap>0 else (j,i)
            data.append({'source_game':r['source_game'],'split':r['split'],'class_name':r['class_name'],
                         'preferred':routes[stronger]['sequence'],'other':routes[weaker]['sequence'],
                         'preferred_type':routes[stronger]['type'],'other_type':routes[weaker]['type'],
                         'preferred_win_rate':wins[stronger],'other_win_rate':wins[weaker],
                         'gap':abs(gap),'seed_count':len(good),'paired_seeds':sorted(map(int,good))})
    with (output/'pair-labels.jsonl').open('w',encoding='utf-8') as f:
        for x in data:
            f.write(json.dumps(x,ensure_ascii=False)+'\n')
    return data


def fit(data, source_file, output):
    import math
    import torch
    from torch.nn import functional as F
    parts={k:[r for r in data if r['split']==k] for k in ('train','validation','test')}
    keys=[{r['source_game'] for r in rows} for rows in parts.values()]
    if not all(keys):
        raise ValueError('Each partition needs independently labelled route pairs')
    if sum(map(len,keys))!=len(set.union(*keys)):
        raise ValueError('Route pairs from the same source match crossed an evaluation split')
    torch.set_num_threads(2)
    def vectors(runner,rows):
        def hidden(s):
            x=torch.tensor(s)[None]
            local=runner.input(x)
            if runner.recurrent is not None:
                history,_=runner.recurrent(local)
                local=torch.cat([local,history],-1)
            return runner.head[:-1](local)[0,-1]
        with torch.inference_mode():
            vec=torch.stack([hidden(r['preferred'])-hidden(r['other']) for r in rows])
        # Normal tensor for gradient-based fitting of the small ranking head.
        return vec.clone()
    def metric(delta,rows):
        guess=delta>0
        return {'pairs':len(rows),'roots':len({r['source_game'] for r in rows}),
                'correct':int(guess.sum()),'accuracy':float(guess.float().mean()),
                'pair_log_loss':float(F.softplus(-delta).mean()),
                'rollout_win_rate_regret':sum(r['gap'] for r,hit in zip(rows,guess) if not hit)/len(rows),
                'by_route':{t:{'pairs':sum(r['preferred_type']==t for r in rows),
                               'correct':sum(bool(h) and r['preferred_type']==t for r,h in zip(rows,guess))}
                            for t in sorted({r['preferred_type'] for r in rows})}}
    results={}
    for name in ('position','whole_match_position'):
        pretrained=LOCAL/'match-value-1122'/f'{name}.pt'
        ck=torch.load(pretrained,map_location='cpu',weights_only=True)
        runner=models(ck['width'])(ck['history'])
        runner.load_state_dict(ck['weights']);runner.eval()
        feat={k:vectors(runner,r) for k,r in parts.items()}
        initial=runner.head[-1].weight.detach().flatten().clone()
        example_weights=torch.tensor([.5+r['gap'] for r in parts['train']])
        baseline=metric(feat['test']@initial,parts['test'])
        w=initial.clone().requires_grad_()
        opt=torch.optim.Adam([w],lr=.018)
        best_loss=math.inf; best=w.detach().clone();best_epoch=0
        for epoch in range(1,41):
            opt.zero_grad()
            logits=feat['train']@w
            loss=(F.softplus(-logits)*example_weights).mean()+.12*(w-initial).square().sum()
            loss.backward();opt.step()
            with torch.no_grad():
                loss=float(F.softplus(-(feat['validation']@w)).mean())
            if loss<best_loss:
                best_loss=loss;best=w.detach().clone();best_epoch=epoch
        with torch.no_grad():
            runner.head[-1].weight.copy_(best[None])
        dest=output/f'{name}-route-ranker.pt'
        torch.save({'weights':runner.state_dict(),'width':ck['width'],'history':ck['history'],
                    'schema':'causal-route-ranker-v1','objective':'paired_rollout_rank'},dest)
        vectors_test=feat['test']@best
        results[name]={'checkpoint':str(dest),'before_rank_training':baseline,
                       'validation':metric(feat['validation']@best,parts['validation']),
                       'test':metric(vectors_test,parts['test']),'best_epoch':best_epoch,
                       'test_predictions':[{'source_game':r['source_game'],'preferred_type':r['preferred_type'],
                              'other_type':r['other_type'],'winner_gap':r['gap'],'margin':float(f),'correct':float(f)>0}
                             for r,f in zip(parts['test'],vectors_test)]}
    roots=read(OUT/source_file)
    games=[game for r in roots for rows in r.get('games',{}).values() for game in rows.values()]
    details={'source_roots':dict(Counter(r['split'] for r in roots)),
             'labelled_pairs':{k:len(v) for k,v in parts.items()},
             'labelled_roots':{k:len(v) for k,v in zip(parts,keys)},
             'route_counts':dict(Counter(c['type'] for r in roots for c in r['candidates'])),
             'rollout_statuses':dict(Counter(g['status'] for g in games)),
             'tied_or_unusable_roots':len(roots)-len(set.union(*keys)),
             'continuation_engine_seeds':FUTURE_SEEDS,
             'continuation_policy':games[0]['scope'],'models':results}
    write(output/'ranking-results.json',details)
    print(json.dumps({k:v['test'] for k,v in results.items()}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['collect','labels','fit','reference','fit-reference'])
    parser.add_argument('--limit',type=int,default=68)
    parser.add_argument('--workers',type=int,default=11)
    a=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    if a.mode=='collect':
        collect(a.limit,a.workers,FUTURE_SEEDS)
    elif a.mode=='reference':
        collect_reference(a.workers)
    else:
        source_file='rollout-reference-roots.json' if a.mode=='fit-reference' else 'rollout-roots.json'
        output=OUT/('reference-ranking' if a.mode=='fit-reference' else 'policy-ranking')
        output.mkdir(exist_ok=True)
        data=labels(source_file,output)
        print(dict(Counter(row['split'] for row in data)),flush=True)
        if a.mode!='labels':
            fit(data,source_file,output)
