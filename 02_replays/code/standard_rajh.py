"""Rajh's separate, explicitly incomplete pool and passive-power adapter.

Two members are confirmed by developer ClayByte; the supplied trial-client
video lists fourteen in total. Live-server completeness remains unconfirmed.
See docs/standard-rajh.md for evidence and the limits of that evidence.
"""
from copy import deepcopy
from itertools import combinations
from fireplace import cards
from fireplace.cards.utils import *
from fireplace.actions import Choice,TargetedAction
from fireplace.enums import PASSIVE_HERO_POWER
from hearthstone.enums import Zone,CardType

CONFIRMED={'CATA_133','CORE_TTN_843'}
OBSERVED={'CORE_BAR_878','TLC_623','BE_701','CORE_EX1_559','TIME_100',
          'FIR_955','TLC_833','CORE_RLK_083','BE_997','TLC_254'}
from standard_assemble_video import RAJH_VIDEO, compatible as video_compatible, SOURCE_URL
OBSERVED |= RAJH_VIDEO-CONFIRMED
POOL=CONFIRMED|OBSERVED
MISSING_OBSERVED=set()

def power(card,top,bottom):
    from standard_assemble import compile_script,RECORDS,HALVES
    if top not in POOL or bottom not in POOL:raise ValueError('拉夏组件尚未开放')
    recipe=('BE_004p',top,bottom)
    def install(entity):
        script=compile_script(top,bottom)
        script.tags={PASSIVE_HERO_POWER:True}
        if 'elusive' in HALVES[top][1].split():
            script.update=Refresh(FRIENDLY_HERO,{GameTag.CANT_BE_TARGETED_BY_SPELLS:True,GameTag.CANT_BE_TARGETED_BY_HERO_POWERS:True})
        entity.data=cards.db.merge('BE_004p',deepcopy(cards.db['BE_004p']),script)
        text='<b>被动</b>：'+RECORDS[top]['firstHalf']+RECORDS[bottom]['secondHalf']
        entity.data.strings[GameTag.CARDTEXT]={'zhCN':text,'enUS':text}
        entity.tags[PASSIVE_HERO_POWER]=True
        entity._events=entity.data.scripts.events[:]
        entity.requirements={};entity.choose_cards=[]
        entity.assemble_recipe=recipe;entity.custom_card=True;entity.create_custom_card=install
    install(card)
    return card

def replace(source,top,bottom):
    p=source.controller
    previous=p.hero.power
    result=power(p.card('BE_004p',source=source),top,bottom)
    result.zone=Zone.PLAY
    for aura in list(source.game.active_aura_buffs):
        if aura.source is previous:aura.remove()
    if top=='TIME_100':source.game.queue_actions(source,[GiveDivineShield(p.hero)])
    source.game.refresh_auras()
    return result

def pairs(base):
    from standard_assemble import HALVES,RECORDS
    candidates=[c for c in sorted(POOL) if c!=base and HALVES[c]!=HALVES[base]
                and video_compatible(c,base) and video_compatible(base,c)
                and RECORDS[c]['secondHalf']!=RECORDS[base]['secondHalf']]
    return [(a,b) for a,b in combinations(candidates,2)
            if HALVES[a]!=HALVES[b] and RECORDS[a]['secondHalf']!=RECORDS[b]['secondHalf']]

class RajhChoice(Choice):
    choice_kind='assemble'
    result_type='HERO_POWER'
    title='拉夏：拼装被动英雄技能'
    description='选择一段替换主体效果，确认后立即替换英雄技能。按所提供的试玩服视频接入14种组件；其中2种另有开发者确认。'
    public_label='拉夏：替换被动英雄技能'
    def choose(self,option):
        if self.player.choice is not self or option not in self.cards:raise ValueError('拉夏选项已失效')
        self.player.choice=None
        replace(self.source,*option.assemble_recipe[1:])
        super().choose(option)
        self.source.game.resume_choice(self)

class OfferRajh(TargetedAction):
    def do(self,s,p):
        from standard_assemble import assemble,RECORDS
        viable=[(c,pairs(c)) for c in sorted(POOL) if cards.db[c].type==CardType.MINION]
        viable=[x for x in viable if x[1]]
        base,donor_pairs=s.game.random.choice(viable)
        donors=s.game.random.choice(donor_pairs);options=[]
        for donor in donors:
            for half in (0,1):
                top,bottom=(donor,base) if half==0 else (base,donor)
                option=assemble(p.card(base,source=s),top,bottom)
                option.assemble_option={'donor':donor,'name':RECORDS[donor]['name'],'half':half,
                                       'text':RECORDS[donor]['firstHalf' if half==0 else 'secondHalf']}
                options.append(option)
        choice=RajhChoice(p,options);choice.base=base;choice.base_card=p.card(base,source=s);choice.deferred=[]
        s.game.queue_actions(s,[choice])

class Rajh:
    tags={GameTag.BATTLECRY:True}
    play=OfferRajh(CONTROLLER)
class Passive:tags={PASSIVE_HERO_POWER:True}
CUSTOM={'BE_004':Rajh,'BE_004p':Passive}

def audit():
    return {'cardId':'BE_004','status':'supported_limited_pool','complete':False,
            'confirmed':sorted(CONFIRMED),'observed':sorted(OBSERVED),'videoMembers':sorted(RAJH_VIDEO),'videoSource':SOURCE_URL,
            'missingObserved':sorted(MISSING_OBSERVED),'executableComponents':len(POOL),
            'notes':['专用池，无职业或费用差限制；不以普通拼装池替代。',
                     '观察名单不是官方完整名单，候选权重和剩余候选尚未确认。',
                     '确认后直接替换技能；扰魔随当前技能生效；圣盾授予一次，受伤消耗后不刷新。']}
