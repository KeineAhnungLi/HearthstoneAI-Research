"""Plan a bounded policy turn on isolated SoloStone previews."""
from collections import Counter


# These frozen v4 permanents have no attack/hero-damage listener. Their battlecries,
# deathrattles and location activations aren't triggered by a plain face attack.
DH_PLAIN_BOARD = frozenset(('BE_014', 'BE_566', 'BE_251', 'CATA_528t', 'CORE_DRG_107',
                            'CORE_SCH_713', 'TIME_047'))
DH_PLAIN_POWERS = {'HERO_08': 'CS2_034', 'HERO_10': 'HERO_10bp', 'HERO_11': 'HERO_11bp'}


def dh_public_end_candidate(state, preferred, original_cards):
    """Offer a narrow alternative to an actual pass from the three frozen matchups.

    Displayed board damage screens out pressure. It does not certify safety.
    Selection never reads opponent hand identities, native attachments or a draw.
    """
    if state.get('eventDecision') or state.get('choice') or state['turnOwner'] != state['current']:
        return None
    own, enemy = sorted(state['players'], key=lambda p: p['entity'] != state['current'])
    if own['hero']['id'] != 'HERO_10' or own['deck'] < 1 or enemy['deck'] < 1:
        return None
    if any(c['id'] not in original_cards or c.get('effects') or c.get('darkGifts') for c in own['hand']):
        return None
    for player in (own, enemy):
        hero, power = player['hero'], player['power']
        if (player['secretCount'] or player['weapon'] or player['secondaryPower'] or
                DH_PLAIN_POWERS.get(hero['id']) != power['id']):
            return None
        # Opposing native attachment payloads are not public in ai_contract v1.
        if player is own and (power.get('effects') or any(buff['id'] != 'HERO_10bpe' for buff in hero.get('effects') or ())):
            return None
        if any(card['id'] not in DH_PLAIN_BOARD or (player is own and card.get('effects')) or card.get('darkGifts')
               for card in player['field'] if card):
            return None
    hero = own['hero']
    enemy_field = [card for card in enemy['field'] if card]
    enemy_damage = 1 + enemy['hero']['atk'] + sum(card['atk'] * (2 if card['windfury'] else 1)
                                                  for card in enemy_field)
    if hero['health'] + hero['armor'] <= enemy_damage:
        return None

    actions = state['actions']
    wanted = actions[preferred]
    if wanted['kind'] != 'end':
        return None
    faces = [i for i, action in enumerate(actions)
             if action['kind'] == 'attack' and action['target'] == enemy['hero']['entity']]
    if faces:
        attackers = {card['entity']: card['atk'] for card in (hero, *own['field']) if card}
        return max(faces, key=lambda i: attackers[actions[i]['source']]), 'face_before_end'
    if hero['exhausted'] or hero['frozen'] or hero['attacksThisTurn'] or any(c['taunt'] for c in enemy_field):
        return None
    claws = next((i for i, a in enumerate(actions) if a['kind']=='power' and a['card']=='HERO_10bp'), None)
    if claws is not None:
        return claws, 'claws_before_end'
    return None


class TurnGuard:
    def __init__(self, max_probes=24, max_depth=12, max_actions=5, *, fixed_nodes=None):
        self.max_probes = max_probes
        self.max_depth = max_depth
        self.max_actions = max_actions
        self.fixed_nodes = fixed_nodes
        self.stats = Counter()

    def _preview(self, bridge, revision, path):
        request = {'command': 'ai_guard', 'revision': revision, 'path': path}
        if self.fixed_nodes is not None:
            request['fixedNodes'] = self.fixed_nodes
        try:
            result = bridge.send(request)
        except ValueError:
            self.stats['preview_rejected'] += 1
            return {'status': 'unknown'}
        threat = result.get('threat', {})
        if self.fixed_nodes is not None and 'nodes' in threat:
            scope = threat.get('scope', {})
            if scope.get('budgetMode') != 'fixed_nodes' or scope.get('maxNodes') != self.fixed_nodes:
                raise RuntimeError('SoloStone bridge did not apply the requested public threat node budget')
            self.stats['public_threat_searches'] += 1
            self.stats['public_threat_nodes'] += threat['nodes']
        return result

    def choose(self, bridge, state, rank, *, evidence=None, prevent_early_end=False, dh_public_cards=None):
        ranking = rank(state)
        preferred = ranking[0]
        if len(state['actions']) == 1 or state['actions'][0]['kind'] == 'mulligan' or state.get('eventDecision'):
            return preferred
        if any(p['secretCount'] for p in state['players'] if p['entity'] != state['current']):
            self.stats['unresolved_enemy_secret'] += 1
            return preferred

        original = self._preview(bridge, state['revision'], [preferred])
        status = original['status']
        threat = original.get('threat', {}).get('status')
        if status == 'self_loss' or (status == 'ended' and threat == 'model_certain_lethal'):
            return self._find_replacement(bridge, state, rank, ranking, original, evidence)
        if status == 'unknown' or (status == 'ended' and threat != 'no_lethal_in_scope'):
            self.stats['unresolved_kept_preferred'] += 1
            return preferred
        if status != 'ended' or state['actions'][preferred]['kind'] != 'end':
            return preferred
        if dh_public_cards:
            result = dh_public_end_candidate(state, preferred, dh_public_cards)
            if result is not None and self._dh_short_preview(bridge, state, *result):
                alternative, reason = result
                self.stats['dh_' + reason] += 1
                if evidence is not None:
                    evidence['dh_public_end'] = dict(reason=reason, preferred=state['actions'][preferred],
                        actual=state['actions'][alternative])
                return alternative
        if prevent_early_end:
            return self._compare_early_end(bridge, state, preferred, evidence)
        return preferred

    def _dh_short_preview(self, bridge, state, index, reason):
        # Check the immediate public effect before testing the resulting pass.
        # A pending random event or incomplete preview stops the comparison.
        def preview(path):
            return bridge.send(dict(command='ai_turn_preview', revision=state['revision'], path=path))

        path = [index]
        result = preview(path)
        owner = state['current']
        def sides(snapshot):
            return sorted(snapshot['players'], key=lambda p: p['entity'] != owner)
        own, enemy = sides(state)
        if reason == 'claws_before_end' and result['status'] == 'progress':
            match = [i for i,a in enumerate(result['state']['actions']) if a['kind'] == 'attack'
                     and a['source'] == own['hero']['entity'] and a['target'] == enemy['hero']['entity']]
            if len(match) != 1:
                return False
            path.append(match[0])
            result = preview(path)
        if result['status'] == 'win':
            return True
        if result['status'] != 'progress':
            return False
        child = result['state']
        friend, foe = sides(child)
        if (child['current'] != owner or any(friend['hero'][key] < own['hero'][key] for key in ('health','armor'))
                or friend['secretCount'] != own['secretCount'] or foe['secretCount'] != enemy['secretCount']):
            return False
        field_keys = ('entity','id','atk','health','shield','taunt','frozen','dormant','lifesteal',
                      'poisonous','reborn','windfury','spellpower','durability')
        def board(player):
            return [tuple(card.get(k) for k in field_keys) if card else None for card in player['field']]
        for before, after in ((own, friend), (enemy, foe)):
            if (board(before) != board(after) or any(before[k] != after[k] for k in ('deck','handCount','corpses'))
                    or after['weapon'] is not None):
                return False
        enemy_health = enemy['hero']['health'] + enemy['hero']['armor']
        remaining_health = foe['hero']['health'] + foe['hero']['armor']
        if child.get('choice') or remaining_health >= enemy_health:
            return False
        end = next((i for i, action in enumerate(child['actions']) if action['kind'] == 'end'), None)
        if end is None:
            return False
        finish = self._preview(bridge, state['revision'], [*path, end])
        return self._verified_route(finish) and finish['status'] != 'tie'

    def _compare_early_end(self, bridge, state, end, evidence):
        if state.get('eventDecision') or state['turnOwner'] != state['current']:
            return end
        own, opponent = sorted(state['players'], key=lambda p: p['entity'] != state['current'])
        if opponent['secretCount']:
            return end
        candidates = [(i, a) for i, a in enumerate(state['actions'])
                      if (a['kind']=='activate' and a['card']=='BE_251'
                          and own['deck'] > 0 and own['handCount'] < 10)
                      or (a['kind']=='power' and a['card'] in ('HERO_08bp','CS2_034','CORE_CS2_034')
                          and a['target']==opponent['hero']['entity'])]
        if not candidates:
            return end

        def preview(path):
            return self._preview(bridge, state['revision'], path)

        self.stats['early_end_positions_checked'] += 1
        for index, action in sorted(candidates, key=lambda pair: pair[1]['kind']!='activate'):
            first = preview([index])
            finish = first
            if first['status']=='progress':
                child = first['state']
                end_after = next((i for i,a in enumerate(child['actions']) if a['kind']=='end'),None)
                if end_after is None:
                    continue
                finish = preview([index,end_after])
            if not self._verified_route(finish) or finish['status'] == 'tie':
                continue
            key = 'cosmic_springs' if action['kind']=='activate' else 'fireblast'
            self.stats['early_end_'+key] += 1
            if evidence is not None:
                evidence['early_end'] = {'kind':key,'original':[state['actions'][end]],
                                         'alternative':[action,state['actions'][end]],
                                         'preview':finish['status']}
            return index
        return end

    @staticmethod
    def _verified_route(result):
        return result['status'] in ('win', 'tie') or (
            result['status'] == 'ended' and result['threat']['status'] == 'no_lethal_in_scope')

    def _find_replacement(self, bridge, state, rank, ranking, original, evidence):
        preferred = ranking[0]
        immediate = original['status'] == 'self_loss'
        reason = 'self_loss' if immediate else 'public_next_turn_lethal'
        self.stats['self_loss_rejected' if immediate else 'opponent_lethal_rejected'] += 1
        probes = 1

        def scan(position, path, route, ceiling):
            nonlocal probes
            candidates = ranking[1:] if not path else rank(position)
            end = next((i for i in candidates if position['actions'][i]['kind'] == 'end'), None)
            candidates = candidates[:self.max_actions]
            if end is not None and end not in candidates:
                candidates.append(end)
            for order, index in enumerate(candidates):
                if probes >= ceiling:
                    break
                probes += 1
                next_path = [*path, index]
                next_route = [*route, position['actions'][index]]
                result = self._preview(bridge, state['revision'], next_path)
                if self._verified_route(result):
                    return next_route
                if result['status'] == 'progress' and len(next_path) < self.max_depth:
                    siblings = len(candidates) - order - 1
                    child_ceiling = max(probes, ceiling - siblings)
                    found = scan(result['state'], next_path, next_route, child_ceiling)
                    if found:
                        return found
            return None

        planned = scan(state, [], [], self.max_probes)
        if not planned:
            self.stats['unresolved_kept_preferred'] += 1
            return preferred

        self.stats['verified_replacement'] += 1
        if evidence is not None:
            rejected = dict(reason=reason, path=[state['actions'][preferred]])
            if not immediate:
                rejected['opponent_lethal'] = original['threat'].get('policy')
            evidence.update(rejections=[rejected], preferred=state['actions'][preferred],
                            actual=planned[0], planned=planned)
        return state['actions'].index(planned[0])
