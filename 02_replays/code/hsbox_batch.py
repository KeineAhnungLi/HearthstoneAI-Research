"""Serial, resumable local HSBox replay extraction.

Protocol field meanings reference HearthSim/hsproto pegasusgame.proto (13.0).
Newer fields are preserved as wire data, never silently dropped.
Network HSAR conversion still requires the official client's local cache.
"""
import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import time
from hearthstone.enums import GameTag
from hsbox_replay import download, inspect, ID_PATTERN, MAX_BYTES
from hsbox_wire import fields, one, packets, varint

VERSION = 4
KINDS = {1:'full_entity',2:'show_entity',3:'hide_entity',4:'tag_change',5:'create_game',6:'block_start',7:'block_end',8:'meta_data',9:'change_entity',10:'reset_game',11:'sub_spell_start',12:'sub_spell_end',14:'cached_dormant_tag',15:'shuffle_deck'}

def signed(value):
    return value-(1<<64) if isinstance(value,int) and value >= 1<<63 else value

def repeated_ints(data, number):
    result=[]
    for f,w,v in fields(data):
        if f!=number:continue
        if w==0:result.append(signed(v))
        elif w==2:
            pos=0
            while pos<len(v):
                n,pos=varint(v,pos);result.append(signed(n))
        else:raise ValueError('unexpected repeated integer wire type')
    return result

def decode_control(opcode,data):
    """Current local Pegasus serializers confirm these tags; keep wire fields too."""
    result={'opcode':opcode,'wireFields':raw_fields(data)}
    if opcode==17:
        return dict(result,kind='entity_choices',choiceId=one(data,1),choiceType=one(data,2),
                    countMin=one(data,4),countMax=one(data,5),entities=repeated_ints(data,6),source=one(data,7,0),
                    playerId=one(data,8),hideChosen=bool(one(data,9,0)),unchoosable=repeated_ints(data,10))
    if opcode==13:
        chosen=one(data,3,b'')
        return dict(result,kind='entities_chosen',choiceId=one(chosen,1),entities=repeated_ints(chosen,2),
                    playerId=one(data,4),choiceType=one(data,5),choiceWireFields=raw_fields(chosen))
    if opcode==14:
        def sub(data):
            return {'entity':one(data,1),'playError':signed(one(data,4,0)),
                    'playErrorParam':signed(one(data,5,0)),'powerKeyword':signed(one(data,6,0)),
                    'targets':[{'entity':one(v,1),'playError':signed(one(v,2,0)),'playErrorParam':signed(one(v,3,0))}
                               for f,w,v in fields(data) if f==3 and w==2], 'wireFields':raw_fields(data)}
        return dict(result,kind='all_options',optionsId=one(data,1),options=[
            {'type':one(v,1),'main':sub(one(v,2)) if one(v,2) is not None else None,
             'subOptions':[sub(x) for a,b,x in fields(v) if a==3 and b==2], 'wireFields':raw_fields(v)}
            for f,w,v in fields(data) if f==2 and w==2])
    return None

def raw_fields(data):
    return [{'field':f,'wire':w,'value':v if isinstance(v,int) else base64.b64encode(v).decode()} for f,w,v in fields(data)]

def tag_name(number):
    try: return GameTag(number).name
    except ValueError: return f'UNKNOWN_{number}'

def tags(data, number):
    return [{'tag':one(v,1),'name':tag_name(one(v,1,0)),'value':signed(one(v,2))} for f,w,v in fields(data) if f==number and w==2]

def entity(data, full=False):
    result={'entity':one(data,1),'tags':tags(data,3 if full else 2)}
    if full:
        result['cardId']=one(data,2,b'').decode('utf-8')
        result['definitionTags']=tags(data,4)
    return result

def decode_event(kind, data):
    result={'kind':KINDS.get(kind,f'unknown_{kind}'),'field':kind,'wireFields':raw_fields(data)}
    if kind in (1,2,9): result.update(entity(data,True))
    elif kind in (4,14):
        result.update(entity=one(data,1),tag=one(data,2),value=signed(one(data,3)),definitionChange=bool(one(data,4,0)))
        result['tagName']=tag_name(result['tag'])
    elif kind==3: result.update(entity=one(data,1),zone=one(data,2))
    elif kind==6:
        result.update(blockType=one(data,1),source=one(data,3),target=one(data,4),subOption=one(data,2),
                      effectCardId=one(data,5,b'').decode('utf-8'),effectIndex=signed(one(data,6)),triggerKeyword=signed(one(data,7)))
    elif kind==11:
        result.update(spellPrefabGuid=one(data,1,b'').decode('utf-8'),source=one(data,2,0),targets=repeated_ints(data,3))
    elif kind==15:result.update(playerId=one(data,1))
    elif kind==10:
        create=one(data,1)
        if create is None:raise ValueError('reset_game has no create-game snapshot')
        snapshot=decode_event(5,create)
        result.update(game=snapshot['game'],players=snapshot['players'],sourceIsRewind=bool(one(data,2,0)))
    elif kind==5:
        result['game']=entity(one(data,1,b''))
        result['players']=[{'playerId':one(v,1),'entity':entity(one(v,4,b''))} for f,w,v in fields(data) if f==2 and w==2]
    return result

def write_json(path, value):
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    temp.replace(path)

def parse_local(path, output):
    if path.stat().st_size>MAX_BYTES: raise ValueError('local replay exceeds 64 MiB')
    data=path.read_bytes()
    if data[:4]!=b'HSAR' or data[4:8]==b'\0\0\0\1': raise ValueError('requires decoded local HSAR, not network envelope')
    body=data[4:]; version=one(body,1)
    if version not in (1,2): raise ValueError(f'unsupported local container marker {version}')
    digest=hashlib.sha256(data).hexdigest()
    summary_path=output/'summary.json'
    if summary_path.exists():
        old=json.loads(summary_path.read_text(encoding='utf-8'))
        if old.get('sourceSha256')==digest and old.get('parserVersion')==VERSION and all((output/n).exists() for n in ['packets.jsonl','events.jsonl','control-events.jsonl','source.hsar']): return old
    output.mkdir(parents=True,exist_ok=True)
    (output/'source.hsar').write_bytes(data)
    counts=Counter(); event_counts=Counter(); control_counts=Counter(); unknown=Counter(); turns=[]; packet_count=event_count=0
    with (output/'packets.jsonl.tmp').open('w',encoding='utf-8') as pf, (output/'events.jsonl.tmp').open('w',encoding='utf-8') as ef, (output/'control-events.jsonl.tmp').open('w',encoding='utf-8') as cf:
        for index,(offset,ticks,opcode,payload) in enumerate(packets(one(body,23,b''))):
            counts[opcode]+=1;packet_count+=1
            base={'packetIndex':index,'offset':offset,'timestampRaw':ticks,'secondsAssuming100ns':ticks/10000000}
            pf.write(json.dumps(dict(base,opcode=opcode,payloadBase64=base64.b64encode(payload).decode()))+'\n')
            if opcode!=19:
                control=decode_control(opcode,payload)
                if control:
                    cf.write(json.dumps(dict(base,**control),ensure_ascii=False)+'\n');control_counts[control['kind']]+=1
                continue
            for f,w,v in fields(payload):
                if f!=1 or w!=2:
                    unknown[f'packet19_field_{f}']+=1;continue
                for kind,wire,ev in fields(v):
                    if wire!=2: raise ValueError('unexpected history event wire type')
                    decoded=decode_event(kind,ev);event_counts[decoded['kind']]+=1
                    if kind not in KINDS:unknown[decoded['kind']]+=1
                    if kind==4 and decoded['tag']==20: turns.append({'eventIndex':event_count,'turn':decoded['value'],**base})
                    ef.write(json.dumps(dict(base,eventIndex=event_count,**decoded),ensure_ascii=False)+'\n');event_count+=1
    for name in ['packets.jsonl','events.jsonl','control-events.jsonl']:(output/(name+'.tmp')).replace(output/name)
    deck=one(body,22,b'');cards=[]
    for f,w,v in fields(deck):
        if f==5 and w==2:
            card=one(v,3,b'');cards.append({'cardId':one(card,1,b'').decode(),'name':one(card,2,b'').decode(),'count':one(v,1),'rawFields':raw_fields(v)})
    summary={'parserVersion':VERSION,'localContainerMarker':version,'sourceSha256':digest,'sourceBytes':len(data),'status':'parsed-partial-semantics','playable':False,
             'clientVersion':one(body,2,b'').decode(),'names':[one(body,8,b'').decode(),one(body,9,b'').decode()],
             'startUnix':one(body,11),'endUnix':one(body,12),'packetCount':packet_count,'eventCount':event_count,
             'packetTypes':dict(counts),'eventKinds':dict(event_counts),'controlKinds':dict(control_counts),'unknownSemantics':dict(unknown),'turnMarkers':turns,
             'recordedDeck':cards,'mainCardCountAssumingField1Count':sum(c['count'] or 0 for c in cards),
             'limitations':['New event types and fields retained without claiming full semantic decoding.','Other packet types are preserved raw.','Timestamp unit inferred from duration, not verified from client source.','Recorded deck may not describe opponent or hidden cards.','No board playback or SoloStone continuation.']}
    write_json(summary_path,summary)
    return summary

def run_once(ids, cache, output, fetch):
    results=[]
    for replay_id in ids:
        row={'replayId':replay_id}
        try:
            if not ID_PATTERN.fullmatch(replay_id):raise ValueError('invalid replay ID')
            dest=output/replay_id;local=cache/replay_id
            if local.is_file():
                summary=parse_local(local,dest)
                row.update(status=summary['status'],packets=summary['packetCount'],events=summary['eventCount'],summary=str((dest/'summary.json').resolve()))
            else:
                dest.mkdir(parents=True,exist_ok=True);network=dest/'network.hsar'
                if fetch and not network.exists():network.write_bytes(download(replay_id))
                if network.exists(): write_json(dest/'network.json',inspect(network.read_bytes(),expected_id=replay_id))
                row.update(status='needs-client-conversion',reason='Official client has not produced the decoded cache; automatic conversion is not yet implemented.')
        except Exception as exc:row.update(status='error',error=str(exc))
        results.append(row)
        write_json(output/'manifest.json',{'parserVersion':VERSION,'results':results})
    return results

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ids',type=Path,help='one replay ID per line; deduplicated')
    p.add_argument('--cache',type=Path,default=Path.home()/'Documents/HSAng/replays')
    p.add_argument('--output',type=Path,default=Path(__file__).parent/'local/replay-batch')
    p.add_argument('--fetch',action='store_true',help='download missing network envelopes (does not decrypt)')
    p.add_argument('--watch-seconds',type=int,default=0,help='bounded cache watcher; skips unchanged parsed files')
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    ids=list(dict.fromkeys(x.strip().lower() for x in a.ids.read_text(encoding='utf-8-sig').splitlines() if x.strip() and not x.startswith('#'))) if a.ids else sorted(x.name for x in a.cache.iterdir() if ID_PATTERN.fullmatch(x.name))
    deadline=time.monotonic()+max(0,a.watch_seconds)
    while True:
        results=run_once(ids,a.cache,a.output,a.fetch);print(json.dumps(results,ensure_ascii=False),flush=True)
        if time.monotonic()>=deadline or all(x['status']=='parsed-partial-semantics' for x in results):break
        time.sleep(min(3,max(0,deadline-time.monotonic())))

if __name__=='__main__':main()
