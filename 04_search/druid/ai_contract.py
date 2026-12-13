"""Versioned, actor-relative policy input. No raw engine/replay dictionaries escape."""
import copy
import hashlib
import json

VERSION = 1
CARD_FIELDS = ('id', 'name', 'text', 'cost', 'type', 'atk', 'health', 'maxHealth',
               'damage', 'armor', 'durability', 'taunt', 'frozen', 'shield', 'dormant',
               'elusive', 'passive', 'secret', 'assembled', 'assembleRecipe', 'darkGifts',
               'illusionStatus', 'prepared', 'preparing', 'objectiveRemaining', 'exhausted', 'attacksThisTurn', 'rush', 'charge',
               'windfury', 'megaWindfury', 'lifesteal', 'poisonous', 'reborn', 'silenced', 'spellpower', 'effects')
ACTION_FIELDS = ('kind', 'source', 'target', 'placement', 'branch', 'selected')


def action_key(action):
    semantic = {k: action.get(k) for k in ACTION_FIELDS}
    return hashlib.sha256(json.dumps(semantic, sort_keys=True, separators=(',', ':')).encode()).hexdigest()[:24]


def project(raw, player, actions, offers=(), history=()):
    """Allowlist rather than redact after serialization. IDs are sample-local references.

    Opponent hand/secrets expose counts only. Public-memory refinements are separate;
    this deliberately conservative v1 never projects internal attachment tags.
    """
    players = raw['players']
    if player not in [p['entity'] for p in players]:
        raise ValueError('Unknown decision player')
    refs = {}; cards = []; missing = []

    def card(c, zone, owner, slot=None):
        if c is None:
            return None
        eid = c['entity']
        if eid not in refs:
            refs[eid] = 'e' + str(len(refs))
            known = bool(c.get('id')) and c.get('identityKnown', True)
            out = {k: copy.deepcopy(c[k]) for k in CARD_FIELDS if k in c} if known else {'id': None, 'type': 'UNKNOWN'}
            if owner != 'self':
                out.pop('illusionStatus', None)
                # Full engine attachment lists include private payload actors. Until a
                # native-equivalent visibility map exists, omit opponent effect details.
                out.pop('effects', None)
            out.update(ref=refs[eid], zone=zone, owner=owner, position=slot, identityKnown=known)
            cards.append(out)
            if not known:
                missing.append(f'unknown_visible_entity:{zone}:{refs[eid]}')
        return refs[eid]

    sides = []
    for p in sorted(players, key=lambda p: p['entity'] != player):
        own = p['entity'] == player; owner = 'self' if own else 'opponent'
        side = {k: copy.deepcopy(p[k]) for k in ('mana', 'maxMana', 'deck', 'handCount',
                'secretCount', 'corpses', 'overloadPending', 'overloadLocked') if k in p}
        side['side'] = owner
        for k in ('hero', 'power', 'secondaryPower', 'weapon'):
            side[k] = card(p.get(k), k, owner)
        side['field'] = [card(c, 'field', owner, i) for i, c in enumerate(p.get('field', [])) if c]
        if own:
            side['hand'] = [card(c, 'hand', owner, i) for i, c in enumerate(p.get('hand', []))]
            side['secrets'] = [card(c, 'secret', owner, i) for i, c in enumerate(p.get('secrets', []))]
        sides.append(side)
    offer_refs = [card(c, 'offer', 'self', i) for i, c in enumerate(offers)]
    result_actions = []
    for a in actions:
        out = {k: copy.deepcopy(a.get(k)) for k in ACTION_FIELDS}
        for key in ('source', 'target'):
            value = a.get(key)
            if value:
                if value not in refs:
                    missing.append('action_reference_not_visible:' + key)
                out[key] = refs.get(value)
            else:
                out[key] = None
        out['selected'] = [refs.get(i) for i in (a.get('selected') or [])]
        if any(i is None for i in out['selected']):
            missing.append('choice_reference_not_visible')
        out['key'] = action_key(out)
        result_actions.append(out)
    # History is supplied only as explicitly public action summaries, never raw tag events.
    public_history = [{k: copy.deepcopy(h[k]) for k in ('kind', 'card', 'turn', 'side') if k in h} for h in list(history)[-30:]]
    phase = 'mulligan' if actions and actions[0]['kind']=='mulligan' else 'choice' if actions and actions[0]['kind']=='choose' else 'action'
    context = {'turn': raw.get('turn'), 'phase': phase,
               'activeSide': 'self' if raw.get('turnOwner',raw.get('current')) == player else 'opponent',
               'players': sides, 'entities': cards, 'offers': offer_refs,
               'history': public_history}
    if raw.get('ruleset'):
        context['ruleset'] = raw['ruleset']
    return {'context': context, 'legal_actions': result_actions, 'legal_mask': [True] * len(result_actions)}, sorted(set(missing)), refs


def canonical_engine_action(a):
    kinds = {'power': 'hero_power', 'end': 'end_turn', 'choice': 'choose'}
    return {'kind': kinds.get(a['kind'], a['kind']), 'source': a.get('source'), 'target': a.get('target'),
            'placement': a.get('index') if a.get('index') is not None and a['index']>=0 else None, 'branch': a.get('choose'),
            'selected': a.get('replace', [a['option']] if a.get('option') is not None else [])}


class EngineSession:
    """Four-layer local facade. The internal game/raw state never becomes policy input."""
    def __init__(self, bridge):
        self.bridge = bridge
        self.raw = None
        self.handles = {}

    def observe(self, player=None, *, snapshot=None):
        raw = self.bridge.send({'command': 'ai_state'}) if snapshot is None else snapshot
        self.raw = raw
        player = raw['current'] if player is None else player
        if player != raw['current']:
            raise ValueError('Only the current decision owner receives action handles')
        actions = [canonical_engine_action(a) for a in raw['actions']]
        offers = (raw.get('choice') or {}).get('cards', [])
        if actions and actions[0]['kind'] == 'mulligan':
            # Engine chooser's source is absent; selected is the replacement subset.
            for a in actions:
                a['source'] = None
        history = []
        for event in raw.get('events', []):
            if event.get('kind') not in ('play','attack','power','end'):continue
            history.append({'kind':event['kind'],'card':event.get('card') if not event.get('_secretOwner') or event['_secretOwner']==player else None,
                            'turn':event.get('turn'),'side':'self' if event.get('player')==player else 'opponent'})
        inp, missing, _ = project(raw, player, actions, offers, history)
        revision = raw['revision']
        self.handles = {f'{revision}:{i}': i for i in range(len(actions))}
        return {'schema_version': VERSION, 'input': inp,
                'turn_layer': {'revision': revision, 'decision_owner': player,
                               'handles': list(self.handles), 'context_limitations': missing},
                'game_layer': {'authority': 'SoloStone', 'can_save': raw.get('canSave', False)}}

    def step(self, handle, *, include_delta=True):
        if handle not in self.handles or self.raw is None:
            raise ValueError('Unknown or stale action handle')
        before = self.raw
        index = self.handles[handle]
        self.handles = {}
        result = self.bridge.send({'command': 'act', 'revision': before['revision'], 'index': index})
        self.raw = result
        transition = {'action': canonical_engine_action(before['actions'][index]),
                      'before_revision': before['revision'], 'after_revision': result['revision'], 'over': result['over']}
        if not include_delta:
            return {'transition': transition, 'next': self.observe(snapshot=result)}
        delta=[]
        old={p['entity']:p for p in before['players']}
        for p in result['players']:
            prior=old[p['entity']]
            for key in ('mana','maxMana','deck','handCount','secretCount','corpses'):
                if prior.get(key)!=p.get(key):delta.append({'player':p['entity'],'field':key,'before':prior.get(key),'after':p.get(key)})
            for key in ('health','armor'):
                if (prior.get('hero') or {}).get(key)!=(p.get('hero') or {}).get(key):
                    delta.append({'player':p['entity'],'field':'hero.'+key,'before':(prior.get('hero') or {}).get(key),'after':(p.get('hero') or {}).get(key)})
        def entities(raw):
            found={}
            for p in raw['players']:
                for zone in ('hero','power','secondaryPower','weapon','hand','field','secrets'):
                    value=p.get(zone)
                    for card in value if isinstance(value,list) else [value]:
                        if card:found[card['entity']]=dict(card,zone=zone,controller=p['entity'])
            return found
        previous,current=entities(before),entities(result)
        fields=('id','zone','controller','cost','atk','health','maxHealth','armor','durability',
                'taunt','shield','frozen','exhausted','attacksThisTurn','effects')
        for eid in sorted(previous.keys()|current.keys()):
            left,right=previous.get(eid,{}),current.get(eid,{})
            for field in fields:
                if left.get(field)!=right.get(field):
                    delta.append({'entity':eid,'field':field,'before':left.get(field),'after':right.get(field)})
        return {'transition': dict(transition, state_delta=delta),
                'next': self.observe()}
