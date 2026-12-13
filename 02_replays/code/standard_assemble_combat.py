from fireplace.cards.utils import *
from hearthstone.enums import Zone
from standard_combat import ForcedAttack,AttackRandomEnemy,living
from standard_assemble_combat_manifest import HALVES

def effect(s,p,cid):
    if cid not in HALVES:return False
    if not living(s):return True
    if cid=='BE_999':s.game.queue_actions(s,[AttackRandomEnemy(s,False)])
    elif cid in {'CORE_TTN_866','JAIL_435'}:
        enemies=[c for c in p.opponent.field if living(c)]
        s.game.random.shuffle(enemies)
        s.game.queue_actions(s,[ForcedAttack(c,s) for c in enemies])
    elif cid=='EDR_014':
        enemies=[c for c in p.opponent.field if living(c)]
        targets=s.game.random.sample(enemies,min(2,len(enemies)))
        s.game.queue_actions(s,[ForcedAttack(s,c) for c in targets])
    elif cid=='RLK_720':
        pool=[c for c in p.opponent.characters if living(c)]
        if pool:
            lowest=min(c.health for c in pool)
            target=s.game.random.choice([c for c in pool if c.health==lowest])
            s.game.queue_actions(s,[ForcedAttack(s,target)])
    return True

def extend_script(attrs,trigger,action,second):
    if trigger=='all_start':attrs['events']=BeginTurn(ALL_PLAYERS).on(action)
    elif trigger=='battle_cost_three':
        attrs['tags'][GameTag.BATTLECRY]=True
        attrs['play']=lambda s:[action] if getattr(s,'last_play_cost',s.cost)<=3 else []
