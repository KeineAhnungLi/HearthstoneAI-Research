"""Ten-round local Swiss league for saved SoloStone deck policies."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import random

import torch

from play_burn_mage import POLICY_HEROES, PolicyRunner, play


LABELS = {
    'burn-mage-443-runs': '直伤法 443',
    'burn-mage-v2': '直伤法 121 v2',
    'burn-mage-1120': '直伤法 121 旧版',
    'mug-shaman-1121': '法术萨 v1',
    'mage/ppo.pt': '直伤法 PPO',
    'shaman/ppo.pt': '法术萨 PPO',
    'rogue-db8af6b1ec62': '旧版盗贼',
    'shaman-e222a8f1c58f': '旧版萨满',
    '/v2-deathknight/': '血 DK v2',
    '/v2-demonhunter/': '虚空克苏恩 DH v2',
    '/deathknight/': '血 DK v1',
    '/demonhunter/': '虚空克苏恩 DH v1',
}


def write(path, data):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', 'utf-8')
    temp.replace(path)


def entrants(directory, previous=None):
    names = {path.resolve() for file in ('best.pt', 'ppo.pt') for path in directory.rglob(file)}
    previous_labels = {}
    if previous:
        recorded = json.loads(previous.read_text('utf-8'))['roster']
        previous_labels = {Path(r['checkpoint']).resolve():r['name'].replace('随从萨','法术萨')
                           for r in recorded.values()}
        names.update(previous_labels)
    names = sorted(names)
    roster, runners = {}, {}
    for path in names:
        state = torch.load(path, map_location='cpu', weights_only=True)
        deck = state['deck']
        digest = hashlib.sha256()
        digest.update(json.dumps([state['model_config'], state['vocab'], deck['class_name'], deck['cards']],
                                 sort_keys=True).encode())
        for name, weight in sorted(state['model'].items()):
            digest.update(name.encode())
            digest.update(weight.contiguous().numpy().tobytes())
        key = digest.hexdigest()[:12]
        if key in roster:
            roster[key]['aliases'].append(str(path))
            continue
        if deck['class_name'] not in POLICY_HEROES or not state.get('supports_mulligan'):
            raise ValueError(f'Model cannot play with a trained mulligan: {path}')
        label = previous_labels.get(path) or next(
            (text for part, text in LABELS.items() if part in path.as_posix()), path.parent.name)
        cohort = deck.get('rank_cohort')
        if cohort:
            label = {'mage':'直伤法', 'demonhunter':'寻罪克瞎', 'deathknight':'血 DK'}[deck['class_name']] + ' ' + {
                'top1000':'前1000','legend':'传说','all':'全样本'}[cohort]
        roster[key] = {'id': key, 'name': label, 'checkpoint': str(path), 'aliases': [],
                       'class_name': deck['class_name'], 'deck_family': deck['fingerprint']}
        if cohort:
            roster[key]['rank_cohort'] = cohort
        runners[key] = PolicyRunner(path)
    return roster, runners


def standings(roster, initial_order, history):
    scores = {key: {'id': key, 'name': r['name'], 'points': 0, 'opponents': [], 'match': Counter(),
                    'games': Counter(), 'byes': 0} for key, r in roster.items()}
    for result in history:
        a, b = result['players']
        if b is None:
            scores[a]['points'] += 1
            scores[a]['byes'] += 1
            continue
        for key, other in ((a, b), (b, a)):
            scores[key]['opponents'].append(other)
        if result['status'] != 'completed':
            scores[a]['match']['unresolved'] += 1
            scores[b]['match']['unresolved'] += 1
            continue
        for key, other in ((a, b), (b, a)):
            for game in result['games']:
                decided = game['winner']
                outcome = 'draw' if decided is None else 'win' if decided == key else 'loss'
                scores[key]['games'][outcome] += 1
            outcome = 'win' if result['winner'] == key else 'loss' if result['winner'] == other else 'draw'
            scores[key]['match'][outcome] += 1
            scores[key]['points'] += {'win': 1, 'loss': 0, 'draw': 0.5}[outcome]
    for score in scores.values():
        score['buchholz'] = sum(scores[k]['points'] for k in score['opponents'])
        score['game_diff'] = score['games']['win'] - score['games']['loss']
    return sorted(scores.values(), key=lambda s: (-s['points'], -s['buchholz'], -s['game_diff'],
                                                   initial_order[s['id']]))


def pair_round(ranked):
    ranked = list(ranked)
    bye = None
    if len(ranked) % 2:
        fewest = min(s['byes'] for s in ranked)
        idx = next(i for i in range(len(ranked) - 1, -1, -1) if ranked[i]['byes'] == fewest)
        bye = ranked.pop(idx)['id']

    @lru_cache(None)
    def best(mask):
        if not mask:
            return (0, 0, 0, 0), ()
        a = (mask & -mask).bit_length() - 1
        remaining = mask ^ (1 << a)
        results = []
        for b in range(a + 1, len(ranked)):
            if remaining & (1 << b):
                x, y = ranked[a], ranked[b]
                repeats = x['opponents'].count(y['id'])
                gap = int(2 * abs(x['points'] - y['points']))
                costs, rest = best(remaining ^ (1 << b))
                local = (int(repeats > 0), repeats, gap, b - a)
                results.append((tuple(i + j for i, j in zip(local, costs)),
                                ((x['id'], y['id']),) + rest))
        return min(results, key=lambda r: r[0])

    pairs = list(best((1 << len(ranked)) - 1)[1])
    return pairs + ([(bye, None)] if bye else [])


def fixture(a, b, seed, runners, dll, folder, lethal=False, turn_safety=True, lethal_ms=1000, tool_traces=False):
    if b is None:
        return {'players': [a, b], 'status': 'bye'}
    rejected = []
    for attempt in range(3):
        game_seed = seed + attempt
        games = []
        errors = []
        for seat in (0, 1):
            path = folder / f'seed-{game_seed}-seat-{seat + 1}.jsonl'
            try:
                with path.open('w', encoding='utf-8') as trace:
                    result = play(runners[a], game_seed, seat, 900, trace, opponent_policy=runners[b],
                                  bridge_dll=dll, engine_timeout=90, mirror_decks=False, compact=True,
                                  lethal=lethal, opponent_lethal=lethal, turn_safety=turn_safety,
                                  lethal_max_ms=lethal_ms, tool_traces=tool_traces)
                winner = {'WON': a, 'LOST': b, 'TIED': None}[result['model_result']]
                games.append(dict(result, winner=winner, trace=path.name))
            except (ValueError, RuntimeError, KeyError) as exc:
                errors.append({'seat': seat + 1, 'error': str(exc), 'trace': path.name})
                break
        if not errors:
            counts = Counter(g['winner'] for g in games)
            winner = a if counts[a] > counts[b] else b if counts[b] > counts[a] else None
            return {'players': [a, b], 'status': 'completed', 'winner': winner, 'seed': game_seed,
                    'games': games, 'rejected_attempts': rejected}
        rejected.append({'seed': game_seed, 'errors': errors, 'games': games})
    return {'players': [a, b], 'status': 'unresolved', 'rejected_attempts': rejected}


def run(args):
    torch.set_num_threads(1)
    roster, runners = entrants(args.models, args.previous_roster)
    if len(roster) < 2:
        raise ValueError('At least two distinct models required')
    args.output.mkdir(parents=True, exist_ok=True)
    initial = sorted(roster)
    random.Random(args.seed).shuffle(initial)
    order = {key: i for i, key in enumerate(initial)}
    config = {'rounds': args.rounds, 'seed': args.seed, 'roster': roster, 'initial_order': initial,
              'bridge_sha256': hashlib.sha256(args.bridge.read_bytes()).hexdigest(), 'lethal_search': args.lethal,
              'turn_safety': not args.no_turn_safety, 'lethal_ms': args.lethal_ms,
              'tool_traces': args.tool_traces}
    config_path = args.output / 'config.json'
    if config_path.exists() and json.loads(config_path.read_text('utf-8')) != config:
        raise ValueError('Existing league configuration differs')
    write(config_path, config)
    print('entrants', len(roster), [r['name'] for r in roster.values()], flush=True)
    history = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for number in range(1, args.rounds + 1):
            root = args.output / f'round-{number:02d}'
            root.mkdir(exist_ok=True)
            pairs = pair_round(standings(roster, order, history))
            pairing_path = root / 'pairings.json'
            if pairing_path.exists() and json.loads(pairing_path.read_text('utf-8')) != list(map(list, pairs)):
                raise ValueError(f'Existing round {number} pairings differ')
            write(pairing_path, pairs)
            futures = {}
            completed = {}
            for i, (a, b) in enumerate(pairs):
                folder = root / f'table-{i + 1:02d}'
                folder.mkdir(exist_ok=True)
                path = folder / 'result.json'
                if path.exists():
                    completed[i] = json.loads(path.read_text('utf-8'))
                else:
                    seed = args.seed + number * 1000 + i * 10
                    futures[pool.submit(fixture, a, b, seed, runners, args.bridge, folder, args.lethal, not args.no_turn_safety, args.lethal_ms, args.tool_traces)] = (i, path)
            for job in as_completed(futures):
                i, path = futures[job]
                result = completed[i] = job.result()
                write(path, result)
                print('table', number, i + 1, result['status'], result.get('winner'),
                      len(result.get('rejected_attempts', [])), flush=True)
            history.extend(completed[i] for i in range(len(pairs)))
            ranking = standings(roster, order, history)
            write(args.output / 'standings.json', {'rounds_completed': number, 'ranking': ranking,
                                                   'results': history})
            print('round', number, [(s['name'], s['points']) for s in ranking], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, default=Path('local'))
    parser.add_argument('--previous-roster', type=Path)
    parser.add_argument('--lethal-ms', type=int, default=1000)
    parser.add_argument('--tool-traces', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--bridge', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=10)
    parser.add_argument('--seed', type=int, default=271821)
    parser.add_argument('--workers', type=int, default=5)
    parser.add_argument('--no-turn-safety', action='store_true', help='Reproduce the historical baseline')
    parser.add_argument('--lethal', action='store_true', help='Enable certified lethal on both sides')
    args = parser.parse_args()
    args.bridge = args.bridge.resolve()
    run(args)
