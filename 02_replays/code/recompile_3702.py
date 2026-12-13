"""Recompile the frozen 37.0.2 replay cohort. Verification fixtures stay separate."""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
import re
from pathlib import Path

from ai_contract import canonical_engine_action, project
from clean_burn_mage_choices import verify_choices
from lethal_replay import SupportDirectory
from backend import Bridge
from replay_amitut import witnessed_amitut_copies
from replay_cross_turn_check import fixture, timeline
from replay_engine import semantic
from replay_follow_ghosts import recorded_follow_ghosts
from replay_primordial_overseer import revealed_overseer_charge
from replay_sequence_check import compare
from replay_rule_history import opposing_resistance_auras, spellweaver_sinestra_discounts
from replay_training import Observation, ROOT, VERSION
from replay_vyranoth_cohort import configure_vyranoth_cohort


RULESET = '37.0.2-standard-v3'
LOCAL = ROOT / 'local'
FROZEN = LOCAL / 'retrain-3702-preflight/frozen-inputs.json'
DLL = LOCAL / 'balance-3702-historical-healing/bridge/Bridge.dll'


def read(path):
    return json.loads(path.read_text('utf-8-sig'))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def delayed_resolved_choice_receipts(artifact):
    """Identify receipts that arrive after the opponent's originating power closed."""
    owner = artifact['source']['decisionPlayerId']
    stack, born, definition, resolved, receipts = [], {}, {}, {}, {}
    gift_choices = {}
    recipes = {121023: 'TIME_448', 127651: 'CATA_190h'}
    events = artifact['events']
    for index_in_log, row in enumerate(events):
        op, index = row['op'], row['index']
        if op in ('create_game', 'reset_game'):
            stack.clear()
            born.clear()
            definition.clear()
            resolved.clear()
            gift_choices.clear()
        elif op == 'block_start':
            stack.append(row)
        elif op == 'block_end' and stack:
            resolved[stack.pop()['index']] = index
        elif op == 'full_entity':
            eid = row['entity']
            definition[eid] = row if row.get('cardId') else None
            if stack and stack[-1]['blockType'] == 3 and row['tags'].get('49') == 6:
                born[eid] = stack[-1]
            else:
                born.pop(eid, None)
        elif op in ('show_entity', 'change_entity') and row.get('cardId'):
            definition[row['entity']] = row
            tags = row['tags']
            if row['cardId'].startswith('EDR_100t') and tags.get('1284') == 115323:
                source, selected = tags.get('313'), tags.get('2')
                power = born.get(selected)
                if power and power['source'] == source and power in stack:
                    gift_choices[(source, power['index'])] = (selected,index)
        elif op == 'entity_choices':
            offer = row['control']
            source = offer.get('source')
            cards = offer['entities']
            powers = [born.get(eid) for eid in cards]
            if (offer['playerId'] == owner or len(cards) != 3 or not all(powers)
                    or any(power != powers[0] for power in powers)):
                continue
            power = powers[0]
            closed = resolved.get(power['index'])
            if power['source'] != source or closed is None:
                continue
            gift = gift_choices.get((source,power['index']))
            carrier = definition.get(source)
            if (gift and carrier and carrier['cardId']=='EDR_102t'
                    and gift[0] in cards and index_in_log + 1 < len(events)):
                next_packet = events[index_in_log + 1]
                chosen = next_packet.get('control', {})
                if (next_packet['op']=='entities_chosen'
                        and chosen['choiceId']==offer['choiceId'] and chosen['playerId']==offer['playerId']
                        and chosen['entities']==[gift[0]]):
                    receipts[index] = dict(source=source,power=power['index'],resolved=closed,
                                           card='EDR_102t',gift=gift[1])
                    continue
            witnessed = [definition[eid] for eid in cards if definition.get(eid)]
            if (not witnessed or any(r['index'] > closed or r['tags'].get('313') != source
                                     or r['tags'].get('1284') not in recipes for r in witnessed)):
                continue
            recipe_ids = {r['tags']['1284'] for r in witnessed}
            if len(recipe_ids) != 1:
                continue
            receipts[index] = dict(source=source, power=power['index'], resolved=closed,
                                   card=recipes[recipe_ids.pop()])
    return receipts


def delayed_tentacle_targets(events):
    """Read a late weapon target receipt whose targeted old-god effect already finished."""
    entities, executed, receipts = {}, {}, {}
    stack = []
    turn = 0
    for i, row in enumerate(events):
        op = row['op']
        if op in ('create_game', 'reset_game'):
            entities.clear()
            executed.clear()
            stack.clear()
            turn = 0
        elif op == 'tag_change' and row['entity'] == 1 and row['tag'] == 20:
            turn = row['value']
        elif op in ('full_entity', 'show_entity', 'change_entity') and row.get('cardId'):
            entities[row['entity']] = row
        elif op == 'block_start':
            stack.append(row)
            if row['blockType'] == 3:
                executed.pop(row['source'], None)
        elif op == 'block_end' and stack:
            block = stack.pop()
            spell = entities.get(block['source'], {})
            tags = spell.get('tags', {})
            weapon = tags.get('313')
            if (block['blockType'] == 3 and block.get('target') and spell.get('cardId') == 'BE_013t3'
                    and tags.get('1284') == 131262 and entities.get(weapon, {}).get('cardId') == 'BE_771'):
                executed[weapon] = (turn, tags.get('50'), block, row['index'])
        elif op == 'entity_choices' and i + 1 < len(events):
            offer = row['control']
            source = offer.get('source')
            previous = executed.get(source)
            reply = events[i + 1]
            answer = reply.get('control', {})
            if not previous or reply['op'] != 'entities_chosen':
                continue
            played_turn, player, effect, closed = previous
            target = effect['target']
            if (turn == played_turn + 1 and offer['choiceType'] in (-1, 3) and offer['playerId'] == player
                    and offer['choiceId'] == answer['choiceId'] and answer['playerId'] == player
                    and target in offer['entities'] and answer['entities'] == [target]):
                receipts[row['index']] = dict(card='BE_771', source=source, target=target,
                                             power=effect['index'], resolved=closed)
    return receipts


def terminal_dark_gift_receipt(action, packets, obs, state, choices):
    """Witness a post-lethal offer from the action that already ended the game."""
    if action.get('cardId') != 'FIR_939' or not state.get('over') or len(choices) != 1:
        return None
    choice = choices[0]
    if choice['source'] != 'EDR_102t' or 'candidate_evidence_incomplete' not in choice['reasons']:
        return None
    target = action['action'].get('target')
    victim = obs.tag(target, 50)
    if not victim or obs.kind(target) != 3 or victim == action['player']:
        return None
    loser = obs.players[victim]
    winner = obs.players[action['player']]
    damage = next((r for r in packets if r['index'] < choice['event'] and r['op'] == 'tag_change'
                   and r['entity'] == target and r['tag'] == 44 and r['value'] >= obs.card(target)['maxHealth']), None)
    if not damage:
        return None
    native_loser = next((r['index'] for r in packets if damage['index'] < r['index'] < choice['event']
                         and r['op'] == 'tag_change' and r['entity'] == loser and r['tag'] == 17
                         and r['value'] in (3, 5)), None)
    native_winner = any(r['index'] > choice['event'] and r['op'] == 'tag_change'
                        and r['entity'] == winner and r['tag'] == 17 and r['value'] in (2, 4) for r in packets)
    players = {side['entity']: side for side in state['players']}
    if (native_loser and native_winner and players[loser]['result'] == 'LOST'
            and players[winner]['result'] == 'WON'
            and players[loser]['hero']['damage'] == damage['value']):
        return dict(kind='terminal_dark_gift_receipt', lethal=damage['index'], loser=native_loser,
                    choice=choice['event'], target=target)
    return None


def witnessed_power_of_the_wild(action, events, positions):
    if action.get('cardId') not in ('EX1_160', 'CORE_EX1_160') or action['action']['kind'] != 'play':
        return None
    source = action['source']
    packets = events[bisect_right(positions, action['event']):bisect_right(positions, action['root_end'])]
    effects = set()
    for row in packets:
        tags = row.get('tags', {})
        if tags.get('313') != source or tags.get('50') != action['player']:
            continue
        if row.get('cardId') == 'EX1_160be' and tags.get('40') and tags.get('202') == 6:
            effects.add('EX1_160b')
        elif row.get('cardId') == 'EX1_160t' and tags.get('49') == 1 and tags.get('202') == 4:
            effects.add('EX1_160a')
    return effects.pop() if len(effects) == 1 else None


def observe_choices(artifact):
    verify_choices(artifact)
    obs = Observation(artifact, capture_turn_starts=False)
    owner = artifact['source']['decisionPlayerId']
    choices = []
    pending_offers = {}
    events = artifact['events']
    positions = [event['index'] for event in events]
    for event in artifact['events']:
        obs.apply(event)
        op = event['op']
        if op == 'block_start' and obs.depth == 1 and event['blockType'] in (1, 7, 13):
            source = event['source']
            card = obs.card(source) if source in obs.entities else {}
            obs.history.append(dict(kind='attack' if event['blockType'] == 1 else 'play',
                                    card=card.get('id') or None, turn=obs.tag(obs.game, 20),
                                    player=obs.current()))
        if op not in ('entity_choices', 'entities_chosen'):
            continue
        c = event['control']
        if c['choiceType'] == 1:
            continue
        key = obs.epoch, c['choiceId'], c['playerId']
        if op == 'entities_chosen':
            choice = pending_offers.pop(key, None)
            if choice is None:
                continue
            picked = c['entities']
            if len(picked) == 1 and picked[0] in choice['entities']:
                choice['answer_event'] = event['index']
                choice['target'] = choice['entities'].index(picked[0])
            continue
        ids = [i for i in c['entities'] if i not in c.get('unchoosable', [])]
        source = obs.definition(c.get('source'))
        source_id = source.get('id') or obs.entities.get(c.get('source'), {}).get('cardId')
        description = (source.get('text') or '').lower()
        offers = [obs.card(i) for i in ids if i in obs.entities]
        # Known indirect sources with no Discover keyword in their own text can be
        # added when independently identified. All other choices still cut replay.
        discover = 'discover' in description or '\u53d1\u73b0' in description
        assemble = ('assemble' in description or '\u62fc\u88c5' in description) and not discover
        reasons = list(c.get('issues', ()))
        # Some replay sources serialize the option entity identities after
        # ChosenEntities. Backfill only those exact offered entities, in the
        # same resolution, and never advance the model's board observation.
        deferred = {}
        if any(not offer['identityKnown'] for offer in offers):
            need = {offer['entity'] for offer in offers if not offer['identityKnown']}
            for packet in events[bisect_right(positions, event['index']):]:
                if packet['op'] in ('all_options', 'entity_choices', 'reset_game', 'block_end'):
                    break
                if packet['op'] == 'show_entity' and packet.get('entity') in need and packet.get('cardId'):
                    eid = packet['entity']
                    if eid in deferred and deferred[eid]['id'] != packet['cardId']:
                        reasons.append('conflicting_option_identity')
                        break
                    deferred[eid] = dict(event=packet['index'], id=packet['cardId'])
            for offer in offers:
                item = deferred.get(offer['entity'])
                if item is None:
                    continue
                card = artifact['cardDefinitions'].get(item['id'], {})
                if not card:
                    continue
                offer.update(id=item['id'], identityKnown=True, name=card.get('name') or item['id'],
                             text=card.get('text') or '', type=card.get('type') or 'UNKNOWN',
                             cost=card.get('cost') or 0, atk=card.get('attack') or 0,
                             health=card.get('health') or 0, maxHealth=card.get('health') or 0)
        if c.get('countMin') != 1 or c.get('countMax') != 1:
            reasons.append('not_single_choice')
        if (len(offers) < 2 or len(offers) != len(ids) or len(set(ids)) != len(ids)
                or not all(card['identityKnown'] for card in offers)):
            reasons.append('candidate_evidence_incomplete')
        data = dict(event=event['index'], player=c['playerId'], epoch=obs.epoch,
                    choice_id=c['choiceId'], source=source_id, entities=ids,
                    cards=[card['id'] for card in offers], discover=discover,
                    assemble=assemble, reasons=reasons, deferred_option_reveals=deferred)
        old_target = obs.tag(c['source'], 4470) if source_id == 'BE_771' else None
        if old_target in ids and obs.tag(old_target, 49) == 4 and not obs.depth and obs.tag(obs.game, 198) == 12:
            index = bisect_left(positions, event['index'])
            following = events[index + 1:index + 4]
            if (index and following
                    and following[0]['op'] == 'entities_chosen'
                    and following[0]['control']['choiceId'] == c['choiceId']
                    and following[0]['control']['playerId'] == c['playerId']
                    and following[0]['control']['entities'] == [old_target]):
                between = [row for row in following[1:] if row['op'] != 'send_option']
                next_root = between[0] if between else None
                if (len(between) == 2 and between[0]['op'] == 'tag_change' and between[0]['tag'] == 267
                        and between[1]['op'] == 'block_start' and between[1]['blockType'] == 1
                        and between[0]['entity'] == between[1]['source']
                        and between[0]['value'] == between[1]['target']):
                    next_root = between[1]
                if (next_root and next_root['op'] == 'block_start'
                        and next_root['blockType'] in (1, 7, 13) and next_root['source'] != c['source']):
                    opponent_followup = (len(ids) == 1 and obs.current() != c['playerId']
                                         and events[index-1]['op'] == 'all_options')
                    next_is_minion_attack = (next_root['blockType'] == 1 and obs.kind(next_root['source']) == 4
                                             and next_root['target'] != old_target
                                             and events[index-1]['op'] in ('all_options', 'xml_MetaData'))
                    if opponent_followup or next_is_minion_attack:
                        data['stale_weapon_target_receipt'] = True
        if not reasons and c['playerId'] == owner:
            raw = obs.view()
            raw.update(ruleset=RULESET, turnOwner=obs.players.get(obs.current()))
            history = [dict(h, side='self' if h['player'] == owner else 'opponent') for h in obs.history]
            data['input'], context_issues, _ = project(
                raw, obs.players[owner], [dict(kind='choose', selected=[i]) for i in ids], offers, history)
            data['context_issues'] = context_issues
        # Rewind may reuse a choice number and even some of the entity IDs.
        # Each receipt belongs only to the latest offer by the same player.
        pending_offers[key] = data
        choices.append(data)
    return choices


def save_checkpoints(path, artifact, cuts):
    if not cuts:
        return
    obs = Observation(artifact)
    out = {}
    last = max(cuts)
    for event in artifact['events']:
        obs.apply(event)
        if obs.index in cuts:
            out[obs.index] = obs.checkpoint()
        if obs.index == last:
            break
    with gzip.open(path, 'wt', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))


def scan_options(artifact, actions):
    options = {}
    i = 0
    for event in artifact['events']:
        while i < len(actions) and actions[i]['event'] <= event['index']:
            i += 1
        if i < len(actions) and event['op'] == 'all_options':
            options[i] = event
        elif event['op'] in ('reset_game', 'entity_choices'):
            options.pop(i, None)
    return options


def native_candidate_set(obs, control):
    # Older public packets flatten regular play and the deck action to the
    # same entity and option type. Recover the set only when the raw pair is
    # sufficient; the packet still cannot identify which native index is which.
    grouped = {}
    for index, option in enumerate(control['options']):
        main = option.get('main')
        if (option['type'] == 3 and main and not option.get('subOptions')
                and not main.get('powerKeyword') and not main.get('targets')
                and obs.tag(main['entity'], 49) == 3):
            grouped.setdefault(main['entity'], []).append((index, main))
    updated = None
    either_side = {}
    player = obs.current()
    owner = obs.players.get(player)
    mana = obs.tag(owner, 26) + obs.tag(owner, 295) - obs.tag(owner, 25) - obs.tag(owner, 393)
    for entity, pair in grouped.items():
        if len(pair) != 2:
            continue
        legal = [index for index, detail in pair if detail['playError'] == 0]
        if (obs.tag(entity, 4690) == 1
                or obs.entities.get(entity, {}).get('cardId') in ('JAIL_455', 'JAIL_461', 'CAP_004')):
            fields = {side['playerId']: len(side['field']) for side in obs.view()['players']}
            if len(fields) == 2:
                counts = (fields[player], fields[3 - player])
                if len(legal) == 2 and all(count < 7 for count in counts):
                    either_side[entity] = counts
                elif (len(legal) == 1 and counts[0] < 7 and counts[1] == 7
                      and any(detail.get('errorName') == 'REQ_DISGUISED' for _, detail in pair if detail['playError'])):
                    # An explicit rejection identifies the enemy-side option on a full board.
                    either_side[entity] = (counts[0],)
            continue
        definition = obs.definition(entity).get('tags', {})
        keywords = [tag for tag in (1720, 4354) if obs.tag(entity, tag) == 1]
        price = obs.tag(entity, 48, None)
        deck_price = obs.tag(entity, 1743, definition.get('DECK_ACTION_COST'))
        if len(keywords) != 1 or price is None or not isinstance(deck_price, int) or not 0 < deck_price <= mana:
            continue
        errors = {detail.get('errorName') for _, detail in pair if detail['playError']}
        hero = obs.tag(owner, 27)
        can_pay_health = (obs.tag(entity, 2837)==1 and hero
                          and obs.tag(hero,45)-obs.tag(hero,44)>price)
        # HSReplay uses enum names and Firestone uses numeric PlayReq values.
        # The deck action has no target. A target requirement or a matching
        # LITERALLY_UNPLAYABLE entity flag identifies the rejected ordinary play.
        lacks_board_slot = (
            bool(errors & {'REQ_MINION_CAP', '20'})
            and obs.kind(entity) in (4, 39) and obs.tag(entity, 4690) != 1
            and any(side['playerId'] == player and len(side['field']) == 7 for side in obs.view()['players'])
        )
        ordinary_blocked = (
            mana < price and not can_pay_health and bool(errors & {'REQ_ENOUGH_MANA', '14'})
            or bool(errors & {'REQ_TARGET_TO_PLAY', '11'})
            or lacks_board_slot
            or obs.tag(entity, 1020)==1 and bool(errors & {'REQ_LITERALLY_UNPLAYABLE', '78'})
        )
        if not (len(legal) == 2 and (price <= mana or can_pay_health) or len(legal) == 1 and ordinary_blocked):
            continue
        if updated is None:
            updated = list(control['options'])
        index = legal[0]
        updated[index] = dict(updated[index], main=dict(updated[index]['main'], powerKeyword=keywords[0]))
    candidates, limitations = obs.native_options(control if updated is None else dict(control, options=updated))
    if either_side:
        candidates = [candidate for candidate in candidates if candidate.get('source') not in either_side]
        candidates.extend(dict(kind='play', source=source, target=None, placement=slot, branch=side)
                          for source, counts in either_side.items() for side, count in enumerate(counts)
                          for slot in range(count + 1))
    return candidates, limitations


DREADSEEDS = {'EDR_840t', 'EDR_840t1', 'EDR_840t2'}
DREADSEED_ATTACHMENTS = {'EDR_840t1e', 'EDR_840t1e1', 'EDR_840t2e1'}


def random_dreadseed_slots(diffs, attachment_diffs):
    """Recognize a result difference confined to equivalent random summon slots."""
    slots = set()
    for field, expected, actual in diffs:
        if field.endswith('.id') and '.field.' in field and expected in DREADSEEDS and actual in DREADSEEDS:
            slots.add(field.removesuffix('.id'))
    if not slots or any(field.rsplit('.', 1)[0] not in slots for field, _, _ in diffs):
        return set()
    if any(row['card'] not in DREADSEEDS
           or any(pair[0] not in DREADSEED_ATTACHMENTS for pair, _ in row['missing'] + row['extra'])
           for row in attachment_diffs):
        return set()
    return slots


RANDOM_RESULT_SOURCES = {
    'CATA_780t': ('hand', 'MINION'),
    'CATA_155t': ('hand', 'MINION'),
    'CATA_155t1': ('hand', 'MINION'),
    'JAIL_460': ('hand', 'WEAPON'),
    'JAIL_912': ('field', 'MINION'),
    'BE_183': ('field', 'MINION'),
    'TIME_613': ('hand', 'MINION'),
    'TIME_444': ('hand', 'MINION'),
    'BE_264': ('hand', None),
    'WON_037': ('hand', 'SPELL'),
    'CORE_REV_308': ('field', 'MINION'),
    'END_005': ('field', 'MINION'),
    'BE_781t17': ('field', 'MINION'),
    'BE_781t9': ('field', 'MINION'),
    'END_020': ('field', 'MINION'),
    'FIR_907': ('field', 'MINION'),
    'TIME_890t2': ('field', 'MINION'),
    'BT_003': ('field', 'MINION'),
    'DINO_422': ('field', 'MINION'),
    'DINO_434': ('hand', None),
    'TIME_038t3': ('field', 'MINION'),
    'JAIL_122e5': ('field', 'MINION'),
    'BE_749': ('field', 'MINION'),
}
RESULT_SUMMON_COSTS = {'JAIL_912': 6, 'BE_183': 8, 'CORE_REV_308': 2, 'END_005': 4, 'END_020': 1, 'TIME_890t2': 8, 'BT_003':4,
                      'DINO_422':3,'BE_781t17':3,'BE_781t9':6,'BE_749':1}
# Frozen support metadata predates these official 37.0.2 printed-cost changes.
PATCHED_POOL_COSTS={'BE_557':6,'BE_722':4,'BE_085t':3,'JAIL_444':6}

OLD_GOD_ABILITIES = {
    'BE_784': ('BE_784t1','BE_784t3','BE_784t2','BE_784t4'),
    'BE_013': ('BE_013t1','BE_013t2','BE_013t6','BE_013t4'),
    # Native slots: raise an army, trigger a deathrattle, discover, grant a deathrattle.
    'BE_017': ('BE_017t5','BE_017t4','BE_017t3','BE_017t6'),
    'BE_009': ('BE_009t1','BE_009t2','BE_009t3','BE_009t4'),
}
OLD_GOD_TARGETED = {'BE_013t6','BE_017t4','BE_017t6','BE_009t2'}
INLINE_BATTLECRY_SELECTORS = {'BE_566', 'CATA_200', 'BE_781t2', 'BE_781t3', 'BE_781t4', 'CATA_897',
                              'CATA_563', 'CATA_161', 'CATA_566', 'CATA_721', 'MEND_046t', 'BE_036', 'BE_781t12'}
RECORDED_POOL_SOURCES = RANDOM_RESULT_SOURCES | {'TLC_462': ('field','MINION'), 'END_029': ('hand','SPELL'), 'EDR_462': ('hand','MINION'), 'CATA_567': ('field','MINION'),
                                                'BE_784': ('field','MINION'), 'EDR_463': ('field','MINION'),
                                                'BE_270': ('field','MINION'), 'CORE_GVG_114': ('field','MINION'),
                                                'CAP_405t3': ('hand',None), 'CAP_405t6': ('field','MINION'),
                                                'TIME_615': ('hand','MINION'), 'CORE_EX1_189': ('hand','MINION'),
                                                'JAIL_507': ('field','MINION'), 'TLC_818': ('field','MINION'),
                                                'TLC_235': ('field','MINION'), 'JAIL_735': ('field','MINION'),
                                                'JAIL_732': ('field','MINION'), 'JAIL_987': ('hand','MINION'),
                                                'CORE_GIL_531': ('hand','SPELL'), 'BE_220':('hand','SPELL'),
                                                'EDR_530': ('hand','SPELL'), 'BE_781': ('field','MINION'), 'BE_781t12': ('field','MINION'),
                                                'CATA_154t': ('hand','SPELL'), 'CATA_154t1': ('hand','SPELL'),
                                                'CATA_158t': ('hand','SPELL'), 'CATA_153': ('hand','MINION'),
                                                'BE_724': ('hand','MINION'), 'JAIL_986': ('hand','SPELL'),
                                                'BE_090t2': ('field','MINION')}
TRIALS = {'CAP_405tb1', 'CAP_405tb2', 'CAP_405tb3'}
POTION_PARTS = {41584:'CFM_621t8',41582:'CFM_621t10',41586:'CFM_621t6',41589:'CFM_621t3',
                41583:'CFM_621t9',41590:'CFM_621t2',41588:'CFM_621t4',41587:'CFM_621t5',42068:'CFM_621t37'}
BONUS_KEYWORDS = {190:('TTN_719e1','taunt'), 189:('TTN_719e3','windfury'), 194:('TTN_719e','shield'),
                  363:('TTN_719e4','poisonous'), 1211:('TTN_719e5','elusive'), 791:('TTN_719e2','rush'),
                  685:('TTN_719e7','lifesteal'), 1085:('TTN_719e6','reborn')}
TYRANNOGILL_TOKENS = {'TLC_240t', 'TLC_240t2', 'TLC_240t3'}

def recorded_talanji_deathrattles(packets, obs, cards):
    triggering = {row['source'] for row in packets if row['op'] == 'block_start'
                  and row['blockType'] == 5 and row['triggerKeyword'] == 217}
    unlabeled_triggers = Counter(row['source'] for row in packets if row['op']=='block_start'
                                 and row['blockType']==5 and row['triggerKeyword']==217
                                 and 'effectIndex' not in row.get('raw', {}).get('attributes', {}))
    return {eid for eid in triggering
            if obs.tag(eid, 49) == 1
            and (unlabeled_triggers[eid] and obs.entities[eid]['cardId']=='JAIL_460'
                 or unlabeled_triggers[eid] >= 2 and obs.entities[eid]['cardId']=='CATA_210'
                 or not cards.get(obs.entities.get(eid, {}).get('cardId'), {}).get('tags', {}).get('DEATHRATTLE'))
            and any(row['cardId'] == 'CATA_471e' and not row['hidden']
                    and row['tags'].get('49') == 1 and row['tags'].get('40') == eid
                    and row['tags'].get('1284') == 122879 for row in obs.entities.values())}


def recorded_yogg_ascent(action, packets, native_before, mapping, cards, aliases):
    """Bind each Ascent roll to the spell in the same physical hand slot."""
    source, player = action['source'], action['player']
    if source not in mapping:
        return []
    player_before = native_before['players'][player-1]
    hand = player_before['hand']
    if len(hand) != player_before['handCount'] or any(not card['id'] for card in hand):
        return []
    spells = [card for card in hand if card['type']=='SPELL']
    if not spells or any(card['entity'] not in mapping or type(card['cost']) is not int for card in spells):
        return []
    stack, changes, discounts = [], [], {}
    for packet in packets:
        if not action['event'] <= packet['index'] <= action['root_end']:
            continue
        op = packet['op']
        if op == 'block_start':
            stack.append((packet['blockType'], packet['source']))
        elif op == 'block_end' and stack:
            stack.pop()
        elif stack == [(7, source), (3, source)]:
            tags = packet.get('tags', {})
            if (op == 'change_entity' and (tags.get('313'), tags.get('1284'), tags.get('202')) ==
                    (source, 132547, 5) and cards.get(packet['cardId'], {}).get('type') == 'SPELL'):
                changes.append(packet)
            if (op in ('show_entity','full_entity') and packet.get('cardId') == 'BE_009t3e'
                    and (tags.get('313'), tags.get('1284'), tags.get('50'), tags.get('202'), tags.get('49')) ==
                    (source, 132547, player, 6, 6)):
                host = tags.get('40')
                if host in discounts:
                    return []
                discounts[host] = (tags.get('2',0), packet['index'])
    if [row['entity'] for row in changes] != [card['entity'] for card in spells]:
        return []
    for change, card in zip(changes, spells):
        cost = max(card['cost'], 0)
        discount, reveal = discounts.get(card['entity'], (None, -1))
        if change['tags'].get('48') != cost+3 or discount != cost or reveal <= change['index']:
            return []
    return [dict(source=mapping[source], sourceCard='BE_009', alternateSourceCard='BE_009t3', recipeDbfId=132547,
                 result=aliases.get(row['cardId'], row['cardId'])) for row in changes]


def recorded_random_inputs(packets, action_draws, obs, mapping, prior_entities, cards, aliases, fixed_choice=None,
                           opaque_staged=(), talanji_hosts=(), voyager_hosts=(), podling_hosts=()):
    """Use only outcomes explicitly identified inside this resolution window."""
    picks, optional_picks = [], []
    born = {row['entity'] for row in packets if row['op']=='full_entity'}
    seen = set()
    played = next((row['source'] for row in packets if row['op']=='block_start' and row['blockType']==7),None)

    play_id = obs.entities.get(played, {}).get('cardId')
    podling_changes = set()
    if play_id == 'CATA_567':
        stack = []
        for packet in packets:
            if packet['op'] == 'block_start':
                stack.append((packet['blockType'], packet['source'], packet.get('triggerKeyword')))
            elif packet['op'] == 'block_end' and stack:
                stack.pop()
            elif packet['op'] == 'change_entity' and len(stack) >= 2:
                host = packet['entity']
                if (stack[-2][:2] == (3, played) and stack[-1] == (5, host, 32)
                        and host in mapping and host in podling_hosts
                        and cards.get(packet.get('cardId'),{}).get('type') == 'MINION'):
                    podling_changes.add(packet['index'])
    felhunter_results = {}
    paleomancy = []
    portal_targets = []
    if play_id == 'JAIL_516' and played in mapping:
        rush_grants = {r['tags'].get('40') for r in packets if r['op'] == 'show_entity'
                       and r.get('cardId') == 'JAIL_516e'
                       and (r['tags'].get('313'), r['tags'].get('1284')) == (played, 127319)}
        recruits = [r['entity'] for r in packets if r['op'] == 'show_entity' and r['entity'] in rush_grants
                    and r['entity'] in mapping and r['entity'] in prior_entities
                    and cards.get(r.get('cardId'), {}).get('type') == 'MINION'
                    and (r['tags'].get('49'), r['tags'].get('50')) == (1, obs.tag(played, 50))
                    and 0 <= r['tags'].get('48', -1) <= 2]
        if 1 <= len(recruits) <= 2 and len(recruits) == len(rush_grants) and set(recruits) == rush_grants:
            portal_targets.append(dict(source=mapping[played], sourceCard='JAIL_516',
                                       results=[mapping[eid] for eid in recruits]))
    if play_id=='ETC_409' and played in mapping and (receipt:=recorded_amalgam_bonus(packets,played)):
        picks.extend(dict(source=mapping[played],sourceCard=play_id,recipeDbfId=90543,result=BONUS_KEYWORDS[key][0])
                     for key in receipt['keywords'])
    if play_id == 'TIME_610' and played in mapping:
        summoned = dict.fromkeys(row['entity'] for row in packets if row['op'] == 'full_entity'
            and row.get('cardId') == 'TIME_610t2'
            and (row['tags'].get('313'), row['tags'].get('1254'), row['tags'].get('1284'), row['tags'].get('50'))
                == (played, played, 120530, obs.tag(played,50)))
        for row in packets:
            if row['op'] == 'tag_change' and row['entity'] in summoned and row['value'] == 1 and row['tag'] in BONUS_KEYWORDS:
                summoned[row['entity']] = (summoned[row['entity']] or []) + [BONUS_KEYWORDS[row['tag']][0]]
        if summoned and all(values and len(values) == len(set(values)) == 2 for values in summoned.values()):
            picks.extend(dict(source=mapping[played], sourceCard=play_id, recipeDbfId=120530, result=actor)
                         for values in summoned.values() for actor in values)
    if play_id=='MEND_100t' and played in mapping:
        quote=next((r['tags'].get('2') for r in packets if r['op']=='show_entity'
                    and r['entity']==played and r.get('cardId')==play_id),None)
        generated={r['entity']:r for r in packets if r['op'] in ('full_entity','show_entity')
                   and r['entity'] in born and r['entity'] not in prior_entities
                   and cards.get(r.get('cardId'),{}).get('type')=='SPELL'
                   and quote and cards[r['cardId']].get('cost')==quote
                   and (r['tags'].get('313'),r['tags'].get('1284'),r['tags'].get('50'))==
                       (played,123854,obs.tag(played,50))}
        casts=[r['source'] for r in packets if r['op']=='block_start' and r['blockType']==3
               and r['source'] in generated]
        if len(casts)==len(set(casts))==len(generated)==3:
            for eid in casts:
                spell=generated[eid]['cardId']
                picks.append(dict(source=mapping[played],sourceCard=play_id,recipeDbfId=123854,
                                  result=aliases.get(spell,spell)))
                if spell=='EDR_461':
                    summons={r['entity']:r['cardId'] for r in packets if r['op']=='full_entity'
                             and r['entity'] in born and r['entity'] not in prior_entities
                             and (r['tags'].get('313'),r['tags'].get('1284'),r['tags'].get('49'),r['tags'].get('50'))==
                                 (eid,114300,1,obs.tag(played,50))
                             and cards.get(r.get('cardId'),{}).get('cost')==3}
                    if len(summons)==2:
                        picks.extend(dict(source=0,sourceCard=spell,recipeDbfId=114300,result=aliases.get(cid,cid))
                                     for cid in summons.values())
    for row in packets:
        tags=row.get('tags',{})
        merchant=tags.get('313')
        if (row['op']=='show_entity' and merchant in mapping and row['entity'] in born
                and row['entity'] not in prior_entities and tags.get('1284')==130822
                and tags.get('385')==merchant and tags.get('202')==5 and tags.get('49')==3
                and obs.entities.get(merchant,{}).get('cardId')=='CORE_ETC_111'
                and tags.get('50')!=obs.tag(merchant,50)
                and any(r['op']=='full_entity' and r['entity']==row['entity'] and not r.get('cardId')
                        and r['tags'].get('49')==2 and r['tags'].get('50')==tags['50'] for r in packets)):
            cid=row['cardId']
            picks.append(dict(source=mapping[merchant],sourceCard='CORE_ETC_111',recipeDbfId=130822,
                              result=aliases.get(cid,cid)))
    if play_id == 'MEND_046t' and played in mapping:
        spells = {r['entity'] for r in packets if r['op'] in ('full_entity','show_entity')
                  and r.get('cardId')=='CORE_TSC_650' and r['entity'] in born
                  and r['entity'] not in prior_entities
                  and (r['tags'].get('313'),r['tags'].get('1284'),r['tags'].get('50'))==
                      (played,130722,obs.tag(played,50))}
        if len(spells)==1:
            spell=next(iter(spells))
            choices = {r['cardId'] for r in packets if r['op']=='show_entity'
                       and r.get('cardId') in ('TSC_650a','TSC_650d') and r['entity'] in born
                       and (r['tags'].get('313'),r['tags'].get('316'),r['tags'].get('1284'))==(spell,spell,117037)}
            casts = [r for r in packets if r['op']=='block_start' and r['blockType']==3 and r['source']==spell]
            summons = {r['cardId'] for r in packets if r['op']=='full_entity'
                       and r.get('cardId') in ('TSC_650t','TSC_650t4')
                       and (r['tags'].get('313'),r['tags'].get('1284'),r['tags'].get('49'))==(spell,117037,1)}
            if len(choices)==2 and len(casts)==len(summons)==1:
                option={'TSC_650t':'TSC_650a','TSC_650t4':'TSC_650d'}[summons.pop()]
                picks.append(dict(source=mapping[played],sourceCard=play_id,alternateSourceCard='CORE_TSC_650',
                                  recipeDbfId=117037,result=option))
    if play_id == 'TLC_434' and played in mapping:
        owner = obs.tag(played, 50)
        offers = [row for row in packets if row['op']=='full_entity' and row.get('cardId') in cards
                  and (row['tags'].get('313'),row['tags'].get('1284'),row['tags'].get('49'),
                       row['tags'].get('202'),row['tags'].get('50'))==(played,117430,3,4,owner)]
        if (len(offers)==3 and len({row['cardId'] for row in offers})==3
                and all(row['entity'] not in prior_entities for row in offers)
                and not any(row['op']=='entity_choices' for row in packets)):
            preceding = next((r for r in reversed(packets) if r['index'] < offers[0]['index']
                              and r['op']=='tag_change' and r['tag']==2639 and r['entity']==obs.players[owner]), None)
            if preceding:
                paleomancy.append(dict(parent=0, source=mapping[played], spell='TLC_434',
                                       offers=[aliases.get(r['cardId'],r['cardId']) for r in offers], selected=None))
    witnessed_pool = {'CORE_WON_145':(127595,5,None),'TIME_033':(120499,2,5),'DRG_075':(55425,2,5)}.get(play_id)
    if played in mapping and witnessed_pool:
        recipe, expected, card_type = witnessed_pool
        results = {}
        for row in packets:
            tags = row.get('tags', {})
            if (row['op'] in ('full_entity', 'show_entity') and row.get('cardId') in cards
                    and row['entity'] in born
                    and (row['entity'] not in prior_entities or
                         play_id == 'TIME_033' and row['entity'] in opaque_staged)
                    and tags.get('313') == played and tags.get('1284') == recipe
                    and (card_type is None or tags.get('202') == card_type)
                    and tags.get('50') == obs.tag(played, 50)):
                results.setdefault(row['entity'], row['cardId'])
        if len(results) == expected:
            picks.extend(dict(source=mapping[played], sourceCard=play_id, recipeDbfId=recipe,
                              result=aliases.get(cid, cid)) for cid in results.values())
    fyrakk_targets, automatic_offers = [], []
    mediators = {r['source'] for r in packets if r['op'] == 'block_start'
                 and (r['blockType'] == 3 or r.get('triggerKeyword') == 4533)
                 and r['source'] in mapping and obs.entities.get(r['source'], {}).get('cardId') == 'BE_256'}
    for mediator in sorted(mediators, key=lambda eid: next(
            r['index'] for r in packets if r['op'] == 'block_start' and r['source'] == eid)):
        portals = {r['entity'] for r in packets if r['op'] in ('full_entity','show_entity')
                   and r.get('cardId')=='CORE_KAR_077' and r['entity'] in born
                   and r['entity'] not in prior_entities
                   and (r['tags'].get('313'),r['tags'].get('1284'),r['tags'].get('50'))==
                       (mediator,129798,obs.tag(mediator,50))}
        if len(portals)==1:
            portal = next(iter(portals))
            cast = [r for r in packets if r['op']=='block_start' and r['blockType']==3
                    and r['source']==portal and r.get('target') in mapping]
            summons = {r['entity']:r for r in packets if r['op'] in ('full_entity','show_entity')
                       and r['entity'] in born and r['entity'] not in prior_entities
                       and (r['tags'].get('313'),r['tags'].get('1284'),r['tags'].get('49'),r['tags'].get('50'))==
                           (portal,111367,1,obs.tag(mediator,50))
                       and cards.get(r.get('cardId'),{}).get('cost')==2}
            if len(cast)==len(summons)==1 and cast[0]['index']<next(iter(summons.values()))['index']:
                result=next(iter(summons.values()))['cardId']
                picks.extend([
                    dict(source=mapping[mediator],sourceCard='BE_256',recipeDbfId=129798,result='CORE_KAR_077'),
                    dict(source=mapping[mediator],sourceCard='BE_256',alternateSourceCard='CORE_KAR_077',
                         recipeDbfId=111367,result=aliases.get(result,result)),
                ])
                portal_targets.append(dict(source=0,sourceCard='CORE_KAR_077',sourceParent=mapping[mediator],
                                           results=[mapping[cast[0]['target']]]))
    if play_id=='FIR_959' and played in mapping:
        identities = {row['entity']: row for row in packets if row['op'] in ('full_entity','show_entity')
                      and row.get('cardId') in cards and row['tags'].get('313')==played
                      and row['tags'].get('1284')==115756 and row['tags'].get('202')==5
                      and row['tags'].get('50')==obs.tag(played,50)}
        resolved = {}
        for row in packets:
            if row['op']=='block_start' and row['blockType']==3 and row['source'] in identities:
                resolved.setdefault(row['source'],row)
            elif (row['op']=='tag_change' and row['tag']==49 and row['value']==7
                    and row['entity'] in identities):
                # A random Secret enters the Secret zone without a POWER block.
                identity=identities[row['entity']]
                if (identity['op']=='full_entity' and identity['index']<row['index']
                        and identity['tags'].get('49')==6
                        and cards[identity['cardId']].get('tags',{}).get('SECRET')==1):
                    resolved.setdefault(row['entity'],row)
        previews = {eid for eid, row in identities.items() if row['op']=='full_entity'
                    and set(('49','4901')) <= row['tags'].keys()
                    and (row['tags']['49'],row['tags']['4901'])==(6,1)
                    and eid+1 in resolved and identities[eid+1]['cardId']==row['cardId']
                    and identities[eid+1]['index']==row['index']+2}
        if resolved and identities.keys()-resolved.keys()<=previews:
            for eid,row in resolved.items():
                cid=identities[eid]['cardId']
                picks.append(dict(source=mapping[played],sourceCard=play_id,recipeDbfId=115756,
                                  result=aliases.get(cid,cid)))
                if cid == 'CORE_GIL_836':
                    offered = {offer['entity']: offer['cardId'] for offer in packets
                               if offer['op']=='full_entity' and offer.get('cardId') in cards
                               and offer['tags'].get('313')==eid and offer['tags'].get('1284')==120572
                               and (offer['tags'].get('202'),offer['tags'].get('49'))==(4,6)
                               and offer['tags'].get('50')==obs.tag(played,50)}
                    zones = {change['entity']:change['value'] for change in packets if change['op']=='tag_change'
                             and change['entity'] in offered and change['tag']==49}
                    selected = [offered[key] for key,value in zones.items() if value==3]
                    if len(offered)==3 and len(set(offered.values()))==3 and sorted(zones.values())==[3,4,4]:
                        automatic_offers.append(dict(parent=mapping[played],spell=aliases.get(cid,cid),
                            offers=[aliases.get(x,x) for x in offered.values()], selected=aliases.get(selected[0],selected[0])))
                if row.get('target') in mapping:
                    fyrakk_targets.append(dict(source=mapping[played],sourceCard=play_id,
                                               results=[mapping[row['target']]]))
    for p, starter in enumerate(packets):
        eid=starter.get('source')
        source_card=obs.entities.get(eid,{}).get('cardId')
        if (starter['op']!='block_start' or starter['blockType']!=5 or eid not in mapping
                or (source_card,starter.get('effectIndex')) not in (('BE_996',0),('EDR_849',1))):
            continue
        body=[]
        for row in packets[p+1:]:
            if row['op'] in ('block_start','block_end'):
                break
            body.append(row)
        received=[BONUS_KEYWORDS[row['tag']][0] for row in body if row['op']=='tag_change'
                  and row['entity']==eid and row['tag'] in BONUS_KEYWORDS and row['value']==1]
        if len(received)==1 and any(row.get('cardId')=='BE_996e' and row.get('tags',{}).get('313')==eid
                                    and row['tags'].get('40')==eid and row['tags'].get('1284')==131432 for row in body):
            optional_picks.append(dict(source=mapping[eid],sourceCard='BE_996',recipeDbfId=131432,result=received[0]))
        if source_card=='EDR_849' and played and obs.kind(played)==4 and obs.tag(played,50)==obs.tag(eid,50):
            granted = {BONUS_KEYWORDS[row['tag']][0] for row in body if row['op']=='tag_change'
                       and row['entity']==played and row['tag'] in BONUS_KEYWORDS and row['value']==1}
            if len(granted)==1:
                optional_picks.append(dict(source=mapping[eid],sourceCard='EDR_849',recipeDbfId=114933,result=granted.pop()))
    for row in packets:
        cid = row.get('cardId')
        if not cid or row['op'] not in ('full_entity', 'show_entity', 'change_entity'):
            continue
        eid, tags = row['entity'], row.get('tags', {})
        if row['index'] in podling_changes:
            # The spell first rolls an unseen intended form. Podling's own
            # replacement then rolls the visible form. Leave the first roll
            # to the engine; bind only the second to the witnessed host.
            picks.append(dict(source=mapping[eid], sourceCard='EDR_529',
                              recipeDbfId=115295, result=aliases.get(cid,cid)))
            continue
        if (row['op']=='change_entity' and eid in voyager_hosts and eid in mapping
                and cards.get(cid,{}).get('type')=='MINION'
                and PATCHED_POOL_COSTS.get(cid,cards[cid].get('cost'))==7
                and tags.get('297')==0 and tags.get('44')==0):
            picks.append(dict(source=mapping[eid],sourceCard='TIME_055',recipeDbfId=120958,
                              result=aliases.get(cid,cid)))
            seen.add(eid)
            continue
        if row['op']!='change_entity' and (eid in seen or eid not in born or eid in prior_entities):
            continue
        creator = tags.get('313')
        source_card = obs.entities.get(creator, {}).get('cardId')
        if (row['op'] == 'full_entity' and creator in mapping and source_card
                and tags.get('1254') == creator and tags.get('49') == 1 and tags.get('202') == 4
                and tags.get('1284') == cards.get(source_card, {}).get('dbfId')
                and 122641 in (obs.tag(creator,4572), obs.tag(creator,4573))
                and tags.get('50') == obs.tag(creator,50)
                and cards.get(cid,{}).get('cost') == 4
                and any(event['op'] == 'block_start' and event['source'] == creator
                        and event['blockType'] == 5 and event.get('triggerKeyword') == 4533
                        and event['index'] < row['index'] for event in packets)):
            picks.append(dict(source=mapping[creator], sourceCard=aliases.get(source_card,source_card),
                              recipeDbfId=122641, result=aliases.get(cid,cid)))
            seen.add(eid)
            continue
        if (source_card == 'BE_090t2' and row['op'] == 'full_entity' and creator in mapping
                and (tags.get('49'), tags.get('202'), tags.get('1254'), tags.get('1284'), tags.get('50'))
                == (1, 4, creator, 130670, obs.tag(creator, 50))
                and any(marker['op'] == 'show_entity' and marker.get('cardId') == 'BE_090t2'
                        and marker['tags'].get('313') == creator and marker['index'] < row['index']
                        for marker in packets)):
            picks.append(dict(source=mapping[creator], sourceCard=source_card, recipeDbfId=129824,
                              result=aliases.get(cid,cid)))
            seen.add(eid)
            continue
        if (source_card=='EDR_891' and creator in mapping and tags.get('1284')==114497
                and tags.get('1254')==creator and tags.get('49')==1 and tags.get('202')==4
                and tags.get('50')==obs.tag(creator,50)):
            felhunter_results.setdefault(creator, []).append(cid)
            seen.add(eid)
            if len(felhunter_results[creator])==2 and felhunter_results[creator][0]==cid:
                picks.append(dict(source=mapping[creator],sourceCard=source_card,recipeDbfId=114497,
                                  result=aliases.get(cid,cid)))
            continue
        if (cid in TYRANNOGILL_TOKENS and source_card=='TLC_240' and creator in mapping
                and tags.get('1284')==117949 and tags.get('49')==1 and tags.get('50')==obs.tag(creator,50)):
            bonus = [actor for tag, (actor, _) in BONUS_KEYWORDS.items() if tags.get(str(tag)) == 1]
            if len(bonus)==1:
                picks.append(dict(source=mapping[creator],sourceCard='TLC_240',recipeDbfId=117949,result=bonus[0]))
                seen.add(eid)
                continue
        talanji_recipe = tags.get('1284') == 122879 or (
            creator in talanji_hosts and tags.get('1254') == creator
            and tags.get('1284') == cards.get(source_card, {}).get('dbfId'))
        if (talanji_recipe and tags.get('49')==1 and tags.get('202')==4 and creator in mapping
                and tags.get('50')==obs.tag(creator,50) and cards.get(cid,{}).get('cost')==4
                and any(e['cardId']=='CATA_471e' and e['tags'].get('40')==creator
                        for e in obs.entities.values())):
            picks.append(dict(source=mapping[creator],sourceCard=source_card,recipeDbfId=122879,
                              result=aliases.get(cid,cid),alternateSourceCard='CATA_471e'))
            seen.add(eid)
            continue
        potion_component = {'CFM_621t37': (42068, 1), 'CFM_621t9': (41583, 3)}.get(source_card)
        if (potion_component and (tags.get('1284'), tags.get('49'))==potion_component
                and tags.get('202')==4):
            part = potion_component[0]
            potion=obs.tag(creator,313)
            if (potion in mapping and creator in born and obs.tag(creator,50)==tags.get('50')
                    and obs.tag(creator,1284)==131327 and obs.tag(potion,50)==tags.get('50')
                    and obs.entities.get(potion,{}).get('cardId')=='JAIL_504t3p'
                    and any(obs.tag(potion,tag)==part for tag in (471,472))):
                picks.append(dict(source=mapping[potion],sourceCard='JAIL_504t3p',recipeDbfId=part,
                                  result=aliases.get(cid,cid)))
                seen.add(eid)
            continue
        if (source_card not in RECORDED_POOL_SOURCES and source_card not in OLD_GOD_ABILITIES
                and source_card in cards and row['op']=='full_entity'
                and tags.get('1254')==creator and tags.get('1284')==cards[source_card].get('dbfId')
                and tags.get('50')==obs.tag(creator,50) and tags.get('49') in (1,3)
                and creator in mapping and cid in cards):
            optional_picks.append(dict(source=mapping[creator],sourceCard=aliases.get(source_card,source_card),
                                       recipeDbfId=tags['1284'],result=aliases.get(cid,cid)))
        if (cid=='JAIL_504t3p' and source_card in ('JAIL_504t3','JAIL_504t5')
                and tags.get('49')==3 and tags.get('50')==obs.tag(creator,50)):
            parts=[POTION_PARTS.get(tags.get(key)) for key in ('471','472')]
            if all(parts) and parts[0]!=parts[1] and creator in mapping:
                picks.extend(dict(source=mapping[creator],sourceCard=source_card,recipeDbfId=131327,result=part)
                             for part in parts)
                seen.add(eid)
            continue
        if source_card=='BE_784' and fixed_choice!='BE_784t2':
            continue
        if source_card=='EDR_463':
            if (row['op']=='full_entity' and tags.get('49')==1 and tags.get('202')==4
                    and tags.get('1284')==114310 and tags.get('1254')==creator
                    and creator in mapping and tags.get('50')==obs.tag(creator,50)
                    and cards.get(cid,{}).get('cost')==2
                    and any(event['op']=='block_start' and event['source']==creator
                            and event['blockType']==3 and event.get('subOption')==1
                            and event['index']<row['index'] for event in packets)):
                picks.append(dict(source=mapping[creator], sourceCard=source_card,
                                  recipeDbfId=114310,result=aliases.get(cid,cid),
                                  alternateSourceCard='EDR_463b'))
                seen.add(eid)
            continue
        if source_card=='JAIL_122e5':
            mage=obs.tag(creator,313)
            if (tags.get('49')==1 and tags.get('202')==4 and tags.get('1284')==131290
                    and mage==tags.get('1254') and obs.entities.get(mage,{}).get('cardId')=='JAIL_122'
                    and tags.get('50')==obs.tag(creator,50) and creator in mapping):
                picks.append(dict(source=mapping[creator],sourceCard=source_card,
                                  recipeDbfId=126353,result=aliases.get(cid,cid)))
                seen.add(eid)
            continue
        if source_card in ('BE_270','CORE_GVG_114','CAP_405t6'):
            recipe={'BE_270':129889,'CORE_GVG_114':120575,'CAP_405t6':127067}[source_card]
            retail_recipe=132850 if source_card=='CAP_405t6' else recipe
            actor,actor_card=creator,source_card
            if source_card=='CAP_405t6':
                actor=obs.tag(creator,313)
                actor_card=obs.entities.get(actor,{}).get('cardId')
                if actor_card not in TRIALS or creator not in born or obs.tag(creator,50)!=obs.tag(actor,50):
                    continue
            definition=cards.get(cid,{})
            if (row['op']=='full_entity' and tags.get('49')==1 and tags.get('202')==4
                    and tags.get('1284')==retail_recipe and tags.get('1254')==creator
                    and actor in mapping and tags.get('50')==obs.tag(creator,50)
                    and (source_card!='BE_270' or obs.tag(creator,4573)==120575)
                    and (definition.get('cost')==2 if source_card=='CAP_405t6'
                         else definition.get('rarity')=='LEGENDARY')):
                picks.append(dict(source=mapping[actor],sourceCard=actor_card,
                                  recipeDbfId=recipe,result=aliases.get(cid,cid)))
                seen.add(eid)
            continue
        if fixed_choice=='BE_017t5' and source_card=='BE_017':
            if (row['op']=='full_entity' and tags.get('49')==1 and tags.get('202')==4
                    and tags.get('50')==obs.tag(creator,50)):
                picks.append(dict(source=0, sourceCard='BE_017t5', recipeDbfId=128389, result=aliases.get(cid,cid)))
                seen.add(eid)
            continue
        if source_card not in RECORDED_POOL_SOURCES:
            continue
        if source_card=='CAP_405t3':
            continue
        zone, kind = RECORDED_POOL_SOURCES[source_card]
        if ((source_card=='CATA_567') != (row['op']=='change_entity')
                or kind is not None and cards.get(cid,{}).get('type')!=kind):
            continue
        # Aside copies of the pre-transform card and Reborn copies are separate from the pool pick.
        if row['op']!='change_entity' and not (tags.get('49')=={'hand':3,'field':1}[zone]
                or tags.get('49')==6 and obs.tag(eid,49)=={'hand':3,'field':1}[zone]):
            continue
        if source_card in RESULT_SUMMON_COSTS and PATCHED_POOL_COSTS.get(cid,cards.get(cid,{}).get('cost'))!=RESULT_SUMMON_COSTS[source_card]:
            continue
        if source_card in ('JAIL_735', 'JAIL_732') and (
                row['op'] != 'full_entity' or tags.get('1284') != cards.get(source_card, {}).get('dbfId')
                or tags.get('50') != obs.tag(creator, 50)
                or source_card == 'JAIL_735' and cards.get(cid, {}).get('cost') != 8):
            continue
        if source_card == 'JAIL_986' and (
                row['op'] != 'full_entity' or creator != played or creator not in mapping
                or tags.get('1284') != 126937 or tags.get('50') != obs.tag(creator, 50)):
            continue
        if source_card == 'JAIL_987' and (
                row['op'] != 'full_entity' or tags.get('49') != 3 or tags.get('1284') != 126938
                or tags.get('50') != obs.tag(creator, 50)
                or not any(witness.get('cardId') == 'JAIL_987e' and witness['index'] > row['index']
                           and witness.get('tags', {}).get('40') == eid
                           and witness['tags'].get('313') == creator
                           and witness['tags'].get('1284') == 126938 for witness in packets)):
            continue
        if source_card in ('CORE_GIL_531','BE_220') and (
                row['op'] != 'full_entity' or tags.get('1284') != {'CORE_GIL_531':130790,'BE_220':129256}[source_card]
                or tags.get('50') != obs.tag(creator, 50)):
            continue
        if source_card == 'CATA_158t' and (row['op'] != 'full_entity' or tags.get('1284') != 127003
                or tags.get('50') != obs.tag(creator, 50)
                or not any(event['op'] == 'block_start' and event['source'] == creator
                           and event['blockType'] == 5 and event['index'] < row['index'] for event in packets)):
            continue
        if source_card == 'CATA_153' and (row['op'] != 'full_entity' or tags.get('1284') != 125442
                or tags.get('50') != obs.tag(creator, 50)
                or not any(marker.get('cardId') == 'VAN_GBL_001e' and marker['index'] > row['index']
                           and (marker['tags'].get('40'), marker['tags'].get('313'), marker['tags'].get('1284'))
                           == (eid, creator, 125442) for marker in packets)):
            continue
        if source_card == 'BE_724' and (row['op'] != 'full_entity' or tags.get('49') != 3
                or tags.get('1284') != 130119 or tags.get('50') != obs.tag(creator, 50)
                or cid not in {f'BE_720t{i}' for i in range(1, 12)}):
            continue
        if source_card == 'EDR_462' and (row['op'] != 'full_entity'
                or tags.get('1284') != 114308 or tags.get('50') != obs.tag(creator, 50)
                or not any(event['op'] == 'block_start' and event['source'] == creator
                           and event['blockType'] == 5 and event['index'] < row['index'] for event in packets)):
            continue
        if source_card=='DINO_422' and (tags.get('1284')!=118620 or tags.get('1254')!=creator
                                       or tags.get('50')!=obs.tag(creator,50)):
            continue
        if source_card=='BE_749' and (tags.get('1284')!=131157 or tags.get('1254')!=creator
                                     or tags.get('50')!=obs.tag(creator,50)):
            continue
        if source_card=='TIME_038t3' and (row['op']!='full_entity'
                or tags.get('1284')!=120984 or tags.get('1254')!=creator
                or cards.get(cid,{}).get('rarity')!='LEGENDARY' or tags.get('50')!=obs.tag(creator,50)):
            continue
        if source_card=='DINO_434' and (
                row['op']!='full_entity' or tags.get('1284')!=118766 or tags.get('50')!=obs.tag(creator,50)
                or cards.get(cid,{}).get('cost')!=1 or cards.get(cid,{}).get('type') not in ('MINION','SPELL')):
            continue
        if source_card in ('JAIL_507', 'TLC_818') and (row['op'] != 'full_entity'
                or tags.get('1284') != cards[source_card].get('dbfId') or tags.get('50') != obs.tag(creator, 50)):
            continue
        if source_card == 'TLC_235' and (row['op'] != 'full_entity'
                or tags.get('1284') != 117655 or tags.get('1254') != creator):
            continue
        mapped = mapping.get(creator)
        if mapped is None and (creator not in born or creator in prior_entities):
            continue
        dbf = cards.get(source_card, {}).get('dbfId')
        if not dbf:
            continue
        if source_card in ('BE_781t9', 'BE_781t12', 'BE_781t17'):
            if tags.get('1284') != cards[source_card].get('dbfId') or tags.get('50') != obs.tag(creator, 50):
                continue
            dbf = 131127
        seen.add(eid)
        if source_card=='BE_784':
            source_card,mapped='BE_784t2',0
        picks.append(dict(source=mapped or 0, sourceCard=source_card, recipeDbfId=dbf,
                          result=aliases.get(cid,cid)))
    draws = [dict(source=mapping[row['source']], player=row['owner'], result=mapping[row['entity']],
                  opaque=row.get('verified_opaque', False))
             for row in action_draws if row['mode']=='filtered'
             and row.get('source') in mapping and row['entity'] in mapping]
    return dict(picks=picks, optionalPicks=optional_picks, draws=draws, automaticOffers=automatic_offers+paleomancy,
                targets=fyrakk_targets+portal_targets+recorded_reinforcement_targets(packets, obs, mapping, prior_entities)
                        +recorded_random_targets(packets, obs, mapping, aliases))


def recorded_reinforcement_targets(packets, obs, mapping, prior_entities):
    stack, witnesses = [], []
    for packet in packets:
        if packet['op'] == 'block_start':
            stack.append((packet['source'], packet['blockType'], []))
        elif packet['op'] == 'block_end' and stack:
            source, kind, summons = stack.pop()
            if kind == 5 and len(summons) == 1:
                witnesses.append(dict(source=mapping[source], sourceCard='JAIL_327', results=summons))
        elif packet['op'] == 'show_entity' and stack:
            source, kind, summons = stack[-1]
            entity, tags = packet['entity'], packet['tags']
            if (kind == 5 and source in mapping and obs.entities.get(source, {}).get('cardId') == 'JAIL_327'
                    and entity in mapping and entity in prior_entities and packet.get('cardId')
                    and (tags.get('49'), tags.get('202'), tags.get('50')) == (1, 4, obs.tag(source, 50))
                    and 0 <= tags.get('48', -1) <= 2):
                summons.append(mapping[entity])
    return witnesses


def recorded_random_targets(packets, obs, mapping, aliases):
    """Constrain only native effect blocks whose damage target sequence is known."""
    staged, groups, hidden_hand = [], [], set()
    trigger_missiles = {'CAP_107t', 'FIR_902', 'FIR_953'}
    soletos={'TLC_817t4','TLC_817t5'}
    split = {'EX1_277', 'CORE_EX1_277', 'BAR_311', 'CORE_BAR_311', 'JAIL_EVENT_101hp', 'MIS_107',
             'CATA_584', 'TLC_249', 'BE_550', 'CORE_RLK_505', 'BE_554', 'MEND_302', 'TIME_001',
             'BE_183'} | trigger_missiles | soletos
    forced_children = {}
    slagclaw_children = {}
    slagclaw_summons = Counter()
    ooze_copies = {}
    potion_freeze_parts = {}
    for event in packets:
        op = event['op']
        if op=='full_entity' and event.get('cardId')=='CFM_621t5':
            tags = event['tags']
            potion = tags.get('313')
            if (tags.get('1284')==131327 and tags.get('49')==6 and potion in mapping
                    and tags.get('50')==obs.tag(potion,50)
                    and obs.entities.get(potion,{}).get('cardId')=='JAIL_504t3p'
                    and any(obs.tag(potion,tag)==41587 for tag in (471,472))
                    and staged and staged[-1] and staged[-1][0]['source']==potion):
                potion_freeze_parts[event['entity']] = potion
        if op == 'full_entity' and event.get('tags', {}).get('1284') in (118620, 127068):
            tags = event['tags']
            creator = tags.get('313')
            source = obs.entities.get(creator, {}).get('cardId')
            if (creator in mapping and tags.get('49') == 1
                    and ((source == 'DINO_422' and tags.get('1254') == creator and tags.get('1284') == 118620)
                         or (source == 'CAP_806' and tags.get('1284') == 127068 and tags.get('50') == obs.tag(creator, 50)))):
                forced_children[event['entity']] = (creator, source)
        if op == 'full_entity' and event.get('cardId') == 'TLC_249':
            tags = event['tags']
            creator = tags.get('313')
            if (creator in mapping and tags.get('49') == 1 and tags.get('1284') == 120344
                    and obs.entities.get(creator, {}).get('cardId') == 'TLC_482'
                    and tags.get('50') == obs.tag(creator, 50)):
                slagclaw_summons[creator] += 1
                slagclaw_children[event['entity']] = (mapping[creator], slagclaw_summons[creator])
        if op == 'full_entity' and event.get('cardId') == 'BE_734':
            tags = event['tags']
            creator = tags.get('313')
            if (creator in mapping and tags.get('1284') == 130815 and tags.get('1254') == creator
                    and tags.get('49') == 1 and tags.get('50') == obs.tag(creator, 50)
                    and obs.entities.get(creator, {}).get('cardId') == 'BE_734'):
                ooze_copies[event['entity']] = creator
        if op == 'block_start':
            missile_trigger = (event['blockType'] == 5
                               and obs.entities.get(event['source'], {}).get('cardId') in trigger_missiles)
            forced_attack=event['blockType']==1 and (event['source'] in forced_children or
                obs.entities.get(event['source'],{}).get('cardId') in ('RLK_720','BE_999','EDR_453') and len(staged)>0)
            death_source = obs.entities.get(event['source'], {}).get('cardId')
            death_hits = event['blockType'] == 5 and (
                event.get('triggerKeyword') == 4533 and death_source in ('TLC_249', 'BE_550')
                or event.get('triggerKeyword') == 217 and death_source in ({'TLC_401'} | soletos))
            effect = (event, []) if event['blockType'] == 3 or missile_trigger or forced_attack or death_hits else None
            staged.append(effect)
            if effect is not None:
                groups.append(effect)
        elif op == 'block_end' and staged:
            staged.pop()
        elif (op=='tag_change' and event.get('tag')==260 and event.get('value')==1
                and not event.get('definitionChange') and staged and staged[-1]
                and staged[-1][0]['source'] in potion_freeze_parts):
            staged[-1][1].append(event['entity'])
        elif (op=='tag_change' and event.get('entity')==obs.game and event.get('tag')==37 and event['value']>0
              and staged and staged[-1] is not None and staged[-1][0]['blockType']==1
              and not staged[-1][1]):
            staged[-1][1].append(event['value'])
        elif op=='hide_entity' and staged and staged[-1] is not None and event.get('zone')==3:
            hidden_hand.add((staged[-1][0]['index'],event['entity']))
        elif (op=='tag_change' and staged and staged[-1] is not None and event.get('tag')==50
              and (staged[-1][0]['index'],event['entity']) in hidden_hand
              and obs.entities.get(staged[-1][0]['source'],{}).get('cardId')=='CAP_405t3'
              and event['value']==obs.tag(staged[-1][0]['source'],50)):
            staged[-1][1].append(event['entity'])
        elif (op=='tag_change' and staged and staged[-1] is not None and event.get('tag')==2747
              and event['value']==staged[-1][0]['source']
              and obs.entities.get(event['value'],{}).get('cardId') in ('CORE_RLK_087','BE_554')):
            staged[-1][1].append(event['entity'])
        elif (op == 'xml_MetaData' and staged and staged[-1] is not None and staged[-1][0]['blockType'] != 1
              and obs.entities.get(staged[-1][0]['source'],{}).get('cardId') != 'BE_554'
              and (event.get('raw', {}).get('attributes', {}).get('meta') == '1'
                   or re.match(r'<MetaData\b[^>]*\bmeta="1"',event.get('xml','')))):
            targets = re.findall(r'<Info\b[^>]*\bentity="(\d+)"', event.get('xml', ''))
            staged[-1][1].extend(map(int, targets))
    evidence = []
    for row in packets:
        tags = row.get('tags', {})
        source, target = tags.get('313'), tags.get('40')
        source_card = obs.entities.get(source, {}).get('cardId', '')
        if (row['op'] == 'show_entity' and row.get('cardId') == 'CATA_550e1'
                and tags.get('1284') == 127990 and tags.get('202') == 6
                and source_card in ('CATA_550t', 'CATA_550t1', 'CATA_550t2', 'CATA_550t3', 'CATA_550t4')
                and source in mapping and target in mapping and source != target
                and tags.get('50') == obs.tag(source, 50) == obs.tag(target, 50)
                and any(p['op'] == 'block_start' and p['source'] == source and p['blockType'] == 5
                        and p['index'] < row['index'] for p in packets)):
            evidence.append(dict(source=mapping[source], sourceCard=aliases.get(source_card, source_card),
                                 results=[mapping[target]]))
    curses = {}
    for row in packets:
        tags = row.get('tags', {})
        creator, target = tags.get('313'), tags.get('40')
        if (row['op']=='show_entity' and row.get('cardId')=='BE_287e2'
                and tags.get('1284')==130341 and tags.get('49')==6
                and creator in mapping and obs.entities.get(creator,{}).get('cardId')=='BE_287'
                and tags.get('50')==obs.tag(creator,50)!=obs.tag(target,50)
                and obs.kind(target) in (3,4)):
            curses.setdefault(creator,{})[row['entity']]=target
    for creator, actors in curses.items():
        if all(target in mapping for target in actors.values()):
            evidence.extend(dict(source=mapping[creator],sourceCard='BE_287',results=[mapping[target]])
                            for target in actors.values())
    for row in packets:
        tags = row.get('tags', {})
        creator, recipient = tags.get('313'), tags.get('40')
        if (row['op'] in ('full_entity','show_entity') and tags.get('1284')==118223
                and tags.get('202')==6 and creator in mapping and recipient in mapping
                and obs.entities.get(creator,{}).get('cardId')=='TLC_244'
                and tags.get('50')==obs.tag(creator,50)!=obs.tag(recipient,50)
                and obs.kind(recipient)==4):
            evidence.append(dict(source=mapping[creator],sourceCard='TLC_244',results=[mapping[recipient]]))
    ooze_copy_counts = Counter(ooze_copies.values())
    for effect, targets in groups:
        eid = effect['source']
        cid = obs.entities.get(eid, {}).get('cardId')
        if eid in potion_freeze_parts:
            potion = potion_freeze_parts[eid]
            if len(targets)==1 and targets[0] in mapping and obs.kind(targets[0])==4 and obs.tag(targets[0],50)!=obs.tag(potion,50):
                evidence.append(dict(source=mapping[potion], sourceCard='JAIL_504t3p', results=[mapping[targets[0]]]))
            continue
        if effect['blockType'] == 1 and eid in forced_children:
            if len(targets) == 1 and targets[0] in mapping:
                creator, source = forced_children[eid]
                evidence.append(dict(source=mapping[creator], sourceCard=source, results=[mapping[targets[0]]]))
            continue
        if cid == 'TLC_249' and eid in slagclaw_children:
            parent, ordinal = slagclaw_children[eid]
            if effect.get('triggerKeyword') == 4533 and len(targets) == 2 and all(t in mapping for t in targets):
                evidence.extend(dict(source=0, sourceCard=cid, sourceParent=parent, sourceOrdinal=ordinal,
                                     results=[mapping[target]]) for target in targets)
            continue
        if cid=='CAP_405t3':
            part=eid
            eid=obs.tag(part,313)
            cid=obs.entities.get(eid,{}).get('cardId')
            if (cid in TRIALS and eid in mapping and obs.tag(part,50)==obs.tag(eid,50)
                    and len(targets)==1 and targets[0] in mapping):
                evidence.append(dict(source=mapping[eid],sourceCard=cid,results=[mapping[targets[0]]]))
            continue
        if cid=='BE_223' and len(targets)==1 and targets[0] in mapping:
            parent = obs.tag(eid,313)
            if obs.entities.get(parent,{}).get('cardId')=='BE_223e':
                eid = obs.tag(parent,313)
            if eid in mapping and obs.entities.get(eid,{}).get('cardId')=='BE_223':
                evidence.append(dict(source=mapping[eid],sourceCard=cid,results=[mapping[targets[0]]]))
            continue
        if cid=='TIME_441' and effect['blockType']==3 and eid in mapping:
            selected = list(dict.fromkeys(targets))
            if len(selected)==2 and all(target in mapping for target in selected):
                evidence.append(dict(source=mapping[eid],sourceCard=cid,results=[mapping[target] for target in selected]))
            continue
        if cid == 'EDR_453' and effect['blockType'] == 1 and eid in mapping:
            confirmed = any(row['op'] == 'block_start' and row['source'] == eid
                            and row.get('triggerKeyword') == 32 and row['index'] < effect['index']
                            for row in packets)
            if confirmed and len(targets) == 1 and targets[0] in mapping:
                evidence.append(dict(source=mapping[eid], sourceCard=cid, results=[mapping[targets[0]]]))
            continue
        if cid == 'TLC_401' and effect.get('triggerKeyword') == 217 and eid in mapping:
            if len(targets) == len(set(targets)) == 3 and all(t in mapping for t in targets):
                evidence.append(dict(source=mapping[eid], sourceCard=cid, results=[mapping[t] for t in targets]))
            continue
        wrath = cid=='BE_013' and effect.get('subOption')==0
        if (cid not in split | {'CATA_485','TIME_855','CORE_RLK_087','RLK_720','BE_999'} and not wrath) or eid not in mapping or not targets:
            continue
        if cid in ('TLC_249', 'BE_550') and (effect.get('triggerKeyword') != 4533
                                                or len(targets) != (2 if cid == 'TLC_249' else 1)):
            continue
        if cid in ('CORE_RLK_087','RLK_720','BE_999') and len(targets)!=1:
            continue
        if cid=='CORE_RLK_505' and (effect['blockType']!=3 or not 1<=len(targets)<=5
                or any(obs.tag(target,50)==obs.tag(eid,50) for target in targets)):
            continue
        if cid=='BE_554' and (effect['blockType']!=3 or not 1<=len(targets)<=2
                or any(obs.kind(target)!=4 or obs.tag(target,50)==obs.tag(eid,50) for target in targets)):
            continue
        if cid=='MEND_302' and (effect['blockType']!=3 or len(targets) not in (3,6)
                or any(obs.tag(target,50)==obs.tag(eid,50) for target in targets)):
            continue
        if cid=='TIME_001' and (effect['blockType']!=3 or len(targets) not in (3,6)
                or any(obs.kind(target) not in (3,4) or obs.tag(target,50)!=3-obs.tag(eid,50)
                       for target in targets)):
            continue
        if cid == 'FIR_953' and (effect.get('triggerKeyword') != 4533
                or any(obs.kind(target) not in (3,4) or obs.tag(target,50) == obs.tag(eid,50)
                       for target in targets)):
            continue
        if cid == 'BE_183' and (effect['blockType'] != 3 or len(targets) < 8
                or any(obs.kind(target) not in (3,4) or obs.tag(target,50) != 3-obs.tag(eid,50)
                       for target in targets)):
            continue
        if cid in soletos and (effect.get('triggerKeyword')!=217 or len(targets)!=1):
            continue
        if cid in ('TIME_855','CATA_485'):
            if targets[0] != effect.get('target') or len(targets) not in ((2,3) if cid=='TIME_855' else (2,)):
                continue
            samples = [targets[1:]]
        else:
            samples = [[target] for target in targets]
        if cid == 'FIR_902' and effect.get('triggerKeyword') == 4533 and any(t not in mapping for t in targets):
            if all(t in mapping or t in ooze_copies and ooze_copy_counts[ooze_copies[t]] == 1 for t in targets):
                for target in targets:
                    evidence.append(dict(source=mapping[eid], sourceCard=cid, results=[mapping.get(target,0)],
                        **({'targetCopyParent':mapping[ooze_copies[target]]} if target not in mapping else {})))
            continue
        if all(target in mapping for sample in samples for target in sample):
            evidence.extend(dict(source=mapping[eid],sourceCard=aliases.get(cid,cid),
                                 results=[mapping[target] for target in sample]) for sample in samples)
    return evidence


def recorded_agent_hand_target(action, packets, obs, native_before, engine_before, engine_after,
                               mapping, aliases, observer, engine_source):
    """Bind an anonymous hand entity using the Agent's source-scoped physical receipt."""
    player, source, target = action['player'], action['source'], action.get('target')
    hidden = obs.entities.get(target, {})
    if (action.get('cardId') != 'CATA_200' or player == observer or not hidden.get('hidden')
            or hidden.get('cardId') or obs.tag(target,49) != 3 or obs.tag(target,50) != player):
        return None
    native = native_before['players'][player-1]['hand']
    slots = {card['entity']:obs.tag(card['entity'],263) for card in native}
    if (list(slots.values()) != list(range(1,len(native)+1))
            or source not in slots or not target or target==source or target not in slots):
        return None
    opening = next((row for row in packets if row['index']==action['event']), {})
    if (opening.get('op'),opening.get('blockType'),opening.get('source'),opening.get('target')) != (
            'block_start',7,source,target):
        return None
    stack, casts, marks = [], [], []
    remaining = [card for card in native if card['entity']!=source]
    remaining_ids = [card['entity'] for card in remaining]
    for row in packets:
        if row['index'] > action['root_end']:
            break
        op, entity = row['op'], row.get('entity')
        if op=='block_start':
            stack.append(row)
            if len(stack)==2 and row['blockType']==3 and row['source']==source:
                if row.get('target')!=target or [slots[eid] for eid in remaining_ids]!=list(range(1,len(native))):
                    return None
                casts.append(row['index'])
        elif op=='block_end' and stack:
            stack.pop()
        elif op=='tag_change' and entity in remaining_ids:
            if row['tag']==49 and row['value']!=3:
                return None
            if row['tag']==263:
                slots[entity]=row['value']
            if row['tag']==385 and row['value']==source and len(stack)==2 and stack[-1]['index'] in casts:
                if entity!=target:
                    return None
                marks.append(row['index'])
        elif op in ('full_entity','show_entity','change_entity'):
            tags = row.get('tags',{})
            if tags.get('49')==3 and tags.get('50')==player:
                return None
    if len(casts)!=1 or len(marks)!=1:
        return None
    engine = engine_before['players'][player-1]['hand']
    actual = engine_after['players'][player-1]['hand']
    runtime_ids = [card['entity'] for card in actual]
    if (len(engine)!=len(native) or engine[slots[source]-1]['entity']!=engine_source
            or [card['entity'] for card in engine if card['entity']!=engine_source]!=runtime_ids
            or len(actual)!=len(remaining)):
        return None
    recorded_choices = [card['entity'] for card in (engine_after.get('choice') or {}).get('cards',())]
    if len(recorded_choices)!=len(runtime_ids) or set(recorded_choices)!=set(runtime_ids):
        return None
    bound_entities = {runtime:eid for eid,runtime in mapping.items()}
    for card, candidate in zip(remaining,actual):
        eid, runtime = card['entity'], candidate['entity']
        if (mapping.get(eid,runtime)!=runtime or bound_entities.get(runtime,eid)!=eid
                or card['id'] and aliases.get(card['id'],card['id'])!=candidate['id']):
            return None
    return dict(native_target=target, runtime_target=runtime_ids[slots[target]-1], target_slot=slots[target],
                power_event=casts[0], transformation_event=marks[0])


def recorded_hand_shuffle(action, packets, before, obs, mapping):
    source = action.get('source')
    if (action.get('cardId')!='JAIL_852' or source not in mapping
            or not any(row['op']=='block_start' and row['blockType']==3 and row['source']==source
                       for row in packets)):
        return None
    first = action['player'] - 1
    order = (first, 1-first)
    offered = [[card['entity'] for card in before['players'][i]['hand'] if card['entity']!=source] for i in order]
    after = obs.view()['players']
    shuffled = [[card['entity'] for card in after[i]['hand']] for i in order]
    old, new = sum(offered, []), sum(shuffled, [])
    if (not all(offered) or list(map(len,offered))!=list(map(len,shuffled))
            or set(old)!=set(new) or len(set(new))!=len(new) or any(eid not in mapping for eid in new)):
        return None
    return dict(source=mapping[source], sourceCard='JAIL_852', results=[mapping[eid] for eid in new])


def recorded_aura_installs(action, packets, obs, mapping):
    source=action.get('source')
    if action.get('cardId')!='TIME_009' or source not in mapping:
        return None
    effects = [row for row in packets if row['op']=='block_start' and row['blockType']==3 and row['source']==source]
    if len(effects)!=1:
        return None
    aura_rows = [row for row in packets if effects[0]['index']<row['index']<=action['root_end']
                 and row['op']=='show_entity' and row['tags'].get('49')==7
                 and row['tags'].get('50')==action['player'] and obs.tag(row['entity'],49)==2]
    if (not 0<len(aura_rows)<=5 or len({row['cardId'] for row in aura_rows})!=len(aura_rows)
            or any(row['entity'] not in mapping for row in aura_rows)):
        return None
    return dict(source=mapping[source],sourceCard='TIME_009',results=[mapping[row['entity']] for row in aura_rows])


def random_generated_replacements(obs, state, diffs, effects, mapping, born, native_before, engine_before):
    slots = {field.rsplit('.', 1)[0] for field, _, _ in diffs
             if field.endswith('.id') and len(field.split('.')) == 4
             and field.split('.')[1] in ('hand', 'field')}
    if not slots or any(field.rsplit('.', 1)[0] not in slots for field, _, _ in diffs):
        return []
    native = {str(side['playerId']): side for side in obs.view()['players']}
    actual = {str(i): side for i, side in enumerate(state['players'], 1)}
    records = []
    for slot in sorted(slots):
        side, zone, offset = slot.split('.')
        left = native[side][zone][int(offset)]
        right = [c for c in actual[side][zone] if c][int(offset)]
        source = obs.tag(left['entity'], 313)
        creator = obs.entities.get(source, {}).get('cardId')
        runtime_source = right.get('displayedCreator') or 0
        if (left['entity'] not in born or left['entity'] in native_before or right['entity'] in engine_before
                or not left['id'] or not right['id'] or source == 0 or mapping.get(source) != runtime_source
                or creator not in RANDOM_RESULT_SOURCES or RANDOM_RESULT_SOURCES[creator][0]!=zone
                or RANDOM_RESULT_SOURCES[creator][1] not in (None,left['type'])
                or (creator!='BE_264' and left['type']!=right['type'])):
            return []
        # A reborn Soothsayer may share the same creator tag as its
        # random summon. Only base-cost-six outputs belong to the random pool.
        if creator in RESULT_SUMMON_COSTS:
            base_cost=RESULT_SUMMON_COSTS[creator]
            native_cost=PATCHED_POOL_COSTS.get(left['id'],obs.definition(left['entity']).get('cost'))
            if native_cost!=base_cost or right.get('baseCost')!=base_cost:
                return []
        if creator=='FIR_907' and obs.definition(left['entity']).get('cost')!=right.get('baseCost'):
            return []
        records.append(dict(slot=slot, entity=left['entity'], replay=left['id'], engine=right['id'], source=creator))
    entities = {x['entity'] for x in records}
    if any(e['entity'] not in entities for e in effects):
        return []
    return records


def random_filtered_draw(draws, obs, before, state, diffs, effects, cards):
    if effects or not any(field.endswith('.id') for field,_,_ in diffs):
        return []
    slots={field.rsplit('.',1)[0] for field,_,_ in diffs}
    if any(len(slot.split('.'))!=3 or '.hand.' not in slot for slot in slots):
        return []
    observed={(row['owner'],row['entity']):row.get('recipe')
              for row in draws if row.get('mode')=='filtered'}
    native={p['playerId']:p['hand'] for p in obs.view()['players']}
    proof=[]
    for slot in sorted(slots):
        side, _, idx=slot.split('.')
        side,idx=int(side),int(idx)
        left,right=native[side][idx],state['players'][side-1]['hand'][idx]
        old_deck=before['players'][side-1].get('verificationDeck') or []
        source=observed.get((side,left['entity']))
        if not source or right['entity'] not in old_deck:
            return []
        if source=='TIME_875t1':
            if any(cards.get(card['id'],{}).get('rarity')!='LEGENDARY' for card in (left,right)):
                return []
        else:
            expected_type={'BE_EVENT_100':'MINION','BE_EVENT_101':'SPELL','TIME_750':'MINION',
                           'BE_208':'MINION'}.get(source)
            # Dread Raptor also requires Deathrattle and an eligible deck cost.
            # Without that native deck state, a type match cannot prove a random split.
            if expected_type is None or left['type']!=expected_type or right['type']!=expected_type:
                return []
        proof.append(dict(source=source,slot=slot,replay=left['id'],engine=right['id'],physical_deck_moves=True))
    return proof


def recorded_scarlet_deck(packets, obs, mapping, reveals, events, positions, cuts_at):
    """Witness the deck condition through the Bruiser's own generated physical card."""
    stack = []
    result = []
    for row in packets:
        if row['op']=='block_start':
            stack.append(row)
        elif row['op']=='block_end' and stack:
            stack.pop()
        elif row['op']=='full_entity' and len(stack)>=2:
            src=stack[-1]['source']
            if (stack[-1]['blockType']!=5 or stack[-2]['source']!=src or stack[-2]['blockType']!=5
                    or src not in mapping or obs.entities.get(src,{}).get('cardId')!='JAIL_328'
                    or row['tags'].get('49')!=3 or row['tags'].get('50')!=obs.tag(src,50)):
                continue
            # The recorder sees the generated face on FULL_ENTITY itself. This
            # branch is only supplied to the post-action random-outcome verifier.
            tags=row['tags']
            if (row.get('cardId') and stack[-2].get('triggerKeyword')==217
                    and stack[-1].get('triggerKeyword')==4533 and tags.get('313')==src
                    and tags.get('1284')==126618 and tags.get('263',0)>0):
                result.append(dict(source=mapping[src],sourceCard='JAIL_328',recipeDbfId=126618,
                                   result=row['cardId']))
                continue
            reveal=reveals.get(row['entity'])
            if not reveal or reveal['evidence_event']<=cuts_at:
                continue
            position=bisect_left(positions,reveal['evidence_event'])
            tags=events[position].get('tags',{})
            if (tags.get('313')==src and tags.get('1284')==126618 and tags.get('50')==obs.tag(src,50)
                    and not any(change['op']=='change_entity' and change.get('entity')==row['entity']
                                for change in events[bisect_right(positions,row['index']):position])):
                result.append(dict(source=mapping[src],sourceCard='JAIL_328',recipeDbfId=126618,
                                   result=reveal['cardId']))
    return result[0] if len(result)==1 else None


def opaque_scarlet_reward(packets, obs, owner, diffs, effects):
    """Find a source-bound hidden hand grant without supplying a card or a pool result."""
    if effects or owner not in (1, 2):
        return None
    controller = 3 - owner
    counts = [(native, actual) for field, native, actual in diffs if field == f'{controller}.handCount']
    if len(counts) != 1:
        return None
    native, actual = counts[0]
    if native != actual + 1 or not 1 <= native <= 10:
        return None
    stack = []
    births = {}
    provenance = {}
    for row in packets:
        op = row['op']
        if op == 'block_start':
            stack.append(row)
        elif op == 'block_end' and stack:
            stack.pop()
        if len(stack) < 2:
            continue
        outer, reward = stack[-2:]
        source = reward.get('source')
        if (outer.get('source') != source or outer.get('blockType') != 5 or reward.get('blockType') != 5
                or outer.get('triggerKeyword') != 217 or reward.get('triggerKeyword') != 4533):
            continue
        actor = obs.entities.get(source, {})
        if actor.get('cardId') != 'JAIL_328' or actor.get('hidden') or obs.tag(source, 50) != controller:
            continue
        entity = row.get('entity')
        if op == 'full_entity' and row['tags'].get('49') == 3 and row['tags'].get('50') == controller:
            births[entity] = (row, source, outer['index'], reward['index'])
        elif op == 'tag_change' and row.get('tag') == 385 and row.get('value') == source:
            provenance[entity] = (row['index'], reward['index'])
    if len(births) != 1:
        return None
    entity, (birth, source, trigger, reward) = next(iter(births.items()))
    link = provenance.get(entity)
    if (birth.get('cardId') or birth['tags'].get('263') != native or link is None
            or link[1] != reward or link[0] <= birth['index']
            or obs.tag(entity, 49) != 3 or obs.tag(entity, 50) != controller
            or obs.tag(entity, 263) != native or not obs.entities[entity]['hidden']):
        return None
    return dict(kind='opaque_scarlet_hand_reward', source=source, owner=controller, reward_entity=entity,
                deathrattle_event=trigger, reward_event=reward, birth_event=birth['index'],
                source_link_event=link[0], hand_slot=native, recorded_hand_count=native,
                simulated_hand_count=actual, missing='reward identity and eligible pool membership')


def witnessed_ursol_capture(action, packets, obs, owner, starting_hand, diffs, effects, cards):
    if (effects or len(diffs) != 1 or not starting_hand or action.get('cardId') != 'EDR_259'
            or action['player'] == owner):
        return None
    source, controller = action['source'], action['player']
    field, observed, _ = diffs[0]
    if not field.startswith(f'{controller}.publicObjectives.') or not field.endswith('.cost'):
        return None
    departed = [entity for entity in starting_hand if entity != source and obs.tag(entity, 49) != 3]
    if len(departed) != 1:
        return None
    original = departed[0]
    if (obs.tag(original, 49) != 6 or obs.tag(original, 50) != controller
            or not obs.entities[original]['hidden']
            or obs.view()['players'][controller - 1]['handCount'] != len(starting_hand) - 2):
        return None
    births = {row['entity'] for row in packets if row['op'] == 'full_entity'}
    actors = [entity for entity in births if obs.entities.get(entity, {}).get('cardId') == 'EDR_259e1'
              and obs.tag(entity, 313) == source and obs.tag(entity, 1284) == 114868
              and obs.tag(entity, 50) == controller and obs.tag(entity, 49) == 7]
    if len(actors) != 1:
        return None
    aura = actors[0]
    copy = obs.tag(aura, 2)
    captures = [row for row in packets if row.get('entity') == copy and row.get('cardId')
                and row['op'] in ('full_entity', 'show_entity') and row['tags'].get('313') == source
                and row['tags'].get('1284') == 114868 and row['tags'].get('50') == controller
                and row['tags'].get('49') == 6 and row['tags'].get('202') == 5]
    if copy not in births or len(captures) != 1:
        return None
    receipt = captures[0]
    card = receipt['cardId']
    copy_cost = receipt['tags'].get('48')
    if (cards.get(card, {}).get('cost') != observed or obs.tag(aura, 48) != observed
            or not isinstance(copy_cost, int) or copy_cost < 0 or obs.tag(aura, 3) != 3):
        return None
    return dict(kind='ursol_captured_hidden_spell', source=source, owner=controller, original=original,
                payload=copy, aura=aura, card=card, copy_cost=copy_cost, printed_cost=observed,
                capture_event=receipt['index'])


def recorded_detective_side(action, events, positions):
    if action.get('cardId') != 'JAIL_452' or action['action'].get('branch') is not None:
        return None
    actor = action['source']
    packets = events[bisect_right(positions, action['event']):bisect_right(positions, action['root_end'])]
    placement = next((row for row in packets
                      if row['op'] == 'show_entity' and row['entity'] == actor
                      and row.get('cardId') == 'JAIL_452' and row['tags'].get('49') == 1
                      and row['tags'].get('50') in (1, 2)), None)
    if not placement:
        # For already revealed minions, native sends the controller and zone
        # transition without a second SHOW_ENTITY. Read it before battlecries.
        controller = action['player']
        for row in packets:
            if row['op'] in ('block_start', 'sub_spell_start'):
                break
            if row['op'] != 'tag_change' or row['entity'] != actor:
                continue
            if row['tag'] == 50 and row['value'] in (1, 2):
                controller = row['value']
            if row['tag'] == 49 and row['value'] == 1:
                return int(controller != action['player'])
        return None
    return int(placement['tags']['50'] != action['player'])


def recorded_stadium_weapons(action, packets, obs, mapping, cards, aliases):
    maker, player = action.get('source'), action['player']
    if action.get('cardId') != 'TIME_034' or maker not in mapping:
        return []
    equipped = []
    for row in packets:
        tags = row.get('tags', {})
        old = obs.entities.get(row.get('entity'), {}).get('tags', {})
        if (row['op'] == 'full_entity' and cards.get(row.get('cardId'), {}).get('type') == 'WEAPON'
                and tags.get('313') == maker and tags.get('1284') == 120503
                and old.get('313') == maker and old.get('50') == tags.get('50')
                and obs.pending_stadium_weapon(row['entity'])):
            equipped.append(row)
    if ([row['tags'].get('50') for row in equipped] != [player, 3-player]
            or len({row['entity'] for row in equipped}) != 2):
        return []
    return [dict(source=mapping[maker], sourceCard='TIME_034', recipeDbfId=120503,
                 result=aliases.get(row['cardId'],row['cardId'])) for row in equipped]


def opaque_dark_gift_choice(action, packets, waiting, mapping, post):
    recipe = {'EDR_856':115139, 'FIR_939':115688, 'EDR_528':115088}.get(action.get('cardId'))
    source = action.get('source')
    if (not recipe or waiting.get('kind')!='discover'
            or waiting.get('verificationDarkGiftParent')!=mapping.get(source,source)
            or waiting.get('player')!=action['player']+1):
        return None
    children = [row for row in packets if row['op']=='show_entity' and row.get('cardId')=='EDR_102t'
                and row['tags'].get('313')==source and row['tags'].get('1284')==recipe
                and row['tags'].get('50')==action['player']]
    if len(children)!=1:
        return None
    carrier = children[0]['entity']
    gifts = [row for row in packets if row['op']=='show_entity' and row.get('cardId','').startswith('EDR_100t')
             and row['tags'].get('313')==carrier and row['tags'].get('1284')==115323
             and row['tags'].get('50')==action['player']]
    if len(gifts)!=1 or any(row['op']=='entity_choices' and row['control'].get('source') in (source,carrier)
                            for row in packets):
        return None
    return dict(kind='dark_gift_offer_not_recorded',source=source,recipe=recipe,
                gift=gifts[0]['cardId'],pre_checkpoint=action['pre'],post_checkpoint=post)


def opaque_deck_choice(action, packets, obs, state, mapping, placeholders, owner, aliases, post):
    """Separate a choice manufactured solely by unknown deck fixtures from a rules mismatch."""
    source = action.get('source')
    waiting = state['choice']
    if (action.get('cardId') != 'EDR_856' or waiting.get('kind') != 'discover'
            or waiting.get('verificationDarkGiftParent') != mapping.get(source, source)
            or waiting.get('player') != action['player']+1):
        return None
    offered = {card['entity'] for card in waiting['cards']}
    hidden = {mapping.get(eid, eid) for eid in placeholders
              if obs.tag(eid, 49) == 2 and obs.tag(eid, 50) == action['player']
              and obs.entities[eid]['hidden']}
    if not offered or not offered <= hidden or any(
            row['op'] in ('entity_choices', 'entities_chosen') for row in packets):
        return None
    carriers = [row for row in packets if row['op'] in ('full_entity', 'show_entity')
                and row.get('cardId') == 'EDR_102t' and row['tags'].get('313') == source
                and row['tags'].get('1284') == 115139 and row['tags'].get('50') == action['player']]
    if not carriers:
        blocks = []
        for row in packets:
            if row['op'] == 'block_start':
                blocks.append(row)
            elif row['op'] == 'block_end' and blocks:
                blocks.pop()
            elif (row['op'] == 'full_entity' and not row.get('cardId') and blocks
                  and blocks[-1]['source'] == source and blocks[-1]['blockType'] == 3
                  and row['tags'].get('49') == 6 and row['tags'].get('50') == action['player']
                  and row['tags'].keys() <= {'49', '50', '53'}):
                carriers.append(row)
    if not carriers or len({row['entity'] for row in carriers}) != 1:
        return None
    diffs, attachments = observed_step(obs, state, owner, mapping.copy(), aliases)
    if diffs or attachments:
        return None
    return dict(kind='opaque_deck_fixture_choice', source=source, carrier=carriers[0]['entity'],
                hidden_candidate_count=len(offered), pre_checkpoint=action['pre'], post_checkpoint=post)


def opaque_secret_play(action, obs, reveals, events, positions):
    source = action.get('source')
    actor = obs.entities.get(source, {})
    if (action['action']['kind'] != 'play' or source in reveals or actor.get('cardId')
            or not actor.get('hidden') or obs.tag(source, 49) != 3):
        return None
    packets = events[bisect_right(positions, action['event']):bisect_right(positions, action['root_end'])]
    tags = {row['tag']: row['value'] for row in packets
            if row['op'] == 'tag_change' and row['entity'] == source}
    if tags.get(219) == 1 and tags.get(49) == 7:
        return dict(kind='unrevealed_secret_identity', entity=source,
                    creator=obs.tag(source, 385), evidence_event=action['event'])
    return None


def recorded_vyranoth_layers(events):
    """Bind hidden deck stat attachments to their public draw in the same block."""
    forms = {'CATA_213e': ('CATA_213', 123151), 'CATA_213e2': ('CATA_213', 123151),
             'BE_856e': ('BE_856', 129937), 'DINO_421e': ('DINO_421', 118617),
             'TIME_609t2e': ('TIME_609t2', 119706), 'BE_090e1': ('BE_090t3', 130671)}
    stack, entities, born, draws, result = [], {}, {}, {}, {}
    epoch = 0
    for packet in events:
        op, event = packet['op'], packet['index']
        if op in ('create_game', 'reset_game'):
            epoch += int(op == 'reset_game')
            stack.clear()
            entities.clear()
            born.clear()
            draws.clear()
        elif op == 'block_start':
            source = packet['source']
            row = entities.get(source, {})
            if stack and stack[-1].get('card') == 'CATA_213':
                stack[-1]['allocation_nested'] = True
            frame = dict(source=source, event=event)
            deathrattle = (len(stack) > 0 and stack[-1]['source'] == source and stack[-1]['deathrattle']
                           and packet['blockType'] == 5 and packet.get('triggerKeyword') == 4533)
            frame['deathrattle'] = packet['blockType'] == 5 and packet.get('triggerKeyword') == 217
            if (packet['blockType'] == 3 and row.get('id') in ('CATA_213', 'BE_856', 'TIME_609t2')
                    or ((packet['blockType'], packet.get('triggerKeyword'), packet.get('effectIndex')) == (5,2311,2)
                        and row.get('id') == 'BE_090t3')
                    or deathrattle and row.get('id') == 'DINO_421'):
                owner = row.get('owner')
                deck = {eid: card for eid, card in entities.items()
                        if card.get('owner') == owner and card.get('zone') == 2}
                frame.update(owner=owner, deck=set(deck), card=row['id'],
                             minions=sum(card.get('type') == 4 for card in deck.values()),
                             unknown=sum(not card.get('type') for card in deck.values()))
                if row['id'] == 'CATA_213':
                    frame.update(allocation_born=[], allocation_active=[])
            stack.append(frame)
        elif op == 'block_end' and stack:
            closed = stack.pop()
            if closed.get('card') == 'CATA_213' and not closed.get('allocation_nested'):
                born_ids, active_ids = closed['allocation_born'], closed['allocation_active']
                count, extra = divmod(len(born_ids), 2)
                if (count and not extra and born_ids == active_ids and len(set(born_ids)) == len(born_ids)
                        and closed['minions'] <= count <= closed['minions'] + closed['unknown']):
                    closed['recipients'] = count
        elif op in ('full_entity', 'show_entity', 'change_entity', 'tag_change'):
            eid = packet.get('entity')
            if not isinstance(eid, int):
                continue
            card = entities.setdefault(eid, {})
            old_zone = card.get('zone')
            old_entry = card.get('deck_entry', -1)
            tags = packet.get('tags', {})
            if op == 'tag_change':
                tags = {str(packet['tag']): packet['value']}
            if stack and stack[-1].get('card') == 'CATA_213':
                allocation = stack[-1]
                if op == 'full_entity':
                    allocation['allocation_born'].append(eid)
                    if tags.get('49') != 6 or tags.get('50') != allocation['owner']:
                        allocation['allocation_nested'] = True
                elif op == 'tag_change' and tags.get('49') == 1:
                    allocation['allocation_active'].append(eid)
            if op == 'full_entity':
                card.clear()
            if packet.get('cardId'):
                card['id'] = packet['cardId']
            for native, key in (('49', 'zone'), ('50', 'owner'), ('202', 'type')):
                if native in tags:
                    card[key] = tags[native]
            if card.get('zone') == 2 and old_zone != 2:
                card['deck_entry'] = event
            if (op == 'full_entity' and not packet.get('cardId') and tags.get('49') == 6
                    and stack and 'deck' in stack[-1] and tags.get('50') == stack[-1]['owner']):
                born[eid] = (event, stack[-1])
            if (op == 'show_entity' and old_zone == 2 and tags.get('49') == 3
                    and tags.get('202') == 4 and packet.get('cardId')):
                draws[eid] = dict(event=event, scope=tuple(frame['event'] for frame in stack),
                                  deck_entry=old_entry, owner=tags.get('50'))
            if op != 'show_entity' or packet.get('cardId') not in forms or eid not in born:
                continue
            host = tags.get('40')
            draw = draws.get(host)
            first, frame = born[eid]
            definition, asset = forms[packet['cardId']]
            amount = {'DINO_421':3, 'TIME_609t2':1, 'BE_090t3':6}.get(definition, tags.get('2'))
            health = tags.get('3') if definition == 'BE_856' else None
            if (draw and host in frame['deck'] and draw['deck_entry'] < frame['event'] < first < draw['event']
                    and draw['scope'] == tuple(item['event'] for item in stack)
                    and frame['card'] == definition
                    and (tags.get('313'), tags.get('50'), tags.get('1284'), tags.get('202'), tags.get('49')) ==
                        (frame['source'], draw['owner'], asset, 6, 1)
                    and frame['owner'] == draw['owner']
                    and type(amount) is int and 0 <= amount <= 50
                    and (definition in ('CATA_213','DINO_421','TIME_609t2','BE_090t3') and amount > 0
                         or definition == 'BE_856' and type(health) is int and 1 <= health <= 50)):
                key = (epoch, host, draw['event'])
                result.setdefault(key, []).append(dict(card=packet['cardId'], actor=eid, amount=amount,
                    birth=first, reveal=event, source=frame['source'], power=frame['event'],
                    minimum=frame['minions'], maximum=frame['minions']+frame['unknown'],
                    recipient=entities[host].get('id'), owner=draw['owner'], source_face=definition, source_asset=asset))
                if health is not None:
                    result[key][-1]['health'] = health
                if frame.get('recipients') and eid in frame['allocation_born']:
                    result[key][-1].update(eligible_count=frame['recipients'],
                                           allocation_index=frame['allocation_born'].index(eid))
    return result


def vyranoth_allocations(actors):
    groups = {}
    for actor in actors:
        if actor['card'] not in ('CATA_213e','CATA_213e2'):
            return []
        groups.setdefault(actor['power'], []).append(actor)
    result = []
    for power, pair in groups.items():
        pair = sorted(pair, key=lambda r:r['birth'])
        if [r['card'] for r in pair] != ['CATA_213e','CATA_213e2']:
            return []
        attack, health = pair
        count = attack.get('eligible_count')
        if (not count or health.get('eligible_count') != count or attack['allocation_index'] % 2
                or health['allocation_index'] != attack['allocation_index'] + 1):
            return []
        base, remainder = divmod(50,count)
        legal = {base,base + bool(remainder)}
        if attack['amount'] not in legal or health['amount'] not in legal:
            return []
        result.append(dict(power=power, count=count, attack=attack['amount'], health=health['amount']))
    return result


def restore_deck_stat_actors(cp, layers, epoch, lower, upper):
    """Bind a pre-existing hidden actor to its revealed owner in the verifier only."""
    rows = {r['entity']:r for r in cp['entities']}
    restored = []
    for (period, entity, draw_event), actors in layers.items():
        if period != epoch or not lower < draw_event <= upper:
            continue
        host = rows.get(entity)
        if not host or host['tags'].get('49') != 2:
            continue
        vyranoth = [a for a in actors if a['card'] in ('CATA_213e','CATA_213e2')]
        valid_distribution = vyranoth_allocations(vyranoth)
        for receipt in actors:
            if receipt in vyranoth and not valid_distribution:
                continue
            actor = rows.get(receipt['actor'])
            source = rows.get(receipt['source'])
            side = receipt['owner']
            if (not receipt['power'] < receipt['birth'] <= lower < draw_event <= receipt['reveal'] <= upper
                    or not actor or actor.get('cardId') or not actor['hidden']
                    or (actor['tags'].get('49'), actor['tags'].get('50')) != (1,side)
                    or actor['tags'].get('40',entity) != entity or host['tags'].get('50') != side
                    or not source or source.get('cardId') != receipt['source_face']
                    or source['tags'].get('50') != side
                    or (host.get('cardId') or host.get('imputedCardId')) != receipt['recipient']):
                continue
            # Preserve both the checkpoint zone and private identity. The restore
            # bridge builds the witnessed enchant using its normal card script.
            actor['cardId'] = receipt['card']
            actor['hidden'] = False
            actor['tags'].update({'40': entity, '313': receipt['source'], '1284': receipt['source_asset'], '202': 6})
            if receipt['card'] in ('CATA_213e','CATA_213e2','BE_856e'):
                actor['tags']['2'] = receipt['amount']
            if receipt['card'] == 'BE_856e':
                actor['tags']['3'] = receipt['health']
            restored.append(dict(actor=receipt['actor'],host=entity,card=receipt['card'],
                                 source=receipt['source'],birth=receipt['birth'],disclosed=receipt['reveal']))
    return restored


def recorded_vyranoth_draw(action, draws, obs, native_before, before, state, mapping, diffs, effects, layers):
    """Check the public draw and validated stat layers without inferring deck allocation."""
    ordinary = [draw for draw in draws if draw['mode'] == 'ordinary']
    if action['action']['kind'] != 'end_turn' or len(ordinary) != 1 or len(effects) != 1:
        return None
    draw = ordinary[0]
    if (draw['owner'] != 3-action['player'] or draw['mode'] != 'ordinary'
            or not draw.get('exact_last_drawn') or not draw.get('same_block_receipt')):
        return None
    side, entity = draw['owner'], draw['entity']
    actors = layers.get((obs.epoch, entity, draw['event']), [])
    forms = Counter(actor['card'] for actor in actors)
    simple = bool(forms) and forms.keys() <= {'BE_856e','DINO_421e'} and forms['BE_856e'] <= 1
    allocations = [] if simple else vyranoth_allocations(actors)
    if (not simple and not allocations
            or any(actor['birth'] >= action['pre'] or actor['reveal'] > obs.index for actor in actors)):
        return None
    if simple:
        amounts = {}
    else:
        amounts = {'atk':sum(a['attack'] for a in allocations),'maxHealth':sum(a['health'] for a in allocations)}
    native, physical = obs.view()['players'][side-1], mapping.get(entity)
    old, new = before['players'][side-1], state['players'][side-1]
    returns = [row for row in draws if row is not draw]
    picked = {row['entity'] for row in returns}
    if returns:
        if (len(picked) != len(returns) or any(row['mode'] != 'void_return' or row['owner'] != side
                                                  or row['event'] >= draw['event'] for row in returns)
                or any(i not in mapping for i in picked)):
            return None
        moved = {mapping[i] for i in picked}
        if (picked & {c['entity'] for c in native_before['players'][side-1]['hand']}
                or not picked <= {c['entity'] for c in native['hand']}
                or moved & ({c['entity'] for c in old['hand']} | set(old.get('verificationDeck') or [])
                            | set(new.get('verificationDeck') or []))
                or not moved <= {c['entity'] for c in new['hand']}):
            return None
    hand_added = 1 + len(returns)
    if (physical not in (old.get('verificationDeck') or []) or physical in (new.get('verificationDeck') or [])
            or old['deck']-new['deck'] != 1 or new['handCount']-old['handCount'] != hand_added
            or native_before['players'][side-1]['deck']-native['deck'] != 1
            or native['handCount']-native_before['players'][side-1]['handCount'] != hand_added
            or (native['deck'], native['handCount']) != (new['deck'], new['handCount'])):
        return None
    slot = next((i for i, card in enumerate(native['hand']) if card['entity'] == entity), None)
    if slot is None or slot >= len(new['hand']):
        return None
    expected, actual = native['hand'][slot], new['hand'][slot]
    if (expected['type'] != 'MINION' or actual['type'] != 'MINION'
            or physical != actual['entity'] or expected['id'] != actual['id'] or expected['cost'] != actual['cost']):
        return None
    if simple:
        running = {key: actual[key] for key in ('atk','maxHealth')}
        for actor in sorted(actors, key=lambda row: row['birth']):
            if actor['card'] == 'DINO_421e':
                running = {key: value + 3 for key, value in running.items()}
            else:
                if running != {'atk': actor['amount'], 'maxHealth': actor['health']}:
                    return None
                running = {key: value * 2 for key, value in running.items()}
        amounts = {key: running[key] - actual[key] for key in running}
    expected_diffs = [[f'{side}.hand.{slot}.{key}', expected[key], actual[key]]
                      for key in ('atk', 'health', 'maxHealth')]
    if sorted(diffs) != sorted(expected_diffs) or any(
            expected[key]-actual[key] != amounts['atk' if key == 'atk' else 'maxHealth']
            for key in ('atk', 'health', 'maxHealth')):
        return None
    attachment = effects[0]
    active = [(item['id'], item['untilEndOfTurn']) for item in expected['effects']]
    missing = [(tuple(pair), count) for pair, count in attachment['missing']]
    if (attachment['entity'] != entity or attachment['card'] != expected['id'] or attachment['extra']
            or sorted(missing) != sorted(((card, False), count) for card, count in forms.items())
            or any(active.count((card, False)) != count for card, count in forms.items())):
        return None
    if simple:
        return dict(source='BE_856' if forms['BE_856e'] else 'DINO_421',
                    kind='recorded_deck_stat_draw_layers', entity=entity, owner=side,
                    draw_event=draw['event'], actors=actors,
                    verified_hand_count=native['handCount'], verified_deck_count=native['deck'])
    return dict(source='CATA_213', kind='recorded_vyranoth_draw_layers', entity=entity, owner=side,
                draw_event=draw['event'], possible_minion_counts=sorted({a['count'] for a in allocations}),
                validated_allocations=allocations, actors=actors,
                verified_void_returns=returns,
                verified_hand_count=native['handCount'], verified_deck_count=native['deck'])




def opaque_springs_draw(action, draws, obs, before, state, diffs, effects, reveals):
    """A private draw changed the refresh branch while both timelines drew one card."""
    if action.get('cardId')!='BE_251' or action['action']['kind']!='activate' or effects:
        return []
    owner=action['player']
    result=[d for d in draws if d['owner']==owner and d.get('mode')=='ordinary']
    if len(result)!=1 or result[0]['entity'] in reveals or obs.entities.get(result[0]['entity'],{}).get('cardId'):
        return []
    old,new=before['players'][owner-1],state['players'][owner-1]
    if len(diffs)!=1 or diffs[0][0]!=f'{owner}.mana':
        return []
    if (old['deck']-new['deck']!=1 or new['handCount']-old['handCount']!=1
            or diffs[0][2]!=old['mana'] or not 0<diffs[0][1]-diffs[0][2]<=2):
        return []
    return [dict(source='BE_251',kind='hidden_shuffled_draw_refresh',physical_entity=result[0]['entity'])]


def opaque_shatter_trigger(packets, draw, obs):
    parent, owner = draw['entity'], draw['owner']
    if (not draw['same_block_receipt'] or obs.entities.get(parent, {}).get('cardId')
            or obs.tag(parent, 49) != 6 or obs.tag(parent, 50) != owner):
        return None
    for start, header in enumerate(packets):
        if (header['op'] != 'block_start' or header['index'] <= draw['event']
                or (header['blockType'], header['source'], header.get('effectIndex')) != (5, parent, 2)):
            continue
        depth = 1
        rows = []
        for packet in packets[start+1:]:
            depth += (packet['op'] == 'block_start') - (packet['op'] == 'block_end')
            if not depth:
                break
            if depth == 1 and packet['op'] != 'block_end':
                rows.append(packet)
        if depth:
            continue
        departure = [r['index'] for r in rows if r['op'] == 'tag_change'
                     and (r['entity'], r['tag'], r['value']) == (parent, 49, 6)]
        if len(departure) != 1:
            continue
        halves = [r for r in rows if r['op'] == 'full_entity' and r['index'] > departure[0]
                  and not r.get('cardId') and not obs.entities.get(r['entity'], {}).get('cardId')
                  and (r['tags'].get('50'), r['tags'].get('401'), r['tags'].get('4240')) == (owner, 1, 1)
                  and obs.tag(r['entity'], 49) == 3 and obs.tag(r['entity'], 50) == owner]
        if (len(halves) == 2 and halves[0]['entity'] != halves[1]['entity']
                and any(r['op'] == 'tag_change' and r['index'] > halves[1]['index']
                        and (r['entity'], r['tag'], r['value']) == (halves[1]['entity'], 385, parent) for r in rows)):
            return header['index'], [r['entity'] for r in halves]
    return None


def arrival_opaque_spell_draws(action, packets, draws, obs, native_before, before, mapping):
    if action.get('cardId') != 'BE_EVENT_101' or action['action']['kind'] != 'play' or len(draws) != 2:
        return None
    source, owner = action['source'], action['player']
    prior = native_before['players'][owner-1]
    current = obs.view()['players'][owner-1]
    if prior['deck'] - current['deck'] != 2 or current['handCount'] - prior['handCount'] != 2:
        return None
    if source not in mapping or any(
            draw['mode'] != 'filtered' or draw['recipe'] != 'BE_EVENT_101' or draw['source'] != source
            or draw['owner'] != owner or not draw['exact_last_drawn'] or not draw['same_block_receipt']
            or draw['event'] > action['root_end'] or draw['entity'] not in mapping
            or obs.entities.get(draw['entity'], {}).get('cardId') for draw in draws):
        return None
    physical = [mapping[draw['entity']] for draw in draws]
    deck = before['players'][owner-1].get('verificationDeck') or ()
    if len(set(physical)) != 2 or not set(physical) <= set(deck):
        return None
    scoped = [row for row in packets if row['index'] <= action['root_end']]
    splits = [(draw['entity'], witness) for draw in draws
              if (witness := opaque_shatter_trigger(scoped, draw, obs)) is not None]
    if len(splits) != 1:
        return None
    parent, (split_event, halves) = splits[0]
    other = next(draw['entity'] for draw in draws if draw['entity'] != parent)
    if obs.tag(other, 49) != 3 or obs.tag(other, 50) != owner:
        return None
    return dict(kind='arrival_opaque_filtered_shatter', source=source, owner=owner,
                parent=parent, split_event=split_event, halves=halves, draws=draws)


def arrival_opaque_spell_outcome(evidence, outcome, before, mapping, diffs, effects):
    if not outcome.get('recorded') or effects or len(diffs) != 1:
        return None
    owner = evidence['owner']
    field, native, actual = diffs[0]
    if field != f'{owner}.handCount' or native != actual + 1:
        return None
    side = outcome['state']['players'][owner-1]
    deck = set(before['players'][owner-1].get('verificationDeck') or ())
    drawn = {mapping[draw['entity']] for draw in evidence['draws']}
    if (side.get('verificationDeck') is None or set(side['verificationDeck']) != deck - drawn
            or not drawn <= {card['entity'] for card in side['hand']}):
        return None
    return evidence | dict(verified_deck_count=side['deck'], recorded_hand_count=native,
                           simulated_hand_count=actual, missing='definitions of the anonymous Shatter parent and halves')


def opaque_shatter_draw(action, packets, draws, obs, diffs, effects, reveals):
    grove = action.get('cardId') == 'FIR_911'
    operator = action.get('cardId') == 'CAP_004' and action['action']['kind'] == 'attack'
    if effects or not diffs or not (action['action']['kind']=='end_turn' or action.get('cardId')=='BE_251' or grove or operator):
        return None
    if operator:
        source = action['source']
        owner = 3 - obs.tag(source, 50)
        if (obs.tag(source,49) != 4 or len(draws) != 2 or
                any(d['owner'] != owner or d['mode'] != 'ordinary' or not d.get('same_block_receipt')
                    or not d.get('exact_last_drawn') for d in draws)):
            return None
        stack = []
        physical = []
        for row in packets:
            if row['op'] == 'block_start':
                stack.append((row['source'], row['blockType'], row.get('triggerKeyword')))
            elif row['op'] == 'block_end' and stack:
                stack.pop()
            elif (stack and stack[-1] == (source, 5, 217) and row.get('tag') == 2166
                  and row.get('entity') == obs.players.get(owner)):
                physical.append(row['value'])
        if physical != [d['entity'] for d in draws] or len(set(physical)) != 2:
            return None
    if grove:
        source = next((row for row in packets if row['op']=='show_entity'
                       and row['entity']==action['source']), {})
        if (revealed_grove_draw(action,source) != len(draws) or not draws
                or any(row['owner']!=action['player'] or row['mode']!='ordinary'
                       or not row['exact_last_drawn'] or not row['same_block_receipt'] for row in draws)):
            return None
    candidates = [row for row in draws if row['mode']=='ordinary' and row['exact_last_drawn']]
    for draw in candidates:
        parent, owner = draw['entity'], draw['owner']
        allowed = {f'{owner}.handCount', f'{owner}.mana'} if action.get('cardId')=='BE_251' else {f'{owner}.handCount'}
        if ({item[0] for item in diffs} - allowed or
                not any(field==f'{owner}.handCount' and native==actual+1 for field,native,actual in diffs)):
            continue
        if trigger := opaque_shatter_trigger(packets, draw, obs):
            split_event, halves = trigger
            _, recorded_count, simulated_count = next(x for x in diffs if x[0]==f'{owner}.handCount')
            return dict(kind='opaque_shatter_after_draw', parent=parent, halves=halves, split_event=split_event,
                        draw_event=draw['event'], owner=owner, missing='identities of the parent and both halves',
                        recorded_hand_count=recorded_count, simulated_hand_count=simulated_count)
        if parent in reveals:
            continue
        split = next((row for row in packets if row['op']=='sub_spell_start' and row.get('source')==parent
                      and row.get('spellPrefabGuid','').startswith('CATAFX_Shatter_Conceal_Separate_Super:')),None)
        if not split or not draw['event'] < split['index'] or obs.tag(parent,49)!=6 or obs.tag(parent,50)!=owner:
            continue
        close = next((row['index'] for row in packets if row['index']>split['index']
                      and row['op'] in ('block_start','block_end')), None)
        spawn = next((i for i,row in enumerate(packets) if row['index']>split['index']
                      and (close is None or row['index']<close)
                      and row['op']=='sub_spell_start'
                      and row.get('spellPrefabGuid','').startswith('CATAFX_Shattered_Separated_OverrideSpawn_Super:')),None)
        if spawn is None:
            continue
        halves = []
        for row in packets[spawn+1:]:
            if row['op']=='sub_spell_end':
                break
            if (row['op']=='full_entity' and row['entity'] not in reveals and not row.get('cardId')
                    and row['tags'].get('4240')==1
                    and row['tags'].get('50')==owner and obs.tag(row['entity'],49)==3):
                halves.append(row['entity'])
        if len(set(halves))==2:
            return dict(kind='opaque_shatter_after_draw', parent=parent, halves=halves, split_event=split['index'],
                        draw_event=draw['event'], owner=owner, missing='identities of the parent and both halves',
                        recorded_hand_count=next(x[1] for x in diffs if x[0]==f'{owner}.handCount'))
    return None



def opaque_icebelt_draw(action, packets, draws, obs, before, state, diffs, effects, reveals, cards, mapping, aliases):
    if action.get('cardId') != 'BE_270' or not diffs or effects:
        return None
    owner, source = action['player'], action['source']
    if any(not field.startswith(f'{owner}.field.') for field, _, _ in diffs):
        return None
    if (len(draws) != 2 or any(d['owner'] != owner or d['mode'] != 'ordinary' or not d['exact_last_drawn'] for d in draws)):
        return None
    opaque = [d['entity'] for d in draws if d['entity'] not in reveals and not obs.entities.get(d['entity'], {}).get('cardId')]
    if not opaque:
        return None
    summons = [row for row in packets if row['op'] == 'full_entity' and row.get('cardId') == 'CS2_033'
               and row['tags'].get('313') == source and row['tags'].get('50') == owner
               and row['tags'].get('1284') == 129889 and obs.tag(row['entity'], 49) == 1]
    if not summons:
        return None
    # Every discrepant summon must have a preceding, individually recorded draw.
    for i, draw in enumerate(draws):
        boundary = draws[i+1]['event'] if i+1 < len(draws) else float('inf')
        resolved = [s for s in summons if draw['event'] < s['index'] < boundary]
        kind = cards.get(reveals.get(draw['entity'], {}).get('cardId'), {}).get('type')
        if len(resolved) > 1 or kind == 'MINION' and resolved:
            return None
    native = obs.view(verify_hero_powers=True)['players'][owner-1]['field']
    native_summons = {s['entity'] for s in summons}
    existing = {c['entity'] for c in before['players'][owner-1]['field']}
    actual = state['players'][owner-1]['field']
    engine_summons = {c['entity'] for c in actual if c['id'] == 'CS2_033' and c['entity'] not in existing}
    if not len(engine_summons) < len(native_summons) <= len(draws):
        return None
    left = [c for c in native if c['entity'] not in native_summons]
    right = [c for c in actual if c['entity'] not in engine_summons]
    if len(left) != len(right):
        return None
    for a, b in zip(left, right):
        keys = ['cost', 'atk', 'damage', 'armor', 'taunt', 'shield', 'frozen', 'dormant', 'spellpower', 'attacksThisTurn']
        if a['type'] == 'MINION':
            keys.extend(('health', 'maxHealth'))
        elif a['type'] == 'LOCATION':
            keys.append('durability')
        if (aliases.get(a['id'], a['id']) != b['id']
                or mapping.get(a['entity'], b['entity']) != b['entity']
                or any(k in a and a[k] != b.get(k) for k in keys)):
            return None
    return dict(kind='opaque_icebelt_draw_type', physical_draws=opaque, recorded_summons=sorted(native_summons))


def opaque_bola_draw(action, draws, obs, before, state, diffs, effects, reveals):
    # At a verified native draw boundary the branch is public, but the first
    # card's actual cost need not ever be in the opponent's replay.
    if action.get('cardId')!='JAIL_377' or effects or len(diffs)!=2:
        return None
    owner=action['player']
    if (len(draws)!=2 or any(d['owner']!=owner or d['mode']!='ordinary' or not d['exact_last_drawn'] for d in draws)
            or draws[0]['entity'] in reveals or obs.entities.get(draws[0]['entity'],{}).get('cardId')):
        return None
    previous=before['players'][owner-1]
    deck,hand=previous['deck'],previous['handCount']
    observed={(field,native,actual) for field,native,actual in diffs}
    if observed!={(f'{owner}.deck',deck-2,deck-1),(f'{owner}.handCount',hand+1,hand)}:
        return None
    return dict(kind='opaque_holy_bola_cost',first=draws[0]['entity'],second=draws[1]['entity'])


def recorded_curator_draw_targets(action, packets, draws, obs, mapping, state):
    if action.get('cardId')!='CORE_KAR_061' or action['action']['kind']!='play':
        return []
    owner, source = action['player'], action['source']
    reads = [d for d in draws if action['event'] < d['event'] <= action['root_end']]
    if (len(reads)!=3 or source not in mapping or len({d['entity'] for d in reads})!=3
            or any(d['owner']!=owner or not d['exact_last_drawn'] or not d['same_block_receipt'] for d in reads)):
        return []
    deck = state['players'][owner-1].get('verificationDeck') or ()
    if any(obs.tag(d['entity'],49)!=2 or obs.tag(d['entity'],50)!=owner
           or mapping.get(d['entity']) not in deck for d in reads):
        return []
    races = dict(zip((d['event'] for d in reads),(20,24,14)))
    stack, observed = [], []
    for row in packets:
        if row['index']>action['root_end']:
            break
        if row['op']=='block_start':
            stack.append(row)
        elif row['op']=='block_end' and stack:
            stack.pop()
        elif row['index'] in races:
            tags = row.get('tags',{})
            if (len(stack)<2 or stack[1]['blockType']!=3 or stack[1]['source']!=source
                    or row['op']!='show_entity' or not row.get('cardId')
                    or (tags.get('49'),tags.get('50'),tags.get('200'))!=(3,owner,races[row['index']])):
                return []
            observed.append(row['entity'])
    if observed != [d['entity'] for d in reads]:
        return []
    return [dict(source=mapping[source],sourceCard='CORE_KAR_061',results=[mapping[eid]]) for eid in observed]


def recorded_overdraw_backlog_target(action, packets, obs, mapping):
    if action['action']['kind']!='play':
        return None
    owner = action['player']
    grants = [e for e in packets if e['index']<=action['root_end'] and e['op']=='show_entity'
              and e.get('cardId')=='GBL_003e' and (e['tags'].get('1284'),e['tags'].get('50'))==(126701,owner)]
    if len(grants)!=1:
        return None
    source = grants[0]['tags'].get('313')
    host = obs.entities.get(source,{})
    if (host.get('cardId')!='JAIL_509e' or host.get('hidden')
            or (obs.tag(source,49),obs.tag(source,50))!=(1,owner)):
        return None
    entries = host.get('retainedEntities',())
    count = len(entries)
    if (source not in mapping or count<2 or host['tags'].get('3')!=count
            or any(obs.tag(eid,49)!=6 or obs.tag(eid,50)!=owner for eid in entries)):
        return None
    stack, receipts, returns, counts = [], [], [], []
    for row in packets:
        if row['index']>action['root_end']:
            break
        op = row['op']
        if op=='block_start':
            stack.append(row)
        elif op=='block_end' and stack:
            stack.pop()
        elif op=='tag_change' and row['entity']==source and row['tag']==3:
            counts.append(row['value'])
        elif stack and (stack[-1]['blockType'],stack[-1]['source'])==(5,source):
            if row['index']==grants[0]['index'] and grants[0]['tags'].get('40') in entries:
                receipts.append((stack[-1]['index'],grants[0]['tags']['40']))
            if op=='tag_change' and row['tag']==49 and row['value']==3 and row['entity'] in entries:
                returns.append((stack[-1]['index'],row['entity']))
    if len(receipts)!=1 or receipts!=returns or counts!=[count-1]:
        return None
    _, result = receipts[0]
    if result not in mapping:
        return None
    return dict(source=mapping[source],sourceCard='JAIL_509e',results=[mapping[result]])


def unavailable_filtered_deck_evidence(action, packets, draws, obs, diffs, effects, reveals):
    """Match physical draw receipts when the recorder cannot certify the deck filter."""
    cid, player = action.get('cardId'), action['player']
    limit = {'CORE_KAR_061':3,'TLC_236':8,'JAIL_866':2,'DINO_411':1,'TIME_031':3,'TLC_223':2,'NX2_023':12}.get(cid)
    if (limit is None or effects or action['action']['kind'] != 'play' or not diffs
            or any(field not in {f'{player}.deck',f'{player}.handCount',f'{player}.hand.count'}
                   for field,_,_ in diffs)
            or not 0 < len(draws) <= limit or not all(row.get('same_block_receipt')
                and row['owner']==player and row['event']<=action['root_end'] for row in draws)
            or not any(row['op']=='block_start' and row['blockType']==3
                       and row['source']==action['source'] for row in packets)):
        return None
    hidden = lambda eid: eid not in reveals and not obs.entities.get(eid, {}).get('cardId')
    unseen_draws = [row['entity'] for row in draws if hidden(row['entity'])]
    unseen_deck = [eid for eid in obs.entities if obs.tag(eid,49)==2 and obs.tag(eid,50)==player and hidden(eid)]
    if not unseen_draws and (cid!='JAIL_866' or len(draws)!=1 or not unseen_deck):
        return None
    return dict(kind='filtered_draw_visibility_limit',source=action['source'],card=cid,
                draw_receipts=[dict(entity=row['entity'],event=row['event']) for row in draws],
                opaque_draws=unseen_draws,opaque_remaining_deck=unseen_deck)


def recorded_sheltered_draw(action, packets, draws, obs, mapping, before):
    if action.get('cardId') != 'CATA_721':
        return None
    owner, source, target = action['player'], action['source'], action.get('target')
    entered = [p for p in packets if p['op'] == 'tag_change' and p['entity'] == target
               and p['tag'] == 49 and p['value'] == 2]
    shuffles = [p for p in packets if p['op'] == 'shuffle_deck' and p.get('playerId') == owner]
    taken = [d for d in draws if d['owner'] == owner and d['mode'] == 'ordinary'
             and d['exact_last_drawn'] and d['same_block_receipt'] and d['source'] in (None, source)]
    if len(entered) != 1 or len(shuffles) != 1 or len(taken) != 1:
        return None
    if not action['event'] < entered[0]['index'] < shuffles[0]['index'] < taken[0]['event'] <= action['root_end']:
        return None
    drawn = taken[0]['entity']
    if source not in mapping or drawn not in mapping or obs.tag(drawn, 50) != owner:
        return None
    deck = before['players'][owner - 1].get('verificationDeck') or []
    if mapping[drawn] not in deck and drawn != target:
        return None
    return dict(source=mapping[source], sourceCard='CATA_721', results=[mapping[drawn]])


def recorded_shuffle_cut(packets, later_draws, before, after):
    pending_owners={draw['owner'] for draw in later_draws if draw.get('mode')=='ordinary'}
    results=[]
    for packet in packets:
        if packet['op']!='shuffle_deck':
            continue
        attributes=packet.get('raw',{}).get('attributes',{})
        owner=packet.get('playerId',0) or int(attributes.get('player_id','0'))
        if owner not in (1,2) or owner not in pending_owners:
            continue
        old=before['players'][owner-1].get('verificationDeck') or []
        new=after['players'][owner-1].get('verificationDeck') or []
        common=set(old)&set(new)
        if ([entity for entity in old if entity in common] != [entity for entity in new if entity in common]
                or set(new)-set(old)):
            results.append(dict(kind='recorded_deck_shuffle',player=owner,event=packet['index']))
    return results


def recorded_imp_bottom(obs, events, positions, owner):
    # Keep only the continuously observed pair that one Stooge appended to the bottom.
    still_in_deck = {
        eid: row['tags'].get('385') for eid, row in obs.entities.items()
        if row['cardId'] == 'JAIL_399t1' and obs.tag(eid, 49) == 2 and obs.tag(eid, 50) == owner
        and obs.tag(eid, 1284) == 125917 and obs.tag(eid, 313) == obs.tag(eid, 385)
        and obs.entities.get(obs.tag(eid, 385), {}).get('cardId') == 'JAIL_399'
    }
    pair = []
    for row in reversed(events[:bisect_right(positions, obs.index)]):
        if (row['op'] == 'reset_game' or row['op'] == 'shuffle_deck' and row.get('playerId') == owner
                or row['op'] == 'block_start' and row['blockType'] == 3
                and obs.entities.get(row['source'], {}).get('cardId') == 'TIME_061'):
            return []
        eid = row.get('entity')
        if (row['op'] == 'show_entity' and eid in still_in_deck and row['cardId'] == 'JAIL_399t1'
                and row['tags'].get('49') == 2 and row['tags'].get('313') == still_in_deck[eid]
                and row['tags'].get('1284') == 125917):
            if pair and still_in_deck[pair[0]] != still_in_deck[eid]:
                return []
            if eid not in pair:
                pair.append(eid)
            if len(pair) == 2:
                return pair
        elif (row['op'] == 'full_entity' and row['tags'].get('49') == 2
              and row['tags'].get('50') in (None, owner) and eid not in pair
              or row['op'] == 'tag_change' and row['tag'] == 49 and row['value'] == 2
              and obs.tag(eid, 50) == owner and eid not in pair):
            return []
    return []


def opaque_annihilation_bottom(action, packets, obs, before, after, diffs, effects, mapping):
    if effects or action.get('cardId') != 'JAIL_510':
        return None
    owner = action['player']
    old_deck = before['players'][owner-1].get('verificationDeck') or []
    actual = after['players'][owner-1]
    field = [row for row in actual['field'] if row]
    if not old_deck or len(field) != 3 or field[-1]['entity'] != old_deck[0]:
        return None
    expected_delta = {f'{owner}.deck': -1, f'{owner}.field.count': 1}
    if len(diffs) != 2 or any(key not in expected_delta or not isinstance(expected, int)
                             or not isinstance(actual, int) or actual-expected != expected_delta[key]
                             for key, expected, actual in diffs):
        return None
    physical = [eid for eid, entity in mapping.items() if entity == old_deck[0]]
    if len(physical) != 1:
        return None
    unknown = physical[0]
    if (obs.tag(unknown, 49) != 2 or obs.tag(unknown, 50) != owner or obs.tag(unknown, 263)
            or not obs.entities.get(unknown, {}).get('hidden')):
        return None
    native_field = [row['entity'] for row in obs.view()['players'][owner-1]['field'] if row]
    born = {row['entity'] for row in packets if row['op'] == 'full_entity'
            and row['tags'].get('49') == 2 and row['tags'].get('50') == owner}
    native_imps = [row for row in packets if row['op'] == 'show_entity'
                   and row.get('cardId') == 'JAIL_399t1' and row['entity'] in born
                   and row['tags'].get('49') == 1 and row['tags'].get('1284') == 125917
                   and obs.entities.get(row['tags'].get('313'), {}).get('cardId') == 'JAIL_399']
    if len(native_imps) == 2 and [row['entity'] for row in native_imps] == native_field:
        return dict(kind='unrecorded_third_bottom_position', proved_summons=native_field, unmatched_physical=unknown)
    return None


RANDOM_DAMAGE_SOURCES = {'FIR_902','CAP_107t','EX1_277','CORE_EX1_277','TLC_249','TIME_855','CATA_584','CATA_485','JAIL_EVENT_101hp','BE_550'}


def random_damage_difference(action, packets, obs, diffs, effects):
    if effects or not diffs or any(field.rsplit('.',1)[1] not in ('damage','health','armor')
                                for field,_,_ in diffs):
        return []
    active=[]
    sources=set()
    hit_sources=set()
    for event in packets:
        op=event['op']
        if op=='block_start':
            active.append(event['source'])
        if op=='block_end' and active:
            active.pop()
        if op=='tag_change' and event.get('tag')==44 and active:
            maker=obs.entities.get(active[-1],{}).get('cardId')
            if maker:
                hit_sources.add(maker)
            if maker in RANDOM_DAMAGE_SOURCES:
                sources.add((maker,obs.tag(active[-1],50)))
    if not sources or len(sources)!=1 or hit_sources-RANDOM_DAMAGE_SOURCES:
        return []
    source,actor=next(iter(sources))
    if actor not in (1,2) or any(not field.startswith(f'{3-actor}.') for field,_,_ in diffs):
        return []
    if source=='TIME_855':
        # The primary 3-damage target is deterministic. Only the secondary
        # targets may differ, so leave deltas on the main target for diagnosis.
        target=action.get('target')
        other=obs.view()['players'][2-actor]
        target_slot=next((f'{3-actor}.field.{i}.' for i, card in enumerate(other['field'])
                          if card['entity']==target),None)
        if other['hero'] and other['hero']['entity']==target:
            target_slot=f'{3-actor}.hero.'
        if not target or target_slot and any(field.startswith(target_slot) for field,_,_ in diffs):
            return []
    if source=='CATA_485':
        # The follow-up can also hit the primary minion. A verified cut
        # requires one redistributed hit between two surviving enemy minions.
        health_deltas=[left-right for field,left,right in diffs if field.endswith('.health')]
        if (action.get('cardId')!=source or not action.get('target') or len(health_deltas)!=2
                or any('.field.' not in field for field,_,_ in diffs)):
            return []
    # Only a redistribution of the same amount of damage can be a cut.
    # Board identities, counts, armor outside the affected side, and all
    # other fields were already checked against the recorded state.
    balance=sum(left-right for field,left,right in diffs
                if field.rsplit('.',1)[1] in ('health','armor')
                and isinstance(left,int) and isinstance(right,int))
    if balance!=0:
        return []
    return [dict(source=source,kind='random_damage_distribution',turn=action['turn'])]


def replay_action(action):
    result = canonical_engine_action(action)
    if action.get('chooseOrdinal'):
        result['branch'] = action['chooseOrdinal'] - 1
    return result


def terminal_ghuun_boundary(packets, obs, state):
    """Use the lethal health value before native removes its enchantments."""
    if not state.get('over'):
        return None
    for index, player in enumerate(state['players'], 1):
        if player.get('result') != 'LOST':
            continue
        controller = obs.players.get(index)
        hero = obs.tag(controller, 27)
        lethal = None
        damage = obs.tag(hero, 44)
        loss_event = None
        for row in packets:
            if row['op'] != 'tag_change':
                continue
            if row['entity'] == controller and row['tag'] == 17 and row['value'] == 3:
                loss_event = row['index']
            if row['entity'] != hero:
                continue
            if row['tag'] == 44:
                if loss_event is not None:
                    break
                damage = row['value']
            if row['tag'] != 45:
                continue
            if loss_event is None:
                lethal = (row['index'], row['value']) if row['value'] <= damage else None
            elif lethal is not None and row['value'] > lethal[1]:
                return dict(player=index, hero=hero, lethal=lethal[0], loss=loss_event, cleanup=row['index'])
            else:
                break
    return None


def excluded_amber_deathrattle(packets, obs, state, diffs, effects, mapping, before_native, before_engine):
    if effects or not diffs or any('.field.' not in field for field, _, _ in diffs):
        return None
    for row in packets:
        if row['op'] != 'full_entity' or row['entity'] in before_native:
            continue
        tags = row['tags']
        creator, owner = tags.get('313'), tags.get('50')
        if (owner not in (1, 2) or creator not in mapping or tags.get('1284') != 120951
                or tags.get('49') != 1 or obs.entities.get(creator, {}).get('cardId') != 'TIME_052'
                or not any(packet['op'] == 'block_start' and packet['source'] == creator
                           and packet.get('triggerKeyword') in (217, 4533) and packet['index'] < row['index']
                           for packet in packets)):
            continue
        native = obs.view()['players'][owner - 1]['field']
        runtime = [card for card in state['players'][owner - 1]['field'] if card]
        removed = [card for card in runtime if card['entity'] not in before_engine
                   and card.get('displayedCreator') == mapping[creator]]
        if len(removed) != 1 or not any(card['entity'] == row['entity'] for card in native):
            continue
        if any(not field.startswith(f'{owner}.field.') for field, _, _ in diffs):
            continue
        def visible(card):
            return tuple(card.get(key) for key in
                         ('id', 'atk', 'health', 'maxHealth', 'damage', 'taunt', 'shield', 'reborn', 'dormant'))
        if [visible(card) for card in native if card['entity'] != row['entity']] == [
                visible(card) for card in runtime if card['entity'] != removed[0]['entity']]:
            return dict(card='TIME_052', source=creator, result_entity=row['entity'],
                        event=row['index'], kind='excluded_amber_warden_deathrattle_result')
    return None


def terminal_hand_display(diffs, terminal, packets, obs):
    if terminal is None or len(diffs) != 1:
        return None
    field, expected, actual = diffs[0]
    match = re.fullmatch(r'([12])\.hand\.(\d+)\.id', field)
    if not match or not all(isinstance(cid, str) and cid.startswith('BE_781t') for cid in (expected, actual)):
        return None
    player, slot = map(int, match.groups())
    hand = obs.view()['players'][player - 1]['hand']
    if slot >= len(hand) or hand[slot]['id'] != expected:
        return None
    eid = hand[slot]['entity']
    forms = [row for row in packets if row.get('entity') == eid and row['op'] == 'change_entity'
             and row.get('cardId') == expected and row['index'] > terminal['loss']]
    if len(forms) != 1:
        return None
    receipt = next((row for row in packets if terminal['loss'] < row['index'] < forms[0]['index']
                    and row['op'] == 'block_start' and row['blockType'] == 5 and row['source'] == eid), None)
    if receipt and not any(row['op'] in ('create_game', 'reset_game') for row in packets):
        return dict(kind='terminal_fetid_devourer_hand_display', entity=eid, event=forms[0]['index'],
                    playable_form=actual, final_display=expected)
    return None


def concede_before_turn_draw(action, packets, obs, state, diffs, effects):
    if action['action']['kind'] != 'end_turn' or state.get('over') or effects or len(diffs) != 2:
        return None
    player = 3 - action['player']
    controller = obs.players[player]
    rows = [row for row in packets if row['op'] == 'tag_change' and row['entity'] == controller]
    entered = [row for row in rows if row['tag'] == 23 and row['value'] == 1]
    conceded = [row for row in rows if row['tag'] == 17 and row['value'] == 8]
    lost = [row for row in rows if row['tag'] == 17 and row['value'] == 5]
    if not len(entered) == len(conceded) == len(lost) == 1:
        return None
    if not entered[0]['index'] < conceded[0]['index'] < lost[0]['index']:
        return None
    if any(row['tag'] == 2166 and row['value'] > 0 and row['index'] > entered[0]['index'] for row in rows):
        return None
    if {key: actual - expected for key, expected, actual in diffs
        if isinstance(expected, int) and isinstance(actual, int)} != {f'{player}.deck': -1, f'{player}.handCount': 1}:
        return None
    return dict(kind='terminal_concede_before_start_turn_draw', player=player, event=conceded[0]['index'])


def terminal_removed_hero_boundary(packets, obs, state):
    """Distinguish lethal damage from native end-of-game zone cleanup."""
    if not state.get('over'):
        return None
    for index, player in enumerate(state['players'], 1):
        if player.get('result')!='LOST':
            continue
        controller=obs.players.get(index)
        hero=obs.tag(controller,27)
        maximum, damage=obs.tag(hero,45),obs.tag(hero,44)
        attack=obs.tag(hero,47)
        if obs.tag(hero,49)!=1 or not 0<=damage<maximum:
            continue
        lethal=removed=loss=reset=retired_actor=None
        hero_actors = {eid for eid,row in obs.entities.items() if obs.kind(eid)==6
                       and row['tags'].get('40')==hero and row['tags'].get('49')==1 and not row['hidden']}
        for row in packets:
            if row['op'] in ('full_entity','show_entity') and row.get('cardId') and (
                    row['tags'].get('202')==6 and row['tags'].get('40')==hero):
                hero_actors.add(row['entity'])
            if row['op']!='tag_change':
                continue
            eid,tag,value = row['entity'],row['tag'],row['value']
            if eid==controller and tag==17 and value==3:
                loss=row['index']
            if eid in hero_actors and tag==49 and value in (4,5) and removed is not None:
                retired_actor=retired_actor or row['index']
            if eid!=hero:
                continue
            if removed is None and tag==45:
                maximum=value
                lethal=row['index'] if maximum<=damage else None
            elif removed is None and tag==44:
                damage=value
                lethal=row['index'] if damage>=maximum else None
            elif removed is None and tag==47:
                attack=value
            elif tag==49 and value==4 and lethal is not None:
                removed=row['index']
            elif removed is not None and (tag==45 and value!=maximum or tag==47 and value!=attack):
                reset=row['index']
        if lethal is not None and removed is not None and loss is not None and lethal<removed<=loss:
            cleanup=reset if reset is not None and loss<reset else retired_actor
            if cleanup is not None and removed<cleanup:
                return dict(player=index,hero=hero,lethal=lethal,loss=loss,cleanup=cleanup,frame=removed-1)
    return None


def staged_rewind_echoes(actions, events, positions):
    first = {}
    for row in events:
        if row['op'] == 'full_entity' and row.get('entity') and not row.get('cardId'):
            first.setdefault(row['entity'], row)
    ignored = set()
    for index, action in enumerate(actions):
        if not index or action.get('cardId') != 'TIME_000':
            continue
        source, owner = action['source'], action['player']
        start, end = action['event'], action['root_end']
        body = events[bisect_left(positions, start):bisect_right(positions, end)]
        if not any(row['op'] == 'block_start' and row['blockType'] == 3 and row['source'] == source for row in body):
            continue
        proofs = {row['entity']: row['index'] for row in body if row['op'] == 'tag_change'
                  and row['tag'] == 385 and row['value'] == source}
        for row in body:
            if row['op'] != 'full_entity' or row.get('cardId') or row['entity'] not in proofs:
                continue
            eid, tags = row['entity'], row['tags']
            echo = first.get(eid)
            if (echo and echo['tags'] == tags and tags.get('49') == 3 and tags.get('50') == owner
                    and actions[index - 1]['event'] < echo['index'] < action['pre'] < start < row['index'] < proofs[eid]
                    and not any(packet.get('entity') == eid or packet['op'] == 'reset_game'
                                for packet in events[bisect_right(positions, echo['index']):bisect_left(positions, row['index'])])):
                ignored.add(echo['index'])
    return ignored


def staged_summon_echoes(actions, events, positions):
    """Ignore an identical summon declaration repeated in its later play block."""
    ignored = set()
    for index, action in enumerate(actions):
        if not index or action['action']['kind'] != 'play':
            continue
        source = action['source']
        lo = bisect_right(positions, actions[index - 1]['event'])
        start = bisect_left(positions, action['event'])
        end = bisect_right(positions, action['root_end'])
        staged = {}
        for row in events[lo:start]:
            tags = row.get('tags', {})
            if (row['op'] == 'full_entity' and row.get('cardId') and tags.get('4901') == 1
                    and tags.get('49') == 1 and tags.get('202') == 4 and tags.get('50') == action['player']
                    and tags.get('313') == tags.get('1254') == source):
                staged[row['entity']] = row
        if not staged:
            continue
        blocks = []
        for offset in range(start, end):
            row = events[offset]
            if row['op'] == 'block_start':
                blocks.append(row)
            elif row['op'] == 'block_end' and blocks:
                blocks.pop()
            if (row['op'] != 'full_entity' or not blocks or blocks[-1]['source'] != source
                    or blocks[-1]['blockType'] != 3):
                continue
            previous = staged.get(row['entity'])
            if (previous and previous['cardId'] == row.get('cardId') and previous['tags'] == row['tags']
                    and not any(p.get('entity') == row['entity'] or p.get('source') == row['entity']
                                or p.get('target') == row['entity'] or p['op'] == 'reset_game'
                                for p in events[bisect_right(positions, previous['index']):offset])):
                ignored.add(previous['index'])
    return ignored


def recorded_amitut_deck(actions, events, positions):
    """Bind native deck copies to their revealed cast-on-draw actors."""
    if any(row['op']=='reset_game' for row in events):
        return {}
    sources=[a for a in actions if a.get('cardId')=='BE_143' and a['action']['kind']=='play']
    if not sources:
        return {}
    per_entity={}
    for row in events:
        if 'entity' in row:
            per_entity.setdefault(row['entity'], []).append(row)
    result={}
    for action in sources:
        packets=events[bisect_left(positions,action['event']):bisect_right(positions,action['root_end'])]
        if sum(row['op']=='shuffle_deck' for row in packets)!=1:
            continue
        owner,source=action['player'],action['source']
        stack=[]
        in_battlecry=set()
        for row in packets:
            if row['op']=='block_start':
                stack.append((row['blockType'],row['source']))
            elif row['op']=='block_end' and stack:
                stack.pop()
            elif stack and stack[-1]==(3,source):
                in_battlecry.add(row['index'])
        pairs=[]
        for left,right in zip(packets,packets[1:]):
            if (left['op']!='full_entity' or right['op']!='full_entity'
                    or left['tags'].get('49')!=2 or right['tags'].get('49')!=6
                    or left['tags'].get('50')!=owner or right['tags'].get('50')!=owner):
                continue
            copy,actor=left['entity'],right['entity']
            if not any(row['op']=='tag_change' and row['entity']==copy and row['tag']==385 and row['value']==copy
                       for row in packets):
                continue
            witness=[row for row in per_entity[actor] if row['op']=='show_entity' and row.get('cardId')=='BE_143t2e'
                     and row['tags'].get('40')==copy and row['tags'].get('313')==source
                     and row['tags'].get('1284')==130327]
            identities=[row for row in per_entity[copy] if row['op']=='show_entity' and row.get('cardId')
                        and row['tags'].get('313')==source and row['tags'].get('1284')==130327
                        and row['tags'].get('202')==5]
            unchanged=not any(row['index']>action['root_end']
                              for entity in (copy,actor) for row in per_entity[entity])
            if len(witness)==1 and identities and not any(row['op']=='change_entity' and
                    left['index']<row['index']<identities[0]['index'] for row in per_entity[copy]):
                pairs.append(dict(copy=copy, actor=actor, definition=identities[0]['cardId'],
                                  actor_reveal=witness[0]['index']))
            elif unchanged:
                direct = (left['index'] in in_battlecry and right['index'] in in_battlecry
                          and not left['cardId'] and not right['cardId'])
                pairs.append(dict(copy=copy, actor=actor, definition=None, direct=direct))
        if pairs and (any(row['definition'] for row in pairs) or all(row['direct'] for row in pairs)):
            result[action['event']]=dict(source=source,owner=owner,end=action['root_end'],pairs=pairs)
    return result


def recorded_fins_opening(action, packets, aliases):
    """Witness the exact opening copies produced in this card's own resolution."""
    if action.get('cardId')!='TIME_706' or action['action']['kind']!='play':
        return []
    source, player = action['source'], action['player']
    def belongs(row):
        tags=row.get('tags', {})
        return tags.get('313')==source and tags.get('1284')==120774 and tags.get('50')==player
    hands={row['entity']: row for row in packets if row['op']=='full_entity' and belongs(row)
           and row['tags'].get('49')==3}
    if not 1<=len(hands)<=4 or any(not row.get('cardId') for row in hands.values()):
        return []
    if sum(belongs(row) and row.get('cardId')=='TIME_706e3' and row['tags'].get('40')==player+1
           for row in packets if row['op']=='show_entity')!=1:
        return []
    markers=[row['tags'].get('40') for row in packets if row.get('cardId')=='TIME_706e2'
             and row['op']=='show_entity' and belongs(row)]
    ordered=sorted(hands.values(), key=lambda row: row['tags'].get('263',0))
    if Counter(markers)!=Counter(hands.keys()) or [row['tags'].get('263') for row in ordered]!=list(range(1,len(hands)+1)):
        return []
    return [aliases.get(row['cardId'],row['cardId']) for row in ordered]


def opaque_fins_opening(action, packets, events, positions, obs):
    """Prove the physical swap and its native release with the copies still opaque."""
    if action.get('cardId') != 'TIME_706' or action['action']['kind'] != 'play':
        return None
    owner, source = action['player'], action['source']
    window = [r for r in packets if r['index'] <= action['root_end']]
    markers = [r for r in window if r['op'] == 'show_entity' and r.get('cardId') == 'TIME_706e3'
               and (r['tags'].get('313'), r['tags'].get('1284'), r['tags'].get('50'), r['tags'].get('40'))
               == (source, 120774, owner, obs.players[owner])]
    spawn = [i for i, r in enumerate(window) if r['op'] == 'sub_spell_start'
             and r.get('spellPrefabGuid', '').startswith('TIMEFX_FinsBeyondTime_OverrideSpawn_Super:')]
    if len(markers) != 1 or len(spawn) != 1 or markers[0]['index'] >= window[spawn[0]]['index']:
        return None
    marker = markers[0]['entity']
    if not any(r['op'] == 'tag_change' and (r['entity'], r['tag'], r['value']) == (marker, 49, 1)
               for r in window[:spawn[0]]):
        return None
    saved = {eid for eid in obs.entities if eid != source and obs.tag(eid,49) == 3 and obs.tag(eid,50) == owner}
    moved = {r['entity'] for r in window[:spawn[0]] if r['op'] == 'tag_change' and r['tag'] == 49 and r['value'] == 6
             and obs.tag(r['entity'],49) == 3 and obs.tag(r['entity'],50) == owner}
    if saved != moved:
        return None
    copies = []
    for row in window[spawn[0]+1:]:
        if row['op'] == 'sub_spell_end':
            break
        if row['op'] == 'full_entity' and row['tags'].get('49') == 3:
            if row.get('cardId') or row['tags'].get('50') != owner or row['entity'] in obs.entities:
                return None
            copies.append((row['entity'], row['tags'].get('263')))
    else:
        return None
    if (not 1 <= len(copies) <= 4 or len({eid for eid, _ in copies}) != len(copies)
            or [slot for _, slot in copies] != list(range(1, len(copies)+1))):
        return None
    start = bisect_right(positions, action['root_end'])
    for offset in range(start, len(events)):
        row = events[offset]
        if row['op'] == 'reset_game':
            return None
        if row['op'] != 'block_start' or (row['source'], row['blockType']) != (marker, 5):
            continue
        depth = 1
        returned = set()
        retired = False
        for release in events[offset+1:]:
            if release['op'] == 'reset_game':
                return None
            depth += (release['op'] == 'block_start') - (release['op'] == 'block_end')
            if release['op'] == 'tag_change' and release['tag'] == 49:
                if release['value'] == 3:
                    returned.add(release['entity'])
                if release['entity'] == marker and release['value'] == 4:
                    retired = True
            if not depth:
                if not retired or not saved <= returned:
                    return None
                return dict(kind='opaque_fins_opening', source=source, owner=owner, marker=marker,
                            copies=[eid for eid, _ in copies], escrow=sorted(saved),
                            release_event=release['index'], release_trigger=row['index'],
                            missing='identities of temporary opening copies')
    return None


def expired_spellweaver_quote(obs, eid):
    """Recompute a stale quote from public damage and the same active aura sources."""
    record = obs.entities[eid]
    tags = record['tags']
    turn = obs.tag(obs.game,20)
    player = tags.get('50')
    if (record['cardId']!='CATA_452' or tags.get('49')!=3 or player not in (1,2)
            or player==obs.current() or record.get('spellweaver_cost_turn')!=turn-1
            or not obs.rule_history.started or 'damage' in obs.rule_history.incomplete):
        return None
    aura_sources = opposing_resistance_auras(obs, player)
    if aura_sources != tuple(record.get('spellweaver_cost_auras', ())):
        return None
    discounts = spellweaver_sinestra_discounts(obs, eid)
    if discounts != tuple(record.get('spellweaver_cost_discount_actors', ())):
        return None
    # Kalecgos's Spell Damage buff can coexist with the stale discount quote.
    attached = [row for entity, row in obs.entities.items() if entity not in discounts and row['tags'].get('49') == 1
                and row['tags'].get('40') == eid and row['tags'].get('202') == 6]
    if any(row['hidden'] or row['cardId'] != 'CATA_458e' or row['tags'].get('1284') != 122632
           or obs.entities.get(row['tags'].get('313'), {}).get('cardId') != 'CATA_458' for row in attached):
        return None
    observed_damage = Counter()
    for fact in obs.rule_history.facts:
        if fact['kind']=='damage' and fact['controller']==player+1 and fact['sourceType']==5:
            observed_damage[fact['turn']] += fact['armorDamage'] + fact['healthDamage']
    current_cost = max(0, 10 + len(aura_sources) - len(discounts))
    if (not observed_damage[turn] and observed_damage[turn-1] > 0
            and max(0, current_cost-observed_damage[turn-1]) == tags.get('48')):
        return current_cost, aura_sources
    return None

def observed_step(obs, state, owner, mapping, aliases, normalize_attachments=True, terminal_hero=None):
    diffs = compare(obs, state, owner, mapping, aliases, native_weapon_health=True, native_resources=True)
    view = obs.view(verify_hero_powers=True)
    expired_quotes, expired_cost_paths = {}, {}
    for side in view['players']:
        for index, card in enumerate(side['hand']):
            if card['id'] == 'CATA_452' and (quote := expired_spellweaver_quote(obs, card['entity'])):
                expired_quotes[card['entity']] = quote
                expired_cost_paths[f"{side['playerId']}.hand.{index}.cost"] = quote[0]
    if expired_cost_paths:
        diffs = [entry for entry in diffs if entry[2] != expired_cost_paths.get(entry[0], object())]
    for key, expected, actual in (
        ('turn', view['turn'], state['turn']),
        ('turnOwner', view['current'], state.get('turnOwner')),
    ):
        if expected != actual:
            diffs.append([key, expected, actual])
    attachments = []
    raptors = {mapping[eid] for eid,row in obs.entities.items() if row['cardId']=='EDR_849' and eid in mapping}
    for a, b in zip(view['players'], state['players']):
        if a.get('corpses') != b.get('corpses'):
            diffs.append([f"{a['playerId']}.corpses", a.get('corpses'), b.get('corpses')])
        visible = [a['hero'], a['power'], a['weapon'], *a['field']]
        rendered = [b['hero'], b['power'], b['weapon'], *b['field']]
        if a['playerId'] == owner:
            visible.extend(a['hand'])
            rendered.extend(b['hand'])
        by_id = {card['entity']: card for card in rendered if card}
        for card in visible:
            if card is None or mapping.get(card['entity']) not in by_id:
                continue
            actual = by_id[mapping[card['entity']]]
            if terminal_hero is not None and card['entity'] == terminal_hero['entity']:
                # The outcome still uses the final packet. Only the losing hero's
                # health and effects come from the last lethal observation.
                prefix = f"{a['playerId']}.hero."
                paths = {prefix + key for key in ('health', 'maxHealth', 'atk')}
                diffs[:] = [diff for diff in diffs if diff[0] not in paths]
                diffs.extend([prefix+key, terminal_hero[key], actual.get(key)]
                             for key in ('health', 'maxHealth', 'atk') if terminal_hero[key] != actual.get(key))
                card = terminal_hero
            expected_effects = Counter((e['id'], e['untilEndOfTurn']) for e in card['effects'])
            actual_effects = Counter((e['id'], e['untilEndOfTurn']) for e in actual.get('effects') or [])
            temporal_actors = (terminal_hero['verifiedActiveHeroActors']
                               if card is terminal_hero else obs.entities.values())
            mist_key = ('UNG_999t10e', False)
            native_target = obs.entities[card['entity']]['tags']
            # Sleeping bodies can retain printed/internal flags without active
            # keywords. Compare effective battlefield flags on awake bodies,
            # only when the native packet actually provides the corresponding tag.
            if (card['type'] == 'MINION' and native_target.get('49') == 1
                    and not card['dormant'] and not actual.get('dormant')):
                for tag, flag in (('791', 'rush'), ('197', 'charge'), ('189', 'windfury'),
                                  ('685', 'lifesteal'), ('363', 'poisonous'), ('1085', 'reborn'),
                                  ('1211', 'elusive')):
                    if tag in native_target and flag in actual:
                        expected = native_target[tag] > 0 or (tag == '189' and native_target.get('1207', 0) > 0)
                        if expected != actual[flag]:
                            diffs.append([f"{a['playerId']}.field.{card['entity']}.{flag}", expected, actual[flag]])
                if ('megaWindfury' in actual and
                        ('1207' in native_target or native_target.get('189') in (0, 1, 3))):
                    mega = native_target.get('189') == 3 or native_target.get('1207', 0) > 0
                    if mega != actual['megaWindfury']:
                        diffs.append([f"{a['playerId']}.field.{card['entity']}.megaWindfury", mega, actual['megaWindfury']])
            thaw_key = ('BE_257e', False)
            if normalize_attachments and actual_effects[thaw_key] and native_target.get('49') == 3:
                native_thaw_sources = Counter(mapping.get(row['tags'].get('313')) for row in temporal_actors
                    if row['cardId'] == 'BE_257e' and not row['hidden'] and row['tags'].get('49') == 1
                    and row['tags'].get('40') == a['entity'] and row['tags'].get('50') == a['playerId']
                    and row['tags'].get('2') == card['entity'] and row['tags'].get('1284') == 129801
                    and obs.entities.get(row['tags'].get('313'), {}).get('cardId') == 'BE_257')
                engine_thaw_sources = Counter(effect['verificationCreator'] for effect in (actual.get('effects') or [])
                    if effect['id'] == 'BE_257e' and not effect['untilEndOfTurn'] and effect.get('verificationCreator'))
                expected_effects[thaw_key] += sum((native_thaw_sources & engine_thaw_sources).values())
            # The base face has an internal self-watcher. Native only exports
            # the actor once the physical card actually copies a spell.
            shadow_watcher = ('RLK_567e2', False)
            if (normalize_attachments and card['id'] == 'CORE_RLK_567' and native_target.get('49') == 3
                    and not native_target.get('435') and not native_target.get('779')
                    and not expected_effects[shadow_watcher] and actual_effects[shadow_watcher] == 1
                    and actual.get('verificationBaseShadowWatcher')):
                actual_effects[shadow_watcher] -= 1
            holmes_marker = ('JAIL_851e1', False)
            if (normalize_attachments and card['id'] == 'JAIL_851' and expected_effects[holmes_marker]
                    and mapping.get(card['entity']) in (b.get('verificationHolmesWatchSources') or [])):
                matching = sum(row['cardId'] == 'JAIL_851e1' and not row['hidden']
                    and row['tags'].get('49') == 1 and row['tags'].get('1284') == 126602
                    and row['tags'].get('40') == row['tags'].get('313') == card['entity']
                    for row in temporal_actors)
                expected_effects[holmes_marker] -= min(matching, expected_effects[holmes_marker])
            school_marker = ('BE_337e', False)
            school = native_target.get('1635', 0)
            if (normalize_attachments and expected_effects[school_marker] and native_target.get('49') == 3
                    and 1 <= school <= 7 and b.get('verificationSchoolRepeatMask', 0) & (1 << school)):
                matching = 0
                for row in temporal_actors:
                    tags = row['tags']
                    if row['cardId'] != 'BE_337e' or row['hidden'] or (tags.get('49'), tags.get('40'), tags.get('1284')) != (1, card['entity'], 131039):
                        continue
                    watcher = obs.entities.get(tags.get('313'), {})
                    linked = watcher.get('tags', {})
                    if (watcher.get('cardId') == 'BE_337e2' and linked.get('2') == school
                            and linked.get('40') == a['entity'] and linked.get('49') == 1
                            and linked.get('1284') == 131010
                            and obs.entities.get(linked.get('313'), {}).get('cardId') == 'BE_337'):
                        matching += 1
                expected_effects[school_marker] -= min(matching, expected_effects[school_marker])
            if (normalize_attachments and expected_effects[('VAN_GBL_001e', False)]
                    and actual_effects[('GBL_001e', False)] and native_target.get('49') == 3):
                source = native_target.get('313')
                if obs.entities.get(source, {}).get('cardId') == 'CATA_153':
                    matching = sum(row['cardId'] == 'VAN_GBL_001e' and not row['hidden']
                        and (row['tags'].get('49'), row['tags'].get('40'), row['tags'].get('313'), row['tags'].get('1284'))
                        == (1, card['entity'], source, 125442) for row in temporal_actors)
                    moved = min(matching, expected_effects[('VAN_GBL_001e', False)],
                                actual_effects[('GBL_001e', False)])
                    expected_effects[('VAN_GBL_001e', False)] -= moved
                    expected_effects[('GBL_001e', False)] += moved
            if (normalize_attachments and b.get('verificationRepeatPayloads')
                    and expected_effects[('BE_221e1', False)]):
                pending = set(b['verificationRepeatPayloads'])
                watchers = {'BE_221e':130556, 'BE_223e':130718}
                matching_badges = sum(row['cardId']=='BE_221e1' and not row['hidden']
                    and row['tags'].get('49')==1 and row['tags'].get('40')==card['entity']
                    and row['tags'].get('50')==a['playerId'] and row['tags'].get('1284') in pending
                    and watchers.get(obs.entities.get(row['tags'].get('313'),{}).get('cardId'))==row['tags']['1284']
                    for row in temporal_actors)
                expected_effects[('BE_221e1', False)] -= min(matching_badges,expected_effects[('BE_221e1', False)])
            if (normalize_attachments and expected_effects[('VAN_NEW1_027e', False)]
                    and actual_effects[('NEW1_027e', False)]):
                southsea = sum(row['cardId']=='VAN_NEW1_027e' and not row['hidden']
                               and row['tags'].get('49')==1 and row['tags'].get('1284')==69679
                               and row['tags'].get('40')==card['entity']
                               and obs.entities.get(row['tags'].get('313'),{}).get('cardId')=='CORE_NEW1_027'
                               for row in temporal_actors)
                southsea = min(southsea, expected_effects[('VAN_NEW1_027e', False)], actual_effects[('NEW1_027e', False)])
                expected_effects[('VAN_NEW1_027e', False)] -= southsea
                expected_effects[('NEW1_027e', False)] += southsea
            if (normalize_attachments and expected_effects[mist_key] > actual_effects[mist_key]
                    and native_target.get('191') == 0 and native_target.get('3619') == 0
                    and not actual.get('stealth')):
                # The client can retain the expired marker after clearing one-turn Stealth.
                retired = sum(row['cardId'] == mist_key[0] and not row['hidden']
                              and row['tags'].get('49') == 1 and row['tags'].get('40') == card['entity']
                              and row['tags'].get('1284') == 41054
                              and obs.entities.get(row['tags'].get('313'), {}).get('cardId') == 'UNG_999t10'
                              for row in obs.entities.values())
                expected_effects[mist_key] -= min(retired, expected_effects[mist_key] - actual_effects[mist_key])
            if normalize_attachments and expected_effects[('EDR_889e', False)]:
                native_growth = Counter()
                witnesses = 0
                for actor in obs.entities.values():
                    tags = actor['tags']
                    creator = tags.get('313')
                    if (actor['cardId'] == 'EDR_889e' and not actor['hidden'] and tags.get('49') == 1
                            and tags.get('40') == card['entity'] and tags.get('1284') == 115191
                            and creator in mapping and obs.entities.get(creator, {}).get('cardId') == 'EDR_889'):
                        native_growth[mapping[creator]] += tags.get('1556', 1)
                        witnesses += 1
                engine_growth = Counter(actor.get('verificationCreator') for actor in actual.get('effects') or ()
                                        if actor['id'] == 'EDR_889e' and not actor['untilEndOfTurn'])
                if witnesses == expected_effects[('EDR_889e', False)] and native_growth == engine_growth:
                    actual_effects[('EDR_889e', False)] = witnesses
            if normalize_attachments and card['id'] in TYRANNOGILL_TOKENS:
                source = obs.tag(card['entity'], 313)
                if (obs.tag(card['entity'], 1284) == 117949 and obs.entities.get(source, {}).get('cardId') == 'TLC_240'
                        and source in mapping and obs.tag(source, 50) == obs.tag(card['entity'], 50)):
                    proven = {actor for tag, (actor, _) in BONUS_KEYWORDS.items() if obs.tag(card['entity'], tag) == 1}
                    for actor in actual.get('effects') or ():
                        key = (actor['id'], False)
                        if (actor['id'] in proven and not actor['untilEndOfTurn']
                                and actor.get('verificationCreator') == mapping[source]
                                and actual_effects[key] > expected_effects[key]):
                            actual_effects[key] -= 1
            if normalize_attachments and card['id']=='ETC_409' and obs.tag(card['entity'],2)>0:
                # This native Battlecry publishes live keyword tags without separate actors.
                for tag,(actor,_) in BONUS_KEYWORDS.items():
                    effect=(actor,False)
                    if (obs.tag(card['entity'],tag)==1 and not expected_effects[effect]
                            and any(e['id']==actor and e.get('verificationCreator')==actual['entity']
                                    for e in actual.get('effects') or ())):
                        actual_effects[effect]-=1
            recipe=actual.get('verificationStormComponents')
            if normalize_attachments and recipe and all(recipe) and recipe==[obs.tag(card['entity'],k) for k in (471,472)]:
                merged=sum(row['cardId']=='ICC_828e' and not row['hidden'] and obs.tag(eid,49)==1
                           and obs.tag(eid,40)==card['entity'] and obs.tag(eid,313)==card['entity']
                           and obs.tag(eid,1284) in recipe for eid,row in obs.entities.items())
                expected_effects[('ICC_828e',False)]-=min(merged,expected_effects[('ICC_828e',False)])
            if normalize_attachments and actual.get('verificationFinsCopy') and expected_effects[('TIME_706e2',False)]:
                marker=sum(not row['hidden'] and row['cardId']=='TIME_706e2'
                           and obs.tag(eid,49)==1 and obs.tag(eid,40)==card['entity']
                           and obs.tag(eid,1284)==120774
                           and obs.entities.get(obs.tag(eid,313),{}).get('cardId')=='TIME_706'
                           for eid,row in obs.entities.items())
                if marker==1:
                    expected_effects[('TIME_706e2',False)]-=1
            if normalize_attachments and card['id']=='EDR_780':
                qualified = [row for eid,row in obs.entities.items() if not row['hidden']
                             and row['cardId'] in ('EDR_780e','EDR_780e1') and obs.tag(eid,49)==1
                             and obs.tag(eid,40)==card['entity']]
                if len(qualified)==1:
                    marker=qualified[0]
                    marker_id=marker['cardId']
                    creator=marker['tags'].get('313')
                    counterpart='EDR_780e1' if marker_id=='EDR_780e' else 'EDR_780e'
                    corroborating=[eid for eid,row in obs.entities.items()
                                   if row['cardId']==counterpart and obs.tag(eid,313)==creator
                                   and obs.tag(eid,40)!=card['entity']
                                   and obs.entities.get(obs.tag(eid,40),{}).get('cardId')=='EDR_780']
                    if creator and len(corroborating)==1:
                        role='illusion' if marker_id=='EDR_780e' else 'real'
                        if actual.get('illusionStatus')!=role:
                            diffs.append([f"{a['playerId']}.field.{card['entity']}.illusionStatus",role,actual.get('illusionStatus')])
                        elif marker_id=='EDR_780e' and expected_effects[('EDR_780e',False)]:
                            expected_effects[('EDR_780e',False)]-=1
                            expected_effects[('EDR_780e1',False)]+=1
            if (normalize_attachments and card['type']=='SPELL' and card['cost']==actual['cost']
                    and b.get('verificationPreparation') and expected_effects[('EX1_145e',False)]):
                derived = sum(row['cardId']=='EX1_145e' and not row['hidden'] and obs.tag(eid,49)==1
                              and obs.tag(eid,40)==card['entity']
                              and obs.entities.get(obs.tag(eid,313),{}).get('cardId')=='EX1_145o'
                              and obs.tag(obs.tag(eid,313),40)==a['entity'] and obs.tag(obs.tag(eid,313),49)==1
                              for eid,row in obs.entities.items())
                expected_effects[('EX1_145e',False)]-=min(derived,max(0,
                    expected_effects[('EX1_145e',False)]-actual_effects[('EX1_145e',False)]))
            if normalize_attachments and raptors and card['type']=='MINION':
                for tag,(bonus,flag) in BONUS_KEYWORDS.items():
                    if (obs.tag(card['entity'],tag)>0 and actual.get(flag)
                            and not expected_effects[(bonus,False)] and actual_effects[(bonus,False)]
                            and any(effect['id']==bonus and effect.get('verificationCreator') in raptors
                                    for effect in actual.get('effects') or ())):
                        actual_effects[(bonus,False)]-=1
            if normalize_attachments and card['id']=='BE_996' and expected_effects[('BE_996e',False)]:
                owned_source=mapping[card['entity']]
                for tag,(bonus,flag) in BONUS_KEYWORDS.items():
                    native_has_keyword = obs.tag(card['entity'], tag) == 1 if flag == 'elusive' else card.get(flag)
                    if not native_has_keyword or not actual.get(flag):
                        continue
                    matching=sum(e['id']==bonus and e.get('verificationCreator')==owned_source
                                 for e in actual.get('effects') or ())
                    if matching and not expected_effects[(bonus,False)]:
                        actual_effects[(bonus,False)]-=min(matching,expected_effects[('BE_996e',False)])
            if normalize_attachments and card['id'] == 'TIME_610t2':
                creator = native_target.get('313')
                if (creator in mapping and native_target.get('1254') == creator
                        and native_target.get('1284') == 120530
                        and obs.entities.get(creator, {}).get('cardId') == 'TIME_610'):
                    # Native represents the initial bonus effects as keyword tags.
                    visible_bonus = {bonus for tag, (bonus, flag) in BONUS_KEYWORDS.items()
                                     if native_target.get(str(tag)) == 1 and actual.get(flag)}
                    linked = Counter(e['id'] for e in actual.get('effects') or ()
                                     if e.get('verificationCreator') == mapping[creator]
                                     and e['id'] in visible_bonus and not e['untilEndOfTurn'])
                    if len(linked) == sum(linked.values()) == 2:
                        for bonus in linked:
                            if not expected_effects[(bonus,False)]:
                                actual_effects[(bonus,False)] -= 1
            fel_key, fel_expiring_key = ('CATA_530e', False), ('CATA_530e', True)
            if (normalize_attachments and card['type'] == 'HERO' and native_target.get('685') == 1
                    and actual.get('lifesteal') and a['entity'] == view['current']
                    and expected_effects[fel_key] and actual_effects[fel_expiring_key]):
                proven_fel = Counter(mapping[creator] for row in temporal_actors
                                     if row['cardId'] == fel_key[0] and not row['hidden']
                                     and row['tags'].get('49') == 1 and row['tags'].get('40') == card['entity']
                                     and row['tags'].get('1284') == 122848
                                     and (creator := row['tags'].get('313')) in mapping
                                     and obs.entities.get(creator, {}).get('cardId') == 'CATA_530'
                                     and obs.tag(creator, 50) == a['playerId'])
                live_fel = Counter(e.get('verificationCreator') for e in actual.get('effects') or ()
                                   if e['id'] == fel_key[0] and e['untilEndOfTurn'])
                equivalent = min(sum((proven_fel & live_fel).values()), expected_effects[fel_key])
                expected_effects[fel_key] -= equivalent
                expected_effects[fel_expiring_key] += equivalent
            sister_key = ('EDR_846t3e', False)
            if (normalize_attachments and card['type'] == 'HERO' and actual.get('elusive')
                    and native_target.get('311') == native_target.get('332') == 1
                    and not expected_effects[sister_key]):
                sisters = {mapping[eid] for eid, row in obs.entities.items()
                           if eid in mapping and row['cardId'] == 'EDR_846t3' and not row['hidden']
                           and row['tags'].get('49') == 1 and row['tags'].get('50') == a['playerId']
                           and not row['tags'].get('188') and not row['tags'].get('1518')}
                linked = sum(e['id'] == sister_key[0] and e.get('verificationCreator') in sisters
                             for e in actual.get('effects') or ())
                actual_effects[sister_key] -= min(linked, actual_effects[sister_key])
            if normalize_attachments and actual.get('verificationIgnoresTaunt'):
                native_kayn = sum(
                    r['cardId']=='BT_187e2' and r['tags'].get('40')==card['entity'] and not r['hidden']
                    and r['tags'].get('49') not in (4,5) and obs.tag(r['tags'].get('313'),49)==1
                    and obs.entities.get(r['tags'].get('313'),{}).get('cardId') in ('BT_187','CORE_BT_187')
                    and obs.tag(r['tags'].get('313'),50)==a['playerId'] and not obs.tag(r['tags'].get('313'),188)
                    for r in obs.entities.values()) if expected_effects[('BT_187e2',False)] else 0
                expected_effects[('BT_187e2',False)] -= native_kayn
            if normalize_attachments and card['type']=='HERO' and card['atk']==actual['atk']:
                pair=('CS2_017o',True),('CATA_190pe',True)
                if expected_effects[pair[0]] and actual_effects[pair[1]]:
                    native_creators = Counter(mapping[r['tags']['313']] for r in temporal_actors
                        if r['cardId']=='CS2_017o' and not r['hidden'] and r['tags'].get('49')==1
                        and r['tags'].get('40')==card['entity'] and r['tags'].get('50')==a['playerId']
                        and r['tags'].get('338') and r['tags'].get('2')==5 and r['tags'].get('1284')==125466
                        and r['tags'].get('313') in mapping
                        and obs.entities.get(r['tags']['313'],{}).get('cardId')=='CATA_190p')
                    runtime_creators = Counter(e.get('verificationCreator') for e in actual.get('effects') or ()
                        if e['id']==pair[1][0] and e['untilEndOfTurn'])
                    copies = min(sum((native_creators & runtime_creators).values()),
                                 expected_effects[pair[0]], actual_effects[pair[1]])
                    expected_effects[pair[0]]-=copies
                    expected_effects[pair[1]]+=copies
            if normalize_attachments and expected_effects[('BE_044e',False)]>actual_effects[('BE_044e',False)]:
                recipe=actual.get('assembleRecipe') or ()
                upper, lower = obs.tag(card['entity'],4572), obs.tag(card['entity'],4573)
                if (len(recipe)==3 and max(upper,lower)>1 and recipe[1:] == [upper or recipe[0],lower or recipe[0]]
                        and sum(x!=recipe[0] for x in recipe[1:])==1 and expected_effects[('BE_044e',False)]==1):
                    expected_effects[('BE_044e',False)] -= 1
            if normalize_attachments and expected_effects[('BE_EVENT_103e', False)] and a['playerId'] == owner:
                active_pairs = {(pair['source'], pair['first'], pair['second'])
                                for pair in b.get('verificationTreasureFiendPairs') or ()}
                for eid, entity in obs.entities.items():
                    for pair in entity.get('observedTreasureFiendPairs', ()):
                        if card['entity'] not in (pair['firstCard'], pair['secondCard']):
                            continue
                        link = (mapping.get(eid), mapping.get(pair['firstCard']), mapping.get(pair['secondCard']))
                        if all(link) and link in active_pairs:
                            expected_effects[('BE_EVENT_103e', False)] -= 1
            if normalize_attachments and card['id']=='TLC_603' and ('TLC_603e3',False) in expected_effects:
                draw_links = Counter(e['verificationDrawLink'] for e in actual.get('effects') or []
                                     if e['id']=='TLC_603e' and e.get('verificationDrawLink'))
                for row in obs.entities.values():
                    if (row['cardId']=='TLC_603e3' and row['tags'].get('40')==card['entity']
                            and row['tags'].get('313')==card['entity'] and not row['hidden']
                            and row['tags'].get('49') not in (4,5) and not row['tags'].get('338')):
                        native_link = row['tags'].get('2')
                        linked = mapping.get(native_link)
                        if not draw_links[linked] and a['playerId'] != owner:
                            # An opaque draw can have a different engine deck-slot identity.
                            # Compare the exact publicly recorded last-drawn hand slot.
                            native_hand = obs.entities.get(native_link, {})
                            slot = obs.tag(native_link, 263)
                            if (native_hand.get('hidden') and obs.tag(a['entity'], 2166) == native_link
                                    and obs.tag(native_link, 49) == 3 and obs.tag(native_link, 50) == a['playerId']
                                    and 0 < slot <= len(b['hand'])):
                                linked = b['hand'][slot - 1]['entity']
                        if draw_links[linked]>0:
                            draw_links[linked]-=1
                            expected_effects[('TLC_603e3',False)]-=1
                            expected_effects[('TLC_603e',False)]+=1
            if normalize_attachments and card['id'] == 'CATA_139':
                key = ('CATA_139e', False)
                if 0 < expected_effects[key] < actual_effects[key]:
                    native_growth = [(obs.tag(eid, 2), obs.tag(eid, 3))
                                     for eid, row in obs.entities.items()
                                     if row['cardId'] == key[0] and not row['hidden'] and obs.tag(eid, 49) == 1
                                     and obs.tag(eid, 40) == obs.tag(eid, 313) == card['entity']
                                     and obs.tag(eid, 1284) == 122976 and not obs.tag(eid, 338)]
                    engine_growth = [e['verificationSymbiosis'] for e in actual.get('effects') or ()
                                     if e.get('verificationSymbiosis') and not e['untilEndOfTurn']
                                     and e.get('verificationCreator') == actual['entity']]
                    # Retail groups the repeated stat gains by limb. Check the two
                    # amounts and owner before treating split records as equivalent.
                    if (len(native_growth) == expected_effects[key] and len(engine_growth) == actual_effects[key]
                            and list(map(sum, zip(*native_growth))) == list(map(sum, zip(*engine_growth)))):
                        actual_effects[key] = expected_effects[key]
            if normalize_attachments and card['type']=='HERO' and ('GAME_004', False) in expected_effects:
                native_count = sum(row['cardId']=='GAME_004' and row['tags'].get('40')==card['entity']
                                   and row['tags'].get('313')==a['entity'] and not row['hidden']
                                   and row['tags'].get('49') not in (4,5) for row in temporal_actors)
                expected_effects[('GAME_004', False)] -= native_count
            if normalize_attachments and card['type'] == 'HERO' and actual['id'].startswith('HERO_10'):
                # Retail can emit Claws for Demon Claws. Both encode exactly
                # this temporary hero-attack layer. Keep strength and expiry checks.
                expected_effects[('HERO_10bpe', True)] += expected_effects.pop(('CS2_017o', True), 0)
                actual_effects[('HERO_10bpe', True)] += actual_effects.pop(('CS2_017o', True), 0)
            elif (normalize_attachments and card['type']=='HERO' and card['atk']==actual['atk']
                  and expected_effects[('CS2_017o',True)] and actual_effects[('HERO_10bpe',True)]):
                larvae=sum(row['cardId']=='CS2_017o' and not row['hidden'] and row['tags'].get('49')==1
                            and row['tags'].get('40')==card['entity'] and row['tags'].get('338')
                            and row['tags'].get('1284')==130109 and row['tags'].get('2')==1
                            and obs.entities.get(row['tags'].get('313'),{}).get('cardId')=='BE_720t10'
                            for row in obs.entities.values())
                if larvae<=actual_effects[('HERO_10bpe',True)]:
                    expected_effects[('CS2_017o',True)]-=larvae
                    expected_effects[('HERO_10bpe',True)]+=larvae
            expired_quote = expired_quotes.get(card['entity'])
            quote_matches = expired_quote is not None and actual['cost'] == expired_quote[0]
            if normalize_attachments and (card['cost'] == actual['cost'] or quote_matches):
                for marker,creator,target_type in [('TIME_606e','TIME_606','HERO_POWER'),
                                                    ('TTN_851e','TTN_851','SPELL')]:
                    key=(marker,False)
                    if card['type']!=target_type or expected_effects[key]>=actual_effects[key]:
                        continue
                    valid={mapping.get(row['entity']) for row in obs.entities.values()
                           if row['cardId']==creator and not row['hidden']
                           and (marker=='TIME_606e' and row['tags'].get('49')==1
                                and row['tags'].get('50')==a['playerId'] and not row['tags'].get('188')
                                and not row['tags'].get('1518') and a['handCount']<=3 and card['cost']==0
                                or marker=='TTN_851e' and row['tags'].get('49')==7
                                and row['tags'].get('50')!=a['playerId'])}
                    if quote_matches and marker == 'TTN_851e':
                        valid &= {mapping.get(source) for source in expired_quote[1]}
                    derived=sum(row['id']==marker and row.get('verificationCreator') in valid-{None}
                                for row in actual.get('effects') or ())
                    actual_effects[key]-=min(derived,actual_effects[key]-expected_effects[key])
            if (normalize_attachments and card['id']=='CAP_800' and card.get('reborn')==actual.get('reborn')
                    and card.get('reborn') and expected_effects[('CAP_800e',False)]>actual_effects[('CAP_800e',False)]):
                native_self_grants=sum(row['cardId']=='CAP_800e' and not row['hidden'] and row['tags'].get('49')==1
                                       and row['tags'].get('40')==row['tags'].get('313')==card['entity']
                                       and row['tags'].get('1284')==127060 for row in obs.entities.values())
                expected_effects[('CAP_800e',False)]-=min(native_self_grants,
                    expected_effects[('CAP_800e',False)]-actual_effects[('CAP_800e',False)])
            if normalize_attachments and card['type']=='HERO':
                if expected_effects[('END_006e',False)]:
                    timers=Counter((row['source'],row['remaining']) for row in b.get('verificationChronikarTimers') or ())
                    for row in temporal_actors:
                        tags=row['tags']
                        if (row['cardId']!='END_006e' or row['hidden'] or tags.get('40')!=card['entity']
                                or tags.get('49')!=1 or tags.get('1284')!=121063
                                or obs.entities.get(tags.get('313'),{}).get('cardId')!='END_006'):
                            continue
                        owner_turn = view['current'] == a['entity']
                        elapsed = tags.get('2', 0)
                        if elapsed not in (0, 1, 2) or elapsed == 0 and not owner_turn:
                            continue
                        remaining = 3 - elapsed - int(owner_turn)
                        key=(mapping.get(tags.get('313')), remaining)
                        if remaining == 0 and card['atk'] == actual['atk']:
                            expected_effects[('END_006e',False)] -= 1
                        elif timers[key]>0:
                            timers[key]-=1
                            expected_effects[('END_006e',False)]-=1
                # Native records Alexstrasza's full-health callback on the controller.
                # The engine attaches it to the hero who fires the callback.
                blessings=sum(row['cardId']=='CATA_307e' and row['tags'].get('40')==a['entity']
                              and row['tags'].get('49')==1 and not row['hidden']
                              and obs.entities.get(row['tags'].get('313'),{}).get('cardId')=='CATA_307'
                              for row in obs.entities.values())
                expected_effects[('CATA_307e',False)] += blessings
                for marker,creator in (('BE_250e','BE_250'),('TLC_835e','TLC_835')):
                    if (marker, False) not in expected_effects:
                        continue
                    if marker=='TLC_835e' and card.get('maxHealth')!=actual.get('maxHealth'):
                        continue
                    derived = sum(r['cardId']==marker and r['tags'].get('40')==card['entity']
                                  and not r['hidden'] and r['tags'].get('49') not in (4,5)
                                  and (obs.entities.get(r['tags'].get('313'),{}).get('cardId')==creator
                                       or marker=='TLC_835e' and r['tags'].get('2')==40
                                       and r['tags'].get('1284')==126055
                                       and obs.entities.get(r['tags'].get('313'),{}).get('cardId')=='JAIL_430')
                                  for r in temporal_actors)
                    expected_effects[(marker, False)] -= derived
            if normalize_attachments and expected_effects[('JAIL_330e', False)] and card['id'] == 'JAIL_330':
                expected_effects[('JAIL_330e', False)] -= sum(
                    row['cardId'] == 'JAIL_330e' and not row['hidden'] and row['tags'].get('49') == 1
                    and row['tags'].get('40') == row['tags'].get('313') == card['entity']
                    and row['tags'].get('1284') == 126620 and not any(row['tags'].get(key) for key in ('2', '3'))
                    for row in obs.entities.values())
            if normalize_attachments and expected_effects[('CAP_101e', True)] and obs.tag(card['entity'], 49) == 1:
                consumed = Counter(row['tags'].get('313') for row in obs.entities.values()
                                   if row['cardId'] == 'CAP_101e2'
                                   and row['tags'].get('49') == 4 and row['tags'].get('3') == 127013
                                   and row['tags'].get('2747') == row['tags'].get('2') == card['entity'])
                for row in obs.entities.values():
                    tags = row['tags']
                    if (row['cardId'] == 'CAP_101e' and not row['hidden'] and tags.get('49') == 1
                            and tags.get('40') == card['entity'] and tags.get('338')
                            and consumed[tags.get('313')] > 0):
                        consumed[tags['313']] -= 1
                        expected_effects[('CAP_101e', True)] -= 1
            if (normalize_attachments and expected_effects[('CAP_802e1', True)]
                    and obs.tag(card['entity'], 49) == 1):
                for grant in obs.entities.values():
                    tags = grant['tags']
                    if (grant['cardId'] != 'CAP_802e1' or grant['hidden'] or tags.get('49') != 1
                            or tags.get('40') != card['entity'] or not tags.get('338')
                            or tags.get('1284') != 127062):
                        continue
                    completed = {
                        row['tags'].get('313') for row in obs.entities.values()
                        if row['cardId'] == 'CAP_802' and not row['hidden']
                        and row['tags'].get('49') == 4 and row['tags'].get('1452') == 127063
                        and row['tags'].get('50') == tags.get('50')
                    }
                    if any(row['entity'] in completed and row['cardId'] == 'CAP_101e3' and not row['hidden']
                           and row['tags'].get('313') == tags.get('313')
                           and row['tags'].get('2') == card['entity']
                           and row['tags'].get('1284') == 127062 for row in obs.entities.values()):
                        # Native removes the hand icon at turn end, after its real controller watcher has fired.
                        expected_effects[('CAP_802e1', True)] -= 1
            if (normalize_attachments and native_target.get('4726',0)>0 and actual.get('preparing')
                    and expected_effects[('JAIL_907e02', False)] and actual_effects[('JAIL_907e02', True)]):
                locks = sum(row['cardId'] == 'JAIL_907e02' and not row['hidden']
                            and row['tags'].get('49') == 1 and not row['tags'].get('338')
                            and row['tags'].get('40') == row['tags'].get('313') == card['entity']
                            and row['tags'].get('50') == native_target.get('50')
                            and row['tags'].get('1284',0)>0 for row in obs.entities.values())
                locks = min(locks, expected_effects[('JAIL_907e02', False)], actual_effects[('JAIL_907e02', True)])
                # The native marker omits the duration bit but is retired by its turn-end callback.
                expected_effects[('JAIL_907e02', False)] -= locks
                expected_effects[('JAIL_907e02', True)] += locks
            if normalize_attachments and ('NEW_1308e',True) in expected_effects:
                for row in obs.entities.values():
                    source=row['tags'].get('313')
                    cid=obs.entities.get(source,{}).get('cardId')
                    if (row['cardId']=='NEW_1308e' and row['tags'].get('40')==card['entity'] and not row['hidden']
                            and row['tags'].get('49') not in (4,5) and row['tags'].get('338')
                            and cid in ('TLC_515','TLC_464','TLC_435','TLC_900')
                            and any(r['cardId']==cid+'e' and r['tags'].get('313')==source
                                    and r['tags'].get('2')==card['entity']
                                    and (r['tags'].get('49')==1 and obs.tag(card['entity'],49)==3
                                         or r['tags'].get('49')==4 and obs.tag(card['entity'],49)!=3)
                                    for r in obs.entities.values())):
                        expected_effects[('NEW_1308e',True)] -= 1
            if normalize_attachments and card['type']=='HERO' and expected_effects[('BE_557e2',False)]:
                timers=Counter((row['source'],row['remaining']) for row in b.get('verificationSeteshTimers') or ())
                for row in obs.entities.values():
                    t=row['tags']
                    if (row['cardId']!='BE_557e2' or row['hidden'] or t.get('40')!=card['entity']
                            or t.get('49')!=1 or obs.entities.get(t.get('313'),{}).get('cardId')!='BE_557'):
                        continue
                    remaining=t.get('2',0)
                    if remaining not in (1,2) and row.get('attachmentOwnerTurns',0)>0:
                        remaining=2-(obs.tag(a['entity'],20)-row['attachmentOwnerTurns'])
                    key=(mapping.get(t.get('313')),remaining)
                    if timers[key]>0:
                        timers[key]-=1
                        expected_effects[('BE_557e2',False)] -= 1
            if normalize_attachments and ('SCH_158e2', False) in expected_effects and card['cost'] == actual['cost']:
                # Native exposes children of the Outcast aura as per-card
                # records. The engine holds the single controller aura instead.
                native_children = [r for r in obs.entities.values()
                                   if r['cardId'] == 'SCH_158e2' and r['tags'].get('40') == card['entity']
                                   and not r['hidden'] and r['tags'].get('49') not in (4, 5)]
                derived = sum(obs.entities.get(r['tags'].get('313'), {}).get('cardId') == 'YOP_001e'
                              for r in native_children)
                expected_effects[('SCH_158e2', False)] -= derived
            if (normalize_attachments and card['type']=='MINION' and card['cost']==actual['cost']
                    and obs.tag(card['entity'],49)==3 and expected_effects[('JAIL_890e',False)]):
                expected_effects[('JAIL_890e',False)] -= sum(
                    row['cardId']=='JAIL_890e' and not row['hidden'] and row['tags'].get('49')==1
                    and row['tags'].get('40')==card['entity'] and row['tags'].get('1284')==127155
                    and obs.entities.get(source,{}).get('cardId')=='JAIL_890' and obs.tag(source,49)==1
                    and not obs.tag(source,188) and not obs.tag(source,1518)
                    for row in obs.entities.values() for source in (row['tags'].get('313'),))
            if normalize_attachments and ('CATA_153e', False) in expected_effects and card['atk']==actual['atk']:
                # Native child of Al'Akir's position-based attack aura. The
                # older bridges apply the aura without emitting child actors.
                details = [r for r in obs.entities.values()
                           if r['cardId']=='CATA_153e' and r['tags'].get('40')==card['entity']
                           and not r['hidden'] and r['tags'].get('49') in (0,1,None)]
                target_position = obs.tag(card['entity'],263)
                derived = sum(obs.entities.get(source,{}).get('cardId') in ('CATA_565t','CATA_153t','CATA_153t1')
                              and obs.tag(source,49)==1 and not obs.tag(source,188)
                              and obs.tag(source,50)==obs.tag(card['entity'],50)
                              and abs(obs.tag(source,263)-target_position)==1
                              for source in (r['tags'].get('313') for r in details) if source)
                expected_effects[('CATA_153e', False)] -= max(0, derived - actual_effects[('CATA_153e', False)])
            if normalize_attachments and ('GBL_008e', False) in expected_effects and card['cost']==actual['cost']:
                details = [r for r in obs.entities.values() if r['cardId']=='GBL_008e'
                           and r['tags'].get('40')==card['entity'] and not r['hidden']
                           and r['tags'].get('49') not in (4,5) and not r['tags'].get('338')]
                parts = {'TLC_100t1':117779,'TLC_100t2':117780,'TLC_100t3':117781}
                for row in details:
                    source = row['tags'].get('313')
                    part = parts.get(obs.entities.get(source, {}).get('cardId'))
                    if part and part in (obs.tag(source,471),obs.tag(source,472)):
                        expected_effects[('GBL_008e', False)] -= 1
            if (normalize_attachments and card['id']=='CAP_805t' and expected_effects[('CAP_805e',False)]==0
                    and actual_effects[('CAP_805e',False)]>0):
                reference=obs.entities.get(card['entity'],{})
                payload=reference.get('slimeCapturedCards')
                actual_payload=[row.get('verificationSlime') for row in actual.get('effects') or ()
                                if row['id']=='CAP_805e']
                if reference.get('slimeCaptureEvidence')=='native_destroy_block_prefix' and payload:
                    expected_payload=[dict(row,cardId=aliases.get(row['cardId'],row['cardId'])) for row in payload]
                    if actual_payload==expected_payload:
                        actual_effects[('CAP_805e',False)]=0
            if normalize_attachments and expected_effects[('GBL_011e',False)] and card['cost']==actual['cost']:
                parents={row['entity'] for row in obs.entities.values() if row['cardId']=='BE_784t4e'
                         and row['tags'].get('49')==1 and row['tags'].get('40')==a['entity']
                         and row['tags'].get('50')==a['playerId']}
                if len(parents)==b.get('verificationDomainCount',0)>0:
                    children=sum(row['cardId']=='GBL_011e' and not row['hidden'] and row['tags'].get('49')==1
                                 and row['tags'].get('40')==card['entity'] and row['tags'].get('313') in parents
                                 for row in obs.entities.values())
                    expected_effects[('GBL_011e',False)]-=children
            if expected_effects != actual_effects:
                attachments.append(dict(entity=card['entity'], card=card['id'],
                                        missing=list((expected_effects - actual_effects).items()),
                                        extra=list((actual_effects - expected_effects).items())))
    return diffs, attachments


def starting_deck_evidence(checkpoint, artifact, deck_info, revealed_originals, owner):
    """Physical original cards and the recorder's independently stored decklist."""
    if checkpoint['observationEpoch']!=0:
        return []
    recorded = recorder_deck_counts(artifact, deck_info, owner)
    own_cards = list(recorded.elements()) if recorded else []
    evidence = []
    for player in (1,2):
        ids = [row['entity'] for row in checkpoint['entities'] if row.get('initialDeckOwner')==player]
        if (player==owner and len(own_cards)==len(ids) and bool(own_cards)
                and not Counter(revealed_originals[eid] for eid in ids if eid in revealed_originals) - recorded):
            evidence.append(dict(player=player,cards=own_cards,complete=True))
            continue
        cards = [revealed_originals[eid] for eid in ids if eid in revealed_originals]
        if cards:
            evidence.append(dict(player=player,cards=cards,complete=len(cards)==len(ids)))
    return evidence


def recorder_deck_counts(artifact, deck_info, owner):
    """Read the recorder's original list from either copy written by the importer."""
    opening = artifact['events'][0]
    recorded = artifact.get('recordedDeck')
    signed = (deck_info or {}).get('sourceSha256') == artifact['source']['sha256']
    sidecar = deck_info.get('recordedDeck') if deck_info and signed else None
    if not recorded:
        recorded = sidecar
    if (opening['op'] != 'create_game'
            or opening['game']['tags'].get('20', 0) > 1 or not recorded
            or str(artifact['source'].get('format')) != '2'
            or artifact['source'].get('decisionPlayerId') != owner
            or not isinstance(recorded,list)):
        return Counter()
    def counts(cards):
        if (not isinstance(cards,list) or any(not isinstance(c,dict) or not isinstance(c.get('cardId'),str)
                or not c['cardId'] or type(c.get('count')) is not int or not 1 <= c['count'] <= 2 for c in cards)):
            return Counter()
        dist = Counter({c['cardId']:c['count'] for c in cards})
        return dist if len(dist)==len(cards) else Counter()
    deck = counts(recorded)
    if sidecar and counts(sidecar) != deck:
        return Counter()
    size = deck.total()
    if size != 30 and (size != 40 or deck['TIME_005'] != 1
                      or any(deck[f'TIME_005t{i}'] != 1 for i in range(1, 10))):
        return Counter()
    return deck


def add_initial_membership_evidence(checkpoint, artifact, owner, deck_info=None):
    """Prove the recorder's physical deck, including directly published mulligan cards."""
    events = artifact['events']
    opening = events[0]
    deck = recorder_deck_counts(artifact, deck_info, owner)
    if checkpoint['observationEpoch'] != 0 or not deck:
        return
    size = deck.total()
    entities = {row['entity']: row for row in checkpoint['entities']}
    original = {eid for eid, row in entities.items() if row.get('initialDeckOwner') == owner}
    missing = size - len(original)
    if missing > 0:
        born = {}
        offered = []
        for event in events[1:]:
            if event['index'] > checkpoint['eventIndex'] or event['op'] == 'block_start':
                break
            if event['op'] == 'full_entity':
                born[event['entity']] = event
            if event['op'] == 'entity_choices':
                choice = event['control']
                if choice['choiceType'] == 1 and choice['source'] == opening['game']['entity'] and choice['playerId'] == owner:
                    offered.append(choice['entities'])
        if len(offered) != 1 or len(set(offered[0])) != len(offered[0]):
            return
        offered_cards = offered[0]
        if len(offered_cards) == missing + 1:
            # Some captures include the game-granted Coin in the opening offer.
            # It is a public spell entity outside the recorder's deck multiset.
            coin = born.get(offered_cards[-1], {})
            tags = coin.get('tags', {})
            game = opening['game']['entity']
            if (coin.get('cardId') and not deck[coin['cardId']]
                    and (tags.get('49'), tags.get('50'), tags.get('202'), tags.get('263'),
                         tags.get('313'), tags.get('2088')) == (3, owner, 5, missing+1, game, 1)
                    and tags.get('385', game) == game
                    and offered_cards[-1] in entities and offered_cards[-1] not in original):
                offered_cards = offered_cards[:-1]
        if len(offered_cards) != missing:
            return
        opening_cards = {}
        for position, eid in enumerate(offered_cards, 1):
            event = born.get(eid, {})
            tags = event.get('tags', {})
            if (eid not in entities or eid in original or tags.get('49') != 3 or tags.get('50') != owner
                    or tags.get('263') != position or tags.get('313') or tags.get('385') or not event.get('cardId')):
                return
            opening_cards[eid] = event['cardId']
        if Counter(opening_cards.values()) - deck:
            return
        for eid in opening_cards:
            entities[eid]['initialDeckOwner'] = owner
    elif missing:
        return
    checkpoint['ruleHistory']['coverage'].append(f'initial_membership:{owner+1}')


def forced_original_identities(checkpoint,deck_evidence,observed_originals,redefined,owner):
    deck=next((row['cards'] for row in deck_evidence if row['player']==owner and row['complete']),None)
    if not deck:
        return {}
    entities=[row['entity'] for row in checkpoint['entities'] if row.get('initialDeckOwner')==owner]
    if len(entities)!=len(deck):
        return {}
    all_cards=Counter(deck)
    witnessed=Counter(observed_originals[entity] for entity in entities if entity in observed_originals)
    if witnessed-all_cards:
        return {}
    residual=all_cards-witnessed
    if len(residual)!=1:
        return {}
    card_id=next(iter(residual))
    return {entity:dict(cardId=card_id,evidence='exhaustive_initial_deck_multiset')
            for entity in entities if entity not in observed_originals and entity not in redefined}


def revealed_ectoplasm_payload(obs, reveal):
    if reveal['cardId']!='CAP_805t' or not obs.entities.get(reveal['entity'],{}).get('hidden'):
        return None
    tags=reveal['tags']
    source,owner=tags.get('313'),tags.get('50')
    if (not source or owner not in (1,2) or tags.get('1284')!=127092
            or obs.tag(reveal['entity'],385)!=source or obs.entities.get(source,{}).get('cardId')!='CAP_805'):
        return None
    payloads=[e['slimeCapturedCards'] for eid,e in obs.entities.items() if e['cardId']=='CAP_805e'
              and obs.tag(eid,40)==obs.players.get(owner) and obs.tag(eid,313)==source
              and obs.tag(eid,1284)==127092 and e.get('slimeCaptureEvidence')=='native_destroy_block_prefix'
              and e.get('slimeCapturedCards')]
    return payloads[0] if len(payloads)==1 else None


def root_reveal(obs, action, events, positions, owner):
    wanted = action['action']
    source = wanted.get('source')
    if (wanted['kind'] not in ('play','trade') or action['player'] == owner or obs.tag(source, 49) != 3
            or not obs.entities.get(source, {}).get('hidden')):
        return None
    packets = events[bisect_right(positions, action['pre']):bisect_right(positions, action['root_end'])]
    return next((row for row in packets if row['op'] == 'show_entity' and row['entity'] == source
                 and row.get('cardId') and (wanted['kind']=='trade' or row['cardId']==action.get('cardId'))), None)


def revealed_grove_draw(action, reveal):
    tags = reveal.get('tags', {})
    count = tags.get('2')
    if (action['action']['kind'] == 'play' and reveal.get('cardId') == 'FIR_911'
            and reveal['entity'] == action['source'] and tags.get('50') == action['player']
            and tags.get('202') == 5 and tags.get('49') == 1
            and count in (1, 2, 3) and tags.get('3') == 4 - count):
        return count
    return None


def hidden_payment(obs, action, reveal, events, positions):
    """Read only direct native payment, before the first nested effect."""
    if action['action']['kind']!='play':
        return None
    actor = action['player']
    player = obs.players[actor]
    hero = obs.view()['players'][actor - 1]['hero']
    hero_id = hero['entity'] if hero else None
    tracked = {(player, 25): obs.tag(player, 25), (player, 295): obs.tag(player, 295),
               (hero_id, 44): obs.tag(hero_id, 44)}
    before = dict(tracked)
    packets = events[bisect_right(positions, action['event']):bisect_right(positions, action['root_end'])]
    pre_health_quote = 0
    for row in packets:
        if row['op'] in ('block_start', 'sub_spell_start'):
            break
        if row['op'] == 'tag_change' and not row.get('definitionChange'):
            key = row['entity'], row['tag']
            if key in tracked:
                tracked[key] = row['value']
            elif key == (hero_id, 4580):
                pre_health_quote = row['value']
    mana = tracked[player, 25] - before[player, 25] + before[player, 295] - tracked[player, 295]
    health = tracked[hero_id, 44] - before[hero_id, 44]
    source = reveal['entity']
    creator = obs.tag(source, 385)
    maker = obs.entities.get(creator, {}).get('cardId')
    native_tags = reveal.get('tags', {})
    if health == 0 and pre_health_quote > 0 and pre_health_quote == native_tags.get('48'):
        # Onyxia can replace the Health loss inside a nested trigger. The
        # native pre-payment number plus the card's own marker proves the quote.
        if any(row['op']=='show_entity' and row.get('cardId')=='CATA_155e2'
               and row['tags'].get('40')==source and row['tags'].get('313')==creator
               and obs.tag(row['entity'],49)==1 for row in packets):
            health = pre_health_quote
    if (mana == 0 and health > 0 and maker in ('CATA_780t', 'CATA_155t', 'CATA_155t1')
            and creator in (native_tags.get('313'), native_tags.get('385'))):
        return dict(kind='health', amount=health, maker=creator, entity=source, event=reveal['index'])
    if (mana == 0 and health > 0 and maker == 'TLC_467' and native_tags.get('202') == 5
            and native_tags.get('313') == creator and native_tags.get('1284') == 118277
            and any(row['op'] == 'show_entity' and row.get('cardId') == 'TLC_467e'
                    and row['tags'].get('40') == source and row['tags'].get('313') == creator
                    and row['tags'].get('1284') == 118277 and obs.tag(row['entity'], 49) == 1
                    for row in packets)):
        return dict(kind='health', amount=health, maker=creator, entity=source, event=reveal['index'])
    if health == 0 and (mana > 0 or mana == 0 and native_tags.get('48') == 0):
        return dict(kind='mana', amount=mana, entity=source, event=reveal['index'])
    return None


def witnessed_held_stat_layer(obs, action, reveal, layer, events, positions):
    """Tie a concealed enchantment's physical birth to its earlier hand/deck grant."""
    card = layer['cardId']
    host, actor = reveal['entity'], layer['entity']
    tags = layer['tags']
    creator = tags.get('313')
    owner = action['player']
    shown = reveal['tags']
    if (shown.get('202') != 4 or shown.get('50') != owner or shown.get('49') != 1
            or obs.tag(host, 49) != 3 or obs.tag(creator, 50) != owner
            or tags.get('49') != 1 or tags.get('338', 0)
            or card == 'BE_856e' and (shown.get('200') != 20 or tags.get('2', -1) < 0 or tags.get('3', 0) <= 0)):
        return False
    stack = []
    host_zone, host_owner = None, None
    born = False
    for packet in events[:bisect_right(positions, action['pre'])]:
        op = packet['op']
        if op in ('reset_game', 'create_game'):
            stack.clear()
            host_zone, host_owner, born = None, None, False
        elif op == 'block_start':
            stack.append(packet)
        elif op == 'block_end' and stack:
            stack.pop()
        if packet.get('entity') == host:
            values = packet.get('tags', {})
            if op == 'tag_change':
                values = {str(packet['tag']): packet['value']}
            host_zone = values.get('49', host_zone)
            host_owner = values.get('50', host_owner)
            if op == 'change_entity' or host_zone not in (2, 3) or host_owner != owner:
                born = False
        if packet.get('entity') != actor:
            continue
        if op in ('show_entity', 'change_entity'):
            born = False
        if op != 'full_entity':
            continue
        born = False
        if (packet.get('cardId') or packet['tags'].get('49') != 6 or packet['tags'].get('50') != owner
                or host_zone not in (2, 3) or host_owner != owner or not stack
                or stack[-1].get('source') != creator):
            continue
        if card == 'BE_856e':
            born = stack[-1]['blockType'] == 3
        elif len(stack) > 1:
            inner, outer = stack[-1], stack[-2]
            born = ((outer['blockType'], outer.get('triggerKeyword'), outer.get('source'),
                     inner['blockType'], inner.get('triggerKeyword')) == (5, 217, creator, 5, 4533))
    return born


def hidden_hand_attachments(obs, action, reveal, events, positions):
    """Recognize pre-existing hand buffs shown before the card's first effect."""
    source_cards = {'BE_207e': 'BE_207', 'BE_725e2': 'BE_725', 'CATA_458e': 'CATA_458', 'BE_154e': 'BE_154',
                    'BE_571e': 'BE_571', 'TIME_609t2e': 'TIME_609t2', 'TIME_005t2e': 'TIME_005t2',
                    'CATA_213e': 'CATA_213', 'CATA_213e2': 'CATA_213', 'CAP_407e': 'CAP_407',
                    'CATA_136e': 'CATA_136', 'TLC_467e': 'TLC_467', 'BE_036e2': 'BE_036',
                    'BE_221e2':'BE_221', 'BE_090e1':'BE_090t3', 'CAP_405t5e':'CAP_405t5', 'BE_801e':'BE_801',
                    'BE_870e':'BE_870', 'BE_856e':'BE_856', 'DINO_421e':'DINO_421',
                    'GBL_003e':'JAIL_509e', 'GBL_004e':'TLC_EVENT_400', 'BE_208e':'BE_208', 'CAP_405t7e':'CAP_405t7',
                    'TIME_003e':'TIME_003', 'TIME_037e':'TIME_037', 'TIME_615e':'TIME_615', 'TLC_231e':'TLC_231',
                    'JAIL_448e':'JAIL_448', 'GBL_001e':'JAIL_448', 'SW_047e':'CORE_SW_047', 'TLC_222e':'TLC_222',
                    'CS3_025e':'JAIL_883', 'BE_094e':'BE_094', 'JAIL_387e':'JAIL_387',
                    'JAIL_387e2':'JAIL_387', 'JAIL_866e':'JAIL_866', 'CAP_802e1':'CAP_802', 'EDR_495e':'EDR_495',
                    'CATA_161e':'CATA_161', 'CATA_213e':'CATA_213', 'CATA_213e2':'CATA_213', 'EDR_874e':'EDR_874',
                    'TIME_016e':'TIME_016', 'BE_740e':'BE_740', 'CFM_753e':'CORE_CFM_753'}
    source_cards.update({f'EDR_100t{suffix}':f'EDR_100t{token}' for suffix,token in
                         [('e',''),('1e','1'),('2e','2'),('3e','3'),('5e','5'),('6e','6'),
                          ('7e','7'),('8e1','8'),('9e','9'),('13e','13')]})
    recipe_ids = {'BE_094e':129805, 'JAIL_387e':126598, 'JAIL_387e2':126598, 'JAIL_866e':126205,
                  'CAP_802e1':127062, 'EDR_495e':115027, 'TIME_005t2e':119434, 'CATA_136e':122975, 'TLC_467e':118277, 'BE_036e2':128132,
                  'BE_801e':131177, 'BE_740e':130973, 'CFM_753e':102196,
                  'BE_856e':129937, 'DINO_421e':118617}
    recipe_ids.update(CATA_161e=123547,CATA_213e=123151,CATA_213e2=123151,EDR_874e=116980,TIME_016e=119964,TIME_037e=120547)
    host_type = reveal.get('tags', {}).get('202')
    if host_type not in (4, 5, 39):
        return []
    rows = events[bisect_right(positions, reveal['index']):bisect_right(positions, action['root_end'])]
    result = {}
    for row in rows:
        if row['op'] in ('block_start', 'sub_spell_start'):
            break
        card = row.get('cardId')
        if row['op'] != 'show_entity' or card not in source_cards:
            continue
        if card not in ('BE_221e2','GBL_003e','GBL_004e','CAP_802e1') and (host_type == 5) != (card in ('CATA_458e', 'TLC_467e', 'EDR_874e', 'BE_801e','BE_870e')):
            continue
        if host_type==39 and card not in ('BE_221e2','GBL_003e'):
            continue
        eid, tags = row['entity'], row['tags']
        old = obs.entities.get(eid)
        creator = obs.entities.get(tags.get('313'), {}).get('cardId')
        if card in ('BE_740e', 'CFM_753e'):
            host = reveal['tags']
            source = tags.get('313')
            if (host_type != 4 or host.get('49') != 1 or tags.get('49') != 1
                    or obs.tag(eid,49) != 1 or obs.tag(reveal['entity'],49) != 3
                    or obs.tag(source,50) != action['player']):
                continue
            if card == 'BE_740e' and (host.get('313') != source or host.get('1284') != 130973
                                     or obs.tag(reveal['entity'],385) != source):
                continue
        if card == 'BE_870e':
            turn = obs.tag(obs.game, 20)
            host = reveal['tags']
            if (not old or old.get('boardEntryTurn') != turn or obs.tag(eid,49) != 1
                    or reveal['cardId'] not in ('TTN_851','FIR_902','BE_085')
                    or host.get('49') != 7 or host.get('48') != 0
                    or host.get('313') != tags.get('313') or obs.tag(reveal['entity'],385) != tags.get('313')
                    or host.get('1284') != 131008 or tags.get('1284') != 131008 or tags.get('338') != 1):
                continue
            row = dict(row, tags={**tags, '31273': turn})
        proven_cost_layer = card=='GBL_003e' and (creator,tags.get('1284')) in (
            ('TLC_364',118265),('CORE_GIL_836',120572),('GIL_836',120572),
            ('CATA_154t',125451),('CATA_154t1',125503))
        direct_runthak_layer = card == 'CS3_025e' and creator in ('CS3_025', 'CORE_CS3_025') and tags.get('1284') == 66858
        composite_runthak_layer = (card == 'CS3_025e' and creator == 'JAIL_883' and tags.get('1284') == 126472
                                    and obs.tag(tags.get('313'), 4573) == 66858)
        # Deja Vu copies the buffed opposing card and retains its original enchantment owner.
        copy = reveal['tags']
        deja_vu_fleshshape = (card == 'BE_571e' and creator == 'BE_571' and tags.get('1284') == 130565
                              and tags.get('50') == obs.tag(tags.get('313'), 50)
                              and copy.get('1284') == 120647
                              and obs.entities.get(copy.get('313'), {}).get('cardId') == 'TIME_039'
                              and copy.get('313') == obs.tag(reveal['entity'], 385)
                              and obs.tag(copy['313'], 50) == action['player'])
        # Twisted Treant debuffs a minion in each player's hand. The revealed
        # enchantment keeps its creator's controller on the opposing card.
        treant_layer = (card == 'EDR_495e' and creator == 'EDR_495'
                        and tags.get('50') == obs.tag(tags.get('313'), 50)
                        and reveal['tags'].get('50') == action['player'])
        if (not old or old.get('cardId') not in ('', None, card) or obs.tag(eid, 49) not in (1, 6)
                or tags.get('40') != reveal['entity'] or tags.get('202') != 6
                or (not (deja_vu_fleshshape or treant_layer) and tags.get('50') != action['player'])
                or obs.tag(eid, 50) != tags.get('50')
                or (card=='SW_047e' and tags.get('1284') != 129847)
                or (card=='CS3_025e' and not (direct_runthak_layer or composite_runthak_layer))
                or (card=='TIME_615e' and (tags.get('1284') != 121014 or not tags.get('338')))
                or (card in recipe_ids and tags.get('1284') != recipe_ids[card])
                or (creator != source_cards[card] and not (proven_cost_layer or direct_runthak_layer)
                    and not (card=='GBL_004e'
                             and obs.entities.get(tags.get('313'), {}).get('cardId','').startswith('BE_781')
                             and tags.get('1284',0)>0))):
            continue
        if card in ('BE_856e', 'DINO_421e') and not witnessed_held_stat_layer(obs, action, reveal, row, events, positions):
            continue
        result[eid] = row
    return list(result.values())



def revealed_blackwing_breath(obs, reveal):
    tags = reveal.get('tags', {})
    creator = tags.get('313')
    source = obs.entities.get(creator, {})
    if (reveal.get('cardId') == 'CATA_464t' and tags.get('1284') == 122759
            and source.get('cardId') == 'CATA_464' and tags.get('50') == obs.tag(creator, 50)
            and creator == obs.tag(reveal['entity'], 385) and tags.get('2', -1) >= 0):
        return tags['2']
    return None


def attachment_reveal(obs, action, events, positions):
    if action['action']['kind']!='play':
        return None
    source=action['action'].get('source')
    if obs.tag(source,49)!=3:
        return None
    rows=events[bisect_right(positions,action['pre']):bisect_right(positions,action['root_end'])]
    reveal=next((row for row in rows if row['op']=='show_entity' and row['entity']==source
                 and row.get('cardId')==action.get('cardId')),None)
    if reveal:
        payment = hidden_payment(obs,action,reveal,events,positions)
        held_copy = reveal['cardId'] == 'JAIL_432' and reveal['tags'].get('386') == 1
        if (held_copy or hidden_hand_attachments(obs,action,reveal,events,positions)
                or (payment and payment['kind']=='health') or revealed_blackwing_breath(obs, reveal) is not None):
            return reveal
    return None


def elise_location_recipe(obs, action, cards):
    if action['action']['kind'] != 'activate':
        return None
    source = action.get('source')
    body = obs.entities.get(source, {})
    card_id = body.get('cardId')
    if card_id not in ('TLC_100t1', 'TLC_100t2', 'TLC_100t3') or obs.tag(source,49)!=1:
        return None
    tier = card_id[-1]
    parts = [obs.tag(source,tag) for tag in (471,472)]
    allowed = {cards.get(card_id+str(i),{}).get('dbfId') for i in range(1,7 if tier=='1' else 8)}
    if parts[0]!=parts[1] and all(part>0 and part in allowed for part in parts):
        return parts
    return None


def temporary_hand_evidence(obs):
    from_catacombs = {}
    for choice in obs.completed_choices.values():
        if (len(choice['selected'])!=1
                or obs.entities.get(choice['source'],{}).get('cardId')!='TLC_451'):
            continue
        offer=choice['selected'][0]
        linked=obs.tag(offer,1565)
        if (linked and obs.tag(offer,313)==choice['source'] and obs.tag(offer,1284)==117892
                and obs.tag(linked,50)==choice['player']):
            from_catacombs[linked]=choice['source']
    evidence = {}
    for card in obs.entities.values():
        eid=card['entity']
        if obs.tag(eid,49)!=3 or not card.get('hidden'):
            continue
        maker=obs.tag(eid,385)
        if (obs.entities.get(maker,{}).get('cardId')=='TLC_469' and obs.tag(eid,50)==obs.tag(maker,50)
                and obs.tag(maker,49)==4):
            evidence[eid]=maker
        elif (obs.entities.get(maker, {}).get('cardId') == 'EDR_449p' and obs.kind(maker) == 10
              and obs.tag(eid, 50) == obs.tag(maker, 50) == obs.current()):
            # Every card produced by Blessing of the Moon expires at that owner's turn end.
            evidence[eid]=maker
        elif (maker and (well:=card.get('wellHandResidence')) and well['source']==maker
              and well['owner']==obs.tag(eid,50)==obs.current()):
            evidence[eid]=maker
        elif eid in from_catacombs:
            evidence[eid]=from_catacombs[eid]
    return evidence


def concealed_secret_payment(obs,action,events,positions,owner,reveals,cards):
    source=action.get('source')
    if (action['player']==owner or action.get('cardId') or action['action']['kind']!='play'
            or obs.tag(source,49)!=3 or not obs.entities.get(source,{}).get('hidden')):
        return None
    evidence=reveals.get(source)
    if not evidence or evidence['evidence_event']<=action['root_end']:
        return None
    if cards.get(evidence['cardId'],{}).get('tags',{}).get('SECRET')!=1:
        return None
    root=events[bisect_right(positions,action['event']):bisect_right(positions,action['root_end'])]
    controller=obs.players[action['player']]
    total,used,temp=obs.tag(controller,26),obs.tag(controller,25),obs.tag(controller,295)
    before=(total,used,temp)
    latest={}
    for row in root:
        if row['op'] in ('block_start','sub_spell_start'):
            break
        if row['op']!='tag_change' or row.get('definitionChange'):
            continue
        tag,value=row['tag'],row['value']
        if row['entity']==controller:
            if tag==26: total=value
            if tag==25: used=value
            if tag==295: temp=value
        if row['entity']==source and tag in (48,466,49):
            latest[tag]=value
            if tag==49 and value==7:
                break
    paid=used-before[1]+before[2]-temp
    if latest.get(49)!=7 or total!=before[0] or latest.get(48)!=paid or latest.get(466)!=paid or paid<0:
        return None
    if any(row['op'] in ('change_entity','reset_game') and (row.get('entity')==source or row['op']=='reset_game')
           for row in events[bisect_right(positions,action['pre']):bisect_right(positions,evidence['evidence_event'])]):
        return None
    return dict(cardId=evidence['cardId'],evidence_event=evidence['evidence_event'],paid=paid,entity=source)


def recorded_amalgam_bonus(packets, source):
    counter, active, keywords = None, False, []
    for row in packets:
        if row['op']=='block_start' and row['source']==source and row['blockType']==3:
            active=True
        elif row['op']=='block_end' and active:
            break
        elif row['op']=='tag_change' and row['entity']==source:
            if not active and row['tag']==2 and 1<=row['value']<=8:
                counter=row
            if active and row['tag'] in BONUS_KEYWORDS and row['value']==1:
                keywords.append(row['tag'])
    if counter and len(keywords)==len(set(keywords))==counter['value']:
        return dict(event=counter['index'],count=counter['value'],keywords=keywords)
    return None


def recorded_ghuun_budget(action, events, positions):
    if action.get('cardId')!='BE_287' or action['action']['kind']!='play':
        return None
    source=action['source']
    packets=events[bisect_right(positions,action['event']):bisect_right(positions,action['root_end'])]
    start=next((index for index,row in enumerate(packets) if row['op']=='block_start'
                and row['blockType']==3 and row['source']==source),None)
    if start is None:
        return None
    for row in packets[start+1:]:
        if row['op'] in ('block_end','block_start','full_entity','show_entity'):
            break
        if row['op']=='tag_change' and row['entity']==source and row['tag']==2 and row['value']>=6:
            actual={p['entity'] for p in packets if p.get('cardId')=='BE_287e2' and p['op']=='show_entity'
                    and p['tags'].get('313')==source and p['tags'].get('1284')==130341}
            if len(actual)==row['value']:
                return dict(entity=source,event=row['index'],budget=row['value'])
            break
    return None


def opening_beatrix_copies(events, before):
    """Recognize the ten physical minions from Beatrix's opening deck effect."""
    copies = {}
    for i, row in enumerate(events):
        if row['index'] >= before:
            break
        if (i==0 or row['op']!='show_entity' or row.get('cardId')!='JAIL_397'
                or (row['tags'].get('49'),row['tags'].get('202'))!=(2,4)):
            continue
        source, owner = row['entity'], row['tags'].get('50')
        header = events[i-1]
        if header['op']!='block_start' or (header['blockType'],header['source'])!=(5,source):
            continue
        batch = events[i+1:i+21]
        end = i+21
        if end<len(events) and events[end]['op']=='hide_entity' and events[end].get('entity')==source:
            end += 1
        if end<len(events) and events[end]['op']=='tag_change' and (
                events[end]['entity'],events[end]['tag'],events[end]['value'])==(source,410,0):
            end += 1
        if end>=len(events) or events[end]['op']!='block_end' or events[end]['index']>=before:
            continue
        linked = {}
        for born, link in zip(batch[::2], batch[1::2]):
            if (born['op']!='full_entity' or born.get('cardId')
                    or (born['tags'].get('49'),born['tags'].get('50'))!=(2,owner)
                    or link['op']!='tag_change' or (link['entity'],link['tag'],link['value'])!=(born['entity'],385,source)):
                break
            linked[born['entity']] = (source, owner, link['index'])
        if len(linked)==10:
            copies.update(linked)
    return copies


def recorded_ready_play(action, packets, draws, mapping, obs, state=None, beatrix_copies=None, definition_changes=None):
    source, card = action.get('source'), action.get('cardId')
    if source not in mapping:
        return None
    if card == 'EDR_251':
        owner = action['player']
        receipts = [draw for draw in draws if action['event'] < draw['event'] < action['root_end']]
        head = receipts[:2]
        if not head or any(draw['recipe'] != card or draw['source'] != source
                or draw['owner'] != owner or not draw['exact_last_drawn'] or not draw.get('same_block_receipt')
                or draw['entity'] not in mapping or obs.tag(draw['entity'], 49) != 2 for draw in head):
            return None
        original = head[0]['entity']
        if obs.entities[original].get('initialDeckOwner') != owner:
            return None
        if len(head)==2:
            generated = head[1]['entity']
            if (original == generated or obs.entities[generated].get('initialDeckOwner')
                    or not (obs.tag(generated, 313) or obs.tag(generated, 385))):
                return None
        else:
            if state is None or obs.epoch != 0:
                return None
            native = {eid for eid in obs.entities if obs.tag(eid,49)==2 and obs.tag(eid,50)==owner and obs.kind(eid)!=6}
            runtime_deck = state['players'][owner-1].get('verificationDeck')
            if (runtime_deck is None or len(native)!=obs.view()['players'][owner-1]['deck']
                    or None in {mapping.get(eid) for eid in native}
                    or len(native)!=len(runtime_deck) or {mapping[eid] for eid in native}!=set(runtime_deck)):
                return None
            for eid in native:
                if obs.entities[eid].get('initialDeckOwner')==owner:
                    continue
                creator, side, born = (beatrix_copies or {}).get(eid, (None,None,None))
                if (side!=owner or not born<action['pre'] or obs.tag(eid,385)!=creator
                        or obs.kind(eid) not in (0,4)
                        or any(born<change<=action['pre'] for change in (definition_changes or {}).get(eid,()))):
                    return None
        visible_spell_draws = {row['entity'] for row in packets if row['op'] == 'show_entity'
            and row.get('cardId') and row['tags'].get('202') == 5
            and row['tags'].get('49') == 3 and row['tags'].get('50') == owner
            and row['index'] <= action['root_end']}
        targets = {draw['entity'] for draw in head}
        visible_spell_draws.update(entity for entity in targets
                                  if obs.kind(entity) == 5 and obs.entities[entity].get('cardId'))
        return (mapping[source], head[-1]['event']) if targets <= visible_spell_draws else None
    if card == 'BE_784':
        proof = next((row for row in packets if row['op']=='show_entity' and row.get('cardId')=='BE_784e'
                      and action['event']<row['index']<action['root_end']
                      and row['tags'].get('313')==source==row['tags'].get('40')
                      and row['tags'].get('1284')==131851 and row['tags'].get('50')==action['player']),None)
        return (mapping[source], proof['index']) if proof else None
    if card == 'CATA_111':
        mana_used = obs.tag(obs.players[action['player']],25)
        in_battlecry = False
        for row in packets:
            if not action['event'] < row['index'] < action['root_end']:
                continue
            if row['op']=='block_start':
                if in_battlecry:
                    return None
                in_battlecry = row['blockType']==3 and row['source']==source
            elif row['op']=='block_end' and in_battlecry:
                return None
            elif row['op']=='tag_change' and row['entity']==obs.players[action['player']] and row['tag']==25:
                if in_battlecry:
                    return (mapping[source],row['index']) if mana_used-row['value']==2 else None
                mana_used=row['value']
        return None
    if card == 'BE_303':
        direct = False
        target = None
        opponent = 3 - action['player']
        for row in packets:
            if not action['event'] < row['index'] < action['root_end']:
                continue
            if row['op'] == 'block_start':
                if direct:
                    return None
                direct = row['blockType'] == 3 and row['source'] == source
            elif direct and row['op'] == 'block_end':
                return None
            elif direct and row['op'] == 'tag_change':
                if row['tag'] == 2187 and row['value'] == source and obs.tag(row['entity'], 50) == opponent:
                    target = row['entity']
                elif row['tag'] == 318 and row['value'] == 4 and row['entity'] == target:
                    return mapping[source], row['index']
        return None
    if card == 'TLC_462':
        ready = next((row for row in packets if row['op'] == 'show_entity' and row['entity'] == source
                      and row.get('cardId') == card and row['tags'].get('386') == 1), None)
        summons = [row for row in packets if row['op'] == 'full_entity' and row['tags'].get('49') == 1
                   and row['tags'].get('313') == source and row['tags'].get('1284') == 118199
                   and row['tags'].get('466') == 4 and row['tags'].get('50') == action['player']]
        return (mapping[source],ready['index']) if ready and len(summons)==1 else None
    if card == 'JAIL_035':
        powered = next((row for row in packets if row['op'] == 'show_entity' and row['entity'] == source
                        and row.get('cardId') == card and row['tags'].get('386') == 1
                        and row['tags'].get('50') == action['player']
                        and action['event'] < row['index'] <= action['root_end']), None)
        prefix_ready = (not obs.entities.get(source, {}).get('hidden', True)
                        and obs.entities[source].get('cardId') == card
                        and obs.tag(source, 49) == 3 and obs.tag(source, 50) == action['player']
                        and obs.tag(source, 386) == 1)
        summons = [row for row in packets if row['op'] == 'full_entity' and row.get('cardId') == card
                   and (row['tags'].get('313'), row['tags'].get('1284'), row['tags'].get('50'),
                        row['tags'].get('49')) == (source, 125660, action['player'], 1)
                   and action['event'] < row['index'] < action['root_end']]
        if (powered or prefix_ready) and len(summons) == len({row['entity'] for row in summons}) == 2:
            return mapping[source], powered['index'] if powered else action['pre']
        return None
    if card == 'CORE_KAR_062':
        for row in packets:
            choice = row.get('control', {})
            if (row['op']!='entity_choices' or choice['choiceType']!=2
                    or choice['source']!=source or choice['playerId']!=action['player']
                    or not action['event']<row['index']<action['root_end']):
                continue
            if any(candidate['op']=='show_entity' and candidate['entity'] in choice['entities']
                   and candidate['tags'].get('313')==source and candidate['tags'].get('1284')==120172
                   and candidate['tags'].get('202')==4 and candidate['tags'].get('200')==24
                   for candidate in packets):
                return mapping[source], row['index']
        return None
    if card not in ('TIME_750','BE_171','TIME_702'):
        return None
    effect=next((row for row in packets if row['op']=='block_start'
                 and row['blockType']==3 and row['source']==source),None)
    reveal=next((row for row in packets if row['op']=='show_entity' and row['entity']==source
                 and row.get('cardId')==card and row['tags'].get('386')==1
                 and row['tags'].get('50')==action['player']),None)
    if not effect or not reveal or not action['event'] < reveal['index'] < effect['index'] < action['root_end']:
        return None
    if card=='TIME_750':
        witnessed=any(row.get('recipe')==card and row.get('source')==source
                      and effect['index']<row['event']<action['root_end'] for row in draws)
    elif card=='TIME_702':
        hero=obs.tag(obs.players[action['player']],27)
        witnessed=reveal['tags'].get('2',0)>0 and any(
            row['op']=='tag_change' and row['entity']==hero and row['tag']==292
            and row['value']==obs.tag(hero,292)+5 and effect['index']<row['index']<action['root_end']
            for row in packets)
    else:
        witnessed=any(row['op']=='full_entity' and row.get('cardId')==card
                      and row['tags'].get('313')==source and row['tags'].get('49')==1
                      and row['tags'].get('50')==action['player']
                      and effect['index']<row['index']<action['root_end'] for row in packets)
    return (mapping[source],reveal['index']) if witnessed else None


def revealed_trial_components(obs, reveal, cards):
    if reveal['cardId'] not in ('CAP_405tb1','CAP_405tb2','CAP_405tb3'):
        return []
    tags = reveal['tags']
    if not any(obs.entities.get(tags.get(key), {}).get('cardId') == 'CAP_405' for key in ('313','385')):
        return []
    valid = {cards.get(f'CAP_405t{i}', {}).get('dbfId', 0) for i in range(1,10)} - {0}
    parts = [tags.get(key, 0) for key in ('471','472')]
    return parts if parts[0] != parts[1] and all(part in valid for part in parts) else []


def revealed_treant_spell(obs, action, reveal, events, positions, cards):
    if reveal['cardId'] != 'MEND_046t':
        return None
    ref = reveal['tags'].get('2')
    placeholder = obs.entities.get(ref, {})
    if placeholder.get('tags', {}).get('49') != 6 or obs.tag(ref, 50) != action['player']:
        return None
    rows = events[bisect_right(positions,reveal['index']):bisect_right(positions,action['root_end'])]
    depth, treant_depth, witnessed = 0, None, set()
    for row in rows:
        op = row['op']
        if op == 'block_start':
            if treant_depth is None and row['blockType'] == 3 and row['source'] == reveal['entity']:
                treant_depth = depth
            if treant_depth is not None and depth == treant_depth+1 and row['blockType'] == 3:
                for child in rows:
                    cid = child.get('cardId')
                    tags = child.get('tags', {})
                    if (child['index'] < row['index'] and child.get('entity') == row['source']
                            and child['op'] in ('full_entity','show_entity') and tags.get('313') == reveal['entity']
                            and tags.get('50') == action['player'] and cards.get(cid,{}).get('type')=='SPELL'):
                        witnessed.add(cid)
            depth += 1
        elif op == 'block_end':
            depth -= 1
            if treant_depth is not None and depth == treant_depth:
                break
    if len(witnessed) == 1:
        return ref, witnessed.pop()
    return None


def revealed_assemble_parts(obs, action, reveal, events, positions):
    tags = reveal.get('tags', {})
    if (action['action']['kind'] != 'play' or reveal['op'] != 'show_entity'
            or reveal['entity'] != action['source'] or tags.get('50') != action['player']
            or not action['event'] < reveal['index'] <= action['root_end']):
        return {}
    parts = {key: tags[key] for key in ('4572','4573') if tags.get(key,0)>1}
    if not parts:
        return {}
    for row in events[bisect_right(positions,reveal['index']):bisect_right(positions,action['root_end'])]:
        if row['op'] in ('block_start','sub_spell_start'):
            break
        raw = row.get('tags', {})
        if (row['op']=='show_entity' and row.get('cardId')=='BE_044e' and raw.get('40')==reveal['entity']
                and raw.get('50')==action['player'] and raw.get('2',0)>0
                and row['entity'] in obs.entities and raw['2'] in obs.entities):
            return parts
    return {}


def observation_scoped_reveals(reveals, assembled_reveal_events, cut):
    return {eid: row for eid, row in reveals.items()
            if not (row['evidence_event'] > cut and row['evidence_event'] in assembled_reveal_events)}


def hidden_prepare_payment(obs, action, events, positions, reveals, owner):
    if action['action']['kind'] != 'prepare' or action['player'] == owner:
        return None
    source = action['source']
    reveal = reveals.get(source)
    if not obs.entities.get(source, {}).get('hidden') or obs.tag(source, 49) != 3:
        return None
    end = bisect_right(positions, reveal['evidence_event']) if reveal else None
    if reveal and (reveal['evidence_event'] <= action['event'] or any(
        row['op'] == 'reset_game' or row['op'] == 'change_entity' and row.get('entity') == source
        for row in events[bisect_left(positions, action['event']):end]
    )):
        return None
    player = obs.players[action['player']]
    changes = {25: obs.tag(player,25), 295: obs.tag(player,295)}
    markers = []
    payment_block = False
    for row in events[bisect_right(positions, action['event']):bisect_right(positions, action['root_end'])]:
        if row['op'] == 'block_start':
            if markers and not payment_block and row['source']==source and row['blockType']==3:
                # Payments greater than one begin in the action and finish
                # in the same card's immediate, nested power block.
                payment_block = True
                continue
            break
        if row['op'] == 'block_end':
            break
        if row['op'] != 'tag_change' or row.get('definitionChange'):
            continue
        if row['entity'] == player and row['tag'] in changes:
            changes[row['tag']] = row['value']
        if row['entity'] == source and row['tag'] == 4459 and row['value'] > 0:
            markers.append((row['value'], row['index']))
    paid = changes[25]-obs.tag(player,25)+obs.tag(player,295)-changes[295]
    if paid <= 0 or not markers or markers[0][0] != paid:
        return None
    return dict(entity=source, paid=paid, payment_event=markers[0][1],
                **(reveal or {'identity_opaque':True}))


def elise_battlecry_evidence(action, next_event, events, positions):
    """Verify three complete single picks from the same played Elise entity."""
    if action.get('cardId') != 'TLC_100' or action['action']['kind'] != 'play':
        return None
    opened = []
    completed = []
    for row in events[bisect_right(positions, action['event']):bisect_left(positions, next_event)]:
        if row['op'] not in ('entity_choices', 'entities_chosen'):
            continue
        choice = row['control']
        if choice['playerId'] != action['player'] or choice['choiceType'] != 2:
            continue
        if row['op'] == 'entity_choices' and choice['source'] == action['source']:
            options = choice['entities']
            if (len(opened) != len(completed) or choice.get('unchoosable')
                    or choice.get('countMin') != 1 or choice.get('countMax') != 1
                    or len(set(options)) != 3 or len(options) != 3):
                return None
            opened.append((choice['choiceId'], options, row['index']))
        elif row['op'] == 'entities_chosen' and len(opened) > len(completed):
            choice_id, options, event = opened[-1]
            if choice['choiceId'] == choice_id and len(choice['entities']) == 1 and choice['entities'][0] in options:
                completed.append(dict(offer=event, answer=row['index']))
    if (len(completed) == len(opened) == 3 and completed[0]['offer'] <= action['root_end']
            and len({item[0] for item in opened}) == 3):
        return completed
    return None


def spawn_of_cthun_evidence(action, events, positions):
    """A played Spawn opened its own four-ability menu and revealed the chosen ability."""
    if action.get('cardId') != 'BE_014' or action['action']['kind'] != 'play':
        return None
    source, owner = action['source'], action['player']
    offers = {}
    chosen = {}
    for row in events[bisect_right(positions, action['event']):bisect_right(positions, action['root_end'])]:
        op = row['op']
        if op == 'entity_choices':
            control = row['control']
            if (control['source'] == source and control['playerId'] == owner and control['choiceType'] == 2
                    and control.get('countMin') == control.get('countMax') == 1
                    and len(control['entities']) == len(set(control['entities'])) == 4):
                offers[control['choiceId']] = (row['index'], control)
        elif op == 'entities_chosen':
            control = row['control']
            offer = offers.get(control['choiceId'])
            if (offer and control['playerId'] == owner and len(control['entities']) == 1
                    and control['entities'][0] in offer[1]['entities']):
                chosen[control['entities'][0]] = offer[0]
        elif op == 'show_entity' and row['entity'] in chosen:
            if (row.get('cardId') in ('BE_013t1','BE_013t2','BE_013t3','BE_013t4')
                    and row['tags'].get('313') == source):
                return dict(offer=chosen[row['entity']], reveal=row['index'])
    return None


def informant_class_evidence(action, events, positions):
    if action.get('cardId') != 'CATA_614' or action['action']['kind'] != 'play':
        return None
    packets = events[bisect_right(positions, action['event']):bisect_right(positions, action['root_end'])]
    offers = [row for row in packets if row['op']=='entity_choices'
              and row['control']['source']==action['source'] and row['control']['playerId']==action['player']
              and row['control']['choiceType']==2 and len(set(row['control']['entities']))==3]
    if len(offers)!=1:
        return None
    offer = offers[0]
    identities = {row['entity']: row['tags'].get('199') for row in packets
                  if row['op'] in ('full_entity','show_entity') and row.get('cardId')
                  and row['tags'].get('202') == 5 and row['entity'] in offer['control']['entities']
                  and row['tags'].get('313') == action['source'] and row['tags'].get('1284') == 123385}
    classes = set(identities.values())
    playable = {1,2,3,4,5,6,7,8,9,10,14}
    reveal_class = next((row['tags'].get('2') for row in packets if row['op']=='show_entity'
                         and row['entity']==action['source'] and row.get('cardId')=='CATA_614'),None)
    if reveal_class in playable and classes == {reveal_class}:
        return dict(offer=offer['index'], card_class=reveal_class)
    if len(identities) >= 2 and len(classes) == 1 and next(iter(classes)) in playable:
        return dict(offer=offer['index'], card_class=classes.pop())
    return None


def initial_broxigar_portal(obs, action, upper, events, positions, redefined):
    """The weapon's own draw trigger can identify its original Fabled companion."""
    if action['action']['kind'] != 'attack' or obs.epoch or obs.kind(action['source']) != 3:
        return None
    side = action['player']
    weapons = {eid for eid, row in obs.entities.items() if row['cardId'] == 'TIME_020t1'
               and obs.tag(eid, 49) == 1 and obs.tag(eid, 50) == side}
    if not weapons:
        return None
    stack, evidence = [], []
    for row in events[bisect_left(positions, action['event']):bisect_right(positions, upper)]:
        op = row['op']
        if op == 'block_start':
            stack.append([row['source'] in weapons and row['blockType'] == 5 and row.get('effectIndex') == 1, 0])
        elif op == 'block_end' and stack:
            stack.pop()
        elif op == 'tag_change' and stack and stack[-1][0]:
            entity = row['entity']
            if entity == obs.players.get(side) and row['tag'] == 2166:
                stack[-1][1] = row['value']
            elif entity == stack[-1][1] and row['tag'] == 49 and row['value'] == 3:
                native = obs.entities.get(entity, {})
                if (native.get('initialDeckOwner') == side and entity not in redefined
                        and obs.tag(entity, 49) == 2 and obs.tag(entity, 50) == side
                        and native.get('hidden') and not native.get('cardId')):
                    evidence.append(dict(entity=entity, cardId='TIME_020t2', draw=row['index']))
    return evidence[0] if len(evidence) == 1 else None


def cosmetic_hero_action(obs, action, events, positions):
    source = action.get('source')
    if (action['action']['kind'] != 'play' or action.get('cardId') != 'HERO_11be_necro'
            or obs.kind(source) != 3 or obs.tag(source, 49) != 1
            or obs.entities[source]['cardId'] != 'HERO_11be'):
        return None
    changes = [row for row in events[bisect_right(positions, action['event']):bisect_right(positions, action['root_end'])]
               if row['op'] == 'change_entity']
    if (len(changes) != 2 or changes[0]['entity'] != source
            or [row['cardId'] for row in changes] != ['HERO_11be_necro', 'HERO_11behp_necro']
            or obs.entities.get(changes[1]['entity'], {}).get('cardId') != 'HERO_11behp'):
        return None
    return [row['index'] for row in changes]


def revealed_triggered_secrets(obs, action, upper, events, positions, cards):
    packets = events[bisect_left(positions,action['event']):bisect_right(positions,upper)]
    evidence = {}
    for row in packets:
        source = row.get('entity')
        if (row['op']=='show_entity' and obs.tag(source,49)==7 and obs.tag(source,50)!=action['player']
                and obs.entities.get(source,{}).get('hidden')
                and cards.get(row.get('cardId'),{}).get('tags',{}).get('SECRET')==1):
            evidence[source] = dict(entity=source,cardId=row['cardId'],event=row['index'])
        elif row['op']=='block_start' and row['blockType']==5 and row['source'] in evidence:
            evidence[row['source']]['trigger'] = row['index']
    return [row for row in evidence.values() if 'trigger' in row]


def witnessed_tricksy_secrets(action, packets, events, positions, reveals, cards):
    """Use only the secret entities subsequently revealed with their original creator."""
    if action.get('cardId') != 'JAIL_321' or action['action']['kind'] != 'play':
        return []
    source, owner = action['source'], action['player']
    original = [r for r in packets if r['op']=='full_entity' and
                (r['tags'].get('49'),r['tags'].get('219'),r['tags'].get('50'))==(7,1,owner)]
    binding = {r['entity'] for r in packets if r['op']=='tag_change' and r['tag']==385 and r['value']==source}
    choices = []
    for row in original:
        if row['entity'] not in binding:
            continue
        witness = reveals.get(row['entity'])
        if not witness:
            return []
        at = bisect_left(positions, witness['evidence_event'])
        reveal = events[at]
        tags = reveal['tags']
        if (reveal['index'] < row['index'] or tags.get('313') != source
                or tags.get('1284') != 126253 or tags.get('50') != owner
                or cards.get(reveal['cardId'], {}).get('tags', {}).get('SECRET') != 1
                or any(r['op']=='reset_game' or r['op']=='change_entity' and r.get('entity')==row['entity']
                       for r in events[bisect_right(positions,row['index']):at])):
            return []
        choices.append(witness['cardId'])
    return choices if len(choices) == 2 else []


def compare_tricksy_secrets(state, owner, creator, choices):
    if not choices:
        return []
    side = state['players'][owner-1]
    actual = [s['id'] for s in side.get('secrets', ()) if s['displayedCreator'] == creator]
    return [[f'{owner}.secrets.verified_generation', choices, actual]] if actual != choices else []


SHATTER_PARENTS = {
    'CATA_489t': 'CATA_489', 'CATA_489t2': 'CATA_489',
    'CATA_479t': 'CATA_479', 'CATA_479t2': 'CATA_479',
    'CATA_306t1': 'CATA_306', 'CATA_306t2': 'CATA_306',
    'CATA_820t': 'CATA_820', 'CATA_820t2': 'CATA_820',
    'CATA_134t': 'CATA_134', 'CATA_134t2': 'CATA_134',
}


def held_gift_actors(events):
    """Find nameless attachment entities born in a specific, publicly identified grant."""
    recipes = {'EDR_100t1': ('EDR_100t1e',113797), 'EDR_100t13': ('EDR_100t13e',120225)}
    epoch, stack, spells, evidence = 0, [], {}, {}
    for row in events:
        op = row['op']
        if op in ('create_game','reset_game'):
            epoch += int(op=='reset_game')
            stack.clear()
            spells.clear()
        elif op in ('show_entity','change_entity','full_entity'):
            eid, tags = row['entity'], row['tags']
            if row.get('cardId') in recipes and tags.get('1284')==115323 and tags.get('202')==5:
                spells[eid] = row
            elif op in ('change_entity','full_entity'):
                spells.pop(eid,None)
            if op=='full_entity' and stack and stack[-1]['gift']:
                stack[-1]['born'].append(row)
        elif op=='block_start':
            stack.append(dict(gift=spells.get(row['source']) if row['blockType']==3 else None,
                              born=[],entered=set()))
        elif op=='tag_change' and stack and row['tag']==49 and row['value']==1:
            stack[-1]['entered'].add(row['entity'])
        elif op=='block_end' and stack:
            block=stack.pop()
            spell=block['gift']
            if not spell or len(block['born'])!=1:
                continue
            actor=block['born'][0]
            tags=spell['tags']
            if (actor.get('cardId') or actor['tags'].get('49')!=6
                    or actor['tags'].get('50')!=tags.get('50') or actor['entity'] not in block['entered']
                    or not tags.get('2') or not tags.get('313')):
                continue
            enchantment,dbf=recipes[spell['cardId']]
            evidence.setdefault(epoch,[]).append(dict(event=row['index'],spell_event=spell['index'],
                actor=actor['entity'],source=spell['entity'],owner=tags['50'],target=tags['2'],
                choice_source=tags['313'],enchantment=enchantment,spell_dbf=dbf))
    return evidence


def restore_held_gifts(cp, receipts, events, positions):
    if not receipts:
        return []
    by_id={row['entity']:row for row in cp['entities']}
    grants=[]
    for receipt in receipts:
        lower=cp['eventIndex']
        if receipt['event']>lower:
            continue
        actor=by_id.get(receipt['actor'],{})
        host=by_id.get(receipt['target'],{})
        carrier=by_id.get(receipt['choice_source'],{})
        owner=receipt['owner']
        if (not actor.get('hidden') or actor.get('cardId') or actor.get('tags',{}).get('49')!=1
                or actor['tags'].get('50')!=owner or host.get('tags',{}).get('49')!=3
                or host['tags'].get('50')!=owner or not host.get('hidden')
                or carrier.get('cardId')!='EDR_102t' or carrier['tags'].get('50')!=owner):
            continue
        if not any(c['source']==receipt['choice_source'] and c['player']==owner
                   and c['selected']==[receipt['target']] and c['event']<receipt['spell_event']
                   for c in cp['completedChoices']):
            continue
        guarded={receipt['target'],receipt['actor']}
        if any(e.get('entity') in guarded and (e['op'] in ('change_entity','full_entity')
               or e['op']=='tag_change' and e['tag'] in (49,50,40,313))
               for e in events[bisect_right(positions,receipt['event']):bisect_right(positions,lower)]):
            continue
        actor['cardId']=receipt['enchantment']
        actor['tags'].update({'202':6,'313':receipt['source'],'1284':receipt['spell_dbf'],'40':receipt['target']})
        grants.append(receipt)
    return grants


def shatter_parent_reveals(events):
    """Bind an obscured parent only to halves spawned in its native Shatter block."""
    epoch = 0
    blocks, sub_spells = [], []
    spawned, structural, reveals, changed, owners = {}, {}, {}, set(), {}
    for event in events:
        op = event['op']
        if op == 'reset_game':
            epoch += 1
            blocks.clear()
            sub_spells.clear()
            owners.clear()
        elif op == 'block_start':
            blocks.append(dict(source=event['source'], separate=None,
                               trigger=event['blockType']==5, moved=None, children={}, in_hand=set()))
        elif op == 'block_end' and blocks:
            block=blocks.pop()
            if (block['trigger'] and block['moved'] and len(block['children'])==2
                    and set(block['children'].values())=={owners.get(block['source'])}
                    and set(block['children'])==block['in_hand']):
                key=(epoch,block['source'],block['moved'])
                structural[key]={(epoch,eid) for eid in block['children']}
        elif op == 'sub_spell_start':
            parent = None
            guid = event.get('spellPrefabGuid', '')
            if blocks and guid.startswith('CATAFX_Shatter_Conceal_Separate_') and event['source'] == blocks[-1]['source']:
                blocks[-1]['separate'] = event['index']
            elif blocks and blocks[-1]['separate'] is not None and guid.startswith('CATAFX_Shattered_Separated_OverrideSpawn_'):
                parent = epoch, blocks[-1]['source'], blocks[-1]['separate']
            sub_spells.append(parent)
        elif op == 'sub_spell_end' and sub_spells:
            sub_spells.pop()
        elif op == 'change_entity':
            changed.add((epoch, event['entity']))
        elif op=='tag_change' and event['tag']==50:
            owners[event['entity']]=event['value']
        elif op=='tag_change' and blocks and event['tag']==49:
            block=blocks[-1]
            if event['entity']==block['source'] and event['value']==6:
                block['moved']=event['index']
            elif event['entity'] in block['children']:
                if event['value']==3:
                    block['in_hand'].add(event['entity'])
                else:
                    block['in_hand'].discard(event['entity'])
        elif op in ('full_entity', 'show_entity'):
            eid = epoch, event['entity']
            if '50' in event['tags']:
                owners[eid[1]]=event['tags']['50']
            if op=='full_entity' and blocks and blocks[-1]['moved'] and event['tags'].get('4240')==1:
                tags=event['tags']
                if tags.get('50') in (1,2) and tags.get('49') in (3,6):
                    blocks[-1]['children'][eid[1]]=tags['50']
                    if tags['49']==3:
                        blocks[-1]['in_hand'].add(eid[1])
            if op == 'full_entity' and sub_spells and sub_spells[-1] and event.get('tags', {}).get('4240') == 1:
                spawned.setdefault(sub_spells[-1], set()).add(eid)
            if eid not in changed and event.get('cardId'):
                reveals.setdefault(eid, (event['cardId'], event['index']))
    output = {}
    for (epoch, entity, separate), children in (structural | spawned).items():
        names = [reveals[child] for child in children if child in reveals]
        families = {SHATTER_PARENTS.get(cid) for cid, _ in names}
        if (len(families)==1 and None not in families and len(children)<=2
                and len({cid for cid,_ in names})==len(names)):
            output.setdefault(epoch, {})[entity] = dict(cardId=families.pop(), evidence_event=min(i for _, i in names),
                                                       shatter_native_event=separate)
    return output


def shatter_combination_reveals(events):
    """Resolve an unseen complementary half only from an explicit merge and a revealed half."""
    epoch = 0
    blocks = []
    merges, revealed, changed = [], {}, set()
    for row in events:
        op = row['op']
        if op == 'reset_game':
            epoch += 1
            blocks.clear()
        elif op == 'block_start':
            blocks.append(None)
        elif op == 'block_end' and blocks:
            blocks.pop()
        elif op == 'sub_spell_start' and blocks:
            guid = row.get('spellPrefabGuid', '')
            if guid.startswith('CATAFX_Shatter_Conceal_Impact_'):
                targets = row.get('targets') or row.get('raw', {}).get('attributes', {}).get('targets', '').split(',')
                if len(targets) == 2 and all(str(x).isdigit() and int(x) > 0 for x in targets):
                    parts = frozenset(map(int, targets))
                    if len(parts) == 2:
                        blocks[-1] = (row['index'], parts, set())
            elif guid.startswith('CATAFX_Shattered_Combined_OverrideSpawn_') and blocks[-1]:
                start, parts, retired = blocks[-1]
                if retired == parts and row['source'] > 0 and row['source'] not in parts:
                    merges.append((epoch, start, parts))
                blocks[-1] = None
        elif op == 'tag_change' and blocks and blocks[-1] and row['tag'] == 49 and row['value'] == 6:
            blocks[-1][2].add(row['entity'])
        elif op == 'change_entity':
            changed.add((epoch, row['entity']))
        elif op in ('full_entity', 'show_entity') and row.get('cardId'):
            revealed.setdefault((epoch, row['entity']), (row['cardId'], row['index']))
    halves = {}
    for cid, family in SHATTER_PARENTS.items():
        halves.setdefault(family, set()).add(cid)
    result = {}
    conflicts = set()
    for epoch, start, parts in merges:
        keys = {(epoch, eid) for eid in parts}
        if keys & changed or len(keys & revealed.keys()) != 1:
            continue
        known = next(iter(keys & revealed.keys()))
        unknown = next(iter(keys - revealed.keys()))
        cid, evidence = revealed[known]
        other = halves.get(SHATTER_PARENTS.get(cid), set()) - {cid}
        if len(other) != 1:
            continue
        mate = next(iter(other))
        old = result.setdefault(epoch, {}).get(unknown[1])
        if old and old['cardId'] != mate:
            conflicts.add(unknown)
        else:
            result[epoch][unknown[1]] = dict(cardId=mate, evidence_event=evidence, shatter_merge_event=start)
    for epoch, eid in conflicts:
        result[epoch].pop(eid, None)
    return result


def captured_spell_reveals(events):
    """Bind a hidden absorbed spell only when that exact capture later casts it."""
    result, choices, payloads, raw_hands, definitions, stack = {}, {}, {}, set(), {}, []
    epoch = 0
    for row in events:
        op = row['op']
        eid = row.get('entity')
        tags = row.get('tags',{})
        if op=='reset_game':
            epoch += 1
            choices.clear(); payloads.clear(); raw_hands.clear(); definitions.clear(); stack.clear()
        elif op=='block_start':
            stack.append(row['source'])
        elif op=='block_end' and stack:
            stack.pop()
        elif op=='change_entity':
            definitions[eid]=row['index']
        elif op=='tag_change' and row['tag']==2 and row['value']>0:
            choices[eid]=row['value']
        elif op=='tag_change' and row['tag']==49 and row['value']==6 and eid in choices.values() and stack:
            raw_hands.add((stack[-1],eid))
        elif op in ('show_entity','full_entity') and row.get('cardId')=='CATA_563e2':
            host=tags.get('40')
            captured=tags.get('2') or choices.get(host)
            if host and host==tags.get('313') and tags.get('1284')==122950 and (host,captured) in raw_hands:
                payloads.setdefault(host,{}).setdefault(eid,(captured,row['index']))
        elif (op in ('show_entity','full_entity') and row.get('cardId') and tags.get('202')==5
                and tags.get('1284')==122950 and stack and tags.get('313')==stack[-1]):
            host=stack[-1]
            payload=payloads.get(host,{})
            if len(payload)==1:
                captured,event=next(iter(payload.values()))
                last_change=definitions.get(captured,-1)
                if last_change<event and definitions.get(host,-1)<event:
                    result.setdefault(epoch,{}).setdefault(captured,dict(cardId=row['cardId'],
                        evidence_event=row['index'],capture_event=event,last_definition_change=last_change))
    return result


def expired_opaque_holmes_watch(obs, limits, history, future):
    """Find the first checkpoint after both opaque Holmes actors leave play."""
    if len(limits) != 2:
        return None
    actors = {}
    for limit in limits:
        code, _, detail = limit.partition(':')
        entity, _, card = detail.partition(':')
        if code != 'attachment_mapping_missing' or not entity.isdecimal():
            return None
        actors[card] = int(entity)
    if actors.keys() != {'JAIL_851e1', 'JAIL_851e'}:
        return None
    inspector, watcher = actors['JAIL_851e1'], actors['JAIL_851e']
    host = obs.tag(inspector, 40)
    if (not host or obs.entities.get(host, {}).get('cardId') != 'JAIL_851'
            or obs.tag(watcher, 2) != host
            or any(obs.tag(eid, 313) != host or obs.tag(eid, 1284) != 126602
                   or obs.tag(eid, 49) != 1 for eid in actors.values())):
        return None
    offer = selection = None
    for row in reversed(history):
        if row['op'] in ('reset_game', 'create_game'):
            break
        control = row.get('control', {})
        if selection is None and row['op'] == 'entities_chosen':
            selection = row
        if row['op'] == 'entity_choices' and control.get('source') == host:
            offer = row
            break
    if not offer or not selection:
        return None
    offered, chosen = offer['control'], selection['control']
    picked = chosen['entities']
    if (offered['choiceId'] != chosen['choiceId'] or offered['playerId'] != chosen['playerId']
            or len(picked) != 1 or picked[0] not in offered['entities']
            or obs.entities.get(picked[0], {}).get('cardId')):
        return None
    exits = {}
    for row in future:
        if row['op'] in ('reset_game', 'create_game'):
            return None
        if row['op'] != 'tag_change' or row['tag'] != 49 or row['entity'] not in actors.values():
            continue
        if row['value'] == 1:
            exits.pop(row['entity'], None)
        elif row['value'] in (4, 5):
            exits[row['entity']] = row['index']
        if len(exits) == 2:
            return dict(kind='opaque_holmes_watch_expired', source=host, selected_entity=picked[0],
                        offer=offer['index'], selection=selection['index'],
                        exits=exits, resume_after=row['index'])
    return None


def map_selected_shadow(checkpoint, last_action, shadow_evidence):
    """Recover Shadow as originally drawn before its first held-form copy."""
    if last_action.get('cardId') != 'TLC_515':
        return {}
    source = last_action['source']
    entities = {row['entity']: row for row in checkpoint['entities']}
    watches = [row for row in entities.values() if row['cardId']=='TLC_515e'
               and row['tags'].get('49') == 1 and row['tags'].get('313') == source]
    if len(watches) != 1:
        return {}
    watched = watches[0]['tags'].get('2')
    held = entities.get(watched)
    if (not held or not held['hidden'] or held['tags'].get('49') != 3
            or watched not in shadow_evidence):
        return {}
    selected = [choice for choice in checkpoint['completedChoices'] if choice['source'] == source
                and choice['player'] == held['tags'].get('50')
                and len(choice['selected']) == 1]
    if len(selected) != 1:
        return {}
    proxy = entities.get(selected[0]['selected'][0])
    if (not proxy or proxy['cardId'] != 'CORE_RLK_567' or proxy['hidden']
            or proxy['tags'].get('262') != watched or proxy['tags'].get('313') != source):
        return {}
    return {watched: shadow_evidence[watched] | {'map_proxy': proxy['entity']}}


def tucked_cost_actors(events, actions, positions):
    """Match a hidden deck discount to the same native actor revealed on draw."""
    tucks=[action for action in actions if action.get('cardId')=='BE_566' and action.get('target')]
    if not tucks:
        return {}
    born, found = {}, {}
    epoch=0
    for row in events:
        if row['op']=='reset_game':
            epoch+=1
        elif row['op']=='full_entity' and not row.get('cardId'):
            born.setdefault((epoch,row['entity']),row['index'])
        elif row['op']=='show_entity' and row.get('cardId')=='GBL_003e' and row['tags'].get('1284')==130346:
            key=(epoch,row['entity'])
            if key in born:
                found[key]=row
    result={}
    for action in tucks:
        start,end=action['event'],action['root_end']
        relevant=events[bisect_left(positions,start):bisect_right(positions,end)]
        if not any(row['op']=='tag_change' and row['entity']==action['target']
                   and row['tag']==49 and row['value']==2 for row in relevant):
            continue
        for key,row in found.items():
            tags=row['tags']
            if (start<born[key]<end and tags.get('313')==action['source'] and tags.get('40')==action['target']
                    and tags.get('976')==1):
                result[key]=(born[key],row)
    return result


def concealed_weaponsmith_buffs(events):
    born, known, stack, result = {}, {}, [], {}
    epoch=0
    for row in events:
        op=row['op']
        if op=='reset_game':
            epoch+=1
            born.clear()
            known.clear()
            stack.clear()
        elif op=='block_start':
            stack.append(row['source'])
        elif op=='block_end':
            if stack:
                stack.pop()
        elif op in ('full_entity','show_entity','change_entity'):
            cid, eid = row.get('cardId'),row['entity']
            if cid:
                known[eid]=cid
            if op=='full_entity' and not cid and row['tags'].get('49')==6:
                creator=next((source for source in reversed(stack) if known.get(source)=='END_021'),None)
                if creator is not None:
                    born[eid]=(row['index'],creator,row['tags'].get('50'))
            elif op=='show_entity' and cid=='END_021e' and eid in born:
                first,creator,controller=born[eid]
                tags=row['tags']
                if (tags.get('40') and (tags.get('313'),tags.get('50'),tags.get('1284'),tags.get('202'))==
                        (creator,controller,121171,6)):
                    result.setdefault((epoch,eid),(first,row))
    return result


def concealed_zakajz_cost_layers(events, draws, cards):
    """Bind hidden Zakajz cost layers to the physical card revealed on draw."""
    expected_draws = {(draw['entity'], draw['event']) for draw in draws if draw['mode']=='ordinary'
                      and draw.get('exact_last_drawn') and draw.get('same_block_receipt')
                      and not draw.get('burned')}
    epoch, stack, definitions, zones, born, revealed, result = 0, [], {}, {}, {}, {}, {}
    for packet in events:
        op, event = packet['op'], packet['index']
        if op in ('create_game', 'reset_game'):
            epoch += int(op=='reset_game')
            stack.clear()
            definitions.clear()
            zones.clear()
            born.clear()
            revealed.clear()
        elif op=='block_start':
            stack.append((packet['source'],packet['blockType'],event))
        elif op=='block_end' and stack:
            stack.pop()
        elif op in ('full_entity','show_entity','change_entity','tag_change'):
            eid = packet['entity']
            tags = packet.get('tags',{})
            if op=='tag_change':
                if packet['tag']==49 and not packet.get('definitionChange'):
                    zones[eid]=packet['value']
                continue
            old_zone = zones.get(eid)
            if '49' in tags:
                zones[eid]=tags['49']
            cid = packet.get('cardId')
            if cid:
                definitions[eid] = cid
            if op=='full_entity' and not cid and stack and tags.get('49')==6:
                source, kind, _ = stack[-1]
                if kind==3 and definitions.get(source)=='BE_728':
                    born[eid] = (event,source,tags.get('50'))
            if op!='show_entity':
                continue
            if (eid,event) in expected_draws and old_zone==2 and tags.get('49')==3:
                revealed[eid] = (event,tuple(stack),tags.get('50'),cards.get(cid,{}).get('type'))
            host = tags.get('40')
            if cid not in ('GBL_003e','GBL_016e') or eid not in born or host not in revealed:
                continue
            first, creator, owner = born[eid]
            draw, scope, player, kind = revealed[host]
            if (first<draw<event and tuple(stack)==scope and owner==player
                    and (tags.get('313'),tags.get('50'),tags.get('1284'),tags.get('202'),tags.get('49')) ==
                        (creator,owner,130285,6,1)
                    and kind==('SPELL' if cid=='GBL_016e' else 'MINION')):
                result[(epoch,eid)] = (first,packet)
    return result


def concealed_reborn_gifts(events):
    """Link a deck Discover proxy, the Reborn gift and its later revealed attachment."""
    stack, selected, hosts, gifts, born, result = [], {}, {}, {}, {}, {}
    epoch = 0
    for row in events:
        op, tags = row['op'], row.get('tags', {})
        if op in ('create_game', 'reset_game'):
            epoch += int(op == 'reset_game')
            stack.clear()
            selected.clear()
            hosts.clear()
            gifts.clear()
            born.clear()
        elif op == 'block_start':
            stack.append((row['source'], row['blockType']))
        elif op == 'block_end' and stack:
            stack.pop()
        elif op == 'entities_chosen' and stack:
            choice = row['control']
            if len(choice['entities']) == 1:
                selected[choice['entities'][0]] = (stack[-1][0], choice['playerId'])
        elif op == 'show_entity':
            eid = row['entity']
            source, owner = tags.get('313'), tags.get('50')
            if tags.get('1565') and selected.get(eid) == (source, owner) and tags.get('1284') == 115323:
                hosts[source, owner] = tags['1565']
            elif row.get('cardId') == 'EDR_100t9' and tags.get('1284') == 115323 and (source, owner) in hosts:
                gifts[eid] = (hosts[source, owner], owner)
            elif row.get('cardId') == 'EDR_100t9e' and eid in born and source in gifts:
                host, giver = gifts[source]
                start, caster = born[eid]
                if (caster, host, giver, 113886, 6) == (source, tags.get('40'), owner, tags.get('1284'), tags.get('202')):
                    result.setdefault((epoch, eid), (start, row))
        elif op == 'full_entity' and not row.get('cardId') and stack:
            source, kind = stack[-1]
            if kind == 3 and source in gifts and (tags.get('49'), tags.get('50')) == (6, gifts[source][1]):
                born[row['entity']] = row['index'], source
    return result


def concealed_azshara_buffs(events):
    """Pair a generated minion with its hidden buff and later native draw."""
    known, stack, born, result = {}, [], {}, {}
    epoch = 0
    previous = {}
    for packet in events:
        op = packet['op']
        eid = packet.get('entity')
        tags = packet.get('tags', {})
        if op in ('create_game', 'reset_game'):
            epoch += int(op == 'reset_game')
            known.clear()
            stack.clear()
            born.clear()
        elif op == 'block_start':
            stack.append((packet['source'], packet['blockType']))
        elif op == 'block_end' and stack:
            stack.pop()
        elif op in ('full_entity', 'show_entity', 'change_entity'):
            card = packet.get('cardId')
            if card:
                known[eid] = card
            prior_tags = previous.get('tags', {})
            if op == 'full_entity' and not card and tags.get('49') == 6 and stack and stack[-1][1] == 3:
                source = stack[-1][0]
                if (known.get(source) == 'CATA_136' and previous.get('op') == 'full_entity'
                        and packet['index'] == previous['index'] + 1 and prior_tags.get('49') == 2
                        and tags.get('50') == prior_tags.get('50')):
                    born[eid] = packet['index'], source, previous['entity'], tags.get('50')
            elif op == 'show_entity' and card == 'CATA_136e' and eid in born:
                start, source, host, owner = born[eid]
                if ((tags.get('313'), tags.get('40'), tags.get('50'), tags.get('1284'), tags.get('202'))
                        == (source, host, owner, 122975, 6) and previous.get('op') == 'show_entity'
                        and previous.get('entity') == host and prior_tags.get('49') == 3):
                    result.setdefault((epoch, eid), (start, packet))
        previous = packet
    return result



def tentacle_lash_deck_actors(events):
    """Link the hidden cost actor born in the weapon trigger to its later reveal."""
    weapons, blocks, born, witnesses = {}, [], {}, {}
    epoch = 0
    for row in events:
        op = row['op']
        if op == 'reset_game':
            epoch += 1
            weapons.clear()
            blocks.clear()
        elif op == 'block_start':
            blocks.append(row)
        elif op == 'block_end' and blocks:
            blocks.pop()
        elif op in ('full_entity', 'show_entity') and row.get('cardId') == 'BE_771':
            weapons[row['entity']] = row['tags'].get('50')
        elif (op == 'full_entity' and not row.get('cardId') and blocks
              and blocks[-1]['blockType'] == 5 and blocks[-1]['source'] in weapons
              and row['tags'].get('50') == weapons[blocks[-1]['source']]):
            born[(epoch, row['entity'])] = (row['index'], blocks[-1]['source'])
        elif op == 'show_entity' and row.get('cardId') == 'GBL_003e':
            tags = row['tags']
            key = epoch, row['entity']
            if (key in born and tags.get('1284') == 131262 and tags.get('976') == 1
                    and tags.get('313') == born[key][1] and tags.get('40')
                    and tags.get('50') == weapons.get(tags['313'])):
                witnesses[key] = (born[key][0], row)
    return witnesses


def watfin_definition_evidence(events,cards,owner):
    definitions, known, births, choices, selected, mutations, epoch = {}, {}, {}, {}, {}, set(), 0
    visible_births = {}
    for row in events:
        op=row['op']
        if op=='reset_game':
            epoch+=1
            known.clear()
            visible_births.clear()
            continue
        if op=='tag_change' and row.get('tag')==1565:
            entity=row['entity']
            generated=visible_births.get(entity)
            original=visible_births.get(row['value'])
            if generated and original and generated['cardId']==original['cardId']:
                tags, before=generated['tags'],original['tags']
                # Firestone can omit zero COST in a new entity. Its original
                # offer is explicit and both offers have the same Watfin source.
                if ('48' not in tags and '466' not in tags
                        and before.get('48')==before.get('466')==1
                        and cards.get(generated['cardId'],{}).get('cost')==1
                        and tags.get('313')==before.get('313')
                        and all(tags.get(tag,0)==before.get(tag,0) for tag in ('45','47'))):
                    definitions[(epoch,entity)]=(row['index'],generated['cardId'],{'48':0})
            continue
        if op in ('entity_choices','entities_chosen'):
            choice=row['control']
            key=(epoch,choice['playerId'],choice['choiceId'])
            if op=='entity_choices' and known.get(choice.get('source'))=='JAIL_EVENT_100':
                choices[key]=(row['index'],choice['source'],set(choice['entities']))
            elif op=='entities_chosen' and key in choices:
                _,source,offered=choices[key]
                picked=choice['entities']
                if len(picked)==1 and picked[0] in offered:
                    selected[(epoch,picked[0])]=(row['index'],source,choice['playerId'])
            continue
        if op not in ('full_entity','show_entity','change_entity'):
            continue
        entity,cid=row['entity'],row.get('cardId')
        if cid:
            known[entity]=cid
        if op=='change_entity':
            definitions.pop((epoch,entity),None)
            selected.pop((epoch,entity),None)
            visible_births.pop(entity,None)
            continue
        tags=row.get('tags',{})
        if op=='full_entity':
            births[(epoch,entity)]=row['index']
        creator=tags.get('313')
        if (op=='full_entity' and cid and tags.get('49')==6 and tags.get('50')==owner
                and tags.get('1284')==129959 and known.get(creator)=='JAIL_EVENT_100'):
            visible_births[entity]=row
        if op=='show_entity' and cid=='JAIL_EVENT_100e' and tags.get('40')==creator and tags.get('1284')==129959:
            for key,(chosen,source,player) in selected.items():
                if key[0]==epoch and source==creator and player==tags.get('50') and chosen<row['index']<chosen+16:
                    mutations.add(key)
        witness=selected.get((epoch,entity))
        known_birth=op=='full_entity' and tags.get('49')==6
        revealed_choice=(op=='show_entity' and witness and (epoch,entity) in mutations
                         and births.get((epoch,entity),row['index'])<witness[0]<row['index']
                         and witness[1:]==(creator,tags.get('50')) and bool(tags.get('1565')))
        if (not (known_birth or revealed_choice) or tags.get('1284')!=129959
                or known.get(creator)!='JAIL_EVENT_100'):
            continue
        printed=cards.get(cid,{})
        if printed.get('type')!='MINION':
            continue
        values=[(tag,tags.get(tag),printed.get(stat),offset)
                for tag,stat,offset in [('48','cost',-1),('47','attack',1),('45','health',1)]]
        # A verified mutated selection can reveal a one-cost card with the
        # zero cost omitted. Require the other two printed stats to agree.
        if (revealed_choice and tags.get('49')==1 and printed.get('cost')==1
                and '48' not in tags and '466' not in tags
                and tags.get('47')==printed.get('attack') and tags.get('45')==printed.get('health')):
            values[0] = ('48', 0, 1, -1)
        # Both the printed minion definition and the native reveal use sparse
        # stat tags. A zero-attack minion can omit ATK on both sides.
        printed_tags = printed.get('tags')
        if (isinstance(printed_tags, dict) and printed_tags.get('CARDTYPE') == 4
                and 'ATK' not in printed_tags and '47' not in tags
                and printed.get('attack') is None):
            values[1] = ('47', 0, 0, 1)
        if not all(isinstance(value,int) and isinstance(base,int) for _,value,base,_ in values):
            continue
        # The native play reveal of Gronn Giant includes its adaptive cost,
        # while attack and health continue to describe the selected printing.
        if revealed_choice and cid == 'CATA_616' and tags.get('49') == 1 and tags.get('466') == tags.get('48'):
            values = values[1:]
        changed=[(tag,value,base,offset) for tag,value,base,offset in values if value!=base]
        if len(changed)==1 and changed[0][1]-changed[0][2]==changed[0][3]:
            tag,value,_,_=changed[0]
            definitions[(epoch,entity)]=(witness[0] if revealed_choice else row['index'],cid,{tag:value})
    return definitions


def deathwing_cost_actors(events,actions,positions):
    """Join a deck-cost actor revealed on draw to its native creation pair."""
    owners, born, reveals, epoch={}, {}, {}, 0
    for row in events:
        op=row['op']
        if op=='reset_game':
            epoch+=1
        elif op=='full_entity' and not row.get('cardId'):
            key=(epoch,row['entity'])
            born.setdefault(key,row)
        elif op=='show_entity' and row.get('cardId')=='GBL_001e' and row['tags'].get('1284')==125467:
            key=(epoch,row['entity'])
            if key in born:
                reveals[key]=row
    for action in actions:
        if action.get('cardId')!='CATA_190h':
            continue
        start,end=action['event'],action['root_end']
        chunk=events[bisect_left(positions,start):bisect_right(positions,end)]
        if not any(row['op']=='full_entity' and row.get('cardId') in
                   {'CATA_190t10','CATA_190t11','CATA_190t12','CATA_190t13'}
                   and row['tags'].get('313')==action['source']
                   and row['tags'].get('1284')==125467 for row in chunk):
            continue
        for key,reveal in reveals.items():
            actor=born[key]
            deck_card=born.get((key[0],reveal['tags'].get('40')))
            if (not deck_card or not start<deck_card['index']<actor['index']<end
                    or actor['index']-deck_card['index']!=1
                    or actor['tags'].get('49')!=6 or deck_card['tags'].get('49')!=2
                    or reveal['tags'].get('313')!=action['source']
                    or any(row['tags'].get('50')!=action['player'] for row in (actor,deck_card,reveal))):
                continue
            owners[key]=(actor['index'],reveal)
    return owners


def concealed_potions(events):
    """Find same-entity recipe receipts in the generation block or later reveal."""
    epoch, known, born, stack, recipes = 0, {}, {}, [], {}
    visible = {}
    for row in events:
        op=row['op']
        if op=='reset_game':
            epoch+=1
            known.clear()
            stack.clear()
            visible.clear()
            continue
        if op=='block_start':
            stack.append((row['blockType'],row['source'],row['index']))
        elif op=='block_end' and stack:
            stack.pop()
        if op=='tag_change' and row.get('tag') in (471,472) and (packet:=visible.get(row['entity'])):
            if tuple(stack)==packet['stack']:
                packet['parts'][row['tag']]=row['value']
                parts=[packet['parts'].get(tag) for tag in (471,472)]
                if all(part in POTION_PARTS for part in parts) and parts[0]!=parts[1]:
                    recipes.setdefault(epoch,{})[row['entity']]=dict(
                        creation=packet['creation'],owner=packet['owner'],source=packet['source'],
                        parts=parts,reveal=row['index'],visible_at_creation=True)
        if op=='change_entity':
            born.pop((epoch,row['entity']),None)
            visible.pop(row['entity'],None)
        if op not in ('full_entity','show_entity','change_entity'):
            continue
        tags=row.get('tags',{})
        entity,cid=row['entity'],row.get('cardId')
        if cid:
            known[entity]=(cid,tags)
        if op=='full_entity' and cid in (None,'','JAIL_504t3p') and tags.get('49') in (3,6) and stack and stack[-1][0]==3:
            generator=stack[-1][1]
            definition,info=known.get(generator,(None,{}))
            parent=info.get('313')
            if (definition=='JAIL_504t5' and info.get('1284')==127154
                    and known.get(parent,(None,{}))[0]=='JAIL_504t3'
                    and len(stack)>1 and stack[-2][:2]==(3,parent) and info.get('50')==tags.get('50')):
                if not cid:
                    born[(epoch,entity)]=(row['index'],parent,generator,tags['50'])
                elif tags.get('313')==generator and tags.get('1284')==128771:
                    visible[entity]=dict(creation=row['index'],owner=tags['50'],source=parent,
                                         stack=tuple(stack),parts={})
        if op=='show_entity' and cid=='JAIL_504t3p' and (original:=born.get((epoch,entity))):
            creation,parent,generator,owner=original
            parts=[tags.get(tag) for tag in ('471','472')]
            if (tags.get('313')==generator and tags.get('50')==owner
                    and tags.get('1284')==128771 and all(part in POTION_PARTS for part in parts)
                    and parts[0]!=parts[1]):
                recipes.setdefault(epoch,{})[entity]=dict(creation=creation,owner=owner,source=parent,
                                                         parts=parts,reveal=row['index'])
    return recipes


def potion_comparison(obs,state,births):
    result=[]
    for entity,recipe in births.items():
        if obs.tag(entity,49)!=3:
            continue
        owner=recipe['owner']
        slot=obs.tag(entity,263)
        hand=state['players'][owner-1]['hand']
        if not 0<slot<=len(hand):
            continue
        actual=hand[slot-1].get('verificationPotionComponents')
        if actual!=recipe['parts']:
            result.append([f"{owner}.hand.{slot-1}.potionComponents",recipe['parts'],actual])
    return result


def recorded_elise_spell_markers(artifact):
    """Track the hero's binary preview marker separately from actual spell power."""
    effects = {'TLC_100t12e':1, 'TLC_100t22e':2, 'TLC_100t32e':4}
    if not any(packet.get('cardId') in effects for packet in artifact['events']):
        return {}
    observed = Observation(artifact)
    frames, markers = [], {}
    for packet in artifact['events']:
        op, index = packet['op'], packet['index']
        if op in ('create_game','reset_game'):
            frames.clear()
        elif op=='sub_spell_start':
            frames.append([])
        elif op=='sub_spell_end' and frames:
            frames.pop()
        elif op=='show_entity' and frames and packet.get('cardId') in effects:
            tags = packet['tags']
            owner, source = tags.get('50'), tags.get('313')
            parent = observed.entities.get(source,{}).get('cardId')
            if (parent in ('TLC_100t1','TLC_100t2','TLC_100t3')
                    and tags.get('40')==observed.players.get(owner)
                    and observed.tag(source,50)==owner):
                frames[-1].append((packet['entity'],owner,effects[packet['cardId']],False))
        elif op=='tag_change' and packet.get('tag')==291 and frames and len(frames[-1])==1:
            actor, owner, value, witnessed = frames[-1][0]
            eid = packet['entity']
            if (packet['value']==value and observed.tag(eid,291)==0
                    and observed.tag(eid,50)==owner and observed.tag(eid,49)==3 and observed.kind(eid)==5):
                frames[-1][0] = (actor,owner,value,True)
        elif op=='tag_change' and packet.get('tag')==192 and observed.kind(packet['entity'])==3:
            hero = packet['entity']
            actor = None
            if frames and len(frames[-1])==1 and packet['value']==1 and observed.tag(hero,192)==0:
                candidate, owner, _, witnessed = frames[-1][0]
                if (witnessed and owner==observed.tag(hero,50) and observed.tag(candidate,49)==1
                        and hero==observed.tag(observed.players.get(owner),27)):
                    actor = candidate
            markers.setdefault((observed.epoch,hero),[]).append((index,actor))
        elif op in ('show_entity','change_entity') and packet.get('tags',{}).get('202')==3:
            markers.setdefault((observed.epoch,packet['entity']),[]).append((index,None))
        observed.apply(packet)
    return markers


def recorded_shaladrassil_delivery(action, packets, obs, owner, hand_before):
    if action.get('cardId') != 'EDR_846' or action['player'] != owner:
        return None
    source = action['source']
    if obs.tag(source,49) != 3 or obs.tag(source,50) != owner:
        return None
    capacity = obs.tag(obs.players[owner],28) or 10
    count = min(5, capacity-hand_before+1)
    # The receipt includes only cards that physically entered the hand.
    stack, born = [], []
    cast = None
    for row in packets:
        if row['index'] > action['root_end']:
            break
        if row['op'] == 'block_start':
            stack.append(row)
            if row['blockType'] == 3 and row['source'] == source:
                if cast is not None:
                    return None
                cast = row
        elif row['op'] == 'block_end' and stack:
            stack.pop()
        elif row['op'] == 'full_entity' and (row['tags'].get('313'),row['tags'].get('1284')) == (source,115090):
            if cast is None or cast not in stack:
                return None
            born.append(row)
    if not born or len(born) != count or len({r['entity'] for r in born}) != count:
        return None
    if any(r['entity'] in obs.entities or (r['tags'].get('49'),r['tags'].get('50'),r['tags'].get('263'))
           != (3,owner,hand_before+i) for i,r in enumerate(born)):
        return None
    order = [r.get('cardId') for r in born]
    pools = ({f'DREAM_0{i}' for i in range(1,6)}, {f'EDR_846t{i}' for i in range(1,6)})
    if len(set(order)) != count or not any(set(order) <= pool for pool in pools):
        return None
    return dict(source=source, native_order=order, creation_events=[r['index'] for r in born],
                hand_capacity=capacity)


def split_play_acknowledgements(actions, events, positions, barriers, resets):
    """Record a native payment acknowledgement and its only complete play as one action."""
    acknowledgements = {}
    allowed_tags = {25, 263, 269, 295, 317, 418, 430, 2245}
    for i, (first, play) in enumerate(zip(actions, actions[1:])):
        if (first.get('cardId') or not play.get('cardId') or i in barriers or i+1 in resets
                or first['action']['kind'] != 'play' or play['action']['kind'] != 'play'
                or first.get('source') != play.get('source') or first['player'] != play['player']
                or first['turn'] != play['turn']):
            continue
        source = first['source']
        header = events[bisect_right(positions, first['event']):bisect_left(positions, first['root_end'])]
        if (not header or any(row['op'] != 'tag_change' or row['tag'] not in allowed_tags for row in header)
                or not any(row['entity'] == source and row['tag'] == 263 and row['value'] == 0 for row in header)):
            continue
        between = events[bisect_right(positions, first['root_end']):bisect_left(positions, play['event'])]
        if any(row['op'] != 'xml_MetaData' for row in between):
            moved = [row['value'] for row in between if row['op']=='tag_change'
                     and row['entity']==source and row['tag']==49]
            clocksworth_transport = (play['cardId']=='TIME_038t3' and moved==[6,3]*3 and all(
                row['op'] in ('xml_MetaData','block_end')
                or row['op']=='block_start' and row['blockType']==5 and row['source']==source
                or row['op']=='tag_change' and (row['tag']==263 or row['tag']==49 and row['entity']==source)
                for row in between))
            if not clocksworth_transport:
                continue
        body = events[bisect_right(positions, play['event']):bisect_right(positions, play['root_end'])]
        if any(row['op'] == 'show_entity' and row['entity'] == source and row.get('cardId') == play['cardId']
               for row in body):
            acknowledgements[i] = play['event']
    return acknowledgements


def recorded_tyrande_charges(row, obs, actions, begin, cards, grant_event, cut):
    tags = row['tags']
    player = tags.get('50')
    source = obs.entities.get(tags.get('313'), {})
    if (row['cardId'] != 'EDR_464e2' or tags.get('2', 0) > 0 or not grant_event
            or tags.get('49') != 1 or tags.get('1284') != 114326
            or tags.get('40') != obs.players.get(player)
            or source.get('cardId') != 'EDR_464' or source['tags'].get('50') != player):
        return None
    played = [cards.get(a.get('cardId'), {}).get('type') for a in actions[begin:]
              if a['event'] <= cut and a['player'] == player and a['action']['kind'] == 'play']
    remaining = 3 - played.count('SPELL')
    return remaining if None not in played and remaining in (1, 2, 3) else None


def recompile(bridge, rid, owner, artifact, support, actions, draws, reveals, barriers, resets,
              normalize_attachments=True, export_policy=False, diagnostic_restarts=0):
    if not actions:
        return [], []
    opt = scan_options(artifact, actions)
    cuts = sorted({0, len(actions), *[i + 1 for i in barriers if i >= 0], *resets})
    obs = Observation(artifact)
    elise_markers = recorded_elise_spell_markers(artifact)
    cursor = 0
    segments, steps = [], []
    deck_path = LOCAL / 'replay-batch' / rid / 'summary.json'
    deck_info = read(deck_path) if deck_path.exists() else {}
    events = artifact['events']
    positions = [e['index'] for e in events]
    beatrix_copies = opening_beatrix_copies(events, actions[0]['event'])
    beatrix_changes = {}
    if beatrix_copies:
        for event in events:
            if event['op']=='change_entity' and event['entity'] in beatrix_copies:
                beatrix_changes.setdefault(event['entity'],[]).append(event['index'])
    assembled_reveal_events = {e['index'] for e in events if e['op'] in ('full_entity', 'show_entity')
                              and e.get('cardId') and any(e.get('tags', {}).get(key, 0) > 1
                                                        for key in ('4572', '4573'))}
    partial_timeline = any(e['op']=='create_game' and e.get('game',{}).get('tags',{}).get('20',0)>1
                           for e in events[:1])
    draw_positions = [d['event'] for d in draws]
    action_positions = [a['event'] for a in actions]
    split_plays = split_play_acknowledgements(actions, events, positions, barriers, resets)
    if split_plays:
        actions = [dict(a) for a in actions]
        for i in split_plays:
            actions[i+1]['pre'] = actions[i]['pre']
    early_entity_echoes = staged_rewind_echoes(actions, events, positions) | staged_summon_echoes(actions, events, positions)
    spell_payloads = captured_spell_reveals(events)
    tucked_actors = (tucked_cost_actors(events, actions, positions) | deathwing_cost_actors(events, actions, positions)
                     | tentacle_lash_deck_actors(events))
    if any(row.get('cardId')=='END_021e' for row in events):
        tucked_actors.update(concealed_weaponsmith_buffs(events))
    if any(row.get('cardId')=='GBL_016e' for row in events):
        tucked_actors.update(concealed_zakajz_cost_layers(events, draws, support.cards))
    if any(row.get('cardId')=='CATA_136e' for row in events):
        tucked_actors.update(concealed_azshara_buffs(events))
    if any(row.get('cardId')=='EDR_100t9e' for row in events):
        tucked_actors.update(concealed_reborn_gifts(events))
    generated_printings=watfin_definition_evidence(events,support.cards,owner)
    vyranoth_layers = (recorded_vyranoth_layers(events)
                       if any(row.get('cardId') in ('CATA_213e', 'BE_856e', 'DINO_421e', 'TIME_609t2e', 'BE_090e1') for row in events) else {})
    potion_evidence=concealed_potions(events)
    amitut_decks=recorded_amitut_deck(actions,events,positions)
    amitut_copies=witnessed_amitut_copies(actions,events,positions)
    random_cards = {cid for cid,card in support.cards.items() if
                    'random' in (card.get('text') or '').lower() or '随机' in (card.get('text') or '')}
    random_cards.update(RANDOM_DAMAGE_SOURCES,RECORDED_POOL_SOURCES,('BE_009','BE_287','BE_EVENT_100','BE_EVENT_101',
        'TIME_875t1','JAIL_511','CORE_BAR_311','BAR_311','EDR_849','MIS_107','EDR_810t','TIME_750','TLC_432',
        'BE_013','BE_017','WON_037','CORE_WON_145','CORE_RLK_087','EDR_485','EDR_238','TIME_020t1','WW_425','RLK_720',
        'CFM_621t37','JAIL_504t3p','JAIL_328','BE_996','EDR_251','EDR_256','EDR_780','TIME_033','EDR_232','TIME_034','FIR_959','TLC_244',
        'TIME_441','TLC_254','TLC_240','TLC_434','TIME_005t1','MEND_046t','MEND_302','JAIL_852','BE_801','DRG_075','ETC_409','CATA_721','EDR_453','JAIL_327','FIR_929','TLC_226'))
    shatter_evidence = shatter_parent_reveals(events)
    hidden_gifts = held_gift_actors(events)
    shatter_merges = shatter_combination_reveals(events)
    elise_evidence = {i: witness for i, action in enumerate(actions) if i in barriers and (witness :=
        elise_battlecry_evidence(action, actions[i+1]['event'] if i+1 < len(actions) else positions[-1]+1,
                                  events, positions))}
    spawn_evidence = {i: witness for i, action in enumerate(actions) if i in barriers and (witness :=
        spawn_of_cthun_evidence(action, events, positions))}
    informant_evidence = {i: witness for i, action in enumerate(actions) if i in barriers and (witness :=
        informant_class_evidence(action, events, positions))}
    revealed_originals = {}
    redefined = set()
    shadow_originals = {}
    for index, packet in enumerate(events):
        if packet['op']=='reset_game':
            break
        if packet['op']=='change_entity':
            redefined.add(packet['entity'])
        elif packet['op'] in ('full_entity','show_entity') and packet.get('cardId'):
            eid=packet['entity']
            tags = packet.get('tags', {})
            if (packet['op'] == 'show_entity' and tags.get('435') == 126088
                    and tags.get('779') == 1 and tags.get('202') == 5
                    and (tags.get('1284') == 86233 or any(
                        r['op']=='show_entity' and r.get('cardId')=='RLK_567e2'
                        and r['tags'].get('40')==eid and r['tags'].get('313')==eid
                        and r['tags'].get('1284',0) in (86233, support.cards.get(packet['cardId'], {}).get('dbfId'))
                        for r in events[index+1:index+4]))):
                shadow_originals.setdefault(eid, dict(cardId='CORE_RLK_567', evidence_event=packet['index']))
                if eid not in redefined:
                    revealed_originals.setdefault(eid, 'CORE_RLK_567')
            elif eid not in redefined:
                revealed_originals.setdefault(eid,packet['cardId'])
    base_aliases = {cid: base for base in ('GAME_005','CS2_101t') for cid,c in support.cards.items()
                    if all(c.get(k) == support.cards[base].get(k)
                           for k in ('name','text','type','cost','attack','health'))}

    base_aliases.update(JAIL_504tt01='CFM_712_t01',JAIL_504tt04='CFM_712_t04')
    for size in range(1,31):
        current, legacy = f'JAIL_504tt{size:02d}', f'CFM_712_t{size:02d}'
        left, right = support.cards.get(current), support.cards.get(legacy)
        if left and right and all(left.get(k)==right.get(k)
                                  for k in ('nameEn','textEn','type','cost','attack','health')):
            base_aliases[current]=legacy
    for card_id in ('CATA_550t2','CATA_550t3','CATA_550t4','CATA_550t5','CATA_550t6'):
        if all(support.cards[card_id].get(key)==support.cards['CATA_550t'].get(key)
               for key in ('text','type','cost','attack','health')):
            base_aliases[card_id]='CATA_550t'

    entry_order = {}
    attachment_entry_turns = {}
    rafaam_receipts = {d['event']: d for d in draws if d.get('recipe') == 'TIME_005t1'
                      and d.get('same_block_receipt') and not d.get('burned')}
    held_rafaams = {}
    # A legacy capture can contain the complete Coin play while omitting the
    # temporary-resource tag channel. Only then derive the known one-turn credit.
    coin_wire, coin_start, coin_used_before = {}, {}, {}
    if not any(row.get('tag') == 295 or '295' in row.get('tags', {}) for row in events):
        for action in actions:
            if action.get('cardId') != 'GAME_005' or action['action']['kind'] != 'play':
                continue
            source = action['source']
            body = events[bisect_left(positions, action['event']):bisect_right(positions, action['root_end'])]
            cast = [row for row in body if row['op'] == 'block_start' and row['blockType'] == 3
                    and row['source'] == source]
            retired = [row for row in body if row['op'] == 'tag_change' and row['entity'] == source
                       and row['tag'] == 49 and row['value'] == 4]
            if (len(cast) == len(retired) == 1 and cast[0]['index'] < retired[0]['index']
                    and any(row['op'] == 'show_entity' and row['entity'] == source and row.get('cardId') == 'GAME_005'
                            and row['tags'].get('466') == 0 and row['tags'].get('50') == action['player']
                            for row in body)):
                retired_event = retired[0]['index']
                coin_wire[retired_event] = action['player']
                coin_start[cast[0]['index']] = (retired_event, action['player'])
    coin_turn = {}
    coin_recovered = set()

    def advance(cut):
        nonlocal cursor
        while cursor < len(events) and events[cursor]['index'] <= cut:
            packet = events[cursor]
            if packet['index'] in early_entity_echoes:
                cursor += 1
                continue
            op = packet['op']
            eid = packet.get('entity')
            old_zone = obs.tag(eid,49) if eid else 0
            obs.apply(packet)
            if op == 'show_entity' and '48' not in packet['tags']:
                printing = generated_printings.get((obs.epoch, eid))
                if (printing and printing[0] < packet['index'] and printing[1] == packet.get('cardId')
                        and printing[2].get('48') == 0):
                    obs.entities[eid]['definitionTags']['48'] = 0
            elif op == 'tag_change' and packet['tag'] == 1565:
                printing = generated_printings.get((obs.epoch, eid))
                if printing and printing[0] == packet['index'] and printing[2].get('48') == 0:
                    obs.entities[eid]['definitionTags']['48'] = 0
            if op in ('create_game','reset_game'):
                coin_turn.clear()
            elif op == 'tag_change' and packet['tag'] == 23 and packet['value'] == 1 and eid in coin_turn:
                obs.entity(eid)['tags'].pop('295', None)
                coin_turn.pop(eid)
            elif coin := coin_start.get(packet['index']):
                retired, player = coin
                controller = obs.players.get(player)
                if controller:
                    coin_used_before[retired] = obs.tag(controller, 25)
            elif player := coin_wire.get(packet['index']):
                controller = obs.players.get(player)
                spent_before = coin_used_before.pop(packet['index'], None)
                # Some legacy captures encode the Crystal by lowering RESOURCES_USED.
                if (controller and obs.current() == player and obs.tag(controller, 26) < 10
                        and spent_before is not None and obs.tag(controller, 25) == spent_before):
                    coin_turn[controller] = coin_turn.get(controller, 0) + 1
                    obs.entity(controller)['tags']['295'] = coin_turn[controller]
                    coin_recovered.add(packet['index'])
            if op in ('create_game','reset_game'):
                entry_order.clear()
                attachment_entry_turns.clear()
                held_rafaams.clear()
            elif eid and isinstance(eid,int) and op in ('tag_change','full_entity','show_entity','change_entity','hide_entity'):
                zone = obs.tag(eid,49)
                receipt = rafaam_receipts.get(packet['index'])
                if receipt and receipt['entity'] == eid and (old_zone, zone) == (2, 3):
                    held_rafaams[eid] = receipt
                elif eid in held_rafaams and (zone != 3 or op in ('full_entity','change_entity')
                        or obs.tag(eid,50) != held_rafaams[eid]['owner']):
                    held_rafaams.pop(eid)
                if zone in (1,7) and (zone != old_zone or op in ('full_entity','change_entity')):
                    entry_order[eid] = packet['index']
                    if zone == 1:
                        attachment_entry_turns[eid] = obs.tag(obs.game, 20)
                elif zone not in (1,7):
                    entry_order.pop(eid,None)
                    attachment_entry_turns.pop(eid,None)
            cursor += 1

    pending = deque(zip(cuts, cuts[1:]))
    opaque_fins_until = -1

    def resume_diagnostic(segment, start_at, end, later_turn=None):
        nonlocal diagnostic_restarts
        if not diagnostic_restarts:
            return
        minimum_event = positions[cursor - 1] if cursor else positions[0]
        restart = next((j for j in range(start_at, end) if actions[j]['pre'] >= minimum_event
                        and (later_turn is None or actions[j]['turn'] > later_turn)), None)
        if restart is not None:
            segment['diagnostic_resume'] = actions[restart]['pre']
            diagnostic_restarts -= 1
            pending.appendleft((restart, end))

    while pending:
        start, end = pending.popleft()
        if actions[start]['pre'] < opaque_fins_until:
            resume = bisect_right(action_positions, opaque_fins_until, start, end)
            if resume > start:
                span_end = min(opaque_fins_until, actions[end]['pre']) if end < len(actions) else opaque_fins_until
                segments.append(dict(start=actions[start]['pre'], end=span_end, total_actions=resume-start,
                                     epoch=obs.epoch,
                                     verification_only=True, status='evidence_limited_cut',
                                     evidence=dict(kind='opaque_fins_active', release_event=opaque_fins_until)))
            if resume == end:
                continue
            start = resume
        lower = actions[start]['pre']
        upper = actions[end]['pre'] if end < len(actions) else positions[-1]
        segment = dict(start=lower, end=upper, epoch=None, total_actions=end-start,
                       verification_only=True, status='checked')
        segments.append(segment)
        advance(lower)
        segment['epoch'] = obs.epoch
        cp = obs.checkpoint()
        for entity in cp['entities']:
            hero = entity['entity']
            if entity['tags'].get('192')!=1 or (obs.epoch,hero) not in elise_markers:
                continue
            previous = [mark for mark in elise_markers[(obs.epoch,hero)] if mark[0]<=lower]
            if previous and (actor := previous[-1][1]) and obs.tag(actor,49)==1:
                entity['tags'].pop('192')
                segment.setdefault('verified_elise_hero_sp_preview',[]).append(dict(
                    hero=hero, actor=actor, event=previous[-1][0]))
        restored_gifts=restore_held_gifts(cp,hidden_gifts.get(obs.epoch),events,positions)
        if restored_gifts:
            segment['verified_held_dark_gifts']=restored_gifts
        for entity in cp['entities']:
            if entity['cardId']=='CATA_452' and expired_spellweaver_quote(obs,entity['entity']):
                entity['tags'].pop('48',None)
        retired_historical_offers = {eid for choice in cp['completedChoices']
            if obs.entities.get(choice['source'], {}).get('cardId') in ('TIME_013', 'TIME_016')
            for eid in set(choice['offered']) - set(choice['selected'])
            if obs.tag(eid,49)==4 and obs.tag(eid,313)==choice['source']
            and (obs.tag(eid,1284), obs.entities.get(eid, {}).get('cardId')) in
                {(119686, 'MIS_701'), (119964, 'YOG_510'), (119964, 'JAM_010')}}
        if retired_historical_offers:
            cp['entities']=[row for row in cp['entities'] if row['entity'] not in retired_historical_offers]
            segment['verified_retired_historical_offers']=sorted(retired_historical_offers)
        if tucked_actors:
            rows={row['entity']:row for row in cp['entities']}
            for (epoch,eid),(creation,reveal_actor) in tucked_actors.items():
                actor=rows.get(eid)
                tags=reveal_actor['tags']
                host=rows.get(tags['40'])
                zones={'END_021e': (1, 3), 'EDR_100t9e': (3,)}.get(reveal_actor['cardId'], (2,))
                if (epoch==obs.epoch and creation<lower<reveal_actor['index'] and actor and actor['hidden']
                        and actor['tags'].get('49')==1 and host and host['hidden'] and host['tags'].get('49') in zones):
                    actor.update(cardId=reveal_actor['cardId'],hidden=False)
                    actor['tags'].update({key: tags[key] for key in ('40', '202', '313', '1284') if key in tags})
        for row in cp['entities']:
            if row['entity'] in entry_order:
                row['verificationEnteredPlayEvent'] = entry_order[row['entity']]
            if row['cardId'] in ('BE_870e', 'JAIL_851e') and (grant_turn := attachment_entry_turns.get(row['entity'])):
                row['tags']['31273'] = grant_turn
            if row['cardId'] == 'EDR_464e2':
                grant = entry_order.get(row['entity'], 0)
                begin = bisect_right(action_positions, grant)
                if remaining := recorded_tyrande_charges(
                        row, obs, actions, begin, support.cards, grant, lower):
                    row['tags']['2'] = 3 - remaining
                    segment.setdefault('verified_tyrande_repeat_charges', []).append(
                        dict(entity=row['entity'], grant_event=grant, remaining=remaining))
            printing=generated_printings.get((obs.epoch,row['entity']))
            if printing and printing[0]<=lower and (row['cardId']==printing[1]
                    or row['hidden'] and not row['cardId']
                    and reveals.get(row['entity'],{}).get('cardId')==printing[1]):
                row.setdefault('definitionTags',{}).update(printing[2])
        cp['entities'] = [row for row in cp['entities'] if not obs.pending_stadium_weapon(row['entity'])]
        cp['startingDeckEvidence'] = starting_deck_evidence(cp,artifact,deck_info,revealed_originals,owner)
        segment_draws = [d for d in draws if lower < d['event'] <= upper]
        drawn_minions = {}
        for receipt in segment_draws:
            if receipt['mode']=='ordinary' and receipt.get('same_block_receipt') and not receipt.get('burned'):
                native = events[bisect_left(positions, receipt['event'])]
                if native['op']=='show_entity' and native['tags'].get('202')==4 and native['tags'].get('49')==3:
                    drawn_minions.setdefault(receipt['entity'], native)
        for row in cp['entities']:
            native = drawn_minions.get(row['entity'])
            tags = row['tags']
            if (not native or not row['hidden'] or not row['cardId'] or row['cardId']!=native['cardId']
                    or tags.get('49')!=2 or tags.get('50')!=native['tags'].get('50')
                    or any(tags.get(key)!=0 for key in ('48','47','45'))):
                continue
            definition = support.cards.get(row['cardId'], {})
            if (native['tags'].get('45',0)>0 and all(
                    native['tags'].get(key,0)==(definition.get(stat) or 0)
                    for key,stat in (('48','cost'),('47','attack'),('45','health')))):
                for key in ('48','47','45'):
                    tags.pop(key)
                segment.setdefault('verified_masked_deck_printing', []).append(
                    dict(entity=row['entity'],card=row['cardId'],draw_event=native['index']))
        # Use recorded reveals only for this isolated continuation check. They
        # are never written to discovery inputs or training checkpoints.
        recovered_parents = {eid: row for eid, row in shatter_evidence.get(obs.epoch, {}).items()
                             if eid not in reveals and lower < row['shatter_native_event'] <= upper}
        recovered_halves = {eid: row for eid, row in shatter_merges.get(obs.epoch, {}).items()
                            if eid not in reveals and lower < row['shatter_merge_event'] <= upper}
        scoped_payloads = {eid: entry for eid,entry in spell_payloads.get(obs.epoch,{}).items()
                           if entry['last_definition_change']<=lower}
        forced_originals=forced_original_identities(cp,cp['startingDeckEvidence'],revealed_originals,redefined,owner)
        # A late Shadow of Demise reveal describes its temporary face. Its printed
        # identity before the original deck draw comes from TRANSFORMED_FROM_CARD.
        deck_shadows = {row['entity']: shadow_originals[row['entity']] for row in cp['entities']
                        if row['entity'] in shadow_originals and row['hidden'] and row['tags'].get('49') == 2
                        and row.get('initialDeckOwner') == row['tags'].get('50')}
        held_base_shadows = {}
        history = cp['ruleHistory']
        if obs.epoch == 0 and 'casts' in history['coverage'] and 'residences' in history['coverage']:
            last_cast = {}
            first_draw = {}
            for fact in history['facts']:
                if fact['kind']=='cast':
                    last_cast[fact['controller']] = fact['event']
                if fact['kind']=='hand' and fact.get('fromZone')==2:
                    first_draw.setdefault(fact['entity'],fact['event'])
            for row in cp['entities']:
                entity, side = row['entity'], row['tags'].get('50')
                if (entity in shadow_originals and row['hidden'] and not row.get('cardId')
                        and row['tags'].get('49')==3 and side in (1,2)
                        and row.get('initialDeckOwner')==side and entity in first_draw
                        and last_cast.get(obs.players[side],-1)<first_draw[entity]):
                    # A hidden original held since its draw has no witnessed
                    # copy trigger yet. Do not install its later spell face.
                    held_base_shadows[entity] = shadow_originals[entity] | dict(hand_entry=first_draw[entity])
        map_shadows = map_selected_shadow(cp, actions[start-1], shadow_originals) if start else {}
        prefix_reveals = observation_scoped_reveals(reveals, assembled_reveal_events, lower)
        proof = fixture(cp, segment_draws,
                        forced_originals | scoped_payloads | prefix_reveals | recovered_parents | recovered_halves
                        | deck_shadows | held_base_shadows | map_shadows)
        if deck_shadows:
            segment['verified_shadow_deck_identities'] = deck_shadows
        if held_base_shadows:
            segment['verified_untriggered_held_shadows'] = held_base_shadows
        if map_shadows:
            segment['verified_map_shadow_identities'] = map_shadows
        if actions[start].get('cardId') == 'JAIL_510':
            bottom = recorded_imp_bottom(obs, events, positions, actions[start]['player'])
            if bottom:
                ranks = dict(zip(bottom, (1, 2)))
                for row in cp['entities']:
                    if row['entity'] in ranks:
                        row['verificationDeckBottomRank'] = ranks[row['entity']]
                        row['imputedCardId'] = 'JAIL_399t1'
                segment['verified_deck_bottom_prefix'] = bottom
        if amitut_decks:
            by_entity={row['entity']:row for row in cp['entities']}
            for evidence in amitut_decks.values():
                if evidence['end']>lower:
                    continue
                for pair in evidence['pairs']:
                    host=by_entity.get(pair['copy'])
                    actor=by_entity.get(pair['actor'])
                    if not host or not actor or host['tags'].get('49')!=2 or actor['tags'].get('49')!=1:
                        continue
                    if not pair['definition']:
                        host.pop('imputedCardId',None)
                        host['verificationOpaqueDeck']=True
                    elif lower<pair['actor_reveal']:
                        if host['hidden']:
                            host['imputedCardId']=pair['definition']
                        actor.update(cardId='BE_143t2e',hidden=False)
                        actor['tags'].update({'40':pair['copy'],'202':6,'313':evidence['source'],'1284':130327})
        portal = initial_broxigar_portal(obs, actions[start],
            actions[start+1]['pre'] if start+1 < len(actions) else positions[-1], events, positions, redefined)
        if portal and portal['entity'] not in reveals:
            witnessed = next(row for row in cp['entities'] if row['entity'] == portal['entity'])
            witnessed['imputedCardId'] = portal['cardId']
            segment['verified_initial_portal'] = portal
        temporary=temporary_hand_evidence(obs)
        ido_spells={obs.tag(e['entity'],2):e['entity'] for e in obs.entities.values()
                    if e['cardId']=='TLC_241' and obs.tag(e['entity'],49)==1 and obs.tag(e['entity'],1452)==117953}
        for entity in cp['entities']:
            if entity['hidden'] and not entity['cardId'] and entity['entity'] in held_rafaams:
                receipt = held_rafaams[entity['entity']]
                entity['verificationRafaamFamily'] = True
                segment.setdefault('verified_rafaam_family_receipts', []).append(
                    dict(entity=entity['entity'], draw_event=receipt['event'], source=receipt['source']))
            if entity['entity'] in temporary:
                entity['verificationTemporaryHand']=True
            ido=ido_spells.get(entity['entity'])
            if (ido and entity['tags'].get('385')==ido and entity['tags'].get('49')==3
                    and entity['tags'].get('50')==obs.tag(ido,50)
                    and entity.get('cardId','') in ('','TLC_241t')):
                entity['imputedCardId']='TLC_241t'
            witnessed=reveals.get(entity['entity'])
            potion=potion_evidence.get(obs.epoch,{}).get(entity['entity'])
            if (potion and not potion.get('visible_at_creation') and potion['creation']<=lower<potion['reveal']
                    and entity['tags'].get('49')==3 and entity['tags'].get('50')==potion['owner']
                    and entity.get('cardId','') in ('','JAIL_504t3p')):
                entity['imputedCardId']='JAIL_504t3p'
                entity['tags'].update(zip(('471','472'),potion['parts']))
            if (entity['hidden'] and entity['tags'].get('49')==7 and witnessed
                    and lower<witnessed['evidence_event']<=upper
                    and support.cards.get(witnessed['cardId'],{}).get('tags',{}).get('SECRET')==1
                    and entity.get('cardId','') in ('',witnessed['cardId'])
                    and not any(row['op']=='change_entity' and row['entity']==entity['entity']
                                for row in events[bisect_right(positions,lower):
                                                  bisect_right(positions,witnessed['evidence_event'])])):
                entity['imputedCardId']=witnessed['cardId']
                proof['reveals'].append(dict(entity=entity['entity'],**witnessed))
        for entity in cp['entities']:
            if entity['hidden'] and entity['tags'].get('49')==6 and entity['entity'] in scoped_payloads:
                known=scoped_payloads[entity['entity']]
                if known['capture_event']<=lower and entity['tags'].get('202',5)==5:
                    entity['imputedCardId']=known['cardId']
                    entity['tags']['202']=5
        if recovered_parents:
            segment['verified_shatter_parents'] = recovered_parents
        if recovered_halves:
            segment['verified_shatter_halves'] = recovered_halves
        preparation = hidden_prepare_payment(obs, actions[start], events, positions, reveals, owner)
        if preparation:
            source = next(row for row in cp['entities'] if row['entity'] == preparation['entity'])
            source['verificationPreparePayment'] = preparation['paid']
            segment['verified_prepare'] = preparation
        if start in elise_evidence:
            source = next((row for row in cp['entities'] if row['entity'] == actions[start]['source']), None)
            if source and source['tags'].get('49') == 3:
                source['verificationEliseBattlecry'] = True
                segment['verified_elise_choices'] = elise_evidence[start]
        if start in spawn_evidence:
            source = next((row for row in cp['entities'] if row['entity'] == actions[start]['source']), None)
            if source and source['tags'].get('49') == 3:
                source['verificationSpawnBattlecry'] = True
                segment['verified_spawn_battlecry'] = spawn_evidence[start]
        if start in informant_evidence:
            source = next((row for row in cp['entities'] if row['entity'] == actions[start]['source']), None)
            if source and source['tags'].get('49') == 3:
                source['tags']['2'] = informant_evidence[start]['card_class']
                segment['verified_informant_class'] = informant_evidence[start]
        secret_quote=concealed_secret_payment(obs,actions[start],events,positions,owner,reveals,support.cards)
        if secret_quote:
            source=next(row for row in cp['entities'] if row['entity']==secret_quote['entity'])
            source['imputedCardId']=secret_quote['cardId']
            source['tags']['48']=secret_quote['paid']
            segment['verified_concealed_secret_payment']=secret_quote
        reveal = (root_reveal(obs, actions[start], events, positions, owner)
                  or attachment_reveal(obs, actions[start], events, positions))
        if reveal:
            payment = hidden_payment(obs, actions[start], reveal, events, positions)
            source = next(row for row in cp['entities'] if row['entity'] == reveal['entity'])
            source['imputedCardId'] = reveal['cardId']
            if charge := revealed_overseer_charge(obs, actions[start], reveal, events, positions, support.cards):
                source['tags']['2'] = 1
                segment['verified_overseer_charge'] = charge
            parts = revealed_assemble_parts(obs, actions[start], reveal, events, positions)
            if reveal['cardId']=='JAIL_504t3p' and all(reveal['tags'].get(k,0)>0 for k in ('471','472')):
                source['tags'].update({k:reveal['tags'][k] for k in ('471','472')})
            if parts:
                source['tags'].update(parts)
                segment['verified_revealed_assemble_parts'] = parts
                segment['retrospective_assembled_root'] = dict(
                    event=actions[start]['event'], pre=lower, reveal=reveal['index'],
                    entity=reveal['entity'])
            tags=reveal['tags']
            grove_draw = revealed_grove_draw(actions[start], reveal)
            if grove_draw is not None:
                source['tags']['2'] = grove_draw
                segment['verified_grove_play_reveal'] = {'event': reveal['index'], 'draw_count': grove_draw}
            if (reveal['cardId'] in ('DREAM_01','DREAM_02','DREAM_03','DREAM_04','DREAM_05')
                    and (obs.entities.get(tags.get('313'), {}).get('cardId'), tags.get('1284'))
                    in (('EDR_846',115090), ('EDR_001',113328))
                    and tags.get('313') == obs.tag(reveal['entity'], 385)):
                source['tags'].update({k: tags[k] for k in ('313','1284')})
                segment['verified_current_dream_definition'] = reveal['index']
            if reveal['cardId'] == 'JAIL_432' and tags.get('386') == 1:
                source['tags']['386'] = 1
                segment['verified_held_copy_played'] = reveal['index']
            if (tags.get('781')==46119 and tags.get('782')==14 and all(tags.get(k,0)>0 for k in ('471','472'))
                    and obs.entities.get(tags.get('313'),{}).get('cardId')=='TLC_EVENT_400'):
                source['tags'].update({k:tags[k] for k in ('313','471','472','781','782')})
                segment['verified_storm_components']=[tags[k] for k in ('471','472')]
            payload_damage = revealed_blackwing_breath(obs, reveal)
            if payload_damage is not None:
                source['tags']['2'] = payload_damage
                segment['verified_blackwing_breath_damage'] = payload_damage
            if ((reveal['cardId']=='BE_287' and reveal.get('tags',{}).get('2',0)>=6)
                    or (reveal['cardId']=='JAIL_732' and 1<=reveal.get('tags',{}).get('2',0)<=10)
                    or (reveal['cardId']=='CATA_131' and 0<=reveal.get('tags',{}).get('2',-1)<=4)
                    or (reveal['cardId']=='CATA_132' and 0<=reveal.get('tags',{}).get('2',-1)<=8)
                    or (reveal['cardId'] in ('CATA_585','CATA_498','MEND_100t') and reveal.get('tags',{}).get('2',0)>0)):
                source['tags']['2']=reveal['tags']['2']
            revealed_buffs = hidden_hand_attachments(obs, actions[start], reveal, events, positions)
            if revealed_buffs:
                # A visible-at-play attachment may be newer than the stats last
                # published while the physical card was still in hand. The reveal
                # precedes placement, so its totals do not include board auras.
                if any(row['cardId'] in ('BE_090e1', 'TLC_222e', 'CS3_025e', 'BE_094e', 'JAIL_387e', 'JAIL_387e2', 'JAIL_866e', 'EDR_495e',
                                        'CATA_161e','CATA_213e','CATA_213e2','BE_740e','CFM_753e','BE_856e','DINO_421e')
                       for row in revealed_buffs):
                    for tag in ('45', '47'):
                        if tag in tags:
                            source['tags'][tag] = tags[tag]
                entities = {row['entity']: row for row in cp['entities']}
                for buff in revealed_buffs:
                    entry = entities.get(buff['entity'])
                    if not entry:
                        continue
                    entry.update(cardId=buff['cardId'], hidden=False)
                    entry.pop('imputedCardId', None)
                    entry['tags'].update(buff['tags'])
                    if buff['cardId'] == 'BE_870e':
                        source['tags'].update({key: tags[key] for key in ('313','48','1284')})
                    segment.setdefault('verified_revealed_attachments', []).append(
                        dict(entity=buff['entity'], cardId=buff['cardId'], event=buff['index']))
            if ectoplasm:=revealed_ectoplasm_payload(obs,reveal):
                source['slimeCapturedCards']=ectoplasm
                segment['verified_ectoplasm_payload']=ectoplasm
            trial_parts = revealed_trial_components(obs, reveal, support.cards)
            if trial_parts:
                source['tags'].update(zip(('471','472'), trial_parts))
                segment['verified_trial_components'] = trial_parts
            treant_spell = revealed_treant_spell(obs, actions[start], reveal, events, positions, support.cards)
            if treant_spell:
                ref, spell = treant_spell
                captured = next((row for row in cp['entities'] if row['entity']==ref),None)
                if captured and (captured['hidden'] or captured.get('cardId')==spell):
                    captured.update(cardId=spell, hidden=False)
                    captured.pop('imputedCardId',None)
                    captured['tags']['202']=5
                    source['tags']['2']=ref
                    segment['verified_treant_spell']=dict(entity=ref,cardId=spell)
            if reveal['cardId']=='BE_055t' and reveal.get('tags',{}).get('1078',0)>0:
                source['tags']['1078'] = reveal['tags']['1078']
                segment['verified_weapon_spell'] = reveal['tags']['1078']
            if payment:
                source['tags']['48'] = payment['amount']
                if payment['kind'] == 'health':
                    source['verificationHealthPaymentSource'] = payment['maker']
                segment['verified_hidden_play_payment'] = payment
            elif (any(buff['cardId']=='GBL_003e' and buff['tags'].get('1284') in (118265,126701)
                       for buff in revealed_buffs)
                  and reveal['tags'].get('48')==reveal['tags'].get('466')
                  and reveal['tags'].get('48',-1)>=0):
                source['tags']['48']=reveal['tags']['48']
        if ghuun := recorded_ghuun_budget(actions[start],events,positions):
            source=next((row for row in cp['entities'] if row['entity']==ghuun['entity']),None)
            if source and source['tags'].get('49')==3:
                source['verificationGhuunBudget']=ghuun['budget']
                segment['verified_ghuun_budget']=ghuun
        opener=actions[start]
        if opener.get('cardId')=='ETC_409':
            raw_play=events[bisect_left(positions,opener['event']):bisect_right(positions,opener['root_end'])]
            if amalgam:=recorded_amalgam_bonus(raw_play,opener['source']):
                source=next(row for row in cp['entities'] if row['entity']==opener['source'])
                source['verificationAmalgamCount']=amalgam['count']
                segment['verified_amalgam_bonus']=amalgam
        segment['unverified_hidden_identities'] = len(proof['unresolved_placeholder_entities'])
        # Imported public artifacts carry the recorder's deck size without a
        # legacy batch summary. Only the recorder's physical origins are proved.
        add_initial_membership_evidence(cp, artifact, owner, deck_info)
        aliases = dict(base_aliases)
        for e in cp['entities']:
            for k in ('cardId', 'imputedCardId'):
                cid = e.get(k, '')
                size = e.get('observedJadeSize')
                if size and cid.startswith('JAIL_504tt'):
                    e[k] = f'CFM_712_t{size:02d}'
                elif cid in aliases:
                    e[k] = aliases[cid]
        for fact in cp.get('ruleHistory', {}).get('facts', []):
            if fact.get('cardId') in aliases:
                fact['cardId'] = aliases[fact['cardId']]
        try:
            if vyranoth_layers and not export_policy:
                bound = restore_deck_stat_actors(cp,vyranoth_layers,obs.epoch,lower,upper)
                if bound:
                    segment['verified_deck_stat_actors'] = bound
            if not export_policy and any(
                action.get('cardId') == 'CATA_213' and action['player'] == owner
                and action['action']['kind'] == 'play' for action in actions[start:end]
            ):
                cohort = configure_vyranoth_cohort(
                    cp, owner, recorder_deck_counts(artifact, deck_info, owner), revealed_originals,
                    proof, support.cards, events[bisect_right(positions, lower):bisect_right(positions, upper)],
                    lower, upper)
                if cohort:
                    segment['verified_vyranoth_deck_cohort'] = cohort
            state = bridge.send(dict(command='ai_restore', checkpoint=cp, seed=3702, verificationFixture=True))
        except (OSError, RuntimeError, ValueError) as exc:
            segment.update(status='restore_error', error=str(exc))
            continue
        if state.get('ruleset') != RULESET:
            raise RuntimeError('Unexpected replay executable ruleset')
        restore = state['restore']
        if not restore['ready']:
            segment.update(status='restore_limited', limitations=restore['limitations'])
            excluded_actors = []
            for limitation in restore['limitations']:
                parts = limitation.split(':')
                if len(parts) != 3 or parts[0] != 'definition_missing' or not parts[1].isdigit():
                    break
                eid = int(parts[1])
                row = obs.entities.get(eid, {})
                source = obs.tag(eid, 313)
                if (row.get('cardId') != parts[2] or obs.tag(eid, 1284) != 120951
                        or obs.entities.get(source, {}).get('cardId') != 'TIME_052'):
                    break
                excluded_actors.append(dict(entity=eid, card=parts[2], creator=source))
            if excluded_actors and len(excluded_actors) == len(restore['limitations']):
                segment.update(status='amber_out_of_scope_interval', evidence=excluded_actors)
                continue
            if any(limit.endswith(':JAIL_851e1') for limit in restore['limitations']):
                expiry = expired_opaque_holmes_watch(
                    obs, restore['limitations'], events[:cursor], events[cursor:bisect_right(positions, upper)])
                if expiry:
                    resume = next((i for i in range(start + 1, end)
                                   if actions[i]['pre'] >= expiry['resume_after']), None)
                    if resume is not None:
                        segment.update(status='evidence_limited_restore_interval', evidence=expiry,
                                       end=actions[resume]['pre'], total_actions=resume-start)
                        pending.appendleft((resume,end))
            if segment['status'] == 'restore_limited':
                resume_diagnostic(segment, start + 1, end, later_turn=actions[start]['turn'])
            continue
        mapping = {int(k): v for k,v in restore.get('entityMap', {}).items()}
        for entry in restore.get('restored', ()):
            if ':hero_skin_alias:' in entry or ':hero_power_skin_alias:' in entry:
                eid, _, base = entry.split(':', 2)
                aliases[obs.entities[int(eid)]['cardId']] = base

        def mapped(a):
            return semantic(dict(a, **{key: mapping.get(a.get(key), a.get(key)) for key in ('source', 'target')}))

        for i in range(start, end):
            action = actions[i]
            advance(action['pre'])
            if i > start:
                next_boundary = actions[i+1]['pre'] if i+1 < len(actions) else positions[-1]
                if any(obs.tag(entity,49)==7 for entity in obs.entities):
                    native_secrets = revealed_triggered_secrets(obs,action,next_boundary,events,positions,support.cards)
                    engine_secrets = {secret['entity']:secret['id'] for player in state['players']
                                      for secret in player.get('secrets',())}
                    unmatched_secret = next((s for s in native_secrets
                        if engine_secrets.get(mapping.get(s['entity'],s['entity']))!=aliases.get(s['cardId'],s['cardId'])),None)
                    if unmatched_secret:
                        segment.update(status='opponent_reveal_cut',end=action['pre'],total_actions=i-start,
                                       reveal_evidence=unmatched_secret)
                        pending.appendleft((i,end))
                        break
                portal = initial_broxigar_portal(obs, action,
                    next_boundary, events, positions, redefined)
                if portal and portal['entity'] not in reveals:
                    segment.update(status='opponent_reveal_cut', end=action['pre'], total_actions=i-start)
                    pending.appendleft((i,end))
                    break
                if action.get('cardId') in ('BE_EVENT_100','BE_EVENT_101','EDR_251'):
                    side = action['player']
                    physical_deck = set(state['players'][side-1].get('verificationDeck') or ())
                    native_draws = draws[bisect_right(draw_positions, action['event']):
                                         bisect_right(draw_positions, action['root_end'])]
                    displaced = next((d for d in native_draws if (d.get('mode')=='filtered' or d.get('recipe')=='EDR_251')
                                      and d.get('exact_last_drawn') and d.get('source')==action.get('source')
                                      and d['owner']==side and obs.tag(d['entity'],49)==2
                                      and mapping.get(d['entity'],d['entity']) not in physical_deck),None)
                    if displaced:
                        segment.update(status='opponent_reveal_cut', end=action['pre'], total_actions=i-start,
                                       reveal_evidence=dict(cardId=action['cardId'], filtered_draw=displaced))
                        pending.appendleft((i,end))
                        break
            step = dict(event=action['event'], turn=action['turn'], player=action['player'],
                        segment_index=len(segments)-1,
                        card=action.get('cardId'), action=action['action'])
            steps.append(step)
            diffs, effects = observed_step(obs, state, owner, mapping, aliases, normalize_attachments)
            if diffs or effects:
                step.update(status='before_difference', differences=diffs, attachment_differences=effects)
                segment['status'] = step['status']
                break
            if i in split_plays:
                step.update(status='non_gameplay_verified', complete_play_event=split_plays[i])
                continue
            if cosmetic := cosmetic_hero_action(obs, action, events, positions):
                next_cut = actions[i+1]['pre'] if i+1 < len(actions) else upper
                advance(next_cut)
                diffs,effects = observed_step(obs,state,owner,mapping,aliases,normalize_attachments)
                step.update(status='non_gameplay_verified', after_event=next_cut, cosmetic_events=cosmetic)
                if diffs or effects:
                    step.update(status='after_difference',differences=diffs,attachment_differences=effects)
                    segment['status']=step['status']
                    break
                continue
            wanted = action['action']
            detective_side = recorded_detective_side(action, events, positions)
            if detective_side is not None:
                wanted = dict(wanted, branch=detective_side)
                step['action'] = wanted
            old_god_ability = None
            old_god_target = None
            god_id=action.get('cardId')
            if god_id in OLD_GOD_ABILITIES and action.get('source_zone')==1 and wanted.get('branch') in (0,1,2,3):
                native_branch=wanted['branch']
                body=action['source']
                power_packets=events[bisect_right(positions,action['event']):bisect_right(positions,action['root_end'])]
                used_tag=(3140,3141,3142,4790)[native_branch]
                if any((row['op']=='tag_change' and row['entity']==body and row['tag']==used_tag and row['value']>0)
                       or (god_id=='BE_784' and row['op']=='block_start' and row['source']==body and row['blockType']==5
                           and row.get('effectIndex')==native_branch) for row in power_packets):
                    old_god_ability=OLD_GOD_ABILITIES[god_id][native_branch]
                    if old_god_ability in OLD_GOD_TARGETED:
                        old_god_target=mapping.get(wanted.get('target'),wanted.get('target'))
                    wanted=dict(wanted,kind='activate',target=None,placement=None,branch=None)
                    step['action']=wanted
            # Recorded sub-option values are zero-based. Map by the live branch
            # ordering only when a native within-card branch ID can be resolved.
            canonical = [replay_action(a) for a in state['actions']]
            engine_keys = [semantic(a) for a in canonical]
            options = opt.get(i)
            if options and action['player'] == owner:
                candidates, limitations = native_candidate_set(obs, options['control'])
                if limitations or any(isinstance(a.get('branch'), str) for a in canonical):
                    step['candidate_status'] = 'source_limited'
                    step['candidate_limitations'] = limitations or ['branch_encoding']
                else:
                    native = {mapped(a) for a in candidates}
                    other = set(engine_keys)
                    step['candidate_status'] = 'equal' if native == other else 'difference'
                    if native != other:
                        step.update(native_only=sorted(native-other, key=repr), engine_only=sorted(other-native, key=repr))
            else:
                step['candidate_status'] = 'no_native_options'
            hits = [j for j,a in enumerate(engine_keys) if a == mapped(wanted)]
            witnessed_branch = witnessed_power_of_the_wild(action, events, positions)
            if witnessed_branch:
                candidates_by_id = [j for j, option in enumerate(state['actions'])
                                    if option.get('choose') == witnessed_branch
                                    and option.get('source') == mapping.get(wanted['source'])]
                if len(candidates_by_id) == 1:
                    hits = candidates_by_id
                    step['verified_native_choose_id'] = witnessed_branch
            reveal = root_reveal(obs,action,events,positions,owner)
            if not reveal and action['player']==owner and obs.entities.get(action.get('source'),{}).get('hidden'):
                own_reveal = attachment_reveal(obs,action,events,positions)
                if own_reveal and (own_payment := hidden_payment(obs,action,own_reveal,events,positions)):
                    if own_payment['kind']=='health':
                        reveal = own_reveal
            if not reveal:
                reveal=attachment_reveal(obs,action,events,positions)
            if i>start and (location_recipe:=elise_location_recipe(obs,action,support.cards)):
                location_id=mapping.get(wanted['source'])
                field=state['players'][action['player']-1]['field']
                location=next((card for card in field if card and card['entity']==location_id),None)
                if location and location.get('verificationEliseLocationRecipe')!=location_recipe:
                    steps.pop()
                    segment.update(status='opponent_reveal_cut',end=action['pre'],total_actions=i-start,
                                   reveal_evidence=dict(cardId=action['cardId'],components=location_recipe))
                    pending.appendleft((i,end))
                    break
            if reveal and i>start:
                payment = hidden_payment(obs,action,reveal,events,positions)
                revealed_buffs = hidden_hand_attachments(obs, action, reveal, events, positions)
                parts = revealed_assemble_parts(obs, action, reveal, events, positions)
                hand=state['players'][action['player']-1]['hand']
                engine_source=next((c for c in hand if c['entity']==mapping.get(wanted['source'])),None)
                held_copy_diff = (reveal['cardId'] == 'JAIL_432' and reveal['tags'].get('386') == 1
                                  and not (engine_source and engine_source.get('verificationHeldOpponentCopy')))
                ghuun_budget=(reveal.get('tags',{}).get('2',0) if reveal['cardId']=='BE_287' else 0)
                unexplained_budget=ghuun_budget>=6 and (not engine_source
                    or engine_source.get('verificationGhuunBudget')!=ghuun_budget)
                soul_tier=(reveal.get('tags',{}).get('2',0) if reveal['cardId']=='JAIL_732' else 0)
                unexplained_tier=1<=soul_tier<=10 and (not engine_source
                    or engine_source.get('verificationVoidSoulTier')!=soul_tier)
                brood_remaining=reveal.get('tags',{}).get('2',-1) if reveal['cardId']=='CATA_132' else -1
                brood_diff=0<=brood_remaining<=8 and (not engine_source
                    or engine_source.get('verificationBroodwatcherRemaining')!=brood_remaining)
                felwood_remaining=(reveal.get('tags',{}).get('2',-1) if reveal['cardId']=='CATA_131' else -1)
                felwood_diff=0<=felwood_remaining<=4 and (not engine_source
                    or engine_source.get('verificationFelwoodRemaining')!=felwood_remaining)
                torch_damage=reveal.get('tags',{}).get('2',0) if reveal['cardId']=='CATA_585' else 0
                torch_diff=torch_damage>0 and (not engine_source
                    or engine_source.get('verificationTorchDamage')!=torch_damage)
                rafaam_damage=reveal.get('tags',{}).get('2',0) if reveal['cardId']=='CATA_498' else 0
                rafaam_damage_diff=rafaam_damage>0 and (not engine_source
                    or engine_source.get('verificationRafaamLastStandDamage')!=rafaam_damage)
                bulb_tier=reveal.get('tags',{}).get('2',0) if reveal['cardId']=='MEND_100t' else 0
                bulb_tier_diff=bulb_tier>0 and (not engine_source
                    or engine_source.get('verificationBulbTier')!=bulb_tier)
                payload_damage = revealed_blackwing_breath(obs, reveal)
                grove_draw = revealed_grove_draw(action, reveal)
                grove_diff = grove_draw is not None and (not engine_source
                    or engine_source.get('verificationGroveDraw') != grove_draw)
                overseer_charge = revealed_overseer_charge(obs, action, reveal, events, positions, support.cards)
                breath_diff = payload_damage is not None and (not engine_source
                    or engine_source.get('verificationBlackwingBreathDamage') != payload_damage)
                if revealed_buffs and engine_source:
                    recorded_buffs=Counter(x['cardId'] for x in revealed_buffs)
                    current_buffs=Counter(x['id'] for x in engine_source['effects'] or ())
                    if all(current_buffs[cid]>=count for cid,count in recorded_buffs.items()):
                        revealed_buffs=[]
                native_id=aliases.get(reveal['cardId'],reveal['cardId'])
                weapon_payload=reveal['cardId']=='BE_055t' and reveal.get('tags',{}).get('1078',0)>0
                ectoplasm=revealed_ectoplasm_payload(obs,reveal)
                ectoplasm_diff=ectoplasm and (not engine_source or not any(
                    effect['id']=='CAP_805e' and effect.get('verificationSlime') for effect in engine_source.get('effects') or ()))
                trial_parts=revealed_trial_components(obs,reveal,support.cards)
                trial_diff=trial_parts and (not engine_source or engine_source.get('verificationTrialComponents')!=trial_parts)
                treant_spell=revealed_treant_spell(obs,action,reveal,events,positions,support.cards)
                treant_diff=treant_spell and (not engine_source or engine_source.get('verificationTreantSpell')!=treant_spell[1])
                payment_mismatch=(payment and engine_source and engine_source.get('verificationQuotedKind')
                    and (engine_source['verificationQuotedKind'],engine_source['verificationQuotedAmount'])
                    != (payment['kind'],payment['amount']))
                if parts and engine_source:
                    recipe = engine_source.get('assembleRecipe') or ()
                    if len(recipe)==3 and all(recipe[1 if key=='4572' else 2]==value for key,value in parts.items()):
                        parts = {}
                creator=obs.tag(wanted['source'],385)
                unbound_generated_source=(engine_source is None and creator>0
                    and reveal['tags'].get('313')==creator
                    and obs.entities.get(creator,{}).get('cardId')=='JAIL_987')
                generated_allocator_collision=(engine_source is None and len(hits)==1 and creator>0
                    and reveal['tags'].get('313')==creator
                    and state['actions'][hits[0]].get('card') not in (None,native_id))
                if (parts or revealed_buffs or unexplained_budget or unexplained_tier or weapon_payload or ectoplasm_diff or treant_diff or trial_diff or brood_diff or felwood_diff or torch_diff or rafaam_damage_diff or bulb_tier_diff
                        or grove_diff or overseer_charge or breath_diff or payment_mismatch or unbound_generated_source or generated_allocator_collision or held_copy_diff
                        or engine_source and engine_source['id']!=native_id):
                    steps.pop()
                    segment.update(status='opponent_reveal_cut',end=action['pre'],total_actions=i-start,
                                   reveal_evidence=dict(cardId=reveal['cardId'],evidence_event=reveal['index'],
                                                        payment=payment))
                    pending.appendleft((i,end))
                    break
            hidden_reveal = None
            if not hits and wanted['kind'] in ('play','trade'):
                source = wanted.get('source')
                if reveal:
                    hidden_reveal = dict(cardId=reveal['cardId'], evidence_event=reveal['index'])
                observed_source=obs.entities.get(source,{})
                known=observed_source.get('cardId') if not observed_source.get('hidden') else None
                if reveal or known and known==action.get('cardId'):
                    # Independent allocators can put a known generated card in
                    # the same native hand slot without a previous public bind.
                    pos = obs.tag(source,263)
                    hand = state['players'][action['player']-1]['hand']
                    if 0<pos<=len(hand) and hand[pos-1]['id']==aliases.get(action['cardId'],action['cardId']):
                        actual_id = hand[pos-1]['entity']
                        if actual_id not in mapping.values() or mapping.get(source)==actual_id:
                            matches = [j for j,a in enumerate(engine_keys)
                                       if a==mapped(dict(wanted,source=source)) or a==semantic(
                                           dict(wanted,source=actual_id,target=mapping.get(wanted.get('target'),wanted.get('target'))))]
                            if len(matches)==1:
                                mapping[source]=actual_id
                                hits=matches
                                step['source_binding']='recorded_hand_identity_and_position'
            native_battlecry_target = None
            inline_battlecry = action.get('cardId') in INLINE_BATTLECRY_SELECTORS and wanted['kind'] == 'play'
            prison_target = wanted.get('target')
            inline_prison = (action.get('cardId') == 'JAIL_887' and wanted['kind'] == 'activate'
                             and prison_target in mapping and obs.tag(prison_target, 49) == 3
                             and obs.tag(prison_target, 50) == action['player'])
            if not hits and (inline_battlecry or inline_prison) and wanted.get('target'):
                # Native records the selected target on the root action.
                # SoloStone asks for the same target in the next interaction.
                hits = [j for j,a in enumerate(engine_keys) if a == mapped(dict(wanted,target=None))]
                if len(hits)==1:
                    native_battlecry_target = mapping.get(wanted['target'],wanted['target'])
            if len(hits)!=1 and hidden_reveal is not None and i>start:
                # The newly revealed opponent card is evidence for this and
                # subsequent actions. Start a fresh verification segment here.
                # The earlier segment cannot certify this hidden identity.
                steps.pop()
                segment.update(status='opponent_reveal_cut',end=action['pre'],
                               total_actions=i-start,reveal_evidence=hidden_reveal)
                pending.appendleft((i,end))
                break
            if len(hits)!=1 and i>start and wanted['kind']=='prepare' and hidden_prepare_payment(
                    obs, action, events, positions, reveals, owner):
                steps.pop()
                segment.update(status='verified_prepare_cut',end=action['pre'],total_actions=i-start)
                pending.appendleft((i,end))
                break
            if i>start and (ghuun:=recorded_ghuun_budget(action,events,positions)):
                hand=state['players'][action['player']-1]['hand']
                source=next((c for c in hand if c['entity']==mapping.get(ghuun['entity'])),None)
                if not source or source.get('verificationGhuunBudget')!=ghuun['budget']:
                    steps.pop()
                    segment.update(status='opponent_reveal_cut',end=action['pre'],total_actions=i-start,
                                   reveal_evidence=ghuun)
                    pending.appendleft((i,end))
                    break
            if i>start and action.get('cardId')=='ETC_409':
                raw_play=events[bisect_left(positions,action['event']):bisect_right(positions,action['root_end'])]
                if amalgam:=recorded_amalgam_bonus(raw_play,action['source']):
                    steps.pop()
                    segment.update(status='opponent_reveal_cut',end=action['pre'],total_actions=i-start,
                                   reveal_evidence=amalgam)
                    pending.appendleft((i,end))
                    break
            if i>start and (secret_quote:=concealed_secret_payment(
                    obs,action,events,positions,owner,reveals,support.cards)):
                source_hand=state['players'][action['player']-1]['hand']
                source=next((c for c in source_hand if c['entity']==mapping.get(wanted['source'])),None)
                if (len(hits)!=1 or not source or source['id']!=secret_quote['cardId']
                        or (source.get('verificationQuotedKind'),source.get('verificationQuotedAmount'))
                           != ('mana',secret_quote['paid'])):
                    steps.pop()
                    segment.update(status='opponent_reveal_cut',end=action['pre'],total_actions=i-start,
                                   reveal_evidence=secret_quote)
                    pending.appendleft((i,end))
                    break
            if len(hits) != 1:
                if missing_secret := opaque_secret_play(action, obs, reveals, events, positions):
                    step.update(status='evidence_limited_cut',evidence=missing_secret)
                    next_cut=actions[i+1]['pre'] if i+1<len(actions) else upper
                    segment.update(status='evidence_limited_cut',end=next_cut,total_actions=i-start+1)
                    if i+1<end:
                        pending.appendleft((i+1,end))
                    break
                step['available_same_source'] = [a for a in canonical if a.get('source')==mapping.get(wanted.get('source'),wanted.get('source'))]
                if wanted['kind'] in ('play','trade'):
                    source=wanted.get('source')
                    hand=state['players'][action['player']-1]['hand']
                    slot=obs.tag(source,263)
                    card_at_slot=hand[slot-1] if 0<slot<=len(hand) else {}
                    step['unmatched_source_evidence']=dict(
                        slot=slot,mapped_entity=mapping.get(source),observed_cost=obs.tag(source,48,None),
                        engine_at_slot={key:card_at_slot.get(key) for key in ('id','entity','cost')},
                        remaining_mana=state['players'][action['player']-1]['mana'])
                step['status'] = segment['status'] = 'action_unmatched'
                break
            native_before = obs.view()
            before_native_board = {card['entity'] for side in native_before['players'] for card in side['field']}
            before_engine_board = {card['entity'] for side in state['players'] for card in side['field'] if card}
            previous_native_entities = set(obs.entities)
            ursol_hand = {entity for entity, row in obs.entities.items()
                          if row['tags'].get('49') == 3 and row['tags'].get('50') == action['player']} \
                if action.get('cardId') == 'EDR_259' and action['player'] != owner else ()
            engine_before=state
            if action.get('unconfirmed_rewind_replay'):
                step['policy_exclusion'] = 'rewind_replay_without_separate_client_input'
            retrospective = segment.get('retrospective_assembled_root')
            if retrospective and retrospective['event'] == action['event']:
                step['policy_exclusion'] = 'assembled_recipe_public_only_during_root'
            if (export_policy and action['player'] == owner and step.get('candidate_status') != 'difference'
                    and 'policy_exclusion' not in step):
                inverse = {runtime: native for native, runtime in mapping.items()}
                actions_for_policy = []
                for can in map(canonical_engine_action, state['actions']):
                    policy_action = dict(can)
                    for key in ('source', 'target'):
                        if can.get(key):
                            policy_action[key] = inverse.get(can[key])
                    if any(can.get(key) and policy_action[key] is None for key in ('source', 'target')):
                        break
                    actions_for_policy.append(policy_action)
                if len(actions_for_policy) == len(state['actions']) and not state.get('choice'):
                    inp, missing, _ = project(native_before, obs.players[owner], actions_for_policy)
                    if not missing and len(actions_for_policy) > 1:
                        step['policy_decision'] = dict(input=inp, action_index=hits[0], epoch=obs.epoch,
                                                       cutoff=action['pre'])
            next_cut = actions[i+1]['pre'] if i+1 < len(actions) else upper
            packets = events[bisect_right(positions,action['pre']):bisect_right(positions,next_cut)]
            curator_draws = recorded_curator_draw_targets(action,packets,draws,obs,mapping,engine_before)
            backlog_target = recorded_overdraw_backlog_target(action,packets,obs,mapping)
            dream_delivery = recorded_shaladrassil_delivery(
                action, packets, obs, owner, native_before['players'][owner-1]['handCount'])
            stadium_picks = recorded_stadium_weapons(action, packets, obs, mapping, support.cards, aliases)
            aura_installs = recorded_aura_installs(action, packets, obs, mapping)
            tricksy_choices = witnessed_tricksy_secrets(action, packets, events, positions, reveals, support.cards)
            probe_target = (old_god_target if old_god_ability == 'BE_017t4' else
                            native_battlecry_target if action.get('cardId') in ('BE_781t12', 'MEND_046t', 'CATA_721') else None)
            probe_sources=set()
            talanji_hosts = ()
            voyager_hosts = ()
            if i not in barriers and (native_battlecry_target is None or probe_target is not None) and (old_god_ability is None
                    or probe_target is not None
                    or old_god_ability not in OLD_GOD_TARGETED and old_god_ability!='BE_017t3'):
                if action.get('cardId') in random_cards or action.get('cardId') in (
                        'JAIL_735','JAIL_732','JAIL_987','BE_208','DINO_411','BE_220','JAIL_866','JAIL_516','EDR_259','CAP_802'):
                    probe_sources.add(action['cardId'])
                if (action.get('cardId') and action.get('source') and any(
                        row['op'] in ('show_entity','full_entity') and row.get('entity') == action['source']
                        and 122641 in (row['tags'].get('4572'), row['tags'].get('4573')) for row in packets)):
                    probe_sources.add(action['cardId'])
                if aura_installs:
                    probe_sources.add('TIME_009')
                if curator_draws:
                    probe_sources.add('CORE_KAR_061')
                if backlog_target:
                    probe_sources.add('JAIL_509e')
                if dream_delivery:
                    probe_sources.add('EDR_846')
                if tricksy_choices:
                    probe_sources.add('JAIL_321')
                talanji_hosts = recorded_talanji_deathrattles(packets, obs, support.cards)
                voyager_hosts = {r['source'] for r in packets if r['op']=='block_start'
                                 and r['blockType']==5 and r['triggerKeyword']==32
                                 and obs.entities.get(r['source'],{}).get('cardId')=='TIME_055'}
                if talanji_hosts:
                    probe_sources.add('CATA_471e')
                resolution_cards = {}
                for packet in packets:
                    if packet['op'] in ('full_entity','show_entity','change_entity') and packet.get('cardId'):
                        resolution_cards[packet['entity']] = packet['cardId']
                        if packet.get('tags',{}).get('1284')==122879:
                            probe_sources.add('CATA_471e')
                    elif packet['op']=='block_start':
                        cid=resolution_cards.get(packet['source']) or obs.entities.get(packet['source'],{}).get('cardId')
                        if cid in random_cards:
                            probe_sources.add(cid)
            rewind_keep = ('TIME_000ta' if support.cards.get(action.get('cardId'), {}).get('tags', {}).get('REWIND') == 1
                           and i not in barriers and i + 1 < len(actions)
                           and action['event'] < action.get('root_end', 0) <= next_cut
                           and not any(row['op'] in ('reset_game', 'entity_choices', 'entities_chosen')
                                       for row in packets) else None)
            if rewind_keep:
                actor = action['source']
                marked = any(row['op']=='show_entity' and row.get('cardId')=='END_036e'
                             and row['tags'].get('40')==actor and row['tags'].get('1284')==121202
                             and row['tags'].get('50')==action['player']
                             and obs.entities.get(row['tags'].get('313'),{}).get('cardId')=='END_036'
                             for row in packets)
                marked = marked or any(
                    row['cardId']=='END_036e' and not row['hidden'] and row['tags'].get('49')==1
                    and row['tags'].get('40')==actor and row['tags'].get('1284')==121202
                    and row['tags'].get('50')==action['player']
                    and obs.entities.get(row['tags'].get('313'),{}).get('cardId')=='END_036'
                    and obs.tag(row['tags']['313'],49)==1
                    for row in obs.entities.values())
                effects = [row for row in packets if row['op']=='block_start' and row['blockType']==3
                           and row['source']==actor and action['event']<row['index']<action['root_end']]
                if marked and len(effects)==2:
                    rewind_keep = 'TIME_000tb'
            mapping_before=dict(mapping) if probe_sources else None
            opaque_staged = {eid for eid, row in obs.entities.items()
                             if row['hidden'] and not row.get('cardId') and row['tags'].get('49') == 6
                             and row['tags'].keys() <= {'49','50','53'}} if action.get('cardId') == 'TIME_033' else ()
            previous_engine_visible = {c['entity'] for side in state['players']
                                       for c in [*side['hand'], *side['field']] if c}
            try:
                readiness=recorded_ready_play(action,packets,draws,mapping,obs,state,beatrix_copies,beatrix_changes)
                fins_opening=recorded_fins_opening(action,packets,aliases)
                opaque_fins = None if fins_opening else opaque_fins_opening(action,packets,events,positions,obs)
                if opaque_fins:
                    fins_opening = [None] * len(opaque_fins['copies'])
                state = bridge.send(dict(command='act', revision=state['revision'], index=hits[0],
                                         verificationFinsOpening=fins_opening or None,
                                         verificationProbe=bool(probe_sources),
                                         verificationFixedChoice=old_god_ability or rewind_keep,
                                         verificationFixedTarget=probe_target,
                                         verificationReadySource=readiness[0] if readiness else None))
                choice = state.get('choice') or {}
                if (rewind_keep and choice.get('kind') == 'rewind'
                        and choice.get('verificationSource') == canonical[hits[0]]['source']):
                    keep = {row['entity'] for row in choice['cards'] if row['id'] == rewind_keep}
                    options = [j for j, row in enumerate(state['actions']) if row.get('option') in keep]
                    if len(options) == 1:
                        # The next recorded action continues after the full play
                        # block with no timeline reset or competing choice packet.
                        state = bridge.send(dict(command='act', revision=state['revision'], index=options[0],
                                                 verificationConfirmObservedKeep=partial_timeline))
                        step['recorded_rewind_continuation'] = actions[i+1]['event']
                        step['recorded_rewind_choice'] = rewind_keep
                if readiness:
                    step['verified_ready_evidence_event']=readiness[1]
                if fins_opening and not opaque_fins:
                    step['verified_fins_opening']=fins_opening
                if old_god_ability:
                    choice=state.get('choice') or {}
                    options=[c['entity'] for c in choice.get('cards',()) if c['id']==old_god_ability]
                    matches=[j for j,a in enumerate(state['actions']) if a.get('option') in options]
                    if len(matches)!=1:
                        raise ValueError('recorded_old_god_ability_unavailable')
                    state=bridge.send(dict(command='act',revision=state['revision'],index=matches[0]))
                    step['recorded_old_god_ability']=old_god_ability
                recorded_target = old_god_target if old_god_ability in OLD_GOD_TARGETED else native_battlecry_target
                if recorded_target is not None and i not in barriers:
                    choice = state.get('choice') or {}
                    agent = None
                    if native_battlecry_target is not None and choice.get('verificationSource') != mapping.get(wanted['source'], wanted['source']):
                        raise ValueError('recorded_battlecry_source_mismatch')
                    if (action.get('cardId') == 'CATA_200' and action['player'] != owner
                            and obs.entities.get(wanted['target'], {}).get('hidden')
                            and wanted['target'] not in mapping):
                        agent = recorded_agent_hand_target(action, packets, obs, native_before,
                            engine_before, state, mapping, aliases, owner, choice['verificationSource'])
                        if not agent:
                            raise ValueError('recorded_battlecry_target_missing')
                        recorded_target = agent['runtime_target']
                    if not any(c['entity']==recorded_target for c in choice.get('cards', ())):
                        raise ValueError('recorded_battlecry_target_missing')
                    matching = [j for j,a in enumerate(state['actions']) if a.get('option')==recorded_target]
                    if len(matching)!=1:
                        raise ValueError('recorded_battlecry_target_ambiguous')
                    state = bridge.send(dict(command='act',revision=state['revision'],index=matching[0]))
                    step['recorded_rule_target'] = recorded_target
                    if agent:
                        mapping[agent['native_target']] = agent['runtime_target']
                        step['recorded_agent_hand_target'] = agent
            except (OSError, RuntimeError, ValueError) as exc:
                if str(exc) == 'Recorded map candidates are hidden at the choice boundary':
                    status = 'choice_cut' if i in barriers else 'evidence_limited_cut'
                    evidence = dict(kind='map_deck_candidate_binding_missing')
                    observed = next((row for row in packets if row['op'] == 'entity_choices'
                                     and action['event'] < row['index'] < next_cut
                                     and row['control']['playerId'] == action['player']
                                     and obs.entities.get(row['control'].get('source'), {}).get('cardId')
                                     in ('TLC_515e', 'TLC_464e', 'TLC_435e', 'TLC_900e')), None)
                    if observed:
                        evidence.update(kind='map_options_hidden_at_choice_boundary',
                                        watcher=observed['control']['source'],
                                        offer_event=observed['index'],
                                        pre_checkpoint=action['pre'], post_checkpoint=next_cut)
                    elif i not in barriers:
                        step.update(status='execution_error', error=str(exc))
                        segment['status'] = 'execution_error'
                        break
                    step.update(status=status, evidence=evidence)
                    segment.update(status=status,end=next_cut,total_actions=i-start+1)
                    if i not in barriers and i+1<end:
                        pending.appendleft((i+1,end))
                    break
                step.update(status='execution_error', error=str(exc))
                segment['status'] = step['status']
                break
            if i in barriers:
                step.update(status='choice_cut', engine_waiting=bool(state.get('choice')))
                if not state.get('choice'):
                    terminal_receipt = terminal_dark_gift_receipt(action, packets, obs, state, barriers[i])
                    if terminal_receipt:
                        step['evidence'] = terminal_receipt
                        segment.update(status='choice_cut', end=next_cut, total_actions=i-start+1)
                        break
                    if (i in elise_evidence or i in spawn_evidence or i in informant_evidence) and i > start:
                        # Retry using this battlecry's demonstrated qualification, without replaying its choice.
                        steps.pop()
                        kind = ('elise_evidence_cut' if i in elise_evidence else
                                'spawn_evidence_cut' if i in spawn_evidence else 'informant_evidence_cut')
                        segment.update(status=kind, end=action['pre'], total_actions=i-start)
                        pending.appendleft((i,end))
                        break
                    step['status'] = segment['status'] = 'choice_not_reached'
                if any(item['assemble'] for item in barriers[i]):
                    step['pool_status'] = '37.0.2_assemble_pool_unknown'
                break
            reset_between = any(e['op'] == 'reset_game' for e in packets)
            unexpected_choice = bool(state.get('choice'))
            if reset_between or (unexpected_choice and not stadium_picks):
                limited = (opaque_dark_gift_choice(action,packets,state['choice'],mapping,next_cut)
                           if unexpected_choice and not reset_between else None)
                if unexpected_choice and not reset_between and not limited and action.get('cardId') == 'EDR_856':
                    advance(next_cut)
                    limited = opaque_deck_choice(action, packets, obs, state, mapping,
                        proof['unresolved_placeholder_entities'], owner, aliases, next_cut)
                if unexpected_choice and not reset_between and not limited and i + 1 == len(actions) \
                        and action.get('cardId') == 'TIME_000' and action['player'] != owner:
                    controller = obs.players[action['player']]
                    retired = next((row['index'] for row in packets if row['op'] == 'tag_change'
                                    and row['entity'] == action['source'] and row['tag'] == 49 and row['value'] == 4), None)
                    conceded = next((row['index'] for row in packets if row['op'] == 'tag_change'
                                     and row['entity'] == controller and row['tag'] == 17 and row['value'] == 8), None)
                    if retired and conceded and retired < conceded and not any(
                            row['op'] == 'entities_chosen' and row['control']['playerId'] == action['player'] for row in packets):
                        limited = dict(kind='terminal_hidden_rewind_reply', card='TIME_000', conceded=conceded)
                if limited:
                    step.update(status='evidence_limited_cut', evidence=limited)
                    segment.update(status='evidence_limited_cut',end=next_cut,total_actions=i-start+1)
                    if i+1<end:
                        pending.appendleft((i+1,end))
                else:
                    step['status'] = segment['status'] = 'unrecorded_boundary'
                break
            terminal_hero = terminal_probe_hero = None
            terminal = terminal_removed_hero_boundary(packets, obs, state)
            if terminal is None and action.get('cardId') == 'BE_287':
                terminal = terminal_ghuun_boundary(packets, obs, state)
            native_terminal = terminal
            if native_terminal is None and probe_sources:
                losers={row['entity'] for row in packets if row['op']=='tag_change'
                        and row['tag']==17 and row['value']==5}
                if len(losers)==1 and losers<=set(obs.players.values()):
                    native_final=dict(over=True,players=[{'result':'LOST' if obs.players[i] in losers else 'WON'}
                                                         for i in (1,2)])
                    native_terminal=terminal_removed_hero_boundary(packets,obs,native_final)
            if native_terminal is not None and obs.index < native_terminal['lethal']:
                advance(native_terminal.get('frame',native_terminal['lethal']))
                terminal_probe_hero = obs.card(native_terminal['hero'])
                terminal_probe_hero['verifiedActiveHeroActors'] = [
                    dict(row, tags=dict(row['tags'])) for row in obs.entities.values()
                    if row['cardId'] in ('TLC_835e', 'BE_250e', 'END_006e', 'GAME_004')
                    and row['tags'].get('40') == native_terminal['hero'] and row['tags'].get('49') == 1
                    and not row['hidden']
                ]
                if terminal:
                    terminal_hero = terminal_probe_hero
                    step['terminal_health_at_loss'] = terminal | {
                        'max_health': terminal_hero['maxHealth'], 'health': terminal_hero['health']}
            advance(next_cut)
            diffs, effects = observed_step(obs, state, owner, mapping, aliases, normalize_attachments, terminal_hero)
            if opaque_fins:
                hand = state['players'][opaque_fins['owner']-1]['hand']
                if (not diffs and not effects and len(hand) == len(opaque_fins['copies'])
                        and all(c.get('verificationFinsCopy') and not c.get('id') for c in hand)):
                    opaque_fins_until = opaque_fins['release_event']
                    step.pop('policy_decision', None)
                    step.update(status='evidence_limited_cut', after_event=next_cut, evidence=opaque_fins)
                    segment.update(status='evidence_limited_cut', end=next_cut, total_actions=i-start+1)
                    if i+1<end:
                        pending.appendleft((i+1,end))
                    break
            if terminal_display := terminal_hand_display(diffs, terminal, packets, obs):
                diffs.clear()
                step['terminal_display_cleanup'] = terminal_display
            if i + 1 == len(actions) and (concede := concede_before_turn_draw(action, packets, obs, state, diffs, effects)):
                step.update(status='non_gameplay_verified', after_event=next_cut, evidence=concede)
                segment.update(status='checked', end=next_cut, total_actions=i-start+1)
                break
            tricksy_creator = mapping.get(action.get('source'))
            diffs.extend(compare_tricksy_secrets(state,action['player'],tricksy_creator,tricksy_choices))
            born_potions={eid:recipe for eid,recipe in potion_evidence.get(obs.epoch,{}).items()
                          if action['pre']<recipe['creation']<=next_cut
                          and (not recipe.get('visible_at_creation') or recipe['reveal']<=next_cut)}
            diffs.extend(potion_comparison(obs,state,born_potions))
            if unexpected_choice:
                diffs.append(['choice_pending', False, True])
            step.update(after_event=next_cut, status='after_difference' if diffs or effects else 'observed_state_equal')
            action_draws=[row for row in draws if action['pre']<row['event']<=next_cut
                          and row['mode']!='top_removal']
            mana_receipts = [row['index'] for row in packets if row['index'] in coin_recovered]
            if mana_receipts:
                step['verified_coin_temp_mana_events'] = mana_receipts
            if vyranoth_layers and (vyranoth := recorded_vyranoth_draw(
                    action, action_draws, obs, native_before, engine_before, state, mapping,
                    diffs, effects, vyranoth_layers)):
                # Both replays drew the same physical minion. A missing mandatory
                # enchant on that minion is observable even if its magnitude was rolled.
                step.update(verified_missing_deck_layers=vyranoth, differences=diffs, attachment_differences=effects)
                segment.update(status=step['status'], end=next_cut, total_actions=i-start+1)
                break
            if opaque_draw := opaque_springs_draw(action,action_draws,obs,engine_before,state,diffs,effects,reveals):
                step.update(status='random_cut',random_evidence=opaque_draw)
                segment.update(status='random_cut',end=next_cut,total_actions=i-start+1)
                if i+1<end:
                    pending.appendleft((i+1,end))
                break
            anonymous_scarlet = opaque_scarlet_reward(packets,obs,owner,diffs,effects)
            ursol_capture = witnessed_ursol_capture(action,packets,obs,owner,ursol_hand,diffs,effects,support.cards)
            missing_draw = (opaque_shatter_draw(action,packets,action_draws,obs,diffs,effects,reveals)
                            or opaque_bola_draw(action,action_draws,obs,engine_before,state,diffs,effects,reveals)
                            or opaque_icebelt_draw(action,packets,action_draws,obs,engine_before,state,diffs,effects,
                                                   reveals,support.cards,mapping,aliases)
                            or unavailable_filtered_deck_evidence(action,packets,action_draws,obs,diffs,effects,reveals)
                            or opaque_annihilation_bottom(action,packets,obs,engine_before,state,diffs,effects,mapping))
            if missing_draw:
                step.update(status='evidence_limited_cut',evidence=missing_draw)
                segment.update(status='evidence_limited_cut',end=next_cut,total_actions=i-start+1)
                if i+1<end:
                    pending.appendleft((i+1,end))
                break
            amitut=amitut_copies.get(action['event'])
            if amitut and not effects and len(diffs)==1 and diffs[0][0]==f"{amitut['owner']}.deck":
                _, native, actual=diffs[0]
                side=amitut['owner']
                previous_deck=engine_before['players'][side-1]['deck']
                copies=[copy['entity'] for batch in amitut['batches'] for copy in batch['copies']]
                if (native_before['players'][side-1]['deck']==previous_deck
                        and native-previous_deck==len(copies) and previous_deck<=actual<native
                        and all(obs.tag(entity,49)==2 and obs.tag(entity,50)==side for entity in copies)):
                    step.update(status='evidence_limited_cut',evidence=amitut | dict(
                        kind='physical_amitut_copy_batches',native_deck=native,simulated_deck=actual,
                        original_deck_count=previous_deck,missing='unobserved source spell membership'))
                    segment.update(status='evidence_limited_cut',end=next_cut,total_actions=i-start+1)
                    if i+1<end:
                        pending.appendleft((i+1,end))
                    break
            random_draws_increased=(state.get('verificationDrawCount') is not None
                and engine_before.get('verificationDrawCount') is not None
                and state['verificationDrawCount']>engine_before['verificationDrawCount'])
            if random_draws_increased:
                result=[]
                if not diffs and not effects and i+1<end:
                    result=recorded_shuffle_cut(packets,[d for d in segment_draws if d['event']>next_cut],
                                                engine_before,state)
                if diffs:
                    result=random_filtered_draw(action_draws,obs,engine_before,state,diffs,effects,support.cards)
                    if not result:
                        result=random_damage_difference(action,packets,obs,diffs,effects)
                elif not effects and action.get('cardId')=='JAIL_719':
                    queue=next((e['retainedEntities'] for e in obs.entities.values()
                                if e['cardId']=='JAIL_719e2' and e['tags'].get('313')==action['source']
                                and e['tags'].get('49')==1 and e.get('retainedEntities')),None)
                    if queue:
                        result=[dict(source='JAIL_719',kind='random_void_survivor',retained=len(queue))]
                if result:
                    step.update(status='random_cut',random_evidence=result)
                    segment.update(status='random_cut',end=next_cut,total_actions=i-start+1)
                    if i+1<end:
                        pending.appendleft((i+1,end))
                    break
            if diffs or effects:
                slots = random_dreadseed_slots(diffs, effects)
                if slots:
                    native = {str(side['playerId']): side['field'] for side in obs.view()['players']}
                    actual = {str(i): [c for c in side['field'] if c]
                              for i, side in enumerate(state['players'], 1)}
                    new_summons = []
                    for slot in sorted(slots):
                        side, _, offset = slot.split('.')
                        left, right = native[side][int(offset)], actual[side][int(offset)]
                        if left['entity'] not in before_native_board and right['entity'] not in before_engine_board:
                            new_summons.append(dict(slot=slot, replay=left['id'], engine=right['id']))
                    if len(new_summons) == len(slots):
                        step.update(status='random_cut', random_evidence=new_summons)
                        segment['status'] = 'random_cut'
                        segment['end'] = next_cut
                        segment['total_actions'] = i - start + 1
                        if i + 1 < end:
                            pending.appendleft((i + 1, end))
                        break
                born = {packet['entity'] for packet in
                        events[bisect_right(positions, action['pre']):bisect_right(positions,next_cut)]
                        if packet['op']=='full_entity'}
                generated = random_generated_replacements(
                    obs, state, diffs, effects, mapping, born, previous_native_entities, previous_engine_visible)
                if generated and not random_draws_increased and any(
                    row['source'] in ('CORE_REV_308','END_005','END_020','FIR_907') for row in generated
                ):
                    generated=[]
                if generated:
                    step.update(status='random_cut', random_evidence=generated)
                    segment.update(status='random_cut',end=next_cut,total_actions=i-start+1)
                    if i+1<end:
                        pending.appendleft((i+1,end))
                    break
                opaque_eligible = {'BE_EVENT_100', 'BE_EVENT_101', 'EDR_485', 'BE_009t4', 'EDR_251',
                                   'TIME_875t1', 'TIME_005t1', 'BE_801', 'FIR_929'}
                typed_draws = [dict(row, verified_opaque=(
                    row.get('recipe') in opaque_eligible and row['exact_last_drawn']
                    and (row['recipe']!='BE_009t4' or old_god_ability=='BE_009t4')
                    and (row['recipe']!='TIME_005t1'
                         or obs.entities[row['entity']].get('initialDeckOwner')==row['owner'])
                    and (row['recipe']!='FIR_929' or row.get('same_block_receipt')
                         and obs.tag(row['source'],49)==4
                         and obs.entities[row['entity']].get('initialDeckOwner')==row['owner'])
                    and (row['recipe']!='BE_801' or row.get('same_block_receipt')
                         and obs.entities[row['entity']].get('initialDeckOwner')==row['owner']
                         and not any(packet.get('cardId')=='BE_801e' and packet.get('tags',{}).get('40')==row['entity']
                                     for packet in packets))
                    and (row['recipe']!='EDR_251' or
                         (obs.entities[row['entity']].get('initialDeckOwner')==row['owner']
                          and action_draws and action_draws[0]['entity']==row['entity']))
                    and row['entity'] not in reveals and not obs.entities[row['entity']].get('cardId')))
                    | ({'mode':'filtered'} if row.get('recipe')=='EDR_251' else {})
                    for row in action_draws if (row['mode']=='filtered' or row.get('recipe')=='EDR_251')
                    and (row.get('recipe') not in ('BE_208','DINO_411','FIR_929','TLC_226')
                         or row.get('same_block_receipt') and row['exact_last_drawn'])]
                if (action.get('cardId')=='EDR_251' and len(typed_draws)>2
                        and all(row['source']==action['source'] and row['exact_last_drawn'] for row in typed_draws)):
                    active_copies={pair['copy'] for evidence in amitut_decks.values()
                                   if evidence['end']<action['pre'] for pair in evidence['pairs'] if pair['definition']}
                    ids=[row['entity'] for row in typed_draws]
                    # Two filtered draws are followed by ordinary top-deck replacements
                    # when the second card and subsequent copies cast on draw.
                    if (obs.entities[ids[0]].get('initialDeckOwner')==action['player']
                            and all(eid in active_copies for eid in ids[1:-1])
                            and ids[-1] not in active_copies):
                        typed_draws=typed_draws[:2]
                scarlet = recorded_scarlet_deck(packets,obs,mapping_before,reveals,events,positions,next_cut) \
                    if 'JAIL_328' in probe_sources else None
                sheltered = recorded_sheltered_draw(action, packets, action_draws, obs, mapping_before, engine_before) \
                    if 'CATA_721' in probe_sources else None
                dreamwarden_draw = any(row['recipe']=='EDR_256' and row['exact_last_drawn']
                                       and row.get('same_block_receipt') for row in typed_draws)
                ghost_recipient = recorded_follow_ghosts(action, packets, obs, owner, mapping_before, diffs, effects) \
                    if 'CAP_802' in probe_sources else None
                arrival_split = arrival_opaque_spell_draws(action, packets, action_draws, obs, native_before, engine_before, mapping_before) \
                    if 'BE_EVENT_101' in probe_sources and not effects else None
                if arrival_split:
                    typed_draws = [dict(draw, verified_opaque=True) for draw in arrival_split['draws']]
                if probe_sources and (random_draws_increased or scarlet or anonymous_scarlet or ursol_capture or stadium_picks or aura_installs or sheltered
                                      or ghost_recipient or dreamwarden_draw or any(row['verified_opaque'] for row in typed_draws)):
                    try:
                        root_recipe = action.get('cardId')
                        maximum = {'BE_208':1, 'DINO_411':1, 'JAIL_866':2, 'EDR_256':1}.get(root_recipe,0)
                        sampled_deck = [row for row in typed_draws if row['recipe']==root_recipe
                            and row['source']==action.get('source') and row['owner']==action['player']
                            and row.get('same_block_receipt') and row['exact_last_drawn']
                            and row['event']<=action['root_end'] and row['entity'] in mapping_before
                            and (root_recipe!='EDR_256' or (
                                obs.entities[row['entity']].get('initialDeckOwner')!=row['owner']
                                and obs.tag(row['entity'],313)>0))] if maximum else []
                        witnessed_targets = (1<=len(sampled_deck)<=maximum and action['source'] in mapping_before
                            and len({row['entity'] for row in sampled_deck})==len(sampled_deck))
                        direct_draws = [row for row in typed_draws if row not in sampled_deck] if witnessed_targets else typed_draws
                        inputs=recorded_random_inputs(packets, direct_draws, obs, mapping_before,
                                                      previous_native_entities, support.cards, aliases, old_god_ability,
                                                      opaque_staged, talanji_hosts, voyager_hosts,
                                                      {c['entity'] for side in native_before['players'] for c in side['field']
                                                       if c['id']=='EDR_529'} if root_recipe=='CATA_567' else ())
                        if old_god_ability == 'BE_009t3':
                            inputs['picks'][:0] = recorded_yogg_ascent(
                                action, packets, native_before, mapping_before, support.cards, aliases)
                        if witnessed_targets:
                            inputs['targets'].insert(0,dict(source=mapping_before[action['source']],
                                sourceCard=root_recipe,results=[mapping_before[row['entity']] for row in sampled_deck]))
                        if shuffle := recorded_hand_shuffle(action, packets, native_before, obs, mapping_before):
                            inputs['targets'].append(shuffle)
                        if aura_installs:
                            inputs['targets'].insert(0,aura_installs)
                        if sheltered:
                            inputs['targets'].append(sheltered)
                        inputs['targets'].extend(curator_draws)
                        if backlog_target:
                            inputs['targets'].append(backlog_target)
                        if ghost_recipient:
                            inputs['targets'].append(ghost_recipient)
                        inputs['picks'][:0] = stadium_picks
                        if dream_delivery and (actor := mapping_before.get(dream_delivery['source'])):
                            inputs['picks'].extend(dict(source=actor, sourceCard='EDR_846', recipeDbfId=115090,
                                                        result=cid) for cid in dream_delivery['native_order'])
                        inputs['picks'].extend(dict(source=tricksy_creator,sourceCard='JAIL_321',
                                                    recipeDbfId=126253,result=cid) for cid in tricksy_choices)
                        if anonymous_scarlet and (witness_source := mapping_before.get(anonymous_scarlet['source'])):
                            inputs['anonymousScarletReward']=dict(source=witness_source,owner=anonymous_scarlet['owner'],
                                                                  slot=anonymous_scarlet['hand_slot'])
                        elif scarlet and not inputs['picks']:
                            inputs['picks'].append(scarlet)
                            inputs['scarletDeckSource']=scarlet['source']
                        if ursol_capture and all(entity in mapping_before for entity in (ursol_capture['source'],ursol_capture['original'])):
                            inputs['ursolCapturedSpell']=ursol_capture | {
                                'source':mapping_before[ursol_capture['source']],
                                'original':mapping_before[ursol_capture['original']]}
                        for potion in born_potions.values():
                            parent=mapping_before.get(potion['source'])
                            if parent:
                                picks=[dict(source=parent,sourceCard='JAIL_504t3',recipeDbfId=131327,
                                            result=POTION_PARTS[part]) for part in potion['parts']]
                                if not any(pick in inputs['picks'] for pick in picks):
                                    inputs['picks'].extend(picks)
                        view=obs.view()['players']
                        shape=[dict(hand=s['handCount'],deck=s['deck'],board=len(s['field']),
                                    damage=s['hero']['damage'],armor=s['hero']['armor']) for s in view] \
                            if all(s['hero'] is not None for s in view) else []
                        verification=bridge.send(dict(command='ai_verify_random_outcomes',revision=state['revision'],
                                                      recorded=inputs,shape=shape))
                        outcomes=verification['outcomes'] if isinstance(verification,dict) else verification
                        if isinstance(verification,dict) and verification['typedFailures']:
                            step['recorded_probe_limitations']=verification['typedFailures']
                    except (OSError, RuntimeError, ValueError) as exc:
                        outcomes=[]
                        step['random_probe_error']=str(exc)
                    if outcomes:
                        step['random_probe_count']=len(outcomes)
                    for outcome in outcomes:
                        if (curator_draws or backlog_target) and not outcome.get('recorded'):
                            continue
                        if action.get('cardId') == 'EDR_846' and not (dream_delivery and outcome.get('recorded')):
                            continue
                        anonymous_proof = outcome.get('anonymousScarletReward')
                        ursol_proof = outcome.get('ursolCapture')
                        if ursol_capture and not ursol_proof:
                            continue
                        if anonymous_scarlet and not anonymous_proof:
                            continue
                        outcome_state=outcome['state']
                        lethal_frame=terminal_probe_hero if (terminal_probe_hero and outcome_state.get('over')
                            and outcome_state['players'][native_terminal['player']-1].get('result')=='LOST') else None
                        rd,ra=observed_step(obs,outcome_state,owner,dict(mapping_before),aliases,
                                            normalize_attachments,lethal_frame)
                        rd.extend(compare_tricksy_secrets(outcome['state'],action['player'],tricksy_creator,tricksy_choices))
                        rd.extend(potion_comparison(obs,outcome['state'],born_potions))
                        if outcome.get('recorded') and (rd or ra):
                            step.setdefault('native_random_branch_difference', dict(fields=rd,attachments=ra))
                        if arrival_split:
                            receipt = arrival_opaque_spell_outcome(
                                arrival_split, outcome, engine_before, mapping_before, rd, ra)
                            if not receipt:
                                continue
                            step.update(status='evidence_limited_cut', evidence=receipt)
                            segment.update(status=step['status'],end=next_cut,total_actions=i-start+1)
                            if i+1<end:
                                pending.appendleft((i+1,end))
                            break
                        if not rd and not ra:
                            if anonymous_proof or ursol_proof:
                                evidence = (anonymous_scarlet | {'public_count_verification':anonymous_proof}
                                            if anonymous_proof else ursol_capture | {'capture_verification':ursol_proof})
                                step.update(status='evidence_limited_cut',evidence=evidence)
                                segment.update(status=step['status'],end=next_cut,total_actions=i-start+1)
                                if i+1<end:
                                    pending.appendleft((i+1,end))
                                break
                            step.update(status='random_cut',random_evidence=[dict(
                                kind='recorded_legal_branch' if outcome.get('recorded') else 'counterfactual_replay',
                                sources=sorted(probe_sources),seed=outcome['candidateSeed'],alternatives=len(outcomes))])
                            if curator_draws:
                                step['recorded_curator_physical_draws'] = curator_draws
                            if backlog_target:
                                step['recorded_backlog_physical_return'] = backlog_target
                            if dream_delivery:
                                step['shaladrassil_delivery'] = dream_delivery
                            segment.update(status='random_cut',end=next_cut,total_actions=i-start+1)
                            if i+1<end:
                                pending.appendleft((i+1,end))
                            break
                    if step['status'] in ('random_cut','evidence_limited_cut'):
                        break
                if amber := excluded_amber_deathrattle(packets, obs, state, diffs, effects, mapping,
                                                       before_native_board, before_engine_board):
                    step.update(status='amber_out_of_scope_cut', evidence=amber)
                    segment.update(status=step['status'], end=next_cut, total_actions=i-start+1)
                    if i+1<end:
                        pending.appendleft((i+1,end))
                    break
                if (old_god_ability == 'BE_784t2' and not effects and diffs
                        and 'recorded_pool_result_outside_candidates:TIME_052:BE_784t2:131851'
                        in step.get('recorded_probe_limitations', ())):
                    positions_with_amber = {field.rsplit('.', 1)[0] for field, expected, _ in diffs
                                            if field.endswith('.id') and expected == 'TIME_052'}
                    summons = [row['entity'] for row in packets if row['op'] == 'full_entity'
                               and row['cardId'] == 'TIME_052' and row['tags'].get('313') == action['source']
                               and row['tags'].get('1284') == 131851]
                    if (len(summons) == len(positions_with_amber) == 2
                            and all(field.rsplit('.', 1)[0] in positions_with_amber for field, _, _ in diffs)):
                        step.update(status='amber_out_of_scope_cut', evidence=dict(card='TIME_052', observed=summons))
                        segment.update(status=step['status'], end=next_cut, total_actions=i-start+1)
                        if i+1<end:
                            pending.appendleft((i+1,end))
                        break
                step.update(differences=diffs, attachment_differences=effects)
                segment['status'] = step['status']
                break
        if segment['status'] in ('before_difference', 'after_difference', 'action_unmatched', 'execution_error'):
            resume_diagnostic(segment, i + 1, end)
    return segments, steps


WORKER = {}


def process(job):
    rid, out, bridge_path, normalize_attachments, *flags = job
    export_policy = bool(flags and flags[0])
    diagnostics = int(flags[1]) if len(flags) > 1 else 0
    if diagnostics and export_policy:
        raise ValueError('Diagnostic continuations cannot export policy samples')
    output = Path(out)/'replays'/rid
    output.mkdir(parents=True, exist_ok=True)
    artifact_path = Path(flags[2]) if len(flags) > 2 else LOCAL/'replays'/f'{rid}.ssr.json'
    artifact = read(artifact_path)
    owner = artifact['source']['decisionPlayerId']
    choices = observe_choices(artifact)
    support = WORKER.get('support')
    if support is None:
        WORKER['support'] = support = SupportDirectory()
    indexes = [e['index'] for e in artifact['events']]
    actions, draws, reveals = timeline(artifact, indexes[0], indexes[-1]+1, support)
    action_events = [a['event'] for a in actions]
    barriers = {}
    checkpoint_events = set()
    terminal_event = next((e['index'] for e in artifact['events'] if e['op'] == 'tag_change'
                           and e.get('entity') == 1 and e.get('tag') == 204 and e.get('value') == 3), None)
    late_choice_events = []
    closed_choice_receipts = delayed_resolved_choice_receipts(artifact) | delayed_tentacle_targets(artifact['events'])
    for choice in choices:
        i = bisect_right(action_events, choice['event']) - 1
        choice['action_before'] = actions[i]['event'] if i >= 0 else None
        choice['pre_checkpoint'] = choice['event'] - 1
        choice['post_checkpoint'] = choice.get('answer_event')
        if choice['post_checkpoint'] is not None:
            # Immediate post-selection playback frame may still have pending
            # effects. Resume only at the next stable recorded action boundary.
            choice['resume_checkpoint'] = actions[i+1]['pre'] if i+1 < len(actions) else indexes[-1]
        checkpoint_events.update(k for k in (choice['pre_checkpoint'], choice['post_checkpoint'],
                                             choice.get('resume_checkpoint')) if k is not None)
        stale_weapon = choice.pop('stale_weapon_target_receipt', False)
        after_terminal = terminal_event is not None and terminal_event < choice['event']
        if after_terminal:
            late_choice_events.append(choice['event'])
        if not stale_weapon and not after_terminal and choice['event'] not in closed_choice_receipts:
            barriers.setdefault(i, []).append(choice)
    if not diagnostics:
        save_checkpoints(output/'choice-checkpoints.json.gz', artifact, checkpoint_events)
    samples = [{k: c[k] for k in ('event','epoch','player','source','input','context_issues','answer_event')} |
               {'target': {'action_index':c['target']}, 'schema_version':VERSION, 'replay_id':rid}
               for c in choices if c['discover'] and 'target' in c and 'input' in c
               and c['event'] not in late_choice_events]
    resets = {bisect_left(action_events, e['index']) for e in artifact['events'] if e['op'] == 'reset_game'}
    if 'bridge' not in WORKER or WORKER['bridge'].process.poll() is not None:
        WORKER['bridge'] = Bridge(Path(bridge_path), timeout=45)
    segments, steps = recompile(WORKER['bridge'], rid, owner, artifact, support, actions, draws,
                                reveals, barriers, resets, normalize_attachments, export_policy, diagnostics)
    if diagnostics:
        report = dict(replay_id=rid, sha256=artifact['source']['sha256'], segments=segments, steps=steps)
        write(output/'diagnosis.json', report)
        return report, []
    if export_policy:
        policies = []
        allowed = {'observed_state_equal', 'random_cut', 'choice_cut'}
        for step in steps:
            sample = step.pop('policy_decision', None)
            if sample and step['status'] in allowed:
                policies.append(dict(sample, event=step['event'], turn=step['turn'], status=step['status']))
        with gzip.open(output/'policy-decisions.json.gz', 'wt', encoding='utf-8', compresslevel=3) as stream:
            json.dump(policies, stream, ensure_ascii=False)
    opaque_checkpoints = {step['evidence'][key] for step in steps
                          if step.get('evidence',{}).get('kind') in
                          ('dark_gift_offer_not_recorded', 'map_options_hidden_at_choice_boundary',
                           'opaque_deck_fixture_choice')
                          for key in ('pre_checkpoint','post_checkpoint')}
    if opaque_checkpoints:
        save_checkpoints(output/'opaque-choice-checkpoints.json.gz', artifact, opaque_checkpoints)
    report = dict(replay_id=rid, sha256=artifact['source']['sha256'], version=artifact['source']['clientVersion'],
                  actions=len(actions), segments=segments, steps=steps,
                  choices=[{k:v for k,v in c.items() if k!='input'} for c in choices])
    if late_choice_events:
        report['terminal_choice_telemetry'] = dict(game_completed=terminal_event, choices=late_choice_events)
    if closed_choice_receipts:
        report['delayed_resolved_choice_receipts'] = closed_choice_receipts
    write(output/'alignment.json', report)
    return report, samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--bridge', type=Path, default=DLL)
    parser.add_argument('--workers', type=int, default=3)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--replay-list', type=Path, help='JSON array of replay IDs within the frozen split')
    parser.add_argument('--legacy-attachment-comparison', action='store_true')
    parser.add_argument('--export-policy', action='store_true', help='Export verified visible policy candidates and bounded tactical checks')
    parser.add_argument('--frozen-manifest', type=Path, default=FROZEN)
    args = parser.parse_args()
    frozen = read(args.frozen_manifest)
    jobs = {}
    for family, model in frozen['models'].items():
        manifest = Path(model['original_manifest'])
        if hashlib.sha256(manifest.read_bytes()).hexdigest() != model['original_manifest_sha256']:
            raise ValueError(f'Frozen split has changed: {family}')
        for split, rows in model['partitions'].items():
            for row in rows:
                jobs.setdefault(row['replay_id'], []).append((family, split, row))
    selected=set(read(args.replay_list)) if args.replay_list else set(jobs)
    if selected-set(jobs):
        raise ValueError('Replay list contains IDs outside frozen cohort')
    identifiers = [rid for rid in jobs if rid in selected][:args.limit]
    args.output.mkdir(parents=True, exist_ok=False)
    summary = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(process, (rid, str(args.output.resolve()), str(args.bridge.resolve()), not args.legacy_attachment_comparison, args.export_policy)): rid
                   for rid in identifiers}
        from concurrent.futures import as_completed
        for future in as_completed(futures):
            rid = futures[future]
            try:
                report, samples = future.result()
            except Exception as error:
                print(json.dumps(dict(replay_id=rid, error=str(error))), flush=True)
                report, samples = dict(replay_id=rid, actions=0, segments=[], steps=[], choices=[], error=str(error)), []
            for family, split, row in jobs[rid]:
                if 'sha256' in report and report['sha256'] != row['source_sha256']:
                    raise ValueError(f'Frozen source has changed: {rid}')
                key = family + '-' + split
                totals = summary.setdefault(key, Counter())
                totals['replays'] += 1
                totals['source_errors'] += 'error' in report
                totals['recorded_actions'] += report['actions']
                totals['executed_or_checked_actions'] += len(report['steps'])
                totals['discover_breakpoints'] += sum(c['discover'] for c in report['choices'])
                totals['other_choice_breakpoints'] += sum(not c['discover'] for c in report['choices'])
                totals['discover_samples'] += len(samples)
                totals['attachment_step_flags'] += sum(bool(row.get('attachment_differences')) for row in report['steps'])
                for segment in report['segments']:
                    totals['segment_'+segment['status']] += 1
                    totals['attachment_restore_flags'] += any(l.startswith('attachment_') for l in segment.get('limitations', ()))
                for step in report['steps']:
                    totals['step_'+step['status']] += 1
                    totals['candidates_'+step.get('candidate_status', 'not_checked')] += 1
                if samples:
                    with (args.output/(key+'-discover.jsonl')).open('a', encoding='utf8') as f:
                        for sample in samples:
                            f.write(json.dumps(dict(sample, partition=split, family=family,
                                                    match_key=row['match_key']), ensure_ascii=False)+'\n')
            write(args.output/'summary.json', summary)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == '__main__':
    main()
