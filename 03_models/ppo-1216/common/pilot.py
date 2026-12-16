"""CPU-only PPO pilot on terminal SoloStone games and a seeded paired holdout."""
import argparse
import atexit
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
import multiprocessing as mp
import os
from pathlib import Path
import random
from statistics import mean
import time
import traceback
from types import SimpleNamespace

os.environ.setdefault('OMP_NUM_THREADS', '1')
os.environ.setdefault('MKL_NUM_THREADS', '1')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
import torch
from torch import nn

import arena
from ai_contract import EngineSession
from deck_policy import PolicyRunner, collate

ROOT = Path(__file__).resolve().parent
REWARDS = {'WON': 1, 'TIED': 0, 'LOST': -1}
POINTS = {'WON': 1, 'TIED': .5, 'LOST': 0}
FIELDS = ('model', 'model_config', 'schema_version', 'deck', 'vocab', 'supports_mulligan')
arena.HERO['warlock'] = 'HERO_07'
STATE = SimpleNamespace(bridge=None, log=None)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def digest_data(value):
    return sha256(json.dumps(value, separators=(',', ':')).encode()).hexdigest()


def save_json(path, value):
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf8')
    tmp.replace(path)


def save_weights(path, value):
    tmp = path.with_suffix('.pt.tmp')
    torch.save(value, tmp)
    tmp.replace(path)


def load_weights(path):
    return torch.load(path, map_location='cpu', weights_only=True)


def close_bridge():
    if STATE.bridge is not None:
        STATE.bridge.close()
        STATE.bridge = None


def cleanup():
    close_bridge()
    if STATE.log is not None:
        STATE.log.close()


def setup_worker(runtime, work, specs):
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    STATE.runtime, STATE.work, STATE.specs = runtime, work, specs
    STATE.log = (work/f'bridge-{os.getpid()}.log').open('a', encoding='utf8')
    STATE.fixed = {}
    atexit.register(cleanup)


def fixed(slug):
    if slug not in STATE.fixed:
        info = STATE.specs['decks'][slug]
        runner = PolicyRunner(ROOT/info['weight'])
        STATE.fixed[slug] = bind(runner, info)
    return STATE.fixed[slug]


def bind(runner, info):
    return arena.bound(runner, info['deck']['class_name'], info['cards'])


@torch.inference_mode()
def game(learner, opponent, job, critic):
    if STATE.bridge is None:
        STATE.bridge = arena.Bridge(STATE.runtime, STATE.log)
    b = STATE.bridge
    order = [learner, opponent] if job['seat'] == 0 else [opponent, learner]
    state = b.send(dict(command='new', seed=job['seed'], decks=[x[1] for x in order]))
    actor_lookup = {p['entity']: i for i, p in enumerate(state['players'])}
    session = EngineSession(b)
    generator = torch.Generator().manual_seed(job['seed'] * 2 + job['seat'])
    rows, steps, first = [], 0, None
    phases, learned, kinds = Counter(), Counter(), Counter()
    opening = {}
    while not state['over']:
        if state['faulted'] or state.get('ruleset') != STATE.specs['ruleset']:
            raise ValueError('Engine fault or unexpected ruleset')
        if steps >= STATE.specs['max_steps']:
            raise ValueError('Step ceiling reached')
        actor = actor_lookup[state['current']]
        runner, _, known = order[actor]
        obs = session.observe(snapshot=state)
        if obs['turn_layer']['context_limitations']:
            raise ValueError(obs['turn_layer']['context_limitations'])
        inp = arena.project(obs['input'], known)
        ctx = inp['context']
        phase = ctx['phase']
        if phase == 'mulligan':
            opening.setdefault(actor, digest_data([c['id'] for c in ctx['entities']
                                                   if c['owner'] == 'self' and c['zone'] == 'hand']))
        elif first is None:
            first = actor_lookup[state['turnOwner']]
        active = actor == job['seat']
        if active:
            phases[phase] += 1
        if sum(inp['legal_mask']) == 1:
            action = inp['legal_mask'].index(True)
        else:
            row = runner.encode(inp)
            batch = collate([row], 'cpu')
            if active and critic is not None:
                raw, context = runner.model(batch, return_context=True)
                logp = raw[0].log_softmax(-1)
                action = int(torch.multinomial(logp.exp(), 1, generator=generator).item())
                rows.append((row, action, float(logp[action]), float(critic(context).item())))
                learned[phase] += 1
            else:
                action = int(runner.model(batch)[0].argmax().item())
        if not inp['legal_mask'][action]:
            raise ValueError('Policy selected an action outside the legal mask')
        if active:
            kinds[inp['legal_actions'][action]['kind']] += 1
        state = b.send(dict(command='act', revision=state['revision'], index=action))
        steps += 1
    end = [p['result'] for p in state['players']]
    if state['faulted'] or state.get('ruleset') != STATE.specs['ruleset'] or first is None:
        raise ValueError('Bad terminal state')
    if any(x not in POINTS for x in end) or sum(POINTS[x] for x in end) != 1:
        raise ValueError(f'Unrecognized terminal outcome {end}')
    if set(opening) != {0, 1}:
        raise ValueError(f'Missing actor-visible mulligan observations {opening.keys()}')
    receipt = dict(job, first=first, opening=[opening[0], opening[1]], steps=steps, turn=state['turn'],
                   result=end[job['seat']], phases=dict(phases), learned=dict(learned), kinds=dict(kinds))
    return receipt, rows


def make_value(dim):
    model = nn.Sequential(nn.Linear(dim, 64), nn.Tanh(), nn.Linear(64, 1))
    nn.init.zeros_(model[-1].weight)
    nn.init.zeros_(model[-1].bias)
    return model


def worker(task):
    slug, tag, snapshot, jobs = task
    policy = PolicyRunner(snapshot)
    learner = bind(policy, STATE.specs['decks'][slug])
    critic = None
    if tag.startswith('train'):
        payload = load_weights(snapshot)
        critic = make_value(payload['model_config']['dim'])
        critic.load_state_dict(payload['pilot_value'])
        critic.eval()
    games, faults, trajectories = [], [], []
    for job in jobs:
        try:
            a, rows = game(learner, fixed(job['opponent']), job, critic)
            games.append(a)
            if critic is not None:
                trajectories.append((a['result'], rows))
        except Exception:
            faults.append(dict(job, exception=traceback.format_exc(limit=4)))
            close_bridge()
    path = STATE.work/f'{slug}-{tag}-{jobs[0]["slot"]}.pt'
    if critic is not None:
        save_weights(path, trajectories)
    return games, faults, path


def gather(pool, slug, tag, snapshot, jobs, workers):
    shards = [jobs[i::workers] for i in range(min(workers, len(jobs)))]
    out = pool.map(worker, [(slug, tag, snapshot, group) for group in shards])
    results, faults, trajectories = [], [], []
    for games, failures, path in out:
        results.extend(games)
        faults.extend(failures)
        if path.exists():
            trajectories.extend(load_weights(path))
            path.unlink()
    return sorted(results, key=lambda r: r['slot']), sorted(faults, key=lambda r: r['slot']), trajectories


def advantages(episodes, lam):
    samples = []
    for result, rows in episodes:
        advantage, next_value = 0., 0.
        for i, (features, action, logp, value) in enumerate(reversed(rows)):
            reward = REWARDS[result] if i == 0 else 0.
            advantage = reward + next_value - value + lam * advantage
            samples.append((features, action, logp, advantage, advantage + value))
            next_value = value
    return samples


def optimize(policy, critic, reference, optimizer, episodes, specs, seed):
    samples = advantages(episodes, specs['gae'])
    if not samples:
        return {'decisions': 0, 'gradient_steps': 0}
    rows, actions, older, adv, targets = zip(*samples)
    actions, older, adv, targets = map(torch.tensor, (actions, older, adv, targets))
    adv = (adv - adv.mean()) / adv.std(unbiased=False).clamp_min(1e-6)
    generator = torch.Generator().manual_seed(seed)
    totals = Counter()
    model = policy.model
    model.eval()
    critic.eval()
    for _ in range(specs['epochs']):
        for indices in torch.randperm(len(samples), generator=generator).split(specs['minibatch']):
            b = collate([rows[i] for i in indices.tolist()], 'cpu')
            logits, context = model(b, return_context=True)
            logps = logits.log_softmax(-1)
            probs = logps.exp()
            safe_logps = logps.masked_fill(~b['mask'], 0.)
            with torch.no_grad():
                ref = reference.model(b).log_softmax(-1).masked_fill(~b['mask'], 0.)
            kl = (probs * (safe_logps - ref)).sum(-1).mean()
            entropy = -(probs * safe_logps).sum(-1).mean()
            d = logps.gather(1, actions[indices, None]).flatten() - older[indices]
            ratio = d.exp()
            clip = specs['clip']
            adv_i = adv[indices]
            policy_loss = -torch.minimum(ratio * adv_i, ratio.clamp(1-clip, 1+clip) * adv_i).mean()
            value_loss = nn.functional.mse_loss(critic(context.detach()).flatten(), targets[indices])
            loss = policy_loss + .5 * value_loss + specs['reference_kl'] * kl - specs['entropy'] * entropy
            if not loss.isfinite():
                raise ValueError('Non-finite PPO loss')
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_([*model.parameters(), *critic.parameters()], .5, error_if_nonfinite=True)
            optimizer.step()
            totals.update(gradient_steps=1, policy_loss=float(policy_loss.detach()), value_loss=float(value_loss.detach()),
                          entropy=float(entropy.detach()), reference_kl=float(kl.detach()),
                          approx_old_kl=float((ratio.detach() - 1 - d.detach()).mean()),
                          clip_fraction=float((ratio.detach().sub(1).abs() > clip).float().mean()))
    n = totals.pop('gradient_steps')
    return dict({k: v / n for k, v in totals.items()}, gradient_steps=n, decisions=len(samples))


def make_checkpoint(run, reference, stage):
    state = {k: reference[k] for k in FIELDS}
    state['model'] = run.policy.model.state_dict()
    state['deck'] = run.info['deck']
    state['training'] = dict(method='PPO', completed_games=run.completed, stage=stage,
                             parent=run.info['baseline'], initial_sha256=run.parent_sha,
                             terminal_rewards=REWARDS, tools_disabled=True)
    return state


def create_run(slug, specs, work):
    info = specs['decks'][slug]
    path = ROOT / info['weight']
    base = load_weights(path)
    policy = PolicyRunner(path)
    ref = PolicyRunner(path)
    torch.manual_seed(specs['training_seed_base'] + specs['train_decks'].index(slug))
    critic = make_value(base['model_config']['dim'])
    optimizer = torch.optim.AdamW([dict(params=policy.model.parameters(), lr=specs['policy_lr']),
                                   dict(params=critic.parameters(), lr=specs['value_lr'])], weight_decay=0.)
    return SimpleNamespace(slug=slug, info=info, policy=policy, reference=ref, base=base,
                           critic=critic, optimizer=optimizer, completed=0, faults=[], receipts=[],
                           updates=[], work=work, parent_sha=specs['weights'][info['weight']]['source_sha256'])


def train_stage(pool, run, specs, stage, out, workers):
    count = specs['games_by_stage'][stage]
    start = sum(specs['games_by_stage'][:stage])
    base_seed = specs['training_seed_base'] + 10000 * specs['train_decks'].index(run.slug)
    for block in range(0, count, specs['rollout_batch']):
        n = min(count-block, specs['rollout_batch'])
        snapshot = run.work / f'{run.slug}-rollout-{stage}-{block}.pt'
        payload = make_checkpoint(run, run.base, stage+1)
        payload['pilot_value'] = run.critic.state_dict()
        save_weights(snapshot, payload)
        first = start + block
        jobs = [dict(slot=i, seed=base_seed+i, seat=i%2,
                     opponent=specs['opponents'][(i//2)%len(specs['opponents'])]) for i in range(first, first+n)]
        receipts, faults, trajectories = gather(pool, run.slug, f'train-{stage}-{block}', snapshot, jobs, workers)
        snapshot.unlink()
        run.completed += len(receipts)
        run.receipts.extend(receipts)
        run.faults.extend(faults)
        metrics = optimize(run.policy, run.critic, run.reference, run.optimizer,
                           trajectories, specs, base_seed+first)
        run.updates.append(dict(metrics, game_slots=[first, first+n-1], accepted=len(receipts), discarded=len(faults)))
        checkpoint = out / f'{run.slug}-ppo.pt'
        save_weights(checkpoint, make_checkpoint(run, run.base, stage+1))
        progress = dict(
            slug=run.slug, baseline=run.info['baseline'], stage=stage+1, requested=sum(
                specs['games_by_stage'][:stage+1]), accepted=run.completed, updates=run.updates,
            phases=dict(sum((Counter(r['learned']) for r in run.receipts), Counter())),
            outcomes=dict(Counter(r['result'] for r in run.receipts)),
            receipts=run.receipts, faults=run.faults, checkpoint_sha256=digest(checkpoint),
        )
        save_json(out/f'{run.slug}-training.json', progress)
        print(run.slug, 'stage', stage + 1, 'accepted', run.completed, 'decisions',
              sum(progress['phases'].values()), 'faults', len(run.faults), flush=True)
        for fault in faults[:1]:
            print(fault['exception'], flush=True)


def stats(blocks):
    if not blocks:
        return dict(complete_pairs=0)
    deltas = []
    arms = {}
    for name in ('base', 'ppo'):
        games = [g for block in blocks for g in block if g['arm'] == name]
        arms[name] = dict(outcomes=dict(Counter(g['result'] for g in games)),
                          games=len(games), score=mean(POINTS[g['result']] for g in games))
    for block in blocks:
        deltas.append(sum((1 if g['arm'] == 'ppo' else -1)*POINTS[g['result']] for g in block)/2)
    generator = random.Random(40121500)
    estimates = sorted(mean(generator.choices(deltas, k=len(deltas))) for _ in range(5000))
    return dict(complete_pairs=len(blocks), arms=arms, ppo_minus_base=mean(deltas),
                bootstrap_95=[estimates[125], estimates[4874]])


def evaluate(pool, run, specs, out, workers):
    basepath = ROOT / run.info['weight']
    finalpath = out / f'{run.slug}-ppo.pt'
    base_seed = specs['evaluation_seed_base'] + 10000 * specs['train_decks'].index(run.slug)
    jobs = [dict(seed=base_seed+i, slot=i*2+seat, seat=seat,
                 opponent=specs['opponents'][i%len(specs['opponents'])])
            for i in range(specs['eval_pairs']) for seat in (0, 1)]
    results, telemetry = {}, {}
    for arm, path in [('base', basepath), ('ppo', finalpath)]:
        games, faults, _ = gather(pool, run.slug, 'eval-'+arm, path,
                                  [dict(job, arm=arm) for job in jobs], workers)
        results[arm] = {g['slot']: g for g in games}
        telemetry[arm] = dict(games=games, faults=faults, checkpoint_sha256=digest(path))
    counts, mismatches = [], []
    for i in range(specs['eval_pairs']):
        block = [results[arm].get(i*2+seat) for arm in ('base','ppo') for seat in (0,1)]
        if any(g is None for g in block):
            continue
        if any((block[j]['opening'], block[j]['first']) != (block[j+2]['opening'], block[j+2]['first'])
               for j in (0,1)):
            mismatches.append(block[0]['seed'])
            continue
        counts.append(block)
    save_json(out/f'{run.slug}-evaluation.json',
              dict(stats=stats(counts), per_opponent={name: stats([b for b in counts if b[0]['opponent']==name])
                                                      for name in specs['opponents']},
                   requested_pairs=specs['eval_pairs'], attempted_games=len(jobs)*2,
                   opening_mismatches=mismatches, telemetry=telemetry))
    print(run.slug, 'held-out results', stats(counts), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    started = time.monotonic()
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    specs = json.loads((ROOT/'five-protocol.json').read_text(encoding='utf8'))
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = out.parent / (out.name + '-ppo-work')
    work.mkdir(exist_ok=True)
    if args.smoke:
        specs.update(games_by_stage=[2], eval_pairs=1, epochs=1)
    save_json(out/'five-protocol.json', specs)
    runs = [create_run(slug, specs, work) for slug in specs['train_decks']]
    ctx = mp.get_context('spawn')
    with ProcessPoolExecutor(args.workers, mp_context=ctx, initializer=setup_worker,
                             initargs=(args.runtime.resolve(), work, specs)) as pool:
        for stage in range(len(specs['games_by_stage'])):
            for run in runs:
                train_stage(pool, run, specs, stage, out, args.workers)
                if stage == len(specs['games_by_stage']) - 1:
                    evaluate(pool, run, specs, out, args.workers)
    summary = {}
    for run in runs:
        evaluation = json.loads((out/f'{run.slug}-evaluation.json').read_text(encoding='utf8'))
        summary[run.slug] = dict(training_games=run.completed, faults=len(run.faults),
                                 learned_actions=sum(x['decisions'] for x in run.updates),
                                 updates=len(run.updates), paired=evaluation['stats'],
                                 unknown_cards=run.info['unknown_cards'])
    save_json(out/'receipt.json', dict(seconds=round(time.monotonic()-started, 3), workers=args.workers,
                                       torch_version=torch.__version__, summary=summary))
    print(json.dumps(summary, sort_keys=True), flush=True)


if __name__ == '__main__':
    main()
