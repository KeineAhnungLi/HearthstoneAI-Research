"""Train and evaluate the DH remaining-turn hand-use head on frozen replay splits."""
import argparse
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from pathlib import Path

import torch
from torch import nn

from deck_policy import collate, encode, tokens, card_id
from dh_search_pilot import LOCAL, MODEL, PolicyRunner, candidates, write

OUT = LOCAL / 'dh-turn-head-1124'
PACK = LOCAL / 'family-baselines-1124/demonhunter.json.gz'
KINDS = ('original', 'frequency', 'head')


def replay_rows(game):
    path = Path(game['samples_path'])
    rows = {row['meta']['decision_id']: row for row in map(json.loads, path.read_text('utf-8').splitlines())}
    turns = defaultdict(list)
    for node in json.loads((path.parent / 'decision-tree.json').read_text('utf-8'))['nodes']:
        turns[node['player'], node['turn']].append(node)
    for nodes in turns.values():
        edges = [[e for e in n['edges'] if e['selected']] for n in nodes]
        if not all(len(es) == 1 and n['status'] == 'aligned' and n['id'] in rows
                   for n, es in zip(nodes, edges)):
            continue
        chosen = [es[0] for es in edges]
        if chosen[-1]['native_action']['kind'] != 'end_turn' or any(
            edge.get('next_observed_decision') != later['id'] for edge, later in zip(chosen, nodes[1:])
        ) or len({rows[n['id']]['meta']['observation_epoch'] for n in nodes}) != 1:
            continue
        suffix = defaultdict(set)
        pending = []
        for node, edge in reversed(list(zip(nodes, chosen))):
            native = edge['native_action']
            if node['kind'] != 'normal':
                continue
            row = rows[node['id']]
            inp = row['input']
            ctx = inp['context']
            if ctx['activeSide'] != 'self' or ctx['phase'] != 'action':
                break
            cp = json.loads((path.parent / node['checkpoint']).read_text('utf-8'))
            cards = sorted((e for e in cp['entities'] if e['tags'].get('49') == 3
                            and e['tags'].get('50') == node['player']), key=lambda e: e['tags'].get('263', 0))
            hand = hand_cards(inp)
            if len(cards) != len(hand) or len({e['tags'].get('263') for e in cards}) != len(cards) or any(
                not e['cardId'] or not h.get('identityKnown') or card_id(e['cardId']) != card_id(h['id'])
                for e, h in zip(cards, hand)
            ):
                break
            if native['kind'] == 'play':
                source = next((e for e in cards if e['entity'] == native.get('source')), None)
                if source is None:
                    break
                suffix[source['entity']].add(card_id(source['cardId']))
            if any(e['entity'] in suffix and card_id(e['cardId']) not in suffix[e['entity']] for e in cards):
                break
            inp['context']['knownDeck'] = game['known_deck']
            pending.append(dict(input=inp, used=[h['ref'] for e, h in zip(cards, hand) if e['entity'] in suffix],
                                actual=row['target']['action_index'], decision=node['id'], replay=game['replay_id']))
        else:
            yield from reversed(pending)


def hand_cards(inp):
    return sorted((e for e in inp['context']['entities'] if e['zone'] == 'hand' and e['owner'] == 'self'),
                  key=lambda e: e['position'])


def frequency_key(inp, card):
    mana = next(p['maxMana'] for p in inp['context']['players'] if p['side'] == 'self')
    return card_id(card['id']), min(2, (max(1, mana)-1)//3)


def shortlist(state, ranking, baseline, inp, scores):
    native = candidates(state, ranking)
    cap = len(native)
    original = list(dict.fromkeys([baseline, *native, *ranking]))[:cap]
    result = {'original': original}
    legal = inp['legal_actions']
    for method, values in scores.items():
        representative = {}
        for index in ranking:
            action = legal[index]
            if action['kind'] == 'play' and action['source'] in values:
                representative.setdefault(action['source'], index)
        ordered = sorted(representative, key=lambda ref: values[ref], reverse=True)
        used = {legal[baseline].get('source')} if legal[baseline]['kind'] == 'play' else set()
        proposals = []
        for ref in ordered:
            if ref not in used:
                proposals.append(representative[ref])
        # Keep the original policy's non-card alternative if it had one.
        other = next((i for i in original if i != baseline and legal[i]['kind'] != 'play'), None)
        reserve = [other] if other is not None and cap >= 3 else []
        result[method] = list(dict.fromkeys([baseline, *proposals[:cap-1-len(reserve)], *reserve,
                                            *original, *ranking]))[:cap]
    return result


@torch.no_grad()
def representations(policy, inputs):
    batch = collate([encode(inp, policy.vocab) for inp in inputs], policy.device)
    hidden = policy.model(batch, return_entities=True)
    rows = []
    for i, inp in enumerate(inputs):
        _, refs = tokens(inp)
        hand = hand_cards(inp)
        positions = [refs[e['ref']] for e in hand]
        x = torch.cat([hidden[i, positions], hidden[i, :1].expand(len(hand), -1)], dim=1)
        rows.append((hand, x))
    return rows


class HandHead:
    def __init__(self, policy, frequency, state=None):
        self.policy = policy
        self.frequency = frequency
        self.layer = nn.Linear(2 * policy.model.embedding.embedding_dim, 1).to(policy.device)
        if state is not None:
            self.layer.load_state_dict(state)

    @torch.no_grad()
    def scores(self, inp):
        [(hand, x)] = representations(self.policy, [inp])
        preds = self.layer(x).flatten().tolist()
        return {
            'frequency': {e['ref']: (lambda s, n: (s+1)/(n+3))(*self.frequency.get(frequency_key(inp, e), (0, 0)))
                          for e in hand},
            'head': {e['ref']: p for e, p in zip(hand, preds)},
        }


def train():
    torch.manual_seed(112402)
    policy = PolicyRunner(MODEL)
    with gzip.open(PACK, 'rt', encoding='utf-8') as stream:
        games = json.load(stream)['group']['games']
    selected = sorted((g for g in games if g['split'] == 'train'),
                      key=lambda g: sha256(('dh-turn-head:' + g['match_key']).encode()).hexdigest())
    groups = {k: [] for k in ('fit', 'development')}
    split = []
    for i, g in enumerate(selected):
        group = 'development' if i < 19 else 'fit'
        rows = list(replay_rows(g))
        groups[group].extend(rows)
        split.append(dict(match=g['match_key'], replay=g['replay_id'], partition=group, rows=len(rows)))
    frequency = defaultdict(lambda: [0, 0])
    xs, ys = [], []
    fit = groups['fit']
    for offset in range(0, len(fit), 24):
        batch = fit[offset:offset+24]
        for row, (hand, x) in zip(batch, representations(policy, [r['input'] for r in batch])):
            labels = [e['ref'] in row['used'] for e in hand]
            for e, positive in zip(hand, labels):
                pair = frequency[frequency_key(row['input'], e)]
                pair[0] += positive
                pair[1] += 1
            xs.append(x)
            ys.extend(labels)
    x = torch.cat(xs)
    y = torch.tensor(ys, dtype=torch.float32)
    head = HandHead(policy, dict(frequency))
    optim = torch.optim.AdamW(head.layer.parameters(), lr=0.003)
    for _ in range(12):
        for ix in torch.randperm(len(x)).split(128):
            loss = nn.functional.binary_cross_entropy_with_logits(head.layer(x[ix]).flatten(), y[ix])
            optim.zero_grad()
            loss.backward()
            optim.step()
    OUT.mkdir(parents=True, exist_ok=True)
    torch.save(dict(frequency=head.frequency, layer=head.layer.state_dict()), OUT / 'head.pt')

    counts = {k: Counter() for k in KINDS}
    examples = {}
    for row in groups['development']:
        inp = row['input']
        actions = inp['legal_actions']
        target = row['actual']
        rank = [r['action_index'] for r in policy.choose(inp)['ranking']]
        opts = shortlist(dict(actions=actions), rank, rank[0], inp, head.scores(inp))
        expected = actions[target]
        if expected['kind'] != 'play':
            continue
        for method, indices in opts.items():
            proposed = {actions[i]['source'] for i in indices if actions[i]['kind'] == 'play'}
            playable = {a['source'] for a in actions if a['kind'] == 'play'}
            future = playable.intersection(row['used'])
            counts[method].update(dict(first_total=1, card=int(expected['source'] in proposed),
                                       exact=int(target in indices), future_total=len(future),
                                       future_hit=len(future & proposed), slots=len(indices)))
        if target in opts['head'] and target not in opts['original']:
            examples.setdefault('recovered', dict(decision=row['decision'], target=expected, options=opts))
        wrong = [actions[i] for i in opts['head'] if i not in opts['original'] and actions[i]['kind'] == 'play'
                 and actions[i]['source'] not in row['used']]
        if wrong:
            examples.setdefault('unused_nomination', dict(decision=row['decision'], target=expected, wrong=wrong))
        for example in examples.values():
            if example['decision'] == row['decision']:
                example['hand'] = {e['ref']: e['id'] for e in hand_cards(inp)}
    write(OUT / 'replay-metrics.json', dict(partitions=split, rows={k: len(v) for k,v in groups.items()},
                                           fit_slots=len(y), positive=int(y.sum()), examples=examples,
                                           metrics=counts))


def diagnose_old_roots():
    policy = PolicyRunner(MODEL)
    checkpoint = torch.load(OUT/'head.pt', weights_only=True)
    head = HandHead(policy, checkpoint['frequency'], checkpoint['layer'])
    with gzip.open(PACK, 'rt', encoding='utf-8') as stream:
        games = {g['replay_id']: g for g in json.load(stream)['group']['games'] if g['split'] == 'train'}
    old = json.loads((LOCAL/'dh-search-pilot-1124/expert-results.json').read_text('utf-8'))['roots']
    results = []
    for root in old:
        game = games[root['replay_id']]
        row = next((r for r in map(json.loads, Path(game['samples_path']).read_text('utf-8').splitlines())
                    if r['meta']['decision_id'] == root['decision_id']), None)
        if row is None:
            results.append(dict(decision=root['decision_id'], skipped='missing_observed_sample'))
            continue
        inp = row['input']
        inp['context']['knownDeck'] = game['known_deck']
        actions = inp['legal_actions']
        ranking = [r['action_index'] for r in policy.choose(inp)['ranking']]
        opts = shortlist(dict(actions=actions), ranking, ranking[0], inp, head.scores(inp))
        target = row['target']['action_index']
        results.append(dict(decision=root['decision_id'], cohort=root['cohort'], target=actions[target],
                            methods={k: dict(exact=target in options, candidates=[actions[i] for i in options])
                                     for k, options in opts.items()}))
    write(OUT/'old-root-diagnostics.json', results)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--old-roots', action='store_true')
    args = parser.parse_args()
    torch.set_num_threads(2)
    diagnose_old_roots() if args.old_roots else train()
