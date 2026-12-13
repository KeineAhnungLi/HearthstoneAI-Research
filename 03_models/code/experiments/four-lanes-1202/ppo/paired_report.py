"""Summarize new-vs-old B on matched seats, with a paired seed bootstrap."""
from collections import Counter, defaultdict
import json
from random import Random

POINTS = {'WON': 1., 'LOST': 0., 'TIED': .5}


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def actions(path):
    with path.open(encoding='utf-8') as stream:
        return [json.loads(line) for line in stream]


def describe_flip(folder, opponent, seed, seat, before, after):
    old, new = (actions(folder / f'{arm}-{opponent}-{seed}-seat{seat}.jsonl')
                for arm in ('old', 'new'))
    divergence = None
    for x, y in zip(old, new):
        if x['engine_action'] != y['engine_action'] or x['model'] != y['model']:
            divergence = dict(turn=x['turn'], step=x['step'], old_action=x['engine_action'],
                              new_action=y['engine_action'], old_model_turn=x['model'],
                              new_model_turn=y['model'])
            break
    return dict(opponent=opponent, seed=seed, seat=seat, old=before['model_result'],
                new=after['model_result'], old_terminal_turn=before['turn'],
                new_terminal_turn=after['turn'], first_different_action=divergence,
                old_terminal_heroes=old[-1]['heroes_after'],
                new_terminal_heroes=new[-1]['heroes_after'])


def cluster_interval(clusters):
    blocks = [(sum(v), len(v)) for _, v in sorted(clusters.items())]
    rng = Random(12025080)
    estimates = []
    for _ in range(10000):
        scores, counts = zip(*rng.choices(blocks, k=len(blocks)))
        estimates.append(sum(scores) / sum(counts))
    estimates.sort()
    return [estimates[250], estimates[9749]]


def summary(cases):
    old = Counter(a['model_result'] for a, _ in cases)
    new = Counter(b['model_result'] for _, b in cases)
    score = lambda counts: sum(POINTS[r] * n for r, n in counts.items()) / len(cases)
    delta = score(new) - score(old)
    score_clusters = defaultdict(list)
    win_clusters = defaultdict(list)
    for a, b in cases:
        old_result, new_result = a['model_result'], b['model_result']
        score_clusters[a['seed']].append(POINTS[new_result] - POINTS[old_result])
        win_clusters[a['seed']].append(int(new_result == 'WON') - int(old_result == 'WON'))

    transitions = Counter(f"{a['model_result']}->{b['model_result']}" for a, b in cases)
    return dict(games_each=len(cases), old_outcomes=dict(old), new_outcomes=dict(new),
                old_score=score(old), new_score=score(new), score_difference=delta,
                old_win_rate=old['WON']/len(cases), new_win_rate=new['WON']/len(cases),
                win_rate_difference=(new['WON']-old['WON'])/len(cases),
                score_bootstrap_95=cluster_interval(score_clusters),
                win_rate_bootstrap_95=cluster_interval(win_clusters), transitions=dict(transitions))


def report(stage):
    result = read(stage / 'evaluation/results.json')
    if result['planned_seed_blocks'] != 160:
        raise RuntimeError('Expected exactly 160 registered opponent/seed blocks')
    match = {(g['arm'], g['opponent'], g['seed'], g['model_seat']):g for g in result['games']}
    fields = list(result['field'])
    seeds = read(stage / 'continuation-protocol.json')['evaluation_seeds']
    planned = {(arm, opponent, seed, seat) for arm in ('old', 'new')
               for opponent in fields for seed in seeds for seat in (1, 2)}
    if len(result['games']) != 640 or match.keys() != planned:
        raise RuntimeError('Evaluation must preserve all 640 registered game receipts')
    pairs = defaultdict(list)
    exclusions = []
    examples = []
    for opponent in fields:
        representatives = {}
        for seed in seeds:
            missing = [match[arm, opponent, seed, seat] for arm in ('old', 'new')
                       for seat in (1, 2) if 'model_result' not in match[arm, opponent, seed, seat]]
            if missing:
                exclusions.append(dict(opponent=opponent, seed=seed, failed_cases=missing))
                continue
            for seat in (1, 2):
                before, after = (match[arm, opponent, seed, seat] for arm in ('old', 'new'))
                pairs[opponent].append((before, after))
                outcomes = (before['model_result'], after['model_result'])
                if outcomes not in (('WON','LOST'),('LOST','WON')):
                    continue
                existing = representatives.get(outcomes)
                if existing and existing['first_different_action'] and existing['first_different_action']['old_action']['kind'] != 'mulligan':
                    continue
                candidate = describe_flip(stage / 'evaluation/games', opponent, seed, seat, before, after)
                first = candidate['first_different_action']
                if existing is None or (first and first['old_action']['kind'] != 'mulligan'):
                    representatives[outcomes] = candidate
        examples.extend(representatives.values())
    if 160 - len(exclusions) != result['common_seed_blocks']:
        raise RuntimeError('Common seed block verification failed')
    output = dict(
        planned_games_per_policy=320, common_seed_blocks=result['common_seed_blocks'],
        excluded_blocks=exclusions,
        panel=summary([case for cases in pairs.values() for case in cases]),
        by_opponent={opponent:summary(cases) for opponent,cases in pairs.items()},
        interval_method='Percentile paired bootstrap of 40 seed clusters, preserving both seats and all opponent matches for each sampled seed',
        representative_flips=examples,
        evaluation_retried_valid_cases=sum(bool(g['errors']) and 'model_result' in g for g in match.values()))
    temp = stage / 'completed.tmp'
    temp.write_text(json.dumps(output, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    temp.replace(stage / 'completed.json')
    return output



