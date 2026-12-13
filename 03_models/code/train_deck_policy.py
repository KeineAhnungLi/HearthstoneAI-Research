"""Train one policy per most-represented standard Rogue/Shaman deck family.

Run from solostone: python train_deck_policy.py --output local/policies/run-name
No network access or engine mutation. Uses existing exported visible observations.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import random
from pathlib import Path
import time

import torch
from torch.nn import functional as F

from deck_policy import VERSION, DeckPolicy, PolicyRunner, build_vocab, collate, encode


def write_json(path, data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(path)


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def deck_overlap(left,right):
    a=Counter({c['cardId']:c['count'] for c in left});b=Counter({c['cardId']:c['count'] for c in right})
    return sum((a&b).values())/max(sum(a.values()),sum(b.values()))


def select_decks(index_path, overlap=0.8, classes=('shaman','rogue'), min_games=0):
    index=json.loads(Path(index_path).read_text('utf-8'));groups={};seen_views=set()
    for entry in sorted(index['replays'],key=lambda r:r.get('provider')!='hsreplay'):
        if entry.get('training_scope')!='standard':continue
        rid=entry['replay_id'];summary=json.loads((Path('local/replay-batch')/rid/'summary.json').read_text('utf-8'))
        source=summary.get('source',{});match_key=source.get('matchKey');recorder_key=source.get('recorderKey')
        view=(match_key,recorder_key) if match_key and recorder_key else ('source',summary.get('sourceSha256') or rid)
        if view in seen_views:continue
        seen_views.add(view)
        deck=summary.get('recordedDeck',[])
        if sum(c['count'] for c in deck) not in (20,30,40,50):continue
        signature=sorted((c['cardId'],c['count']) for c in deck)
        key=hashlib.sha256(json.dumps(signature).encode()).hexdigest()[:12]
        path=Path(entry['samples_path']);rows=[json.loads(line) for line in path.read_text('utf-8').splitlines() if line.strip()]
        heroes=Counter()
        for r in rows:
            c=r['input']['context'];p=next(p for p in c['players'] if p['side']=='self')
            h=next((e for e in c['entities'] if e['ref']==p.get('hero')),{}).get('id','')
            if h.startswith('HERO_'):heroes[h[:7]]+=1
        if not heroes:continue
        hero_prefix=heroes.most_common(1)[0][0]
        cls=entry.get('class_name') or {'HERO_01':'warrior','HERO_02':'shaman','HERO_03':'rogue','HERO_04':'paladin',
            'HERO_05':'hunter','HERO_06':'druid','HERO_07':'warlock','HERO_08':'mage','HERO_09':'priest','HERO_10':'demonhunter','HERO_11':'deathknight'}.get(hero_prefix)
        if not cls or classes and cls not in classes:continue
        g=groups.setdefault((cls,key),dict(class_name=cls,fingerprint=key,
            cards=[{k:c[k] for k in ('cardId','name','count')} for c in deck],games=[],raw_samples=0))
        g['games'].append(dict(replay_id=rid,samples_path=str(path),samples_sha256=digest(path),deck_fingerprint=key,
                               known_deck=[{'id':c['cardId'],'count':c['count']} for c in deck],
                               source_sha256=summary.get('sourceSha256') or rid,rows=rows))
        g['games'][-1]['match_key']=match_key or summary.get('sourceSha256') or rid
        g['raw_samples']+=len(rows)
    winners=[]
    for cls in sorted({g['class_name'] for g in groups.values()}):
        candidates=[g for g in groups.values() if g['class_name']==cls]
        if not candidates:raise ValueError('No standard deck found for '+cls)
        # A fixed anchor prevents transitive chains merging unrelated archetypes.
        families=[]
        for anchor in candidates:
            members=[g for g in candidates if deck_overlap(g['cards'],anchor['cards'])>=overlap]
            families.append((sum(g['raw_samples'] for g in members),anchor,members))
        eligible=[f for f in families if len({game['match_key'] for g in f[2] for game in g['games']})>=min_games]
        if eligible:families=eligible
        families.sort(key=lambda x:(-x[0],-x[1]['raw_samples'],x[1]['fingerprint']))
        count,anchor,members=families[0]
        winner={k:v for k,v in anchor.items() if k!='games'}
        winner.update(raw_samples=count,games=[game for g in members for game in g['games']],
            grouping='main-deck multiset overlap >= threshold to fixed representative; no transitive closure',
            overlap_threshold=overlap,variants=[dict(fingerprint=g['fingerprint'],games=len(g['games']),raw_samples=g['raw_samples'],
                overlap_to_representative=deck_overlap(g['cards'],anchor['cards']),cards=g['cards']) for g in members])
        winners.append(winner)
    return winners


def prepare(group, seed, fixed_partitions=None):
    # Same source replay may have more than one exported ID: keep just one.
    unique={};duplicates=[]
    for game in sorted(group['games'],key=lambda g:g['replay_id']):
        key=game['source_sha256']
        if key in unique:duplicates.append(game['replay_id'])
        else:unique[key]=game
    matches=defaultdict(list)
    for game in unique.values():matches[game.get('match_key') or game['source_sha256']].append(game)
    match_ids=list(matches);random.Random(seed).shuffle(match_ids)
    if len(match_ids)<8:raise ValueError('Too few independent games for three-way split')
    ntest=max(2,round(len(match_ids)*0.15));nval=ntest
    partition_ids={'train':match_ids[ntest+nval:],'validation':match_ids[ntest:ntest+nval],'test':match_ids[:ntest]}
    if fixed_partitions is not None:
        fixed_keys = [key for keys in fixed_partitions.values() for key in keys]
        if len(fixed_keys) != len(set(fixed_keys)) or set(fixed_keys) != set(matches):
            raise ValueError('Fixed partitions must cover each independent match exactly once')
        partition_ids = fixed_partitions
    parts={s:[g for key in keys for g in matches[key]] for s,keys in partition_ids.items()}
    manifest={'seed':seed,'duplicate_replays_excluded':duplicates,'splits':{}}
    data={}
    for split, gs in parts.items():
        kept=[];excluded=Counter();hashes=[]
        for game in gs:
            hashes.append({k:v for k,v in game.items() if k!='rows'})
            for row in game['rows']:
                inp=row['input'];actions=inp['legal_actions'];mask=inp.get('legal_mask',[True]*len(actions));label=row['target']['action_index']
                if inp['context'].get('phase')=='mulligan' and not row['meta'].get('label_evidence',{}).get('zone_returns_verified'):
                    excluded['mulligan_not_cleaned']+=1;continue
                if len(mask)!=len(actions) or not 0<=label<len(actions) or not mask[label]:excluded['invalid_label_or_mask']+=1;continue
                if sum(mask)<=1:excluded['forced_single_action']+=1;continue
                if row['meta'].get('training_scope')!='standard':excluded['non_standard']+=1;continue
                # Validate references before fitting. No filling from privileged checkpoints.
                try:encode(inp,{},label)
                except (ValueError,TypeError,KeyError) as e:excluded['unresolved_input:'+str(e).split(':')[0]]+=1;continue
                # The actual own submitted deck is known before the game; variants
                # are not replaced by the family representative or inferred opponent deck.
                inp=dict(inp,context=dict(inp['context'],knownDeck=game['known_deck']))
                kept.append({'input':inp,'label':label,'replay_id':game['replay_id'],
                             'decision_id':row['meta']['decision_id']})
        if not kept:raise ValueError('Empty usable split: '+split)
        data[split]=kept
        manifest['splits'][split]={'games':len(gs),'independent_matches':len(partition_ids[split]),'usable_decisions':len(kept),'excluded':dict(excluded),'sources':hashes}
    return data,manifest


def evaluate(model, encoded, raw, device, batch_size, prior):
    model.eval();total=correct=top3=kind_correct=0;nll=chance=prior_correct=0.0
    by_kind=defaultdict(lambda:dict(count=0,correct=0,nll_sum=0.0));by_game=defaultdict(lambda:dict(count=0,correct=0));predictions=[]
    mulligan_cards=mulligan_cards_correct=0
    with torch.inference_mode():
        for start in range(0,len(encoded),batch_size):
            batch=collate(encoded[start:start+batch_size],device);logits=model(batch)
            losses=F.cross_entropy(logits,batch['labels'],reduction='none').cpu().tolist();nll+=sum(losses)
            rank=logits.argsort(dim=-1,descending=True).cpu().tolist();labels=batch['labels'].cpu().tolist()
            for j,(order,label) in enumerate(zip(rank,labels)):
                row=raw[start+j];actions=row['input']['legal_actions'];mask=row['input'].get('legal_mask',[True]*len(actions))
                allowed=[i for i,v in enumerate(mask) if v];pred=order[0];ok=int(pred==label);kind=actions[label]['kind']
                total+=1;correct+=ok;top3+=int(label in order[:min(3,len(allowed))]);chance+=1/len(allowed)
                kind_correct+=int(actions[pred]['kind']==kind)
                by_kind[kind]['count']+=1;by_kind[kind]['correct']+=ok
                by_kind[kind]['nll_sum']+=losses[j]
                if kind=='mulligan':
                    offered=row['input']['context']['offers'];actual=set(actions[label].get('selected') or []);guessed=set(actions[pred].get('selected') or [])
                    mulligan_cards+=len(offered);mulligan_cards_correct+=sum((r in actual)==(r in guessed) for r in offered)
                by_game[row['replay_id']]['count']+=1;by_game[row['replay_id']]['correct']+=ok
                # Train-only action-kind prior, uniformly break ties within best kind.
                best=max(prior.get(actions[i]['kind'],0) for i in allowed)
                tied=[i for i in allowed if prior.get(actions[i]['kind'],0)==best]
                prior_correct+=int(label in tied)/len(tied)
                predictions.append(dict(decision_id=row['decision_id'],replay_id=row['replay_id'],target=label,
                    predicted=pred,target_kind=kind,predicted_kind=actions[pred]['kind'],candidate_count=len(allowed),correct=bool(ok)))
    return dict(decisions=total,top1=correct/total,top3=top3/total,action_kind_accuracy=kind_correct/total,nll=nll/total,
        uniform_random_top1=chance/total,train_kind_prior_top1=prior_correct/total,
        mulligan_per_card_accuracy=mulligan_cards_correct/mulligan_cards if mulligan_cards else None,
        mulligan_cards=mulligan_cards,
        game_macro_top1=sum(v['correct']/v['count'] for v in by_game.values())/len(by_game),
        by_kind=dict(by_kind),by_game=dict(by_game)),predictions


def train_one(group,args,prepared=None, *, initial_checkpoint=None, architecture_checkpoint=None, learning_rate=0.0004):
    start=time.time();name=group['class_name']+'-'+group['fingerprint'];out=Path(args.output)/name;out.mkdir(parents=True,exist_ok=True)
    random.seed(args.seed);torch.manual_seed(args.seed);torch.cuda.manual_seed_all(args.seed)
    raw,manifest=prepared if prepared is not None else prepare(group,args.seed)
    write_json(out/'split-manifest.json',manifest)
    deck={k:v for k,v in group.items() if k!='games'};deck['games']=len(group['games']);write_json(out/'deck.json',deck)
    template_path=architecture_checkpoint or initial_checkpoint
    initial=torch.load(template_path,map_location='cpu',weights_only=True) if template_path else None
    if architecture_checkpoint and initial_checkpoint:
        raise ValueError('Specify one checkpoint source for the architecture')
    if initial and initial['schema_version']!=VERSION:
        raise ValueError('Transfer checkpoint uses an incompatible input schema')
    vocab=initial['vocab'] if initial else build_vocab(row['input'] for row in raw['train'])
    write_json(out/'vocab.json',vocab)
    encoded={split:[encode(r['input'],vocab,r['label']) for r in rows] for split,rows in raw.items()}
    model_config=initial['model_config'] if initial else dict(dim=getattr(args, 'width', 128), layers=getattr(args, 'layers', 2), heads=4, dropout=0.15)
    model=DeckPolicy(len(vocab),**model_config).to(args.device)
    if initial_checkpoint:
        model.load_state_dict(initial['model'])
    optimizer=torch.optim.AdamW(model.parameters(),lr=learning_rate,weight_decay=0.02)
    prior=Counter(r['input']['legal_actions'][r['label']]['kind'] for r in raw['train'])
    best=float('inf');stale=0;best_epoch=0;curves=[]
    patience=getattr(args,'patience',12)
    auxiliary=getattr(args,'auxiliary',None)
    config={'model_config':model_config,'parameters':sum(p.numel() for p in model.parameters()),'seed':args.seed,
            'max_epochs':args.epochs,'patience':patience,'batch_size':args.batch_size,'learning_rate':learning_rate,
            'auxiliary':auxiliary,
            'initial_checkpoint':str(Path(initial_checkpoint).resolve()) if initial_checkpoint else None,
            'initial_checkpoint_sha256':digest(initial_checkpoint) if initial_checkpoint else None,
            'architecture_checkpoint_sha256':digest(template_path) if template_path else None,
            'weight_decay':0.02,'device':args.device,'torch':torch.__version__,'gpu':torch.cuda.get_device_name(0) if args.device.startswith('cuda') else None,
            'input_contract_version':VERSION,'training_target':'exact recorded action index; multi-candidate decisions only',
            'selection_metric':'validation NLL: 80% non-mulligan + 20% mulligan','test_used_for_selection':False,
            'mulligan_sampling':'All normal training rows once per epoch; oversample training-only mulligans to about 20% of draws',
            'code_sha256':{p:digest(Path(__file__).parent/p) for p in ('deck_policy.py','train_deck_policy.py')}}
    write_json(out/'config.json',config)
    print(json.dumps({'event':'train_start','deck':name,'split':{s:len(r) for s,r in raw.items()},'parameters':config['parameters']}),flush=True)
    mulligan_ids=[i for i,r in enumerate(raw['train']) if r['input']['context']['phase']=='mulligan']
    for epoch in range(1,args.epochs+1):
        model.train();order=list(range(len(encoded['train'])))
        if mulligan_ids:
            extras=max(0,round((len(order)-len(mulligan_ids))*0.25)-len(mulligan_ids))
            order+=random.choices(mulligan_ids,k=extras)
        random.shuffle(order);loss_total=0
        for offset in range(0,len(order),args.batch_size):
            ids=order[offset:offset+args.batch_size];batch=collate([encoded['train'][i] for i in ids],args.device)
            optimizer.zero_grad(set_to_none=True)
            logits=model(batch)
            loss=F.cross_entropy(logits,batch['labels'])
            if auxiliary:
                loss=loss+0.25*auxiliary_loss(logits,[raw['train'][i] for i in ids],auxiliary)
            if not torch.isfinite(loss):raise RuntimeError('Non-finite training loss')
            loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.0);optimizer.step();loss_total+=loss.item()*len(ids)
        val,_=evaluate(model,encoded['validation'],raw['validation'],args.device,args.batch_size,prior)
        m=val['by_kind'].get('mulligan');normal_count=val['decisions']-(m['count'] if m else 0)
        selection=0.2*m['nll_sum']/m['count']+0.8*(val['nll']*val['decisions']-m['nll_sum'])/normal_count if m and normal_count else val['nll']
        curve={'epoch':epoch,'train_nll':loss_total/len(order),'validation_nll':val['nll'],'selection_loss':selection,'validation_top1':val['top1'],'training_draws':len(order)};curves.append(curve)
        if selection<best-0.001:
            best=selection;best_epoch=epoch;stale=0
            torch.save({'schema_version':VERSION,'model':model.state_dict(),'model_config':model_config,'vocab':vocab,
                        'deck':deck,'epoch':epoch,'supports_mulligan':bool(mulligan_ids)},out/'best.pt')
        else:stale+=1
        write_json(out/'progress.json',dict(status='training',epoch=epoch,best_epoch=best_epoch,**{k:v for k,v in curve.items() if k!='epoch'}))
        if epoch==1 or epoch%5==0:print(json.dumps({'deck':name,**curve,'best_epoch':best_epoch}),flush=True)
        if epoch>=6 and stale>=patience:break
    checkpoint=torch.load(out/'best.pt',map_location=args.device,weights_only=True);model.load_state_dict(checkpoint['model'])
    val,_=evaluate(model,encoded['validation'],raw['validation'],args.device,args.batch_size,prior)
    # The held-out test split is evaluated only after checkpoint selection is finished.
    test,predictions=evaluate(model,encoded['test'],raw['test'],args.device,args.batch_size,prior)
    train,_=evaluate(model,encoded['train'],raw['train'],args.device,args.batch_size,prior)
    write_json(out/'curves.json',curves)
    (out/'test-predictions.jsonl').write_text(''.join(json.dumps(p)+'\n' for p in predictions),encoding='utf-8')
    example=raw['test'][0]['input'];write_json(out/'example-input.json',example)
    runner=PolicyRunner(out/'best.pt',args.device);decision=runner.choose(example)
    if decision['action_index']!=predictions[0]['predicted']:raise RuntimeError('Checkpoint inference mismatch')
    write_json(out/'example-prediction.json',decision)
    result={'deck':deck,'best_epoch':best_epoch,'epochs_run':len(curves),'elapsed_seconds':round(time.time()-start,2),
            'parameters':config['parameters'],'splits':{s:{k:v for k,v in m.items() if k!='sources'} for s,m in manifest['splits'].items()},
            'train':train,'validation':val,'test':test,'checkpoint':str((out/'best.pt').resolve()),
            'limitations':['Deck-family sample coverage and player diversity remain limited; imitation accuracy is not win rate.',
                'No reinforcement learning, search or complete-game evaluation.',
                'Mulligan included after COIN_CARD exclusion and observed zone-return label verification; few independent opening hands.',
                'Only visible contract fields are consumed; no full card-text language understanding.',
                'Unseen categorical IDs map to unknown; candidate scores are not calibrated win probabilities.',
                'Game/attachment reconstruction limitations remain; server candidates do not prove engine restore compatibility.',
                'Deck identity uses recorded main-deck multiset; no sideboard identity inferred from raw fields.']}
    write_json(out/'metrics.json',result);write_json(out/'progress.json',{'status':'complete','best_epoch':best_epoch})
    print(json.dumps({'event':'train_complete','deck':name,'best_epoch':best_epoch,'test_top1':test['top1'],'random':test['uniform_random_top1'],'kind_prior':test['train_kind_prior_top1'],'seconds':result['elapsed_seconds']}),flush=True)
    return result


def auxiliary_loss(logits, rows, mode):
    terms=[]
    for i,row in enumerate(rows):
        actions=row['input']['legal_actions']
        chosen=actions[row['label']]
        width=len(actions)
        scores=logits[i,:width]
        if mode=='placement' and chosen['kind']=='play':
            keys=('kind','source','target','branch','selected')
            equivalent=[j for j,a in enumerate(actions)
                        if all(a.get(k)==chosen.get(k) for k in keys)]
            terms.append(scores.logsumexp(0)-scores[equivalent].logsumexp(0))
        elif mode=='mulligan' and chosen['kind']=='mulligan':
            legal=row['input'].get('legal_mask',[True]*width)
            probabilities=scores.softmax(0)
            offered={ref for a,valid in zip(actions,legal) if valid for ref in a.get('selected',[])}
            if offered:
                marginal=torch.stack([probabilities[[j for j,a in enumerate(actions)
                                                     if ref in a.get('selected',[])]].sum()
                                      for ref in sorted(offered)])
                actual=marginal.new_tensor([ref in chosen.get('selected',[]) for ref in sorted(offered)])
                terms.append(F.binary_cross_entropy(marginal.clamp(1e-6,1-1e-6),actual))
    return torch.stack(terms).mean() if terms else logits.new_zeros(())


def main():
    p=argparse.ArgumentParser();p.add_argument('--index',default='local/training-clean-mulligan-v1/standard-dataset-index.json')
    p.add_argument('--output',required=True);p.add_argument('--seed',type=int,default=1119);p.add_argument('--epochs',type=int,default=80)
    p.add_argument('--batch-size',type=int,default=32);p.add_argument('--device',default='cuda');p.add_argument('--overlap',type=float,default=0.8)
    p.add_argument('--classes',nargs='+',default=['shaman','rogue'],help='Class names or all')
    p.add_argument('--min-games',type=int,default=8);args=p.parse_args()
    if not 0<args.overlap<=1:raise ValueError('overlap must be in (0,1]')
    torch.set_num_threads(4)
    root=Path(args.output)
    if (root/'results.json').exists():raise ValueError('Completed run exists; choose a new output directory')
    root.mkdir(parents=True,exist_ok=True)
    write_json(root/'status.json',{'status':'running','started_utc':datetime.now(timezone.utc).isoformat()})
    try:
        results=[];skipped=[]
        for group in select_decks(args.index,args.overlap,None if 'all' in args.classes else args.classes,max(8,args.min_games)):
            unique=len({g.get('match_key') or g['source_sha256'] for g in group['games']})
            if unique<max(8,args.min_games):
                skipped.append({'class':group['class_name'],'family':group['fingerprint'],'games':unique,'reason':'too_few_independent_games'})
                continue
            results.append(train_one(group,args))
        write_json(root/'skipped-families.json',skipped)
        if not results:raise ValueError('No family has enough independent games')
        write_json(root/'results.json',results);write_json(root/'status.json',{'status':'complete','models':len(results)})
    except Exception as e:
        write_json(root/'status.json',{'status':'failed','error':str(e)});raise


if __name__=='__main__':main()
