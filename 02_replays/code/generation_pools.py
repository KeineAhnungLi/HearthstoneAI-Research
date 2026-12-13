"""Candidate membership comes from the current legal catalogue, never legacy DB."""
import json,sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from hearthstone.enums import Race,GameTag,SpellSchool
from standard_rules import runes

DB=Path(__file__).parent/'data/catalog.sqlite'
POOL_NAMES={'spell','mage_spell','shaman_spell','holy','nature','shadow','fel','demon','dragon','beast',
            'pirate','mechanical','elemental','cheap_dragon','big_taunt','one_deathrattle',
            'outcast','deathrattle','paladin','blood','cost_spell','cost_card','taunt',
            'one','legendary','cost_minion','other_class','undead','minion','warrior_minion','rogue_gift','cost_demon','big_spell','fire','weapon','budget_mechanical','budget_minion','cost_beast','rewind','class_rewind'}
POOL_NAMES.update({'naga','murloc','cost_dragon','cost_elemental','cost_murloc'})
# These standard cards explicitly request historical (non-standard) pools.
# Keep them visible as missing, rather than silently removing them from totals.
OUTSIDE_SCOPE={'TIME_016':'原机制要求历史圣骑士机械池，尚未实现；机制所需非标准组件允许使用，但不可组牌',
 'TIME_857':'原机制要求历史奥术法术池，尚未实现；机制所需非标准组件允许使用，但不可组牌',
 'TIME_052':'按用户要求排除琥珀守卫，不接入'}

@lru_cache(maxsize=2)
def _records(version):
    with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        return [json.loads(r[0]) for r in db.execute('SELECT data FROM cards WHERE standard_pool=1 AND banned=0 AND collectible=1')]

def races(card):
    found={card['tags'].get('CARDRACE')}
    for name,value in card['tags'].items():
        if not value:continue
        tag=getattr(GameTag,name,None)
        if tag is None and name.isdigit():tag=int(name)
        if tag is not None:
            race=Race.get_race_for_game_tag(tag)
            if race is not None:found.add(int(race))
    return found

def candidates(pool,hero=None,source=None,cost=None,*,destination='hand'):
    if destination not in {'hand','board'}:raise ValueError('Unknown generation destination')
    if pool not in POOL_NAMES:raise ValueError('Unknown generation pool: '+str(pool))
    if pool in {'cost_spell','cost_card','cost_minion','cost_demon','budget_mechanical','cost_beast','cost_dragon','cost_elemental','cost_murloc'} and (type(cost) is not int or cost<0):
        raise ValueError('A nonnegative integer cost is required for this pool')
    result=[]
    for c in _records(DB.stat().st_mtime_ns):
        t=c['tags'];kind=c['type']
        if destination=='board' and t.get('COLOSSAL'):continue
        # Official Black Empire developer Q&A: Old Gods follow Titan random
        # generation restrictions. Explicit named effects/copies are separate.
        if t.get('OLD_GOD') or t.get('TITAN'):continue
        # Patch 26.0.4: triple-rune cards cannot be randomly generated or
        # Discovered from the general collection. Deck/hand copies are separate.
        if sum(runes(c))>=3:continue
        if c['id']==source:continue
        if pool=='other_class':
            if not hero or hero in c['classes'] or 'NEUTRAL' in c['classes']:continue
        elif hero and not ({hero,'NEUTRAL'}&set(c['classes'])):continue
        if pool=='spell' and kind!='SPELL':continue
        if pool=='weapon' and kind!='WEAPON':continue
        if pool=='budget_mechanical' and not (kind=='MINION' and c['cost']<=cost and {int(Race.MECHANICAL),int(Race.ALL)}&races(c)):continue
        if pool=='big_spell' and not (kind=='SPELL' and c['cost']>=5):continue
        if pool=='minion' and kind!='MINION':continue
        if pool=='budget_minion' and not (kind=='MINION' and c['cost']<=cost):continue
        if pool=='cost_beast' and not (kind=='MINION' and c['cost']==cost and {int(Race.BEAST),int(Race.ALL)}&races(c)):continue
        if pool in {'cost_dragon','cost_elemental','cost_murloc'} and not (kind=='MINION' and c['cost']==cost and {int(getattr(Race,pool[5:].upper())),int(Race.ALL)}&races(c)):continue
        if pool=='rewind' and not t.get('REWIND'):continue
        if pool=='class_rewind' and not (t.get('REWIND') and 'NEUTRAL' not in c['classes']):continue
        if pool=='cost_demon' and not (kind=='MINION' and c['cost']==cost and {int(Race.DEMON),int(Race.ALL)}&races(c)):continue
        if pool=='warrior_minion' and not (kind=='MINION' and 'WARRIOR' in c['classes']):continue
        if pool=='rogue_gift' and not (kind=='MINION' and any(t.get(k) for k in ['COMBO','BATTLECRY','STEALTH'])):continue
        if pool=='mage_spell' and not (kind=='SPELL' and 'MAGE' in c['classes']):continue
        if pool=='shaman_spell' and not (kind=='SPELL' and 'SHAMAN' in c['classes']):continue
        if pool in ('holy','nature','shadow','fel','fire') and not (kind=='SPELL' and t.get('SPELL_SCHOOL')==int(getattr(SpellSchool,pool.upper()))):continue
        if pool in ('demon','dragon','beast','pirate','mechanical','elemental','undead','naga','murloc') and not (kind=='MINION' and {int(getattr(Race,pool.upper())),int(Race.ALL)}&races(c)):continue
        if pool=='cheap_dragon' and not (kind=='MINION' and c['cost']<=3 and {int(Race.DRAGON),int(Race.ALL)}&races(c)):continue
        if pool=='big_taunt' and not (kind=='MINION' and c['cost']>=5 and t.get('TAUNT')):continue
        if pool=='one_deathrattle' and not (kind=='MINION' and c['cost']==1 and t.get('DEATHRATTLE')):continue
        if pool=='outcast' and not t.get('OUTCAST'):continue
        if pool=='deathrattle' and not (kind=='MINION' and t.get('DEATHRATTLE')):continue
        if pool=='paladin' and 'PALADIN' not in c['classes']:continue
        if pool=='blood' and not t.get('COST_BLOOD'):continue
        if pool=='cost_spell' and not (kind=='SPELL' and c['cost']==cost):continue
        if pool=='cost_card' and c['cost']!=cost:continue
        if pool=='taunt' and not (kind=='MINION' and t.get('TAUNT')):continue
        if pool=='one' and c['cost']!=1:continue
        if pool=='legendary' and not (kind=='MINION' and c['rarity']=='LEGENDARY'):continue
        if pool=='cost_minion' and not (kind=='MINION' and c['cost']==cost):continue
        result.append(c)
    return sorted(result,key=lambda c:c['id'])

def playable_ids(pool,hero=None,source=None,cost=None,*,destination='hand'):
    from standard_support import SUPPORTED
    return [c['id'] for c in candidates(pool,hero,source,cost,destination=destination) if c['id'] in SUPPORTED]

def report():
    from standard_support import SUPPORTED,LIMITED,RULE_PENDING
    from standard_batch6 import PENDING
    specs=[('CORE_BAR_541','spell','MAGE',None),('CORE_ONY_022','holy','PALADIN',None),
           ('CORE_BT_321','demon','DEMONHUNTER',None),('CORE_KAR_062','dragon','MAGE',None),
           ('CORE_WON_350','taunt','WARRIOR',None),('CORE_WON_096','one','WARLOCK',None),
           ('CORE_EDR_001','mage_spell',None,None),('CORE_UNG_912','beast',None,None),
           ('CORE_EX1_189','legendary',None,None),('CORE_REV_308','cost_minion',None,2),
           ('CORE_AT_062','beast',None,None)]
    specs += [('Core_UNG_072','taunt','WARRIOR',None),('EDR_465','dragon',None,None)]
    specs += [('CORE_BOT_256','cost_minion',None,n) for n in range(11)]
    specs += [('CORE_GIL_531','shaman_spell',None,None)]
    specs += [('EDR_493','demon',None,None)]
    from standard_assemble_generation_manifest import POOL_SPECS
    specs += [(cid,pool,hero,cost) for cid,entries in POOL_SPECS.items() for pool,hero,cost in entries]
    from standard_batch16 import POOL_SPECS as EXTRA_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in EXTRA_POOLS.items() for pool,hero,cost in entries]
    from standard_darkgift_manifest import POOL_SPECS as GIFT_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in GIFT_POOLS.items() for pool,hero,cost in entries]
    from standard_void_soul_manifest import POOL_SPECS as SOUL_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in SOUL_POOLS.items() for pool,hero,cost in entries]
    from standard_repeat_spell_manifest import POOL_SPECS as REPEAT_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in REPEAT_POOLS.items() for pool,hero,cost in entries]
    from standard_colossal_manifest import POOL_SPECS as COLOSSAL_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in COLOSSAL_POOLS.items() for pool,hero,cost in entries]
    from standard_fire_batch_manifest import POOL_SPECS as FIRE_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in FIRE_POOLS.items() for pool,hero,cost in entries]
    from standard_mech_pool_manifest import POOL_SPECS as MECH_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in MECH_POOLS.items() for pool,hero,cost in entries]
    from standard_hand_entry_manifest import POOL_SPECS as HAND_ENTRY_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in HAND_ENTRY_POOLS.items() for pool,hero,cost in entries]
    from standard_topdeck_manifest import POOL_SPECS as TOPDECK_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in TOPDECK_POOLS.items() for pool,hero,cost in entries]
    from standard_rewind_manifest import POOL_SPECS as REWIND_POOLS
    specs += [(cid,pool,hero,cost) for cid,entries in REWIND_POOLS.items() for pool,hero,cost in entries]
    allcards={c['id']:c for c in _records(DB.stat().st_mtime_ns)}
    rows=[]
    for cid,pool,hero,cost in specs:
        board_sources={'CORE_REV_308','CORE_BOT_256','EDR_465','CATA_723','DINO_431','JAIL_878','JAIL_912','TIME_872','CORE_GVG_114','TIME_049','CORE_KAR_077','BE_201','BE_854','CORE_WW_374','JAIL_730','JAIL_733','JAIL_732','JAIL_891'}
        board_sources.add('CORE_WON_337')
        board_sources.add('BE_900')
        board_sources.update({'TIME_014','TIME_038','TIME_602'})
        eligible=candidates(pool,hero,cid if hero else None,cost,destination='board' if cid in board_sources else 'hand')
        missing=[{'id':c['id'],'name':c['name'],'reason':OUTSIDE_SCOPE.get(c['id'],PENDING.get(c['id'],'卡牌效果尚未完成'))} for c in eligible if c['id'] not in SUPPORTED]
        rows.append({'cardId':cid,'name':allcards[cid]['name'],'pool':pool,'hero':hero,'cost':cost,
                     'total':len(eligible),'implemented':len(eligible)-len(missing),'missing':missing,
                     'limitedCandidates':[{'id':c['id'],'name':c['name']} for c in eligible if c['id'] in LIMITED],
                     'rulePendingCandidates':[{'id':c['id'],'name':c['name'],'reason':RULE_PENDING[c['id']]} for c in eligible if c['id'] in RULE_PENDING],
                     'complete':not missing and not any(c['id'] in LIMITED or c['id'] in RULE_PENDING for c in eligible)})
    from standard_fixed_pools_manifest import POOLS,SOURCES
    import catalog
    fixed=[]
    for pool,ids in POOLS.items():
        fixed.append({'pool':pool,'name':'魔种' if pool=='dreadseed' else '邪能野兽',
            'total':len(ids),'implemented':len(ids),'complete':True,'deckLegal':False,
            'selection':'uniform_independent_with_replacement',
            'sources':[{'id':cid,'name':allcards[cid]['name']} for cid,key in SOURCES.items() if key==pool],
            'members':[{'id':cid,'name':catalog.detail(cid)['name'],'mechanismOnly':True} for cid in ids]})
    from historical_pools import report as historical_report,dependency_report
    return {'format':'standard','excludesBanned':True,'excludesTripleRunes':True,'excludesOldGodsAndTitans':True,'fixedPools':fixed,'historicalPools':historical_report(),'historicalDependencies':dependency_report(),'policy':'普通发现／随机生成使用当前标准合法收藏卡并排除三符文牌、古神和泰坦；历史资源与固定衍生物按原机制隔离实现，不开放非标准组牌',
            'note':'完整需要无缺失且候选自身无已知池限制；已接入不等于完整。发现按实际英雄职业筛选；此表展示原职业示例，史学家以法师示例。缺失列表是待实现候选，不表示已可用。', 'pools':rows}
