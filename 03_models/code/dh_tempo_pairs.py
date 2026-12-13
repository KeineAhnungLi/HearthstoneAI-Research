"""Compare early removal and development lines using paired public-information forks."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import io
import json
from time import perf_counter

import torch

from dh_search_pilot import MODEL, POINTS, priors
from dh_tempo import BRIDGE, OPPONENTS, ROOT, TOOLS
from dh_turn_trial import RootCaptured, seeds
from play_burn_mage import Bridge, PolicyRunner, deck_spec, play, rank_actions
from train_deck_policy import digest, write_json


OUT = ROOT / 'dh-tempo-pairs-1125'
OPTIONS = dict(TOOLS, auto_rank_tools=False, mirror_decks=False, compact=True)


def candidates(state, ranking, seat):
    own, enemy = state['players'][seat], state['players'][1-seat]
    threats = {c['entity']:c for c in enemy['field'] if c and c['type']=='MINION'
               and not c.get('dormant') and (c.get('atk') or 0)>0 and not c.get('shield')
               and not c.get('reborn') and c.get('health',0)>0}
    hand = {c['entity']:c for c in own['hand'] if c and c['type']=='MINION'
            and not c.get('dormant') and (c.get('atk') or 0)>0}
    friendly = {c['entity']:c for c in own['field'] if c}
    friendly[own['hero']['entity']] = own['hero']
    available = state['actions']
    develop = next((i for i in ranking if available[i]['kind']=='play'
                    and available[i]['source'] in hand and available[i]['target'] not in threats),None)
    if develop is None:
        return None
    for i in ranking:
        action = available[i]
        target = threats.get(action['target'])
        source = friendly.get(action['source'])
        if action['kind']=='attack' and target and source and (source.get('atk') or 0)>=target['health']:
            return i, develop, target['entity'], False
    power = next((i for i in ranking if available[i]['kind']=='power' and available[i]['card']=='HERO_10bp'),None)
    if power is not None:
        one_health = sorted((c for c in threats.values() if c['health']==1),key=lambda c:-c['atk'])
        if one_health:
            return power, develop, one_health[0]['entity'], True
    return None


def metrics(state, seat, target):
    a,b = state['players'][seat],state['players'][1-seat]
    def side(p):
        actors = [c for c in p['field'] if c and c['type']=='MINION']
        return dict(health=p['hero']['health'], armor=p['hero']['armor'], hand=p['handCount'],
                    active=sum(not c.get('dormant') for c in actors), dormant=sum(bool(c.get('dormant')) for c in actors),
                    attack=sum((c.get('atk') or 0) for c in actors if not c.get('dormant')))
    return dict(turn=state['turn'], own=side(a), enemy=side(b),
                original_target_present=any(c and c['entity']==target for c in b['field']))


def mine(case, model, opponents, prior):
    name, seed, seat = case
    path = OUT/'roots'/f'{name}-{seed}.json'
    if path.exists():
        return json.loads(path.read_text('utf8'))
    row = dict(opponent=name,seed=seed,seat=seat)
    reasons = Counter()
    bridge = Bridge(BRIDGE,timeout=75)
    own_deck = deck_spec(model)[1]

    def inspect(state, obs, actor, index, reason):
        if state['turn']>8:
            raise RootCaptured()
        if (obs['input']['context']['phase']!='action' or actor!=state['players'][seat]['entity']
                or actor!=state['turnOwner'] or not state['canSave']):
            return
        ranking = rank_actions(model,obs,own_deck,preview=True)
        found = candidates(state,ranking,seat)
        if not found:
            return
        clear,develop,target,power = found
        resources = bridge.send(dict(command='ai_pilot_resources',prior=prior,strictPublicOrigin=True))
        if resources['reason']:
            reasons[resources['reason']]+=1
            return
        row.update(save=bridge.send({'command':'save'})['saveId'],turn=state['turn'],target=target,
                   power=power,clear=clear,develop=develop,baseline=index,
                   moves={k:state['actions'][i] for k,i in [('clear',clear),('develop',develop),('baseline',index)]},
                   before=metrics(state,seat,target), enemy=state['players'][1-seat]['field'])
        raise RootCaptured()

    try:
        play(model,seed,seat,160,io.StringIO(),opponent_policy=opponents[name],
             bridge_instance=bridge,on_decision=inspect,**OPTIONS)
    except RootCaptured:
        pass
    except (RuntimeError,ValueError) as exc:
        row['error']=str(exc)
    finally:
        bridge.close()
    row['fallbacks']=dict(reasons)
    write_json(path,row)
    return row


def continue_pair(root, model, opponents, prior):
    name, seed, seat, target = (root[k] for k in ('opponent','seed','seat','target'))
    path = OUT/'pairs'/f'{name}-{seed}.json'
    if path.exists():
        return json.loads(path.read_text('utf8'))
    out = dict(root=root, world_pairs=[])
    bridge = Bridge(BRIDGE,timeout=75)
    start = perf_counter()
    try:
        for sample,(hidden,future) in enumerate(seeds(f'dh-tempo-1125:{name}:{seed}',4)):
            row = dict(sample=sample,hidden=hidden,future=future)
            for line in ('clear','develop'):
                try:
                    before = bridge.send(dict(command='load',saveId=root['save']))
                    assert before['actions'][root[line]]==root['moves'][line]
                    fork = bridge.send(dict(command='ai_pilot_fork',prior=prior,index=root[line],hidden=hidden,future=future))
                    if not fork['available']:
                        raise ValueError(fork['reason'])
                    state = fork['state']
                    prefix = [root['moves'][line]]
                    if line=='clear' and root['power']:
                        hero = state['players'][seat]['hero']['entity']
                        hit = next((i for i,a in enumerate(state['actions']) if a['kind']=='attack'
                                    and a['source']==hero and a['target']==target),None)
                        if hit is None:
                            raise ValueError('no_legal_followup_after_power')
                        prefix.append(state['actions'][hit])
                        state = bridge.send(dict(command='act',index=hit,revision=state['revision']))
                    boundary = {}

                    def capture(position, actor):
                        if not boundary and position['turn']>=root['turn']+2 and position['turnOwner']==actor:
                            boundary.update(metrics(position,seat,target))

                    log = OUT/'pairs'/f'{name}-{seed}-{sample}-{line}.jsonl'
                    with log.open('w',encoding='utf8') as stream:
                        result = play(model,seed,seat,450,stream,opponent_policy=opponents[name],
                                      bridge_instance=bridge,start_snapshot=state,on_model_state=capture,**OPTIONS)
                    assert result['model_result'] in POINTS
                    row[line] = dict(prefix=prefix,boundary=boundary,
                                     result=result['model_result'],trace=log.name)
                except (RuntimeError,ValueError) as exc:
                    row[line] = {'error':str(exc)}
            out['world_pairs'].append(row)
    finally:
        bridge.close()
    out['seconds']=perf_counter()-start
    write_json(path,out)
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--games-per-opponent',type=int,default=32)
    parser.add_argument('--mine-only',action='store_true')
    parser.add_argument('--min-pair-seed',type=int,default=0)
    args = parser.parse_args()
    if not 1<=args.games_per_opponent<=100:
        parser.error('games per opponent must be in 1..100')
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    for folder in ('roots','pairs'):
        (OUT/folder).mkdir(parents=True,exist_ok=True)
    model=PolicyRunner(MODEL)
    opponents={k:PolicyRunner(p) for k,p in OPPONENTS.items()}
    prior=priors(opponents)
    cases=[(name,112528000+100*j+i,i%2) for j,name in enumerate(opponents) for i in range(args.games_per_opponent)]
    write_json(OUT/'protocol.json',dict(cases=cases,tools=TOOLS,layouts_per_root=4, cap_per_opponent=6,
                                        bridge=digest(BRIDGE),model=digest(MODEL),
                                        rivals={k:digest(v) for k,v in OPPONENTS.items()}))
    with ThreadPoolExecutor(max_workers=6) as pool:
        roots=list(pool.map(lambda c:mine(c,model,opponents,prior),cases))
        for name in opponents:
            print(name, sum(r['opponent']==name and 'save' in r for r in roots), 'eligible',flush=True)
        if args.mine_only:
            return
        selected=[r for name in opponents for r in [x for x in roots if x['opponent']==name and 'save' in x][:6]]
        for out in pool.map(lambda r:continue_pair(r,model,opponents,prior),
                            (r for r in selected if r['seed']>=args.min_pair_seed)):
            print(out['root']['opponent'],out['root']['seed'],round(out['seconds'],1),flush=True)


if __name__=='__main__':
    main()
