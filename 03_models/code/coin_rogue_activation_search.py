"""Compare committing to Aya with holding her this turn in local policy games."""
import argparse
import json
from hashlib import sha256
from pathlib import Path
from random import Random

import torch

from ai_contract import EngineSession
from play_burn_mage import Bridge, PolicyRunner, deck_spec, play, rank_actions


LOCAL = Path(__file__).resolve().parent / 'local'
AYA = 'JAIL_504'
COIN = {'GAME_005'}
FACTIONS = ('JAIL_504t', 'JAIL_504t2', 'JAIL_504t3')
ROGUE = LOCAL / 'policies/1119-family80-v3/rogue-db8af6b1ec62/best.pt'
MAGE = LOCAL / 'family-baselines-1124/random/1125/mage-5a9a08f21b53/best.pt'
OUT = LOCAL / 'coin-rogue-search-1124'


class Captured(Exception):
    pass


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def hold_action(state, ranking):
    for index in ranking:
        action = state['actions'][index]
        if action['kind'] != 'play' or action['card'] != AYA:
            return index
    raise ValueError('no_legal_hold_action')


def capture(bridge, rogue, mage, seed):
    root = {}
    def at_decision(state, observation, actor, index, reason):
        if (state['turn'] == 1 and observation['input']['context']['phase'] == 'action'
                and state['turnOwner'] == state['players'][0]['entity']):
            # This frozen runtime sometimes gives the only Aya deck the first turn.
            # Exclude the opening immediately, before using any further decisions or results.
            raise ValueError('invalid_opening_aya_should_go_second')
        if (actor != state['players'][0]['entity'] or actor != state['turnOwner']
                or observation['input']['context']['phase'] != 'action'):
            return
        own = state['players'][0]
        copies = [c for c in own['hand'] if c['id'] == AYA]
        if not copies or not state['canSave']:
            return
        ranking = rank_actions(rogue, observation, deck_spec(rogue)[1])
        plays = [i for i in ranking if state['actions'][i]['kind'] == 'play']
        direct = [i for i in plays if state['actions'][i]['card'] == AYA]
        coins = [i for i in plays if state['actions'][i]['card'] in COIN]
        gap = min(c['cost'] for c in copies) - own['mana']
        if not direct and not (0 < gap <= len({state['actions'][i]['source'] for i in coins})
                              and sum(bool(card) for card in own['field']) < 7):
            return
        hold = hold_action(state, ranking)
        root.update(turn=state['turn'], mana=own['mana'], coins_available=len(coins),
                    own_hand_size=own['handCount'], root_cost=min(c['cost'] for c in copies),
                    prefix_coins=0 if direct else gap, first_aya=(direct or coins)[0],
                    hold=hold, hold_action=state['actions'][hold],
                    baseline=state['actions'][index], save=bridge.send({'command':'save'})['saveId'])
        raise Captured()

    try:
        play(rogue, seed, 0, 450, None, opponent_policy=mage, bridge_instance=bridge,
             mirror_decks=False, auto_rank_tools=False, compact=True, on_decision=at_decision)
    except Captured:
        return root
    return None


def act(bridge, state, index):
    return bridge.send(dict(command='act', revision=state['revision'], index=index))


def evaluate(bridge, root, route, hidden, future, rogue, mage, seed):
    bridge.send(dict(command='load', saveId=root['save']))
    first = root['hold'] if route == 'hold' else root['first_aya']
    fork = bridge.send(dict(command='ai_pilot_fork', index=first, hidden=hidden, future=future,
                            prior={'MAGE': deck_spec(mage)[0]['cards']}))
    if not fork['available']:
        return {'reason':fork['reason']}
    return finish_route(bridge, fork['state'], root, route, rogue, mage, seed)


def finish_route(bridge, state, root, route, rogue, mage, seed, model_seat=0):
    if route in FACTIONS:
        # The first action already played Aya or the first ordinary Coin.
        # Re-read legality after every play. Rank alternate placements using the fixed policy.
        session = EngineSession(bridge)
        remaining_plays = []
        if root['prefix_coins']:
            remaining_plays = [COIN] * (root['prefix_coins'] - 1) + [{AYA}]
        for card in remaining_plays:
            order = rank_actions(rogue, session.observe(snapshot=state), deck_spec(rogue)[1])
            hits = [i for i in order if state['actions'][i]['kind']=='play' and state['actions'][i]['card'] in card]
            if not hits:
                return {'reason':'activation_prefix_interrupted'}
            state = act(bridge, state, hits[0])
        offers = {c['entity']:c['id'] for c in (state.get('choice') or {}).get('cards', [])}
        matches = [i for i,a in enumerate(state['actions']) if offers.get(a.get('option')) == route]
        if len(matches) != 1:
            return {'reason':'aya_offer_not_resolved'}
        state = act(bridge, state, matches[0])

    def restrict(live, pos, preferred, ranking, evidence):
        if route == 'hold' and pos['turn'] == root['turn']:
            return hold_action(pos, ranking)
        return preferred

    result = play(rogue, seed, model_seat, 450, None, opponent_policy=mage, bridge_instance=bridge,
                  start_snapshot=state, auto_rank_tools=False, mirror_decks=False, compact=True,
                  choose_override=restrict if route == 'hold' else None)
    return {'outcome':result['model_result']}


def runtime_info(dll):
    return {name:sha256(dll.with_name(name).read_bytes()).hexdigest()
            for name in ('Bridge.dll', 'SabberStoneCore.dll', 'HsSim.dll')}


def fixed_strategy_trial(rogue, mage, path, dll):
    """Ex ante simulated matchups. Branches are committed before looking at the simulated future."""
    points = {'WON':1, 'TIED':0.5, 'LOST':0}
    result = {'scope':'Fixed conditional strategies from fresh simulated games. On the first eligible '
                      'decision, launch now with a predeclared faction or hold Aya this turn while '
                      'permitting other plays. Continuations use frozen policies, no guards. '
                      'Stage two uses separate opening seeds. Scores conditional on reaching the trigger.',
              'runtime':runtime_info(dll),
              'development_seeds':list(range(11242701, 11242713)),
              'validation_seeds':list(range(11243001, 11243013))}
    for stage in ('development', 'validation'):
        cases = []
        routes = ('hold', *FACTIONS) if stage == 'development' else ('hold', result['chosen'])
        for seed in result[stage+'_seeds']:
            bridge = Bridge(dll, timeout=60)
            case = {'seed':seed}
            try:
                root = capture(bridge, rogue, mage, seed)
                if root:
                    case['root'] = {k:v for k,v in root.items() if k!='save'}
                    case['outcomes'] = {}
                    for route in routes:
                        state = bridge.send(dict(command='load', saveId=root['save']))
                        first = root['hold'] if route=='hold' else root['first_aya']
                        state = act(bridge, state, first)
                        outcome = finish_route(bridge, state, root, route, rogue, mage, seed)
                        case['outcomes'][route] = outcome
                else:
                    case['reason'] = 'no_eligible_activation_before_terminal'
            except (RuntimeError, ValueError) as exc:
                case['reason'] = str(exc)
            finally:
                bridge.close()
            cases.append(case)
            print(stage, seed, case.get('reason') or case.get('outcomes'), flush=True)
        result[stage] = cases
        paired = [c['outcomes'] for c in cases if all('outcome' in c.get('outcomes',{}).get(r,{}) for r in routes)]
        if stage=='development':
            if not paired:
                write(path, result)
                return
            # Predeclared tie break follows FACTIONS order.
            result['chosen'] = max(FACTIONS, key=lambda r:sum(points[row[r]['outcome']] for row in paired))
        write(path, result)


def compare(bridge, root, rogue, mage, seed, stage, count, routes):
    rng = Random(f'coin-rogue-1124:{seed}:{stage}')
    rows = []
    for _ in range(count):
        hidden, future = rng.randrange(1, 2**31), rng.randrange(1, 2**31)
        results = {}
        for route in routes:
            try:
                results[route] = evaluate(bridge, root, route, hidden, future, rogue, mage, seed)
            except (ValueError, RuntimeError) as exc:
                results[route] = {'reason':str(exc)}
            if not results[route].get('outcome'):
                break
        rows.append(dict(hidden=hidden, future=future, routes=results))
        if len(results)!=len(routes) or any('outcome' not in r for r in results.values()):
            break
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seeds', type=int, default=8)
    p.add_argument('--inner', type=int, default=2)
    p.add_argument('--outer', type=int, default=4)
    p.add_argument('--bridge', type=Path, default=OUT/'runtime/Bridge.dll')
    p.add_argument('--fixed-strategies', action='store_true',
                   help='Compare predeclared timing rules on fresh simulated openings without hidden-state reconstruction.')
    args = p.parse_args()
    if min(args.seeds, args.inner, args.outer) < 1:
        p.error('sample sizes must be positive')
    OUT.mkdir(exist_ok=True)
    torch.set_num_threads(1)
    rogue, mage = PolicyRunner(ROGUE), PolicyRunner(MAGE)
    dll = args.bridge.resolve()
    if args.fixed_strategies:
        fixed_strategy_trial(rogue, mage, OUT/'fixed-strategies.json', dll)
        return
    points = {'WON':1, 'TIED':0.5, 'LOST':0}
    report = {'scope':'Synthetic policy games. Fixed older rogue and mage. No tactical overrides. '
                       'Two arms: best of three specific activation routes vs best policy first action '
                       'excluding Aya and holding this turn. Opponent deck prior fixed by matchup. '
                       'One root per seed, fixed seat, no match win-rate estimate.', 'runtime':runtime_info(dll), 'cases':[]}
    # Write each registered case even when the fair hidden-world projection refuses a fork.
    for seed in range(11242701, 11242701 + args.seeds):
        bridge = Bridge(dll, timeout=60)
        case = {'seed':seed}
        try:
            root = capture(bridge, rogue, mage, seed)
            if root:
                case['root'] = {k:v for k,v in root.items() if k!='save'}
                inner = compare(bridge, root, rogue, mage, seed, 'select', args.inner, FACTIONS)
                case['selection'] = inner
                if len(inner)==args.inner and all(all('outcome' in row['routes'].get(r,{}) for r in FACTIONS) for row in inner):
                    totals = {r: sum(points[row['routes'][r]['outcome']] for row in inner) for r in FACTIONS}
                    case['chosen'] = max(FACTIONS, key=totals.get)
                    case['validation'] = compare(bridge, root, rogue, mage, seed, 'validate',
                                                 args.outer, ['hold',case['chosen']])
            else:
                case['reason'] = 'no_eligible_activation_before_terminal'
        except (RuntimeError, ValueError) as exc:
            case['reason'] = str(exc)
        finally:
            bridge.close()
        report['cases'].append(case)
        write(OUT/'paired-activation.json', report)
        print(seed, case.get('reason') or list(case.keys()), flush=True)


if __name__=='__main__':
    main()
