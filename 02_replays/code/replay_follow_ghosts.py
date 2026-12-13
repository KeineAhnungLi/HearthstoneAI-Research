"""Recorded recipients of Follow the Ghosts on an observed legal branch."""


def recorded_follow_ghosts(action, packets, obs, owner, mapping, diffs, effects):
    if (action.get('cardId') != 'CAP_802' or action['action']['kind'] != 'play'
            or action['player'] != owner or diffs or not effects):
        return None
    source = action['source']
    if source not in mapping:
        return None
    stack = []
    shows = []
    for row in packets:
        if row['index'] > action['root_end']:
            break
        if row['op'] == 'block_start':
            stack.append((row['blockType'], row['source']))
        elif row['op'] == 'block_end' and stack:
            stack.pop()
        elif (stack == [(7, source), (3, source)] and row['op'] == 'show_entity'
              and row['tags'].get('313') == source and row['tags'].get('1284') == 127062
              and row['tags'].get('50') == owner and row['tags'].get('338') == 1):
            shows.append(row)
    grants = [row for row in shows if row['cardId'] == 'CAP_802e1']
    if len(grants) != 1:
        return None
    target = grants[0]['tags'].get('40')
    if (target == source or target not in mapping or obs.tag(target, 49) != 3
            or obs.tag(target, 50) != owner or obs.entities[target]['hidden']):
        return None
    watchers = [row for row in shows if row['cardId'] in ('CAP_101e2', 'CAP_101e3')
                and obs.tag(row['entity'], 2) == target and row['tags'].get('40') == owner + 1]
    if {row['cardId'] for row in watchers} != {'CAP_101e2', 'CAP_101e3'} or len(watchers) != 2:
        return None
    marker = ('CAP_802e1', True)
    missing = [(row['entity'], tuple(key), count) for row in effects for key, count in row['missing']]
    extra = [(tuple(key), count) for row in effects for key, count in row['extra']]
    if missing != [(target, marker, 1)] or extra not in ([], [(marker, 1)]):
        return None
    return dict(source=mapping[source], sourceCard='CAP_802', results=[mapping[target]])
