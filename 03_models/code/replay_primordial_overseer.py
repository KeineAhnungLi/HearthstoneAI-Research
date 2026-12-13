"""Witness the Primordial Overseer charge without using its post-play outcome."""

from bisect import bisect_right


def revealed_overseer_charge(obs, action, reveal, events, positions, cards):
    source, owner = action['source'], action['player']
    if (action['action']['kind'] != 'play' or reveal['entity'] != source
            or reveal['cardId'] != 'TIME_213' or reveal['tags'].get('50') != owner
            or not action['event'] < reveal['index'] <= action['root_end']
            or obs.tag(source, 49) != 3 or obs.tag(source, 50) != owner
            or not obs.rule_history.started):
        return None
    facts = obs.rule_history.facts
    residence = next((f for f in reversed(facts) if f['kind'] == 'residence'
                      and f['entity'] == source and f['zone'] == 3), None)
    if not residence or not residence['entered'] or residence['controller'] != owner + 1:
        return None
    start, end = residence['event'], action['pre']
    window = events[bisect_right(positions, start):bisect_right(positions, reveal['index'])]
    if any(row['op'] == 'change_entity' and row['entity'] == source for row in window):
        return None
    resolved = {f['start']: f['event'] for f in facts if f['kind'] == 'cast_end'
                and f['controller'] == owner + 1 and not f['countered'] and f['event'] <= end}
    for cast in reversed(facts):
        if cast['event'] <= start:
            break
        if (cast['kind'] != 'cast' or cast['event'] not in resolved or cast['controller'] != owner + 1
                or not cast['playerCast'] or cast['tags'].get('1635') != 4):
            continue
        card = cards.get(cast['cardId'], {})
        if card.get('type') == 'SPELL' and card.get('tags', {}).get('SPELL_SCHOOL') == 4:
            return dict(entity=source, hand_entry=start, cast_event=cast['event'],
                        cast_end=resolved[cast['event']], cast_entity=cast['entity'],
                        spell=cast['cardId'], reveal_event=reveal['index'])
    return None
