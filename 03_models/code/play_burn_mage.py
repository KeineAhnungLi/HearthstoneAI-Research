"""Play complete local SoloStone matches with trained deck policies."""
import argparse
from collections import Counter
import json
import hashlib
from pathlib import Path
import random
import sys

import torch

from ai_contract import EngineSession
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import Bridge, POWER_ALIASES
from deck_policy import PolicyRunner
from burn_mage_turn import search_route
from turn_guard import TurnGuard


TURN_SAFETY_BRIDGE = Path(__file__).resolve().parent / 'local/turn-safety/bridge-final/Bridge.dll'


POLICY_HEROES = {
    'warrior': 'HERO_01', 'shaman': 'HERO_02', 'rogue': 'HERO_03', 'paladin': 'HERO_04',
    'hunter': 'HERO_05', 'druid': 'HERO_06', 'warlock': 'HERO_07', 'mage': 'HERO_08',
    'priest': 'HERO_09', 'demonhunter': 'HERO_10', 'deathknight': 'HERO_11',
}


def deck_spec(policy):
    known = [{'id': card['cardId'], 'count': card['count']} for card in policy.deck['cards']]
    card_class = policy.deck['class_name']
    spec = {'name': card_class.title(), 'hero': POLICY_HEROES[card_class],
            'cards': [card['id'] for card in known for _ in range(card['count'])]}
    return spec, known


def rank_actions(policy, observation, deck, *, preview=False):
    context = observation['input']['context']
    context['knownDeck'] = deck
    for card in context['entities']:
        card_id = card.get('id')
        if card['zone'] in ('power', 'secondaryPower') and card_id in POWER_ALIASES:
            card['id'] = POWER_ALIASES[card_id]
        if card.get('assembleRecipe') and not card.get('assembled'):
            card['assembleRecipe'] = [0, 0, 0]
    decide = getattr(policy, 'preview_decision', policy.engine_decision) if preview else policy.engine_decision
    decision = decide(observation)
    chosen = decision['action_index']
    return [chosen, *(item['action_index'] for item in decision.get('ranking', [])
                      if item['action_index'] != chosen)]


def play(policy, seed, model_seat, max_steps, trace, opponent_seed=None, opponent_policy=None,
         lethal=False, lethal_max_ms=1000, bridge_dll=None, engine_timeout=40,
         mirror_decks=True, compact=False, opponent_lethal=False, turn_safety=None, auto_rank_tools=True, tool_traces=False,
         opponent_turn_safety=None, resume_save=None, rollout_seed=None, rollout_engine_seed=None,
         guard_max_probes=24, bridge_instance=None, on_model_state=None, start_snapshot=None,
         prevent_early_end=False, opponent_prevent_early_end=False, audit=False,
         lethal_fixed_nodes=None, guard_fixed_nodes=None, choose_override=None, on_decision=None,
         dh_public_end=False, opponent_dh_public_end=False, override_choices=False):
    ranked_model = auto_rank_tools and any(p is not None and p.deck.get('rank_cohort')
                                           for p in (policy, opponent_policy))
    if turn_safety is None:
        turn_safety = ranked_model
    if opponent_turn_safety is None:
        opponent_turn_safety = turn_safety
    spec, known_deck = deck_spec(policy)
    other_spec, other_deck = deck_spec(opponent_policy) if opponent_policy and not mirror_decks else (spec, known_deck)
    def dh_cards(enabled, runner, played_deck, declared_rival):
        # Both starting lists are predeclared match inputs. Never identify a
        # rival from its private cards during play.
        allowed = {'33b9e1385a35', '5a9a08f21b53', '55d4ff1e9e4f'}
        if (enabled and runner and runner.deck.get('fingerprint') == '33b9e1385a35'
                and declared_rival and declared_rival.deck.get('fingerprint') in allowed):
            if Counter(played_deck['cards']) == Counter(deck_spec(runner)[0]['cards']):
                return frozenset([*played_deck['cards'], 'GAME_005'])
    dh_model_cards = dh_cards(dh_public_end, policy, spec, opponent_policy if opponent_policy and not mirror_decks else policy)
    dh_opponent_cards = dh_cards(opponent_dh_public_end, opponent_policy, other_spec, policy)
    decks = [spec, other_spec] if model_seat == 0 else [other_spec, spec]
    opponent_seed = seed if opponent_seed is None else opponent_seed
    opponent = random.Random(opponent_seed)
    counts = Counter()
    searches = []
    planned_turn = None
    planned_actor = None
    route = []
    if bridge_dll is None and (turn_safety or opponent_turn_safety):
        bridge_dll = TURN_SAFETY_BRIDGE
    bridge = bridge_instance or (Bridge(bridge_dll, timeout=engine_timeout) if bridge_dll else Bridge(timeout=engine_timeout))
    guard = TurnGuard(max_probes=guard_max_probes, fixed_nodes=guard_fixed_nodes) if turn_safety or opponent_turn_safety else None
    preview_session = EngineSession(bridge)
    try:
        if start_snapshot is not None:
            if bridge_instance is None or resume_save is not None:
                raise ValueError('A live starting position needs its original bridge')
            initial = start_snapshot
        elif resume_save:
            request = {'command': 'load', 'saveId': resume_save}
            if rollout_engine_seed is not None:
                request.update(command='ai_rollout_load', futureSeed=rollout_engine_seed)
        else:
            request = {'command': 'new', 'seed': seed, 'decks': decks}
        if start_snapshot is None:
            initial = bridge.send(request)
        model_player = initial['players'][model_seat]['entity']
        session = EngineSession(bridge)
        obs = session.observe()
        for step in range(max_steps):
            state = session.raw
            if state['over']:
                break
            if state.get('faulted'):
                raise RuntimeError('SoloStone reported a fault')
            inp = obs['input']
            actor = obs['turn_layer']['decision_owner']
            actions = inp['legal_actions']
            handles = obs['turn_layer']['handles']
            if not actions or obs['turn_layer']['context_limitations']:
                raise RuntimeError(f'Incomplete decision on turn {state["turn"]}: '
                                   f'{obs["turn_layer"]["context_limitations"]}')
            if on_model_state is not None and actor == model_player:
                on_model_state(state, actor)
            evidence = {} if tool_traces else None
            active_policy = policy if actor == model_player else opponent_policy
            public_cards = dh_model_cards if actor == model_player else dh_opponent_cards
            if public_cards and audit and evidence is None:
                evidence = {}
            committed = getattr(active_policy, 'committed', None)
            sampled_ranking = None
            decision_source = 'policy' if active_policy is not None else 'random_baseline'
            audit_fields = {}
            preferred = None
            if audit and active_policy is not None:
                effective = json.dumps(inp, sort_keys=True, ensure_ascii=True).encode()
                deck = known_deck if actor == model_player else other_deck
                preferred = state['actions'][rank_actions(active_policy, obs, deck, preview=True)[0]]
                audit_fields = dict(input_sha256=hashlib.sha256(effective).hexdigest(),
                                    model_preferred=preferred)
            search_enabled = (lethal if actor == model_player else opponent_lethal) or (
                auto_rank_tools and active_policy is not None and bool(active_policy.deck.get('rank_cohort')))
            if search_enabled and active_policy is not None and state['turnOwner'] == actor:
                if (planned_turn, planned_actor) != (state['turn'], actor) and inp['context']['phase'] not in ('mulligan', 'choice'):
                    planned_turn = state['turn']
                    planned_actor = actor
                    diagnostics = {}
                    route, status = search_route(bridge, lethal_max_ms, active_policy.deck['class_name'],
                                                 diagnostics=diagnostics, fixed_nodes=lethal_fixed_nodes)
                    searches.append({'turn': planned_turn, 'model': actor == model_player, 'status': status,
                                     'route_length': len(route), **diagnostics})
            hits = [i for i, action in enumerate(state['actions']) if action == route[0]] if (
                route and actor == planned_actor and state['turn'] == planned_turn) else []
            if len(hits) == 1:
                index = hits[0]
                handle = handles[index]
                route.pop(0)
                decision_source = 'certain_lethal'
                if evidence is not None and len(route) + 1 == searches[-1]['route_length']:
                    deck = known_deck if actor == model_player else other_deck
                    preferred = rank_actions(active_policy, obs, deck, preview=True)[0]
                    evidence.update(preferred=state['actions'][preferred], actual=state['actions'][index],
                                    planned=[state['actions'][index], *route])
            elif active_policy is not None:
                if route and actor == planned_actor:
                    searches[-1]['abandoned'] = 'legal_action_changed'
                    route.clear()
                deck = known_deck if actor == model_player else other_deck
                def rank(position):
                    nonlocal sampled_ranking
                    if committed and position is state and sampled_ranking is not None:
                        return sampled_ranking
                    view = obs if position is state else preview_session.observe(snapshot=position)
                    ordered = rank_actions(active_policy, view, deck, preview=position is not state)
                    if committed and position is state:
                        sampled_ranking = ordered
                    if rollout_seed is not None and len(ordered)>1:
                        # Use a prefix-local perturbation, independent of how often
                        # the search visits this snapshot.
                        turn=position["turn"]
                        turn_actions=sum(e.get("turn")==turn for e in position["events"])
                        variation = random.Random(f'{rollout_seed}:{turn}:{actor}:{turn_actions}')
                        if variation.random() < .14:
                            explore = variation.choice(ordered[1:3])
                            ordered.remove(explore)
                            ordered.insert(0,explore)
                    return ordered
                guard_enabled = turn_safety if actor == model_player else opponent_turn_safety
                early_end = prevent_early_end if actor == model_player else opponent_prevent_early_end
                if (tool_traces and preferred is None and not committed and rollout_seed is None
                        and (guard_enabled or choose_override is not None)):
                    preferred = state['actions'][rank_actions(active_policy, obs, deck, preview=True)[0]]
                if choose_override is not None and actor == model_player and (
                        inp['context']['phase'] == 'action' or override_choices and inp['context']['phase'] == 'choice'):
                    original_rank = rank
                    initial_ranking = original_rank(state)
                    selected = choose_override(bridge, state, initial_ranking[0], initial_ranking, evidence)
                    ordering = [selected, *(i for i in initial_ranking if i != selected)]
                    def rank(position):
                        return ordering if position is state else original_rank(position)
                index = (guard.choose(bridge,state,rank,evidence=evidence,
                                      prevent_early_end=early_end and active_policy.deck['class_name']=='mage',
                                      dh_public_cards=public_cards)
                         if guard_enabled else rank(state)[0])
                handle = handles[index]
                if evidence and 'early_end' in evidence:
                    decision_source = 'early_end_guard'
                elif evidence and 'dh_public_end' in evidence and evidence['dh_public_end']['preferred'] != state['actions'][index]:
                    decision_source = 'dh_public_end'
                elif committed and (sampled_ranking is None or sampled_ranking[0] != index):
                    decision_source = 'tool_override'
                elif (not committed and preferred is not None and rollout_seed is None
                      and (guard_enabled or choose_override is not None)
                      and preferred != state['actions'][index]):
                    decision_source = 'tool_override'
            else:
                # Seeded legal-action baseline, avoiding voluntary early pass when
                # an alternative exists. The baseline uses no private model input.
                legal = [i for i, action in enumerate(actions) if action['kind'] != 'end_turn']
                index = opponent.choice(legal or list(range(len(actions))))
                handle = handles[index]
            if actor == model_player:
                counts[actions[index]['kind']] += 1
            if on_decision is not None:
                on_decision(state, obs, actor, index, decision_source)
            transition = session.step(handle, include_delta=not compact)
            if committed:
                committed(obs, index, decision_source)
            if decision_source == 'certain_lethal' and not route:
                searches[-1]['executed_to_win'] = next(
                    p['result'] for p in session.raw['players'] if p['entity'] == actor) == 'WON'
            if trace is not None:
                trace.write(json.dumps({
                    'seed': seed, 'step': step, 'turn': state['turn'],
                    'model': actor == model_player, 'candidates': len(actions),
                    'decision_source': decision_source,
                    'action': transition['transition']['action'],
                    'engine_action': state['actions'][index],
                    'revision': state['revision'],
                    'resolution': transition['transition']['after_revision'],
                    **({'model_preferred': preferred, 'overridden': preferred != state['actions'][index]}
                       if tool_traces and preferred is not None and not audit_fields else {}),
                    **audit_fields,
                    **({'overridden': audit_fields['model_preferred'] != state['actions'][index],
                        'guard_totals': dict(guard.stats) if guard else {},
                        'search': searches[-1] if searches and searches[-1]['turn']==state['turn'] else None}
                       if audit_fields else {}),
                    **({'tool_evidence': evidence, 'heroes_before': [
                        {k: p['hero'][k] for k in ('health','armor')} for p in state['players']]} if evidence else {}),
                    'heroes_after': [
                        {k: player['hero'][k] for k in ('health', 'armor')}
                        for player in session.raw['players']
                    ],
                }, ensure_ascii=False) + '\n')
            obs = transition['next']
        state = session.raw
        if not state['over']:
            raise RuntimeError(f'Seed {seed} did not finish within {max_steps} actions')
        return {'seed': seed, 'opponent_seed': opponent_seed, 'model_seat': model_seat + 1,
                'turn': state['turn'], 'actions': state['revision'] - initial['revision'],
                'model_actions': dict(counts), 'model_result': state['players'][model_seat]['result'],
                'results': [player['result'] for player in state['players']], 'lethal_searches': searches,
                'turn_safety': dict(guard.stats) if guard is not None else None}
    finally:
        if bridge_instance is None:
            bridge.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--games', type=int, default=3)
    parser.add_argument('--seed', type=int, default=1120)
    parser.add_argument('--opponent-seed', type=int, help='Separate seed for the legal-action baseline')
    parser.add_argument('--opponent-checkpoint', type=Path, help='Run paired seat-swapped matches against another policy')
    parser.add_argument('--paired-seats', action='store_true', help='Reuse each seed when swapping seats')
    parser.add_argument('--max-steps', type=int, default=600)
    parser.add_argument('--lethal', action='store_true', help='Search for deterministic lethal at the model turn start')
    parser.add_argument('--opponent-lethal', action='store_true', help='Also search for the checkpoint opponent')
    parser.add_argument('--lethal-max-ms', type=int, default=1000)
    parser.add_argument('--bridge-dll', type=Path)
    parser.add_argument('--no-turn-safety', action='store_true', help='Run the historical policy without previews')
    parser.add_argument('--dh-public-end', action='store_true', help='Use public end-turn rules for the registered DH specialist')
    parser.add_argument('--engine-timeout', type=int, default=40)
    args = parser.parse_args()
    if args.games < 1 or args.max_steps < 1:
        parser.error('games and max-steps must be positive')
    if args.dh_public_end and args.no_turn_safety:
        parser.error('--dh-public-end requires turn safety')
    torch.set_num_threads(2)
    policy = PolicyRunner(args.checkpoint)
    if policy.deck['class_name'] not in POLICY_HEROES or not policy.supports_mulligan:
        parser.error('A supported checkpoint trained with cleaned mulligans is required')
    opponent_policy = PolicyRunner(args.opponent_checkpoint) if args.opponent_checkpoint else None
    if opponent_policy is not None and (opponent_policy.deck['cards'] != policy.deck['cards']
                                        or not opponent_policy.supports_mulligan or args.games % 2):
        parser.error('Head-to-head requires the same deck, supported mulligans, and an even game count')
    paired = args.paired_seats or opponent_policy is not None
    if paired and args.games % 2:
        parser.error('Swapping seats requires an even game count')
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    errors = []
    with (args.output / 'actions.jsonl').open('w', encoding='utf-8') as trace:
        for i in range(args.games):
            pair_index = i // 2 if paired else i
            seed = args.seed + pair_index
            try:
                opponent_seed = None if args.opponent_seed is None else args.opponent_seed + (pair_index if args.paired_seats else i)
                result = play(policy, seed, i % 2, args.max_steps, trace, opponent_seed, opponent_policy,
                              lethal=args.lethal, lethal_max_ms=args.lethal_max_ms,
                              bridge_dll=args.bridge_dll, engine_timeout=args.engine_timeout,
                              opponent_lethal=args.opponent_lethal, turn_safety=not args.no_turn_safety,
                              dh_public_end=args.dh_public_end, audit=args.dh_public_end)
            except (RuntimeError, ValueError) as exc:
                errors.append({'seed': seed, 'model_seat': i % 2 + 1, 'error': str(exc)})
                print(json.dumps(errors[-1], ensure_ascii=False), flush=True)
            else:
                results.append(result)
                print(json.dumps(result, ensure_ascii=False), flush=True)
    (args.output / 'matches.json').write_text(json.dumps({
        'attempted': args.games, 'completed': results, 'failed': errors,
        'opponent': str(args.opponent_checkpoint) if opponent_policy else 'seeded legal actions, same deck',
    }, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if errors:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
