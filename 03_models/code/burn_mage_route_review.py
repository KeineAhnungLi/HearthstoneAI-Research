"""Pair the old burn Mage specialist with transfer SFT and review turn alternatives."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
from threading import local

import torch

from burn_mage_transfer_ppo import DLL, MAGE
from deck_policy import PolicyRunner
from expanded_turn_study import act
from play_burn_mage import Bridge, deck_spec, play
from train_ranked_policies import LOCAL, read, write


OUT = LOCAL / 'burn-mage-route-review-1123'
SFT = LOCAL / 'burn-mage-transfer-1123/sft/mage-5a9a08f21b53/best.pt'
SEEDS = range(926321, 926333)
TOOLS = dict(lethal=True, opponent_lethal=True, lethal_max_ms=100,
             turn_safety=True, opponent_turn_safety=True, guard_max_probes=16)
FUTURE = (926421, 926422, 926423, 926424)
CATEGORIES = ('early_end', 'reserve_burn', 'spellpower_first', 'discount_first')
BURN = {'CATA_485', 'CATA_489', 'CATA_489t', 'CATA_489t2',
        'EX1_277', 'CORE_EX1_277', 'TIME_855', 'FIR_910'}
WORKER = local()


def matchup(out, workers):
    old, specialist = PolicyRunner(MAGE), PolicyRunner(SFT)
    directory = out / 'duels'
    directory.mkdir(parents=True, exist_ok=True)
    write(out / 'duel-config.json', dict(old=str(MAGE), sft=str(SFT), bridge=str(DLL),
                                         seeds=list(SEEDS), both_seats=True, tools=TOOLS))

    def game(seed, seat):
        path = directory / f'{seed}-{seat+1}.json'
        if path.exists():
            return read(path)
        errors = []
        for _ in range(2):
            try:
                with path.with_suffix('.jsonl').open('w', encoding='utf-8') as trace:
                    result = play(specialist, seed, seat, 750, trace, opponent_policy=old,
                                  mirror_decks=False, compact=True, auto_rank_tools=False,
                                  bridge_dll=DLL, engine_timeout=55, tool_traces=True, **TOOLS)
                result['errors'] = errors
                write(path, result)
                return result
            except (RuntimeError, ValueError, KeyError, OSError) as exc:
                errors.append(str(exc))
        return dict(seed=seed, model_seat=seat+1, errors=errors)

    games = []
    with ThreadPoolExecutor(workers) as pool:
        jobs = [pool.submit(game, seed, seat) for seed in SEEDS for seat in (0, 1)]
        for job in as_completed(jobs):
            g = job.result()
            games.append(g)
            print('duel', g['seed'], g['model_seat'], g.get('model_result', g.get('errors')), flush=True)
    games.sort(key=lambda g: (g['seed'], g['model_seat']))
    by_seed = {seed: [g.get('model_result') for g in games if g['seed'] == seed] for seed in SEEDS}
    valid = {seed: v for seed, v in by_seed.items() if len(v)==2 and None not in v}
    write(out / 'duels.json', dict(seed_pairs=valid, sft_outcomes=dict(Counter(r for v in valid.values() for r in v)),
                                    games=games))


def suffix(trace, index):
    row = trace[index]
    actions = []
    for item in trace[index:]:
        action = item['engine_action']
        if item['turn'] != row['turn'] or action['player'] != row['engine_action']['player']:
            break
        if action['kind'] == 'choice':
            break
        actions.append(action)
        if action['kind'] == 'end':
            return actions
    return []


def execute(bridge, state, path, owner):
    before = next(p for p in state['players'] if p['entity'] != owner)['hero']
    paid = {}
    labels = []
    for action in path:
        if state['over']:
            break
        matching = [i for i, candidate in enumerate(state['actions']) if candidate == action]
        if len(matching) != 1 or state['turnOwner'] != owner:
            raise ValueError('Forced action disappeared or control changed')
        if action['kind'] == 'play':
            card = next(c for p in state['players'] if p['entity'] == owner
                        for c in p['hand'] if c['entity'] == action['source'])
            paid[str(action['source'])] = card['cost']
        labels.append(action['label'])
        state = act(bridge, state, matching[0])
    if not state['over'] and state['turnOwner'] == owner:
        raise ValueError('The tested route did not reach the next turn')
    after = next(p for p in state['players'] if p['entity'] != owner)['hero']
    return state, dict(actions=labels, costs=paid, damage=before['health']+before['armor']-after['health']-after['armor'])


def candidates(state, trace, index):
    row = trace[index]
    action = row['engine_action']
    if state['turn'] < 4 or row['decision_source'] == 'certain_lethal':
        return
    owner = action['player']
    cards = state['actions']
    own = next(p for p in state['players'] if p['entity']==owner)
    rival = next(p for p in state['players'] if p['entity']!=owner)
    if action['kind'] == 'end':
        def priority(a):
            if a['kind'] == 'activate':
                return 0
            if a['kind'] == 'attack' and a['target'] == rival['hero']['entity']:
                return 1
            if a['kind'] == 'attack':
                attacker = next((c for c in own['field'] if c and c['entity']==a['source']), None)
                target = next((c for c in rival['field'] if c and c['entity']==a['target']), None)
                if attacker and target and attacker['atk']>=target['health'] and attacker['health']>target['atk']:
                    return 2
            if a['kind'] == 'power' and a['target'] == rival['hero']['entity']:
                return 3
            return 9
        for useful in sorted(cards, key=priority)[:3]:
            if priority(useful)<9:
                yield 'early_end', [action], [useful, action], None, 'recorded'
        return
    if action['kind']!='play':
        return
    actual = suffix(trace, index)
    if not actual:
        return
    burn = action['card'] in BURN
    if burn and len(actual)==2 and state['turn'] <= 19:
        if action['target'] in (None, rival['hero']['entity']):
            yield 'reserve_burn', actual, actual[1:], action['source'], 'recorded'
    for offset, follow in enumerate(actual[1:-1], 1):
        if follow['kind'] != 'play':
            continue
        moved = [follow, *actual[:offset], *actual[offset+1:]]
        if burn and follow['card']=='CATA_458':
            yield 'spellpower_first', actual, moved, action['source'], 'recorded'
        if burn and follow['card']=='TLC_364':
            yield 'discount_first', actual, moved, action['source'], 'recorded'
        if action['card']=='CATA_452' and follow['card'] in BURN:
            yield 'discount_first', actual, moved, action['source'], 'recorded'
        if action['card']=='CATA_458' and follow['card'] in BURN:
            yield 'spellpower_first', moved, actual, follow['source'], 'inverted_recorded_good_order'
    if action['card']=='CATA_458' and len(actual)==2:
        for hit in cards:
            if hit['kind']=='play' and hit['card'] in BURN and hit['target'] in (None, rival['hero']['entity']):
                yield 'spellpower_first', [hit,*actual], [action,hit,actual[-1]], hit['source'], 'constructed_reorder'
    if burn:
        seers = {c['entity'] for c in own['field'] if c and c['id']=='END_022' and c['health']==c['maxHealth']}
        for enabler in cards:
            if enabler['kind']=='power' and enabler['target'] in seers:
                yield 'spellpower_first', actual, [enabler,*actual], action['source'], 'added_enabler'
    # Also test whether spending a legal Kalec first improves a recorded burn
    # route. This adds an action instead of merely swapping the existing ones.
    if burn and len(actual)==2 and not any(a['card']=='CATA_458' for a in actual[:-1]):
        kalec = next((a for a in cards if a['kind']=='play' and a['card']=='CATA_458'), None)
        if kalec:
            yield 'spellpower_first', actual, [kalec, *actual], action['source'], 'added_enabler'
        story = next((a for a in cards if a['kind']=='play' and a['card']=='TLC_364'), None)
        if story:
            yield 'discount_first', [action, story, actual[-1]], [story, *actual], action['source'], 'constructed_reorder'
    if action['card']=='CATA_452' and len(actual)==2:
        damage = next((a for a in cards if a['kind']=='play' and a['card'] in BURN
                       and a['target'] in (None, rival['hero']['entity'])), None)
        if damage:
            yield 'discount_first', [action, damage, actual[-1]], [damage, *actual], action['source'], 'constructed_reorder'


def mine_one(directory, duel, runners, only=None):
    seed, sft_seat = duel['seed'], duel['model_seat']-1
    trace = [json.loads(line) for line in (directory / f'{seed}-{sft_seat+1}.jsonl').read_text('utf-8').splitlines()]
    by_seat = runners if sft_seat == 0 else runners[::-1]
    bridge = Bridge(DLL, timeout=45)
    found = []
    try:
        decks = [deck_spec(runner)[0] for runner in by_seat]
        state = bridge.send(dict(command='new', seed=seed, decks=decks))
        for i, row in enumerate(trace):
            action = row['engine_action']
            root = list(candidates(state, trace, i))
            if only is not None:
                root = [row for row in root if row[0]==only]
            if root:
                save = bridge.send({'command':'save'})['saveId']
            state = act(bridge, state, state['actions'].index(action))
            if [{k:p['hero'][k] for k in ('health','armor')} for p in state['players']] != row['heroes_after']:
                raise ValueError(f'Recorded duel diverged at action {i}')
            if not root:
                continue
            cached = bridge.send({'command':'save'})['saveId']
            for category, actual, alternate, card, method in root:
                values = []
                try:
                    for line in (actual, alternate):
                        start = bridge.send({'command':'load','saveId':save})
                        _, summary = execute(bridge, start, line, action['player'])
                        values.append(summary)
                except (ValueError, KeyError, StopIteration):
                    continue
                first, second = values
                if category=='spellpower_first' and second['damage'] <= first['damage']:
                    continue
                if category=='discount_first' and first['costs'][str(card)] <= second['costs'][str(card)]:
                    continue
                if category=='reserve_burn' and first['damage'] <= second['damage']:
                    continue
                if category=='early_end' and alternate[0]['kind']=='activate' and start['turn']>25:
                    continue
                seat = next(k for k,p in enumerate(start['players']) if p['entity']==action['player'])
                found.append(dict(duel_seed=seed, duel_seat=sft_seat+1, actor_seat=seat,
                                  actor_model='sft' if seat==sft_seat else 'old', owner=action['player'],
                                  turn=row['turn'], step=i, save=save, category=category,
                                  original=actual, alternative=alternate, method=method, initial_routes=values))
                break
            state = bridge.send({'command':'load','saveId':cached})
    finally:
        bridge.close()
    return found


def mine(out, workers, only=None):
    duels = read(out / 'duels.json')
    runners = [PolicyRunner(SFT), PolicyRunner(MAGE)]
    found = []
    rejected = []
    with ThreadPoolExecutor(workers) as pool:
        jobs = {pool.submit(mine_one, out/'duels', duel, runners, only): duel
                for duel in duels['games'] if 'model_result' in duel}
        for task in as_completed(jobs):
            duel = jobs[task]
            try:
                rows = task.result()
            except (ValueError, RuntimeError, KeyError, OSError) as err:
                rejected.append(dict(seed=duel['seed'], seat=duel['model_seat'], error=str(err)))
                continue
            found.extend(rows)
            print('mined', duel['seed'], duel['model_seat'], dict(Counter(r['category'] for r in rows)), flush=True)
    selected=[]
    for category in (CATEGORIES if only is None else (only,)):
        eligible = sorted((r for r in found if r['category']==category),
                          key=lambda r: (r['method']!='recorded', r['turn'], r['duel_seed'], r['duel_seat'], r['step']))
        seen=set()
        for row in eligible:
            if row['duel_seed'] in seen:
                continue
            seen.add(row['duel_seed'])
            row['id'] = f'{category}-{len(seen)}'
            selected.append(row)
            if len(seen)==4:
                break
    if only is None:
        write(out/'route-plan.json', dict(selected=selected, inventory=dict(Counter(r['category'] for r in found)),
                                          rejected=rejected, future_seeds=FUTURE))
    else:
        plan=read(out/'route-plan.json')
        existing={r['category'] for r in plan['selected']}
        if only in existing:
            print('retained already selected cases', only, flush=True)
        else:
            plan['selected'].extend(selected)
            plan['inventory'][only]=sum(r['category']==only for r in found)
            plan['rejected'].extend(rejected)
            write(out/'route-plan.json',plan)
    print('selected', dict(Counter(r['category'] for r in selected)), flush=True)


def reinvest(out):
    plan = read(out/'route-plan.json')
    if any(r['category']=='discount_reinvest' for r in plan['selected']):
        return
    bridge = Bridge(DLL, timeout=45)
    cases = []
    try:
        for row in plan['selected']:
            if row['category'] != 'discount_first':
                continue
            prefixes = []
            for key in ('original','alternative'):
                state = bridge.send(dict(command='load', saveId=row['save']))
                for action in row[key][:-1]:
                    state = act(bridge, state, state['actions'].index(action))
                prefixes.append(state)
            baseline, discounted = prefixes
            new = [a for a in discounted['actions'] if a not in baseline['actions']
                   and a['kind'] in ('power','play') and a['card'] not in BURN]
            # Prefer developing or drawing; use hero power when that is the
            # only productive action newly affordable with the saved mana.
            new.sort(key=lambda a: (a['kind']!='play', a['target'] is not None))
            for action in new:
                rival = next(p for p in discounted['players'] if p['entity']!=row['owner'])
                if action['kind']=='power' and action['target']!=rival['hero']['entity']:
                    continue
                line = [*row['alternative'][:-1], action, row['alternative'][-1]]
                try:
                    start = bridge.send(dict(command='load', saveId=row['save']))
                    _, summary = execute(bridge, start, line, row['owner'])
                except (ValueError, KeyError, StopIteration):
                    continue
                cases.append(dict(row, id=f'discount_reinvest-{len(cases)+1}', category='discount_reinvest',
                                  alternative=line, initial_routes=[row['initial_routes'][0],summary],
                                  method='spend_saved_mana', extra_action=action['label']))
                break
    finally:
        bridge.close()
    plan['selected'].extend(cases)
    plan['inventory']['discount_reinvest']=len(cases)
    write(out/'route-plan.json',plan)
    print('discount reinvestment cases',len(cases),flush=True)


def run_route(out, row, seed, variant):
    folder = out/'continuations'
    path = folder/f"{row['id']}-{seed}-{variant}.json"
    if path.exists():
        cached=read(path)
        if cached['status']!='error':
            return cached
    errors = []
    for _ in range(2):
        try:
            if not hasattr(WORKER, 'bridge'):
                WORKER.bridge = Bridge(DLL, timeout=55)
                WORKER.runners = [PolicyRunner(SFT), PolicyRunner(MAGE)]
            bridge = WORKER.bridge
            state = bridge.send(dict(command='ai_rollout_load', saveId=row['save'], futureSeed=seed))
            state, tested = execute(bridge, state, row[variant], row['owner'])
            if state['over']:
                result = dict(model_result=state['players'][row['actor_seat']]['result'], turn=state['turn'])
            else:
                i = int(row['actor_model']=='old')
                with path.with_suffix('.jsonl').open('w', encoding='utf-8') as trace:
                    result = play(WORKER.runners[i], seed, row['actor_seat'], 750, trace,
                                  opponent_policy=WORKER.runners[1-i], bridge_instance=bridge, start_snapshot=state,
                                  mirror_decks=False, compact=True, auto_rank_tools=False, **TOOLS)
            record = dict(status=result['model_result'], turn=result['turn'], route=tested, errors=errors)
            break
        except (ValueError, KeyError, StopIteration, RuntimeError, OSError) as err:
            errors.append(str(err))
            if hasattr(WORKER, 'bridge'):
                WORKER.bridge.close()
                del WORKER.bridge
            record = dict(status='error', errors=errors)
    write(path, record)
    return record


def compare_routes(out, workers):
    manifest = read(out/'route-plan.json')
    (out/'continuations').mkdir(exist_ok=True)
    points = {'WON':1, 'TIED':.5, 'LOST':0}
    by_case = {r['id']:{} for r in manifest['selected']}
    with ThreadPoolExecutor(workers) as pool:
        jobs = {pool.submit(run_route,out,row,s,variant):(row['id'],s,variant)
                for row in manifest['selected'] for s in manifest['future_seeds']
                for variant in ('original','alternative')}
        for i,task in enumerate(as_completed(jobs),1):
            name, seed, variant = jobs[task]
            by_case[name].setdefault(seed,{})[variant] = task.result()
            if i%12==0 or i==len(jobs):
                print('rollouts',i,'/',len(jobs),flush=True)
    for row in manifest['selected']:
        pairs = by_case[row['id']]
        good = [v for v in pairs.values() if all(x['status'] in points for x in v.values())]
        row.update(results=pairs, valid_pairs=len(good), win_points={
            v:sum(points[p[v]['status']] for p in good) for v in ('original','alternative')})
    write(out/'route-results.json',manifest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUT)
    parser.add_argument('--workers', type=int, default=5)
    parser.add_argument('--stage', choices=('duel','mine','reinvest','rollout','all'), default='duel')
    parser.add_argument('--only', choices=CATEGORIES)
    args = parser.parse_args()
    torch.set_num_threads(1)
    if args.stage in ('duel','all'):
        matchup(args.output, args.workers)
    if args.stage in ('mine','all'):
        mine(args.output, args.workers, args.only)
    if args.stage in ('reinvest','all'):
        reinvest(args.output)
    if args.stage in ('rollout','all'):
        compare_routes(args.output, args.workers)
