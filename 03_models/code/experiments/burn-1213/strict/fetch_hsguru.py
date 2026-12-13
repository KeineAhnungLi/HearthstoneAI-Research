"""D-drive-only, resumable capture of listed public Burn Mage games.

python -B fetch_hsguru.py [../source/hsguru-*.json] [--limit N] [--retry-failed]
python -B fetch_hsguru.py --offline
python -B fetch_hsguru.py --smoke-old
No search or generated identifiers; raw sources are never packaged for Kaggle.
"""
import argparse, sys, time, os, re, json, hashlib, threading, tempfile, sqlite3
from datetime import datetime, timezone
from urllib.parse import urlparse,parse_qs
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor,ProcessPoolExecutor,as_completed
from pathlib import Path
import strict_mage as st
from strict_mage import OUT, LOCAL, LEGACY, sha, read, blocked
sys.path.insert(0,str(LEGACY.parent))
import public_replay_download as down
import public_replay_import as imp
from clean_burn_mage_choices import verify_choices
from replay_training import export
from hearthstone.deckstrings import Deck

EXTRA=os.environ.get('BURN_DIAMOND')=='1'
ROOT = OUT/('diamond' if EXTRA else 'active')
CAT = LOCAL/'repair-1212/v3722r302/hearthstone'
PRIVATE = ('replay_id','match_key','source_sha256','provider_id')
VERSION='strict-burn-1213-v3'
NOTE='https://hearthstone.blizzard.com/en-gb/news/24323167/3722-patch-notes'
START=datetime(2026,12,11,tzinfo=timezone.utc)
END=datetime(2026,12,14,tzinfo=timezone.utc)
STOP=threading.Event()
LOCK=threading.Lock()
NEXT=0.
TOKENS={}
def write(p,x):
    p.parent.mkdir(parents=True,exist_ok=True)
    q=p.with_suffix('.tmp')
    q.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n','utf-8')
    os.replace(q,p)
def gate(sec):
    global NEXT
    with LOCK:
        if STOP.is_set():return False
        if NEXT>time.monotonic():time.sleep(NEXT-time.monotonic())
        NEXT=time.monotonic()+sec
    return not STOP.is_set()
def player_place(s):
    m=re.fullmatch(r'legend[- ]#?([1-9][0-9]*)',str(s).strip(),flags=re.I)
    return int(m[1]) if m else st.position(s)
def directory(files,deny):
    lookup=defaultdict(list)
    stats=Counter()
    for f in files:
        for r in st.rows(f):
            stats['listed']+=1
            key=st.identity(r)
            pos=st.position(r.get('rank'))
            if not key or not key.startswith('firestone:'): stats['non_firestone']+=1;continue
            if not st.family(r.get('deck')) or r.get('mode')!='Ranked Standard':stats['wrong_family_or_mode']+=1;continue
            if not (bool(re.fullmatch('Diamond [1-5]',r.get('rank',''))) if EXTRA else (pos and 1<=pos<=1000)):stats['unranked_or_outside_1000']+=1;continue
            if blocked(dict(provider_id=key,replay_id=sha(key.encode())[:32]),deny):
                stats['protected']+=1;continue
            row={'url':'https://replays.firestoneapp.com/?reviewId='+key.split(':')[1],
                 'deck':r['deck'],'mode':r['mode'],'rank':r['rank'],'listing':f.name,
                 'code':r.get('code'),'discovery_source':r.get('catalog') or 'https://www.hsguru.com/replays?rank=top_legend'}
            if lookup[key]:stats['duplicate_url']+=1
            lookup[key].append(row)
    return lookup,stats
def capture(key,rows,args):
    ext=key.split(':')[1]
    folder=ROOT/'public'/'firestone'/ext
    stamp=folder/'download.json'
    if stamp.is_file():
        data=read(stamp)
        if data['status']=='downloaded' and (folder/'source.xml').exists() and sha((folder/'source.xml').read_bytes())==data.get('sha256'):return data
        if data['status']!='downloaded' and not args.retry_failed and not (
            data['status']=='wrong_provider_version' and str(data.get('build'))=='258741'):return data
    if args.offline or not gate(args.delay):return {'status':'pending'}
    try:
        metadata=json.loads(down.get(down.FIRESTONE_REVIEW+'/'+ext))
        if not isinstance(metadata,dict):raise down.DownloadFailure('invalid_metadata','')
        position=player_place(metadata.get('playerRank'))
        public={'provider':'firestone','external_id':ext,'url':rows[0]['url'],'playerRank':metadata.get('playerRank')}
        if metadata.get('allowGameShare') is False:raise down.DownloadFailure('not_shared','')
        if metadata.get('gameMode')!='ranked' or metadata.get('gameFormat')!='standard' or str(metadata.get('playerClass')).lower()!='mage':
            data=public|{'status':'provider_class_or_mode_mismatch'}
        elif EXTRA and position:
            data=public|{'status':'provider_rank_conflict'}
        elif position and not (1<=position<=1000):
            data=public|{'status':'provider_rank_outside_top1000'}
        elif position and {st.position(r['rank']) for r in rows}!={position}:
            data=public|{'status':'provider_rank_conflict'}
        elif str(metadata.get('buildNumber')) not in ('260263','258741'):
            data=public|{'status':'wrong_provider_version','build':metadata.get('buildNumber')}
        elif not gate(args.delay):return {'status':'pending'}
        else:
            data=down.fetch_one(rows[0],ROOT/'public',True,review_metadata=metadata)
            data['playerRank']=metadata.get('playerRank')
            data['playerLegendRank']=position
    except down.DownloadFailure as exc:data={'status':exc.status}
    except Exception as exc:data={'status':'error_'+type(exc).__name__}
    if data['status'] in ('http_429','http_403','browser_verification_required'):STOP.set()
    write(stamp,data)
    return data
def classify(key,rows,data,deny):
    path=Path(data['xml_path'])
    rec=dict(provider_id=key,replay_id=sha(key.encode())[:32],source_sha256=data['sha256'],xml_path=path,
             listing=rows[0]['deck'],metadata=data.get('metadata') or {})
    offer=st.assess(rec,rows,deny)
    if not offer:return dict(qualified=False,reasons=['protected'])
    codes={r['code'].strip() for r in rows if r.get('code')}
    for code in codes:
        try:
            parsed=Deck.from_deckstring(code)
            if Counter({st.dbfs()[k]:n for k,n in parsed.cards})!=offer['recorded_deck']:
                offer['reasons'].append('listing_deck_conflict')
        except Exception:offer['reasons'].append('invalid_listing_code')
    offer['deck_code_cross_checked']=bool(codes)
    offer['provider_rank_raw']=data.get('playerRank')
    # The desktop build can stay 258741 across the December hotfix. Keep it
    # unchanged; gate patch membership separately from the actual XML build.
    stamp=datetime.fromisoformat(offer['played_at'].replace('Z','+00:00'))
    active=stamp.tzinfo is not None and START<=stamp<END
    def valid_catalog(row):
        u=urlparse(row.get('discovery_source',''))
        q=parse_qs(u.query)
        return (u.hostname=='www.hsguru.com' and u.path=='/replays'
                and q.get('rank')==['diamond_to_legend' if EXTRA else 'top_legend'] and (q.get('player_deck_archetype[]')==["Burn Mage"])
                and ('period' not in q or q.get('period')==['37.2.2']))
    if not active:offer['reasons'].append('outside_conservative_hotfix_window')
    if str(data['metadata'].get('buildNumber'))!=offer['client']:offer['reasons'].append('build_conflict')
    if active and offer['burn_engine']>0 and all(valid_catalog(row) for row in rows):
        offer['patch_evidence']='hsguru_3722_post_patch_mage'
        if str(offer['client'])=='258741' and 'wrong_or_unknown_client' in offer['reasons']:
            offer['reasons'].remove('wrong_or_unknown_client')
    else:offer['reasons'].append('missing_patch_evidence')
    if EXTRA:
        rank_names={r['rank'].lower().replace(' ','-') for r in rows}
        if offer['rank_status']=='rank_not_numeric_legend' and len(rank_names)==1 and (not data.get('playerRank') or str(data['playerRank']).lower().replace(' ','-') in rank_names or str(data['playerRank']) in {x.replace('diamond-', '1-') for x in rank_names}):
            offer['reasons'].remove('rank_not_numeric_legend')
            offer['rank_status']='diamond_supplement'
            offer['player_legend_rank']=None
        else:offer['reasons'].append('rank_conflict')
    elif offer['rank_status']=='listing_top1000_only' and not data.get('playerRank'):
        # Explicit single-game Rank in the recorder deck column, never the search filter.
        offer['reasons'].remove('listing_top1000_only')
        offer['rank_status']='hsguru_recorder_top1000'
        offer['player_legend_rank']=offer['listing_legend_rank']
    elif offer['rank_status']=='recorder_top1000' and data.get('playerLegendRank')!=offer['listing_legend_rank']:
        offer['reasons'].append('rank_mismatch')
    offer['qualified']=not offer['reasons']
    return offer
def database():
    obj=imp.SupportDirectory.__new__(imp.SupportDirectory)
    obj.engine={r['id']:r for r in read(CAT/'solostone/data/engine-catalog.json')}
    with sqlite3.connect((CAT/'data/catalog.sqlite').as_uri()+'?mode=ro',uri=True) as db:
        obj.cards={x['id']:x for (s,) in db.execute('SELECT data FROM cards') for x in [json.loads(s)]}
    # The local 37.2 additions have no DB field for definition tags. Native
    # XML entity tags still take precedence, and no mechanics are inferred.
    for card in obj.cards.values():
        if card.get('tags') is None:card['tags']={}
    assert obj.cards[st.SEAL]['standardLegal'] and obj.engine[st.SEAL]['implemented']
    return obj
def clean(offer,db,folder):
    rid=offer['replay_id']
    sample=folder/rid/'samples.jsonl'
    summary=folder/rid/'summary.json'
    if summary.exists() and sample.exists():
        old=read(summary)
        if old.get('version')==VERSION and old.get('source_sha256')==offer['source_sha256'] and old.get('samples_sha256')==sha(sample.read_bytes()):
            return old
    path=Path(offer['xml_path'])
    metadata=read(path.with_name('download.json'))['metadata']
    with tempfile.TemporaryDirectory(dir=OUT.parent/'temp',prefix='strict-') as t:
        a=imp.convert(path,'firestone',offer['provider_id'].split(':')[1],metadata,db,artifact_root=t)
        src=a['source']
        assert (a['replayId'],src['decisionPlayerId'],src['matchKey'],src['sha256'],str(src['clientVersion']))==(rid,offer['player_id'],offer['match_key'],offer['source_sha256'],str(offer['client']))
        cards={c['cardId']:c['count'] for c in a['recordedDeck']}
        if cards!=offer['recorded_deck']:raise ValueError('inconsistent_deck')
        if any(c not in db.cards for c in cards):raise ValueError('missing_deck_definition')
        verified=verify_choices(a)
        report=export(rid,Path(t)/'export',artifact=a)
        lines=(Path(t)/'export'/'samples.jsonl').read_text('utf-8').splitlines()
    deck=[{'id':k,'count':v} for k,v in sorted(cards.items())]
    stats=Counter()
    phases=Counter()
    keep=[]
    for line in lines:
        row=json.loads(line);meta=row['meta'];inp=row['input'];ctx=inp['context']
        phase=ctx['phase'];acts=inp['legal_actions'];label=row['target']['action_index']
        mask=inp.get('legal_mask',[True]*len(acts))
        if meta['player']!=offer['player_id']:stats['wrong_actor']+=1;continue
        if meta['context_cutoff_event']>=row['transition']['label_event']:stats['invalid_cutoff']+=1;continue
        if len(mask)!=len(acts) or not 0<=label<len(acts) or not mask[label] or sum(mask)<2:
            stats['forced_or_invalid']+=1;continue
        if any(e['owner']=='opponent' and e['zone'] in ('hand','deck','secret','offer') for e in ctx['entities']):
            stats['opponent_private']+=1;continue
        if phase=='mulligan' and not meta['label_evidence'].get('zone_returns_verified'):
            stats['unverified_mulligan']+=1;continue
        if phase=='choice':
            options=[e for e in ctx['entities'] if e['zone']=='offer']
            if len(options)<2 or any(not e.get('identityKnown') for e in options) or meta['label_evidence'].get('label_method')!='firestone_adjacent_single_choice_same_native_player':
                stats['unverified_choice']+=1;continue
        ctx['knownDeck']=deck
        meta.update(training_scope='standard',provider='firestone')
        meta.pop('checkpoint',None)
        keep.append(json.dumps({k:row[k] for k in ('schema_version','meta','input','target')},ensure_ascii=False,separators=(',',':')))
        phases[phase]+=1
    sample.parent.mkdir(parents=True,exist_ok=True)
    tmp=sample.with_suffix('.tmp')
    tmp.write_text(''.join(x+'\n' for x in keep),'utf-8')
    os.replace(tmp,sample)
    out={k:offer[k] for k in PRIVATE}
    out.update(version=VERSION,samples_path=str(sample),samples_sha256=sha(sample.read_bytes()),samples=len(keep),
        phases=dict(phases),filters=dict(stats),limited_or_rejected=report['limited_or_rejected'],verified_choices=len(verified),
        issue_categories=report['issue_categories'],
        client=str(offer['client']),class_name='mage',known_deck=deck,player_legend_rank=offer['player_legend_rank'],
        overlap=offer['overlap_max'],status='ready' if keep else 'empty',quality_gate='approved' if keep else 'empty',
        engine_resimulation_verified=False,recorder_key=src.get('recorderKey'),rank_status=offer['rank_status'],
        played_at=offer['played_at'],patch_evidence=offer.get('patch_evidence'))
    write(summary,out)
    return out
def clean_worker(row):
    global DB
    if 'DB' not in globals():DB=database()
    return clean(row,DB,ROOT/'decisions-v3')
def run(args):
    if args.smoke_old:
        old=next(r for r in read(OUT/'candidates.json')['replays'] if r['provider_id'].startswith('firestone:'))
        print(clean(old,database(),OUT/'smoke-old'))
        return
    deny=st.protected_fields()
    files=args.files or sorted((OUT.parent/'source').glob('hsguru-*.json'))
    entries,counts=directory(files,deny)
    print('Eligible public links',len(entries),'counts',dict(counts),flush=True)
    if not entries:return
    ordered=sorted(entries)
    if args.limit:ordered=ordered[:args.limit]
    responses={}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks={pool.submit(capture,key,entries[key],args):key for key in ordered}
        for future in as_completed(tasks):
            key=tasks[future]
            try:responses[key]=future.result()
            except Exception as e:responses[key]={'status':'download_'+type(e).__name__}
            if len(responses)%20==0 or len(responses)==len(tasks):
                print('Progress',len(responses),Counter(r['status'] for r in responses.values()),flush=True)
    offers=[]
    seen=set()
    approved=[]
    queue=[]
    for key in ordered:
        data=responses[key]
        r={'provider_id':key,'qualified':False,'reasons':[data['status']]}
        if data['status']=='downloaded':
            try:
                r=classify(key,entries[key],data,deny)
                ids={r[k] for k in PRIVATE if r.get(k)}
                if r['qualified'] and seen & ids:
                    r['reasons'].append('duplicate_game');r['qualified']=False
                if r['qualified']:
                    queue.append(r);seen.update(ids)
            except Exception as exc:
                r['qualified']=False;r['reasons']=['processing_'+type(exc).__name__]
                if args.debug:raise
        offers.append(r)
    print('Qualified before clean',len(queue),flush=True)
    with ProcessPoolExecutor(max_workers=args.cleaners) as pool:
        jobs={pool.submit(clean_worker,r):r for r in queue}
        for i,task in enumerate(as_completed(jobs),1):
            r=jobs[task]
            try:
                app=task.result()
                if app['quality_gate']=='approved':approved.append(app)
                else:r['qualified']=False;r['reasons'].append('no_clean_decisions')
            except Exception as exc:
                r['qualified']=False;r['reasons']=['cleaning_'+type(exc).__name__]
                if args.debug:raise
            if i%20==0:print('Processed',i,len(approved),flush=True)
    approved.sort(key=lambda r:r['replay_id'])
    summary={'input_files':[f.name for f in files],'directory':counts,'eligible_unique':len(entries),
             'patch_notes':NOTE,'earliest_utc':START.isoformat(),'before_utc':END.isoformat(),
             'original_xml_clients':Counter(r['client'] for r in approved),
             'response':Counter(v['status'] for v in responses.values()),'processed':len(offers),
             'blocked_nonexclusive':Counter(i for r in offers for i in r['reasons']),
             'approved':len(approved),'phases':sum([Counter(r['phases']) for r in approved],Counter()),
             'players':len({r['recorder_key'] for r in approved}),
             'rank_evidence':Counter(r['rank_status'] for r in approved),
             'deck_cross_checked':sum(bool(r.get('deck_code_cross_checked')) for r in offers if r['qualified']),
             'mulligan_games':sum(r['phases'].get('mulligan',0)>0 for r in approved),
             'limited_or_rejected':sum(r['limited_or_rejected'] for r in approved),
             'issue_categories':sum([Counter(r.get('issue_categories',{})) for r in approved],Counter()),
             'known_deck_count':len({str(r['known_deck']) for r in approved}),
             'engine_resimulation_verified':False}
    dest=ROOT if not args.limit else ROOT/'preview'
    write(dest/'candidates.json',{'replays':offers})
    write(dest/'approved.json',{'replays':approved})
    write(dest/'summary.json',summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('files',nargs='*',type=Path)
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--workers',type=int,default=3,choices=[1,2,3,4])
    p.add_argument('--cleaners',type=int,default=4,choices=range(1,7))
    p.add_argument('--delay',type=float,default=.35)
    p.add_argument('--retry-failed',action='store_true')
    p.add_argument('--offline',action='store_true')
    p.add_argument('--debug',action='store_true')
    p.add_argument('--smoke-old',action='store_true')
    args=p.parse_args()
    if args.delay<.25:raise ValueError('rate limit')
    run(args)
