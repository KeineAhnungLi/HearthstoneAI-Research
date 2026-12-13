"""Offline turn ranking evaluation. Run python -B rank_arena.py 0 1 or
launch one process per zero-based shard. No training, reporting or networking.

Each seed's two seats and all its arms belong to the same worker. The result
and numeric score always refer to the focal seat. Use paired_rows('mirror')
or paired_rows('dk') as input to rank_statistics.paired_summary after all
workers finish. Missing or damaged traces raise instead of silently dropping
an inconvenient seat.
"""
from collections import Counter
import argparse
import hashlib
import json
import time
import traceback

import hybrid_match as games
from hybrid_fresh import lock
from hybrid_selective import Selective
from rank_panel import capture


ROOT = games.HERE / 'diagnostics' / 'turnrank'
OUT = ROOT / 'arena'
POINTS = {'WON': 1, 'LOST': 0, 'TIED': 0.5}
ARMS = {'mirror': ('mirror',), 'dk': ('learned', 'manual')}


def _base(seed, seat, arm):
    return OUT / f'{seed}_{seat}_{arm}'


def _trace_hash(base):
    return hashlib.sha256(base.with_suffix('.jsonl').read_bytes()).hexdigest()


def _verified(seed, seat, arm):
    base = _base(seed, seat, arm)
    receipt = games.read(base.with_suffix('.json'))
    if ((receipt['seed'], receipt['seat'], receipt['arm']) != (seed, seat, arm)
            or receipt['result'] not in POINTS or receipt['score'] != POINTS[receipt['result']]
            or not receipt['root_key'] or receipt['n'] <= 0
            or _trace_hash(base) != receipt['trace_sha256']):
        raise ValueError(f'Arena receipt or trace mismatch for {base.name}')
    return receipt


def paired_rows(group):
    """Produce complete observations in rank_statistics format. No I/O on import."""
    protocol = games.read(ROOT / 'protocol.json')
    rows = []
    for seed in protocol[group + '_seeds']:
        root = None
        for seat in (1, 2):
            match = [_verified(seed, seat, name) for name in ARMS[group]]
            if group == 'mirror':
                if root is not None and root != match[0]['root_key']:
                    raise ValueError(f'Mirror initial observations differ for seed {seed}')
                root = match[0]['root_key']
            elif match[0]['root_key'] != match[1]['root_key']:
                raise ValueError(f'Opponent pair initial observations differ for {seed} seat {seat}')
            row = dict(seed=seed, seat=seat, learned=match[0]['score'])
            if group == 'dk':
                row['manual'] = match[1]['score']
            rows.append(row)
    return rows


def _decision(obj, player, scorer, bridge, state, view, preferred):
    if player != 'learned':
        return obj.act(bridge, state, view, preferred)
    # The monkeypatch is scoped to one actor's decision. The manual player
    # and the DK never observe a patched compare(), even on exceptions.
    with capture(scorer) as seen:
        i, info = obj.act(bridge, state, view, preferred)
    if seen:
        audit = dict(seen[-1].audit)
        audit['accepted'] = bool(info.get('comparison', {}).get('accepted'))
        audit['eligible'] = seen[-1].eligible
        info['rank_audit'] = audit
    return i, info


def play(bridge, models, catalog, scorer, seed, seat, arm):
    from ai_contract import EngineSession
    from play_burn_mage import deck_spec, rank_actions

    # Both DHs share immutable PPO B weights, never turn state or history.
    names = ['learned', 'manual'] if arm == 'mirror' else [arm, 'blood']
    focal = names[0]
    if seat == 2:
        names.reverse()
    roles = {p: ('blood' if p == 'blood' else 'dh') for p in names}
    specs = {p: deck_spec(models[roles[p]]) for p in names}
    agents = {p: Selective(specs[p][0]['cards'], roles[p],
                           'proof' if p == 'blood' else 'selective', catalog)
              for p in names}
    started = time.perf_counter()
    state = bridge.send(dict(command='new', seed=seed, decks=[specs[p][0] for p in names]))
    owners = {p['entity']: name for p, name in zip(state['players'], names)}
    base = _base(seed, seat, arm)
    counts = Counter()
    root_key = None
    times = []
    with base.with_suffix('.jsonl').open('w', encoding='utf8') as stream:
        while not state['over']:
            if len(times) >= 500:
                raise RuntimeError('No terminal result in 500 steps')
            player = owners[state['current']]
            role = roles[player]
            raw = EngineSession(bridge).observe(snapshot=state)
            if raw['turn_layer']['context_limitations'] or state.get('faulted'):
                raise ValueError('Invalid decision view')
            v = games.public(bridge, state)
            key = games.digest(v)
            if root_key is None:
                root_key = key
            pref = rank_actions(models[role], raw, specs[player][1], preview=True)[0]
            obj = agents[player]
            st = time.perf_counter()
            i, info = _decision(obj, player, scorer, bridge, state, v, pref)
            dt = round((time.perf_counter() - st) * 1000, 2)
            if not 0 <= i < len(v['legal_actions']):
                raise RuntimeError('Strategy returned an invalid action')
            obj.record(v, i)
            counts[player + '.' + info['reason']] += 1
            if i != pref:
                counts[player + '.changed'] += 1
            if info.get('comparison', {}).get('cuts', {}).get('budget'):
                counts[player + '.exhausted'] += 1
            audit = info.get('rank_audit', {})
            if audit.get('eligible'):
                counts['rank_panels'] += 1
            if audit.get('changed'):
                counts['rank_changed'] += 1
                if audit.get('accepted'):
                    counts['rank_accepted'] += 1
            record = dict(step=len(times), seed=seed, seat=seat, arm=arm, turn=state['turn'],
                          player=player, role=role, actor_seat=names.index(player) + 1,
                          key=key, action_key=v['legal_actions'][i]['key'], index=i,
                          model=games.token(v, pref), selected=games.token(v, i),
                          different=i != pref, detail=info, ms=dt)
            stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + '\n')
            times.append(dt)
            state = bridge.send(dict(command='act', revision=state['revision'], index=i))
    results = {owners[p['entity']]: p['result'] for p in state['players']}
    if len(results) != 2 or sum(POINTS[x] for x in results.values()) != 1 or not times:
        raise RuntimeError('Inconsistent terminal state')
    result = results[focal]
    receipt = dict(seed=seed, seat=seat, arm=arm, participants=names, focal=focal,
                   root_key=root_key, turn=state['turn'], n=len(times), result=result,
                   score=POINTS[result], results=results, counts=dict(counts),
                   changed=counts[focal + '.changed'], rank_panels=counts['rank_panels'],
                   rank_changed=counts['rank_changed'], rank_accepted=counts['rank_accepted'],
                   sec=round(time.perf_counter() - started, 3), max_ms=max(times),
                   trace_sha256=_trace_hash(base))
    games.write(base.with_suffix('.json'), receipt)
    print(base.name, result, receipt['turn'], receipt['sec'], receipt['rank_changed'], flush=True)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('shard', type=int)
    parser.add_argument('nshards', type=int)
    args = parser.parse_args()
    if not 0 <= args.shard < args.nshards:
        parser.error('Expected 0 <= shard < nshards')
    lock()
    protocol = games.read(ROOT / 'protocol.json')
    schedule = [(seed, arms) for group, arms in ARMS.items() for seed in protocol[group + '_seeds']]
    if (any(type(seed) is not int for seed, _ in schedule)
            or len({seed for seed, _ in schedule}) != len(schedule)):
        raise ValueError('Expected distinct integer arena seeds')
    OUT.mkdir(parents=True, exist_ok=True)
    pending = []
    for seed, arms in schedule[args.shard::args.nshards]:
        for seat in (1, 2):
            for arm in arms:
                entry = (seed, seat, arm)
                if _base(*entry).with_suffix('.json').is_file():
                    _verified(*entry)
                else:
                    pending.append(entry)
    if not pending:
        return
    models, _, backend = games.load_pilot()
    from rank_fit import load_scorer
    scorer = load_scorer()
    if not callable(scorer):
        raise TypeError('Missing learned scorer')
    games.sim.DLL = games.BIN
    failures = 0
    with games.sim.quiet_bridge(backend.DOTNET) as bridge:
        catalog, _ = games.rules(bridge)
        for seed, seat, arm in pending:
            base = _base(seed, seat, arm)
            try:
                play(bridge, models, catalog, scorer, seed, seat, arm)
            except Exception as exc:
                failures += 1
                games.write(base.with_suffix('.fault'), dict(seed=seed, seat=seat, arm=arm,
                            error=repr(exc)[:400], traceback=traceback.format_exc(limit=6)))
                print(base.name, 'FAILED', type(exc).__name__, flush=True)
    if failures:
        raise SystemExit(f'{failures} arena games failed. Rerun shard after checking .fault files.')


if __name__ == '__main__':
    main()
