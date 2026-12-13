"""Second-wave halves: explicit executable rules, no card-text inference."""
from fireplace.cards.utils import *
from hearthstone.enums import Zone,SpellSchool,Race,CardType
from standard_assemble_expansion_manifest import HALVES
HOLY_SPELL=FuncSelector(lambda entities,source:[c for c in entities if c.type==CardType.SPELL and c.data.tags.get(GameTag.SPELL_SCHOOL)==SpellSchool.HOLY])

def run(s,actions):s.game.queue_actions(s,actions)

def effect(s,p,cid):
    from standard_kindred import draw_matching
    from standard_candidates import HighestMinion
    if cid not in HALVES:return False
    simple={
      'BE_152':[Give(p,'BE_152t')],'BE_349':[Summon(p,'BE_349t')*2],
      'BE_552':[Give(p,'BE_553t')],'BE_859':[Draw(p)*getattr(s,'atk',0)],
      'BE_998':[Destroy(RANDOM_ENEMY_MINION)],'CAP_003':[Draw(p)],
      'CATA_133':[Buff(FRIENDLY_MINIONS-SELF,'LOCAL_ASM_11')],
      'CATA_304':[Hit(s,4)],'CATA_305':[Buff(s,'LOCAL_ASM_HP3')],
      'CATA_475':[Hit(ENEMY_CHARACTERS,2)],'CATA_476':[Summon(p,'CATA_476t')],
      'CATA_999':[Hit(p.opponent.hero,4)],'CORE_AV_337':[Summon(p,'AV_337t')*2],
      'CORE_BAR_878':[Summon(p,'BAR_878t')],'CORE_EX1_383':[Summon(p,'EX1_383t')],
      'CORE_LOOT_368':[Summon(p,'CS2_065')*3],
      'CORE_NX2_028':[GainArmor(p.hero,4),Draw(p)],'CORE_OG_031':[Summon(p,'OG_031a')],
      'CORE_TTN_843':[Summon(p,'TTN_843t1')],'CORE_ULD_133':[Draw(p)],
      'CS3_024':[HighestMinion(p)],'CS3_025':[Buff(FRIENDLY_HAND+MINION,'LOCAL_ASM_11')],
      'DINO_132':[Hit(RANDOM_ENEMY_MINION,5)],
      'DINO_421':[Buff((FRIENDLY_HAND|FRIENDLY_DECK)+MINION,'LOCAL_ASM_33')],
      'EDR_253':[Draw(p)],'EDR_471':[GainArmor(p.hero,1),Buff(s,'LOCAL_ASM_ATK1')],
      'EDR_492':[Summon(p,'EDR_492t')*3],
      'EDR_861':[GainEmptyMana(ALL_PLAYERS,1)],
      'END_021':[Buff(FRIENDLY_HAND+(MINION|WEAPON),'LOCAL_ASM_ATK2')],
      'FIR_778':[Hit(ENEMY_MINIONS,9)],'JAIL_376':[Buff(FRIENDLY_MINIONS+DAMAGED,'LOCAL_ASM_12')],
      'JAIL_440':[Summon(p,'HERO_11bpt')*2],'JAIL_450':[Summon(p,'HERO_11bpt')],
      'JAIL_513':[Buff(s,'LOCAL_ASM_STATS',max_health=len(p.hand))],
      'JAIL_883':[GiveReborn(s)],
      'RLK_223':[Hit(RANDOM_ENEMY_CHARACTER,2)],'RLK_708':[Draw(p)],
      'TIME_051':[Buff(s,'LOCAL_ASM_STATS',atk=getattr(s,'atk',0))],
      'TIME_059':[Summon(p,'TIME_059')*2],
      'TIME_062':[Taunt(s),GiveDivineShield(s)],
      'TIME_100':[Buff(FRIENDLY_HAND+MINION,'LOCAL_ASM_11')],
      'TIME_605':[Summon(p,ExactCopy(SELF))],
      'TIME_720':[Buff(s,'LOCAL_ASM_STATS',max_health=getattr(s,'health',0))],
      'TIME_871':[Buff(s,'LOCAL_ASM_22')*Count(ALL_MINIONS+DAMAGED)],
      'TLC_225':[Summon(p,'TLC_249')],'TLC_237':[Summon(p,'TLC_237t')*4],
      'TLC_233':[Buff((FRIENDLY_MINIONS-SELF)+(ATK<=2),'LOCAL_ASM_SMALL_TAUNT')],
      'TLC_256':[GiveDivineShield(s)],'TLC_427':[Give(p,'WW_001t')],
      'TLC_443':[Summon(p,'TLC_443t')],'TLC_478':[Hit(ALL_MINIONS,1)],
      'TLC_480':[Buff(ENEMY_MINIONS,'LOCAL_ASM_SET11')],
      'TLC_833':[Summon(p,'TLC_903t')],'TLC_840':[Hit(p.opponent.hero,2)],
      'TTN_907':[Draw(p)*2],
    }
    if cid in simple:run(s,simple[cid])
    elif cid=='BE_855':run(s,[Buff(p.hero,'LOCAL_ASM_HERO_ATK',atk=s.atk)])
    elif cid=='CORE_BAR_551':
        for cost in (1,2,3):draw_matching(s,lambda c:c.type==CardType.SPELL and c.cost==cost)
    elif cid=='CORE_KAR_061':
        for race in (Race.BEAST,Race.DRAGON,Race.MURLOC):draw_matching(s,lambda c:c.type==CardType.MINION and (race in c.races or Race.ALL in c.races))
    elif cid=='CORE_YOD_026':run(s,[Buff(RANDOM_FRIENDLY_MINION,'LOCAL_ASM_STATS',atk=s.atk)])
    elif cid=='EDR_890':
        if p.hand:run(s,[Buff(p.hand[-1],'LOCAL_HAND_DISCOUNT',_xcost=2)])
    elif cid=='END_008':p.used_mana=max(0,p.used_mana-2)
    elif cid=='RLK_511':draw_matching(s,lambda c:c.type==CardType.SPELL and c.data.tags.get(GameTag.SPELL_SCHOOL)==SpellSchool.FROST)
    elif cid=='TLC_623':run(s,[Buff(RANDOM((FRIENDLY_MINIONS-SELF)+DAMAGED),'LOCAL_ASM_22')])
    elif cid=='TLC_822':run(s,[Buff(RANDOM(FRIENDLY_HAND+BEAST),'LOCAL_HAND_DISCOUNT',_xcost=1)])
    else:raise AssertionError(cid)
    return True

def extend_script(attrs,trigger,action):
    if trigger=='battle_dragon':
        attrs['tags'][GameTag.BATTLECRY]=True
        attrs['play']=Find(FRIENDLY_HAND+DRAGON)&action
    checks={
      'end_full':lambda s:s.health==s.max_health,
      'end_mana':lambda s:s.controller.mana>0,
      'end_no_attack':lambda s:s.num_attacks==0,
    }
    if trigger in checks:
        attrs['events']=OWN_TURN_END.on(lambda s,*_:action if checks[trigger](s) else [])
    elif trigger=='all_end':attrs['events']=TURN_END.on(action)
    elif trigger=='draw':attrs['events']=Draw(CONTROLLER).on(action)
    elif trigger=='holy_after':attrs['events']=Play(CONTROLLER,HOLY_SPELL).after(action)
    elif trigger=='self_attack_on':attrs['events']=Attack(SELF).on(action)
    elif trigger=='self_attack_after':attrs['events']=Attack(SELF).after(action)

class Blessing:
    requirements={PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Buff(TARGET,'LOCAL_ASM_23')
class Stone:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,3)
class Set11:
    atk=SET(1)
    max_health=SET(1)
class HeroAttack(buff()):events=TURN_END.on(Destroy(SELF))
ENCHANTS={'LOCAL_ASM_HP3':buff(health=3),'LOCAL_ASM_33':buff(3,3),
 'LOCAL_ASM_STATS':buff(),'LOCAL_ASM_ATK2':buff(atk=2),'LOCAL_ASM_12':buff(1,2),
 'LOCAL_ASM_REBORN':buff(reborn=True),'LOCAL_ASM_TAUNT_SHIELD':buff(taunt=True,divine_shield=True),
 'LOCAL_ASM_SHIELD':buff(divine_shield=True),'LOCAL_ASM_SMALL_TAUNT':buff(1,1,taunt=True),
 'LOCAL_ASM_SET11':Set11,'LOCAL_ASM_HERO_ATK':HeroAttack}
CUSTOM={'BE_152t':Blessing,'WW_001t':Stone}
