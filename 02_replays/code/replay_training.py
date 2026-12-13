"""Local HSBox -> observer state -> legal candidates -> uniquely aligned imitation rows.

Native server options are authoritative evidence, not engine action handles.
Unknown/ambiguous rows are exported separately, never given fabricated targets.
"""
import argparse
import copy
import hashlib
import itertools
import json
from collections import Counter
from pathlib import Path
from ai_contract import VERSION, project
from mulligan_cleaning import choice_candidates, normalize_chosen, verify_replacements
from replay_rule_history import RuleHistory

ROOT = Path(__file__).resolve().parent
ZONE, CONTROLLER, TYPE, POSITION = '49', '50', '202', '263'
TYPE_NAMES = {3: 'HERO', 4: 'MINION', 5: 'SPELL', 6: 'ENCHANTMENT', 7: 'WEAPON', 10: 'HERO_POWER', 39: 'LOCATION'}
CLOCK_FORMS = ('TIME_038', 'TIME_038t1', 'TIME_038t2', 'TIME_038t3')


class Observation:
    def __init__(self, artifact, *, track_rules=True, capture_turn_starts=True):
        self.artifact = artifact; self.entities = {}; self.players = {}; self.game = 0
        self.depth = 0; self.subdepth = 0; self.history = []; self.attachment_history = {}
        self.index = -1; self.shuffles = Counter()
        self.turn_starts = []
        self.choice_offers = {}; self.completed_choices = {}
        self.initial = True
        self.epoch = 0; self.attachment_archive = []
        self.unmapped_events = set()
        self.rule_history = RuleHistory() if track_rules else None
        self.capture_turn_starts = capture_turn_starts
        self.clock_attempt = None
        self.clock_rollbacks = []
        self.pending_clock_retry = None

    def entity(self, eid):
        return self.entities.setdefault(eid, {'entity': eid, 'cardId': '', 'tags': {}, 'definitionTags': {}, 'hidden': True})

    def tag(self, eid, tag, default=0):
        e = self.entities.get(eid, {}); key = str(tag)
        return e.get('tags', {}).get(key, e.get('definitionTags', {}).get(key, default))

    def definition(self, eid):
        return self.artifact['cardDefinitions'].get(self.entities.get(eid, {}).get('cardId'), {})

    def kind(self, eid):
        return self.tag(eid, TYPE) or {'HERO': 3, 'MINION': 4, 'SPELL': 5, 'ENCHANTMENT': 6, 'WEAPON': 7, 'HERO_POWER': 10, 'LOCATION': 39}.get(self.definition(eid).get('type'), 0)

    def track_clock_attempt(self, row):
        op = row['op']
        if (op in ('send_option', 'create_game', 'reset_game')
                or (op == 'block_start' and self.depth == 0 and row['blockType'] in (1, 7, 13))
                or (op == 'tag_change' and row['entity'] == self.game and row['tag'] == 20)):
            self.pending_clock_retry = None
        if op in ('create_game', 'reset_game'):
            self.clock_attempt = None
            return
        if op == 'block_start' and self.depth == 0:
            self.clock_attempt = None
            src = row['source']
            card = self.entities.get(src, {})
            if (row['blockType'] == 7 and card.get('cardId') in CLOCK_FORMS[:-1]
                    and not card.get('hidden') and self.tag(src, ZONE) == 3
                    and self.tag(src, CONTROLLER) == self.current()):
                # Some replays omit RESET_GAME entirely. Save the actual prefix
                # before paying or summoning, while keeping the raw log immutable.
                fields = ('entities', 'rule_history', 'choice_offers', 'completed_choices',
                          'attachment_history', 'shuffles', 'turn_starts')
                stage = CLOCK_FORMS.index(card['cardId']) + 1
                self.clock_attempt = dict(source=src, stage=stage, start=row['index'], offer=None,
                    changed=False, entered_hand=False, baseline=copy.deepcopy({k:getattr(self,k) for k in fields}))
        attempt = self.clock_attempt
        if not attempt:
            return
        src = attempt['source']
        if op == 'entity_choices':
            c = row['control']
            if (c.get('source') == src and c.get('playerId') == self.tag(src, CONTROLLER)
                    and c.get('countMin') == c.get('countMax') == 1
                    and {self.entities.get(i, {}).get('cardId') for i in c['entities']} == {'TIME_000ta', 'TIME_000tb'}):
                attempt['offer'] = row['index']
        elif op == 'change_entity' and row['entity'] == src and attempt['offer']:
            attempt['changed'] = (row.get('cardId') == CLOCK_FORMS[attempt['stage']]
                and row.get('tags', {}).get('3945') == attempt['stage'] and self.tag(src, ZONE) == 6)
            if attempt['changed']:
                attempt['face_tags'] = dict(row['tags'])
                attempt['face_defaults'] = dict(row.get('definitionTags', {}))
        elif op == 'tag_change' and attempt['changed'] and row['entity'] == src:
            updates = attempt['face_defaults'] if row.get('definitionChange') else attempt['face_tags']
            updates[str(row['tag'])] = row['value']
            if row['tag'] == 49 and row['value'] == 3 and self.tag(src, ZONE) == 6:
                attempt['entered_hand'] = True

    def close_clock_attempt(self):
        attempt, self.clock_attempt = self.clock_attempt, None
        src = attempt['source']
        if not (attempt['changed'] and attempt['entered_hand'] and self.tag(src, ZONE) == 3
                and self.tag(src, POSITION) > 0 and self.entities[src]['cardId'] == CLOCK_FORMS[attempt['stage']]):
            return
        for field, value in attempt['baseline'].items():
            setattr(self, field, value)
        # Preserve the native replacement face, returned slot and effective hand
        # cost. Every other entity and rule fact comes from the pre-play snapshot.
        returned = self.entities[src]
        returned.update(cardId=CLOCK_FORMS[attempt['stage']], definitionTags=attempt['face_defaults'])
        returned['tags'].update(attempt['face_tags'])
        self.clock_rollbacks.append(dict(start=attempt['start'], offer=attempt['offer'], end=self.index,
                                         source=src, form=returned['cardId']))
        self.pending_clock_retry = src

    def apply(self, row):
        # Older public-import artifacts retain the XML flag in raw attributes but
        # incorrectly stored definitionChange=False. Repair only this explicit flag.
        if row.get('op')=='tag_change' and not row.get('definitionChange') and str(
                row.get('raw',{}).get('attributes',{}).get('defChange','')).strip().upper() in ('DEF CHANGE','TRUE','1'):
            row={**row,'definitionChange':True}
        self.index = row['index']; op = row['op']
        self.track_clock_attempt(row)
        if self.rule_history is not None:
            self.rule_history.before(self,row)
        if op in ('create_game', 'reset_game'):
            if op == 'reset_game':
                self.attachment_archive.extend(self.attachments())
                self.epoch += 1
                self.attachment_history.clear(); self.choice_offers.clear(); self.completed_choices.clear()
                self.turn_starts.clear(); self.shuffles.clear()
                self.unmapped_events.clear()
                # RESET replaces entities inside the current effect's block envelope.
                # It does not prove that the republished deck is the original deck.
                self.initial = False
            self.entities.clear(); self.players.clear(); self.game = row['game']['entity']
            for e in [row['game'], *row['players']]:
                self.entity(e['entity']).update(copy.deepcopy(e), hidden=False)
            self.players = {p['playerId']: p['entity'] for p in row['players']}
        elif op in ('full_entity', 'show_entity', 'change_entity'):
            e = self.entity(row['entity'])
            e.pop('phoenixPreviousHandQuote', None)
            # A battlefield transformation can retain the physical entity ID
            # while the native packet resets its tenure. Ascendance can roll
            # the same definition at the cost ceiling. Attack eligibility on
            # restore depends on this turn even when EXHAUSTED itself is zero.
            if (op == 'change_entity' and not e['hidden'] and row.get('cardId')
                    and (e.get('cardId') != row['cardId'] or row.get('tags', {}).get('1284') == 122963)
                    and self.kind(row['entity']) == 4
                    and self.tag(row['entity'], ZONE) == 1 and self.tag(row['entity'], 271) > 0
                    and row.get('tags', {}).get('202') == 4 and row['tags'].get('271') == 0):
                e['boardEntryTurn'] = self.tag(self.game, 20)
            if op == 'full_entity': e['tags'] = {}; e['definitionTags'] = {}; e.pop('dormantCachedTags',None)
            if op == 'change_entity': e['definitionTags'] = {}
            e.update(cardId=row['cardId'], hidden=not bool(row['cardId']))
            e['tags'].update(row.get('tags', {})); e['definitionTags'].update(row.get('definitionTags', {}))
            if op in ('full_entity', 'change_entity'):
                e.pop('observedJadeSize', None)
                e.pop('lastOldGodAbilityTurn',None)
                e.pop('observedBroxigarVanished', None)
            if row['cardId'].startswith('JAIL_504tt') and row['cardId'][10:].isdigit():
                current = row.get('tags', {})
                size = current.get('48')
                if (row['op']=='full_entity' and row['cardId']=='JAIL_504tt07'
                        and current.get('1284')==127152 and size==current.get('466')==10
                        and current.get('47')==current.get('45')==current.get('479')
                        and 10<current['47']<=30):
                    size=current['47']
                if isinstance(size, int) and 1 <= size <= 30 and size == current.get('47') == current.get('45'):
                    e.setdefault('observedJadeSize', size)
            if op == 'full_entity' and e['tags'].get(ZONE)==1:
                e['boardEntryTurn']=self.tag(self.game,20)
            if self.initial and e['tags'].get(ZONE)==2:e['initialDeckOwner']=e['tags'].get(CONTROLLER)
            if self.kind(e['entity']) == 6:
                self.attachment_history.setdefault(e['entity'], {'entity': e['entity'], 'cardId': e['cardId'], 'first_event': self.index})
                if e['cardId'] in ('BE_557e2','FIR_921e','EDR_483e','EDR_234e2') and row.get('tags',{}).get('49')==6:
                    owner=self.players.get(self.tag(e['entity'],CONTROLLER))
                    if owner is not None and self.tag(owner,20)>0:
                        e.setdefault('attachmentOwnerTurns',self.tag(owner,20))
        elif op == 'tag_change':
            e = self.entity(row['entity'])
            if row['tag'] == 49 and not row.get('definitionChange'):
                if row['value'] != 6:
                    e.pop('observedBroxigarVanished', None)
                elif (e['cardId'] == 'TIME_020' and self.tag(row['entity'], ZONE) == 2
                      and e.get('initialDeckOwner') == self.tag(row['entity'], CONTROLLER)
                      and self.depth > 0 and self.tag(self.game, 20) <= 1
                      and 0 < self.tag(self.game, 19) < 6):
                    e['observedBroxigarVanished'] = True
            if (e['cardId'] in ('BE_784','BE_013','BE_017','BE_009') and row['tag'] in (3140,3141,3142,4790)
                    and row['value']>self.tag(row['entity'],row['tag'])):
                e['lastOldGodAbilityTurn']=self.tag(self.game,20)
            if not row.get('definitionChange') and ((row['tag']==49 and row['value']==1 and self.tag(row['entity'],ZONE)!=1)
                    or (row['tag']==50 and row['value']!=self.tag(row['entity'],CONTROLLER) and self.tag(row['entity'],ZONE)==1)):
                e['boardEntryTurn']=self.tag(self.game,20)
            if (row['tag'] == 49 and row['value'] == 5 and self.tag(row['entity'], ZONE) == 1
                    and e['cardId'] == 'CATA_153e' and e['tags'].get('1284') == 127071):
                host = e['tags'].get('40')
                cached = self.entities.get(host, {}).get('dormantCachedTags', {})
                if '47' in cached and self.tag(host, 1518) and e['tags'].get('2', 0) > 0:
                    # The attack aura can leave after the sleep cache is sent.
                    cached['47'] -= e['tags']['2']
            if row['tag'] in (48,466) or row['tag']==49 and row['value']!=2:
                e.pop('phoenixPreviousHandQuote',None)
            e['definitionTags' if row.get('definitionChange') else 'tags'][str(row['tag'])] = row['value']
            if row['tag'] == 1518 and row['value'] == 0 or row['tag'] == 49 and row['value'] != 1:
                e.pop('dormantCachedTags', None)
            elif not self.tag(row['entity'], 1518):
                e.get('dormantCachedTags',{}).pop(str(row['tag']),None)
        elif op == 'cached_dormant_tag':
            self.entity(row['entity']).setdefault('dormantCachedTags',{})[str(row['tag'])]=row['value']
        elif op == 'unknown_xml_CachedTagForDormantChange':
            attributes = row.get('raw', {}).get('attributes', {})
            entity, tag, value = (attributes.get(k, '') for k in ('entity', 'tag', 'value'))
            if tag in ('45', '47') and entity.isdecimal() and value.lstrip('-').isdecimal():
                host = int(entity)
                markers = {a['cardId']: a['tags'].get('313') for a in self.entities.values()
                           if a['cardId'] in ('JAIL_850e', 'JAIL_850e2') and not a['hidden']
                           and a['tags'].get('40') == host and a['tags'].get('49') == 1}
                if markers.get('JAIL_850e') and markers.get('JAIL_850e') == markers.get('JAIL_850e2'):
                    self.entity(host).setdefault('dormantCachedTags', {})[tag] = int(value)
                    return
            self.unmapped_events.add(op)
        elif op.startswith('unknown_'):
            self.unmapped_events.add(op)
        elif op == 'hide_entity':
            eid = row['entity']
            e = self.entity(eid)
            if e['cardId']=='FIR_919' and self.tag(eid,ZONE)==3 and row['zone']==2 and not e['hidden']:
                owner=self.tag(eid,CONTROLLER)
                played=self.tag(self.players.get(owner),269)
                base=self.definition(eid).get('cost')
                quote=self.tag(eid,48)
                if (owner==self.current() and isinstance(base,int) and 0<played<base
                        and quote==self.tag(eid,466)==base-played and not any(
                            self.tag(i,40)==eid and self.tag(i,49)==1 for i in self.entities)):
                    e['phoenixPreviousHandQuote']=dict(event=row['index'],quote=quote,plays=played)
            e['hidden'] = True; e['tags'][ZONE] = row['zone']
        elif op == 'block_start': self.depth += 1; self.initial = False
        elif op == 'block_end': self.depth -= 1
        elif op == 'sub_spell_start': self.subdepth += 1
        elif op == 'sub_spell_end': self.subdepth -= 1
        elif op == 'shuffle_deck':
            self.shuffles[row['playerId']] += 1
            for eid, e in self.entities.items():
                if self.tag(eid, ZONE) == 2 and self.tag(eid, CONTROLLER) == row['playerId']:
                    e['tags'].pop(POSITION, None)
        elif op == 'entity_choices':
            c = row['control']
            self.choice_offers[(c['playerId'], c['choiceId'])] = dict(copy.deepcopy(c), offer_event=self.index)
        elif op == 'entities_chosen':
            answer = row['control']
            offered = self.choice_offers.get((answer['playerId'], answer['choiceId']))
            if (offered is not None and set(answer['entities']).issubset(offered['entities'])
                    and offered['offer_event'] not in self.completed_choices):
                self.completed_choices[offered['offer_event']] = {'source': offered.get('source'), 'player': offered['playerId'],
                    'offered': offered['entities'], 'selected': answer['entities'], 'event': self.index}
        if self.rule_history is not None:
            self.rule_history.after(self,row)
        if op == 'block_end' and self.depth == 0 and self.clock_attempt:
            self.close_clock_attempt()
        if self.capture_turn_starts and op == 'tag_change' and row['entity'] == self.game and row['tag'] == 19 and row['value'] == 6:
            view = self.view(); player = self.current()
            own = next((p for p in view['players'] if p['playerId'] == player), None)
            other = next((p for p in view['players'] if p['playerId'] != player), None)
            if own and other and own['hero'] and other['hero']:
                self.turn_starts.append({'turn': view['turn'], 'controller': own['entity'],
                    'turnsTaken': self.tag(own['entity'], 20), 'health': own['hero']['health'],
                    'maxHealth': own['hero']['maxHealth'], 'armor': own['hero']['armor'],
                    'hand': own['handCount'], 'deck': own['deck'], 'board': sum(c['type']=='MINION' for c in own['field']),
                    'opposingHealth': other['hero']['health'], 'opposingArmor': other['hero']['armor'],
                    'baseMana': own['maxMana'], 'opposingBaseMana': other['maxMana'], 'event': self.index})

    def card(self, eid):
        e = self.entities[eid]; d = self.definition(eid); t = e['tags']; dt = e['definitionTags']
        def value(tag, prop=None, default=0):
            return t.get(str(tag), dt.get(str(tag), d.get(prop) or default))
        hp = value(45, 'health'); damage = value(44)
        out = {'entity': eid, 'id': '' if e['hidden'] else e['cardId'], 'identityKnown': not e['hidden'] and bool(e['cardId']),
               'name': d.get('name') or e['cardId'], 'text': d.get('text') or '',
               'type': TYPE_NAMES.get(self.kind(eid), 'UNKNOWN'), 'cost': value(48, 'cost'),
               'atk': value(47, 'attack'), 'health': hp - damage, 'maxHealth': hp, 'damage': damage,
               'armor': value(292), 'attacksThisTurn': value(297), 'spellpower': value(291) if self.kind(eid)==5 else value(192)}
        for name, tag in {'taunt':190, 'frozen':260, 'shield':194, 'exhausted':43, 'rush':791,
                          'charge':197, 'windfury':189, 'lifesteal':685, 'poisonous':363,
                          'reborn':1085, 'silenced':188, 'secret':219, 'dormant':1518}.items():
            out[name] = bool(value(tag))
        out['megaWindfury'] = value(189) == 3 or value(1207) > 0
        out['windfury'] = out['windfury'] or out['megaWindfury']
        out['prepared']=bool(value(4727));out['preparing']=bool(value(4726))
        if value(49)==7 and value(2311):out['objectiveRemaining']=max(0,value(535)-value(534))
        if self.kind(eid) == 7: out['durability'] = value(187, 'durability') - damage
        if self.kind(eid) == 39: out['durability'] = hp - damage
        first, second = value(4572), value(4573)
        out.update(assembled=bool(first>1 or second>1), assembleRecipe=[0, first, second])
        out['effects'] = [{'id': a.get('cardId'), 'name': self.definition(i).get('name') or a.get('cardId'),
                          'text': self.definition(i).get('text') or '',
                          'untilEndOfTurn': bool(self.tag(i,338))}
                         for i,a in self.entities.items() if self.kind(i)==6 and self.tag(i,40)==eid
                         and self.tag(i,ZONE) not in (4,5) and not a.get('hidden')]
        return out

    def current(self):
        return next((p for p, eid in self.players.items() if self.tag(eid, 23) == 1), 0)

    def pending_stadium_weapon(self, entity):
        # The client declares Stadium Announcer's two weapons before the play
        # block. The Battlecry clears the precreation flag when it equips them.
        return (self.kind(entity) == 7 and self.tag(entity, 49) == 1
                and self.tag(entity, 1284) == 120503 and self.tag(entity, 4901) == 1)

    def view(self, *, verify_hero_powers=False):
        ps = []
        for pid, eid in self.players.items():
            def zone(z):
                return sorted([i for i in self.entities if self.tag(i, CONTROLLER) == pid and self.tag(i, ZONE) == z and self.kind(i) != 6], key=lambda i: (self.tag(i, POSITION), i))
            play = [entity for entity in zone(1) if not self.pending_stadium_weapon(entity)]
            def oftype(k):
                value=next((self.card(i) for i in play if self.kind(i)==k),None)
                hero=self.tag(eid,27)
                if value is None and k==3 and hero in self.entities and self.kind(hero)==3:
                    return self.card(hero)  # Dead heroes remain part of terminal state.
                return value
            hand, secrets = zone(3), zone(7)
            mana, used, locked = self.tag(eid, 26), self.tag(eid, 25), self.tag(eid, 393)
            temporary = self.tag(eid,295)
            ps.append({'entity': eid, 'playerId': pid, 'hero': oftype(3), 'power': oftype(10), 'weapon': oftype(7),
                       'mana': max(0, mana + temporary - used - locked), 'maxMana': mana, 'overloadLocked': locked,
                       'corpses': max(0,self.tag(eid,2186)-self.tag(eid,2639)),
                       'overloadPending': self.tag(eid, 296), 'handCount': len(hand), 'deck': len(zone(2)),
                       'secretCount': len(secrets), 'hand': [self.card(i) for i in hand],
                       'secrets': [self.card(i) for i in secrets],
                       'field': [self.card(i) for i in play if self.kind(i) in (4, 39)]})
            if verify_hero_powers:
                hero_powers = [i for i in play if self.kind(i)==10]
                secondary_id = next((i for i in hero_powers if self.tag(i,3919)>0 or self.tag(eid,4029)==i),None)
                primary_id = next((i for i in hero_powers if i!=secondary_id),None)
                ps[-1]['power']=self.card(primary_id) if primary_id else None
                ps[-1]['secondaryPower']=self.card(secondary_id) if secondary_id else None
        return {'turn': self.tag(self.game, 20), 'step': self.tag(self.game, 19),
                'current': self.players.get(self.current()), 'players': ps}

    def checkpoint(self):
        entities=copy.deepcopy(list(self.entities.values()))
        for e in entities:
            if e.get('observedVioletBonusState') and e['tags'].get('49') in (1,4):
                e['tags']['38000'] = 1
            previous=e.get('phoenixPreviousHandQuote')
            if (previous and e['hidden'] and e['tags'].get('49')==2 and e['tags'].get('48')==previous['quote']
                    and not any(self.tag(i,40)==e['entity'] and self.tag(i,49)==1 for i in self.entities)):
                # A hand-only adaptive quote remained in the packet cache after a shuffle.
                # Keep the original native observation and let the engine quote the next draw.
                e['tags'].pop('48')
        return {'eventIndex': self.index, 'gameEntity': self.game, 'players': self.players,
                'observationEpoch': self.epoch, 'historySinceResetOnly': self.epoch > 0,
                'entities': entities,
                'turnStarts': copy.deepcopy(self.turn_starts),
                'observedClockRollbacks': list(self.clock_rollbacks),
                'observedFutureTurnOwners': self.rule_history.future_turn_owners.copy(),
                'completedChoices': copy.deepcopy(list(self.completed_choices.values())),
                'ruleHistory': self.rule_history.checkpoint(self),
                'blockDepth': self.depth, 'subSpellDepth': self.subdepth}

    def attachments(self):
        return [dict(h, epoch=self.epoch, name=self.artifact['cardDefinitions'].get(h['cardId'], {}).get('name'),
                     attached_to=self.entities[eid]['tags'].get('40'), creator=self.entities[eid]['tags'].get('313'),
                     final_zone=self.entities[eid]['tags'].get(ZONE), tags=copy.deepcopy(self.entities[eid]['tags']))
                for eid,h in self.attachment_history.items()]

    def native_options(self, control):
        result = []; limitations = []
        pid = self.current()
        board_count = sum(self.tag(eid, CONTROLLER) == pid and self.tag(eid, ZONE) == 1 and self.kind(eid) in (4, 39) for eid in self.entities)
        for oi, opt in enumerate(control['options']):
            oi = opt.get('nativeIndex', oi)
            if opt['type'] == 2:
                result.append({'kind': 'end_turn', 'nativeOption': oi}); continue
            main = opt.get('main')
            if not main: continue
            if opt.get('subOptions'):
                limitations.append('suboptions_need_alignment')
            parts = [(None, main)] + list(enumerate(opt.get('subOptions', [])))
            for branch, part in parts:
                if part['playError'] != 0: continue
                eid = main['entity']; typ = self.kind(eid); zone = self.tag(eid, ZONE)
                kind = 'play' if zone == 3 else 'hero_power' if typ == 10 else 'attack' if typ in (3, 4) else 'activate' if typ == 39 else None
                keyword=part.get('powerKeyword') or 0
                if keyword==4354 and zone==3:kind='prepare'
                elif keyword==1720 and zone==3:kind='trade'
                elif keyword and not (keyword==218 and kind=='play' and typ==4):
                    limitations.append('power_keyword_needs_mapping');continue
                if kind is None:
                    limitations.append('unknown_option_kind'); continue
                # Attacks require a target, and locations must have refreshed before activation.
                if kind == 'attack' and not part.get('targets'):
                    continue
                if kind == 'activate' and (self.tag(eid, 43) or self.tag(eid, 2353)):
                    continue
                targets = [t['entity'] for t in part.get('targets', []) if t['playError'] == 0] if part.get('targets') else [None]
                # Public XML can omit per-target errors while still listing impossible
                # targets (including self attacks). Such packets are not proof of legality.
                if any(t.get('errorName','native') is None for t in part.get('targets',[])):
                    limitations.append('target_legality_metadata_missing')
                positions = range(board_count + 1) if kind == 'play' and typ in (4, 39) else [None]
                for target, position in itertools.product(targets, positions):
                    result.append({'kind': kind, 'source': eid, 'target': target or None,
                                   'placement': position, 'branch': branch, 'nativeOption': oi})
        return result, sorted(set(limitations))


def export(replay_id, output=None, *, artifact=None):
    if len(replay_id) != 32 or any(c not in '0123456789abcdef' for c in replay_id):
        raise ValueError('Invalid replay ID')
    if artifact is None:
        artifact = json.loads((ROOT / 'local/replays' / (replay_id + '.ssr.json')).read_text('utf-8'))
    out = Path(output) if output else ROOT / 'local/training' / replay_id
    out.mkdir(parents=True, exist_ok=True); checkpoints = out / 'checkpoints'; checkpoints.mkdir(exist_ok=True)
    obs = Observation(artifact); events = artifact['events']; nodes = []; samples = []; rejected = []
    pending = None; choices = {}

    def begin(actions, pid, kind, evidence, offers=(), issues=()):
        did = f'{replay_id}:{obs.index}:{kind}'
        owner = obs.players.get(pid)
        if owner is None: raise ValueError('Decision has no owner')
        history = [dict(h, side='self' if h['player'] == pid else 'opponent') for h in obs.history]
        inp, missing, refs = project(obs.view(), owner, actions, offers, history)
        cp_name = f'{obs.index}-{kind}.json'
        cp = obs.checkpoint(); cp['decisionPlayer'] = pid
        (checkpoints / cp_name).write_text(json.dumps(cp, ensure_ascii=False), 'utf-8')
        if obs.tag(owner,1335):issues=[*issues,'autonomous_controller_not_human']
        issues=[*issues, *('unmapped_history_event:'+kind for kind in sorted(obs.unmapped_events))]
        node = {'id': did, 'event': obs.index, 'epoch': obs.epoch, 'turn': obs.tag(obs.game, 20), 'player': pid, 'kind': kind,
                'evidence': evidence, 'checkpoint': 'checkpoints/' + cp_name,
                'candidates': actions, 'input': inp, 'issues': sorted(set([*issues, *missing])),
                'selected_index': None, 'status': 'unmatched', 'refs': refs}
        nodes.append(node)
        return node

    def finish(node, indices, label_event, reason='actual_action_not_unique'):
        if node['status'] != 'unmatched': return
        if len(indices) == 1:
            node['selected_index'] = indices[0]; node['label_event'] = label_event
            node['status'] = 'aligned' if not node['issues'] else 'limited'
        else:
            node['status'] = 'rejected'; node['issues'].append(reason)

    def play_position(start, source):
        depth = 0
        for r in events[start:]:
            if r['op'] == 'block_start': depth += 1
            if r['op'] == 'block_end':
                depth -= 1
                if depth == 0: break
            if r['op'] == 'tag_change' and r['entity'] == source and r['tag'] == 263 and r['value'] > 0:
                return r['value'] - 1
        return None

    for row in events:
        op = row['op']
        if op == 'send_option' and pending is not None:
            matches = [i for i,a in enumerate(pending['candidates'])
                       if a.get('nativeOption') == row['option']
                       and (a.get('target') or 0) == row.get('target',0)
                       and (a.get('branch') if a.get('branch') is not None else -1) == row.get('subOption',-1)
                       and (a.get('placement') is None or a['placement'] == row.get('position',0)-1)]
            finish(pending,matches,row['index'],'explicit_client_option_not_unique')
            pending['evidence']['label_method']='explicit_client_send_option'
            pending=None
        if op == 'reset_game':
            if pending is not None:finish(pending, [], row['index'], 'reset_before_observed_action')
            for node in choices.values():
                if node['status']=='unmatched':finish(node, [], row['index'], 'reset_before_observed_choice')
            pending = None; choices.clear()
        # Freeze input at the option/choice packet; future observations are used only for labels.
        if op == 'block_start' and obs.depth == 0 and row['blockType'] in (1, 7, 13):
            if pending is not None:
                if row['blockType'] == 7 and obs.pending_clock_retry == row['source']:
                    pending['issues'].append('rewind_replay_without_separate_client_input')
                pos = play_position(row['index'], row['source'])
                matches = [i for i, a in enumerate(pending['candidates']) if a.get('source') == row['source']
                           and (a.get('target') or 0) == (row.get('target') or 0)
                           and a['kind'] != 'end_turn'
                           and (a.get('placement') is None or a['placement'] == pos)
                           and (a.get('branch') is None or a['branch'] == row.get('subOption'))
                           and (row['blockType'] != 1 or a['kind'] == 'attack')
                           and (row['blockType'] != 13 or a['kind'] in ('trade','prepare'))
                           and (row['blockType'] != 7 or a['kind'] not in ('trade','prepare','attack'))]
                finish(pending, matches, row['index']); pending = None
            src = row['source']; card = obs.entities.get(src, {}).get('cardId', '')
            # Secret identities and all hidden source identities stay out of public action history.
            public_card = card if obs.tag(src, ZONE) == 1 or not obs.tag(src, 219) and not obs.entities.get(src, {}).get('hidden', True) else None
            obs.history.append({'kind': 'attack' if row['blockType'] == 1 else 'play', 'card': public_card,
                                'turn': obs.tag(obs.game, 20), 'player': obs.tag(src, CONTROLLER)})
        if pending is not None and op == 'tag_change' and row['entity'] == obs.game and row['tag'] == 19 and row['value'] == 12:
            finish(pending, [i for i, a in enumerate(pending['candidates']) if a['kind'] == 'end_turn'], row['index'])
            pending['evidence']['label_method'] = 'observed_end_step_not_explicit_client_click'
            pending = None
        obs.apply(row)
        if op == 'all_options':
            if pending is not None:
                finish(pending, [], row['index'], 'options_replaced_without_unambiguous_action')
            actions, issues = obs.native_options(row['control'])
            recorder = artifact['source'].get('decisionPlayerId')
            if recorder is not None and obs.current() != recorder:
                pending = None
                continue
            pending = begin(actions, obs.current(), 'normal', {'kind': 'server_all_options', 'options_id': row['control']['optionsId']}, issues=issues)
        elif op == 'entity_choices':
            c = row['control']; ids = [i for i in c['entities'] if i not in c.get('unchoosable', [])]
            recorder = artifact['source'].get('decisionPlayerId')
            if recorder is not None and c['playerId'] != recorder: continue
            lo, hi = c.get('countMin') or 0, c.get('countMax') or 0
            problems = list(c.get('issues', []))
            extra = dict(c.get('verifiedChoiceEvidence', {}))
            if c['choiceType'] == 1:
                try:ids, actions, extra = choice_candidates(c, obs)
                except ValueError as exc:actions=[];problems.append(str(exc))
            elif len(ids) > 10:
                # Avoid explosive subset enumeration; keep full evidence in the original artifact.
                problems.append('choice_subset_cap'); actions = []
            else:
                subsets = [list(x) for n in range(lo, min(hi, len(ids)) + 1) for x in itertools.combinations(ids, n)]
                actions = [{'kind': 'choose', 'selected': subset, 'nativeSelected': subset} for subset in subsets]
            choices[c['playerId'], c['choiceId']] = begin(actions, c['playerId'], 'choice', {'kind': 'entity_choices', 'choice_id': c['choiceId'], 'choice_type': c['choiceType'], 'source': c.get('source'), **extra},
                                           [obs.card(i) for i in ids if i in obs.entities], problems)
        elif op == 'entities_chosen':
            c = row['control']
            node = choices.pop((c['playerId'], c['choiceId']), None)
            if node is not None:
                chosen=set(c['entities'])
                if c['choiceType']==1 and node['candidates']:
                    try:chosen=normalize_chosen(chosen,node['evidence'])
                    except ValueError as exc:node['issues'].append(str(exc))
                    replaced=set(node['evidence']['eligible_entities'])-chosen
                    proof=verify_replacements(events,row['index'],obs.players[node['player']],set(node['evidence']['eligible_entities']),replaced)
                    node['evidence'].update(proof)
                    if not proof['zone_returns_verified']:node['issues'].append('mulligan_zone_return_mismatch')
                finish(node, [i for i, a in enumerate(node['candidates']) if set(a.get('nativeSelected',a['selected'])) == chosen], row['index'])
    for node in nodes:
        if node['status'] == 'unmatched': finish(node, [], obs.index, 'no_observed_choice')
        metadata = {'replay_id': replay_id, 'source_sha256': artifact['source']['sha256'],
                    'client_version': artifact['source']['clientVersion'], 'decision_id': node['id'],
                    'player': node['player'], 'turn': node['turn'], 'observation_epoch': node['epoch'], 'context_cutoff_event': node['event'],
                    'decision_kind': node['kind'], 'candidate_source': node['evidence']['kind'],
                    'label_evidence': node['evidence'], 'checkpoint': node['checkpoint']}
        if node['status'] == 'aligned':
            start=node['label_event'];end=start
            if events[start]['op']=='block_start':
                depth=0
                for r in events[start:]:
                    if r['op']=='block_start':depth+=1
                    elif r['op']=='block_end':
                        depth-=1
                        if depth==0:end=r['index'];break
            trace=[{'event':r['index'],'entity':r['entity'],'tag':r['tag'],
                    'tag_name':r['raw'].get('tagName'),'value':r['value']}
                   for r in events[start:end+1] if r['op']=='tag_change' and r['tag'] in (25,26,40,43,44,45,47,48,49,50,263,292)]
            samples.append({'schema_version': VERSION, 'meta': metadata, 'input': node['input'],
                            'target': {'action_index': node['selected_index']},
                            'transition': {'label_event': start, 'resolution_end_event': end,
                                           'scope':'recorded_root_block' if end>start else 'selection_or_end_step_only',
                                           'observed_changes':trace}})
        else:
            rejected.append({'meta': metadata, 'status': node['status'], 'issues': node['issues'],
                             'aligned_action_index': node['selected_index']})
    def jsonl(name, rows):
        (out / name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), 'utf-8')
    jsonl('samples.jsonl', samples); jsonl('rejected.jsonl', rejected)
    # Only the observed action has a successor. Alternatives are unexpanded, not imaginary game outcomes.
    tree = []
    for i, n in enumerate(nodes):
        tree.append({k: n[k] for k in ('id', 'event', 'epoch', 'turn', 'player', 'kind', 'status', 'issues', 'evidence', 'checkpoint')} | {
            'edges': [{'action': a, 'native_action':n['candidates'][j], 'selected': j == n['selected_index'],
                       'next_observed_decision': nodes[i+1]['id'] if j == n['selected_index'] and i+1 < len(nodes) and nodes[i+1]['epoch']==n['epoch'] else None,
                       'branch_state': 'observed' if j == n['selected_index'] else 'unexpanded'} for j, a in enumerate(n['input']['legal_actions'])]})
    (out / 'decision-tree.json').write_text(json.dumps({'schema_version': VERSION, 'nodes': tree}, ensure_ascii=False, indent=2), 'utf-8')
    lines=['# 录像决策树（自动生成）','',
           '每个节点列出当时的候选操作及实际选择；未选择分支尚未模拟，不声称知道其后果。',
           '操作名、目标与落位来自结构化输入；不生成对玩家动机的猜测。','']
    for n in nodes:
        entities={e['ref']:e for e in n['input']['context']['entities']}
        def name(ref):return (entities.get(ref,{}).get('name') or ref or '—')
        lines += [f"## 回合 {n['turn']} · 玩家 {n['player']} · 事件 {n['event']}",'',
                  f"状态：{n['status']}；依据：{n['evidence']['kind']}。",
                  '限制：'+('；'.join(n['issues']) or '本导出层没有发现歧义，未等同于全引擎复算验证。'),'',
                  '| 候选 | 操作 | 来源 | 目标／选择 | 落位 | 实际选择 |','|---:|---|---|---|---|---|']
        for i,a in enumerate(n['input']['legal_actions']):
            selected=', '.join(name(r) for r in a.get('selected',[])) or name(a.get('target'))
            source=name(a.get('source'));position=a.get('placement')
            lines.append(f"| {i} | {a['kind']} | {source.replace('|','/')} | {selected.replace('|','/')} | {position if position is not None else '—'} | {'是' if i==n['selected_index'] else ''} |")
        lines.append('')
    (out/'decision-tree.md').write_text('\n'.join(lines),'utf-8')
    attachments = obs.attachment_archive + obs.attachments()
    jsonl('attachments.jsonl', attachments)
    report = {'schema_version': VERSION, 'replay_id': replay_id, 'source_sha256': artifact['source']['sha256'],
              'decisions': len(nodes), 'training_samples': len(samples), 'limited_or_rejected': len(rejected),
              'observation_epochs': obs.epoch + 1,
              'sample_kinds': dict(Counter(s['meta']['decision_kind'] for s in samples)),
              'issues': dict(Counter(issue for r in rejected for issue in r['issues'])),
              'issue_categories':dict(Counter(issue.split(':')[0] for r in rejected for issue in set(r['issues']))),
              'attachment_entities': len(attachments), 'attachment_card_ids': len({a['cardId'] for a in attachments}),
              'engine_resimulation_verified': False, 'opponent_private_context_inferred': False,
              'limits': ['Native candidate legality is recorded evidence, not engine resimulation proof.',
                         'Observed end-turn step includes timeout/automatic endings; no intent claim.',
                         'Context v1 conservatively hides all opponent hand/secrets and omits known-deck memory.',
                         'History is public action summaries, not a complete perceptual event history.',
                         'Unselected decision-tree branches are not simulated.']}
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), 'utf-8')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('replay_id'); p.add_argument('--output', type=Path)
    args = p.parse_args(); print(json.dumps(export(args.replay_id, args.output), ensure_ascii=False, indent=2))
