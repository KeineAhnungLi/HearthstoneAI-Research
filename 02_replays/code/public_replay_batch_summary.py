"""Summarize actual download and cleaned-observation counts for a public batch."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parent


def summarize():
    folder=ROOT/'local/public-replays-overnight-1119'
    download=json.loads((folder/'month-index.json').read_text('utf-8'))
    links=json.loads((folder/'public-links.json').read_text('utf-8'))['replays']
    merged=json.loads((folder/'combined-download-index.json').read_text('utf-8'))['replays']
    pages=json.loads((folder/'listing-pages.json').read_text('utf-8'))
    cleaned=json.loads((ROOT/'local/training-overnight-all-1119/ingestion-report.json').read_text('utf-8'))['replays']
    classes=defaultdict(lambda:dict(views=0,decisions=0,mulligans=0,limited_decisions=0))
    issues=Counter()
    for row in cleaned:
        if row['status']!='exported':continue
        c=classes[row['class_name']];c['views']+=1;c['decisions']+=row['samples'];c['mulligans']+=row['mulligans'];c['limited_decisions']+=row['limited_decisions']
        issues.update(row.get('issues',{}))
    valid=[r for r in download['replays'] if r['status']=='downloaded']
    dates=sorted(r['played_beijing'] for r in valid)
    result={'updated_utc':datetime.now(timezone.utc).isoformat(),'discovered_links':len(links),'download_status':download['status_counts'],
            'saved_listing_pages':len(pages),'next_listing_page':pages[-1].get('next'),
            'merged_unique_xml':len(merged),
            'downloaded_xml':len(valid),'download_providers':dict(Counter(r['download']['provider'] for r in valid)),
            'date_range_beijing':[dates[0],dates[-1]] if dates else None,
            'cleaned_views':len(cleaned),'clean_status':dict(Counter(r['status'] for r in cleaned)),
            'quarantine_reasons':dict(Counter(r.get('reason') for r in cleaned if r['status']!='exported')),
            'classes':dict(classes),'exported_decisions':sum(c['decisions'] for c in classes.values()),
            'exported_mulligans':sum(c['mulligans'] for c in classes.values()),'limited_decisions':sum(c['limited_decisions'] for c in classes.values()),
            'decision_limit_reasons':dict(issues),
            'limits':['Listing traversal is partial, not the entire month.',
                      'Counts are exported recorder views before trainer-level cross-provider deduplication.',
                      'Native legal options are observed evidence; engine resimulation equivalence is not certified.',
                      'GPU training status is separate from successful download/export.']}
    dedup=ROOT/'local/training-overnight-all-1119/match-dedup-report.json'
    if dedup.exists():result['match_dedup']=json.loads(dedup.read_text('utf-8'))
    (folder/'batch-summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
    return result


if __name__=='__main__':
    result=summarize();print(json.dumps({k:v for k,v in result.items() if k not in ('classes','limits','decision_limit_reasons')},ensure_ascii=True))
