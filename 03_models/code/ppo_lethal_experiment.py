"""Run local PPO-Clip and a seat-swapped lethal-search ablation."""

import argparse
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
from time import monotonic

import torch
from torch import nn
from torch.distributions import Categorical
from torch.nn import functional as F

from deck_policy import PolicyRunner, collate, encode
from play_burn_mage import play


REWARDS = {'WON': 1, 'LOST': -1, 'TIED': 0}
CONDITIONS = {
    'imitation_off': (False, False),
    'imitation_on': (False, True),
    'ppo_off': (True, False),
    'ppo_on': (True, True),
}


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')


class Sampler:
    def __init__(self, runner, critic, seed):
        self.runner = runner
        self.critic = critic
        self.deck = runner.deck
        self.rng = torch.Generator().manual_seed(seed)
        self.rows = []

    @torch.no_grad()
    def engine_decision(self, observation):
        features = encode(observation['input'], self.runner.vocab)
        batch = collate([features], 'cpu')
        logits, context = self.runner.model(batch, return_context=True)
        distribution = Categorical(logits=logits[0])
        index = int(torch.multinomial(distribution.probs, 1, generator=self.rng))
        if int(features['mask'].sum()) > 1:
            self.rows.append((features, index, float(distribution.logits[index]), float(self.critic(context)[0, 0])))
        return {'action_index': index, 'handle': observation['turn_layer']['handles'][index]}


def ppo_update(model, critic, optimizer, rollout, epochs, seed, *, value_inputs=None):
    features, chosen, old_logps, old_values, returns = zip(*rollout)
    chosen = torch.tensor(chosen)
    old_logps = torch.tensor(old_logps)
    returns = torch.tensor(returns, dtype=torch.float32)
    # Episodic terminal return, gamma=1 and GAE lambda=1. Every sampled
    # action gets its own state-value baseline, including opening hands.
    advantages = returns - torch.tensor(old_values)
    advantages = (advantages - advantages.mean()) / advantages.std(unbiased=False).clamp_min(1e-6)
    rng = torch.Generator().manual_seed(seed)
    stats = Counter()
    for _ in range(epochs):
        order = torch.randperm(len(rollout), generator=rng)
        for indices in order.split(32):
            batch = collate([features[i] for i in indices.tolist()], 'cpu')
            logits, context = model(batch, return_context=True)
            dist = Categorical(logits=logits)
            log_ratio = dist.log_prob(chosen[indices]) - old_logps[indices]
            ratio = log_ratio.exp()
            advantage = advantages[indices]
            policy_loss = -torch.minimum(ratio * advantage, ratio.clamp(0.8, 1.2) * advantage).mean()
            critic_input = value_inputs[indices] if value_inputs is not None else context.detach()
            value_loss = F.mse_loss(critic(critic_input).squeeze(-1), returns[indices])
            loss = policy_loss + 0.5 * value_loss - 0.005 * dist.entropy().mean()
            if not torch.isfinite(loss):
                raise RuntimeError('Non-finite PPO loss')
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_([*model.parameters(), *critic.parameters()], 0.5, error_if_nonfinite=True)
            optimizer.step()
            stats.update(steps=1, policy_loss=float(policy_loss.detach()), value_loss=float(value_loss.detach()),
                         approximate_kl=float((ratio.detach() - 1 - log_ratio.detach()).mean()),
                         clip_fraction=float(((ratio.detach() - 1).abs() > 0.2).float().mean()))
    return {k: v / stats['steps'] for k, v in stats.items() if k != 'steps'} | {'gradient_steps': stats['steps']}


class Trace:
    def __init__(self, target):
        self.target = target
        self.last = None

    def write(self, line):
        self.last = line
        self.target.write(line)


def run(args):
    start = monotonic()
    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    base = PolicyRunner(args.checkpoint)
    agent = PolicyRunner(args.checkpoint)
    original = torch.load(args.checkpoint, map_location='cpu', weights_only=True)
    # Keep dropout disabled during both rollout and optimization so the
    # importance ratio compares the same policy distribution.
    critic = nn.Linear(original['model_config']['dim'], 1)
    nn.init.zeros_(critic.weight)
    nn.init.zeros_(critic.bias)
    optimizer = torch.optim.Adam([{'params': agent.model.parameters(), 'lr': 3e-5},
                                  {'params': critic.parameters(), 'lr': 3e-4}])
    args.output.mkdir(parents=True, exist_ok=False)
    write(args.output / 'config.json', {
        'class': base.deck['class_name'], 'checkpoint': str(args.checkpoint.resolve()),
        'checkpoint_sha256': hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
        'bridge_sha256': hashlib.sha256(args.bridge_dll.read_bytes()).hexdigest(),
        'training_seed_start': args.seed, 'evaluation_seeds': args.eval_seeds,
        'updates': args.updates, 'games_per_update': args.games, 'ppo_epochs': args.epochs,
        'training_opponent': 'frozen imitation, greedy', 'training_lethal_search': False,
        'evaluation_opponent': 'frozen imitation, greedy, no lethal search',
        'lethal_max_ms': args.lethal_ms, 'terminal_rewards': REWARDS,
        'clip': 0.2, 'policy_lr': 3e-5, 'critic_lr': 3e-4, 'gamma': 1, 'gae_lambda': 1,
    })
    progress = []
    with (args.output / 'rollouts.jsonl').open('w', encoding='utf-8', buffering=1) as trace:
        for update in range(args.updates):
            rows = []
            games = []
            failures = []
            wins = Counter()
            for i in range(args.games + 4):
                if len(games) == args.games:
                    break
                seed, seat = args.seed + update * 100 + i // 2, i % 2
                if seed in args.eval_seeds:
                    raise ValueError('Rollout and evaluation seeds must be disjoint')
                sampler = Sampler(agent, critic, 100 * seed + seat)
                tagged = Trace(trace)
                try:
                    result = play(sampler, seed, seat, args.max_steps, tagged, opponent_policy=base,
                                  bridge_dll=args.bridge_dll, auto_rank_tools=False)
                except (RuntimeError, ValueError) as exc:
                    failures.append({'seed': seed, 'seat': seat + 1, 'error': str(exc), 'last_action': tagged.last})
                    print('rollout rejected', update + 1, seed, seat + 1, str(exc), flush=True)
                    continue
                outcome = result['model_result']
                rows.extend((*row, REWARDS[outcome]) for row in sampler.rows)
                wins[outcome] += 1
                games.append(result)
                print('rollout', update + 1, seed, seat + 1, outcome, len(sampler.rows), flush=True)
            if not rows or len(games) < 2:
                write(args.output / 'rollout-failures.json', failures)
                raise RuntimeError('Insufficient completed on-policy rollouts')
            metrics = ppo_update(agent.model, critic, optimizer, rows, args.epochs, args.seed + update)
            progress.append({'update': update + 1, 'results': wins, 'decisions': len(rows),
                             'games': games, 'failures': failures, **metrics})
            write(args.output / 'training.json', progress)
            torch.save(dict(original, model=agent.model.state_dict(), ppo_updates=update + 1),
                       args.output / 'ppo.pt')
            print('ppo update', update + 1, len(rows), metrics, flush=True)

    # Reload the artifact through the normal policy runner used by the local game.
    tuned = PolicyRunner(args.output / 'ppo.pt')
    outcomes = {name: [] for name in CONDITIONS}
    with ExitStack() as stack:
        logs = {name: stack.enter_context((args.output / f'{name}.jsonl').open('w', encoding='utf-8'))
                for name in CONDITIONS}
        # Keep the same setup and frozen opponent for every paired condition.
        for seed in args.eval_seeds:
            for seat in range(2):
                for label, (ppo, lethal) in CONDITIONS.items():
                    tagged = Trace(logs[label])
                    try:
                        result = play(tuned if ppo else base, seed, seat, args.max_steps, tagged,
                                      opponent_policy=base, lethal=lethal, lethal_max_ms=args.lethal_ms,
                                      bridge_dll=args.bridge_dll, auto_rank_tools=False)
                    except (RuntimeError, ValueError) as exc:
                        result = {'seed': seed, 'model_seat': seat + 1, 'error': str(exc), 'last_action': tagged.last}
                    logs[label].flush()
                    outcomes[label].append(result)
                    write(args.output / 'evaluation.json', outcomes)
                    print('evaluation', label, seed, seat + 1, result.get('model_result', result.get('error')), flush=True)
    print('complete', round(monotonic() - start, 1), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint', type=Path, required=True)
    parser.add_argument('--bridge-dll', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--eval-seeds', type=int, nargs='+', default=[1122, 1123, 2402])
    parser.add_argument('--updates', type=int, default=3)
    parser.add_argument('--games', type=int, default=6)
    parser.add_argument('--epochs', type=int, default=3)
    parser.add_argument('--max-steps', type=int, default=650)
    parser.add_argument('--lethal-ms', type=int, default=1000)
    parser.add_argument('--threads', type=int, default=3)
    args = parser.parse_args()
    if args.games < 2 or args.games % 2 or not 1 <= args.updates or not 1 <= args.epochs:
        parser.error('Use at least one update and epoch and an even number of games')
    run(args)
