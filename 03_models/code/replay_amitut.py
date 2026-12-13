"""Native deck-copy receipts for Amitut, without resolving hidden definitions."""

from bisect import bisect_left, bisect_right
import xml.etree.ElementTree as ET


def _copy_receipt(packets, owner):
    birth = packets[0]
    copy = birth['entity']
    if birth['tags'].get('50') != owner or birth.get('cardId'):
        return None
    stamp = [row['index'] for row in packets if row['op'] == 'tag_change'
             and row['entity'] == copy and row['tag'] == 385 and row['value'] == copy]
    actors = [row for row in packets[1:] if row['op'] == 'full_entity']
    if not actors or len(stamp) != 1 or any(
            actor.get('cardId') or actor['tags'].get('49') != 6 or actor['tags'].get('50') != owner
            or actor['index'] >= stamp[0] for actor in actors):
        return None
    active = {row['entity'] for row in packets if row['op'] == 'tag_change'
              and row['tag'] == 49 and row['value'] == 1 and row['index'] < stamp[0]}
    if any(actor['entity'] not in active for actor in actors):
        return None
    meta = []
    for row in packets:
        if row['op'] != 'xml_MetaData' or row['index'] <= stamp[0] or 'meta="7"' not in row['xml']:
            continue
        packet = ET.fromstring(row['xml'])
        if packet.get('meta') == '7' and [i.get('entity') for i in packet.findall('Info')] == [str(copy)]:
            meta.append(row['index'])
    if len(meta) != 1:
        return None
    return dict(entity=copy,birth=birth['index'],actors=[a['entity'] for a in actors],
                creator_stamp=stamp[0],shuffle_metadata=meta[0])


def witnessed_amitut_copies(actions, events, positions):
    """Verify physical deck insertions within each battlecry and its own shuffle."""
    result = {}
    for action in actions:
        if action.get('cardId') != 'BE_143' or action['action']['kind'] != 'play':
            continue
        source, owner = action['source'], action['player']
        scoped = events[bisect_left(positions,action['event']):bisect_right(positions,action['root_end'])]
        if any(row['op'] == 'tag_change' and row['tag'] == 2166 for row in scoped):
            continue
        stack = []
        powers = {}
        for row in scoped:
            if row['op'] == 'block_start':
                stack.append((row['blockType'],row['source'],row['index']))
            elif row['op'] == 'block_end' and stack:
                stack.pop()
            elif len(stack) == 2 and stack[0][:2] == (7,source) and stack[-1][:2] == (3,source):
                powers.setdefault(stack[-1][2],[]).append(row)
        batches = []
        for power, packets in powers.items():
            starts = [i for i,row in enumerate(packets) if row['op'] == 'full_entity'
                      and row['tags'].get('49') == 2]
            shuffles = [i for i,row in enumerate(packets) if row['op'] == 'shuffle_deck']
            if not starts and not shuffles:
                continue
            if not starts or len(shuffles) != 1 or shuffles[0] <= starts[-1]:
                break
            shuffle = packets[shuffles[0]]
            player = shuffle.get('playerId')
            if not (player == owner or player == 0
                    and shuffle.get('raw',{}).get('attributes',{}).get('player_id') == str(owner)):
                break
            copies = [_copy_receipt(packets[first:last],owner)
                      for first,last in zip(starts, starts[1:] + shuffles)]
            if any(copy is None for copy in copies):
                break
            batches.append(dict(power=power,shuffle=packets[shuffles[0]]['index'],copies=copies))
        else:
            ids = [copy['entity'] for batch in batches for copy in batch['copies']]
            if ids and len(ids) == len(set(ids)):
                result[action['event']] = dict(source=source,owner=owner,end=action['root_end'],batches=batches)
    return result
