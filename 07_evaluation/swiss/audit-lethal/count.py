from replay import *
xs=match.load(WORK/'scan.json')
s=collections.defaultdict(collections.Counter)
for path,rival,c,n in xs:s[rival].update(games=1,decisions=c,snapshots=n)
print(s)
s=collections.defaultdict(collections.Counter)
for f in WORK.glob('search-*.json'):
 row=match.load(f); s[row['rival']].update(games=1,**row['count'])
 for hit in row['hits']:
  s[row['rival']]['has_proof']+=1
  print(Path(row['path']).name,hit['step'],hit['turn'],*[R[z]['name'] for z in row['order']],hit['route'])
print(s)
