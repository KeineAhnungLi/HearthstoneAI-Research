from pair import m,OUT
from collections import Counter
R=m.load(OUT/'matches.json')
f=m.load(m.HOME/'frozen.json')['entrants']
def cls(r):return f[r['op']]['hero']
print('different',sum(bool(r['step'])for r in R),'total',len(R))
print('dh+dks gamereasons')
for c in ('demonhunter','deathknight'):
 count=Counter()
 for r in R:
  if cls(r)==c:count.update(t[5] for t in m.load(m.HOME/'league'/f"r{r['round']:02d}"/r['file'])['trace'] if t[1]==r['seat'] and t[4])
 print(c,count)
for n,k,src,special in [(1,'m01-mage2','64132001-1.m01-mage2.orig..json',None),(2,'m01-mage1','64141661-0.m01-mage1.orig..json',None),(2,'m01-mage1','64141661-0.m01-mage1.except.27,28.json',27),(8,'m01-mage2','64201971-1.m01-mage2.except.13.json',13),(1,'m01-mage1','64131531-0.m01-mage1.except.8.json',8)]:
 obj=m.load(OUT/src)
 stem=src.split('.')[0]
 orig=m.load(m.HOME/'league'/f'r{n:02d}'/(stem+'.json'))
 assert obj['opening']==orig['opening'] and obj['order']==orig['order'] and obj['first']==orig['first'] and obj['seed']==orig['seed']
 if special:
  assert orig['trace'][special-1][10]==obj['trace'][special-1][10]
  assert orig['trace'][special-1][4]==obj['trace'][special-1][3]
  assert orig['trace'][:special-1]==obj['trace'][:special-1]
 else:
  assert orig['trace']==obj['trace']
 print('verified',src,obj['winner'])
