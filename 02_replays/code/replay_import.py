"""Convert decoded HSBox observations to the C# Bridge replay contract.

An observation timeline is not a simulation save or a list of legal player actions.
Raw events stay attached so unknown fields can be decoded later without data loss.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent))
from hsbox_replay import ID_PATTERN
from hsbox_batch import parse_local, write_json
from support_directory import SupportDirectory

FORMAT='solostone-observed-replay'


def convert(replay_id, cache=None, *, source_path=None, artifact_root=None, support=None):
    if not isinstance(replay_id,str) or not ID_PATTERN.fullmatch(replay_id):raise ValueError('录像 ID 格式无效')
    artifact_root = Path(artifact_root) if artifact_root is not None else ROOT/'local'
    folder=artifact_root/'replay-batch'/replay_id
    source=folder/'source.hsar'
    if cache is not None:source=Path(cache)/replay_id
    if source_path is not None:source=Path(source_path)
    if not source.is_file():raise ValueError('没有已转换的本地录像缓存；本接口不会操作盒子')
    summary=parse_local(source,folder)
    support=support or SupportDirectory()
    events=[];ids=set()
    def entity(e):
        cid=e.get('cardId') or ''
        if cid:ids.add(cid)
        return {'entity':e['entity'],'cardId':cid,'tags':{str(t['tag']):t['value'] for t in e.get('tags',[])},
                'definitionTags':{str(t['tag']):t['value'] for t in e.get('definitionTags',[])}}
    for line in (folder/'events.jsonl').read_text('utf-8').splitlines():
        e=json.loads(line);kind=e['kind']
        out={'index':len(events),'historyEventIndex':e['eventIndex'],'packet':e['packetIndex'],'timestampRaw':e['timestampRaw'],'op':kind,'raw':e}
        if kind in ('create_game','reset_game'):
            out.update(game=entity(e['game']),players=[{'playerId':p['playerId'],**entity(p['entity'])} for p in e['players']])
            if kind=='reset_game':out['sourceIsRewind']=e['sourceIsRewind']
        elif kind in ('full_entity','show_entity','change_entity'):out.update(entity(e))
        elif kind in ('tag_change','cached_dormant_tag'):out.update(entity=e['entity'],tag=e['tag'],value=e['value'],definitionChange=e['definitionChange'])
        elif kind=='hide_entity':out.update(entity=e['entity'],zone=e['zone'])
        elif kind=='block_start':out.update({k:e[k] for k in ('blockType','source','target','subOption','effectCardId','effectIndex','triggerKeyword')})
        elif kind=='sub_spell_start':out.update(spellPrefabGuid=e['spellPrefabGuid'],source=e['source'],targets=e['targets'])
        elif kind=='shuffle_deck':out.update(playerId=e['playerId'])
        events.append(out)
    for line in (folder/'control-events.jsonl').read_text('utf-8').splitlines():
        e=json.loads(line)
        events.append({'packet':e['packetIndex'],'timestampRaw':e['timestampRaw'],'op':e['kind'],'control':e,'raw':e})
    events.sort(key=lambda e:e['packet'])
    for index,e in enumerate(events):e['index']=index
    deck=summary.get('recordedDeck',[])
    ids.update(c['cardId'] for c in deck)
    compatibility=[support.describe(cid) for cid in sorted(ids)]
    definitions={cid:{k:card.get(k) for k in ('id','name','text','type','cost','attack','health','durability','tags')}
                 for cid in ids if (card:=support.cards.get(cid))}
    artifact={'format':FORMAT,'version':2,'replayId':replay_id,
        'source':{'provider':'hsbox','sha256':summary['sourceSha256'],'clientVersion':summary['clientVersion'],
                  'parserVersion':summary['parserVersion'],'packetCount':summary['packetCount'],
                  'reportedNames':summary['names'],'nameSeatMapping':'unverified'},
        'capabilities':{'observedStatePlayback':True,'rulesResimulation':False,'continueMatch':False},
        'limitations':['Unrecognized event kinds are retained; named event coverage is not full rules-state reconstruction.',
                       'Hidden identities remain unknown until revealed; no future lookahead.',
                       'Shuffle invalidates observed deck positions; its message does not reveal the new order.',
                       'Recorded choices/options are evidence, not executable SoloStone action handles.',
                       'Client random seed, hidden triggers and complete opponent deck are unavailable.',
                       'Recorded names are preserved without assuming their seat order.',
                       'This is an observed-state replay, not a SoloStone Game snapshot.'],
        'unknownSemantics':summary['unknownSemantics'],'powerHistoryEventCount':summary['eventCount'],
        'eventKinds':summary['eventKinds'],'controlKinds':summary['controlKinds'],'recordedDeck':deck,
        'cardCompatibility':compatibility,'cardDefinitions':definitions,'events':events}
    output=artifact_root/'replays';output.mkdir(parents=True,exist_ok=True)
    path=output/(replay_id+'.ssr.json');write_json(path,artifact)
    report={'replayId':replay_id,'format':FORMAT,'version':2,'eventCount':len(events),
            'powerHistoryEventCount':summary['eventCount'],'controlKinds':summary['controlKinds'],
            'sourceSha256':summary['sourceSha256'],'artifactSha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'path':str(path.resolve()),'unknownSemantics':summary['unknownSemantics'],
            'recordedDeckCardCount':sum(c['count'] for c in deck),
            'recordedDeckUnsupported':[support.describe(c['cardId']) for c in deck if c['cardId'] not in support.supported],
            'observedEngineMissing':[c for c in compatibility if not c['enginePresent']],
            'capabilities':artifact['capabilities']}
    write_json(folder/'backend-compatibility.json',report)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('replay_id');p.add_argument('--cache',type=Path)
    args=p.parse_args();print(json.dumps(convert(args.replay_id,args.cache),ensure_ascii=False,indent=2))
