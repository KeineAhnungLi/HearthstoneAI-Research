"""Compare terminal PPO with and without a pretrained positional critic."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

import torch
from torch import nn
from torch.distributions import Categorical

from deck_policy import PolicyRunner, collate, encode
from play_burn_mage import Bridge, play
from ppo_lethal_experiment import REWARDS, ppo_update
from run_burn_mage_transfer import DK_OUT, OUT, RANKED, freeze
from train_match_value import frame, models
from train_ranked_policies import LOCAL, read, write


DLL = LOCAL / 'route-ranking-1123/fast-bridge/Bridge.dll'
TEACHER = LOCAL / 'match-value-1122/position.pt'
MAGE = LOCAL / 'burn-mage-443-runs/training/mage-5a9a08f21b53/best.pt'
DH = RANKED / 'models/legend/demonhunter-33b9e1385a35/best.pt'
DK = RANKED / 'models/legend/deathknight-55d4ff1e9e4f/best.pt'
ARMS = ('terminal_ppo', 'value_initialized_ppo')
TRAIN_SEED = 713230
EVAL_SEEDS = (916311, 916312, 916313)
DK_EVALUATION = {946511:MAGE, 946512:MAGE, 946513:DH, 946514:DH, 946515:DK, 946516:DK}


class PositionCritic(nn.Module):
    def __init__(self, checkpoint, warm):
        super().__init__()
        if checkpoint['history']:
            raise ValueError('Expected a single-position value checkpoint')
        self.network = models(checkpoint['width'])(False)
        if warm:
            self.network.load_state_dict(checkpoint['weights'])
        else:
            nn.init.zeros_(self.network.head[-1].weight)
            nn.init.zeros_(self.network.head[-1].bias)
        self.eval()

    def forward(self, x):
        return 2 * self.network(x[:, None]).sigmoid() - 1


class RolloutPolicy:
    def __init__(self, actor, critic, seed):
        self.actor = actor
        self.critic = critic
        self.deck = actor.deck
        self.rng = torch.Generator().manual_seed(seed)
        self.rows = []
        self.frames = []
        self.position = None

    def observe(self, state, owner):
        self.position = frame(state, owner)

    @torch.no_grad()
    def engine_decision(self, observation):
        features = encode(observation['input'], self.actor.vocab)
        logits = self.actor.model(collate([features], 'cpu'))[0]
        distribution = Categorical(logits=logits)
        index = int(torch.multinomial(distribution.probs, 1, generator=self.rng))
        if int(features['mask'].sum()) > 1:
            value = self.critic(torch.tensor([self.position])).item()
            self.rows.append((features, index, distribution.logits[index].item(), value))
            self.frames.append(self.position)
        return {'action_index': index}


def train_ppo(output, sft, dll, updates, *, train_seed=TRAIN_SEED):
    teacher = torch.load(TEACHER, map_location='cpu', weights_only=True)
    original = torch.load(sft, map_location='cpu', weights_only=True)
    opponents = [PolicyRunner(path) for path in (MAGE, DH, DK)]
    output.mkdir(parents=True, exist_ok=True)
    critics = {name: PositionCritic(teacher, name == 'value_initialized_ppo') for name in ARMS}

    def arm(name):
        folder = output / name
        folder.mkdir(exist_ok=True)
        actor = PolicyRunner(sft)
        critic = critics[name]
        optimizer = torch.optim.Adam([{'params': actor.model.parameters(), 'lr': 3e-5},
                                      {'params': critic.parameters(), 'lr': 3e-4}])
        progress, bridge = [], None
        try:
            for update in range(updates):
                path = folder / f'update-{update+1}.pt'
                if path.exists():
                    saved = torch.load(path, map_location='cpu', weights_only=True)
                    actor.model.load_state_dict(saved['model'])
                    critic.load_state_dict(saved['critic'])
                    optimizer.load_state_dict(saved['ppo_optimizer'])
                    progress.append(read(folder / f'update-{update+1}.json'))
                    continue
                rows, frames, games, failures = [], [], [], []
                for i in range(5):
                    if len(games) >= 6:
                        break
                    seed = train_seed + 100 * update + i
                    opponent = opponents[(update + i) % len(opponents)]
                    pair = []
                    for seat in (0, 1):
                        sampler = RolloutPolicy(actor, critic, seed * 2 + seat)
                        try:
                            if bridge is None:
                                bridge = Bridge(dll, timeout=50)
                            with (folder / f'train-{seed}-seat{seat+1}.jsonl').open('w', encoding='utf-8') as trace:
                                result = play(sampler, seed, seat, 650, trace, opponent_policy=opponent,
                                              mirror_decks=False, compact=True, auto_rank_tools=False,
                                              turn_safety=False, opponent_turn_safety=False,
                                              on_model_state=sampler.observe, bridge_instance=bridge)
                            reward = REWARDS[result['model_result']]
                            pair.append((result, sampler, reward))
                        except (RuntimeError, ValueError, KeyError, OSError) as exc:
                            failures.append({'seed': seed, 'seat': seat + 1, 'error': str(exc)})
                            if bridge is not None:
                                bridge.close()
                                bridge = None
                            break
                    if len(pair) != 2:
                        continue
                    for result, sampler, reward in pair:
                        rows.extend((*row, reward) for row in sampler.rows)
                        frames.extend(sampler.frames)
                        games.append(result | {'opponent_class': opponent.deck['class_name']})
                    print(name, 'training pair', update + 1, seed, [r[0]['model_result'] for r in pair], flush=True)
                if len(games) != 6 or not rows:
                    write(folder / f'failed-update-{update+1}.json', failures)
                    raise RuntimeError(f'Insufficient completed training pairs for {name} update {update+1}')
                metrics = ppo_update(actor.model, critic, optimizer, rows, 2, train_seed + update,
                                     value_inputs=torch.tensor(frames))
                summary = dict(update=update+1, games=games, failures=failures, decisions=len(rows),
                               outcomes=dict(Counter(g['model_result'] for g in games)), **metrics)
                progress.append(summary)
                write(folder / f'update-{update+1}.json', summary)
                latest = dict(original, model=actor.model.state_dict(), critic=critic.state_dict(),
                              ppo_optimizer=optimizer.state_dict(), ppo_updates=update+1,
                              positional_critic=name)
                temp = path.with_suffix('.tmp')
                torch.save(latest, temp)
                temp.replace(path)
                print(name, 'PPO update', update + 1, len(rows), metrics, flush=True)
            write(folder / 'training.json', progress)
            return folder / f'update-{updates}.pt'
        finally:
            if bridge is not None:
                bridge.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        paths = list(pool.map(arm, ARMS))
    return dict(zip(ARMS, paths))


def compare(output, checkpoints, dll, *, scenarios=None):
    folder = output / 'evaluation'
    folder.mkdir(exist_ok=True)
    policies = {arm: PolicyRunner(path) for arm, path in checkpoints.items()}
    if scenarios is None:
        scenarios = dict(zip(EVAL_SEEDS, (MAGE, DH, DK)))
    sources = {path:PolicyRunner(path) for path in set(scenarios.values())}
    cases = [(arm, seed, seat) for arm in policies for seed in scenarios for seat in (0, 1)]

    def game(case):
        arm, seed, seat = case
        opponent = sources[scenarios[seed]]
        path = folder / f'{arm}-{seed}-seat{seat+1}.json'
        if path.exists():
            return read(path)
        errors = []
        for _ in range(2):
            try:
                with path.with_suffix('.jsonl').open('w', encoding='utf-8') as trace:
                    result = play(policies[arm], seed, seat, 750, trace, opponent_policy=opponent,
                                  mirror_decks=False, compact=True, auto_rank_tools=False,
                                  lethal=True, opponent_lethal=True, lethal_max_ms=100, turn_safety=True,
                                  opponent_turn_safety=True, guard_max_probes=16, engine_timeout=60,
                                  bridge_dll=dll, tool_traces=True)
                result.update(arm=arm, opponent_class=opponent.deck['class_name'], retry_errors=errors)
                write(path, result)
                print('evaluation', arm, seed, seat+1, result['model_result'], flush=True)
                return result
            except (RuntimeError, ValueError, KeyError, OSError) as exc:
                errors.append(str(exc))
        result = dict(arm=arm, seed=seed, model_seat=seat+1, errors=errors)
        print('evaluation failed', result, flush=True)
        return result

    with ThreadPoolExecutor(max_workers=5) as pool:
        games = list(pool.map(game, cases))
    paired = [seed for seed in scenarios if all('model_result' in g for g in games if g['seed'] == seed)]
    standings = {}
    for arm in policies:
        counted = [g for g in games if g['arm'] == arm and g['seed'] in paired]
        tally = Counter(g['model_result'] for g in counted)
        guard = Counter()
        for g in counted:
            guard.update(g['turn_safety'])
        standings[arm] = dict(outcomes=dict(tally), counted_games=len(counted),
                              pair_scores={seed: sum((1 + REWARDS[g['model_result']]) / 2
                                                     for g in counted if g['seed'] == seed) for seed in paired},
                              model_lethal_executed=sum(s.get('executed_to_win', False) for g in counted
                                                       for s in g['lethal_searches'] if s['model']),
                              both_sides_guard=dict(guard))
    write(output / 'comparison.json', dict(paired_seeds=paired, planned_games=len(cases),
                                          standings=standings, games=games))
    if len(paired) < 2:
        raise RuntimeError('Fewer than two fully comparable seed blocks')
    print('standings', {arm: v['outcomes'] for arm, v in standings.items()}, flush=True)


def run(args):
    torch.set_num_threads(1)
    torch.manual_seed(1123)
    card_class = args.card_class
    target = args.output or (DK_OUT if card_class=='deathknight' else OUT)
    deck = freeze(target, card_class)[f'{card_class}_deck']
    sft = target / 'sft' / f"{card_class}-{deck['fingerprint']}" / 'best.pt'
    scenarios = DK_EVALUATION if card_class=='deathknight' else dict(zip(EVAL_SEEDS,(MAGE,DH,DK)))
    train_seed = 743230 if card_class=='deathknight' else TRAIN_SEED
    output = target / 'ppo'
    paths = {'sft': sft, 'value_checkpoint': TEACHER, 'bridge': args.bridge, 'mage': MAGE, 'dh': DH, 'dk': DK}
    config = dict(inputs={k: {'path': str(p), 'sha256': sha256(p.read_bytes()).hexdigest()}
                          for k, p in paths.items()},
                  updates=args.updates, games_per_update=6, ppo_epochs=2, train_seed=train_seed,
                  evaluation_seeds=list(scenarios), terminal_rewards=REWARDS,
                  target='terminal outcome for both; only initial value-network weights differ',
                  train_tools=False, evaluation_tools=dict(lethal=True, public_next_turn_guard=True,
                                                           both_actors=True, lethal_ms=100, guard_probes=16))
    config_path = output / 'config.json'
    if config_path.exists():
        if read(config_path) != config:
            raise ValueError('Existing PPO run has a different protocol; use another run directory')
    else:
        write(config_path, config)
    if card_class=='deathknight':
        write(output/'evaluation-scenarios.json', {seed:str(path) for seed,path in scenarios.items()})
    checkpoints = train_ppo(output, sft, args.bridge, args.updates, train_seed=train_seed)
    compare(output, {'sft': sft, **checkpoints}, args.bridge, scenarios=scenarios)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--bridge', type=Path, default=DLL)
    parser.add_argument('--updates', type=int, default=4)
    parser.add_argument('--class', dest='card_class', choices=('mage','deathknight'), default='mage')
    run(parser.parse_args())
