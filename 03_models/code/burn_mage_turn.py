"""Execute only complete, deterministic SoloStone lethal routes."""


def search_route(bridge, max_ms=1000, card_class='mage', *, diagnostics=None, fixed_nodes=None):
    request = {
        'command': 'ai_lethal', 'liveTurn': True, 'burnMageTurn': card_class == 'mage',
        'shamanTurn': card_class == 'shaman', 'knownRemainingDeck': False,
        'maxMs': max_ms, 'maxNodes': 1600, 'maxChance': 24, 'maxDepth': 14,
    }
    if fixed_nodes is not None:
        request['fixedNodes'] = fixed_nodes
    try:
        result = bridge.send(request)
    except ValueError as exc:
        if diagnostics is not None:
            diagnostics['reason'] = str(exc)
        return [], 'search_error'
    if fixed_nodes is not None and 'nodes' in result:
        scope = result.get('scope', {})
        if scope.get('budgetMode') != 'fixed_nodes' or scope.get('maxNodes') != fixed_nodes:
            raise RuntimeError('SoloStone bridge did not apply the requested lethal node budget')
    if diagnostics is not None:
        diagnostics.update({key: result[key] for key in ('reason', 'nodes', 'actionExecutions', 'elapsedMs', 'limits') if key in result})
    if result['status'] != 'model_certain_lethal':
        return [], result['status']
    route = []
    node = result.get('policy')
    while node and node.get('kind') == 'decision':
        outcomes = node.get('outcomes', [])
        if (node.get('outcomesTruncated') or len(outcomes) != 1
                or outcomes[0].get('probability') != 1 or outcomes[0].get('randomChoices')
                or outcomes[0].get('lower') != 1 or not node['action'].get('actionView')):
            return [], 'non_linear_route'
        route.append(node['action']['actionView'])
        node = outcomes[0].get('next')
    if not route or not node or node.get('kind') != 'lethal':
        return [], 'incomplete_route'
    return route, result['status']
