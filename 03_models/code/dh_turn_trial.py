"""Compare equal-size shortlists on registered native roots with paired rollouts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
from random import Random
from time import perf_counter

import torch

from dh_search_pilot import Bridge, MODEL, OPPONENTS, POINTS, PolicyRunner, TOOLS, deck_spec, play, priors, rank_actions, write
from dh_turn_head import HandHead, KINDS, OUT, shortlist


class RootCaptured(Exception):
    pass


def seeds(namespace, count):
    rng = Random(namespace)
    return [(rng.randrange(1, 2**31), rng.randrange(1, 2**31)) for _ in range(count)]


def compare(case, bridge_path, model, opponents, head, output):
    opponent = opponents[case['opponent']]
    path = output / f"{case['opponent']}-{case['seed']}.json"
    if path.exists():
        return json.loads(path.read_text('utf-8'))
    bridge = Bridge(bridge_path.resolve(), timeout=75)
    start = perf_counter()
    receipt = dict(case)
    root = {}
    prior = priors(opponents)
    own_deck = deck_spec(model)[1]
    tools = dict(TOOLS, auto_rank_tools=False, mirror_decks=False, compact=True)
    seat, seed = case['seat'], case['seed']

    def capture(state, observation, actor, index, reason):
        if (actor != state['players'][seat]['entity'] or actor != state['turnOwner']
            or not case['turn'][0] <= state['turn'] <= case['turn'][1]
            or observation['input']['context']['phase'] != 'action'
            or len(state['actions']) < 2 or not state['canSave']):
            return
        ranking = rank_actions(model, observation, own_deck)
        options = shortlist(state, ranking, index, observation['input'], head.scores(observation['input']))
        save = bridge.send(dict(command='save'))['saveId']
        root.update(save=save, turn=state['turn'], baseline=index, reason=reason, options=options,
                    actions={i: state['actions'][i] for i in sorted(set(sum(options.values(), [])))})
        raise RootCaptured()

    def continuation(index, sampling):
        hidden, future = sampling
        bridge.send(dict(command='load', saveId=root['save']))
        fork = bridge.send(dict(command='ai_pilot_fork', index=index, hidden=hidden, future=future, prior=prior))
        if not fork['available']:
            raise ValueError(fork['reason'])
        result = play(model, seed, seat, 450, io.StringIO(), opponent_policy=opponent,
                      bridge_instance=bridge, start_snapshot=fork['state'], **tools)
        if result['model_result'] not in POINTS:
            raise ValueError('incomplete_specialist_rollout')
        return POINTS[result['model_result']]

    def paired(indices, stage, samples):
        worlds = seeds(f"dh-turn-head-1124:{stage}:{case['opponent']}:{seed}", samples)
        return {i: [continuation(i, world) for world in worlds] for i in indices}

    try:
        try:
            play(model, seed, seat, 160, io.StringIO(), opponent_policy=opponent, bridge_instance=bridge,
                 on_decision=capture, **tools)
        except RootCaptured:
            pass
        if not root:
            raise ValueError('no_decision_in_registered_turn_band')
        receipt.update(root)
        options = root['options']
        baseline = root['baseline']
        indices = sorted(set(sum(options.values(), [])))
        inner = paired(indices, 'inner', 2)
        chosen = {k: max(options[k], key=lambda i: sum(inner[i])) for k in KINDS}
        receipt.update(inner=inner, chosen=chosen)
        write(path.with_suffix('.selection.json'), receipt)
        outer = paired(sorted({baseline, *chosen.values()}), 'outer', 8)
        receipt.update(outer=outer, deltas={k: sum(a-b for a,b in zip(outer[i], outer[baseline]))/8
                                           for k, i in chosen.items()})
    except (ValueError, RuntimeError) as error:
        receipt.update(fallback=str(error), deltas=dict.fromkeys(KINDS, 0.0))
    finally:
        bridge.close()
    receipt['seconds'] = round(perf_counter()-start, 3)
    write(path, receipt)
    print(case['opponent'], seed, receipt.get('fallback', receipt['deltas']), flush=True)
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--bridge', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=OUT/'native')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--only', type=int, help='Run one registered seed')
    args = parser.parse_args()
    torch.set_num_threads(1)
    args.output.mkdir(parents=True, exist_ok=True)
    bands = [(1, 4)] * 4 + [(6, 9)] * 3 + [(12, 17)] * 3
    cases = [dict(opponent=name, seed=1124400+100*j+i, seat=i%2, turn=band)
             for j, name in enumerate(OPPONENTS) for i, band in enumerate(bands)]
    write(args.output/'protocol.json', dict(cases=cases, inner=2, outer=8, tools=TOOLS,
                                           continuation='frozen player-view specialist'))
    model = PolicyRunner(MODEL)
    opponent_models = {name: PolicyRunner(path) for name, path in OPPONENTS.items()}
    checkpoint = torch.load(OUT/'head.pt', weights_only=True)
    head = HandHead(model, checkpoint['frequency'], checkpoint['layer'])
    with ThreadPoolExecutor(args.workers) as pool:
        receipts = list(pool.map(lambda case: compare(case, args.bridge, model, opponent_models, head, args.output),
                                 (case for case in cases if args.only is None or case['seed'] == args.only)))
    if args.only is None:
        write(args.output/'results.json', receipts)


if __name__ == '__main__':
    main()
