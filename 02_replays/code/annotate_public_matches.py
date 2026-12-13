"""Add anonymous cross-provider match/view keys to existing cleaned summaries."""
from collections import Counter
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parent


def keys(path):
    root=ET.parse(path).getroot();game=root.find('Game');players=game.findall('Player')
    own=[p for p in players if p.find('Deck') is not None or p.get('isMainPlayer')=='true']
    seed_tag=game.find("GameEntity/Tag[@tag='2042']")
    seed=seed_tag.get('value') if seed_tag is not None else game.get('gameSeed')
    accounts=sorted(((p.get('accountHi'),p.get('accountLo')) for p in players),key=str)
    if not seed or len(own)!=1 or len(accounts)!=2 or not all(a not in (None,'','0') and b not in (None,'','0') for a,b in accounts):
        return None,None
    build=root.get('build') or game.get('buildNumber')
    match=hashlib.sha256(json.dumps([build,seed,accounts]).encode()).hexdigest()
    recorder=hashlib.sha256(json.dumps([own[0].get('accountHi'),own[0].get('accountLo')]).encode()).hexdigest()
    return match,recorder


def annotate(download_index, dataset):
    raw={(r['provider'],r['external_id']):r for r in json.loads(Path(download_index).read_text('utf-8'))['replays']}
    path=Path(dataset);index=json.loads(path.read_text('utf-8'));views=Counter();matched=0
    for row in index['replays']:
        r=raw.get((row.get('provider'),row.get('external_id')))
        if not r:continue
        match,recorder=keys(r['xml_path']);row.update(match_key=match,recorder_key=recorder)
        summary=ROOT/'local/replay-batch'/row['replay_id']/'summary.json'
        s=json.loads(summary.read_text('utf-8'));s.setdefault('source',{}).update(matchKey=match,recorderKey=recorder)
        summary.write_text(json.dumps(s,ensure_ascii=False,indent=2),'utf-8')
        if match and recorder:matched+=1;views[match,recorder]+=1
    path.write_text(json.dumps(index,ensure_ascii=False,indent=2),'utf-8')
    report={'cleaned_views':len(index['replays']),'views_with_match_key':matched,'unique_matches':len({m for m,v in views}),
            'duplicate_view_encodings':sum(n-1 for n in views.values()),
            'training_rule':'Prefer HSReplay for duplicate recorder views; split all perspectives of a match together.'}
    (path.parent/'match-dedup-report.json').write_text(json.dumps(report,indent=2),'utf-8')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('downloads');p.add_argument('dataset');a=p.parse_args()
    print(json.dumps(annotate(a.downloads,a.dataset)))
