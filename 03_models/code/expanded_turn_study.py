"""Compare 240 versus 960 probes, then finish paired continuations from common roots."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import torch

from play_burn_mage import Bridge,PolicyRunner,deck_spec,play
from train_match_value import frame,models
from train_ranked_policies import LOCAL,read,write
from turn_outcome_experiment import explore

OUT=LOCAL/'match-value-1122'
SWISS=LOCAL/'swiss-ranked-1122'
DLL=LOCAL/'general-policy-1122/bridge-final/Bridge.dll'


def act(b,s,i):
    return b.send({'command':'act','revision':s['revision'],'index':i})


def material(outcome,side):
    p=outcome['afterstate']['players'][side]
    return sum((c.get('atk') or 0)+(c.get('health') or 0)*.5 for c in p['field'])


def choose_pair(results):
    options=[x for x in results if x['status']=='ended' and x['deterministic_path']]
    if len(options)<2:
        return []
    def effective(o,side):
        hero=o['afterstate']['players'][side]['hero']
        return (hero.get('health') or 0)+(hero.get('armor') or 0)
    def pressure(o):
        return (-effective(o,1),material(o,0)-material(o,1))
    def reserve(o):
        return (material(o,0)-material(o,1)+.65*o['afterstate']['players'][0]['handCount'],
                effective(o,0),effective(o,1))
    fast=max(options,key=pressure)
    # Require a different end state and return the route with the strongest
    # combined board and hand resources among the alternatives found.
    patient=max((o for o in options if o is not fast),key=reserve)
    return [('pressure',fast),('board_and_hand',patient)]


def roots():
    cases=read(SWISS/'review-cases.json')
    result=[]
    for c in cases:
        path=Path(c['trace'])
        rows=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
        start=next((r['step'] for previous,r in zip(rows,rows[1:]) if 8<=r['turn']<=12
                    and previous['turn']<r['turn'] and r['candidates']>=2
                    and r['engine_action']['kind'] not in ('mulligan','choice')),None)
        result.append((str(path),c['step'],'review'))
        if start is not None and start!=c['step']:
            result.append((str(path),start,'midgame'))
    return result


def prepare_case(task):
    trace,root_index,kind=task
    path=Path(trace)
    table=read(path.with_name('result.json'))
    match=next(g for g in table['games'] if g['trace']==path.name)
    roster=read(SWISS/'config.json')['roster']
    seats=table['players'] if match['model_seat']==1 else table['players'][::-1]
    runners=[PolicyRunner(roster[k]['checkpoint']) for k in seats]
    decks=[deck_spec(p)[0] for p in runners]
    b=Bridge(DLL,timeout=45)
    try:
        state=b.send({'command':'new','seed':match['seed'],'decks':decks})
        prefix={}
        log=[json.loads(line) for line in path.read_text('utf-8').splitlines()]
        keys=('health','armor')
        def health(s):return [{k:p['hero'][k] for k in keys} for p in s['players']]
        for row in log[:root_index]:
            if state['actions'] and state['actions'][0]['kind']!='mulligan' and state['turn'] not in prefix:
                prefix[state['turn']]=state
            state=act(b,state,state['actions'].index(row['engine_action']))
            assert health(state)==row['heroes_after']
        if root_index:
            assert health(state)==log[root_index-1]['heroes_after']
        owner=state['current']; seat=next(i for i,p in enumerate(state['players']) if p['entity']==owner)
        start_turn=state['turn']
        history=[frame(s,owner) for t,s in prefix.items() if t<start_turn]
        history.append(frame(state,owner))
        small=explore(b,state,max_probes=240)
        large=explore(b,state,max_probes=960)
        coverage=lambda r:{'probes':r['probes'],'outcomes':len(r['outcomes']),
                           'statuses':dict(Counter(x['status'] for x in r['outcomes'])),'frontier':r['frontier'],
                           'complete':r['complete_within_supported_information']}
        record={'seed':match['seed'],'root_step':root_index,'root_type':kind,
                'model':roster[seats[seat]]['name'],'recorded_turn':start_turn,
                'small':coverage(small),'large':coverage(large),'candidates':[],
                'seat':seat,'checkpoints':[roster[k]['checkpoint'] for k in seats],'trace':trace}
        pair=choose_pair(large['outcomes'])
        if pair:
            root_save=b.send({'command':'save'})['saveId']
            for name,o in pair:
                state=b.send({'command':'load','saveId':root_save})
                labels=[]
                for index in o['deterministic_path']:
                    labels.append(state['actions'][index]['label'])
                    state=act(b,state,index)
                assert not state['over'] and state['turnOwner']!=owner and state['turn']>start_turn
                # Verify branch re-execution against its certified endpoint.
                from turn_outcome_experiment import afterstate
                assert afterstate(state,owner)==o['afterstate']
                save=b.send({'command':'save'})['saveId']
                record['candidates'].append({'route':name,'actions':labels,'save':save,
                    'sequence':history+[frame(state,owner)]})
        print('root',match['seed'],root_index,record['small']['outcomes'],record['large']['outcomes'],
              len(record['candidates']),flush=True)
        return record
    finally:
        b.close()


def follow(task):
    root,index,seed=task
    seat=root['seat']; cand=root['candidates'][index]
    runners=[PolicyRunner(checkpoint) for checkpoint in root['checkpoints']]
    try:
        r=play(runners[seat],root['seed'],seat,600,io.StringIO(),opponent_policy=runners[1-seat],
               resume_save=cand['save'],rollout_seed=seed,bridge_dll=DLL,compact=True,
               auto_rank_tools=False,lethal=True,opponent_lethal=True,turn_safety=True,lethal_max_ms=110)
        result={'status':r['model_result'],'final_turn':r['turn']}
    except (ValueError,RuntimeError,KeyError) as e:
        result={'status':'error','reason':str(e)}
    return index,seed,result


def run():
    with ThreadPoolExecutor(4) as pool:
        results=list(pool.map(prepare_case,roots()))
    for r in results:
        r['rollouts']={}
    jobs=[(i,r,j,seed) for i,r in enumerate(results)
          for j,_ in enumerate(r['candidates']) for seed in (112021,112022,112023)]
    def run_job(x):
        i,r,j,seed=x
        return i,follow((r,j,seed))
    with ThreadPoolExecutor(5) as pool:
        for i,(index,seed,result) in pool.map(run_job,jobs):
            results[i]['rollouts'].setdefault(str(seed),{})[str(index)]=result
            print('continuation',i,index,seed,result['status'],flush=True)
    write(OUT/'expanded-turn-study.json',results)


def score():
    states=read(OUT/'expanded-turn-study.json')
    ratings={}
    for name in ('position','whole_match_position'):
        checkpoint=torch.load(OUT/f'{name}.pt',weights_only=True,map_location='cpu')
        runner=models(checkpoint['width'])(checkpoint['history'])
        runner.load_state_dict(checkpoint['weights']);runner.eval()
        scores=[]
        for x in states:
            if len(x['candidates'])!=2:continue
            valid=[r for r in x['rollouts'].values() if set(r)=={'0','1'} and all(v['status'] in ('WON','LOST','TIED') for v in r.values())]
            if not valid:continue
            with torch.inference_mode():
                pred=[float(runner(torch.tensor(c['sequence'])[None])[0,-1].sigmoid()) for c in x['candidates']]
            rates=[sum({'WON':1.,'LOST':0.,'TIED':.5}[r[str(j)]['status']] for r in valid)/len(valid) for j in (0,1)]
            index=int(pred[1]>pred[0])
            scores.append({'seed':x['seed'],'step':x['root_step'],'predicted':pred,'observed':rates,
                           'valid_paired_rollout_seeds':len(valid),'picked':index,
                           'outcome_distinguishable':rates[0]!=rates[1],
                           'right':None if rates[0]==rates[1] else rates[index]>rates[1-index]})
        ratings[name]=scores
    write(OUT/'rollout-ranking.json',ratings)
    labels=[]
    for x in states:
        if len(x['candidates'])!=2:
            continue
        valid={k:r for k,r in x['rollouts'].items() if set(r)=={'0','1'}
               and all(v['status'] in ('WON','LOST','TIED') for v in r.values())}
        if not valid:
            continue
        points={'WON':1.,'LOST':0.,'TIED':.5}
        means=[sum(points[r[str(j)]['status']] for r in valid.values())/len(valid) for j in (0,1)]
        if means[0]==means[1]:
            continue
        order=sorted(range(2),key=means.__getitem__,reverse=True)
        labels.append({'seed':x['seed'],'step':x['root_step'],'recorded_turn':x['recorded_turn'],
                       'target_scope':'simulator_continuation_under_frozen_policies',
                       'routes':[{'actions':route['actions'],'sequence':route['sequence'],'win_rate':rate}
                                 for route,rate in zip(x['candidates'],means)],
                       'observed_by_seed':valid,'preferred_index':order[0]})
    with (OUT/'rollout-ranking-labels.jsonl').open('w',encoding='utf-8') as f:
        for row in labels:
            f.write(json.dumps(row,ensure_ascii=False)+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['run','score']);a=p.parse_args()
    torch.set_num_threads(1)
    run() if a.mode=='run' else score()
