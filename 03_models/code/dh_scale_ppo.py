"""Train a SoloStone specialist on fresh online games with the deployed tactical tools."""
import argparse
import inspect
from collections import Counter, defaultdict
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from queue import Empty, Queue
from threading import Thread, local
from time import perf_counter

import torch
from torch import nn

from deck_policy import PolicyRunner, collate
from play_burn_mage import Bridge, play, TurnGuard


REWARD = {'WON': 1., 'TIED': 0., 'LOST': -1.}
TOOLS = dict(lethal=True, opponent_lethal=True, turn_safety=True, opponent_turn_safety=True,
             auto_rank_tools=False, guard_max_probes=16, lethal_fixed_nodes=32, guard_fixed_nodes=32)
SNAPSHOT_BOUNDARY_FAULTS = (
    'Unsupported snapshot: in-flight legacy work is not quiescent.',
    'Legacy resolution scopes are in flight; only registered effect boundaries can be saved.',
    'Unsupported snapshot continuation:',
    'Invalid decision battlecry continuation.',
    'Effect requires a declared pool for its recipe, filter template and cost binding.',
)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def write_json(path, data):
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def save_tensor(path, data):
    tmp = path.with_suffix('.pt.tmp')
    torch.save(data, tmp)
    tmp.replace(path)


class Inference:
    """One inference thread batches concurrent environment requests of the same policy."""
    def __init__(self, runners, critic, device, workers, positional=False):
        self.runners = runners
        self.critic = critic
        self.device = device
        self.workers = workers
        self.positional = positional
        self.queue = Queue()
        self.calls = Counter()
        self.batches = Counter()
        self.thread = Thread(target=self.run, name='policy-inference', daemon=True)
        self.thread.start()

    def predict(self, name, features):
        result = Future()
        self.queue.put((name, features, result))
        return result.result()

    @torch.inference_mode()
    def run(self):
        while True:
            first = self.queue.get()
            if first is None:
                return
            requests = [first]
            # Bound the latency of a single environment even when other workers are in the engine.
            deadline = perf_counter() + 0.001
            while len(requests) < self.workers:
                try:
                    requests.append(self.queue.get(timeout=max(0, deadline - perf_counter())))
                except Empty:
                    break
            groups = defaultdict(list)
            for name, features, future in requests:
                groups[name].append((features, future))
            for name, group in groups.items():
                try:
                    batch = collate([features for features, _ in group], self.device)
                    logits, context = self.runners[name].model(batch, return_context=True)
                    logps = logits.log_softmax(-1).cpu()
                    values = [0.] * len(group)
                    if name == 'learner':
                        critic_input = (torch.tensor([row['ppo_position'] for row, _ in group], device=self.device)
                                        if self.positional else context)
                        values = self.critic(critic_input).flatten().tolist()
                    self.calls[name] += len(group)
                    self.batches[name] += 1
                    for (row, future), probabilities, value in zip(group, logps, values):
                        future.set_result((probabilities[:len(row['mask'])], value))
                except Exception as exc:
                    for _, future in group:
                        if not future.done():
                            future.set_exception(exc)

    def close(self):
        self.queue.put(None)
        self.thread.join()


class OnlinePolicy:
    def __init__(self, name, runner, server, seed):
        self.name = name
        self.encode = runner.encode
        self.deck = runner.deck
        self.server = server
        self.rng = torch.Generator().manual_seed(seed)
        self.pending = None
        self.rows = []
        self.commits = Counter()
        self.position = None

    def observe_position(self, state, owner):
        if self.server.positional:
            from train_match_value import frame
            self.position = frame(state, owner)

    def forward(self, observation, stochastic):
        row = self.encode(observation['input'])
        if self.name == 'learner' and self.server.positional:
            row['ppo_position'] = self.position
        logps, value = self.server.predict(self.name, row)
        legal = row['mask'].nonzero().flatten().tolist()
        ranking = sorted(legal, key=logps.tolist().__getitem__, reverse=True)
        if stochastic:
            index = int(torch.multinomial(logps.exp(), 1, generator=self.rng))
        else:
            index = ranking[0]
        decision = {'action_index': index, 'ranking': [{'action_index': i} for i in ranking]}
        if stochastic:
            self.pending = observation, row, index, float(logps[index]), value, decision
        return decision

    def engine_decision(self, observation):
        if self.name != 'learner':
            return self.forward(observation, False)
        if self.pending is not None:
            if self.pending[0] is observation:
                return self.pending[-1]
            raise RuntimeError('uncommitted real action, or preview routed to the sampling RNG')
        return self.forward(observation, True)

    def preview_decision(self, observation):
        return self.forward(observation, False)

    def committed(self, observation, index, decision_source):
        if self.name != 'learner':
            return
        self.commits['all'] += 1
        pending, self.pending = self.pending, None
        if decision_source != 'policy':
            self.commits[decision_source] += 1
            return
        if pending is None or pending[0] is not observation or pending[2] != index:
            raise RuntimeError('engine submitted a different action under policy attribution')
        _, row, _, logp, value, _ = pending
        if int(row['mask'].sum()) == 1:
            self.commits['single_legal'] += 1
            return
        self.rows.append((row, index, logp, value))
        self.commits['learned'] += 1
        self.commits['phase_' + observation['input']['context']['phase']] += 1
        self.commits['kind_' + observation['input']['legal_actions'][index]['kind']] += 1


class Environments:
    def __init__(self, dll, server, seed, max_steps):
        self.dll = dll
        self.server = server
        self.seed = seed
        self.max_steps = max_steps
        self.workers = local()
        self.bridges = Queue()

    def match(self, ordinal, name, seat, seed):
        start = perf_counter()
        errors = []
        for attempt in range(2):
            bridge = getattr(self.workers, 'bridge', None)
            learner = OnlinePolicy('learner', self.server.runners['learner'], self.server, seed * 2 + seat)
            enemy = OnlinePolicy(name, self.server.runners[name], self.server, 0)
            try:
                if bridge is None:
                    bridge = self.workers.bridge = Bridge(self.dll, timeout=90)
                    self.bridges.put(bridge)
                result = play(learner, seed, seat, self.max_steps, None, opponent_policy=enemy,
                              bridge_instance=bridge, mirror_decks=False, compact=True,
                              on_model_state=learner.observe_position, **TOOLS)
                if learner.pending is not None or learner.commits['all'] != sum(result['model_actions'].values()):
                    raise RuntimeError('PPO requires post-submit policy hooks for every learner action')
                reward = REWARD[result['model_result']]
                receipt = dict(ordinal=ordinal, seed=seed, seat=seat, opponent=name, outcome=result['model_result'],
                               turns=result['turn'], engine_steps=result['actions'], commits=dict(learner.commits),
                               seconds=round(perf_counter()-start, 3), retry_errors=errors)
                return receipt, learner.rows, reward
            except (OSError, ValueError, KeyError, RuntimeError) as exc:
                errors.append(str(exc))
                if bridge is not None:
                    bridge.close()
                self.workers.bridge = None
        raise RuntimeError(f'game {ordinal} {name} seed {seed} seat {seat} failed twice: {errors}')

    def training_match(self, ordinal, name, seat):
        errors = []
        for offset in range(9):
            seed = self.seed + ordinal + offset * 1_000_000
            try:
                game, rows, reward = self.match(ordinal, name, seat, seed)
            except RuntimeError as exc:
                if not any(fault in str(exc) for fault in SNAPSHOT_BOUNDARY_FAULTS):
                    raise
                errors.append({'seed': seed, 'error': str(exc)})
                continue
            if errors:
                game['discarded_engine_faults'] = errors
            return game, rows, reward
        raise RuntimeError(f'No usable training episode for slot {ordinal}: {errors}')

    def close(self):
        while not self.bridges.empty():
            self.bridges.get().close()


def advantages(rows, reward, lam):
    next_value = 0.
    advantage = 0.
    steps = []
    for row, action, logp, value in reversed(rows):
        # Time advances between genuine learning decisions of this player; intervening
        # deterministic tool actions and the other player's actions belong to the environment.
        immediate = reward if not steps else 0.
        advantage = immediate + next_value - value + lam * advantage
        steps.append((row, action, logp, advantage, advantage + value))
        next_value = value
    return list(reversed(steps))


def optimize(model, critic, reference, optimizer, samples, args, step):
    features, chosen, old_logp, advantages_, returns = zip(*samples)
    device = args.device
    action = torch.tensor(chosen, device=device)
    old = torch.tensor(old_logp, device=device)
    adv = torch.tensor(advantages_, device=device)
    target = torch.tensor(returns, device=device)
    adv = (adv - adv.mean()) / adv.std(unbiased=False).clamp_min(1e-6)
    rng = torch.Generator().manual_seed(args.seed + step)
    totals = Counter()
    for _ in range(args.epochs):
        for indices in torch.randperm(len(samples), generator=rng).split(args.minibatch):
            ids = indices.tolist()
            ix = indices.to(device)
            b = collate([features[i] for i in ids], device)
            logits, context = model(b, return_context=True)
            logps = logits.log_softmax(-1)
            probs = logps.exp()
            legal_logps = logps.masked_fill(~b['mask'], 0.)
            entropy = -(probs * legal_logps).sum(-1).mean()
            diff = logps.gather(1, action[ix, None]).flatten() - old[ix]
            ratio = diff.exp()
            policy = -torch.minimum(ratio * adv[ix], ratio.clamp(0.8, 1.2) * adv[ix]).mean()
            # Keep critic regression from rewriting the policy encoder independently of PPO.
            critic_input = (torch.tensor([features[i]['ppo_position'] for i in ids], device=device)
                            if getattr(args, 'position_teacher', None) else context.detach())
            value = nn.functional.mse_loss(critic(critic_input).flatten(), target[ix])
            kl = logits.new_zeros(())
            if args.reference_kl > 0:
                with torch.no_grad():
                    ref = reference(b).log_softmax(-1).masked_fill(~b['mask'], 0.)
                kl = (probs * (legal_logps - ref)).sum(-1).mean()
            loss = policy + 0.5 * value - args.entropy * entropy + args.reference_kl * kl
            if not loss.isfinite():
                raise RuntimeError('non-finite PPO loss')
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_([*model.parameters(), *critic.parameters()], .5, error_if_nonfinite=True)
            optimizer.step()
            totals.update(steps=1, policy_loss=float(policy.detach()), value_loss=float(value.detach()),
                          entropy=float(entropy.detach()), reference_kl=float(kl.detach()),
                          old_kl=float((ratio.detach() - 1 - diff.detach()).mean()),
                          clip_fraction=float((ratio.detach().sub(1).abs() > .2).float().mean()))
    return {k: v / totals['steps'] for k, v in totals.items() if k != 'steps'} | {'gradient_steps': totals['steps']}


def args_from_cli():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint', required=True, type=Path)
    p.add_argument('--bridge', required=True, type=Path)
    p.add_argument('--opponent', required=True, action='append', metavar='NAME=CHECKPOINT')
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--games', type=int, default=4096)
    p.add_argument('--rollout-batch', type=int, default=32)
    p.add_argument('--workers', type=int, default=6)
    p.add_argument('--minibatch', type=int, default=48)
    p.add_argument('--max-steps', type=int, default=750)
    p.add_argument('--device', choices=['cpu','cuda'], default='cuda')
    p.add_argument('--seed', type=int, default=17301000)
    p.add_argument('--epochs', type=int, default=2)
    p.add_argument('--lr', type=float, default=3e-5)
    p.add_argument('--critic-lr', type=float, default=3e-4)
    p.add_argument('--reference-kl', type=float, default=.02)
    p.add_argument('--entropy', type=float, default=.003)
    p.add_argument('--gae-lambda', type=float, default=.95)
    args = p.parse_args()
    if min(args.games, args.workers, args.minibatch, args.epochs, args.rollout_batch, args.max_steps) < 1:
        p.error('Counts must be positive')
    if args.games % args.rollout_batch or args.games + args.seed >= 2**31 or args.seed < 0:
        p.error('Use a whole number of rollout batches and nonnegative int32 game seeds')
    if not 0 <= args.gae_lambda <= 1 or min(args.lr, args.critic_lr) <= 0 or min(args.reference_kl,args.entropy) < 0:
        p.error('Invalid optimizer parameters')
    paths = {}
    for opponent in args.opponent:
        name, sep, path = opponent.partition('=')
        if not sep or not name or not path or name in paths or name == 'learner':
            p.error('Opponent must have a unique name and a checkpoint path')
        paths[name] = Path(path)
    args.opponent = paths
    return args


def train(args, *, retry_only_previous_source=None):
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    if args.device == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('CUDA was requested but is unavailable')
    out = args.output
    out.mkdir(exist_ok=True, parents=True)
    teacher = getattr(args, 'position_teacher', None)
    protocol = {k: v for k, v in vars(args).items()
                if k not in ('games','output','checkpoint','bridge','opponent','position_teacher')}
    if teacher:
        protocol['position_teacher_sha256'] = digest(teacher)
    protocol.update(schema=1, checkpoint=digest(args.checkpoint), bridge=digest(args.bridge),
                    opponent_order=list(args.opponent), opponents={n: digest(p) for n,p in args.opponent.items()},
                    tools=TOOLS, protocol_files={f.__name__: digest(Path(inspect.getfile(f))) for f in (
                        train, play, TurnGuard, PolicyRunner)}, reward=REWARD)
    protocol_path = out / 'protocol.json'
    compatible = None
    if retry_only_previous_source:
        compatible = deepcopy(protocol)
        compatible['protocol_files']['train'] = retry_only_previous_source
    prior_protocol = json.loads(protocol_path.read_text('utf-8')) if protocol_path.exists() else None
    if prior_protocol is not None and prior_protocol != protocol and prior_protocol != compatible:
        raise ValueError('Output folder belongs to a different training protocol')
    if not protocol_path.exists():
        if any(out.iterdir()):
            raise ValueError('Expected an empty output folder or an existing protocol')
        write_json(protocol_path, protocol)
    original = torch.load(args.checkpoint, map_location='cpu', weights_only=True)
    actor = PolicyRunner(args.checkpoint, device=args.device)
    if not actor.supports_mulligan:
        raise ValueError('Expected a checkpoint with mulligan support')
    reference = deepcopy(actor.model).eval().requires_grad_(False) if args.reference_kl else None
    if teacher:
        from burn_mage_transfer_ppo import PositionCritic
        state = torch.load(teacher, map_location='cpu', weights_only=True)
        critic = PositionCritic(state, args.warm_critic).to(args.device)
    else:
        critic = nn.Linear(actor.model.embedding.embedding_dim, 1, device=args.device)
        nn.init.zeros_(critic.weight)
        nn.init.zeros_(critic.bias)
    optimizer = torch.optim.Adam([{'params': actor.model.parameters(), 'lr': args.lr},
                                  {'params': critic.parameters(), 'lr': args.critic_lr}])
    latest = out / 'latest.pt'
    start_game = 0
    elapsed = 0.
    decisions = 0
    if latest.exists():
        resumed = torch.load(latest, map_location='cpu', weights_only=True)
        if resumed['scale_protocol'] != protocol and resumed['scale_protocol'] != compatible:
            raise ValueError('Checkpoint protocol differs from output manifest')
        if prior_protocol == compatible and compatible is not None:
            migration = dict(previous=compatible['protocol_files']['train'],
                current=protocol['protocol_files']['train'], games=resumed['scale_games'],
                reason='Allow replacement only for known unrecoverable legacy snapshot errors')
            previous = out/'retry-source-migration.json'
            if previous.exists():
                old = json.loads(previous.read_text('utf-8'))
                write_json(out/f'retry-source-migration-{old["games"]}.json', old)
            write_json(previous, migration)
            write_json(protocol_path, protocol)
        actor.model.load_state_dict(resumed['model'])
        critic.load_state_dict(resumed['scale_critic'])
        optimizer.load_state_dict(resumed['scale_optimizer'])
        start_game = resumed['scale_games']
        elapsed = resumed['scale_seconds']
        decisions = resumed['scale_decisions']
        # Repairs a checkpointed update whose JSON was not yet materialized when interrupted.
        write_json(out / f'update-{start_game:06d}.json', resumed['scale_receipt'])
        if (start_game in (128, 1024, 4096) or start_game == args.games) and not (out / f'policy-{start_game}.pt').exists():
            save_tensor(out / f'policy-{start_game}.pt', dict(original, model=actor.model.state_dict(),
                        scale_games=start_game, scale_protocol=protocol))
        del resumed
    if start_game >= args.games:
        print(f'Checkpoint already contains {start_game} games', flush=True)
        return
    runners = {name: PolicyRunner(p, device=args.device) for name, p in args.opponent.items()}
    runners['learner'] = actor
    opponent_names = list(args.opponent)
    start_clock = perf_counter()
    with ExitStack() as stack:
        server = Inference(runners, critic, args.device, args.workers, positional=bool(teacher))
        stack.callback(server.close)
        env = Environments(args.bridge.resolve(), server, args.seed, args.max_steps)
        stack.callback(env.close)
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=args.workers))
        for offset in range(start_game, args.games, args.rollout_batch):
            stop = offset + args.rollout_batch
            calls_before, batches_before = server.calls.copy(), server.batches.copy()
            batch_start = perf_counter()
            tasks = []
            for ordinal in range(offset, stop):
                name = opponent_names[ordinal % len(opponent_names)]
                seat = (ordinal + ordinal // len(opponent_names)) % 2 if len(opponent_names) % 2 == 0 else ordinal % 2
                tasks.append(pool.submit(env.training_match, ordinal, name, seat))
            games, samples = [], []
            for task in tasks:
                game, rows, reward = task.result()
                games.append(game)
                samples.extend(advantages(rows, reward, args.gae_lambda))
            if not samples:
                raise RuntimeError('No committed nontrivial policy decisions in this batch')
            rollout_seconds = perf_counter() - batch_start
            opt_start = perf_counter()
            metrics = optimize(actor.model, critic, reference, optimizer, samples, args, offset)
            update_seconds = perf_counter() - opt_start
            spent = elapsed + perf_counter() - start_clock
            decisions += len(samples)
            receipt = dict(games=games, completed=stop, decisions=len(samples), total_decisions=decisions,
                           outcomes=dict(Counter(g['outcome'] for g in games)), metrics=metrics,
                           discarded_engine_faults=sum(len(g.get('discarded_engine_faults', ())) for g in games),
                           rollout_seconds=rollout_seconds, update_seconds=update_seconds, total_seconds=spent,
                           games_per_hour=stop*3600/spent, inference_calls=dict(server.calls-calls_before),
                           inference_batches=dict(server.batches-batches_before))
            payload = dict(original, model=actor.model.state_dict(), scale_protocol=protocol, scale_games=stop,
                           scale_seconds=spent, scale_decisions=decisions, scale_critic=critic.state_dict(),
                           scale_optimizer=optimizer.state_dict(), scale_receipt=receipt)
            save_tensor(latest, payload)
            write_json(out / f'update-{stop:06d}.json', receipt)
            if stop in (128, 1024, 4096) or stop == args.games:
                save_tensor(out / f'policy-{stop}.pt', dict(original, model=actor.model.state_dict(), scale_games=stop,
                            scale_protocol=protocol))
            print(json.dumps({k:v for k,v in receipt.items() if k not in ('games','inference_calls','inference_batches')}),
                  flush=True)


if __name__ == '__main__':
    train(args_from_cli())
