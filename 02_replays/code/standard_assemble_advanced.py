"""Explicit advanced component outcomes; no matching effects from card text."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,SpendMana
from hearthstone.enums import Zone,Race,SpellSchool,CardType
from standard_assemble_advanced_manifest import HALVES,SIGILS

def run(s,actions):return s.game.queue_actions(s,actions)
def living(c):return c.zone==Zone.PLAY and not c.dead and not getattr(c,'dormant',False)

def effect(s,p,cid):
    if cid in {'CORE_EDR_001','CORE_UNG_912','CORE_REV_308','CORE_BOT_256'}:
        from standard_secrets import MageSpells,RandomStandard,TwoDrop,HandSizeMinion
        action={'CORE_EDR_001':MageSpells,'CORE_UNG_912':RandomStandard,'CORE_REV_308':TwoDrop,'CORE_BOT_256':HandSizeMinion}[cid]
        run(s,[action(p)]);return True
    if cid=='BE_204':
        from standard_cthun import OfferSkills
        run(s,[OfferSkills(p)]);return True
    if cid in {'CORE_BT_321','CORE_ONY_022','CORE_WON_096'}:
        from standard_choices import DiscoverDemon,DiscoverHoly,DiscoverOne
        action={'CORE_BT_321':DiscoverDemon,'CORE_ONY_022':DiscoverHoly,'CORE_WON_096':DiscoverOne}[cid]
        run(s,[action(p)]);return True
    if cid not in HALVES:return False
    from standard_kindred import draw_matching
    from standard_foundations import spend_corpses
    simple={
      'BE_270':[Summon(p,'CS2_033')],
      'BE_550':[Hit(RANDOM_ENEMY_CHARACTER,3)],'BE_723':[Hit(RANDOM_ENEMY_CHARACTER,3)],
      'BE_873':[Summon(p,'BE_873t')*3],'CATA_130':[Buff(s,'LOCAL_ASM_11')],
      'CATA_528':[Summon(p,'CATA_528t')],'CORE_BAR_313':[Buff(s,'LOCAL_ASM_33')],
      'CORE_CATA_004':[Give(p,'CORE_EX1_238')],'CORE_RLK_121':[Draw(p)],
      'CORE_RLK_814':[Buff(s,'LOCAL_ASM_11')],'CORE_SW_072':[Destroy(ENEMY_WEAPON)],
      'CORE_TRL_900':[Give(p,'TRL_348t')*max(0,p.max_hand_size-len(p.hand))],
      'DINO_130':[Summon(p,'DINO_130t'),Buff(FRIENDLY_MINIONS,'LOCAL_ASM_11')],
      'EDR_457':[Summon(p,'EDR_457t')],'END_019':[Buff(s,'LOCAL_ASM_33')],
      'END_026':[Draw(p)],'FIR_902':[Hit(RANDOM_ENEMY_CHARACTER,1)*6],
      'FIR_904':[Destroy(s),Hit(ENEMY_CHARACTERS,2)],
      'FIR_955':[Hit(RANDOM_ENEMY_MINION,3)],
      'FIR_961':[GiveDivineShield(s),GiveLifesteal(s)],
      'JAIL_457':[Buff(FRIENDLY_MINIONS-SELF,'LOCAL_ASM_11')],
      'JAIL_462':[GiveCharge(s)],'JAIL_718':[Draw(p)],
      'TIME_037':[Buff(FRIENDLY_HAND+MINION,'LOCAL_ASM_HP2')],
      'TLC_220':[Hit(RANDOM_ENEMY_CHARACTER,3)],
      'TLC_232':[Summon(p,'TLC_237t')*3],'TLC_630':[Give(p,'TLC_630t')],
    }
    if cid in simple:run(s,simple[cid])
    elif cid=='BE_151':
        near=getattr(s,'assemble_dead_neighbors',()) if s.zone==Zone.GRAVEYARD else s.adjacent_minions
        run(s,[Buff(c,'LOCAL_ASM_22') for c in near if living(c)])
    elif cid=='CATA_469':p.used_mana=max(0,p.used_mana-s.atk)
    elif cid=='CATA_478':
        if not living(s):return True
        c=p.card('CATA_478t',source=s)
        run(s,[Buff(c,'LOCAL_ASM_FIXED',_xatk=s.atk,_xhealth=s.health),Summon(p,c)])
    elif cid=='CORE_GVG_059':
        options=[c for c in p.field if living(c)]
        if options:
            c=s.game.random.choice(options);run(s,[GiveDivineShield(c),Taunt(c)])
    elif cid=='CORE_RLK_083':
        targets=[c for c in p.opponent.characters if living(c)]
        for c in s.game.random.sample(targets,min(2,len(targets))):run(s,[Hit(c,1)])
    elif cid=='DINO_416':
        if spend_corpses(p,3):run(s,[GiveReborn(s)])
    elif cid=='EDR_230':
        chosen=[c for c in reversed(p.deck) if c.type==CardType.MINION][:3]
        run(s,[Buff(c,'LOCAL_ASM_44') for c in chosen])
    elif cid=='FIR_953':run(s,[Hit(RANDOM_ENEMY_CHARACTER,1)*s.atk])
    elif cid=='FIR_960':
        beasts=[c for c in p.hand if c.type==CardType.MINION and Race.BEAST in c.races]
        if beasts:
            cheapest=min(c.cost for c in beasts)
            chosen=s.game.random.choice([c for c in beasts if c.cost==cheapest])
            run(s,[Give(p,ExactCopy(None).copy(s,chosen))])
    elif cid=='JAIL_380':draw_matching(s,lambda c:c.type==CardType.SPELL and c.id not in p.starting_deck)
    elif cid=='RLK_061':
        if len(p.field)<7 and spend_corpses(p,1):run(s,[Summon(p,'RLK_061t')])
    else:raise AssertionError(cid)
    return True

class Prelude(TargetedAction):
    TARGET=ActionArg();KIND=ActionArg();RESULT=ActionArg()
    def do(self,s,p,kind,result):
        from standard_assemble import Effect
        if kind=='battle_copies_death':run(s,[Summon(p,ExactCopy(SELF))*2]);return
        if kind=='battle_draw_minion':
            from standard_kindred import draw_matching
            draw_matching(s,lambda c:c.type==CardType.MINION)
            run(s,[Effect(p,result)]);return
        drawn=[]
        for _ in range(2):
            card=p.deck[-1] if p.deck else None
            run(s,[Draw(p)])
            if card and card.zone==Zone.HAND:drawn.append(card)
        if kind=='battle_draw_nonminions':
            for c in drawn:
                if c.type!=CardType.MINION:run(s,[Effect(p,result)])
        elif kind=='battle_draw_two_minions':
            if len(drawn)==2 and all(c.type==CardType.MINION for c in drawn):run(s,[Effect(p,result)])

class Guarded(TargetedAction):
    TARGET=ActionArg();KIND=ActionArg();RESULT=ActionArg()
    def do(self,s,p,kind,result):
        if getattr(s,'silenced',False):return
        conditions={
          'battle_healed':getattr(p,'assemble_healed_turn',-1)==s.game.turn,
          'battle_shadow':any(c.type==CardType.SPELL and c.data.tags.get(GameTag.SPELL_SCHOOL)==SpellSchool.SHADOW for c in p.hand),
          'battle_big_spell':any(c.type==CardType.SPELL and c.cost>=5 for c in p.hand),
          'battle_hero_hurt':bool(p.hero.damaged_this_turn),
          'last_mana':p.mana==0 and len(s.event_args or ())>1 and s.event_args[1]>0,
          'own_hero_hurt':p.current_player,
        }
        if conditions[kind]:
            from standard_assemble import Effect
            run(s,[Effect(p,result)])

def extend_script(attrs,trigger,action,second):
    if trigger in {'battle_draw_nonminions','battle_draw_two_minions','battle_draw_minion','battle_copies_death'}:
        attrs['tags'][GameTag.BATTLECRY]=True
        attrs['play']=Prelude(CONTROLLER,trigger,second)
        if trigger=='battle_copies_death':
            attrs['tags'][GameTag.DEATHRATTLE]=True
            from standard_assemble import Effect
            attrs['deathrattle']=Effect(CONTROLLER,second)
    elif trigger in {'battle_healed','battle_shadow','battle_big_spell','battle_hero_hurt'}:
        attrs['tags'][GameTag.BATTLECRY]=True;attrs['play']=Guarded(CONTROLLER,trigger,second)
    elif trigger=='combo_after':
        combo=FuncSelector(lambda entities,source:[c for c in entities if getattr(c,'has_combo',False)])
        attrs['events']=Play(CONTROLLER,combo).after(action)
    elif trigger=='last_mana':attrs['events']=SpendMana(CONTROLLER).after(Guarded(CONTROLLER,trigger,second))
    elif trigger=='own_hero_hurt':attrs['events']=Damage(FRIENDLY_HERO).on(Guarded(CONTROLLER,trigger,second))
    elif trigger=='friend_died':attrs['events']=Death((FRIENDLY+MINION)-SELF).on(action)
    elif trigger=='undead_died':
        undead=FuncSelector(lambda entities,source:[c for c in entities if c.type==CardType.MINION and Race.UNDEAD in c.races])
        attrs['events']=Death(((FRIENDLY+MINION)-SELF)+undead).on(action)
    elif trigger=='spell_minion_after':
        attrs['events']=Play(CONTROLLER,SPELL).after(lambda s,p,c,target:action if target is not None and target.type==CardType.MINION else [])
    elif trigger=='fel_after':
        fel=FuncSelector(lambda entities,source:[c for c in entities if c.type==CardType.SPELL and c.data.tags.get(GameTag.SPELL_SCHOOL)==SpellSchool.FEL])
        attrs['events']=Play(CONTROLLER,fel).after(action)
    elif trigger=='survived_minion_attack':
        attrs['events']=Attack(SELF,MINION).after(lambda s,*_:action if living(s) else [])
    elif trigger=='elemental_summoned':attrs['events']=Summon(CONTROLLER,ELEMENTAL).after(action)
    elif trigger=='adjacent_attack':
        attrs['events']=Attack(FRIENDLY_MINIONS).after(lambda s,attacker,*_:action if attacker is s or (living(s) and attacker in s.adjacent_minions) else [])

class SigilResolve(TargetedAction):
    def do(self,s,p):
        original=s.source;cid=s.store_card;s.remove()
        from standard_assemble import Effect
        run(original,[Effect(p,cid)])
class SigilMarker:events=OWN_TURN_BEGIN.on(SigilResolve(CONTROLLER))
class SigilPlay(TargetedAction):
    def do(self,s,p):run(s,[Buff(p,'LOCAL_ASM_SIGIL',store_card=s.id)])
class Sigil:play=SigilPlay(CONTROLLER)
class Stinger:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0}
    play=Hit(TARGET,2),Summon(CONTROLLER,'TLC_903t')
class FixedStats:
    atk=lambda self,i:self._xatk
    max_health=lambda self,i:self._xhealth
ENCHANTS={'LOCAL_ASM_44':buff(4,4),'LOCAL_ASM_FIXED':FixedStats,'LOCAL_ASM_SIGIL':SigilMarker}
CUSTOM={cid:Sigil for cid in SIGILS}
CUSTOM['TLC_630t']=Stinger
