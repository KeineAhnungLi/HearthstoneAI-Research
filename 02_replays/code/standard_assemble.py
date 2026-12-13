"""Project Assemble compiler, private choice protocol and immutable copy recipes.

Raw halves come from the client. Rules are explicit adapters, not parsed card text.
The original Fireplace files and its global card definitions are never modified.
"""
import json
from copy import deepcopy,copy
from pathlib import Path
from fireplace import cards
from fireplace.cards.utils import *
from fireplace.actions import Choice,MulliganChoice,TargetedAction,Death,GameAction,Attack,EndTurn,BeginTurn,Deaths
from fireplace.game import Game
from hearthstone.enums import Zone,Race
from standard_assemble_manifest import HALVES,SOURCES,NEW_CARDS,INTERNAL

RECORDS={r['id']:r for r in json.loads((Path(__file__).parent/'data/assemble-components.json').read_text('utf-8'))['records']}
DEATH_TRIGGERS={'death','battle_death','battle_combo_death','battle_copies_death','death_heal','outcast_death',
                'battle_one_minion_death','death_two_one_minions','kindred_draw_death','kindred_death','death_no_neutral'}

class FinishTurn(GameAction):
    def do(self,s):s.game.complete_end_turn()

class FinishBeginTurn(GameAction):
    PLAYER=ActionArg()
    def do(self,s,p):s.game.complete_begin_turn(p)

class AssembleGame(Game):
    """Suspend remaining actions at a private choice, per match.

    Legacy TargetedAction stores postponed work on shared action definitions.
    Keep these continuations on this choice instead, including event arguments.
    """
    def trigger_actions(self,source,actions):
        result=[]
        for action in actions:
            pending=next((p.choice for p in self.players if p.choice and not isinstance(p.choice,MulliganChoice)),None)
            if pending:
                if not hasattr(pending,'deferred'):pending.deferred=[]
                pending.deferred.append((source,action,source.event_args))
                result.append([])
            else:
                from standard_resurrection import track_reborn_action
                action=track_reborn_action(action)
                if isinstance(action,BeginTurn):
                    from standard_phases import begin_turn
                    begin_turn(action,source);result.append(None);continue
                if isinstance(action,Deaths):
                    self.process_deaths(force=True);result.append(None);continue
                if isinstance(action,EndTurn):
                    from standard_phases import end_turn
                    end_turn(action,source);result.append(None);continue
                if isinstance(action,Attack):
                    from standard_combat import begin
                    begin(action,source);result.append(None);continue
                if isinstance(action,Death):
                    from standard_resurrection import prepare_deaths
                    action=copy(action)
                    prepare_deaths(action,source)
                from standard_resolution import eligible,trigger
                if eligible(action):
                    result.append(trigger(action,source))
                    from standard_assemble_video import resolve_offturn_choice
                    resolve_offturn_choice(source)
                    continue
                from standard_repeat_spell import prepare_play,ClearPlayContext
                repeat_context=prepare_play(self,action)
                from standard_morchie import prepare_play as prepare_morchie,ClearContext
                morchie_context=prepare_morchie(self,action)
                from standard_history_generation import prepare_reflex,FinishReflex
                reflex_context=prepare_reflex(action)
                from card_rules.play_events import prepare as prepare_rule_play,FinishPlay,clear as clear_rule_play
                rule_context=prepare_rule_play(action,self)
                try:
                    result.extend(super().trigger_actions(source,[action]))
                    from standard_assemble_video import resolve_offturn_choice
                    resolve_offturn_choice(source)
                except Exception:
                    if rule_context:clear_rule_play(self,rule_context)
                    raise
                if rule_context:self.queue_actions(source,[FinishPlay(rule_context)])
                if repeat_context:self.queue_actions(source,[ClearPlayContext(repeat_context)])
                if morchie_context:self.queue_actions(source,[ClearContext(morchie_context)])
                if reflex_context:self.queue_actions(source,[FinishReflex(reflex_context)])
        return result

    def main_power(self,source,actions,target):
        from standard_repeat_spell import repeat_power
        from standard_morchie import power
        def leaf(s,a,t):return power(self,s,a,t,super(AssembleGame,self).main_power)
        return repeat_power(self,source,actions,target,super().main_power,leaf=leaf)

    def trigger(self,source,actions,event_args):
        ctx=getattr(source,'_repeat_play_context',None)
        if ctx and not ctx['used'] and ctx['mode']=='outcast' and event_args is None:
            from standard_repeat_spell import repeat_power
            return repeat_power(self,source,actions,source.target,super().main_power)
        return super().trigger(source,actions,event_args)

    def resume_choice(self,choice):
        deferred=getattr(choice,'deferred',[])
        choice.deferred=[]
        for source,action,args in deferred:
            self.queue_actions(source,[action],event_args=args)
        from standard_hand_entry import drain
        drain(self)
        if not self.pending_choice():self.process_deaths()

    def process_deaths(self,force=False):
        # Death actions are deferred while a choice is open. Calling the legacy
        # recursive death sweep then would repeatedly find the same live corpse.
        if getattr(self,'_turn_trigger_depth',0) and not force:return
        if self.pending_choice() or getattr(self,'_repeat_death_holds',0) or getattr(self,'_death_batch_active',False):return
        if not any(c.dead for c in self.live_entities):return
        from standard_phases import FinishDeathBatch,trace
        self._death_batch_active=True;trace(self,'death_batch')
        try:
            super().process_deaths()
            self.queue_actions(self,[FinishDeathBatch()])
        except Exception:
            self._death_batch_active=False
            raise

    def pending_choice(self):
        return next((p.choice for p in self.players if p.choice and not isinstance(p.choice,MulliganChoice)),None)

    def _end_turn(self):
        if self.pending_choice():self.queue_actions(self,[FinishTurn()])
        else:self.complete_end_turn()

    def end_turn(self):
        # Counters remain valid during end-turn effects and their death chains.
        return self.queue_actions(self,[EndTurn(self.current_player)])

    def complete_end_turn(self):
        from standard_phases import FinishEndTriggers,trace
        trace(self,'end_triggers_settle')
        self.queue_actions(self,[FinishEndTriggers()])

    def finish_end_triggers(self):
        from standard_auras import cleanup
        cleanup(self)
        from standard_mana import end_turn
        end_turn(self.current_player)
        super()._end_turn()

    def end_turn_cleanup(self):
        from standard_phases import cleanup_turn
        cleanup_turn(self)

    def _begin_turn(self,player):
        if self.pending_choice():self.queue_actions(self,[FinishBeginTurn(player)])
        else:self.complete_begin_turn(player)

    def complete_begin_turn(self,player):
        self.process_deaths()
        if self.pending_choice():
            self.queue_actions(self,[FinishBeginTurn(player)])
            return
        from standard_second_power import reset_turn
        reset_turn(player)
        from standard_auras import cleanup
        cleanup(self)
        from standard_mana import begin_turn
        begin_turn(player)
        super()._begin_turn(player)
        from standard_phases import trace
        trace(self,'main_action' if not self.pending_choice() else 'begin_choice')
KEYWORDS={'taunt':GameTag.TAUNT,'reborn':GameTag.REBORN,'rush':GameTag.RUSH,
          'charge':GameTag.CHARGE,'lifesteal':GameTag.LIFESTEAL,'shield':GameTag.DIVINE_SHIELD,
          'stealth':GameTag.STEALTH,'elusive':GameTag.CANT_BE_TARGETED_BY_SPELLS,
          'trade':GameTag.TRADEABLE,'prepare':GameTag.PREPARE,'spellpower':GameTag.SPELLPOWER}
RULE_TAGS=set(KEYWORDS.values())|{GameTag.CANT_BE_TARGETED_BY_HERO_POWERS,GameTag.ELUSIVE,GameTag.BATTLECRY,GameTag.DEATHRATTLE,GameTag.COMBO,GameTag.OUTCAST,GameTag.CORPSE_SPENDER,GameTag.COLOSSAL}

def run(s,actions):s.game.queue_actions(s,actions)

class Effect(TargetedAction):
    TARGET=ActionArg()
    EFFECT=ActionArg()
    def do(self,s,p,e):
        from standard_history import effect as history_effect
        if history_effect(s,p,e):return
        from standard_rewind_cards import effect as rewind_effect
        if rewind_effect(s,p,e):return
        from standard_topdeck import effect as topdeck_effect
        if topdeck_effect(s,p,e):return
        from standard_illusion_tribes import effect as illusion_tribe_effect
        if illusion_tribe_effect(s,p,e):return
        from standard_hand_entry import effect as hand_entry_effect
        if hand_entry_effect(s,p,e):return
        from standard_mech_pool import effect as mech_effect
        if mech_effect(s,p,e):return
        from standard_colossal import effect as colossal_effect
        if colossal_effect(s,p,e):return
        from standard_second_power import effect as second_power_effect
        if second_power_effect(s,p,e):return
        from standard_repeat_spell import effect as repeat_effect
        if repeat_effect(s,p,e):return
        from standard_void_soul import effect as soul_effect
        if soul_effect(s,p,e):return
        from standard_darkgift_sources import effect as gift_effect
        if gift_effect(s,p,e):return
        from standard_auras import effect as aura_effect
        if aura_effect(s,p,e):return
        from standard_assemble_generation import effect as generation_effect
        if generation_effect(s,p,e):return
        from standard_assemble_stateful import effect as stateful_effect
        if stateful_effect(s,p,e):return
        from standard_assemble_combat import effect as combat_effect
        if combat_effect(s,p,e):return
        from standard_assemble_lifecycle import effect as lifecycle_effect
        if lifecycle_effect(s,p,e):return
        from standard_assemble_advanced import effect as advanced_effect
        if advanced_effect(s,p,e):return
        from standard_assemble_expansion import effect
        if effect(s,p,e):return
        from standard_kindred import draw_matching
        # All selectors are evaluated against the assembled entity, never the donor.
        simple={
          'BE_207':[Buff(FRIENDLY_HAND+MINION,'LOCAL_ASM_11')],
          'BE_255':[Buff(s,'LOCAL_ASM_HP1')],
          'BE_572':[GainArmor(p.hero,3)],'BE_861':[Heal(p.hero,3)],
          'CORE_BAR_310':[Heal(FRIENDLY_CHARACTERS,8)],
          'CORE_BT_351':[Buff(s,'LOCAL_ASM_ATK1')],
          'CORE_BT_480':[Draw(p)],'CORE_BT_493':[Hit(RANDOM_ENEMY_CHARACTER,1)*6],
          'CORE_BT_510':[Hit(ENEMY_CHARACTERS,1)],
          'CORE_CFM_753':[Buff(FRIENDLY_HAND+MINION,'LOCAL_ASM_11')],
          'CORE_CFM_790':[Summon(p.opponent,RANDOM(ENEMY_HAND+MINION))],
          'CORE_DMF_067':[Draw(ALL_PLAYERS)],'CORE_DRG_256':[Hit(RANDOM_ENEMY_CHARACTER,5)],
          'CORE_EX1_007':[Draw(p)],'CORE_EX1_110':[Summon(p,'EX1_110t')],
          'CORE_EX1_131':[Summon(p,'EX1_131t')],
          'CORE_EX1_310':[Discard(RANDOM(FRIENDLY_HAND))*2],
          'CORE_EX1_319':[Hit(p.hero,3)],'CORE_EX1_559':[Give(p,'CORE_CS2_029')],
          'CORE_EX1_323':[Summon(p,'EX1_323w')],
          'CORE_ICC_214':[Destroy(RANDOM_ENEMY_MINION)],
          'CORE_LOOT_013':[Hit(p.hero,2)],'CORE_LOOT_413':[GainArmor(p.hero,3)],
          'CORE_NEW1_020':[Hit(ALL_MINIONS,1)],'CORE_NEW1_021':[Destroy(ALL_MINIONS)],
          'CORE_RLK_657':[GainArmor(p.hero,6)],'CORE_UNG_848':[Hit(ALL_MINIONS-SELF,2)],
          'CORE_WC_701':[Hit(ENEMY_MINIONS,1)],
          'CORE_WW_329':[Buff(FRIENDLY_HAND+MINION+TAUNT,'LOCAL_ASM_22')],
          'CORE_YOP_034':[Hit(RANDOM_ENEMY_MINION,10)],'EDR_470':[Buff(s,'LOCAL_ASM_HP2')],
          'EDR_816':[Buff(FRIENDLY_MINIONS-SELF,'LOCAL_ASM_ATK1')],
          'EDR_971':[Heal(ALL_HEROES,3)],'JAIL_007':[Hit(ENEMY_CHARACTERS,2)],
          'TLC_249':[Hit(RANDOM_ENEMY_CHARACTER,1)*2],
          'BE_701':[Draw(p)],'CORE_ICC_210':[Buff(RANDOM(FRIENDLY_MINIONS-SELF),'LOCAL_ASM_11')],
          'TIME_428':[Buff(FRIENDLY_MINIONS-SELF,'LOCAL_ASM_HP1')],
          'TIME_603':[Destroy(RANDOM_ENEMY_MINION)],'JAIL_720':[Give(p,'GAME_005')],
          'JAIL_872':[Draw(p)],'TLC_EVENT_402':[Destroy(ALL_MINIONS)],
        }
        if e in simple:run(s,simple[e])
        elif e=='CORE_ICC_407':
            if p.opponent.deck:run(s,[Destroy(p.opponent.deck[-1])])
        elif e=='EDR_485':draw_matching(s,lambda c:c.type==CardType.MINION and c.cost>=7)
        elif e=='BT_014':draw_matching(s,lambda c:c.type==CardType.SPELL)
        elif e=='TIME_601':run(s,[DrawUntil(p,3)])
        else:raise ValueError('Unimplemented Assemble effect: '+e)

class PassiveEffect(TargetedAction):
    TARGET=ActionArg()
    EFFECT=ActionArg()
    def do(self,s,p,e):
        # Upstream ExactCopy reconstructs events before copying the silence flag.
        if not getattr(s,'silenced',False):run(s,[Effect(p,e)])

def compile_script(first,second):
    trigger,keywords=HALVES[first];action=Effect(CONTROLLER,second)
    attrs={'tags':{tag:False for tag in RULE_TAGS}}
    attrs['tags'].update({KEYWORDS[k]:True for k in keywords.split()})
    attrs['tags'][GameTag.CORPSE_SPENDER]=second in {'DINO_416','RLK_061'}
    if 'elusive' in keywords:attrs['tags'][GameTag.CANT_BE_TARGETED_BY_HERO_POWERS]=True
    if trigger in {'battle','battle_death'}:attrs['play']=action;attrs['tags'][GameTag.BATTLECRY]=True
    if trigger in {'death','battle_death'}:attrs['deathrattle']=action;attrs['tags'][GameTag.DEATHRATTLE]=True
    if trigger=='combo':attrs['combo']=action;attrs['tags'][GameTag.COMBO]=True
    if trigger=='outcast':attrs['outcast']=action;attrs['tags'][GameTag.OUTCAST]=True
    action=PassiveEffect(CONTROLLER,second)
    listeners={
      'minion':lambda:Play(CONTROLLER,MINION).after(action),
      'hero_attack':lambda:Attack(FRIENDLY_HERO).after(action),
      'end':lambda:OWN_TURN_END.on(action),'start':lambda:OWN_TURN_BEGIN.on(action),
      'attacked':lambda:Attack(ENEMY_CHARACTERS,SELF).after(action),
      'damaged':lambda:Damage(SELF).on(action),
      'power':lambda:Activate(CONTROLLER,FRIENDLY_HERO_POWER).after(action),
      'spell_on':lambda:OWN_SPELL_PLAY.on(action),'spell_after':lambda:OWN_SPELL_PLAY.after(action),
    }
    if trigger in listeners:attrs['events']=listeners[trigger]()
    from standard_assemble_expansion import extend_script
    extend_script(attrs,trigger,action)
    from standard_assemble_advanced import extend_script as extend_advanced
    extend_advanced(attrs,trigger,action,second)
    from standard_assemble_lifecycle import extend_script as extend_lifecycle
    extend_lifecycle(attrs,trigger,action,second)
    from standard_assemble_combat import extend_script as extend_combat
    extend_combat(attrs,trigger,action,second)
    from standard_assemble_stateful import extend_script as extend_stateful
    extend_stateful(attrs,trigger,action,second)
    from standard_assemble_generation import extend_script as extend_generation
    extend_generation(attrs,trigger,action,second)
    from standard_auras import extend_script as extend_aura
    extend_aura(attrs,trigger,action,second)
    from standard_darkgift_sources import extend_script as extend_gift
    extend_gift(attrs,trigger,action,second)
    from standard_colossal import extend_script as extend_colossal
    extend_colossal(attrs,trigger,action)
    return type('AssembledScript',(),attrs)

def assemble(card,first,second):
    """Recipe contains IDs only. Copies receive independent data and event lists."""
    if first not in HALVES or second not in HALVES:raise ValueError('组件效果尚未实现')
    recipe=(card.id,first,second)
    def install(entity):
        base,top,bottom=recipe
        entity.data=cards.db.merge(base,deepcopy(cards.db[base]),compile_script(top,bottom))
        text=RECORDS[top]['firstHalf']+RECORDS[bottom]['secondHalf']
        entity.data.strings[GameTag.CARDTEXT]={'zhCN':text,'enUS':text}
        entity.requirements=entity.data.requirements.copy();entity.choose_cards=[]
        entity.tags.update({tag:entity.data.tags.get(tag,False) for tag in RULE_TAGS})
        entity._events=entity.data.scripts.events[:]
        entity.custom_card=True;entity.assemble_recipe=recipe;entity.create_custom_card=install
    install(card)
    return card

def hero_class(p):return p.hero.data.card_class.name

def class_allowed(cid,hero):return 'NEUTRAL' in RECORDS[cid]['classes'] or hero in RECORDS[cid]['classes']

def primary_ids(source_id,hero):
    from standard_assemble_video import primary_allowed
    result=[]
    for cid in sorted(HALVES):
        r=RECORDS[cid];data=cards.db[cid]
        if not primary_allowed(cid,source_id,data.type):continue
        allowed=class_allowed(cid,hero)
        if source_id=='BE_702':allowed='NEUTRAL' not in r['classes'] and hero not in r['classes']
        elif source_id=='BE_257':allowed='MAGE' in r['classes']
        if not allowed:continue
        if source_id=='BE_044' and r['cost']!=4:continue
        if source_id=='BE_045' and r['cost']>3:continue
        if source_id=='BE_262' and r['cost']!=1:continue
        if source_id=='BE_229' and not HALVES[cid][0].startswith('end'):continue
        if source_id=='BE_571' and HALVES[cid][0] not in DEATH_TRIGGERS:continue
        if source_id=='BE_740' and 'taunt' not in HALVES[cid][1].split():continue
        if source_id=='BE_553' and Race.MECHANICAL not in data.races:continue
        if source_id=='BE_851' and Race.BEAST not in data.races:continue
        result.append(cid)
    return result

def donor_ids(base,source_id,hero):
    from standard_assemble_video import BODY_ONLY
    cost=RECORDS[base]['cost'];low=8 if cost in (9,10) else cost;high=10 if cost in (9,10) else cost+2
    return [cid for cid in sorted(HALVES) if cid!=base and cid not in BODY_ONLY and class_allowed(cid,hero)
            and (RECORDS[cid]['cost']>=5 if source_id=='BE_045' else low<=RECORDS[cid]['cost']<=high)]

def compatible(first,second):
    from standard_assemble_video import compatible as video_compatible
    if not video_compatible(first,second):return False
    # Self-buffs / adjacency need a live minion. Do not offer empty Deathrattles.
    from standard_assemble_expansion_manifest import LIVE_EFFECTS
    from standard_assemble_advanced_manifest import LIVE_EFFECTS as ADVANCED_LIVE
    from standard_assemble_lifecycle_manifest import LIVE_EFFECTS as LIFECYCLE_LIVE
    from standard_assemble_combat_manifest import LIVE_EFFECTS as COMBAT_LIVE
    from standard_assemble_stateful_manifest import LIVE_EFFECTS as STATEFUL_LIVE
    needs_live={'BE_255','CORE_BT_351','EDR_470','BE_734','TIME_049','CATA_300'}|LIVE_EFFECTS|ADVANCED_LIVE|LIFECYCLE_LIVE|COMBAT_LIVE|STATEFUL_LIVE
    # Delayed end-turn copies created during the end phase need another
    # scheduling pass; exclude those combinations until verified.
    if second=='BE_734' and HALVES[first][0] in {'end','all_end'}:return False
    return not (HALVES[first][0] in DEATH_TRIGGERS and second in needs_live)

def donor_pairs(base,source_id,hero):
    pool=[c for c in donor_ids(base,source_id,hero) if compatible(c,base) and compatible(base,c)
          and HALVES[c]!=HALVES[base] and RECORDS[c]['secondHalf']!=RECORDS[base]['secondHalf']]
    return [(a,b) for i,a in enumerate(pool) for b in pool[i+1:]
            if HALVES[a]!=HALVES[b] and RECORDS[a]['secondHalf']!=RECORDS[b]['secondHalf']]

class AssembleChoice(Choice):
    choice_kind='assemble'
    title='拼装：替换一段效果'
    description='先选择供体的上半段或下半段，预览后确认。费用、身材、种族和卡图保留主体。当前为已实现组件组成的受限池。'
    public_label='完成拼装'
    def choose(self,option):
        if self.player.choice is not self or option not in self.cards:raise ValueError('拼装选项已失效')
        # Finish the generated card and source follow-up before resuming callbacks.
        result=assemble(self.player.card(self.base,source=self.source),*option.assemble_recipe[1:])
        self.player.choice=None
        run(self.source,[Give(self.player,result)])
        sid=self.source.id
        if sid=='BE_571':run(self.source,[Buff(FRIENDLY_HAND+MINION,'LOCAL_ASM_22')])
        elif sid=='BE_553':run(self.source,[Give(self.player,'BE_553t')])
        elif result.zone==Zone.HAND:
            if sid=='BE_740':run(self.source,[Buff(result,'LOCAL_ASM_23')])
            elif sid=='BE_114':run(self.source,[Buff(result,'LOCAL_HAND_DISCOUNT',_xcost=2)])
            elif sid=='BE_257':run(self.source,[Buff(result,'LOCAL_ASM_THAW')])
        super().choose(option)
        self.source.game.resume_choice(self)

class OfferAssemble(TargetedAction):
    def do(self,s,p):
        hero=hero_class(p)
        viable=[(base,donor_pairs(base,s.id,hero)) for base in primary_ids(s.id,hero)]
        viable=[x for x in viable if x[1]]
        if not viable:return
        base,pairs=s.game.random.choice(viable);donors=s.game.random.choice(pairs)
        options=[]
        for donor in donors:
            for half in (0,1):
                top,bottom=(donor,base) if half==0 else (base,donor)
                option=assemble(p.card(base,source=s),top,bottom)
                option.assemble_option={'donor':donor,'name':RECORDS[donor]['name'],'half':half,
                  'text':RECORDS[donor]['firstHalf' if half==0 else 'secondHalf']}
                options.append(option)
        choice=AssembleChoice(p,options);choice.base=base;choice.base_card=p.card(base,source=s);choice.deferred=[]
        run(s,[choice])

class Default:play=OfferAssemble(CONTROLLER)
class Battlecry(Default):tags={GameTag.BATTLECRY:True}
class Mismatcher(Battlecry):tags={GameTag.BATTLECRY:True,GameTag.TAUNT:True}
class Combo:
    tags={GameTag.COMBO:True}
    combo=OfferAssemble(CONTROLLER)
class Depths:play=Summon(CONTROLLER,'BE_087t')*2,OfferAssemble(CONTROLLER)
class Overdrive:
    requirements={PlayReq.REQ_TARGET_TO_PLAY:0,PlayReq.REQ_MINION_TARGET:0,PlayReq.REQ_FRIENDLY_TARGET:0,PlayReq.REQ_TARGET_WITH_RACE:Race.MECHANICAL}
    play=Buff(TARGET,'LOCAL_ASM_OVERDRIVE')
class OverdriveBuff(buff(atk=2,rush=True)):
    events=TURN_END.on(Destroy(OWNER))
class ThawTick(TargetedAction):
    def do(self,s,p):
        if s.owner.zone==Zone.HAND:run(s,[Buff(s.owner,'LOCAL_HAND_DISCOUNT',_xcost=1)])
class Thaw:
    events=[OWN_TURN_END.on(ThawTick(CONTROLLER)),REMOVED_IN_PLAY]
ENCHANTS={'LOCAL_ASM_11':buff(1,1),'LOCAL_ASM_22':buff(2,2),'LOCAL_ASM_23':buff(2,3),
 'LOCAL_ASM_HP1':buff(health=1),'LOCAL_ASM_HP2':buff(health=2),'LOCAL_ASM_ATK1':buff(atk=1),
 'LOCAL_ASM_OVERDRIVE':OverdriveBuff,'LOCAL_ASM_THAW':Thaw}
CUSTOM={cid:Default for cid in SOURCES}
CUSTOM.update({cid:Battlecry for cid in {'BE_044','BE_229','BE_262','BE_851'}})
CUSTOM.update({'BE_702':Combo,'BE_045':Mismatcher,'BE_087':Depths,'BE_553t':Overdrive})
CUSTOM.update({cid:compile_script(cid,cid) for cid in NEW_CARDS|INTERNAL})
from standard_assemble_expansion import ENCHANTS as EXTRA_ENCHANTS,CUSTOM as EXTRA_CUSTOM
ENCHANTS.update(EXTRA_ENCHANTS);CUSTOM.update(EXTRA_CUSTOM)
from standard_assemble_advanced import ENCHANTS as ADVANCED_ENCHANTS,CUSTOM as ADVANCED_CUSTOM
ENCHANTS.update(ADVANCED_ENCHANTS);CUSTOM.update(ADVANCED_CUSTOM)
from standard_assemble_lifecycle import ENCHANTS as LIFECYCLE_ENCHANTS,CUSTOM as LIFECYCLE_CUSTOM
ENCHANTS.update(LIFECYCLE_ENCHANTS);CUSTOM.update(LIFECYCLE_CUSTOM)
from standard_assemble_stateful import ENCHANTS as STATEFUL_ENCHANTS
ENCHANTS.update(STATEFUL_ENCHANTS)
from standard_assemble_generation import ENCHANTS as GENERATION_ENCHANTS
ENCHANTS.update(GENERATION_ENCHANTS)

def audit():
    from standard_assemble_expansion_manifest import RESURRECTION_CARDS
    from catalog import detail
    from standard_rajh import audit as rajh_audit
    standard={cid for cid,r in RECORDS.items() if r['standardLegal']}
    return {'rawRecords':len(RECORDS),'executableComponents':len(HALVES),
       'standardComponentCount':len(standard),'standardExecutableComponents':len(standard&HALVES.keys()),
       'missingStandardComponents':sorted(standard-HALVES.keys()),'rajh':rajh_audit(),
       'internalNonstandard':sorted(INTERNAL),'sources':sorted(SOURCES),
       'resurrectionCards':[{'id':cid,'name':detail(cid)['name']} for cid in sorted(RESURRECTION_CARDS)],
       'limitations':['仅提供显式实现的组件；候选分布与完整官方池不同。','过滤重复结果、依赖存活主体的亡语和回合结束时再安排本回合复制的组合；未穷举全部官方禁配规则。','普通复制、精确复制、复生及所列 7 张复活卡保留配方；其他复活卡未宣称支持。','拉夏采用独立受限池：开发者确认与玩家实机观察分开列出，不宣称完整官方池；琥珀守卫不接入。'],
       'components':[{'id':cid,'name':r['name'],'standardLegal':r['standardLegal'],
        'status':'executable' if cid in HALVES else 'not_implemented'} for cid,r in RECORDS.items()]}
