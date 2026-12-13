"""Stateful demon deathrattles, using actual deck entities and enchantments."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction
from hearthstone.enums import Race,Zone

OMEN_COUNTER='LOCAL_OMEN_ATTACK'
MORAGG_RETURN='LOCAL_MORAGG_RETURN'


def run(s,a):return s.game.queue_actions(s,a)
def omen_damage(c):return 1+sum(b.store_card for b in c.buffs if b.id==OMEN_COUNTER)


class ImproveOmen(TargetedAction):
    def do(self,s,c):run(s,[Buff(c,OMEN_COUNTER,store_card=1)])
class OmenBlast(TargetedAction):
    def do(self,s,p):run(s,[Hit(p.opponent.characters,omen_damage(s))])
class Omen:
    events=Attack(SELF).after(ImproveOmen(SELF))
    deathrattle=OmenBlast(CONTROLLER)
class OmenAttack:pass


class MoraggRecruit(TargetedAction):
    def do(self,s,p):
        pool=[c for c in p.deck if c.type==CardType.MINION and (Race.DEMON in c.races or Race.ALL in c.races)]
        if not pool or len(p.field)>=7:return
        c=s.game.random.choice(pool)
        # The summoned entity retains its deck enchantments. Summon does not
        # activate its battlecry. Attach the return deathrattle only if it enters.
        run(s,[Summon(p,c),GrantReturn(c)])
class GrantReturn(TargetedAction):
    def do(self,s,c):
        if c.zone==Zone.PLAY:run(s,[Buff(c,MORAGG_RETURN)])
class ReturnMoragg(TargetedAction):
    def do(self,s,p):run(s.owner,[Summon(p,'JAIL_906')])
class MoraggReturn:
    tags={GameTag.DEATHRATTLE:True}
    deathrattle=ReturnMoragg(CONTROLLER)
class Moragg:deathrattle=MoraggRecruit(CONTROLLER)


CUSTOM={'EDR_421':Omen,'JAIL_906':Moragg}
ENCHANTS={OMEN_COUNTER:OmenAttack,MORAGG_RETURN:MoraggReturn}
