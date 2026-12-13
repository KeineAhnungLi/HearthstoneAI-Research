from replay import *
def candidates(v):
 e,p,q=info(v)
 seen=set()
 for i,a in enumerate(v['legal_actions']):
  k=a['kind']; c=e.get(a.get('source'),{}); t=e.get(a.get('target'),{}); cid=c.get('id'); txt=(c.get('text') or '').lower()
  key=(k,cid if k=='play' else a.get('source'),c.get('cost'),a.get('target'),a.get('branch'),tuple(a.get('selected',[])))
  if key in seen:continue
  seen.add(key)
  if t.get('ref')==q['hero']:yield i
  elif k=='attack' and t.get('taunt'):yield i
  elif k in ('choose','prepare','activate'):yield i
  elif k=='play' and (cid in ('GAME_005','SW_108t','CORE_SW_108','CATA_EVENT_401','CORE_EX1_012','CATA_458','TLC_364','END_025') or
      c.get('type')=='SPELL' and (('deal' in txt and (not t or t.get('taunt'))) or 'mana crystal' in txt) or
      c.get('type')=='MINION' and ('spell damage' in txt or 'charge' in txt)):yield i
def lethal(b,raw,ss,known,v,cap=72):
 if not list(candidates(v)):return None,0
 queue=[((),[],v)]
 nodes=0
 while queue:
  path,labels,u=queue.pop(0)
  if len(path)>=5:continue
  for j in candidates(u):
   if nodes>=cap:return None,nodes
   nodes+=1
   n=path+(j,)
   names=labels+[label(u,u['legal_actions'][j])]
   r=b.send(dict(command='plan_strict',revision=raw['revision'],path=list(n),randomChoices=[]))
   if r['status']=='win':return (n,names),nodes
   w=r.get('state')
   if r['status']=='progress' and w and not w['faulted'] and w['turn']==raw['turn'] and w['current']==raw['current']:
    if w['over']:
     if next(p for p in w['players'] if p['entity']==raw['current'])['result']=='WON':return (n,names),nodes
    else:queue.append((n,names,view(ss,w,known)))
 return None,nodes
def verify(b,g,mage,step,path):
 known,raw,ss=prepare(g,b); steps=[]
 for row in g['trace'][:step]:raw=b.send(dict(command='act',revision=raw['revision'],index=row[3][0]))
 for j in path:
  v=view(ss,raw,known[mage]); names=label(v,v['legal_actions'][j])
  raw=b.send(dict(command='act',revision=raw['revision'],index=j))
  steps.append([names,[(p['hero']['health'],p['hero']['armor'],p['result']) for p in raw['players']]])
 return steps,raw
def check(b,targets=None):
 total=collections.Counter()
 for path,g,mage,rival in games():
  if targets and path.stem not in targets:continue
  dest=WORK/('search-'+path.name)
  if dest.exists():continue
  dump=WORK/('replay-'+path.name)
  if not dump.exists():continue
  rows={x['step']:x for x in match.load(dump)['observed'] if x['row'][7]<=12 and x['row'][9]>1}
  known,raw,ss=prepare(g,b)
  hits=[];count=collections.Counter()
  for i,row in enumerate(g['trace']):
   if i in rows:
    v=view(ss,raw,known[mage])
    assert match.digest(v)[:20]==row[-1]
    ans,n=lethal(b,raw,ss,known[mage],v)
    count.update(root=1,nodes=n,capped=int(n>=72))
    if ans:
     hits.append(dict(step=i,turn=row[0],current=row,route=ans))
     break
   raw=b.send(dict(command='act',revision=raw['revision'],index=row[3][0]))
  for hit in hits:
   steps,after=verify(b,g,mage,hit['step'],hit['route'][0])
   assert after['over'] and not after['faulted'] and after['players'][mage]['result']=='WON'
   hit['outcomes']=steps
   print('WIN',path.name,hit,flush=True)
  match.save(dest,dict(path=str(path),order=g['order'],rival=rival,hits=hits,count=count))
  total.update(games=1,**count)
  if total['games']%10==0:print(total,flush=True)
if __name__=='__main__':
 with open(WORK/'search-bridge.log','a') as log:
  b=match.Engine(match.RUN,log)
  try:check(b,set(sys.argv[1:]))
  finally:b.close()

