"""Explicit engine-derived candidates for incomplete public XML, never raw truth."""
from ai_contract import VERSION, canonical_engine_action, project


def signature(action):
    return (action['kind'], action.get('source') or None, action.get('target') or None,
            action.get('placement'), action.get('branch'), tuple(action.get('selected') or []))


def reconstruct_candidates(obs, node, state, state_differences):
    if not state.get('restore', {}).get('ready') or state_differences:
        return None, 'engine_state_not_aligned'
    selected = [e['native_action'] for e in node['edges'] if e['selected']]
    if len(selected) != 1:
        return None, 'human_action_not_unique'
    # A lost keyword may make PLAY and PREPARE share an XML option source.
    # Do not infer the human's choice between those from the simulator.
    control = next((r['control'] for r in obs.artifact['events']
                    if r['index'] == node['event'] and r['op'] == 'all_options'), {})
    source = selected[0].get('source')
    equivalent = [o for o in control.get('options', []) if (o.get('main') or {}).get('entity') == source]
    if len(equivalent) > 1 and any(not (o.get('main') or {}).get('powerKeyword') for o in equivalent):
        return None, 'selected_option_keyword_ambiguous'
    actions = list({signature(a): a for raw in state['actions']
                    for a in [canonical_engine_action(raw)]}.values())
    hits = [i for i, a in enumerate(actions) if signature(a) == signature(selected[0])]
    if len(hits) != 1:
        return None, 'human_action_not_in_engine'
    # Context comes from the observation prefix, never from imputed engine hands/decks.
    inputs, issues, _ = project(obs.view(), obs.players[node['player']], actions, history=obs.history)
    if issues:
        return None, 'context_incomplete:' + ','.join(issues)
    return {'schema_version': VERSION,
            'meta': {'replay_id': obs.artifact['replayId'], 'decision_id': node['id'],
                     'event': node['event'], 'observation_epoch': node['epoch'],
                     'candidate_source': 'solostone_reconstructed',
                     'label_source': 'recorded_human_action',
                     'native_candidate_set_verified': False,
                     'engine_restoration_ready': True,
                     'requires_reconstructed_candidate_opt_in': True},
            'input': inputs, 'target': {'action_index': hits[0]},
            'transition': {'scope': 'not_exported_no_synthetic_outcomes'}}, None
