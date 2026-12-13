from replay import *
g=match.load(HOME/'league/r01/64131571-0.json')
with open(WORK/'bridge-test.log','a') as log:
 b=match.Engine(match.RUN,log)
 try:
  known,raw,ss=prepare(g,b)
  for row in g['trace'][:81]:raw=b.send(dict(command='act',revision=raw['revision'],index=row[3][0]))
  for i in (12,22,31,32):
   r=b.send(dict(command='plan_strict',revision=raw['revision'],path=[i],randomChoices=[]))
   print(i,r.keys(),r['status'],r.get('reason'))
   if 'state' in r:
    print([(p['hero'].get('health'),p['hero'].get('armor')) for p in r['state']['players']])
    v=view(ss,r['state'],known[0])
    print([(j,label(v,a)) for j,a in enumerate(v['legal_actions']) if a['target']==v['context']['players'][1]['hero']])
 finally:b.close()
