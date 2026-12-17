"""HSReplay / Firestone XML -> existing observation and training contracts.

Only the recorded player's perspective is eligible. XML decks are unordered known
own-deck metadata; they never reveal entity identities or opponent hidden cards.
"""
import argparse
import base64
from collections import Counter
import hashlib
import json
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import xml.etree.ElementTree as ET

from public_replay_download import xml_bytes
from support_directory import SupportDirectory
from replay_training import export

ROOT = Path(__file__).resolve().parent

# Explicit relationships from the local card database; never admit arbitrary
# noncollectible cards. This is observational replay ingestion, not deckbuilding.
FABLED_BUNDLES = {
    'TIME_005': tuple('TIME_005t'+str(i) for i in range(1,10)),
    'TIME_009': ('TIME_009t1','TIME_009t2'), 'TIME_020': ('TIME_020t1','TIME_020t2'),
    'TIME_209': ('TIME_209t','TIME_209t2'), 'TIME_211': ('TIME_211t1','TIME_211t2'),
    'TIME_609': ('TIME_609t1','TIME_609t2'), 'TIME_619': ('TIME_619t','TIME_619t2'),
    'TIME_850': ('TIME_850t','TIME_850t1'), 'TIME_852': ('TIME_852t1','TIME_852t3'),
    'TIME_875': ('TIME_875t','TIME_875t1'), 'TIME_890': ('TIME_890t','TIME_890t2'),
}


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), 'utf-8')
    for attempt in range(8):
        try:tmp.replace(path);break
        except PermissionError:
            if attempt==7:raise
            time.sleep(0.05*(attempt+1))


def family_matches(deck, class_name, policies):
    if policies is None: return []
    cards=Counter({c['cardId']:c['count'] for c in deck});matches=[]
    for path in Path(policies).glob('*/deck.json'):
        family=json.loads(path.read_text('utf-8'))
        if family['class_name']!=class_name:continue
        anchor=Counter({c['cardId']:c['count'] for c in family['cards']})
        shared=sum((cards&anchor).values());total=max(sum(cards.values()),sum(anchor.values()))
        matches.append({'family':family['fingerprint'],'overlap':shared/total if total else 0,
                        'shared_cards':shared,'eligible':total>0 and shared/total>=0.8})
    return matches


def packet_recorder(game):
    """Identify an unlabeled HSReplay seat from recorder-only native input packets."""
    seats = {p.get('id'): p.get('playerID') for p in game.findall('Player')}
    if len(seats) != 2 or set(seats.values()) != {'1', '2'}:
        return None
    controllers = {}
    current = {}
    offers = {}
    witnessed = set()
    submitted = 0
    actor_packets = 0
    for node in game.iter():
        if node.tag in ('FullEntity', 'ShowEntity', 'ChangeEntity', 'Player', 'GameEntity'):
            entity = node.get('id', node.get('entity'))
            if node.tag == 'FullEntity':
                controllers.pop(entity, None)
            for tag in node.findall('Tag'):
                if tag.get('tag') == '50':
                    controllers[entity] = tag.get('value')
                elif tag.get('tag') == '23' and entity in seats:
                    current[entity] = tag.get('value')
        elif node.tag == 'TagChange':
            entity = node.get('entity')
            if node.get('tag') == '50':
                controllers[entity] = node.get('value')
            elif node.get('tag') == '23' and entity in seats:
                current[entity] = node.get('value')
        elif node.tag == 'Choices':
            offers[node.get('id')] = seats.get(node.get('entity'))
        elif node.tag == 'SendChoices':
            seat = offers.get(node.get('id'))
            if seat not in ('1', '2'):
                return None
            witnessed.add(seat)
            submitted += 1
        elif node.tag == 'Options':
            acting = {seats[e] for e in seats if current.get(e) == '1'}
            if len(acting) != 1:
                return None
            witnessed.update(acting)
            actors = {controllers.get(o.get('entity')) for o in node.findall('Option')
                      if o.get('type') == '3' and o.get('entity') not in (None, '0')
                      and o.get('error') in (None, 'INVALID', '-1')}
            if actors and actors != acting:
                return None
            actor_packets += bool(actors)
    if len(witnessed) == 1 and (submitted or actor_packets >= 2):
        return dict(playerId=int(witnessed.pop()), submittedChoicePackets=submitted,
                    optionsWithControlledActor=actor_packets)


def _decode_deckstring_cards(deckstring):
    try:
        from hearthstone.deckstrings import Deck
        return list(Deck.from_deckstring(deckstring).cards)
    except ModuleNotFoundError:
        raw = base64.b64decode(deckstring.strip())
        pos = 0
        def read_varint():
            nonlocal pos
            shift = 0
            val = 0
            while True:
                if pos >= len(raw):
                    raise ValueError('unexpected EOF in deckstring')
                b = raw[pos]
                pos += 1
                val |= (b & 0x7F) << shift
                if not (b & 0x80):
                    return val
                shift += 7
        if read_varint() != 0 or read_varint() != 1:
            raise ValueError('unsupported deckstring header')
        read_varint()  # format
        for _ in range(read_varint()):
            read_varint()  # hero dbfId
        cards = []
        for count in (1, 2):
            for _ in range(read_varint()):
                cards.append((read_varint(), count))
        for _ in range(read_varint()):
            dbf = read_varint()
            cnt = read_varint()
            cards.append((dbf, cnt))
        return cards


def convert(path, provider, external_id, metadata=None, support=None, *, artifact_root=None):
    data = xml_bytes(Path(path).read_bytes()); root = ET.fromstring(data)
    games = root.findall('Game')
    if len(games) != 1: raise ValueError('multiple games require explicit splitting')
    game = games[0]; support = support or SupportDirectory(); events = []; ids = set(); unknown = Counter()
    def integer(x, key, default=0): return int(x.get(key, default))
    def entity(x):
        cid = x.get('cardID', '')
        if cid: ids.add(cid)
        return {'entity':integer(x,'id',x.get('entity',0)), 'cardId':cid,
                'tags':{t.get('tag'):integer(t,'value') for t in x.findall('Tag')}, 'definitionTags':{}}
    players = [dict(entity(p), playerId=integer(p,'playerID')) for p in game.findall('Player')]
    seats = {p['entity']:p['playerId'] for p in players}
    own = [p for p in game.findall('Player') if p.find('Deck') is not None or p.get('isMainPlayer')=='true']
    recorder_evidence = None
    if not own and provider == 'hsreplay':
        recorder_evidence = packet_recorder(game)
        if recorder_evidence:
            own = [p for p in game.findall('Player') if integer(p,'playerID') == recorder_evidence['playerId']]
    if len(own) != 1: raise ValueError('recording perspective is not uniquely identified')
    own_id = integer(own[0],'playerID')
    deck_counts = Counter(c.get('id') for c in own[0].findall('./Deck/Card'))
    # Firestone keeps its decklist in review metadata. Do not infer it from revealed cards.
    if not deck_counts and metadata and isinstance(metadata.get('playerDecklist'),str):
        by_dbf = {c.get('dbfId'):cid for cid,c in support.cards.items()}
        try:
            decoded_cards = _decode_deckstring_cards(metadata['playerDecklist'])
            deck_counts = Counter({by_dbf[dbf]:count for dbf,count in decoded_cards})
        except (ValueError, KeyError): pass
    deck = [{'cardId':cid, 'count':n, 'name':support.cards.get(cid,{}).get('name',cid)} for cid,n in sorted(deck_counts.items())]
    ids.update(deck_counts)
    def emit(op, x=None, **fields):
        events.append(dict(index=len(events), op=op, raw={} if x is None else {'xmlTag':x.tag, 'attributes':dict(x.attrib)}, **fields))
    emit('create_game', game=entity(game.find('GameEntity')), players=players)
    offers = {}; fs_pending = {}; next_choice = 0
    def part(x):
        error = x.get('error')
        return {'entity':integer(x,'entity'), 'playError':0 if error in (None,'INVALID','-1') else 1,
                'errorName':error, 'playErrorParam':integer(x,'errorParam'), 'powerKeyword':integer(x,'powerKeyword'),
                'targets':[part(t) for t in x.findall('Target')]}
    def visit(x):
        nonlocal next_choice
        t = x.tag
        if t in ('GameEntity','Player'): return
        if t in ('FullEntity','ShowEntity','ChangeEntity'):
            emit({'FullEntity':'full_entity','ShowEntity':'show_entity','ChangeEntity':'change_entity'}[t],x,**entity(x))
        elif t == 'TagChange':
            emit('tag_change',x,entity=integer(x,'entity'),tag=integer(x,'tag'),value=integer(x,'value'),
                 definitionChange=str(x.get('defChange','')).strip().upper() in ('DEF CHANGE','TRUE','1'))
        elif t == 'HideEntity': emit('hide_entity',x,entity=integer(x,'entity'),zone=integer(x,'zone'))
        elif t == 'Block':
            emit('block_start',x,blockType=integer(x,'type'),source=integer(x,'entity'),target=integer(x,'target'),
                 subOption=integer(x,'subOption',-1),effectCardId=x.get('effectCardId',''),effectIndex=integer(x,'effectIndex'),triggerKeyword=integer(x,'triggerKeyword'))
            for child in x: visit(child)
            emit('block_end')
        elif t == 'SubSpell':
            emit('sub_spell_start',x,spellPrefabGuid=x.get('spellPrefabGuid',''),source=integer(x,'source'),
                 targets=[integer(c,'entity') for c in x.findall('SubSpellTarget')])
            for child in x:
                if child.tag!='SubSpellTarget': visit(child)
            emit('sub_spell_end')
        elif t == 'SubSpellStart':
            emit('sub_spell_start',x,spellPrefabGuid=x.get('spellPrefabGuid',''),source=integer(x,'source'),
                 targets=[integer(c,'entity') for c in x.findall('SubSpellTarget')])
        elif t == 'SubSpellEnd':
            emit('sub_spell_end',x)
        elif t == 'ShuffleDeck': emit('shuffle_deck',x,playerId=integer(x,'playerId'))
        elif t == 'Choices':
            owner = integer(x,'entity') if provider=='hsreplay' else integer(x,'playerID')
            next_choice += 1
            key = integer(x,'id') if provider=='hsreplay' else next_choice
            c = dict(kind='entity_choices',choiceId=key,choiceType=integer(x,'type'),countMin=integer(x,'min'),
                     countMax=integer(x,'max'),entities=[integer(c,'entity') for c in x.findall('Choice')],
                     source=integer(x,'source'),playerId=seats[owner],unchoosable=[],hideChosen=False)
            if provider=='firestone':
                # A unique initial mulligan per player is paired by the XML's
                # player entity, then its label must pass zone-return verification.
                if c['choiceType']!=1:c['issues']=['firestone_choice_pairing_not_verified']
                if owner in fs_pending:
                    c.setdefault('issues',[]).append('overlapping_firestone_choices')
                    offers[fs_pending[owner]].setdefault('issues',[]).append('overlapping_firestone_choices')
                fs_pending[owner]=key
            offers[key]=c; emit('entity_choices',x,control=c)
        elif t == 'ChosenEntities':
            key = integer(x,'id') if provider=='hsreplay' else fs_pending.get(integer(x,'playerID'))
            if key not in offers:
                unknown[t]+=1;emit('unknown_xml_'+t,x);return
            offer = offers[key]
            if provider=='firestone':
                fs_pending.pop(integer(x,'playerID'),None)
                if any(integer(c,'entity') not in offer['entities'] for c in x.findall('Choice')):
                    offer.setdefault('issues',[]).append('firestone_answer_not_offered')
            emit('entities_chosen',x,control=dict(kind='entities_chosen',choiceId=key,choiceType=offer['choiceType'],
                 playerId=offer['playerId'],entities=[integer(c,'entity') for c in x.findall('Choice')]))
        elif t == 'Options':
            opts=[]
            for o in x.findall('Option'):
                opts.append({'type':integer(o,'type'),'nativeIndex':integer(o,'index'),'main':part(o),
                             'subOptions':[part(s) for s in o.findall('SubOption')]})
            emit('all_options',x,control=dict(kind='all_options',optionsId=integer(x,'id'),options=opts))
        elif t == 'SendOption':
            emit('send_option',x,option=integer(x,'option'),subOption=integer(x,'subOption',-1),
                 target=integer(x,'target'),position=integer(x,'position'))
        elif t in ('MetaData','SendChoices'):
            # State effects are in authoritative TagChanges; metadata and submitted
            # choices stay available as evidence, not a second choice resolution.
            emit('xml_'+t,x,xml=ET.tostring(x,encoding='unicode'))
        else:
            unknown[t]+=1; emit('unknown_xml_'+t,x,xml=ET.tostring(x,encoding='unicode'))
    for x in game: visit(x)
    rid = hashlib.sha256((provider+':'+external_id).encode()).hexdigest()[:32]
    build = root.get('build') or game.get('buildNumber')
    seed_tag=game.find("GameEntity/Tag[@tag='2042']")
    seed=seed_tag.get('value') if seed_tag is not None else game.get('gameSeed')
    accounts=sorted(((p.get('accountHi'),p.get('accountLo')) for p in game.findall('Player')),key=str)
    match_key=hashlib.sha256(json.dumps([build,seed,accounts]).encode()).hexdigest() if seed and len(accounts)==2 and all(a not in (None,'','0') and b not in (None,'','0') for a,b in accounts) else None
    recorder_key=hashlib.sha256(json.dumps([own[0].get('accountHi'),own[0].get('accountLo')]).encode()).hexdigest() if match_key else None
    source = {'provider':provider,'externalId':external_id,'sha256':hashlib.sha256(data).hexdigest(),
              'clientVersion':build,'parserVersion':'public-xml-v2','decisionPlayerId':own_id,
              'format':game.get('format',game.get('formatType')),'gameType':game.get('gameType',game.get('type')),
              'playedAt':game.get('ts') if provider=='hsreplay' else (metadata or {}).get('creationDate')}
    source.update(matchKey=match_key,recorderKey=recorder_key)
    if recorder_evidence:
        source.update(recorderEvidence=recorder_evidence, parserVersion='public-xml-v2-packet-seat')
    definitions = {cid:{k:c.get(k) for k in ('id','name','text','type','cost','attack','health','durability','tags')}
                   for cid in ids if (c:=support.cards.get(cid))}
    artifact = dict(format='solostone-observed-replay',version=2,replayId=rid,source=source,events=events,
                    recordedDeck=deck,cardDefinitions=definitions,unknownSemantics=dict(unknown),
                    cardCompatibility=[support.describe(cid) for cid in sorted(ids)],
                    eventKinds=dict(Counter(e['op'] for e in events)),controlKinds=dict(Counter(e['op'] for e in events if 'control' in e)),
                    powerHistoryEventCount=len(events),capabilities={'observedStatePlayback':True,'rulesResimulation':False,'continueMatch':False},
                    limitations=['Only recorder perspective is eligible.','Native options do not prove simulator equivalence.',
                                 'XML-only metadata and unknown nodes are retained.','No hidden-card or shuffled-order reconstruction.'])
    artifact_root = ROOT/'local' if artifact_root is None else Path(artifact_root)
    write(artifact_root/'replays'/f'{rid}.ssr.json',artifact)
    write(artifact_root/'replay-batch'/rid/'summary.json',dict(recordedDeck=deck,sourceSha256=source['sha256'],source=source))
    return artifact


def ingest(download_index, output, since='2026-11-01', policies=None, until=None, classes=None, resume=False, *, artifact_root=None, support=None, reject_source=None):
    output=Path(output); output.mkdir(parents=True,exist_ok=True); results=[]; seen=set()
    settings={'parser_version':'public-xml-v2','ingestion_version':3,'since':since,'until':until,'classes':classes,'policies':str(policies) if policies else None}
    previous=json.loads((output/'ingestion-report.json').read_text('utf-8')) if resume and (output/'ingestion-report.json').exists() else {}
    cached={(r.get('provider'),r.get('external_id')):r for r in previous.get('replays',[])} if previous.get('settings')==settings else {}
    support=support or SupportDirectory()
    index=json.loads(Path(download_index).read_text('utf-8'))
    for position, download in enumerate(index['replays'], 1):
        prior=cached.get((download.get('provider'),download.get('external_id')))
        if prior and prior.get('source_sha256')==download.get('sha256') and prior.get('status')=='exported' and Path(prior['samples_path']).is_file():
            if prior['source_sha256'] not in seen:
                results.append(prior);seen.add(prior['source_sha256'])
                continue
        entry={k:download.get(k) for k in ('provider','external_id','url','discovery_source')}
        if download.get('status')!='downloaded':
            results.append(entry|{'status':'not_downloaded','reason':download.get('status')});continue
        try:
            a=convert(download['xml_path'],download['provider'],download['external_id'],download.get('metadata'),support,artifact_root=artifact_root)
            src=a['source'];rid=a['replayId'];entry.update(replay_id=rid,source_sha256=src['sha256'],client_version=src['clientVersion'],played_at=src['playedAt'],match_key=src['matchKey'])
            if reject_source and (reason := reject_source(src,rid)):
                raise ValueError(reason)
            if src['sha256'] in seen:raise ValueError('duplicate_source')
            seen.add(src['sha256'])
            if src['format']!='2' or src['gameType']!='7':raise ValueError('not_ranked_standard')
            if not src['playedAt']:raise ValueError('missing_game_date')
            played=datetime.fromisoformat(src['playedAt'].replace('Z','+00:00'))
            if played.tzinfo is None:raise ValueError('game_date_timezone_unknown')
            day=played.astimezone(timezone(timedelta(hours=8))).date().isoformat()
            if day<since or until and day>=until:raise ValueError('outside_date_window')
            deck=a['recordedDeck']
            size=sum(c['count'] for c in deck)
            if size not in (20,30,40,50):raise ValueError('complete_supported_size_deck_unavailable')
            counts=Counter({c['cardId']:c['count'] for c in deck})
            if size==20 and counts['JAIL_430']!=1:raise ValueError('unverified_20_card_deck_rule')
            if size>20 and counts['JAIL_430']:
                raise ValueError('copied_opponent_starting_cards_not_separable')
            # The recorded 30-card deck includes Garona's two mandatory Fabled
            # companions. Admit this exact bundle only, never arbitrary tokens.
            allowed_bundle=set()
            for main, companions in FABLED_BUNDLES.items():
                bundle={main,*companions}
                if all(counts[c]==1 for c in bundle) and support.cards[main]['standardLegal']:
                    allowed_bundle.update(c for c in bundle if support.cards[c]['tags'].get('IS_FABLED_BUNDLE_CARD'))
            # The client recorded ranked Standard. A card banned in our fixed
            # snapshot can still appear in historical Standard games. Preserve
            # that difference; do not change the engine's legal deck catalogue.
            historical_bans={c['cardId'] for c in deck if support.cards.get(c['cardId'],{}).get('standardPool')
                             and support.cards[c['cardId']].get('collectible') and support.cards[c['cardId']].get('bannedInStandard')}
            illegal=[c['cardId'] for c in deck if not support.cards.get(c['cardId'],{}).get('standardLegal') and c['cardId'] not in allowed_bundle|historical_bans]
            if illegal:raise ValueError('outside_local_standard_snapshot:'+','.join(illegal))
            own=src['decisionPlayerId'];hero=None
            for event in a['events']:
                if event['op']=='full_entity' and event['tags'].get('50')==own and event['tags'].get('202')==3:
                    hero=event['cardId'];break
            hero_classes=support.cards.get(hero,{}).get('classes',[])
            cls=hero_classes[0] if len(hero_classes)==1 else None
            classes_supported = ('ROGUE','SHAMAN','WARRIOR','PALADIN','HUNTER','DRUID','WARLOCK','MAGE','PRIEST','DEMONHUNTER','DEATHKNIGHT')
            if cls in classes_supported:
                entry['class_evidence'] = 'xml_recorder_hero'
            elif src['provider'] == 'firestone':
                # Firestone publishes the recording player's class alongside the XML.
                # An unrecognized hero printing can still carry a verified class.
                reported_class = str((download.get('metadata') or {}).get('playerClass', '')).upper().replace(' ', '')
                if reported_class in classes_supported:
                    cls = reported_class
                    entry['class_evidence'] = 'firestone_review_playerClass'
            if cls not in classes_supported:
                raise ValueError('recorder_class_unknown:'+str(cls))
            if classes and cls.lower() not in classes:raise ValueError('class_filter:'+cls)
            entry['existing_family_matches']=family_matches(deck,cls.lower(),policies)
            report=export(rid,output/rid,artifact=a)
            samples=output/rid/'samples.jsonl'; rows=[json.loads(l) for l in samples.read_text('utf-8').splitlines()]
            known=[{'id':c['cardId'],'count':c['count']} for c in deck]
            for row in rows:
                row['meta'].update(provider=src['provider'],external_id=src['externalId'],training_scope='standard',recorded_modes=['standard'],played_at=src['playedAt'])
                row['input']['context']['knownDeck']=known
            samples.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),'utf-8')
            entry.update(status='exported',training_scope='standard',recorded_modes=['standard'],class_name=cls.lower(),events=len(a['events']),samples=len(rows),
                         samples_path=str(samples.resolve()),limited_decisions=report['limited_or_rejected'],engine_candidates_verified=False,
                         mulligans=sum(r['input']['context']['phase']=='mulligan' for r in rows),issues=report['issues'],
                         mandatory_fabled_companions=sorted(allowed_bundle))
            entry['banned_in_local_snapshot']=sorted(historical_bans)
            entry['recorded_deck_size']=sum(c['count'] for c in deck)
        except (ValueError,KeyError) as exc:entry.update(status='quarantined',reason=str(exc))
        results.append(entry)
        if position % 25 == 0:
            write(output/'ingestion-report.json',{'settings':settings,'replays':results})
            write(output/'standard-dataset-index.json',{'replays':[r for r in results if r['status']=='exported']})
    write(output/'ingestion-report.json',{'settings':settings,'replays':results})
    write(output/'standard-dataset-index.json',{'replays':[r for r in results if r['status']=='exported']})
    return results


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('download_index',type=Path)
    p.add_argument('--output',type=Path,default=ROOT/'local/training-public');p.add_argument('--since',default='2026-11-01')
    p.add_argument('--policies',type=Path)
    p.add_argument('--until',help='Exclusive Beijing calendar date');p.add_argument('--classes',nargs='+')
    p.add_argument('--resume',action='store_true')
    args=p.parse_args();results=ingest(args.download_index,args.output,args.since,args.policies,args.until,args.classes,args.resume)
    print(json.dumps({'status':dict(Counter(r['status'] for r in results)), 'samples':sum(r.get('samples',0) for r in results),
        'mulligans':sum(r.get('mulligans',0) for r in results), 'classes':dict(Counter(r.get('class_name') for r in results if r['status']=='exported'))},ensure_ascii=False))
