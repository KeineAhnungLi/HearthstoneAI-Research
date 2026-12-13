"""Hidden-information invariance on r302 native games, only debug seed 12120002.

Keep the same deck multisets and shuffle seed, varying two ordered input slots.
The original mulligans and actions are replayed through the native bridge. Only
AFTER the evaluated decision do we reveal the next draw via two forced passes.
No real hidden cards or seed are passed into a scoring function.
"""
import hashlib
import json
from copy import deepcopy
from collections import Counter
from pathlib import Path

from pilot_entry import DLL, HERE, VERSION, load_pilot

SEED = 12120002
OUT = HERE / 'isolation'
VARIANTS = {
    'control': None,
    'repeat': None,
    'enemy_hand_swap': (1, 0, 2),
    'enemy_hand_replacement': (1, 0, 17),
    'own_next_draw': (0, 22, 3),
    'enemy_next_draw': (1, 1, 17),
}


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode()).hexdigest()


def take(bridge, state, kind, card=None):
    matches = [i for i, action in enumerate(state['actions']) if action['kind'] == kind
               and (card is None or action.get('card') == card)
               and (kind != 'mulligan' or not action.get('replace'))]
    if len(matches) != 1:
        raise RuntimeError('debug prefix changed: ' + kind)
    return bridge.send(dict(command='act', index=matches[0], revision=state['revision']))


def opening(bridge, baseline, swap):
    decks = deepcopy(baseline)
    if swap:
        side, i, j = swap
        cards = decks[side]['cards']
        cards[i], cards[j] = cards[j], cards[i]
        if cards[i] == cards[j] or Counter(cards) != Counter(baseline[side]['cards']):
            raise RuntimeError('invalid debug perturbation')
    state = bridge.send(dict(command='new', seed=SEED, decks=decks))
    for kind in ('mulligan', 'mulligan', 'end', 'play', 'end'):
        state = take(bridge, state, kind, 'JAIL_460' if kind == 'play' else None)
    if state['turn'] != 3 or state['current'] != state['players'][0]['entity'] or state['ruleset'] != VERSION:
        raise RuntimeError('debug root changed')
    return state


def hand(state, seat):
    return tuple((c['entity'], c['id']) for c in state['players'][seat]['hand'])


def next_draw(bridge, state, seat):
    before = dict(hand(state, seat))
    after = take(bridge, state, 'end')
    added = [(e, c) for e, c in hand(after, seat) if e not in before]
    if len(added) != 1:
        raise RuntimeError('expected one new card after end')
    return after, added[0][1]


def inspect(bridge, raw, evaluate):
    from ai_contract import EngineSession
    from tempo_search import eligible
    obs = EngineSession(bridge).observe(snapshot=raw)
    if obs['turn_layer']['context_limitations'] or not eligible(obs['input']):
        raise RuntimeError('unusable debug root')
    fresh = bridge.send({'command': 'ai_state'})
    before = digest(fresh)
    projected = digest(obs['input'])
    result = evaluate(bridge, raw)
    after = bridge.send({'command': 'ai_state'})
    if digest(after) != before or digest(raw) != before:
        raise RuntimeError('preview mutated authoritative state or caller snapshot')
    if not result['audit_key'] or not result['comparable'] or not result['second_count']:
        raise RuntimeError('no usable previews')
    # Privileged checks below never feed back into evaluate().
    visible_actions = digest(obs['input']['legal_actions'])
    enemy = hand(after, 1)
    turn4, opp_next = next_draw(bridge, after, 1)
    _, own_next = next_draw(bridge, turn4, 0)
    return dict(visible_input=projected, actions=visible_actions, preview=result['audit_key'],
                known=result['known'], first_count=result['first_count'], second_count=result['second_count'],
                complete=result['complete'], no_authority_mutation=True,
                B=result['B']['keys'], C=result['C']['keys'],
                enemy_hand=digest(enemy), enemy_slots=digest([x[0] for x in enemy]),
                enemy_hand_multiset=digest(sorted(c for _, c in enemy)),
                enemy_next=digest(opp_next), own_next=digest(own_next))


def run(bridge, decks, evaluate):
    results = {}
    expected = {'control': set(), 'repeat': set(), 'enemy_hand_swap': {'enemy_hand'},
                'enemy_hand_replacement': {'enemy_hand', 'enemy_hand_multiset'},
                'own_next_draw': {'own_next'}, 'enemy_next_draw': {'enemy_next'}}
    for label, swap in VARIANTS.items():
        state = opening(bridge, decks, swap)
        row = inspect(bridge, state, evaluate)
        base = results.get('control', row)
        differences = {key for key in row if row[key] != base[key]}
        row['differences'] = sorted(differences)
        row['pass'] = differences == expected[label]
        results[label] = row
        print(label, row['pass'], row['differences'], flush=True)
    return dict(seed=SEED, turn=3, ruleset=VERSION,
                note='Native same-deck input permutations with fixed debug prefix. Draw probes run only after scoring.',
                search_sha256=hashlib.sha256((HERE/'tempo_search.py').read_bytes()).hexdigest(),
                all_passed=all(r['pass'] for r in results.values()), results=results)


if __name__ == '__main__':
    models, play, backend = load_pilot()
    from play_burn_mage import deck_spec
    from tempo_search import evaluate
    OUT.mkdir(exist_ok=True)
    backend.ROOT = OUT
    bridge = backend.Bridge(DLL)
    try:
        report = run(bridge, [deck_spec(models[k])[0] for k in ('dh', 'blood')], evaluate)
    finally:
        bridge.close()
    path = OUT/'results.json'
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(path)
    if not report['all_passed']:
        raise SystemExit(1)
