"""Validate 480 V6 receipts, compare complete swapped seats, export JSON and CSV.

No arena or training code executes here. For each head-to-head, deltas refer
to left score minus 50%. Across the two games against the same old policy the
diagnostic delta is adaptive minus fixed, matched by seed AND focal seat.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path

from rank_statistics import paired_summary
from v5_stats import CASES, events, export, fork_counts, pair_row, read_game, require

ROOT = Path(__file__).resolve().parent / 'diagnostics/rank_v6'
EXPECTED = {('adaptive', 'old'), ('fixed', 'old'), ('adaptive', 'fixed')}


def config(root):
    data = (root / 'arena_protocol.json').read_bytes()
    plan = json.loads(data.decode('utf-8-sig'))
    require(plan['seeds'] == list(range(16000000, 16000080)), 'V6 seed block changed')
    require(len(plan['pairs']) == 3 and set(map(tuple, plan['pairs'])) == EXPECTED,
            'V6 matchup missing or duplicated')
    require(plan['seats'] == [1, 2], 'V6 requires both seat assignments')
    return plan, hashlib.sha256(data).hexdigest()


def summary(group):
    p = group['paired']
    return dict(left=group['left'], right=group['right'], seeds=p['n_seeds'],
                games=p['n_games'], **p['learned_wdl'], score_rate=p['learned_rate'],
                score_low=p['learned_ci95'][0], score_high=p['learned_ci95'][1],
                delta_vs_half=p['delta'], p_two_sided=p['p_two_sided'], p_holm=group['p_holm'],
                **group['categories'], divergent_seeds=group['divergent_seeds'])


def main(root=ROOT):
    plan, sha = config(root)
    seeds, pairs = plan['seeds'], plan['pairs']
    expected = {f'{seed}_{left}_{right}_{seat}.json' for seed in seeds
                for left, right in pairs for seat in (1, 2)}
    found = {path.name for path in (root / 'arena').glob('*.json')}
    require(expected == found, f'Inventory mismatch: missing {sorted(expected-found)[:6]}, '
                               f'extra {sorted(found-expected)[:6]}')
    games, rows, openings, groups = [], [], {}, {}
    common = {(seed, seat): dict(seed=seed, seat=seat) for seed in seeds for seat in (1, 2)}
    totals = Counter()
    for left, right in pairs:
        flow = {left: Counter(), right: Counter()}
        scores, paired = [], []
        for seed in seeds:
            twin = []
            for seat in (1, 2):
                g, row = read_game(root, seed, left, right, seat)
                require(openings.setdefault(seed, row['root_key']) == row['root_key'],
                        f'{seed}: six games do not share one opening')
                twin.append(g)
                scores.append(dict(seed=seed, seat=seat, learned=g['score']))
                if right == 'old':
                    common[seed, seat]['learned' if left == 'adaptive' else 'manual'] = g['score']
                counts = {left: Counter(), right: Counter()}
                for action in g['trace']:
                    counts[action['player']].update(events(action))
                for role, player in (('left', left), ('right', right)):
                    flow[player].update(counts[player])
                    row.update({role + '_' + k: v for k, v in counts[player].items()})
                for name in ('steps', 'probes', 'cache_hits', 'sec'):
                    totals[name] += row[name]
                games.append(row)
            paired.append(pair_row(*twin))
        rows.extend(paired)
        forks = [r for r in paired if r['first_step'] is not None]
        categories = Counter(r['category'] for r in paired)
        groups[f'{left}_vs_{right}'] = dict(
            left=left, right=right, paired=paired_summary(scores), by_policy=flow,
            categories={k: categories[k] for k in CASES}, any_draw_seeds=sum(r['has_draw'] for r in paired),
            first={left: fork_counts(forks, 'left'), right: fork_counts(forks, 'right')},
            divergent_seeds=len(forks), matched_prefix_actions=sum(r['prefix_actions'] for r in paired))

    bound = 0.
    for i, group in enumerate(sorted(groups.values(), key=lambda x: x['paired']['p_two_sided'])):
        bound = max(bound, min(1., (len(groups)-i)*group['paired']['p_two_sided']))
        group['p_holm'] = bound
    comparison = paired_summary(list(common.values()))
    totals['cache_fraction'] = totals['cache_hits'] / max(1, totals['probes'])
    result = dict(n_seeds=len(seeds), n_games=len(games), n_pairs=len(rows), groups=groups,
                  primary=plan['primary'], secondary=plan.get('secondary'), protocol_sha256=sha,
                  common_old_diagnostic=comparison, counters=totals,
                  integrity=dict(expected_games=len(expected), paired_games=len(games),
                      identical_six_game_roots=len(openings), public_prefixes_checked=len(rows),
                      fault_sidecars=sorted(p.name for p in (root/'arena').glob('*.fault'))),
                  definitions=dict(paired='learned=left, manual=right, draws count half. Delta = left rate - .5.',
                      common_old_diagnostic='learned=adaptive; manual=fixed. Exploratory matched delta vs old, outside Holm family.',
                      p_holm='Holm adjustment over three direct comparisons with shared seeds.',
                      same_actions='Equal action histories take precedence over the draw bucket.',
                      first='Compare the same actor seat through the first different action. first_step is zero-based.',
                      checks='Public input digests and action keys through first divergence; no simulator rerun.',
                      sec='Sum of per-game times, not wall-clock time.'))
    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    export(root / 'games.csv', games)
    export(root / 'pairs.csv', rows)
    export(root / 'summary.csv', [summary(g) for g in groups.values()])
    (root / 'stats.json').write_text(text + '\n', encoding='utf8')
    for arm, group in groups.items():
        p = group['paired']
        print(arm, p['learned_wdl'], p['learned_ci95'], group['p_holm'], group['categories'])
    return result


if __name__ == '__main__':
    main()
