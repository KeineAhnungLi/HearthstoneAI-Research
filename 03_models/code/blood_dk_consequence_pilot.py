"""Initialize matched policy heads or export an auditable live decision."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

import torch

from ai_contract import EngineSession
from deck_policy import CONSEQUENCE_DIM, PolicyRunner, action_consequences
from play_burn_mage import Bridge, play


def prepare(checkpoint, output):
    state = torch.load(checkpoint, map_location='cpu', weights_only=True)
    for arm, mode in (('a', 'control'), ('b', 'enabled')):
        config = dict(state['model_config'], consequences=mode)
        model = dict(state['model'])
        model['consequence_score.weight'] = torch.zeros(1, CONSEQUENCE_DIM)
        torch.save(dict(state, model=model, model_config=config), output / f'{arm}.pt')


def inspect(args):
    control = PolicyRunner(args.control)
    treatment = PolicyRunner(args.treatment)
    reloaded = PolicyRunner(args.updated) if args.updated else None
    result = {}

    def capture(state, observation, player, index, decision_source):
        inp = observation['input']
        if not args.at_turn <= inp['context']['turn'] or result:
            return
        if not any(a['kind'] == 'attack' for a in inp['legal_actions']):
            return
        perturbed = deepcopy(state)
        opponent = next(p for p in perturbed['players'] if p['entity'] != player)
        hand = opponent.get('hand') or []
        if not hand or opponent.get('deck', 0) < 2:
            return
        hand[0]['id'] = 'UNREVEALED_ALTERNATE'
        opponent['hiddenDeckOrder'] = [91, 72]
        perturbed['rngState'] = [98, 26]
        original_projection = EngineSession(bridge).observe(snapshot=state)['input']
        alternate = EngineSession(bridge).observe(snapshot=perturbed)['input']
        a = control.choose(inp)
        b = treatment.choose(inp)
        hidden = treatment.choose(alternate)
        facts = action_consequences(inp)
        if original_projection != alternate or treatment.choose(original_projection)['ranking'] != hidden['ranking']:
            raise RuntimeError('Private payload changed the visible projection or policy')
        if a['ranking'] != b['ranking']:
            raise RuntimeError('Initial A/B rankings differ')
        probabilities = {item['action_index']:item['probability'] for item in b['ranking']}
        result.update(seed=args.seed, revision=state['revision'], context=inp['context'],
                      candidates=[dict(index=i, action=action, consequences=facts[i],
                                       initial_probability=probabilities.get(i))
                                  for i, action in enumerate(inp['legal_actions'])],
                      initial_policy_equal=True, hidden_projection_equal=True,
                      isolation_scope='projection with mutated private payload, not a restored engine state',
                      played_index=index, decision_source=decision_source,
                      after_update_index=reloaded.choose(inp)['action_index'] if reloaded else None)

    bridge = Bridge(args.bridge)
    try:
        with (args.output / 'game.jsonl').open('w', encoding='utf-8') as trace:
            play(reloaded or treatment, args.seed, 0, 900, trace, opponent_policy=control,
                 lethal=False, opponent_lethal=False, turn_safety=False, opponent_turn_safety=False,
                 bridge_instance=bridge, auto_rank_tools=False, on_decision=capture)
    finally:
        bridge.close()
    if not result:
        raise RuntimeError('No suitable decision observed')
    (args.output / 'decision.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--prepare', type=Path)
    parser.add_argument('--control', type=Path)
    parser.add_argument('--treatment', type=Path)
    parser.add_argument('--updated', type=Path)
    parser.add_argument('--bridge', type=Path)
    parser.add_argument('--seed', type=int, default=24112921)
    parser.add_argument('--at-turn', type=int, default=5)
    args = parser.parse_args()
    torch.set_num_threads(1)
    args.output.mkdir(parents=True, exist_ok=True)
    if args.prepare:
        prepare(args.prepare, args.output)
    else:
        inspect(args)


if __name__ == '__main__':
    main()
