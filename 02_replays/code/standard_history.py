"""Historical generators and explicit adapters, isolated from Standard decks."""
from fireplace.cards.utils import *
from fireplace.actions import TargetedAction,Choice
from standard_history_manifest import ALIASES,NATIVE,REUSED


class HistoricalDiscover(TargetedAction):
    def do(self,s,p):
        from historical_pools import playable_ids
        ids=playable_ids('past_nature',p.hero.data.card_class.name,s.id)
        if not ids:return
        choice=Choice(p,[p.card(cid,source=s) for cid in s.game.random.sample(ids,min(3,len(ids)))]).then(Give(p,Choice.CARD))
        choice.choice_kind='historical';choice.title='发现一张来自过去的自然法术'
        choice.description='历史候选池受限，只提供已实现的过去版本卡牌。可在本局使用，不开放非标准组牌；候选仅你可见。'
        s.game.queue_actions(s,[choice])


class HistoricalRandom(TargetedAction):
    TARGET=ActionArg();POOL=ActionArg()
    def do(self,s,p,pool):
        from historical_pools import playable_ids
        ids=playable_ids(pool,source=s.id)
        if ids:s.game.queue_actions(s,[Give(p,s.game.random.choice(ids))])


class Vurm:events=OWN_SPELL_PLAY.after(HistoricalDiscover(CONTROLLER))
class Memories:deathrattle=HistoricalRandom(CONTROLLER,'past_five')
class Warblades:deathrattle=HistoricalRandom(CONTROLLER,'past_demon')
class Empty:pass
CUSTOM={'TIME_013':Vurm,'TIME_040':Memories,'TIME_444':Warblades}


def effect(s,p,cid):
    if cid=='TIME_013':s.game.queue_actions(s,[HistoricalDiscover(p)])
    elif cid in {'TIME_040','TIME_444'}:
        s.game.queue_actions(s,[HistoricalRandom(p,'past_five' if cid=='TIME_040' else 'past_demon')])
    else:return False
    return True


def install(db,modern):
    from fireplace.cards import get_script_definition
    from standard_history_nature import SCRIPTS,ENCHANTS
    from standard_history_generation import SCRIPTS as GENERATED,ENCHANTS as GENERATED_ENCHANTS
    from standard_history_repeat import SCRIPTS as REPEAT
    for cid,script in {**SCRIPTS,**ENCHANTS,**GENERATED,**GENERATED_ENCHANTS,**REPEAT}.items():
        db[cid]=db.merge(cid,modern[cid],script);db.dbf[modern[cid].dbf_id]=cid
    for cid in NATIVE:
        db[cid]=db.merge(cid,modern[cid],Empty);db.dbf[modern[cid].dbf_id]=cid
    for cid in REUSED:
        script=get_script_definition(cid,modern[cid]);assert script is not None,cid
        db[cid]=db.merge(cid,modern[cid],script);db.dbf[modern[cid].dbf_id]=cid
    for cid,core in ALIASES.items():
        # Preserve the original printing's stats/cost/localization; inherit only
        # the explicitly reviewed executable effect and its loaded subcards.
        db[cid]=db.merge(cid,modern[cid],db[core].scripts);db.dbf[modern[cid].dbf_id]=cid
