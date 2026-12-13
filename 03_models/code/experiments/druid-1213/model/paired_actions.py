"""Compare two or three saved policies on exact same NEW Top-1k 37.2.2 matches.
Models are never fit here. Reads local frozen split only. Never uses the historical evaluation data."""
from pathlib import Path
from collections import Counter
import argparse,hashlib,json,math,sys,torch,numpy as np
import deck_policy as P
import export_bc as E
from prepare_specialist import is_test,eligible
from export_bc import WORK,HERE,SS,read,write,sha,aliases
sys.path.append(str(SS))

def frozen_rows(run):
    file=run/'split.json'
    stamp=read(run/'verified.json')
    if sha(file)!=stamp['frozen_sha256']:raise ValueError('Local membership changed after export')
    games=read(file)['replays']
    tests=[g for g in games if g['split']=='test']
    others=[g for g in games if g['split']=='train']
    if not tests or len(tests)+len(others)!=len(games):raise ValueError('Incomplete split')
    testkeys=set().union(*(aliases(g) for g in tests))
    if testkeys & set().union(*(aliases(g) for g in others)):raise ValueError('Split overlap')
    if any((g['split']=='test')!=is_test(g['match_key']) for g in games):raise ValueError('Assignment was changed')
    clean,stamp2=eligible(file)
    if len(clean)!=len(games):raise ValueError('Eligibility changed, cannot use unseen test records')
    if any(g['samples_digest']!=x['samples_digest'] for g,x in zip(games,clean)):
        raise ValueError('Replay inputs changed since split')
    return tests

def load_model(path,scope,digest):
    report=read(path.with_name('metrics.json'))
    if (report.get('smoke') or report['scope']!=scope or report['pack_sha256']!=digest or
        report['checkpoint_sha256']!=sha(path) or report['test_used'] is not False):
        raise ValueError('Weights not from the frozen '+scope+' run')
    return P.PolicyRunner(path,device='cpu'),report

@torch.inference_mode()
def predict(policy,rows):
    b=P.collate(rows,'cpu')
    logits=policy.model(b).log_softmax(-1)
    pred=logits.argmax(-1)
    out=[]
    for i,r in enumerate(rows):
        y=r['label']
        if not torch.isfinite(logits[i,y]):raise ValueError('Non-finite NLL')
        selected=r['selected']
        hits,total=0,0
        if int(r['kinds'][y])==P.KINDS.index('mulligan'):
            cards=set().union(*(set(k) for k in selected))
            total=len(cards)
            hits=total-len(set(selected[int(pred[i])])^set(selected[y]))
        out.append(dict(choice=int(pred[i]),hit=int(pred[i]==y),top3=int((logits[i].topk(min(logits.size(1),3)).indices==y).any()),
                        nll=float(-logits[i,y]),keep_hits=hits,keep_total=total))
    return out

def compare(rows):
    if not rows:return {'decisions':0,'matches':0}
    games=sorted(set(r['game'] for r in rows))
    names=[k for k in ['general','mixed','specialist'] if k in rows[0]]
    result=dict(decisions=len(rows),matches=len(games),all_agree=sum(len({r[k]['choice'] for k in names})==1 for r in rows),
                uniform_top1=float(np.mean([1/r['candidates'] for r in rows])))
    for name in names:
        selected=[r[name] for r in rows]
        total=sum(r['keep_total'] for r in selected)
        result[name]=dict(top1=float(np.mean([r['hit'] for r in selected])),top3=float(np.mean([r['top3'] for r in selected])),
                          nll=float(np.mean([r['nll'] for r in selected])),mulligan_per_card=sum(r['keep_hits'] for r in selected)/total if total else None)
    result['pairs']={}
    for idx,left in enumerate(names):
        for right in names[:idx]:
            pair=result['pairs'][left+'_minus_'+right]=dict(
                agree=sum(r[left]['choice']==r[right]['choice'] for r in rows),
                left_only_correct=sum(r[left]['hit'] and not r[right]['hit'] for r in rows),
                right_only_correct=sum(r[right]['hit'] and not r[left]['hit'] for r in rows))
            groups=np.zeros((len(games),2));index={v:i for i,v in enumerate(games)}
            for r in rows:groups[index[r['game']]] += (r[left]['hit']-r[right]['hit'],1)
            pair['top1_diff']=float(groups[:,0].sum()/groups[:,1].sum())
            if len(games)>=5:
                rng=np.random.default_rng(1213)
                sm=groups[rng.integers(0,len(games),(5000,len(games)))].sum(axis=1)
                pair['paired_match_bootstrap_95']=np.quantile(sm[:,0]/sm[:,1],[.025,.975]).tolist()
    return result

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--general',type=Path,required=True)
    a.add_argument('--specialist',type=Path,required=True)
    a.add_argument('--mixed',type=Path)
    a.add_argument('--mixed-pack',type=Path,default=HERE/'joint-pack')
    a.add_argument('--general-pack',type=Path,default=HERE/'general-pack')
    a.add_argument('--run',type=Path,default=HERE/'split-local')
    a.add_argument('--out',type=Path,default=HERE/'comparison-local')
    args=a.parse_args()
    if not args.out.resolve().is_relative_to(WORK):raise ValueError('Local D: destination only')
    if (args.out/'paired.json').exists():raise FileExistsError('Results already exist in this folder')
    torch.set_num_threads(2)
    tests=frozen_rows(args.run)
    models={};training={}
    general_sha=sha(args.general_pack/'meta.json')
    specialist_sha=read(args.run/'verified.json')['pack_sha256']
    jobs=[('general',args.general,general_sha),('specialist',args.specialist,specialist_sha)]
    if args.mixed:
        meta=read(args.mixed_pack/'meta.json')
        if meta.get('parent_sha256')!={'general':general_sha,'specialist':specialist_sha}:
            raise ValueError('Combined run must use this exact pair of source packs')
        jobs.append(('mixed',args.mixed,sha(args.mixed_pack/'meta.json')))
    for key,path,digest in jobs:
        models[key],report=load_model(path,'general' if key=='mixed' else key,digest)
        training[key]={k:report[k] for k in ('checkpoint_sha256','pack_sha256','config','best_epoch','seed','train_decisions')}
    if any(m['config']!=training['general']['config'] or m['seed']!=training['general']['seed'] for m in training.values()):
        raise ValueError('Model structures differ')
    details=[];filtered=Counter();buffer={k:[] for k in models}
    coverage={k:Counter() for k in models}
    unseen={k:Counter() for k in models}
    def flush():
        size=len(buffer['general'])
        if not size:return
        for name,model in models.items():
            preds=predict(model,buffer[name]);buffer[name].clear()
            for d,p in zip(details[-size:],preds):d[name]=p
    for j,g in enumerate(tests):
        for name,model in models.items():
            for c in g['known_deck']:
                coverage[name]['slots']+=c['count']
                if 'card:'+P.card_id(c['id']) not in model.vocab:
                    unseen[name][c['id']]+=c['count']
                    coverage[name]['unknown_slots']+=c['count']
        for inp,y,evidence in E.game_rows(g,{},filtered,with_evidence=True):
            try:enc={k:P.encode(inp,v.vocab,y,consequences=True) for k,v in models.items()}
            except (KeyError,TypeError,ValueError):
                filtered['all_skipped_input_issue']+=1;continue
            kind=inp['legal_actions'][y]['kind']
            phase='mulligan' if kind=='mulligan' else 'verified_choice' if kind=='choose' else 'ordinary'
            visible_seal=any(e.get('owner')=='self' and e.get('zone') in ('hand','offer')
                and e.get('identityKnown') and e.get('id')=='BE_EVENT_106' for e in inp['context']['entities'])
            family=None
            if phase=='verified_choice':
                offered=sorted(e.get('id','') for e in inp['context']['entities'] if e.get('zone')=='offer')
                if offered==['BE_013t1','BE_013t2','BE_013t3','BE_013t4']:family='cthun_four'
                elif offered and all(k.startswith('TLC_100t') for k in offered):family='elise_parts'
                else:family='other_verified_choice'
            details.append(dict(game=j,phase=phase,action=kind,target=y,candidates=int(enc['general']['mask'].sum()),
                                visible_seal=visible_seal,offer_family=family,evidence='restored' if evidence['restored'] else 'original',event=evidence['event']))
            for k,ex in enc.items():buffer[k].append(ex)
            if len(buffer['general'])>=48:flush()
    flush()
    if not details:raise ValueError('No comparable samples')
    report=dict(training=training,test_matches=len(tests),old_holdout_used=False,filtered=dict(filtered),
                deck_slots=coverage,unseen_slot_ids=unseen,
                by_offer_family={k:compare([r for r in details if r['offer_family']==k]) for k in ['cthun_four','elise_parts','other_verified_choice']},
                by_evidence={k:compare([r for r in details if r['evidence']==k]) for k in ['original','restored']},
                seal_in_hand_or_offer=compare([r for r in details if r['visible_seal']]),
                other_decisions=compare([r for r in details if not r['visible_seal']]),
                group_count='independent matches',definition='Top-1 exact human action, not win rate. Choices include verified single-pick offers, not necessarily Discover.',
                all=compare(details),by_phase={key:compare([r for r in details if r['phase']==key]) for key in ['mulligan','ordinary','verified_choice']},
                by_target_kind={key:compare([r for r in details if r['action']==key]) for key in sorted(set(r['action'] for r in details))},
                anchor_in_vocab={k:{card:('card:'+card in v.vocab) for card in ['BE_013','BE_EVENT_106']} for k,v in models.items()})
    args.out.mkdir(parents=True,exist_ok=True)
    write(args.out/'paired-rows.json',details)
    write(args.out/'local-event-index.json',[dict(game=i,replay_id=g['replay_id']) for i,g in enumerate(tests)])
    write(args.out/'paired.json',report)
    print(json.dumps({k:report[k] for k in ['all','by_phase','filtered']},indent=2))
if __name__=='__main__':main()
