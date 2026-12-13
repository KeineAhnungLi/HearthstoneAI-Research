"""CPU experiment on public consequences and next-turn auxiliary supervision."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
from hashlib import sha256
import json
from pathlib import Path
import random
from time import perf_counter

import torch
from torch import nn
from torch.nn import functional as F

from deck_policy import DeckPolicy, PolicyRunner, build_vocab, collate, encode
from play_burn_mage import play
from train_deck_policy import digest, write_json


ROOT = Path(__file__).resolve().parent / 'local'
OUT = ROOT / 'dh-tempo-1125'
PACK = ROOT / 'family-baselines-1124/demonhunter.json.gz'
BRIDGE = ROOT / 'burn-mage-review-1125/bridge/Bridge.dll'
OPPONENTS = {
    'blood': ROOT / 'blood-dk-dev-1124/neural/random/1125/deathknight-55d4ff1e9e4f/best.pt',
    'mirror': ROOT / 'family-baselines-1124/random/1125/demonhunter-33b9e1385a35/best.pt',
}
SEEDS = {'blood': list(range(112527101, 112527109)), 'mirror': list(range(112527109, 112527117))}
TOOLS = dict(lethal=True, opponent_lethal=True, turn_safety=True, opponent_turn_safety=True,
             lethal_fixed_nodes=32, guard_fixed_nodes=32, guard_max_probes=16)
FIELDS = ('mana_paid', 'mana_left', 'hand_consumed', 'attack_available',
          'damage_to_target', 'damage_to_attacker', 'target_dead', 'attacker_dead',
          'own_ready_attack', 'enemy_visible_attack', 'own_dormant', 'enemy_dormant',
          'own_slots', 'enemy_slots', 'sigil_in_turns', 'sigil_count', 'sigil_attack', 'sigil_health',
          'own_active', 'enemy_active')
TARGETS = ('own_active', 'enemy_active', 'own_health', 'own_armor', 'enemy_health', 'enemy_armor', 'hand_count')
SCALES = (7, 7, 15, 10, 15, 10, 10)


def view(context):
    cards = {c['ref']: c for c in context['entities']}
    players = {p['side']: p for p in context['players']}
    return cards, players, {side: [cards[ref] for ref in p['field']] for side, p in players.items()}


def public_features(inp):
    ctx = inp['context']
    cards, players, boards = view(ctx)
    own = players['self']
    power = cards.get(own.get('power'), {})
    stats = {}
    for side, board in boards.items():
        minions = [c for c in board if c.get('type') == 'MINION']
        complete = all(c.get('identityKnown') and c.get('type') not in (None, 'UNKNOWN') for c in board)
        active = [c for c in minions if not c.get('dormant')]
        maybe_ready = [c for c in active if not c.get('frozen')]
        if side == 'self':
            maybe_ready = [c for c in maybe_ready if not c.get('exhausted')]
        atk = sum(c.get('atk') or 0 for c in maybe_ready) if complete and all(
            isinstance(c.get('atk'), int) for c in maybe_ready) else None
        stats[side] = (atk, len(minions)-len(active) if complete else None,
                       7-len(board) if complete else None, len(active) if complete else None)
    a, b = stats['self'], stats['opponent']
    # Both input sources include the public play for this delayed spell.
    # Absence of the event in the bounded history leaves its timer unknown.
    sigil = any(h.get('side') == 'self' and h.get('kind') == 'play'
                and h.get('card') == 'CATA_528' and h.get('turn') == ctx['turn']
                for h in ctx.get('history', ()))
    common = [a[0], b[0], a[1], b[1], a[2], b[2],
              *([1, 1, 3, 3] if sigil else [None]*4), a[3], b[3]]
    output = []
    for action in inp['legal_actions']:
        kind = action['kind']
        source = cards.get(action.get('source'), {})
        target = cards.get(action.get('target'), {})
        if kind == 'hero_power' and not source:
            source = power
        cost = source.get('cost') if kind in ('play', 'hero_power') else 0 if kind in ('attack', 'end_turn') else None
        remaining = own.get('mana') - cost if isinstance(own.get('mana'), int) and isinstance(cost, int) else None
        consumes = 1 if kind == 'play' else 0 if kind in ('attack', 'end_turn') else None
        opens_attack = (1 if source.get('id') in ('HERO_10bp', 'HERO_10bp2') else None) if kind == 'hero_power' else None
        hit = [None]*4
        # Base combat exchange. Extra triggers, poison, lifesteal and hero
        # immunities can change the final outcome, so omit those exchanges.
        if kind == 'attack' and not (source.get('poisonous') or target.get('poisonous')
                or source.get('lifesteal') or target.get('lifesteal')):
            if source.get('zone') == 'hero' and own.get('weapon') and own['weapon'] in cards:
                weapon = cards[own['weapon']]
                if not source.get('atk'):
                    source = dict(source, atk=weapon.get('atk'))
            sa, ta = source.get('atk'), target.get('atk')
            sh, th = source.get('health'), target.get('health')
            if all(isinstance(x, int) for x in (sa, ta, sh, th)):
                damage = 0 if target.get('shield') else sa
                counter = 0 if source.get('shield') or target.get('zone') == 'hero' else ta
                if source.get('zone') == 'hero' and own.get('weapon') and cards[own['weapon']].get('id') != 'BE_771':
                    counter = None
                hit = [damage, counter, int(damage >= th + (target.get('armor') or 0)),
                       None if counter is None else int(counter >= sh + (source.get('armor') or 0))]
        output.append([cost, remaining, consumes, opens_attack, *hit, *common])
    return output


def numeric(values):
    return [0 if v is None else max(-4, min(4, v/5)) for v in values] + [v is not None for v in values]


def make_row(inp, vocab, enabled, label=0):
    row = encode(inp, vocab, label)
    row['public'] = torch.tensor([numeric(v) for v in public_features(inp)], dtype=torch.float32) if enabled else torch.zeros(
        (len(inp['legal_actions']), len(FIELDS)*2))
    return row


def batch(rows):
    result = collate(rows, 'cpu')
    values = torch.zeros((*result['mask'].shape, len(FIELDS)*2))
    for i, row in enumerate(rows):
        values[i, :len(row['public'])] = row['public']
    result['public'] = values
    return result


class TempoPolicy(DeckPolicy):
    def __init__(self, size, **config):
        super().__init__(size, **config)
        dim = config['dim']
        self.public_projection = nn.Linear(len(FIELDS)*2, dim, bias=False)
        self.scorer[0] = nn.Linear(dim*6+5, dim*2)
        self.future = nn.Linear(dim*6+5, len(TARGETS))

    def forward(self, data, *, predict=False):
        logits, actions = super().forward(data, return_action_features=True,
                                          action_extension=self.public_projection(data['public']))
        return logits, self.future(actions) if predict else None


class TempoRunner(PolicyRunner):
    def __init__(self, path):
        state = torch.load(path, map_location='cpu', weights_only=True)
        self.deck, self.vocab, self.enabled = state['deck'], state['vocab'], state['public']
        self.model = TempoPolicy(len(self.vocab), **state['config'])
        self.model.load_state_dict(state['model'])
        self.model.eval()

    @torch.inference_mode()
    def choose(self, inp):
        probabilities = self.model(batch([make_row(inp, self.vocab, self.enabled)]))[0][0].softmax(-1).tolist()
        order = sorted((i for i,v in enumerate(inp['legal_mask']) if v), key=probabilities.__getitem__, reverse=True)
        return {'action_index': order[0], 'ranking': [{'action_index': i, 'probability': probabilities[i]} for i in order]}


def outcomes(ctx):
    cards, players, boards = view(ctx)
    heroes = [cards[players[s]['hero']] for s in ('self', 'opponent')]
    active = [sum(c.get('type') == 'MINION' and not c.get('dormant') for c in boards[s])
              if all(c.get('identityKnown') for c in boards[s]) else None for s in ('self', 'opponent')]
    return [*active, *(h.get(k) for h in heroes for k in ('health', 'armor')), players['self']['handCount']]


def collect():
    with gzip.open(PACK, 'rt', encoding='utf8') as f:
        pack = json.load(f)
    group = pack['group']
    games = sorted((g for g in group['games'] if g['split'] == 'train'),
                   key=lambda g: sha256(('dh-turn-head:'+g['match_key']).encode()).hexdigest())
    assert len({g['match_key'] for g in games}) == len({g['source_sha256'] for g in games}) == 92
    parts, coverage = {}, {}
    for split, members in [('fit', games[19:]), ('development', games[:19])]:
        rows = []
        counts = Counter()
        for game in members:
            path = Path(game['samples_path'])
            raw = {r['meta']['decision_id']:r for r in map(json.loads, path.read_text('utf8').splitlines())}
            nodes = json.loads((path.parent/'decision-tree.json').read_text('utf8'))['nodes']
            future, repeated = {}, Counter()
            upcoming = []
            next_node = None
            for node in reversed(nodes):
                step = raw.get(node['id'])
                following = raw.get(next_node['id']) if next_node else None
                edges = [e for e in node['edges'] if e['selected']]
                linked = (step and following and node['status'] == next_node['status'] == 'aligned'
                          and node['player'] == next_node['player']
                          and step['meta']['observation_epoch'] == following['meta']['observation_epoch']
                          and len(edges) == 1 and edges[0].get('next_observed_decision') == next_node['id'])
                if linked and edges[0]['native_action']['kind'] == 'end_turn' and next_node['turn'] == node['turn'] + 2:
                    upcoming = outcomes(following['input']['context']) if next_node['kind'] == 'normal' else []
                elif not linked or node['turn'] != next_node['turn']:
                    upcoming = []
                if upcoming and node['turn'] <= 8 and node['kind'] == 'normal':
                    future[node['id']] = upcoming
                next_node = node
            for row in raw.values():
                inp, meta, label = row['input'], row['meta'], row['target']['action_index']
                ctx = inp['context']
                if meta.get('training_scope') != 'standard' or sum(inp['legal_mask']) < 2:
                    continue
                if ctx['phase'] == 'mulligan' and not meta.get('label_evidence', {}).get('zone_returns_verified'):
                    continue
                try:
                    encode(inp, {}, label)
                    if not inp['legal_mask'][label]:
                        continue
                except (ValueError, KeyError, IndexError):
                    continue
                inp = dict(inp, context=dict(ctx, knownDeck=game['known_deck']))
                result = future.get(meta['decision_id'])
                key = (game['match_key'], ctx['turn'])
                if result:
                    repeated[key] += 1
                vals = public_features(inp)
                for name, value in zip(FIELDS, vals[label]):
                    counts['feature:'+name] += value is not None
                for name, value in zip(TARGETS, result or []):
                    counts['target:'+name] += value is not None
                counts['mulligans'] += ctx['phase'] == 'mulligan'
                counts['rows'] += 1
                rows.append(dict(inp=inp, label=label, result=result, key=key, id=meta['decision_id']))
            for row in reversed(rows):
                if row['key'][0] != game['match_key']:
                    break
                row['weight'] = 1 / repeated[row['key']] if row['result'] else 0
            counts['target_games'] += bool(repeated)
            counts['target_turns'] += len(repeated)
        parts[split], coverage[split] = rows, dict(counts)
    return group, games, parts, coverage


def encode_rows(rows, vocab, enabled):
    result = []
    for row in rows:
        item = make_row(row['inp'], vocab, enabled, row['label'])
        before = outcomes(row['inp']['context'])
        after = row['result'] or [None]*len(TARGETS)
        delta = [(y-x)/s if x is not None and y is not None else 0 for x,y,s in zip(before,after,SCALES)]
        item.update(delta=delta, target_mask=[x is not None and y is not None for x,y in zip(before,after)],
                    weight=row['weight'])
        result.append(item)
    return result


def decisions_by_type(metrics, raw, predicted, loss):
    ctx = raw['inp']['context']
    eligible = ctx['phase'] == 'action' and ctx['turn'] <= 8
    moves = raw['inp']['legal_actions']
    actual = moves[raw['label']]
    groups = ['all', ctx['phase']]
    if eligible:
        groups += ['early', 'early:'+actual['kind']]
    if ctx['phase'] == 'mulligan':
        hand = {e['ref']:e['id'] for e in ctx['entities'] if e.get('owner') == 'self' and e['zone'] == 'hand'}
        offers = set(s for move in moves for s in move.get('selected', []))
        for ref in offers:
            name = hand[ref]
            if name in ('JAIL_719', 'CATA_528', 'BE_566'):
                slot = metrics.setdefault('keep:'+name, Counter())
                slot.update(offered=1, human=int(ref not in actual['selected']),
                            policy=int(ref not in moves[predicted]['selected']))
        own = next(p for p in ctx['players'] if p['side'] == 'self')
        groups.append('mulligan:second' if len(offers) == 4 or own['handCount'] >= 5 else 'mulligan:first')
    for name in groups:
        slot = metrics.setdefault(name, Counter())
        slot.update(n=1, correct=int(predicted == raw['label']), nll_sum=loss,
                    same_card_other_target=int(predicted != raw['label'] and actual['kind']=='play'
                    and actual['source']==moves[predicted]['source'] and actual['target']!=moves[predicted]['target']))


@torch.inference_mode()
def evaluate(model, encoded, raw, aux):
    model.eval()
    metrics, matches, prediction = {}, {}, {k:Counter() for k in TARGETS}
    for offset in range(0,len(encoded),48):
        rows = encoded[offset:offset+48]
        b = batch(rows)
        logits, future = model(b, predict=aux)
        losses = F.cross_entropy(logits,b['labels'],reduction='none').tolist()
        for j,(guess, loss) in enumerate(zip(logits.argmax(-1).tolist(), losses)):
            row, source = rows[j], raw[offset+j]
            decisions_by_type(metrics, source, guess, loss)
            decisions_by_type(matches.setdefault(source['key'][0],{}), source, guess, loss)
            if future is not None:
                value = future[j,row['label']].tolist()
                for i, key in enumerate(TARGETS):
                    if row['target_mask'][i]:
                        prediction[key].update(n=1, mae_sum=abs(value[i]-row['delta'][i])*SCALES[i],
                                               unchanged_mae_sum=abs(row['delta'][i])*SCALES[i])
    return dict(actions=metrics, matches=matches, next_turn=prediction)


def fit():
    group, games, parts, coverage = collect()
    vocab = build_vocab(r['inp'] for r in parts['fit'])
    config = dict(dim=64, layers=2, heads=4, dropout=0.15)
    seed, epochs = 112527, 12
    arms = 'ABC' if coverage['fit'].get('target_turns',0) else 'AB'
    deck = {k:v for k,v in group.items() if k!='games'}
    protocol = dict(pack=digest(PACK), bridge=digest(BRIDGE), tools=TOOLS, seeds=SEEDS, arms=arms,
                    training_seed=seed, epochs=epochs, config=config, batch_size=48, lr=.0004,
                    auxiliary_coefficient=.25, opponents={k:digest(p) for k,p in OPPONENTS.items()},
                    splits={k:[g['match_key'] for g in v] for k,v in [('fit',games[19:]),('development',games[:19])]})
    write_json(OUT/'protocol.json',protocol)
    write_json(OUT/'coverage.json',coverage)
    torch.manual_seed(seed)
    initial = TempoPolicy(len(vocab), **config).state_dict()
    mull = [i for i,r in enumerate(parts['fit']) if r['inp']['context']['phase']=='mulligan']
    other = [i for i in range(len(parts['fit'])) if i not in set(mull)]
    for arm in arms:
        begin = perf_counter()
        torch.manual_seed(seed)
        model = TempoPolicy(len(vocab), **config)
        model.load_state_dict(initial)
        optim = torch.optim.AdamW(model.parameters(),lr=.0004,weight_decay=.02)
        train = encode_rows(parts['fit'],vocab,arm!='A')
        dev = encode_rows(parts['development'],vocab,arm!='A')
        shuffle = random.Random(seed)
        best = None
        for epoch in range(epochs):
            indices = other + shuffle.choices(mull, k=round(len(other)/4))
            shuffle.shuffle(indices)
            model.train()
            for offset in range(0,len(indices),48):
                rows = [train[i] for i in indices[offset:offset+48]]
                b = batch(rows)
                logits, pred = model(b,predict=arm=='C')
                loss = F.cross_entropy(logits,b['labels'])
                if pred is not None:
                    mask = torch.tensor([r['target_mask'] for r in rows],dtype=torch.float32)
                    weights = torch.tensor([r['weight'] for r in rows])[:,None]*mask
                    predicted = pred[torch.arange(len(rows)),b['labels']]
                    error = F.smooth_l1_loss(predicted,torch.tensor([r['delta'] for r in rows]),reduction='none')
                    loss = loss + .25*(weights*error).sum()/weights.sum().clamp_min(1)
                optim.zero_grad()
                loss.backward()
                optim.step()
            scores = evaluate(model,dev,parts['development'],arm=='C')
            m = scores['actions']
            score = .8*m['early']['nll_sum']/m['early']['n'] + .2*m['mulligan']['nll_sum']/m['mulligan']['n']
            if best is None or score < best:
                best = score
                torch.save(dict(deck=deck,vocab=vocab,public=arm!='A',config=config,model=model.state_dict()),OUT/f'{arm}.pt')
                write_json(OUT/f'{arm}-metrics.json',dict(epoch=epoch+1, score=score, **scores))
            print(arm,epoch+1,round(score,4),flush=True)
        write_json(OUT/f'{arm}-timing.json',dict(seconds=perf_counter()-begin))


def arena(workers):
    protocol = json.loads((OUT/'protocol.json').read_text('utf8'))
    directory = OUT/'games'
    directory.mkdir(exist_ok=True)
    learners = {k:TempoRunner(OUT/f'{k}.pt') for k in protocol['arms']}
    rivals = {k:PolicyRunner(p) for k,p in OPPONENTS.items()}
    cases = [(opponent, seed, seat, arm) for opponent,seeds in SEEDS.items() for seed in seeds
             for seat in (0,1) for arm in learners]

    def run(case):
        opponent, seed, seat, arm = case
        path = directory/f'{opponent}-{seed}-seat{seat+1}-{arm}'
        if path.with_suffix('.json').exists():
            return json.loads(path.with_suffix('.json').read_text('utf8'))
        start = perf_counter()
        with path.with_suffix('.jsonl').open('w', encoding='utf8') as stream:
            game = play(learners[arm],seed,seat,750,stream,opponent_policy=rivals[opponent],
                        mirror_decks=False,compact=True,auto_rank_tools=False,bridge_dll=BRIDGE,
                        engine_timeout=90,tool_traces=True,**TOOLS)
        row = dict(arm=arm,opponent=opponent,seconds=perf_counter()-start,**game)
        write_json(path.with_suffix('.json'),row)
        return row

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for task in as_completed([pool.submit(run,c) for c in cases]):
            row = task.result()
            print(row['opponent'],row['seed'],row['model_seat'],row['arm'],row['model_result'],flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step',choices=('fit','arena'))
    parser.add_argument('--workers',type=int,default=4)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    OUT.mkdir(exist_ok=True)
    if args.step == 'fit':
        fit()
    else:
        arena(args.workers)
