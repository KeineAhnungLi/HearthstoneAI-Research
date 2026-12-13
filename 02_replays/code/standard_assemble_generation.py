"""Explicit generation halves with server-owned private choices and pool bounds."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Choice
from hearthstone.enums import SpellSchool,Race
from standard_assemble_generation_manifest import HALVES
from standard_deck_actions import PutOnTop

def run(s,actions):return s.game.queue_actions(s,actions)

class PoolChoice(Choice):
    def choose(self,c):
        super().choose(c)
        if self.temporary:
            from standard_temporary import make_temporary
            make_temporary(self.source,c)
        if self.discount:run(self.source,[Buff(c,'LOCAL_HAND_DISCOUNT',_xcost=self.discount)])
        run(self.source,[PutOnTop(self.player,c) if self.to_deck else Give(self.player,c)])

class DiscoverPool(TargetedAction):
    TARGET=ActionArg();POOL=ActionArg();COST=ActionArg()
    def __init__(self,target,pool,cost=None,*,any_class=False,to_deck=False,discount=0,temporary=False):
        super().__init__(target,pool,cost)
        self.any_class=any_class;self.to_deck=to_deck;self.discount=discount
        self.temporary=temporary
    def do(self,s,p,pool,cost):
        from generation_pools import playable_ids
        ids=playable_ids(pool,None if self.any_class else p.hero.data.card_class.name,s.id,cost)
        if not ids:return
        selected=s.game.random.sample(ids,min(3,len(ids)))
        choice=PoolChoice(p,[p.card(cid,source=s) for cid in selected])
        choice.to_deck=self.to_deck;choice.discount=self.discount
        choice.temporary=self.temporary
        run(s,[choice])

class RandomPool(TargetedAction):
    TARGET=ActionArg();POOL=ActionArg();COST=ActionArg()
    def __init__(self,target,pool,cost=None,*,summon=False,discount=0,temporary=False):
        super().__init__(target,pool,cost)
        self.summon=summon;self.discount=discount
        self.temporary=temporary
    def do(self,s,p,pool,cost):
        from generation_pools import playable_ids
        ids=playable_ids(pool,hero=p.hero.data.card_class.name if pool=='other_class' else None,cost=cost,destination='board' if self.summon else 'hand')
        if not ids:return
        c=p.card(s.game.random.choice(ids),source=s)
        if self.temporary:
            from standard_temporary import make_temporary
            make_temporary(s,c)
        if self.discount:run(s,[Buff(c,'LOCAL_HAND_DISCOUNT',_xcost=self.discount)])
        run(s,[Summon(p,c) if self.summon else Give(p,c)])

def effect(s,p,cid):
    if cid not in HALVES:return False
    if cid in {'BE_256','TLC_522'}:
        from standard_autocast import CastFixed,CastRandomStandard
        run(s,[CastFixed(p,'EX1_129') if cid=='TLC_522' else CastRandomStandard(p,3)])
        return True
    if cid in {'EDR_841','TLC_479'}:
        from standard_fixed_pools import SummonFixedPool
        run(s,[SummonFixedPool(p,'dreadseed' if cid=='EDR_841' else 'fel_beast')])
        return True
    simple={
      'BE_150':[DiscoverPool(p,'spell',to_deck=True,discount=2)],
      'BE_264':[RandomPool(p,'outcast')],
      'CATA_474':[RandomPool(p,'holy',discount=3)],
      'CATA_484':[DiscoverPool(p,'cost_spell',1,any_class=True)],
      'CATA_556':[RandomPool(p,'cheap_dragon')],
      'CATA_723':[RandomPool(p,'cost_minion',4,summon=True),RandomPool(p,'cost_minion',4,summon=True)],
      'CORE_DRG_024':[RandomPool(p,'pirate')],
      'CORE_LOE_039':[DiscoverPool(p,'mechanical')],
      'CORE_RLK_066':[DiscoverPool(p,'blood')],
      'DINO_431':[RandomPool(p,'big_taunt',summon=True)],
      'EDR_462':[RandomPool(p,'dragon')],
      'EDR_530':[RandomPool(p,'nature')],
      'FIR_913':[RandomPool(p,'elemental',discount=3)],
      'JAIL_878':[RandomPool(p,'one_deathrattle',summon=True)],
      'JAIL_912':[RandomPool(p,'cost_minion',6,summon=True)],
      'MEND_045':[RandomPool(p,'dragon',discount=2)],
      'TIME_613':[RandomPool(p,'legendary',discount=1)],
      'TIME_872':[RandomPool(p.opponent,'cost_minion',1,summon=True) for _ in range(7-len(p.opponent.field))],
      'TLC_461':[DiscoverPool(p,'cost_card',p.mana)],
      'TLC_814':[RandomPool(p,'holy'),RandomPool(p,'shadow')],
      'DINO_434':[RandomPool(p,'cost_spell',1)],
      'BE_749':[Buff(FRIENDLY_MINIONS,'LOCAL_ASM_ATK3')],
      'TLC_450':[Buff(p,'LOCAL_NEXT_TEMPORARY')],
      'TLC_469':[RandomPool(p,'cost_minion',2,temporary=True),RandomPool(p,'cost_minion',2,temporary=True)],
      'CORE_KAR_069':[RandomPool(p,'other_class')],'CORE_CFM_781':[RandomPool(p,'other_class')],
      'CORE_GVG_114':[RandomPool(p,'legendary',summon=True)],
      'END_015':[RandomPool(p,'deathrattle',discount=2)],
      'JAIL_328':[RandomPool(p,'paladin',discount=2)],
    }
    if cid=='TIME_049':
        from generation_pools import playable_ids
        pool=playable_ids('cost_minion',cost=5,destination='board')
        if s.zone==Zone.PLAY and not s.dead and pool:run(s,[Morph(s,s.game.random.choice(pool))])
    elif cid=='FIR_927':
        from standard_mana import CrystalNextTurn
        run(s,[CrystalNextTurn(p)])
    elif cid=='BE_734':run(s,[Buff(s,'LOCAL_DELAYED_ASSEMBLE_COPY',store_card=s.game.turn)])
    elif cid=='FIR_952':
        run(s,[Buff(c,'LOCAL_HAND_DISCOUNT',_xcost=1) for c in list(p.hand)
               if c.type==CardType.SPELL and c.data.tags.get(GameTag.SPELL_SCHOOL)==SpellSchool.FEL])
    else:run(s,simple[cid])
    return True

class ConditionalPrelude(TargetedAction):
    TARGET=ActionArg();KIND=ActionArg();RESULT=ActionArg()
    def do(self,s,p,kind,result):
        from standard_assemble import Effect
        if kind=='battle_other_mech':
            if not any(c is not s and not c.dormant and Race.MECHANICAL in c.races for c in p.field):return
        elif kind=='battle_spend_corpse':
            if not getattr(p,'corpses',0):return
            p.corpses-=1
        elif kind=='kindred_death':
            from standard_kindred import active
            if not active(s):return
        elif kind=='death_no_neutral':
            if any(CardClass.NEUTRAL in c.data.classes for c in p.deck):return
        run(s,[Effect(p,result)])

def extend_script(attrs,trigger,action,second):
    from standard_assemble import Effect
    effect=Effect(CONTROLLER,second)
    if trigger=='battle_combo_death':
        attrs.update(play=effect,combo=effect,deathrattle=effect)
        attrs['tags'].update({GameTag.BATTLECRY:True,GameTag.COMBO:True,GameTag.DEATHRATTLE:True})
    if trigger=='outcast_death':
        attrs['outcast']=effect;attrs['deathrattle']=effect
        attrs['tags'][GameTag.OUTCAST]=True;attrs['tags'][GameTag.DEATHRATTLE]=True
    elif trigger=='kindred_death':
        attrs['play']=ConditionalPrelude(CONTROLLER,trigger,second)
        attrs['deathrattle']=effect;attrs['tags'][GameTag.DEATHRATTLE]=True
    elif trigger=='death_no_neutral':
        attrs['deathrattle']=ConditionalPrelude(CONTROLLER,trigger,second)
        attrs['tags'][GameTag.DEATHRATTLE]=True
    elif trigger in {'battle_other_mech','battle_spend_corpse'}:
        attrs['tags'][GameTag.BATTLECRY]=True
        if trigger=='battle_spend_corpse':attrs['tags'][GameTag.CORPSE_SPENDER]=True
        attrs['play']=ConditionalPrelude(CONTROLLER,trigger,second)
    elif trigger=='fire_after':
        fire=FuncSelector(lambda entities,s:[c for c in entities if c.type==CardType.SPELL and c.data.tags.get(GameTag.SPELL_SCHOOL)==SpellSchool.FIRE])
        attrs['events']=Play(CONTROLLER,fire).after(action)
    elif trigger=='battle_discover_fel':
        attrs['tags'][GameTag.BATTLECRY]=True
        attrs['play']=(DiscoverPool(CONTROLLER,'fel'),effect)
    elif trigger=='battle_discover_five':
        attrs['tags'][GameTag.BATTLECRY]=True
        attrs['play']=(DiscoverPool(CONTROLLER,'cost_card',5),effect)
    elif trigger=='death_heal':
        attrs['tags'][GameTag.DEATHRATTLE]=True
        attrs['deathrattle']=(Heal(FRIENDLY_HERO,6),effect)
    elif trigger=='battle_one_minion_death':
        attrs['tags'][GameTag.BATTLECRY]=True;attrs['tags'][GameTag.DEATHRATTLE]=True
        attrs['play']=RandomPool(CONTROLLER,'cost_minion',1)
        attrs['deathrattle']=effect
    elif trigger=='death_two_one_minions':
        attrs['tags'][GameTag.DEATHRATTLE]=True
        attrs['deathrattle']=(RandomPool(CONTROLLER,'cost_minion',1,summon=True),RandomPool(CONTROLLER,'cost_minion',1,summon=True),effect)

class CopyAtEnd(TargetedAction):
    def do(self,s,owner):
        if s.game.turn!=s.store_card:return
        s.remove()
        if owner.zone!=Zone.PLAY or owner.dead or owner.silenced:return
        clone=ExactCopy(None).copy(owner,owner)
        # The new minion is the result of this end phase, not another pending
        # end-of-turn copy. Copies made earlier retain the pending enchantment.
        for b in list(clone.buffs):
            if b.id=='LOCAL_DELAYED_ASSEMBLE_COPY' and b.store_card==s.game.turn:b.remove()
        run(owner,[Summon(owner.controller,clone)])
class DelayedCopy:events=TURN_END.on(CopyAtEnd(OWNER))
ENCHANTS={'LOCAL_ASM_ATK3':buff(atk=3),'LOCAL_DELAYED_ASSEMBLE_COPY':DelayedCopy}
