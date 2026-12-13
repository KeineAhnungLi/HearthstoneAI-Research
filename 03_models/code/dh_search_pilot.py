"""Frozen baseline and independent save checkpoints for the DH search pilot."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
from random import Random
from time import perf_counter

import torch

from ai_contract import EngineSession
from ai_contract import canonical_engine_action
from play_burn_mage import Bridge, PolicyRunner, deck_spec, play, rank_actions
from train_ranked_policies import LOCAL, write


MODEL = LOCAL / 'family-baselines-1124/random/1123/demonhunter-33b9e1385a35/best.pt'
OPPONENTS = {
    'mage': LOCAL / 'family-baselines-1124/random/1123/mage-5a9a08f21b53/best.pt',
    'blood': LOCAL / 'blood-dk-dev-1124/neural/random/1123/deathknight-55d4ff1e9e4f/best.pt',
    'shaman': LOCAL / 'mug-shaman-1121/v1/shaman-d91dbbf81e71/best.pt',
}
TOOLS = dict(lethal=True, opponent_lethal=True, turn_safety=True, opponent_turn_safety=True,
             guard_max_probes=16, lethal_fixed_nodes=32, guard_fixed_nodes=32)
OUT = LOCAL / 'dh-search-pilot-1124'
DLL = LOCAL / 'blood-dk-fixed-1124/bridge/Bridge.dll'
ARENA = (989011, 989027, 989041, 989071, 989099, 989117)
POINTS = {'WON': 1, 'TIED': .5, 'LOST': 0}


def rollout(bridge, prior, candidates, namespace, count, style=0, privacy=False):
    rng = Random(namespace)
    samples = [dict(hidden=rng.randrange(1, 2**31), future=rng.randrange(1, 2**31))
               for _ in range(count)]
    return bridge.send(dict(command='ai_pilot_privacy' if privacy else 'ai_pilot_search',
                            prior=prior, indices=candidates, samples=samples, style=style))


def candidates(state, ranking):
    actions = state['actions']
    distinct = {actions[ranking[0]]['kind']}
    alternate = next((i for i in ranking[1:] if actions[i]['kind'] not in distinct), None)
    return list(dict.fromkeys([*ranking[:2], *([] if alternate is None else [alternate])]))


def select(response, choices, limit=None):
    rows = response['rows']
    scores = [sum(POINTS[row['outcome']] for row in [r for r in rows if r['candidate'] == i][:limit])
              for i in choices]
    return choices[max(range(len(choices)), key=scores.__getitem__)]


def priors(opponents):
    return {runner.deck['class_name'].upper(): deck_spec(runner)[0]['cards'] for runner in opponents.values()}


def game(case, model, opponents, dll, out):
    cohort, other, seed, seat = case
    folder = out / cohort
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f'{other}-{seed}-seat{seat + 1}'
    receipt = dest.with_suffix('.json')
    if receipt.exists():
        return json.loads(receipt.read_text('utf-8'))
    bridge = Bridge(dll, timeout=75)
    save = None
    searched_turn = None
    root_turn = 3 + 2 * (seed % 4)

    def capture(state, actor):
        nonlocal save
        if cohort != 'generated' or save is not None or state['turn'] < root_turn:
            return
        if state['turnOwner'] != actor or state.get('choice') or len(state['actions']) < 2:
            return
        if state.get('canSave'):
            save = bridge.send(dict(command='save'))['saveId']

    def search(live, state, baseline, ranking, evidence):
        nonlocal searched_turn
        if searched_turn == state['turn'] or len(ranking) < 2:
            return baseline
        searched_turn = state['turn']
        options = candidates(state, ranking)
        started = perf_counter()
        try:
            response = rollout(live, priors(opponents), options, f'arena:{seed}:{seat}:{searched_turn}', 2)
        except (ValueError, RuntimeError) as error:
            response = dict(available=False, reason=str(error))
        choice = select(response, options) if response['available'] else baseline
        if evidence is not None:
            evidence['pilot'] = dict(baseline=baseline, selected=choice, candidates=options,
                                     elapsed=perf_counter()-started, **response)
        return choice

    started = perf_counter()
    try:
        with dest.with_suffix('.jsonl').open('w', encoding='utf-8') as trace:
            row = play(model, seed, seat, 900, trace, opponent_policy=opponents[other],
                       bridge_instance=bridge, mirror_decks=False, compact=True, audit=True,
                       tool_traces=True, auto_rank_tools=False, on_model_state=capture,
                       choose_override=search if cohort == 'search' else None, **TOOLS)
        result = dict(row, cohort=cohort, opponent=other, seed=seed, seat=seat + 1,
                      root_save=save, seconds=perf_counter() - started)
    except (RuntimeError, ValueError, OSError) as error:
        result = dict(cohort=cohort, opponent=other, seed=seed, seat=seat + 1,
                      error=str(error), seconds=perf_counter() - started)
    finally:
        bridge.close()
    write(receipt, result)
    return result


def inspect_roots(out, dll, model, opponents, mode):
    generated = json.loads((out/'generated-results.json').read_text('utf-8'))['games']
    rows = []
    prior = priors(opponents)
    bridge = Bridge(dll, timeout=75)
    try:
        for row in generated:
            save = row.get('root_save')
            if not save:
                continue
            state = bridge.send(dict(command='load', saveId=save))
            observation = EngineSession(bridge).observe(snapshot=state)
            options = candidates(state, rank_actions(model, observation, deck_spec(model)[1]))
            start = perf_counter()
            if mode == 'privacy':
                try:
                    data = rollout(bridge, prior, options, 'privacy-diagnostic', 1, privacy=True)
                except (ValueError, RuntimeError) as error:
                    data = dict(error=str(error))
                after = bridge.send(dict(command='ai_state'))
                data['authoritative_observation_equal'] = after == state
                rows.append(dict(save=save, elapsed=perf_counter()-start, **data))
                if data.get('result', {}).get('available') and data['privateDeckOrderChanged']:
                    break
                continue
            try:
                inner = rollout(bridge, prior, options, f'inner:{save}', 8)
                record = dict(save=save, opponent=row['opponent'], seed=row['seed'], options=options, inner=inner)
                if inner['available']:
                    short, long = select(inner, options, 2), select(inner, options)
                    ordered = list(dict.fromkeys((options[0], short, long)))
                    record.update(short=short, long=long, validation=[
                        rollout(bridge, prior, ordered, f'outer:{style}:{save}', 8, style)
                        for style in (0, 1)])
            except (ValueError, RuntimeError) as error:
                record = dict(save=save, error=str(error))
            rows.append(dict(record, elapsed=perf_counter()-start))
    finally:
        bridge.close()
    write(out/f'{mode}-results.json', dict(roots=rows))
    print(mode, len(rows), flush=True)


def inspect_experts(out, dll, model, opponents):
    from ranked_replay_clean import comparable
    from replay_engine import complete_hidden, semantic, upgrade_checkpoint
    from support_directory import SupportDirectory

    pack = LOCAL / 'family-baselines-1124/demonhunter.json.gz'
    with gzip.open(pack, 'rt', encoding='utf-8') as file:
        corpus = json.load(file)
    games = [game for game in corpus['group']['games'] if game['split'] == 'train']
    Random(989351).shuffle(games)
    roots, rejected = [], []
    support = SupportDirectory()
    bridge = Bridge(dll, timeout=40)
    reserved = set()
    try:
        for source in games:
            match, replay = source['match_key'], source['replay_id']
            cohort = 'natural' if sum(r['cohort'] == 'natural' for r in roots) < 20 else 'disagreement'
            if sum(r['cohort'] == 'disagreement' for r in roots) == 15:
                break
            if match in reserved:
                continue
            reserved.add(match)
            folder = Path(source['samples_path']).parent
            try:
                tree = json.loads((folder/'decision-tree.json').read_text('utf-8'))
                artifact = json.loads((LOCAL/'replays'/f'{replay}.ssr.json').read_text('utf-8'))
                evidence = {r['meta']['decision_id']: r['input']['context'] for r in
                            map(json.loads, Path(source['samples_path']).read_text('utf-8').splitlines())}
                nodes = [n for n in tree['nodes'] if n['kind'] == 'normal' and n['id'] in evidence and len(n['edges']) >= 2]
                Random(f'989352:{match}').shuffle(nodes)
                reason = 'no_unique_comparable_action'
                for node in nodes[:5]:
                    selected = [semantic(e['native_action']) for e in node['edges'] if e['selected']]
                    if len(selected) != 1:
                        continue
                    cp = json.loads((folder/node['checkpoint']).read_text('utf-8'))
                    cp = upgrade_checkpoint(cp, artifact, node['event'])
                    cp = complete_hidden(cp, support, 989353)
                    try:
                        state = bridge.send(dict(command='ai_restore', checkpoint=cp, seed=989353))
                    except ValueError:
                        continue
                    hits = [i for i, a in enumerate(state['actions']) if semantic(canonical_engine_action(a)) == selected[0]]
                    if len(hits) != 1 or not comparable(state, evidence[node['id']], state['current'], {}):
                        continue
                    observe = EngineSession(bridge).observe(snapshot=state)
                    options = candidates(state, rank_actions(model, observe, deck_spec(model)[1]))
                    if cohort == 'disagreement' and hits[0] == options[0]:
                        continue
                    limits = state.get('restore', {}).get('limitations', [])
                    roots.append(dict(source='seen_training', cohort=cohort, match_key=match,
                                      replay_id=replay, decision_id=node['id'], event=node['event'],
                                      checkpoint=str(folder/node['checkpoint']), expert=state['actions'][hits[0]],
                                      original=state['actions'][options[0]], expert_in_candidates=hits[0] in options,
                                      limitations=limits))
                    break
                else:
                    rejected.append(dict(match_key=match, replay_id=replay, reason=reason))
            except (ValueError, KeyError, OSError, RuntimeError) as error:
                rejected.append(dict(match_key=match, replay_id=replay, reason=str(error)))
    finally:
        bridge.close()
    write(out/'expert-results.json', dict(roots=roots, rejected=rejected))
    print('expert roots', len(roots), 'rejected', len(rejected), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('smoke', 'baseline', 'generated', 'privacy', 'roots', 'search', 'experts'))
    parser.add_argument('--output', type=Path, default=OUT)
    parser.add_argument('--bridge', type=Path, default=DLL)
    parser.add_argument('--workers', type=int, default=6)
    args = parser.parse_args()
    torch.set_num_threads(1)
    model = PolicyRunner(MODEL)
    opponents = {name: PolicyRunner(path) for name, path in OPPONENTS.items()}
    files = dict(main=MODEL, bridge=args.bridge, **OPPONENTS)
    config = dict(weights_and_bridge={key: sha256(path.read_bytes()).hexdigest() for key, path in files.items()},
                  tools=TOOLS, arena_seeds=ARENA, arena_opponents=list(OPPONENTS),
                  generated_seeds=list(range(989201, 989216)))
    write(args.output / 'baseline-protocol.json', config)
    if args.mode in ('privacy', 'roots'):
        inspect_roots(args.output, args.bridge, model, opponents, args.mode)
        return
    if args.mode == 'experts':
        inspect_experts(args.output, args.bridge, model, opponents)
        return
    if args.mode == 'search':
        check = json.loads((args.output/'privacy-results.json').read_text('utf-8'))['roots']
        if not any(row.get('equal') and row.get('repeated') and row.get('privateDeckOrderChanged')
                   and row.get('authoritative_observation_equal') and row['result']['available'] for row in check):
            raise ValueError('Search requires a passing projection and replay check')
    if args.mode == 'smoke':
        cases = [('smoke', 'shaman', 989001, 0)]
    elif args.mode == 'generated':
        cases = [('generated', other, seed, seat % 2)
                 for seat, (other, seed) in enumerate(zip(list(OPPONENTS) * 5, range(989201, 989216)))]
    else:
        cases = [(args.mode, other, seed, seat) for other in OPPONENTS for seed in ARENA for seat in (0, 1)]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda c: game(c, model, opponents, args.bridge, args.output), cases))
    write(args.output / f'{args.mode}-results.json', dict(games=results))
    print(f'{args.mode}: {sum(r.get("model_result") in ("WON", "LOST", "TIED") for r in results)}/{len(cases)}', flush=True)


if __name__ == '__main__':
    main()
