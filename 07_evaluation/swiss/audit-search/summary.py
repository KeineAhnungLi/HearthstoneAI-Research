from pair import m,OUT
from collections import Counter
f=m.load(m.HOME/'frozen.json')['entrants']
R=m.load(OUT/'matches.json')
for r in R:
 if r['delta'] or f[r['op']]['hero'] in ('deathknight','demonhunter'):print(r)
for k in ('all','m01-mage1','m01-mage2','m01-mage3','demonhunter','deathknight'):
 a=[r for r in R if k in ('all',r['id'],f[r['op']]['hero'])]
 print(k,len(a),sum(r['actual'] for r in a),sum(r['base'] for r in a),Counter(r['delta'] for r in a))
