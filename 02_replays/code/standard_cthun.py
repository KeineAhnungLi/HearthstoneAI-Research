"""Project C'Thun skill resolver for BE_204, not the Old God activation system."""
from fireplace.cards.utils import *
from fireplace.actions import Choice,TargetedAction

ABILITIES=('BE_013t1','BE_013t2','BE_013t3','BE_013t4')
TOKENS=set(ABILITIES)|{'BE_013t5','BE_013t2e1'}

def gaze_targets(player):
    # A minion-triggered ability is not a spell or a hero power: Elusive is legal.
    return [c for c in player.opponent.field if not c.dead and not c.dormant and not c.immune
            and not c.stealthed and not c.cant_be_targeted_by_opponents]

def record(source,ability,effected):
    player=source.controller
    if not hasattr(player,'cthun_history'):player.cthun_history=[]
    player.cthun_history.append({'ability':ability,'turn':source.game.turn,'effected':bool(effected)})

class ResolveSkill(TargetedAction):
    TARGET=ActionArg()
    ABILITY=ActionArg()
    VICTIM=ActionArg()
    def do(self,source,player,ability,victim):
        if ability not in ABILITIES:raise ValueError('Unknown Cthun ability')
        skill=player.card(ability,source=source)
        effected=False
        if ability=='BE_013t1':
            effected=bool(player.opponent.characters)
            record(source,ability,effected)
            source.game.queue_actions(skill,[Hit(RANDOM_ENEMY_CHARACTER,1)*7])
            return
        elif ability=='BE_013t2':
            friends=[c for c in player.field if c is not source and not c.dead and not c.dormant]
            chosen=source.game.random.sample(friends,min(2,len(friends)))
            effected=bool(chosen)
            for c in chosen:source.game.queue_actions(skill,[Buff(c,'BE_013t2e1')])
        elif ability=='BE_013t3':
            if victim not in gaze_targets(player):raise ValueError('凝视目标已失效')
            effected=True
            record(source,ability,effected)
            source.game.queue_actions(skill,[Hit(victim,5)])
            return
        else:
            effected=len(player.field)<7
            source.game.queue_actions(skill,[Summon(player,'BE_013t5')*2])
        record(source,ability,effected)

class GazeChoice(Choice):
    choice_kind='cthun_target'
    title='克苏恩的凝视：选择敌方随从'
    description='造成 5 点伤害并吸血。此技能不受法术伤害加成影响。'
    def choose(self,card):
        if card not in self.cards or card not in gaze_targets(self.player):raise ValueError('不是合法凝视目标')
        super().choose(card)
        self.source.game.queue_actions(self.source,[ResolveSkill(self.player,'BE_013t3',card)])
        self.public_label='触发克苏恩的凝视 → '+card.data.name

class SkillChoice(Choice):
    choice_kind='cthun'
    title='选择一项克苏恩技能'
    description='触发固定技能，不获取卡牌，不消耗额外法力。凝视需要可选的敌方随从。'
    def choose(self,card):
        if card not in self.cards:raise ValueError('不是合法技能选项')
        if card.id=='BE_013t3' and not gaze_targets(self.player):raise ValueError('没有合法凝视目标')
        super().choose(card)
        if card.id=='BE_013t3':
            self.source.game.queue_actions(self.source,[GazeChoice(self.player,gaze_targets(self.player))])
            self.public_label='选择克苏恩的凝视'
        else:
            self.source.game.queue_actions(self.source,[ResolveSkill(self.player,card.id,None)])
            self.public_label='触发'+card.data.name
class OfferSkills(TargetedAction):
    def do(self,source,player):
        ids=[cid for cid in ABILITIES if cid!='BE_013t3' or gaze_targets(player)]
        source.game.queue_actions(source,[SkillChoice(player,[player.card(cid,source=source) for cid in ids])])
class Slithering:play=OfferSkills(CONTROLLER)
CUSTOM={'BE_204':Slithering,'BE_013t2e1':buff(2,3)}
