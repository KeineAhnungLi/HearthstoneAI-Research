"""Project adapters for cost lifetimes, damage history and compound prefixes."""
from copy import deepcopy
from fireplace import cards
from fireplace.cards.utils import *
from fireplace.actions import Choice,TargetedAction,GameAction,EventListener
from fireplace.dsl.lazynum import LazyNum
from hearthstone.enums import Zone,Race,CardType
from standard_assemble_lifecycle_manifest import HALVES

COMPANIONS=('NEW1_032','NEW1_033','NEW1_034')

def run(s,actions):return s.game.queue_actions(s,actions)

class FirstSpellDamage(GameAction):
    PLAYER=ActionArg()
    def do(self,s,p):self.broadcast(s,EventListener.ON,p)

def spell_damage(s,amount):
    if amount<=0 or s.type!=CardType.SPELL:return
    p=s.controller;first=getattr(p,'assemble_spell_damage_turn',-1)!=s.game.turn
    p.assemble_spell_damage_turn=s.game.turn
    if first:run(s,[FirstSpellDamage(p)])

def dragon_breath(card,amount):
    """Intrinsic generated damage survives ordinary and exact copying."""
    amount=max(0,amount)
    def install(c):
        script=type('DragonBreath',(),{'requirements':{PlayReq.REQ_TARGET_TO_PLAY:0},'play':Hit(TARGET,amount)})
        c.data=cards.db.merge(c.id,deepcopy(cards.db[c.id]),script)
        c.data.strings[GameTag.CARDTEXT]={'zhCN':f'造成 {amount} 点伤害。','enUS':f'Deal {amount} damage.'}
        c.requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
        c.custom_card=True;c.create_custom_card=install;c.breath_damage=amount
    install(card);return card

class CompanionChoice(Choice):
    choice_kind='companion'
    title='选择并召唤一个动物伙伴'
    description='米莎、雷欧克或霍弗。直接召唤，不加入手牌；战场满时无法召唤。'
    public_label='选择动物伙伴'
    def choose(self,option):
        if option not in self.cards:raise ValueError('动物伙伴选项已失效')
        super().choose(option)
        run(self.source,[Summon(self.player,option)])

def effect(s,p,cid):
    if cid not in HALVES:return False
    simple={
      'BE_008':[Buff(p,'LOCAL_ASM_NEXT_SPELL')],
      'CORE_BT_416':[Buff(p,'LOCAL_ASM_NEXT_DEMON')],
      'CORE_CATA_001':[Buff(p,'LOCAL_ASM_FREE_DEMON')],
      'CORE_SCH_713':[Buff(p.opponent,'LOCAL_ASM_SPELL_TAX',store_card=s.game.turn)],
      'CATA_458':[Buff((FRIENDLY_HAND|FRIENDLY_DECK)+SPELL,'LOCAL_ASM_SPELLPOWER')],
      'CATA_483':[Summon(p,ExactCopy(SELF))],
      'CATA_487':[Buff(s,'LOCAL_ASM_ATK2')],
      'CORE_SW_047':[Buff(RANDOM(FRIENDLY_HAND+MINION),'LOCAL_ASM_55')],
      'DINO_404':[Buff(FRIENDLY_MINIONS-SELF,'LOCAL_KINDRED_RUSH')],
      'EDR_540':[Draw(p)],'EDR_847':[Buff(p,'LOCAL_ASM_FREE_POWER')],
      'EDR_942':[GiveDivineShield(p.hero)],'END_004':[Draw(p),Draw(p)],
      'TIME_021':[Buff(p.hero,'LOCAL_ASM_HERO_IMMUNE')],
      'TLC_226':[Summon(p,ExactCopy(SELF))],
      'TLC_429':[Summon(p,'TLC_429t')*2],
      'TLC_903':[Buff(p.hero,'LOCAL_KINDRED_HERO5')],
      'TLC_257':[Buff(p,'LOCAL_ASM_COST_FIVE')],
    }
    if cid in simple:run(s,simple[cid])
    elif cid=='CATA_464':run(s,[Give(p,dragon_breath(p.card('CATA_464t',source=s),s.atk))])
    elif cid=='DINO_138':
        field=[c for c in p.opponent.field if not c.dormant and not c.dead]
        targets=field[:1]+(field[-1:] if len(field)>1 else [])
        run(s,[Hit(c,6) for c in targets])
    elif cid=='EDR_853':run(s,[Summon(p,s.game.random.choice(COMPANIONS))])
    elif cid=='MEND_301':
        if len(p.field)<7:run(s,[CompanionChoice(p,[p.card(cid,source=s) for cid in COMPANIONS])])
    else:raise AssertionError(cid)
    return True

class Condition(TargetedAction):
    TARGET=ActionArg();KIND=ActionArg();RESULT=ActionArg()
    def do(self,s,p,kind,result):
        from standard_kindred import active
        if (kind in {'kindred','kindred_draw_death'} and active(s)) or (kind=='battle_spell_damage' and getattr(p,'assemble_spell_damage_turn',-1)==s.game.turn):
            from standard_assemble import Effect
            run(s,[Effect(p,result)])

class DeathDiscount(LazyNum):
    def evaluate(self,s):return -sum(c.type==CardType.MINION and c.turn_killed==s.game.turn for c in s.game.graveyard)

def extend_script(attrs,trigger,action,second):
    from standard_assemble import Effect
    if trigger in {'battle_immune','battle_death_discount','battle_spell_damage'}:
        attrs['tags'][GameTag.BATTLECRY]=True
        attrs['play']=Condition(CONTROLLER,trigger,second) if trigger=='battle_spell_damage' else Effect(CONTROLLER,second)
        if trigger=='battle_immune':attrs['update']=Refresh(FRIENDLY_HERO,{GameTag.CANT_BE_DAMAGED:True})
        elif trigger=='battle_death_discount':attrs['cost_mod']=DeathDiscount()
    elif trigger in {'kindred','kindred_draw_death'}:
        attrs['play']=Condition(CONTROLLER,trigger,second)
        if trigger=='kindred_draw_death':
            from standard_kindred import SpellDraw
            attrs['deathrattle']=SpellDraw(CONTROLLER);attrs['tags'][GameTag.DEATHRATTLE]=True
    elif trigger=='neutral_after':
        neutral=FuncSelector(lambda entities,s:[c for c in entities if c.data.card_class==CardClass.NEUTRAL])
        attrs['events']=Play(CONTROLLER,neutral).after(action)
    elif trigger=='friend_shield_lost':attrs['events']=LosesDivineShield(FRIENDLY_MINIONS).after(action)
    elif trigger=='first_spell_damage':attrs['events']=FirstSpellDamage(CONTROLLER).on(action)
    elif trigger=='repeat_minion':
        attrs['events']=Play(CONTROLLER,MINION).after(lambda s,p,c,target:action if c is not s and any(x.id==c.id for x in p.cards_played_this_game) else [])

class RemoveMarker(TargetedAction):
    def do(self,s,_):s.remove()
class ExpireNextOwnEnd(TargetedAction):
    def do(self,s,_):
        if s.game.turn>s.store_card:s.remove()
class NextSpell:
    update=Refresh(FRIENDLY_HAND+SPELL,{GameTag.COST:-1})
    events=[Play(CONTROLLER,SPELL).on(RemoveMarker(CONTROLLER)),TURN_END.on(RemoveMarker(CONTROLLER))]
class NextDemon:
    update=Refresh(FRIENDLY_HAND+DEMON,{GameTag.COST:-2})
    events=Play(CONTROLLER,DEMON).on(RemoveMarker(CONTROLLER))
class FreeDemon:
    update=Refresh(FRIENDLY_HAND+DEMON,{GameTag.COST:SET(0)})
    events=[Play(CONTROLLER,DEMON).on(RemoveMarker(CONTROLLER)),TURN_END.on(RemoveMarker(CONTROLLER))]
class SpellTax:
    def apply(self,target):self.controller=target
    update=Refresh(FRIENDLY_HAND+SPELL,{GameTag.COST:1})
    events=OWN_TURN_END.on(ExpireNextOwnEnd(CONTROLLER))
class FreePower:
    update=Refresh(FRIENDLY_HERO_POWER,{GameTag.COST:SET(0)})
    events=Activate(CONTROLLER,FRIENDLY_HERO_POWER).after(RemoveMarker(CONTROLLER))
class HeroImmune(buff(immune=True)):
    events=OWN_TURN_BEGIN.on(RemoveMarker(CONTROLLER))
class CostFive:update=Refresh(FRIENDLY_HAND+MINION,{GameTag.COST:SET(5)})
class Leokk:update=Refresh(FRIENDLY_MINIONS-SELF,{GameTag.ATK:1})
ENCHANTS={'LOCAL_ASM_NEXT_SPELL':NextSpell,'LOCAL_ASM_NEXT_DEMON':NextDemon,
          'LOCAL_ASM_FREE_DEMON':FreeDemon,'LOCAL_ASM_SPELL_TAX':SpellTax,
          'LOCAL_ASM_FREE_POWER':FreePower,'LOCAL_ASM_HERO_IMMUNE':HeroImmune,
          'LOCAL_ASM_COST_FIVE':CostFive,'LOCAL_ASM_55':buff(5,5),
          'LOCAL_ASM_SPELLPOWER':buff(spellpower=1)}
CUSTOM={'NEW1_033':Leokk}
