"""Explore turn outcomes and fit an offline win-value model from observed afterstates."""
import argparse
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import random

from play_burn_mage import Bridge, PolicyRunner, deck_spec
from ranked_replay_clean import observed_results
from replay_training import Observation
from train_ranked_policies import LOCAL, read, write

NUMERICS=('mana','maxMana','handCount','deck','secretCount','corpses','overloadPending','overloadLocked')
CARD_STATE=('id','type','cost','atk','health','maxHealth','armor','durability','taunt','frozen','shield','dormant',
            'exhausted','charge','rush','reborn','silenced','lifesteal','poisonous','windfury','attacksThisTurn','spellpower','prepared')


def card_state(c):
    if not c:
        return None
    result={k:c.get(k) for k in CARD_STATE}
    result['effects']=[(x.get('id'),bool(x.get('untilEndOfTurn'))) for x in c.get('effects') or []]
    return result


def afterstate(raw, owner):
    sides=sorted(raw['players'],key=lambda p:p['entity']!=owner)
    if len(sides)!=2 or sides[0]['entity']!=owner or any(not p['hero'] for p in sides):
        raise ValueError('Incomplete afterstate')
    result=[]
    for i,p in enumerate(sides):
        side={k:p.get(k,0) for k in NUMERICS}
        for k in ('hero','weapon','power','secondaryPower'):
            side[k]=card_state(p.get(k))
        side['field']=[card_state(c) for c in p['field'] if c]
        if i==0:
            side['hand']=[card_state(c) for c in p['hand'] if c]
        result.append(side)
    return {'turn':raw['turn'],'players':result}


def features(state):
    out=[state['turn']/30]
    for p in state['players']:
        hero=p['hero']; weapon=p['weapon'] or {}; board=p['field']
        value=lambda x,k: x.get(k) or 0
        out += [value(hero,'health')/35,value(hero,'armor')/15,value(weapon,'atk')/5,
                value(weapon,'durability')/4,*[value(p,k)/12 for k in NUMERICS],
                len(board)/7,sum(value(c,'atk') for c in board)/20,
                sum(value(c,'health') for c in board)/20,
                sum(bool(c['taunt']) for c in board)/4,
                sum(bool(c['frozen']) for c in board)/4,
                sum(bool(c['shield']) for c in board)/4,
                sum(value(c,'spellpower') for c in board)/4]
    return out


def observed_afterstates(game):
    try:
        artifact=read(LOCAL/'replays'/f"{game['replay_id']}.ssr.json")
        _,outcomes=observed_results(artifact)
        pid=artifact['source']['decisionPlayerId']
        obs=Observation(artifact)
        result=[]
        seen=set()
        for event in artifact['events']:
            obs.apply(event)
            if (event['op']!='tag_change' or event.get('entity')!=obs.game or
                event.get('tag')!=19 or event.get('value')!=6 or obs.current()==pid):
                continue
            turn=obs.tag(obs.game,20)
            if turn<=1 or (obs.epoch,turn) in seen or pid not in obs.players:
                continue
            outcome=outcomes.get((obs.epoch,pid),{}).get('result')
            if outcome not in (4,5,6):
                continue
            owner=obs.players[pid]
            raw=obs.view()
            if any(not p['hero'] for p in raw['players']):
                continue
            seen.add((obs.epoch,turn))
            result.append({'match_key':game['match_key'],'replay_id':game['replay_id'],'class':game['class_name'],
                           'split':game['split'],'turn':turn,'features':features(afterstate(raw,owner)),
                           'result':{4:1.,5:0.,6:.5}[outcome]})
        return result
    except (ValueError,KeyError,FileNotFoundError):
        return []


def fit_value(data,out):
    import torch
    from torch import nn
    torch.set_num_threads(2);torch.manual_seed(1122)
    train=[r for r in data if r['split']=='train']
    test=[r for r in data if r['split']=='test']
    if not train or not test:
        raise ValueError('The outcome-value experiment needs independent train and test replays')
    assert {r['match_key'] for r in train}.isdisjoint({r['match_key'] for r in test})
    X=lambda part:torch.tensor([r['features'] for r in part],dtype=torch.float32)
    Y=lambda part:torch.tensor([r['result'] for r in part],dtype=torch.float32)
    tx,ty=X(train),Y(train)
    model=nn.Sequential(nn.Linear(tx.shape[1],32),nn.ReLU(),nn.Linear(32,1))
    opt=torch.optim.AdamW(model.parameters(),lr=.006)
    for _ in range(20):
        for batch in torch.randperm(len(tx)).split(64):
            opt.zero_grad()
            loss=nn.functional.binary_cross_entropy_with_logits(model(tx[batch]).flatten(),ty[batch])
            loss.backward();opt.step()
    with torch.inference_mode():
        actual=Y(test)
        prediction=model(X(test)).flatten().sigmoid()
        prior=ty.mean()
        pos=prediction[actual==1];neg=prediction[actual==0]
        auc=(pos[:,None]>neg).float().mean()+.5*(pos[:,None]==neg).float().mean() if len(pos) and len(neg) else None
        metrics={'training_results':len(train),'test_results':len(test),
                 'training_matches':len({r['match_key'] for r in train}),'test_matches':len({r['match_key'] for r in test}),
                 'test_brier':float(((prediction-actual)**2).mean()),
                 'constant_prior_brier':float(((prior-actual)**2).mean()),'test_auc':float(auc) if auc is not None else None}
    torch.save({'model':model.state_dict(),'feature_count':tx.shape[1],'target':'observed_final_match_result'},
               out/'afterstate-value.pt')
    write(out/'value-metrics.json',metrics)
    return model,metrics


def explore(bridge, start, *, max_probes=240, max_depth=7, fanout=5):
    queue=deque()
    unknown=Counter()
    outcomes={}
    owner=start['current']
    root_turn=start['turn']
    probes=0
    def enqueue(prefix,tape,prob,actions):
        for i,_ in sorted(enumerate(actions),key=lambda y:y[1]['kind']!='end'):
            queue.append((prefix+[i],tape,prob))
    enqueue([],[],1.,start['actions'])
    while queue and probes<max_probes:
        path,tape,prob=queue.popleft()
        result=bridge.send({'command':'ai_turn_preview','revision':start['revision'],
                            'path':path,'randomChoices':tape})
        probes+=1
        status=result['status']
        if status=='chance':
            count=result['bound']
            if count<=fanout and len(tape)<4:
                for i in range(count):
                    queue.append((path,tape+[i],prob/count))
            else:
                unknown['chance_cap']+=1
        elif status=='progress':
            state=result['state']
            if len(path)<max_depth and state['current']==owner and state['turn']==root_turn and state['actions']:
                enqueue(path,tape,prob,state['actions'])
            else:
                unknown['depth_or_actor']+=1
        elif status in ('win','self_loss','tie','ended'):
            visible=afterstate(result['state'],owner)
            key=hashlib.sha256(json.dumps([status,visible],sort_keys=True).encode()).hexdigest()
            row=outcomes.setdefault(key,{'status':status,'afterstate':visible,'witness':[], 'observed_paths':0,
                                         'deterministic_path':None})
            row['observed_paths']+=1
            if not tape and row['deterministic_path'] is None:
                row['deterministic_path']=path
            if len(row['witness'])<3:
                row['witness'].append({'indices':path,'random_choices':tape,'chance_weight_given_action_path':prob})
        else:
            unknown[result.get('reason',status)]+=1
    if queue:
        unknown['unvisited_budget_frontier']+=len(queue)
    return {'probes':probes,'frontier':dict(unknown),'complete_within_supported_information':not unknown,
            'outcomes':list(outcomes.values())}


def match_cases(out,dll,value):
    import torch
    swiss=LOCAL/'swiss-ranked-1122'
    roster=read(swiss/'config.json')['roster']
    cases=[]
    for c in read(swiss/'review-cases.json'):
        path=Path(c['trace'])
        group=read(path.with_name('result.json'))
        g=next(g for g in group['games'] if g['trace']==path.name)
        seats=group['players'][::1 if g['model_seat']==1 else -1]
        decks=[deck_spec(PolicyRunner(roster[i]['checkpoint']))[0] for i in seats]
        bridge=Bridge(dll,timeout=40)
        try:
            state=bridge.send({'command':'new','seed':g['seed'],'decks':decks})
            with path.open(encoding='utf-8') as f:
                for step,row in enumerate(map(json.loads,f)):
                    if step==c['step']:
                        break
                    ix=state['actions'].index(row['engine_action'])
                    state=bridge.send({'command':'act','revision':state['revision'],'index':ix})
                    assert [{k:p['hero'][k] for k in ('health','armor')} for p in state['players']]==row['heroes_after']
            assert state['turn']==c['turn']
            report=explore(bridge,state)
            for result in report['outcomes']:
                if result['status']=='ended':
                    with torch.inference_mode():
                        result['model_value']=float(value(torch.tensor(features(result['afterstate']))).sigmoid().item())
                else:
                    result['model_value']={'win':1.,'self_loss':0.,'tie':.5}[result['status']]
            deterministic=[r for r in report['outcomes'] if r['deterministic_path']]
            best=max(deterministic,key=lambda o:o['model_value'],default=None)
            report.update(seed=c['seed'],turn=c['turn'],actor=c['actor'],
                          status_counts=dict(Counter(o['status'] for o in report['outcomes'])),
                          chosen_deterministic=best and {'status':best['status'],'path':best['deterministic_path'],
                              'value':best['model_value'],'first_action':state['actions'][best['deterministic_path'][0]]})
            cases.append(report)
            print(c['seed'],report['status_counts'],report['frontier'],flush=True)
        finally:
            bridge.close()
    write(out/'turn-outcomes.json',cases)
    write(out/'outcome-search-summary.json',[{k:v for k,v in c.items() if k!='outcomes'} for c in cases])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--bridge',type=Path,required=True)
    args=p.parse_args()
    root=args.output.resolve()
    root.mkdir(parents=True,exist_ok=True)
    games=read(LOCAL/'ranked-policies-1122/corpus.json')['games']
    chosen=[]
    for cls in ('mage','demonhunter','deathknight'):
        for split,size in [('train',48),('test',20)]:
            pool=[g for g in games if g['class_name']==cls and g['split']==split]
            random.Random(1122).shuffle(pool)
            chosen.extend(pool[:size])
    with ProcessPoolExecutor(max_workers=5) as pool:
        data=[row for result in pool.map(observed_afterstates,chosen) for row in result]
    with (root/'observed-afterstates.jsonl').open('w',encoding='utf-8') as f:
        for row in data:
            f.write(json.dumps(row)+'\n')
    value,metrics=fit_value(data,root)
    print(metrics,flush=True)
    match_cases(root,args.bridge.resolve(),value)
