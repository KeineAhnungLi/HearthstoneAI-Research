"""Server authority for standard decks; unimplemented cards fail closed."""
from collections import Counter
import catalog
from standard_rules import rune_union,RUNE_NAMES
from standard_support import SUPPORTED,HEROES,DEFAULTS

def preset(hero='MAGE'):
 if not isinstance(hero,str) or hero not in HEROES:raise ValueError('不支持的职业')
 return {'heroClass':hero,'cards':DEFAULTS[hero]*2}

def validate(body):
 if not isinstance(body,dict):raise ValueError('牌组必须为对象')
 hero=body.get('heroClass');ids=body.get('cards')
 if not isinstance(ids,list) or len(ids)>60 or any(not isinstance(x,str) or len(x)>100 for x in ids):raise ValueError('cards 必须是最多 60 个卡牌 ID 的数组')
 errors=[];records=[]
 if not isinstance(hero,str) or hero not in HEROES:errors.append({'code':'hero_unsupported','message':'请选择已开放的 11 个职业之一'})
 if len(ids)!=30:errors.append({'code':'deck_size','message':'牌组必须为 30 张'})
 for cid,count in Counter(ids).items():
  c=catalog.detail(cid)
  if not c:errors.append({'cardId':cid,'code':'unknown_card','message':'卡牌不存在'});continue
  records.append(c)
  if not c['standardLegal']:errors.append({'cardId':cid,'code':'not_standard','message':'不属于当前标准合法卡池，或已禁用'})
  if hero not in c['classes'] and 'NEUTRAL' not in c['classes']:errors.append({'cardId':cid,'code':'wrong_class','message':'职业不匹配'})
  if count>(1 if c['rarity']=='LEGENDARY' else 2):errors.append({'cardId':cid,'code':'too_many_copies','message':'超过单卡张数上限'})
  if cid not in SUPPORTED:errors.append({'cardId':cid,'code':'not_implemented','message':'效果尚未实现，不能用于好友对战'})
 runes=rune_union(records) if hero=='DEATHKNIGHT' else (0,0,0)
 if sum(runes)>3:errors.append({'code':'rune_conflict','message':f'符文需求冲突：鲜血 {runes[0]}、冰霜 {runes[1]}、邪恶 {runes[2]}，合计超过 3 枚符文'})
 return {'valid':not errors,'heroClass':hero,'count':len(ids),'errors':errors,'runeRequirements':dict(zip(RUNE_NAMES,runes)),'deck':{'heroClass':hero,'cards':ids[:]}}

def require(body):
 result=validate(body)
 if not result['valid']:raise ValueError('；'.join((e.get('cardId','')+' '+e['message']).strip() for e in result['errors'])[:1000])
 return result['deck']
