from search import *
g=match.load(WORK/'replay-64141891-0.json'); g=match.load(g['path'])
with open(WORK/'prove-bridge.log','a') as log:
 b=match.Engine(match.RUN,log)
 try:
  known,raw,ss=prepare(g,b)
  for row in g['trace'][:64]:raw=b.send(dict(command='act',revision=raw['revision'],index=row[3][0]))
  r=b.send(dict(command='plan_strict',revision=raw['revision'],path=[13],randomChoices=[]))
  steps,after=verify(b,g,1,64,[13])
  assert r['status']=='win' and after['over'] and not after['faulted'] and after['players'][1]['result']=='WON'
  match.save(WORK/'proof-single-64141891-0.json',dict(step=64,route=[13],outcomes=steps,strict=r['status']))
  print(steps)
 finally:b.close()
