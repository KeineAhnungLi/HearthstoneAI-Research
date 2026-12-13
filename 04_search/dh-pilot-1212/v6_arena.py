"""Frozen 80-seed, six-seat-assignment V6 evaluation, no optimizer.

After fixed.json and adaptive.json are ready:
    python -B v6_arena.py init
    python -B v6_arena.py 0 1     # or shard number, shard count
    python -B v6_stats.py
    python -B v6_view.py
Optional: python -B v6_arena.py verify 16000000  (uncached six-game replay).
"""
import argparse
from dataclasses import asdict
import hashlib
import time
import traceback

from hybrid_proof import digest, token
from rank_data import code_id, load_pilot, lock, owner, preference, public, read, rules, sim, step, write
from v4_fair import BIN
from v4_policy import Gate, RoutePolicy
from v5_arena import ProbeMemo
from v5_fit import Conditional, HERE, KEYS, OLD, freeze, load_scorer
from v5_stats import POINTS, first_difference, read_game, require

D = HERE / 'diagnostics/rank_v6'
OUT = D / 'arena'
PROTOCOL = D / 'arena_protocol.json'
FIXED = D / 'fixed.json'
ADAPTIVE = D / 'adaptive.json'
SEEDS = list(range(16000000, 16000080))
PAIRS = [['adaptive', 'old'], ['fixed', 'old'], ['adaptive', 'fixed']]


def scorers():
    fixed, adaptive = read(FIXED), read(ADAPTIVE)
    require(not fixed['modulation'] and adaptive['modulation'], 'Incorrect V6 scorer types')
    for model in (fixed, adaptive):
        require(set(model['fixed']) == set(KEYS), 'Scorer feature version mismatch')
        for item in model.get('training_ids', []):
            # A single source game may supply multiple (seed, turn) roots.
            seed = item.get('seed') if isinstance(item, dict) else (
                item[0] if isinstance(item, list) and item else item)
            require(seed not in SEEDS, 'Arena seeds overlap fitted rows')
    for field in ('training_ids', 'training_digest', 'n_train'):
        require(fixed.get(field) == adaptive.get(field), f'Mismatched training data: {field}')
    return dict(old=load_scorer(), fixed=Conditional(fixed), adaptive=Conditional(adaptive))


def protocol(init=False):
    lock()
    files = [HERE / name for name in (
        'v6_arena.py', 'v5_arena.py', 'v5_fit.py', 'v4_policy.py', 'v4_view.py', 'v4_fair.py',
        'rank_data.py', 'rank_compare.py', 'rank_fit.py', 'rank_panel.py', 'turn_rank_features.py',
        'hybrid_policy.py', 'hybrid_selective.py', 'hybrid_proof.py', 'early_value_v2.py',
        'closing_value.py', 'pilot_entry.py')]
    meta = dict(seeds=SEEDS, pairs=PAIRS, seats=[1, 2], gate=asdict(Gate()),
                hashes=code_id(files + [BIN, FIXED, ADAPTIVE, OLD]), deck='33b9e1385a35',
                primary=['adaptive_vs_old', 'fixed_vs_old'], secondary='adaptive_vs_fixed',
                controls='Frozen PPO B, same V4 proof, gate, public Watfin and handoff logic',
                pairing='All six real games per seed. Reuse only deterministic probes on identical public prefixes.')
    if init:
        scorers()
        OUT.mkdir(parents=True, exist_ok=True)
        if not PROTOCOL.exists() and any(OUT.glob('*.json')):
            raise RuntimeError('Arena results exist without their protocol')
        freeze(PROTOCOL, meta)
    elif not PROTOCOL.is_file():
        raise RuntimeError('Run python -B v6_arena.py init once before launching shards')
    require(read(PROTOCOL) == meta, 'Frozen arena inputs changed')
    return meta


def play(b, ds, models, catalog, scores, seed, left, right, seat):
    order = [left, right] if seat == 1 else [right, left]
    agents = {name: RoutePolicy(ds['dh'][0]['cards'], catalog, scores[name], Gate())
              for name in order}
    start = time.perf_counter()
    state = b.send(dict(command='new', seed=seed, decks=[ds['dh'][0]] * 2))
    trace = []
    prefix = hashlib.sha256(str(seed).encode())
    hits, calls = b.hits, b.calls
    while not state['over']:
        require(len(trace) < 500, 'Game did not terminate')
        actor = owner(state)
        who = order[actor]
        policy = agents[who]
        view = public(b, state)
        key = digest(view)
        prefix.update(key.encode())
        b.prefix, b.rev = prefix.digest(), state['revision']
        pref = preference(b, state, ds, models, 'dh')
        scorer = scores[who]
        if who != 'old':
            scorer.bind(view)
        i, info = policy.act(b, state, view, pref)
        if who != 'old' and 'comparison' in info and scorer.g is not None:
            info['context_weights'] = scorer.g
        require(0 <= i < len(view['legal_actions']), 'Invalid selected index')
        policy.record(view, i)
        action = view['legal_actions'][i]['key']
        prefix.update(str((i, action)).encode())
        trace.append(dict(turn=state['turn'], step=len(trace), actor_seat=actor + 1, player=who,
                          key=key, action_key=action, index=i, selected=token(view, i),
                          model=token(view, pref), detail=info))
        state = step(b, state, i)
    result = state['players'][seat-1]['result']
    require(POINTS[result] + POINTS[state['players'][2-seat]['result']] == 1,
            'Contradictory terminal results')
    return dict(seed=seed, left=left, right=right, seat=seat, order=order, root=trace[0]['key'],
                result=result, score=POINTS[result], trace=trace, n=len(trace), turn=state['turn'],
                probes=b.calls-calls, cache_hits=b.hits-hits, sec=round(time.perf_counter()-start, 3))


def game_path(seed, left, right, seat):
    return OUT / f'{seed}_{left}_{right}_{seat}.json'


def run(seeds, verify=False):
    scores = scorers()
    models, _, backend = load_pilot()
    sim.DLL = BIN
    from play_burn_mage import deck_spec
    ds = {'dh': deck_spec(models['dh'])}
    failures = []
    with sim.quiet_bridge(backend.DOTNET) as bridge:
        catalog, _ = rules(bridge)
        for seed in seeds:
            # One memo per initial seed. Never cache an actual decision or state transition.
            memo = ProbeMemo(bridge, enabled=not verify)
            root = None
            for left, right in PAIRS:
                twins = []
                for seat in (1, 2):
                    path = game_path(seed, left, right, seat)
                    try:
                        if verify or path.exists():
                            g, _ = read_game(D, seed, left, right, seat)
                            if verify:
                                replay = play(memo, ds, models, catalog, scores, seed, left, right, seat)
                                def signature(x):
                                    return x['result'], [(r['key'], r['action_key']) for r in x['trace']]
                                require(signature(g) == signature(replay), 'Uncached replay mismatch')
                                print('verified', path.name, g['n'], flush=True)
                        else:
                            g = play(memo, ds, models, catalog, scores, seed, left, right, seat)
                            require(root is None or root == g['root'], 'Opening changed')
                            write(path, g)
                            print(seed, left, right, seat, g['result'], g['sec'],
                                  g['cache_hits'], g['probes'], flush=True)
                        root = root or g['root']
                        require(root == g['root'], 'Opening changed')
                        twins.append(g)
                        if len(twins) == 2:
                            first_difference(*twins)
                    except Exception as exc:
                        failures.append(path.name)
                        traceback.print_exc(limit=6)
                        if not verify:
                            write(path.with_suffix('.fault'), dict(error=repr(exc), where=traceback.format_exc(limit=5)))
            del memo
    if failures:
        raise RuntimeError(f'Failed receipts: {failures}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', help='init, verify, or zero-based shard')
    parser.add_argument('value', type=int, nargs='?', help='verification seed or total shards')
    args = parser.parse_args()
    if args.mode == 'init':
        protocol(init=True)
        print(PROTOCOL)
        return
    if args.mode == 'verify':
        if args.value not in SEEDS:
            parser.error('Choose a protocol seed to verify')
        seeds = [args.value]
    else:
        if not (args.mode.isdecimal() and args.value and 0 <= int(args.mode) < args.value):
            parser.error('Expected 0 <= shard < nshards')
        seeds = SEEDS[int(args.mode)::args.value]
    protocol()
    if seeds:
        run(seeds, verify=args.mode == 'verify')


if __name__ == '__main__':
    main()
