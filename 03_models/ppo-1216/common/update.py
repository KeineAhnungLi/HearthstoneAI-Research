import torch
from torch import nn
from collections import Counter
from pilot import advantages,collate
def optimize(policy, critic, reference, optimizer, episodes, specs, seed, dev):
    samples = advantages(episodes, specs['gae'])
    if not samples:
        return {'decisions': 0, 'gradient_steps': 0}
    rows, actions, older, adv, targets = zip(*samples)
    actions, older, adv, targets = [torch.tensor(q,device=dev) for q in (actions, older, adv, targets)]
    adv = (adv - adv.mean()) / adv.std(unbiased=False).clamp_min(1e-6)
    generator = torch.Generator().manual_seed(seed)
    totals = Counter()
    model = policy.model
    model.eval()
    critic.eval()
    for _ in range(specs['epochs']):
        for indices in torch.randperm(len(samples), generator=generator).split(specs['minibatch']):
            b = collate([rows[i] for i in indices.tolist()], dev)
            indices = indices.to(dev)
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


