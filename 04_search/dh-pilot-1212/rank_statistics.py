"""Paired, seed-clustered summaries for the local end-of-turn ranking pilot.

Call paired_summary(rows) with one row per (seed, seat). Both seats 1 and 2
must be present. Score the learned policy as win=1, draw=.5, loss=0.

* Direct match: seat is the learned seat. Omit 'manual'. The other player
  receives 1-learned. The estimand is learned score minus 0.5.
* Common opponent: seat is the test deck seat. Include 'manual' from the
  corresponding run on that seed and seat. The estimand is learned score
  minus manual score. One row now represents two games.

Rates include half credit for draws. Multiply deltas by 100 for percentage
points. CIs resample whole seeds. The sign-flip p-value tests the null that
the two labels are exchangeable independently within each seed, swapping
both seats together. Neither procedure handles tuning on the evaluation set.

Run python -B rank_statistics.py for tiny in-memory checks.
"""
from collections import Counter
from math import comb
from random import Random

BOOTSTRAP_SEED = 12128731
N_BOOTSTRAP = 20000


def _sign_flip(deltas):
    """Exact two-sided randomization on the quarter-point lattice, ties included."""
    units = [round(4 * d) for d in deltas]
    cutoff = abs(sum(units))
    if cutoff == 0:
        return 1.0
    # Aggregate +/- allocations of identical magnitudes with binomial weights.
    magnitudes = Counter(abs(x) for x in units if x)
    counts = {0: 1}
    for magnitude, n in magnitudes.items():
        nxt = Counter()
        for i in range(n + 1):
            offset = magnitude * (2 * i - n)
            ways = comb(n, i)
            for previous, weight in counts.items():
                nxt[previous + offset] += weight * ways
        counts = nxt
    return sum(n for x, n in counts.items() if abs(x) >= cutoff) / (1 << sum(magnitudes.values()))


def _percentiles(samples):
    samples.sort()
    def q(p):
        pos = p * (len(samples) - 1)
        j = int(pos)
        return samples[j] + (pos - j) * (samples[j + 1] - samples[j])
    return [q(.025), q(.975)]


def _wdl(values, neutral):
    return dict(wins=sum(x > neutral for x in values),
                draws=sum(x == neutral for x in values),
                losses=sum(x < neutral for x in values))


def paired_summary(rows):
    """Return JSON-compatible statistics. Incomplete pairs raise ValueError."""
    rows = list(rows)
    if not rows:
        raise ValueError('Expected at least one complete seed')
    matched = 'manual' in rows[0]
    values = {}
    for row in rows:
        seed, seat = row.get('seed'), row.get('seat')
        if type(seed) is not int or type(seat) is not int or seat not in (1, 2):
            raise ValueError(f'Invalid seed or seat: {(seed, seat)}')
        if (seed, seat) in values:
            raise ValueError(f'Duplicate seed and seat: {(seed, seat)}')
        if ('manual' in row) != matched:
            raise ValueError('Do not mix direct and common-opponent results')
        learned = row.get('learned')
        scores = (learned, row.get('manual')) if matched else (learned,)
        if any(isinstance(v, bool) or v not in (0, .5, 1) for v in scores):
            raise ValueError(f'Missing or invalid score for {(seed, seat)}')
        values[seed, seat] = (float(learned), float(row['manual'] if matched else 1 - learned))

    seeds = sorted({s for s, seat in values})
    missing = [(s, j) for s in seeds for j in (1, 2) if (s, j) not in values]
    if missing:
        raise ValueError(f'Missing seed and seat: {missing}')
    n = len(seeds)
    clusters = [tuple((a + b) / 2 for a, b in zip(values[s, 1], values[s, 2])) for s in seeds]
    deltas = [a - (b if matched else .5) for a, b in clusters]
    learned_scores, manual_scores = zip(*values.values())
    learned_rate = sum(learned_scores) / len(values)
    manual_rate = sum(manual_scores) / len(values)
    # Derive the difference *within* each bootstrap replicate. In particular
    # the common-opponent CI is not a difference of marginal confidence limits.
    rng = Random(BOOTSTRAP_SEED)
    left, right, differences = [], [], []
    for _ in range(N_BOOTSTRAP):
        a = b = 0.
        for x, y in rng.choices(clusters, k=n):
            a += x
            b += y
        left.append(a / n)
        right.append(b / n)
        differences.append((a - b) / n if matched else a / n - .5)
    notes = []
    if n < 10:
        notes.append('Few independent seeds. Treat the interval as exploratory.')
    if len(set(deltas)) == 1:
        notes.append('No observed between-seed variation. A point interval does not imply certainty.')
    return dict(
        comparison='common_opponent' if matched else 'direct',
        n_seeds=n, n_games=n * (4 if matched else 2), n_seat_pairs=2 * n,
        learned_rate=learned_rate, manual_rate=manual_rate,
        delta=sum(deltas) / n,
        delta_definition='learned - manual' if matched else 'learned - 0.5',
        learned_ci95=_percentiles(left), manual_ci95=_percentiles(right),
        delta_ci95=_percentiles(differences),
        learned_wdl=_wdl(learned_scores, .5), manual_wdl=_wdl(manual_scores, .5),
        seed_wdl=_wdl(deltas, 0), p_two_sided=_sign_flip(deltas),
        test='exact whole-seed sign flip', ci='whole-seed percentile bootstrap',
        bootstrap_seed=BOOTSTRAP_SEED, bootstrap_replicates=N_BOOTSTRAP, notes=notes)


if __name__ == '__main__':
    import json
    direct = [dict(seed=s, seat=j, learned=v) for s, pair in enumerate(((1, 1), (1, .5), (0, 1)))
              for j, v in enumerate(pair, start=1)]
    x = paired_summary(direct)
    assert x['n_games'] == 6 and x['delta'] == .25 and x['p_two_sided'] == .5
    assert x['seed_wdl'] == dict(wins=2, draws=1, losses=0)
    assert x == paired_summary(reversed(direct))
    matched = [dict(r, manual=r['learned']) for r in direct]
    y = paired_summary(matched)
    assert y['n_games'] == 12 and y['delta_ci95'] == [0., 0.] and y['p_two_sided'] == 1.
    assert _sign_flip([.5] * 6) == 2 / 64
    for bad in ([], direct[:-1], direct + direct[:1], matched[:1] + direct[1:],
                [dict(direct[0], learned=None)] + direct[1:]):
        try:
            paired_summary(bad)
        except ValueError:
            continue
        raise AssertionError('Invalid input unexpectedly accepted')
    print(json.dumps({'direct': x, 'common_opponent': y}, allow_nan=False))
