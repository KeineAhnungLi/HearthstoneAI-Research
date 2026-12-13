"""Compare the actual recent 30-card lists to the public, unsealed replay views. No hidden holdout data."""
from pathlib import Path
from bs4 import BeautifulSoup
from collections import Counter
import sqlite3
import csv,json,re
ROOT=Path(__file__).resolve().parent
D=ROOT/'diagnostics/meta-1213'
def read(f):return json.loads(f.read_bytes())
def dump(path,d):path.write_text(json.dumps(d,indent=2,ensure_ascii=False),encoding='utf8')
names={'cthun-druid':'克苏恩德','zee-shaman':'随从萨','zee-cthun-shaman':'克苏恩随从萨'}
def savecsv(f,rows):
 with f.open('w',encoding='utf-8-sig',newline='') as stream:
    w=csv.DictWriter(stream,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def main():
 h=BeautifulSoup((D/'past-3.html').read_bytes(),'html.parser')
 db=(ROOT.parent/'repair-1212/v3722/hearthstone/data/catalog.sqlite').resolve()
 catalog={k:json.loads(v) for k,v in sqlite3.connect(db.as_uri()+'?immutable=1&mode=ro',uri=True).execute('select id,data from cards')}
 lists={}
 for el in h.select('a[href^="/decks/"]'):
    wrap=el.parent.parent
    if not wrap.select_one('button[data-card-name]'):continue
    slug=wrap.select_one('a[href^="/meta/"]')['href'].split('/')[2].split('?')[0]
    if slug not in names:continue
    fid=el['href'].split('/')[2].split('?')[0];cards=[]
    for btn in wrap.select('button[data-card-name]'):
        which=btn['data-card-preview'].split('/')[-1].split('.')[0]
        n=2 if '×2' in btn.get_text('',strip=True) else 1
        cards.extend([which]*n)
    assert len(cards)==30
    missing=[k for k in cards if k not in catalog]
    lists[fid]=dict(slug=slug,name=names[slug],url='https://hsmonk.com'+el['href'],cards=cards,
      card_names=[catalog[k]['name'] if k in catalog else k for k in cards],missing=missing,
      minions=sum(catalog.get(k,{}).get('type')=='MINION' for k in cards),
      display=wrap.parent.get_text(' ',strip=True).split('◆',1)[0])
 assert len(lists)==6
 dump(D/'lists.json',lists)
 meta=read(D/'offline/frozen_meta.json')
 ssr={r['source_sha256']:r for r in read(ROOT.parent/'replay-repair-1203/corpus/ssr-inventory.json') if r['status']!='protected'}
 rows=[];covered=Counter();maximum=Counter()
 for r in meta:
    x=Counter(r['deck'])
    if sum(x.values())!=30:continue
    matches={f:sum((x&Counter(t['cards'])).values()) for f,t in lists.items()}
    for f,n in matches.items():
        maximum[f]=max(maximum[f],n)
        if n>=24:covered[f]+=1
    choices=[k for k,d in lists.items() if (('BE_013' in x)==('BE_013' in d['cards'])) and (('JAIL_800' in x)==('JAIL_800' in d['cards']))]
    if not choices:continue
    closest=max(choices,key=matches.get)
    if matches[closest]<24:continue
    if lists[closest]['slug'].startswith('zee') and 'JAIL_800' not in x:continue
    if ('BE_013' in x)!=('BE_013' in lists[closest]['cards']):continue
    src=ssr[r['source_sha256']];pid=src['provider_id'].split(':',1)[-1]
    url='https://replays.firestoneapp.com/?reviewId='+pid if src['provider']=='firestone' else 'https://hsreplay.net/replay/'+pid
    entry=dict(replay=r['replay_id'],date=r['time'][:19],version=r['client'],match=r['match_key'] or r['replay_id'],
       nearest=closest,kind=lists[closest]['name'],shared=matches[closest],family=r['family'],opp_class=r.get('enemy'),
       public_initial_opponent_ids=' '.join(sorted(r.get('revealed',{}))),url=url)
    rows.append(entry)
 rows.sort(key=lambda r:r['date'],reverse=True)
 savecsv(D/'historical_candidates.csv',rows)
 print('matching lists',[(k,v['name'],v['minions'],v['missing'],maximum[k],covered[k])for k,v in lists.items()])
 for n in names.values():
    rs=[x for x in rows if x['kind']==n];print(n,len(rs),len({x['match']for x in rs}),Counter(x['family']for x in rs),rs[0]['date'] if rs else None)
    print([(x['date'][:10],x['replay'],x['public_initial_opponent_ids'][:83])for x in rs if x['opp_class']==14][:2])
if __name__=='__main__':main()
