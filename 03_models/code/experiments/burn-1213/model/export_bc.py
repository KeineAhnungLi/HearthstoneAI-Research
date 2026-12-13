"""Local-only conversion of approved standard examples to anonymous model tensors.
Do not put this file, any manifests, or any original replay in the upload folder."""
import argparse, hashlib, json, re, shutil, sys, time, random
from pathlib import Path
from collections import Counter, defaultdict
import numpy as np
try:
    from orjson import loads
except ImportError:
    from json import loads
import deck_policy as policy

HERE = Path(__file__).resolve().parent
WORK = HERE.parent
SS = Path.home() / 'Documents/ChatGPT/games/hearthstone/solostone'
RAW = SS/'local'
OLD = RAW/'general-policy-1122'
CORPUS = WORK.parent/'replay-repair-1203/corpus'
IDS = ('replay_id','match_key','source_sha256','provider_id')
MIN_GAMES, MIN_MULL = 100, 80
SCHEMA = 'BC1213-candidate-v1'
def post_patch(g):
    # Server-side rules hotfix and XML client build are distinct. Do not relabel a build.
    client=str(g.get('client'))
    return client=='260263' or (client=='258741' and g.get('patch_evidence')=='hsguru_3722_post_patch_mage')
def read(p):return loads(Path(p).read_bytes())
def write(p, obj):p.write_text(json.dumps(obj, indent=2, ensure_ascii=False),encoding='utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def aliases(g):
    return {(k,str(g[k]).strip().lower()) for k in IDS if g.get(k)}
def marks(g):
    cards={x['id'] for x in g['known_deck']}
    return g['class_name']=='mage' and {'TIME_855','BE_EVENT_101'}<=cards
def source_games(args):
    all_games=read(OLD/'corpus.json')['games']
    flags=read(CORPUS/'protected-aliases.json')
    blocked={(k,str(v).lower()) for k in IDS for v in flags[k]}
    inv=read(CORPUS/'ssr-inventory.json')
    provider={g['replay_id']:g for g in inv}
    ext=read(args.strict)['replays']
    for g in all_games:
        ix=provider.get(g['replay_id'],{})
        g['provider_id']=ix.get('provider_id')
        if g['split']!='train':blocked |= aliases(g)
    # Fixed point across same match, recorder-independent aliases, and alternate imports.
    for path in args.exclude:
        extra=read(path)
        for r in extra['replays']:blocked |= aliases(r)
    if args.scope=='general':
        for g in ext:blocked |= aliases(g)
        for g in all_games:
            if marks(g):blocked |= aliases(g)
        candidates=[g for g in all_games if g['split']=='train']
    else:
        candidates=[]
        if len({g['match_key'] for g in ext if g.get('match_key')})<MIN_GAMES:
            raise SystemExit('Blocked: strict independent match count below '+str(MIN_GAMES))
        for g in ext:
            if g.get('patch_evidence')=='historical_legacy_train':
                if not any(r['replay_id']==g['replay_id'] and r['match_key']==g['match_key'] and r['source_sha256']==g['source_sha256'] and r['split']=='train' for r in all_games):raise RuntimeError('Not in original development games')
            elif g.get('patch_evidence')=='historical_1202_not_current':
                if str(g['client'])!='258741' or g.get('origin')!='december_2':raise RuntimeError('Not the reserved December archive')
            elif not post_patch(g) or not (1<=int(g.get('player_legend_rank') or 0)<=1000):continue
            if g['samples_sha256']!=sha(Path(g['samples_path'])):raise ValueError('Changed label source')
            if g.get('split','train')!='train':blocked |= aliases(g);continue
            if not g.get('samples_path') or not g.get('known_deck'):continue
            if not marks(g) or g.get('quality_gate')!='approved' or int(g.get('overlap',0))<24:continue
            candidates.append(g)
    links=[aliases(g) for g in all_games+inv+ext]
    change=True
    while change:
        n=len(blocked)
        for keys in links:
            if not blocked.isdisjoint(keys):blocked.update(keys)
        change=len(blocked)>n
    games=[];seen=set();exclude=Counter()
    for g in sorted(candidates,key=lambda x:x['replay_id']):
        keys=aliases(g)
        if not blocked.isdisjoint(keys):exclude['holdout_or_reserved']+=1;continue
        ix=provider.get(g['replay_id'],g if args.scope=='specialist' else {})
        if len(keys)!=4 or aliases(ix)!=keys or (ix.get('status')!='ready' and not (
            g.get('patch_evidence')=='historical_1202_not_current' and ix.get('status')=='build_needed' and g['status']=='ready' and g.get('origin')=='december_2')):
            exclude['source_unverified']+=1;continue
        if g['source_sha256'] in seen:exclude['duplicate']+=1;continue
        seen.add(g['source_sha256'])
        g['client']=str(ix['client'])
        games.append(g)
    if args.scope=='specialist' and len({g['match_key'] for g in games})<MIN_GAMES:
        raise SystemExit('Blocked: too few eligible, clean and unprotected specialist matches')
    if not games:raise SystemExit('No eligible training data')
    # Deterministic blocks by recorder, so no recordist contributes both training and dev labels.
    assert all(g.get('recorder_key') for g in games)
    counts=Counter(g['recorder_key'] for g in games)
    blocks=sorted(counts,key=lambda x:hashlib.sha256(('burn1213:recorders:'+str(x)).encode()).digest())
    best=min(range(1,len(blocks)),key=lambda i:abs(sum(counts[x] for x in blocks[:i])-round(len(games)*.12)))
    valid=set(blocks[:best])
    train=[g for g in games if g['recorder_key'] not in valid]
    val=[g for g in games if g['recorder_key'] in valid]
    print('recorders',len(blocks)-len(valid),len(valid),'shared',0,flush=True)
    assert not set().union(*(aliases(x) for x in train)).intersection(set().union(*(aliases(x) for x in val)))
    if args.smoke:train=train[:8];val=val[:3]
    return {'train':train,'valid':val},dict(exclude)
def game_rows(g, rep, stats, *, with_evidence=False):
    source=Path(g['samples_path'])
    rows=[loads(s) for s in source.read_bytes().splitlines() if s.strip()]
    if any(r['meta'].get('replay_id')!=g['replay_id'] or r['meta'].get('source_sha256')!=g['source_sha256']
           or str(r['meta'].get('client_version'))!=g['client'] for r in rows):
        stats['source_mismatch_games']+=1;return
    if any(r['input']['context']['phase']=='mulligan' and not r['meta'].get('label_evidence',{}).get('zone_returns_verified') for r in rows):
        artifact=RAW/'replays'/(g['replay_id']+'.ssr.json')
        if artifact.exists():
            from clean_mulligan_dataset import clean_rows
            rows,_=clean_rows(rows,read(artifact));stats['recleaned_mulligan_games']+=1
    bad={tuple(r) for r in rep.get('excluded',[])}
    for i,row in enumerate(rows+rep.get('replacement',[])):
        meta=row['meta'];inp=row['input'];ctx=inp['context'];phase=ctx['phase']
        if meta.get('training_scope')!='standard':stats['wrong_scope']+=1;continue
        if row.get('transition',{}).get('label_event',10**10)<=meta['context_cutoff_event']:
            stats['invalid_event_order']+=1;continue
        if phase=='choice':
            opts=[e for e in ctx['entities'] if e['zone']=='offer']
            if len(opts)<2 or not all(e.get('identityKnown') for e in opts):
                stats['incomplete_choice']+=1;continue
            if meta.get('provider')=='firestone' and meta.get('label_evidence',{}).get('label_method')!='firestone_adjacent_single_choice_same_native_player':
                stats['unverified_choice']+=1;continue
        if phase=='mulligan':
            if not meta.get('label_evidence',{}).get('zone_returns_verified'):
                stats['unverified_mulligan']+=1;continue
        elif i<len(rows) and (meta.get('observation_epoch',0),meta.get('turn')) in bad:
            stats['rejected_turn_rows']+=1;continue
        acts=inp['legal_actions'];label=row['target']['action_index'];mask=inp.get('legal_mask',[True]*len(acts))
        if len(mask)!=len(acts) or not 0<=label<len(acts) or not mask[label]:
            stats['bad_label']+=1;continue
        if sum(mask)<2:stats['forced_action']+=1;continue
        if any(e['owner']=='opponent' and e['zone'] in ('hand','deck','secret','offer') for e in ctx['entities']):
            stats['private_zone']+=1;continue
        for entity in ctx['entities']:
            if entity.get('owner')!='self':
                entity.pop('illusionStatus',None);entity.pop('effects',None)
            entity.pop('darkGifts',None) # no arbitrary JSON/text tokens in the export
            if entity.get('assembleRecipe') and not entity.get('assembled'):
                entity['assembleRecipe']=[0,0,0]
        ctx['knownDeck']=g['known_deck']
        if i>=len(rows):stats['oracle_rows']+=1
        if with_evidence:
            yield inp,label,dict(restored=bool(meta.get('target_proof')),event=meta.get('context_cutoff_event'))
        else:
            yield inp,label
# No replay, source ID, player identifiers or original card text enter the exported vocabulary.
CATEGORY=re.compile(r'(?:role|phase|active|owner|zone|card|type|effect|recipe|history|illusion):[a-zA-Z0-9_.-]{1,48}\Z')
def safe_word(k):
    return bool(CATEGORY.fullmatch(k) and not re.search('[a-fA-F0-9]{16}',k))
class Vocab(dict):
    def __init__(self):super().__init__({'<pad>':0,'<unknown>':1});self.learn=True
    def get(self,k,default=None):
        if k in self:return self[k]
        if self.learn and safe_word(k):
            self[k]=len(self);return self[k]
        return 1
def pack(rows, path):
    # Ragged arrays; every reference is a row-local entity position.
    cats=[x for row in rows for x in row['cats']]
    sel=[x for row in rows for x in row['selected']]
    def padded(seq,fill):
        m=max(1,max(map(len,seq)));a=np.full((len(seq),m),fill,dtype=np.int16)
        for i,x in enumerate(seq):a[i,:len(x)]=x
        return a
    arr={'cats':padded(cats,0),'selected':padded(sel,-1),
         'sizes':np.asarray([(len(r['cats']),len(r['kinds']),r['label']) for r in rows],dtype=np.int32)}
    for key in ('nums','action_nums','mask','refs','kinds','consequences'):
        v=np.concatenate([r[key].numpy() for r in rows],axis=0)
        if key in ('refs','kinds'):v=v.astype(np.int16)
        arr[key]=v
    np.savez_compressed(path,**arr)
    return {'file':path.name,'sha256':sha(path),'rows':len(rows)}
def main():
    a=argparse.ArgumentParser()
    a.add_argument('--scope',choices=['general','specialist'],default='general')
    a.add_argument('--strict',type=Path,default=WORK/'strict/strict.json')
    a.add_argument('--exclude',type=Path,nargs='*',default=[])
    a.add_argument('--smoke',action='store_true')
    a.add_argument('--out',type=Path)
    args=a.parse_args()
    out=args.out or HERE/(args.scope+('-smoke' if args.smoke else '')+'-pack')
    if out.resolve().drive.upper()!='D:':raise ValueError('Exports must stay on the D drive')
    if sha(HERE/'deck_policy.py')!=sha(SS/'deck_policy.py'):raise RuntimeError('Local feature code changed')
    sys.path.append(str(SS))
    start=time.time();policy.torch.set_num_threads(1)
    parts,excluded=source_games(args)
    print({k:len(v) for k,v in parts.items()},excluded,flush=True)
    if args.scope=='specialist':
        manifest=out.with_name(out.name+'-membership.json')
        assignment={s:[dict((k,r[k]) for k in IDS) for r in games] for s,games in parts.items()}
        if manifest.exists() and read(manifest)!=assignment:raise ValueError('Existing partition changed')
        write(manifest,assignment)
    reps={k:{'excluded':v.get('excluded',[])} for k,v in read(OLD/'turn-replacements.json').items()}
    vocab=Vocab();rng=random.Random(1213)
    meta={'schema':SCHEMA,'scope':args.scope,'smoke':args.smoke,'excluded_views':excluded,'parts':{},
          'components':list(policy.CONSEQUENCE_FIELDS),'split_method':'burn1213-recorder-block-about12pct'}
    out.mkdir(parents=True,exist_ok=True)
    if (out/'meta.json').exists():raise SystemExit('Refusing to overwrite completed export')
    for split,games in parts.items():
        vocab.learn=split=='train'
        stats=Counter();phases=Counter();classes=Counter();clients=Counter();chunks=[]
        decks=Counter();game_ids=set();mull_ids=set();buffer=[]
        def flush():
            rng.shuffle(buffer)
            chunks.append(pack(buffer,out/f'{split}-{len(chunks):03d}.npz'));buffer.clear()
        rng.shuffle(games)
        for n,g in enumerate(games):
            contributed=False
            for inp,label in game_rows(g,reps.get(g['replay_id'],{}),stats):
                try:row=policy.encode(inp,vocab,label,consequences=True)
                except (ValueError,KeyError,TypeError):stats['unresolved_input']+=1;continue
                buffer.append(row);game_ids.add(g['match_key'])
                phase=inp['context']['phase'];phases[phase]+=1
                if phase=='mulligan':mull_ids.add(g['match_key'])
                classes[g['class_name']]+=1;clients[g['client']]+=1;contributed=True
                if len(buffer)>=2048:flush()
            if contributed:decks[tuple(sorted((c['id'],int(c['count'])) for c in g['known_deck']))]+=1
            if (n+1)%500==0:print(split,n+1,sum(classes.values()),dict(stats),round(time.time()-start),flush=True)
        if buffer:flush()
        if not game_ids:raise RuntimeError('No usable decisions in '+split)
        if split=='train':
            if len(vocab)>=32767:raise RuntimeError('Vocabulary too large')
            if args.scope=='general':
                deck=dict(class_name='all',fingerprint='standard-shared-1213',cards=[],policy_scope='recorded_deck_conditioned',supported_classes=sorted(classes))
            else:
                common=decks.most_common(1)[0][0]
                assert all(safe_word('card:'+k) for k,_ in common)
                deck=dict(class_name='mage',fingerprint='burn-mage-1213',cards=[dict(cardId=k,count=v) for k,v in common])
            meta['deck']=deck
        meta['parts'][split]=dict(games=len(game_ids),mulligan_games=len(mull_ids),classes=classes,phases=phases,clients=clients,filters=stats,chunks=chunks)
        print(split,len(game_ids),dict(phases),dict(stats),flush=True)
    if args.scope=='specialist' and not args.smoke:
        if sum(p['games'] for p in meta['parts'].values())<MIN_GAMES or sum(p['mulligan_games'] for p in meta['parts'].values())<MIN_MULL:
            raise RuntimeError('Insufficient usable matches or verified mulligans')
    assert all(k in ('<pad>','<unknown>') or safe_word(k) for k in vocab)
    write(out/'vocab.json',dict(vocab))
    for f in ('deck_policy.py','train.py'):
        if (HERE/f).exists():shutil.copyfile(HERE/f,out/f)
    meta['vocab_sha256']=sha(out/'vocab.json');meta['policy_sha256']=sha(out/'deck_policy.py')
    write(out/'meta.json',meta)
    print('Completed',out.name,len(vocab),round(time.time()-start),flush=True)
if __name__=='__main__':main()
