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


