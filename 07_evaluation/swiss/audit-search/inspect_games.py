import json,sys
from collections import Counter
from pathlib import Path
from pair import m
from tactics.compare import carddb
H=m.HOME; db=carddb(); entrants=m.load(H/'frozen.json')['entrants']
def tx(a):return '/'.join(db.get(k,k) if k else '-' for k in a[1:4])
def bl(t):return f"T{t[0]} ({t[6]}/{t[7]} {t[8]}费) {tx(t[3])} <- {tx(t[4]) if t[4] else '-'} {t[5]}"
records=[]
for d in sorted((H/'league').glob('r*')):
 for pp in m.load(d/'complete.json')['games']:
  for k in [pp['a'],pp['b']]:
   if k not in ('m01-mage1','m01-mage2','m01-mage3'):continue
   op=pp['a'] if pp['b']==k else pp['b']
   for row in pp['games']:
    g=m.load(d/row['file']); i=g['order'].index(k); ch=[(j+1,t) for j,t in enumerate(g['trace']) if t[1]==i and t[4]]
    records.append((k,op,d.name,g,ch))
    if entrants[op]['hero'] not in ('deathknight','demonhunter'):continue
    print(k,op,d.name,row['file'], g['winner'])
    for j,t in ch:print(j,bl(t))
print(Counter(t[5] for _,_,_,_,ch in records for _,t in ch))
