"""Synthetic-search warm start. Keep the same general policy as KL reference throughout.
The PPO sampler never sees the synthetic teacher labels. CPU inference, CUDA updates.
"""
import gzip,json,os,random,math,time,sys
from collections import Counter
from pathlib import Path
import pilot as p
import torch
from torch import nn
from torch.nn import functional as F
def split_data(path,run):
    data=json.loads(gzip.decompress(path.read_bytes()))
    cfg=data['cfg']
    assert cfg['source']=='synthetic_teacher_only'
    assert cfg['parent_sha256']==p.digest(p.ROOT/'general.pt') and cfg['encoder']==p.digest(p.ROOT/'deck_policy.py')
    assert run.slug=='warlock_face' and run.info['weight']=='general.pt'
    assert run.policy.model.consequences=='enabled'
    for k in ['train','validation']:
        assert len(data[k])==cfg['counts'][k+'_rows']
        for row in data[k]:
            for key in ('nums','action_nums','consequences','refs','kinds','mask'):
                row[key]=torch.tensor(row[key],dtype=torch.float32 if key in ('nums','action_nums','consequences') else torch.bool if key=='mask' else torch.long)
            assert row['mask'][row['label']] and int(row['mask'].sum())>1
    return data
@torch.no_grad()
def check(net,rows,dev):
    net.eval()
    stats={k:Counter() for k in ('all','changed','mulligan','action','choice')}
    for lo in range(0,len(rows),64):
        batch=rows[lo:lo+64]
        y=net(p.collate(batch,dev)).argmax(-1).tolist()
        for r,i in zip(batch,y):
            keys=['all',r['phase']]+(['changed'] if r['changed'] else [])
            for key in keys:
                stats[key].update(n=1,correct=int(i==r['label']))
    return {k:dict(x) for k,x in stats.items()}
def prepare(run,specs,out,smoke=False):
    dev='cpu' if smoke else 'cuda'
    if not smoke:assert torch.cuda.is_available()
    torch.backends.cuda.matmul.allow_tf32=False
    device=torch.cuda.get_device_name(0) if dev=='cuda' else 'cpu'
    print('teacher update on',device,flush=True)
    start=time.monotonic()
    data=split_data(p.ROOT/'face-teacher-v1.bin',run)
    train=data['train'];val=data['validation']
    if smoke:train=train[:128];val=val[:32]
    model=run.policy.model.to(dev)
    ref=run.reference.model.to(dev).eval(); ref.requires_grad_(False)
    run.critic=run.critic.to(dev)
    opt=torch.optim.AdamW(model.parameters(),lr=5e-5,weight_decay=.01)
    before=check(model,val,dev)
    losses=[];epochs=1 if smoke else 3
    torch.manual_seed(38121513)
    rng=torch.Generator().manual_seed(38121514)
    for epoch in range(epochs):
        accum=0.;n=0
        model.train()
        for ix in torch.randperm(len(train),generator=rng).split(64):
            rr=[train[j] for j in ix.tolist()]
            b=p.collate(rr,dev)
            w=torch.tensor([x['weight']for x in rr],device=dev)
            logits=model(b);l=logits.log_softmax(-1);safe=l.masked_fill(~b['mask'],0.)
            with torch.no_grad():ref_log=ref(b).log_softmax(-1).masked_fill(~b['mask'],0.)
            kl=(l.exp()*(safe-ref_log)).sum(-1)
            ce=F.cross_entropy(logits,b['labels'],reduction='none')
            loss=(w*ce).sum()/w.sum()+.08*kl.mean()
            if not loss.isfinite():raise FloatingPointError()
            opt.zero_grad(set_to_none=True);loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),.5,error_if_nonfinite=True)
            opt.step()
            n+=len(rr);accum+=float(loss.detach())*len(rr)
        losses.append(accum/n)
    after=check(model,val,dev)
    p.save_weights(out/'teacher-student.pt',dict(**{k:run.base[k] for k in p.FIELDS if k not in ('deck','model')},
        deck=run.info['deck'],model={k:v.detach().cpu() for k,v in model.state_dict().items()},
        training=dict(parent=run.parent_sha,method='synthetic_search_distillation',epochs=epochs,rows=len(train),human_games=0)))
    meta=dict(device=device,smoke=smoke,epochs=epochs,seconds=time.monotonic()-start,
        data=data['cfg'],data_sha256=p.digest(p.ROOT/'face-teacher-v1.bin'),losses=losses,
        before=before,after=after,student_sha256=p.digest(out/'teacher-student.pt'),
        ppo_kl_reference='original general.pt',ppo_kl_sha256=p.digest(p.ROOT/'general.pt'))
    run.student=meta['student_sha256']
    p.save_json(out/'student.json',meta)
    print('student',before['all'],after['all'],'changed',before['changed'],after['changed'],flush=True)
    run.optimizer=torch.optim.AdamW([dict(params=model.parameters(),lr=specs['policy_lr']),
                                    dict(params=run.critic.parameters(),lr=specs['value_lr'])],weight_decay=0.)
    run.dev=dev
    return run

def checkpoint(run,reference,stage):
    state=p.make_checkpoint(run,reference,stage)
    state['training'].update(method='search_student_then_ppo',parent='teacher-student.pt',
                             initial_sha256=run.student,reference_sha256=run.parent_sha)
    state['model']={k:v.detach().cpu() for k,v in state['model'].items()}
    return state
