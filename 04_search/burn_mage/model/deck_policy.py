"""Small visible-state Transformer policy; consumes ai_contract input only.

PyTorch supplies layers/optimization. Features and candidate scorer are project code.
No checkpoint, future transition, replay identity or outcome enters the network.
"""
import argparse
from copy import copy
import json
import math
from pathlib import Path

import torch
from torch import nn

VERSION = 1
NUM_DIM = 48
ENTITY_NUMS = ('cost', 'atk', 'health', 'maxHealth', 'damage', 'armor',
               'durability', 'attacksThisTurn', 'spellpower', 'position')
FLAGS = ('taunt', 'frozen', 'shield', 'dormant', 'elusive', 'passive', 'secret',
         'assembled', 'exhausted', 'rush', 'charge', 'windfury', 'lifesteal',
         'poisonous', 'reborn', 'silenced', 'identityKnown')
PLAYER_NUMS = ('mana', 'maxMana', 'deck', 'handCount', 'secretCount', 'corpses',
               'overloadPending', 'overloadLocked')
KINDS = ['unknown', 'play', 'attack', 'hero_power', 'end_turn', 'choose',
         'mulligan', 'prepare', 'trade', 'activate']
CONSEQUENCE_FIELDS = ('shown_cost', 'mana_paid', 'life_paid', 'corpses_paid',
                      'mana_after_payment', 'base_hit', 'base_retaliation', 'defender_lethal_on_base_hit')
CONSEQUENCE_DIM = 2 * len(CONSEQUENCE_FIELDS)


def action_consequences(inp):
    """Compute only from the same actor-visible observation used to select a move."""
    ctx = inp['context']
    entities = {card['ref']: card for card in ctx['entities']}
    own = next(p for p in ctx['players'] if p['side'] == 'self')
    rows = []
    for action in inp['legal_actions']:
        kind = action['kind']
        source = entities.get(action.get('source') or (own.get('power') if kind == 'hero_power' else None), {})
        target = entities.get(action.get('target'), {})
        cost = source.get('cost') if kind in ('play', 'hero_power') else None
        # The displayed cost alone does not encode alternate payment.
        mana_paid = life_paid = corpses_paid = 0 if kind == 'attack' else None
        mana_after = own.get('mana') if kind == 'attack' else None
        hit = retaliation = lethal = None
        if kind == 'attack' and source.get('identityKnown') and target.get('identityKnown'):
            attack = source.get('atk')
            defense = target.get('atk')
            # These describe the basic exchange, before extra triggers and prevention.
            if isinstance(attack, int) and attack > 0:
                hit = 0 if target.get('shield') else attack
            if target.get('zone') == 'hero' or source.get('shield'):
                retaliation = 0
            elif isinstance(defense, int):
                retaliation = defense
            health = target.get('health')
            if hit is not None and isinstance(health, int) and target.get('type') == 'MINION':
                lethal = int(hit >= health)
        rows.append(dict(zip(CONSEQUENCE_FIELDS, (cost, mana_paid, life_paid, corpses_paid,
                                                   mana_after, hit, retaliation, lethal))))
    return rows


def number(value):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0.0
    return math.copysign(math.log1p(abs(value)), value) / 4


def card_id(value):
    # Cosmetics are not strategic identities. Other IDs remain exact.
    if not value:
        return 'unknown'
    if value.startswith('HERO_') and len(value) >= 7:
        return value[:7] + ('_power' if value.endswith(('hp', 'bp')) else '')
    if 'COIN' in value:
        return 'COIN'
    return value


def tokens(inp):
    c = inp['context']; rows = []
    def add(cats, values=()):
        nums = [0.0] * NUM_DIM
        for i, v in enumerate(values):
            nums[i] = number(v)
        rows.append((cats, nums))
    add(['role:global', 'phase:' + c.get('phase', ''), 'active:' + c.get('activeSide', '')], [c.get('turn')])
    for p in c['players']:
        add(['role:player', 'owner:' + p['side']], [p.get(k) for k in PLAYER_NUMS])
    for entry in c.get('knownDeck') or []:
        add(['role:known_deck', 'card:' + card_id(entry.get('id')), 'owner:self'], [entry.get('count')])
    refs = {}
    for e in c['entities']:
        refs[e['ref']] = len(rows)
        cats = ['role:entity', 'card:' + card_id(e.get('id')), 'type:' + e.get('type', ''),
                'zone:' + e.get('zone', ''), 'owner:' + e.get('owner', '')]
        for effect in e.get('effects') or []:
            if isinstance(effect, dict):
                cats.append('effect:' + str(effect.get('id', 'unknown')))
                if effect.get('untilEndOfTurn'):
                    cats.append('effect:temporary')
        for recipe in e.get('assembleRecipe') or []:
            cats.append('recipe:' + str(recipe))
        for gift in e.get('darkGifts') or []:
            cats.append('gift:' + json.dumps(gift, sort_keys=True, ensure_ascii=True))
        if e.get('illusionStatus') is not None:
            cats.append('illusion:' + str(e['illusionStatus']))
        add(cats, [e.get(k) for k in ENTITY_NUMS] + [bool(e.get(k)) for k in FLAGS])
    for i, h in enumerate(c.get('history') or []):
        add(['role:history', 'card:' + card_id(h.get('card')), 'owner:' + h.get('side', ''),
             'history:' + h.get('kind', '')], [h.get('turn'), i])
    return rows, refs


def build_vocab(inputs):
    values = set()
    for inp in inputs:
        for cats, _ in tokens(inp)[0]:
            values.update(cats)
    return {'<pad>': 0, '<unknown>': 1, **{k: i + 2 for i, k in enumerate(sorted(values))}}


def encode(inp, vocab, label=0, *, consequences=False):
    rows, refs = tokens(inp)
    cats = [[vocab.get(k, 1) for k in cs] for cs, _ in rows]
    num = torch.tensor([ns for _, ns in rows], dtype=torch.float32)
    actions = inp['legal_actions']; mask = inp.get('legal_mask', [True] * len(actions))
    if not actions or len(mask) != len(actions) or not any(mask):
        raise ValueError('No valid candidate action set')
    action_refs, kinds, action_nums, selected = [], [], [], []
    for a in actions:
        def ref(r):
            if r is None:
                return -1
            if r not in refs:
                raise ValueError('Action refers to invisible entity: ' + str(r))
            return refs[r]
        action_refs.append([ref(a.get('source')), ref(a.get('target'))])
        selected.append([ref(r) for r in (a.get('selected') or [])])
        kinds.append(KINDS.index(a['kind']) if a['kind'] in KINDS else 0)
        action_nums.append([number(a.get('placement')), float(a.get('placement') is not None),
                            number(a.get('branch')), float(a.get('branch') is not None),
                            number(len(a.get('selected') or []))])
    row = dict(cats=cats, nums=num, refs=torch.tensor(action_refs), kinds=torch.tensor(kinds),
                action_nums=torch.tensor(action_nums), selected=selected, mask=torch.tensor(mask, dtype=torch.bool),
                label=label)
    if consequences:
        values = [list(item.values()) for item in action_consequences(inp)]
        row['consequences'] = torch.tensor(
            [[number(v) for v in item] + [float(v is not None) for v in item] for item in values])
    return row


def collate(rows, device):
    b = len(rows); n = max(len(r['cats']) for r in rows); a = max(len(r['kinds']) for r in rows)
    f = max(len(c) for r in rows for c in r['cats'])
    s = max(1, max(len(v) for r in rows for v in r['selected']))
    out = dict(cats=torch.zeros(b,n,f,dtype=torch.long), nums=torch.zeros(b,n,NUM_DIM),
               padding=torch.ones(b,n,dtype=torch.bool), refs=torch.full((b,a,2),-1,dtype=torch.long),
               kinds=torch.zeros(b,a,dtype=torch.long), action_nums=torch.zeros(b,a,5),
               selected=torch.full((b,a,s),-1,dtype=torch.long), mask=torch.zeros(b,a,dtype=torch.bool),
               labels=torch.tensor([r['label'] for r in rows]))
    if any('consequences' in r for r in rows):
        out['consequences'] = torch.zeros(b, a, CONSEQUENCE_DIM)
    for i, r in enumerate(rows):
        nr=len(r['cats']); ar=len(r['kinds'])
        for j, c in enumerate(r['cats']):out['cats'][i,j,:len(c)] = torch.tensor(c)
        out['nums'][i,:nr]=r['nums'];out['padding'][i,:nr]=False
        for k in ('refs','kinds','action_nums','mask'):out[k][i,:ar]=r[k]
        if 'consequences' in r:
            out['consequences'][i,:ar] = r['consequences']
        for j, v in enumerate(r['selected']):
            if v:out['selected'][i,j,:len(v)]=torch.tensor(v)
    return {k:v.to(device) for k,v in out.items()}


class DeckPolicy(nn.Module):
    def __init__(self, vocab_size, dim=128, layers=2, heads=4, dropout=0.15, consequences='off'):
        super().__init__()
        self.embedding = nn.Embedding(vocab_size, dim, padding_idx=0)
        self.numbers = nn.Linear(NUM_DIM, dim)
        self.input_norm = nn.LayerNorm(dim)
        self.encoder = nn.TransformerEncoder(nn.TransformerEncoderLayer(
            dim, heads, dim*3, dropout, batch_first=True, norm_first=True), layers,
            norm=nn.LayerNorm(dim), enable_nested_tensor=False)
        # Each cloned encoder layer starts independently.
        for layer in self.encoder.layers:
            for p in layer.parameters():
                if p.dim()>1:nn.init.xavier_uniform_(p)
        self.kind = nn.Embedding(len(KINDS), dim)
        self.scorer = nn.Sequential(nn.Linear(dim*5+5, dim*2), nn.GELU(), nn.Dropout(dropout), nn.Linear(dim*2,1))
        if consequences not in ('off', 'control', 'enabled'):
            raise ValueError(f'Unknown candidate consequence mode: {consequences}')
        self.consequences = consequences
        if consequences != 'off':
            self.consequence_score = nn.Linear(CONSEQUENCE_DIM, 1, bias=False)
            nn.init.zeros_(self.consequence_score.weight)

    def forward(self, b, *, return_context=False, return_action_features=False, return_entities=False,
                action_extension=None):
        ids=b['cats']; emb=self.embedding(ids).sum(2) / (ids!=0).sum(2).clamp_min(1).sqrt().unsqueeze(-1)
        h=self.encoder(self.input_norm(emb+self.numbers(b['nums'])), src_key_padding_mask=b['padding'])
        if return_entities:
            return h
        batch=torch.arange(h.size(0),device=h.device)[:,None]
        def gather(ref):return h[batch,ref.clamp_min(0)] * (ref>=0).unsqueeze(-1)
        source=gather(b['refs'][:,:,0]);target=gather(b['refs'][:,:,1])
        sel=b['selected']; selected=h[batch[:,:,None],sel.clamp_min(0)] * (sel>=0).unsqueeze(-1)
        selected=selected.sum(2) / (sel>=0).sum(2).clamp_min(1).sqrt().unsqueeze(-1)
        glob=h[:,0:1].expand(-1,source.size(1),-1)
        z=torch.cat([glob,source,target,selected,self.kind(b['kinds']),b['action_nums']],dim=-1)
        if action_extension is not None:
            z=torch.cat([z, action_extension],dim=-1)
        logits = self.scorer(z).squeeze(-1)
        if self.consequences != 'off':
            features = b['consequences'] if self.consequences == 'enabled' else logits.new_zeros(
                (*logits.shape, CONSEQUENCE_DIM))
            logits = logits + self.consequence_score(features).squeeze(-1)
        logits = logits.masked_fill(~b['mask'], float('-inf'))
        if return_action_features:
            return logits,z
        return (logits, h[:, 0]) if return_context else logits


class PolicyRunner:
    def __init__(self, checkpoint, device='cpu'):
        state=torch.load(checkpoint,map_location=device,weights_only=True)
        if state['schema_version']!=VERSION:raise ValueError('Unknown policy version')
        self.device=device;self.vocab=state['vocab'];self.deck=state['deck']
        self.supports_mulligan=state.get('supports_mulligan',False)
        self.model=DeckPolicy(len(self.vocab),**state['model_config']).to(device)
        self.model.load_state_dict(state['model']);self.model.eval()

    def for_deck(self, deck):
        """Bind a shared checkpoint to one actual deck without changing weights."""
        if self.deck.get('policy_scope') != 'recorded_deck_conditioned':
            raise ValueError('Only a shared policy can be bound to a different deck')
        if deck.get('class_name') not in self.deck['supported_classes'] or not deck.get('cards'):
            raise ValueError('The shared policy requires a concrete deck from a supported class')
        bound = copy(self)
        bound.deck = deck
        return bound

    def encode(self, inp):
        return encode(inp, self.vocab, consequences=self.model.consequences == 'enabled')

    @torch.inference_mode()
    def choose(self, inp):
        if inp['context'].get('phase')=='mulligan' and not self.supports_mulligan:
            raise ValueError('This old checkpoint was not trained on cleaned mulligans')
        b=collate([self.encode(inp)],self.device)
        probs=self.model(b)[0].softmax(-1).cpu().tolist()
        ranking=sorted((i for i,v in enumerate(inp.get('legal_mask',[True]*len(probs))) if v),key=lambda i:probs[i],reverse=True)
        return {'action_index':ranking[0], 'action':inp['legal_actions'][ranking[0]],
                'ranking':[{'action_index':i,'probability':probs[i]} for i in ranking],
                'deck_fingerprint':self.deck['fingerprint'], 'scope':'imitation_not_win_probability'}

    def engine_decision(self, observation):
        result=self.choose(observation['input'])
        result['handle']=observation['turn_layer']['handles'][result['action_index']]
        return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--checkpoint',required=True);p.add_argument('--input',required=True)
    p.add_argument('--device',default='cpu');p.add_argument('--output');args=p.parse_args()
    data=json.loads(Path(args.input).read_text('utf-8'));result=PolicyRunner(args.checkpoint,args.device).choose(data.get('input',data))
    text=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:Path(args.output).write_text(text,encoding='utf-8')
    else:print(text)
