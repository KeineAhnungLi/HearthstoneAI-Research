"""Verify a deck's anonymous Vyranoth pool without assigning individual card faces."""

from collections import Counter


ENTITY_LINK_TAGS = {18, 40, 267, 313, 385, 1004, 1254, 1565, 2747}


def _references(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ('entity', 'source', 'target') and isinstance(child, int):
                yield child
            elif key in ('entities', 'targets') and isinstance(child, list):
                yield from (item for item in child if isinstance(item, int))
                yield from _references(child)
            elif isinstance(child, (dict, list)):
                yield from _references(child)
    elif isinstance(value, list):
        for child in value:
            yield from _references(child)


def _touches(packet, slots):
    if packet['op'] in ('reset_game', 'shuffle_deck'):
        return True
    if slots.intersection(_references(packet)):
        return True
    if packet.get('tag') in ENTITY_LINK_TAGS and packet.get('value') in slots:
        return True
    return any(packet.get('tags', {}).get(str(tag)) in slots for tag in ENTITY_LINK_TAGS)


def configure_vyranoth_cohort(checkpoint, owner, roster, originals, fixture, cards, events, lower, upper):
    """Install a scoped cohort only when every unknown is still an untouched original deck slot."""
    if checkpoint['observationEpoch'] != 0 or owner not in (1, 2) or not roster:
        return None
    origins = [row for row in checkpoint['entities'] if row.get('initialDeckOwner') == owner]
    if len(origins) != sum(roster.values()) or len({row['entity'] for row in origins}) != len(origins):
        return None
    known = Counter(originals[row['entity']] for row in origins if row['entity'] in originals)
    if known - roster:
        return None
    remainder = roster - known
    anonymous = [row for row in origins if row['entity'] not in originals]
    unresolved = set(fixture['unresolved_placeholder_entities'])
    if not anonymous or len(anonymous) != sum(remainder.values()) or any(
        row['tags'].get('49') != 2 or row['tags'].get('50') != owner or row['tags'].get('202', 0) != 0
        or row.get('cardId') or not row.get('hidden') or row['entity'] not in unresolved
        or row.get('imputedCardId') != 'CS2_182' for row in anonymous
    ):
        return None
    types = Counter()
    for card, count in remainder.items():
        kind = cards.get(card, {}).get('type')
        if kind not in ('MINION', 'SPELL'):
            return None
        types[kind] += count
    slots = {row['entity'] for row in anonymous}
    if any(_touches(packet, slots) for packet in events if lower < packet['index'] <= upper):
        return None
    for row in anonymous:
        row.pop('imputedCardId')
        row['verificationOpaqueDeck'] = True
    witness = dict(player=owner, entities=sorted(slots), minions=types['MINION'])
    checkpoint['verificationVyranothCohort'] = witness
    return witness
