using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Enchants;
using SabberStoneCore.Loader;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Tasks;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Model.Effects;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Auras;
using SabberStoneCore.Conditions;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    // Explicit mechanism dependencies only; no change to standard deck eligibility.
    internal static class ReplayDependencyCards
    {
        internal static Card[] AddDefinitions(Card[] existing)
        {
            var result=existing.ToList();
            void Add(string id,int dbf,string name,string text,int set,int cls,int cost,int type,params Tag[] other) {
                if(result.Any(c=>c.Id==id))return;
                if(result.Any(c=>c.AssetId==dbf))throw new InvalidOperationException("Replay dependency dbf collision: "+id);
                var tags=new List<Tag> {new Tag(GameTag.CARDNAME,(TagValue)name),new Tag(GameTag.CARDTEXT,(TagValue)text),
                    new Tag(GameTag.CARD_SET,(TagValue)set),new Tag(GameTag.CLASS,(TagValue)cls),
                    new Tag(GameTag.CARDTYPE,(TagValue)type),new Tag(GameTag.COST,(TagValue)cost)};
                tags.AddRange(other);result.Add(CardLoader.Build(new CardFacts.Entity {Id=id,AssetId=dbf,Tags=tags.ToArray()},overlay:true));
            }
            Add("GBL_001e",53189,"Cost changed","",3,12,0,6);
            Add("CATA_153e",125446,"Spark of Fury","+@ Attack.",existing.First(c=>c.Id=="CATA_153")[GameTag.CARD_SET],8,0,6);
            Add("GBL_009e",53198,"Cost changed","",3,12,0,6);
            Add("GBL_016e",129389,"Cost + 1","Costs (1) more.",3,12,0,6);
            Add("EDR_449e",114295,"魔法流逝","",1946,6,0,6,
                new Tag(GameTag.TAG_SCRIPT_DATA_NUM_1,(TagValue)1));
            Add("Yod_026e",56113,"Servant's Sacrifice","Increased Attack.",1403,12,0,6);
            Add("WW_425",101874,"Stargazing","Draw a different Arcane spell. If you play it this turn, it casts twice.",1892,4,2,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1));
            Add("WW_425e",102915,"Gazing","Casts twice if played this turn.",1892,12,0,6);
            Add("BT_003",56386,"Netherwind Portal","Secret: After your opponent casts a spell, summon a random 4-Cost minion.",1414,4,3,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1),new Tag(GameTag.SECRET,(TagValue)1));
            Add("TID_002e",75561,"Growing Strength","+1/+1.",1635,12,0,6);
            Add("CS2_102_H4",61924,"Armor Up!","Hero Power\nGain 2 Armor.",17,10,2,10);
            Add("CS2_102_H1",2830,"Armor Up!","Hero Power\nGain 2 Armor.",17,10,2,10);
            Add("CS2_034_H2",39791,"Fireblast","Hero Power\nDeal 1 damage.",17,4,2,10);
            Add("CS2_101_H2",46115,"Reinforce","Hero Power\nSummon a 1/1 Silver Hand Recruit.",17,5,2,10);
            Add("RLK_544",84428,"Arcane Defenders","Summon two 5/6 Golems with Taunt and Elusive.",1804,4,8,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1));
            Add("RLK_544t",84427,"Golem Guardian","Taunt. Elusive.",1804,4,5,4,
                new Tag(GameTag.ATK,(TagValue)5),new Tag(GameTag.HEALTH,(TagValue)6),new Tag(GameTag.TAUNT,(TagValue)1),
                new Tag(GameTag.CANT_BE_TARGETED_BY_SPELLS,(TagValue)1),new Tag(GameTag.CANT_BE_TARGETED_BY_HERO_POWERS,(TagValue)1));
            Add("WON_037",102562,"Cabalist's Tome","Get 3 random Mage spells.",1898,4,4,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1));
            Add("MIS_107",105573,"Manufacturing Error","Deal 3 damage randomly split among all enemy minions. If your deck has no minions, deal 3 more.",1897,4,2,5);
            Add("BT_407",56739,"Ur'zul Horror","Deathrattle: Add a 2/1 Lost Soul to your hand.",1494,14,1,4,
                new Tag(GameTag.ATK,(TagValue)2),new Tag(GameTag.HEALTH,(TagValue)1),new Tag(GameTag.DEATHRATTLE,(TagValue)1),
                new Tag(GameTag.CARDRACE,(TagValue)(int)Race.DEMON));
            Add("BT_407t",59518,"Lost Soul","",1494,14,1,4,
                new Tag(GameTag.ATK,(TagValue)2),new Tag(GameTag.HEALTH,(TagValue)1));
            Add("JAIL_504t5",128771,"Kazakus Potion Generator","Get a random 1-Cost Potion.",1988,12,1,5);
            Add("SCH_353",59639,"Cram Session","Draw $1 cards (improved by Spell Damage).",1443,4,2,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1));
            Add("AV_135",70239,"Stormpike Marshal","Taunt. If you took 5 or more damage on your opponent's turn, this costs (1).",1626,12,4,4,
                new Tag(GameTag.ATK,(TagValue)2),new Tag(GameTag.HEALTH,(TagValue)6),new Tag(GameTag.TAUNT,(TagValue)1));
            Add("AV_308",67826,"Grave Defiler","Battlecry: Choose a Fel spell in your hand. Get a copy of it.",1626,9,1,4,
                new Tag(GameTag.ATK,(TagValue)2),new Tag(GameTag.HEALTH,(TagValue)1),new Tag(GameTag.BATTLECRY,(TagValue)1));
            Add("SCH_270",59213,"Primordial Studies","Discover a Spell Damage minion. Your next one costs (1) less.",1443,12,1,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1),new Tag(GameTag.MULTIPLE_CLASSES,(TagValue)136));
            Add("SCH_270e",59700,"Studying Runes","Your next Spell Damage minion costs (1) less.",1443,12,0,6);
            Add("ETC_205",97360,"Volume Up","Draw 3 spells. Finale: Discover a copy of one.",1809,4,4,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1));
            Add("ETC_532",90592,"Rewind","Discover a copy of another spell you've cast this game.",1809,4,2,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1));
            Add("TID_708",75556,"Polymorph: Jellyfish","Transform a minion into a 4/1 Jellyfish with Spell Damage +2.",1658,4,3,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1));
            Add("TID_708t",75557,"Jellyfish","Spell Damage +2",1658,4,3,4,
                new Tag(GameTag.ATK,(TagValue)4),new Tag(GameTag.HEALTH,(TagValue)1),
                new Tag(GameTag.SPELLPOWER,(TagValue)2),new Tag(GameTag.CARDRACE,(TagValue)(int)Race.BEAST));
            Add("MAW_014",79598,"Prosecutor Mel'tranix","Battlecry: Your opponent can only play their left and right-most cards on their next turn.",1691,14,4,4,
                new Tag(GameTag.ATK,(TagValue)2),new Tag(GameTag.HEALTH,(TagValue)6),
                new Tag(GameTag.BATTLECRY,(TagValue)1),new Tag(GameTag.CARDRACE,(TagValue)(int)Race.DEMON));
            Add("MAW_014e2",86230,"Literally Unplayable","Only the left and right-most hand cards can be played.",1691,14,0,6);
            Add("BT_127",56676,"Imprisoned Satyr","Dormant for 2 turns. On awakening, reduce a random minion in hand by (5).",1414,2,3,4,
                new Tag(GameTag.ATK,(TagValue)3),new Tag(GameTag.HEALTH,(TagValue)3),
                new Tag(GameTag.CARDRACE,(TagValue)(int)Race.DEMON));
            Add("BT_737e",60595,"Imprisoned","Dormant for 2 turns.",1414,12,0,6,
                new Tag(GameTag.SCORE_VALUE_1,(TagValue)2),new Tag(GameTag.DORMANT_AWAKEN_CONDITION_ENCHANT,(TagValue)1));
            Add("BT_127e",58993,"Imprisoned Satyr","Costs (5) less.",1414,2,0,6);
            Add("ETC_081",90854,"Void Virtuoso","During your turn, your hero is Immune.",1809,9,1,4,
                new Tag(GameTag.ATK,(TagValue)1),new Tag(GameTag.HEALTH,(TagValue)3),
                new Tag(GameTag.CARDRACE,(TagValue)(int)Race.DEMON));
            Add("RLK_212",84242,"Brutal Annihilan","Taunt, Rush. After surviving damage, deal the same amount to the enemy hero.",1776,14,9,4,
                new Tag(GameTag.ATK,(TagValue)9),new Tag(GameTag.HEALTH,(TagValue)9),new Tag(GameTag.TAUNT,(TagValue)1),
                new Tag(GameTag.RUSH,(TagValue)1),new Tag(GameTag.CARDRACE,(TagValue)(int)Race.DEMON));
            Add("GDB_320",111981,"Eredar Brute","Taunt, Lifesteal. Costs (1) less per enemy minion.",1935,12,7,4,
                new Tag(GameTag.ATK,(TagValue)5),new Tag(GameTag.HEALTH,(TagValue)6),new Tag(GameTag.TAUNT,(TagValue)1),
                new Tag(GameTag.LIFESTEAL,(TagValue)1),new Tag(GameTag.CARDRACE,(TagValue)(int)Race.DEMON));
            Add("TSC_948",72929,"Gift of Azshara","Draw a card. If you played a Naga while holding this, draw another.",1658,4,2,5,
                new Tag(GameTag.SPELL_SCHOOL,(TagValue)1));
            return result.ToArray();
        }
        [StandardCard("CS1h_001_H1", 41886)]
        private static void ConfigureLesserHealSkin(Card card)
        {
            card.Implemented = true;
            card.SetPlayRequirements(new Dictionary<PlayReq, int> { { PlayReq.REQ_TARGET_TO_PLAY, 0 } });
            card.Power = new Power { PowerTask = new HealTask(2, EntityType.TARGET) };
        }

        [StandardCard("RLK_544",84428)]
        internal static void ArcaneDefenders(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {PowerTask=new SummonTask("RLK_544t",2)};
        }
        [StandardCard("RLK_544t",84427)]
        [StandardCard("BT_407t",59518)]
        [StandardCard("TID_708t",75557)]
        [StandardCard("BT_737e",60595)]
        [StandardCard("WW_425e",102915)]
        internal static void Token(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power ??= new Power();
        }
        [StandardCard("WW_425",101874)]
        internal static void Stargazing(Card card)
        {
            Token(card);
            card.Power=new Power {PowerTask=new CustomTask((g,c,s,t,stack)=>{
                var ctx=new EffectContext(g,c.Id,s.Id,stack:stack);
                var drawn=ctx.DrawWhere(p=>p is Spell && p.Card.Id!=card.Id && p.Card[GameTag.SPELL_SCHOOL]==1);
                if (drawn is Spell spell&&spell.Zone==c.HandZone)
                    RepeatRules.Mark(spell,(IPlayable)s,"WW_425e",thisTurn:true);
            })};
        }
        [StandardCard("BT_003",56386)]
        internal static void NetherwindPortal(Card card)
        {
            Token(card);
            card.Power=new Power {Trigger=new Trigger(TriggerType.AFTER_CAST){
                TriggerSource=TriggerSource.ENEMY,
                SingleTask=new CustomTask((g,c,s,t,stack)=>{
                    if(c.BoardZone.IsFull)return;
                    var ctx=new EffectContext(g,c.Id,s.Id,stack:stack);
                    var result=ctx.PickRandomCard(OfflinePoolDeclarations.FourCostMinion(),recipeDbfId:card.AssetId);
                    if(result!=null)ComplexTask.Secret(new SummonTask(result.Id)).Process(g,c,s,t,stack);
                })
            }};
        }
        [StandardCard("BT_127",56676)]
        internal static void ImprisonedSatyr(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Dormant=new DormantDefinition(2,"BT_737e",onAwaken:new CustomTask((g,c,s,t,stack)=>{
                var hand=c.HandZone.OfType<Minion>().ToArray();
                if(hand.Length>0)Generic.AddEnchantmentBlock(g,Cards.FromId("BT_127e"),(IPlayable)s,hand[g.Random.Next(hand.Length)]);
            }));
            card.Power=new Power();
        }
        [StandardCard("BT_127e",58993)]
        internal static void SatyrDiscount(Card card)
        {
            card.Implemented=true;card.Power=new Power {Enchant=new Enchant(Effects.ReduceCost(5))};
        }
        [StandardCard("ETC_081",90854)]
        internal static void VoidVirtuoso(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {Aura=new Aura(AuraType.HERO,new Effect(GameTag.IMMUNE,EffectOperator.SET,1)) {
                Condition=SelfCondition.IsMyTurn,Restless=true
            }};
        }
        [StandardCard("RLK_212",84242)]
        internal static void BrutalAnnihilan(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {Trigger=new Trigger(TriggerType.TAKE_DAMAGE) {
                TriggerSource=TriggerSource.SELF,
                Condition=new SelfCondition(s=>s is Minion body&&!body.IsDead&&s.Game.CurrentEventData?.EventNumber>0),
                SingleTask=new CustomTask((g,c,s,t,stack)=>Generic.DamageCharFunc((IPlayable)s,c.Opponent.Hero,g.CurrentEventData.EventNumber,false))
            }};
        }
        [StandardCard("GDB_320",111981)]
        internal static void EredarBrute(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {Aura=new AdaptiveCostEffect(source=>source.Controller.Opponent.BoardZone.Count)};
        }
        [StandardCard("TID_708",75556)]
        internal static void PolymorphJellyfish(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.SetPlayRequirements(new Dictionary<PlayReq,int> { {PlayReq.REQ_TARGET_TO_PLAY,0}, {PlayReq.REQ_MINION_TARGET,0} });
            card.Power=new Power {PowerTask=new TransformTask("TID_708t",EntityType.TARGET)};
        }
        [StandardCard("ETC_532",90592)]
        internal static void RewindSpell(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;card.ConsumesHistory=true;
            card.Power=new Power {PowerTask=new CustomTask((g,c,s,t,stack)=>{
                var available=g.HistoryFacts.Query.Casts()
                    .Where(f=>f.ControllerId==c.Id&&f.DbfId!=90592&&f.Outcome==HistoryCastOutcome.Completed)
                    .GroupBy(f=>f.DbfId).OrderBy(group=>group.Key)
                    .Select(group=>group.First().Definition.Materialize()).ToList();
                var offers=new List<Card>();
                while(available.Count>0&&offers.Count<3) {
                    int index=g.Random.Next(available.Count);
                    offers.Add(available[index]);available.RemoveAt(index);
                }
                if(offers.Count>0)new EffectContext(g,c.Id,s.Id,stack:stack).Discover(offers.ToArray());
            })};
        }
        [StandardCard("MAW_014",79598)]
        internal static void Prosecutor(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {PowerTask=new CustomTask((g,c,s,t,stack)=>{
                var actor=Enchantment.GetInstance(c.Opponent,(IPlayable)s,c.Opponent,Cards.FromId("MAW_014e2"));
                actor.Power.Trigger.Activate(actor);
            })};
        }
        [StandardCard("MAW_014e2",86230)]
        internal static void ProsecutorRestriction(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {Trigger=new Trigger(TriggerType.TURN_END) {SingleTask=RemoveEnchantmentTask.Task}};
        }
        [StandardCard("WON_037",102562)]
        internal static void CabalistsTome(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            var mageSpells=new OfflinePoolFilter(classMode:PoolClassMode.Exact,exactClass:CardClass.MAGE,type:CardType.SPELL);
            card.Power=new Power {PowerTask=EffectContext.Task(ctx=>{
                for(int i=0;i<3;i++) {
                    var spell=ctx.PickRandomCard(mageSpells);
                    if(spell!=null)ctx.AddToHand(spell.Id);
                }
                return TaskState.COMPLETE;
            })};
        }
        [StandardCard("MIS_107",105573)]
        internal static void Malfunction(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {PowerTask=new CustomTask((g,c,s,t,k)=> {
                int burst=3+SpellDamageRules.Bonus((IPlayable)s);
                var hit=ComplexTask.DamageRandomTargets(1,EntityType.OP_MINIONS,1);
                SplitHits.Inline(g,c,s,burst,hit,deathProcessing:true);
                if (!c.DeckZone.Any(p=>p.Card.Type==CardType.MINION))
                    SplitHits.Inline(g,c,s,burst,hit,deathProcessing:true);
            })};
        }
        [StandardCard("BT_407",56739)]
        internal static void UrzulHorror(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {DeathrattleTask=EffectContext.Task(ctx=>{
                ctx.AddToHand("BT_407t");
                return TaskState.COMPLETE;
            })};
        }
        [StandardCard("JAIL_504t5",128771)]
        internal static void PotionGenerator(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {PowerTask=new CustomTask((g,c,s,t,stack)=> {
                AyaLotusKingpin.GeneratePotion(c,(IPlayable)s);
            })};
        }
        [StandardCard("SCH_353",59639)]
        internal static void CramSession(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {PowerTask=new CustomTask((g,c,s,t,stack)=> {
                int amount=1+c.CurrentSpellPower+(s?[GameTag.SPELLPOWER]??0);
                for(int i=0;i<amount&&g.State==State.RUNNING;i++)Generic.Draw(c);
            })};
        }
        [StandardCard("AV_135",70239)]
        internal static void Marshal(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;card.ConsumesHistory=true;
            card.Power=new Power {Aura=new AdaptiveCostEffect(p=> {
                var q=p.Game.HistoryFacts.Query;
                int turn=q.Events<TurnStartedFact>().Where(f=>f.ControllerId==p.Controller.Opponent.Id).Select(f=>f.Turn).DefaultIfEmpty(-1).Max();
                return q.Damage(new HistoryWindow(turn)).Where(f=>f.VictimControllerId==p.Controller.Id&&f.VictimType==CardType.HERO).Sum(f=>f.Amount)>=5?3:0;
            })};
        }
        [StandardCard("AV_308",67826)]
        internal static void Defiler(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {PowerTask=StateTaskList.Suspendable("replay-dependency/AV_308/v1",
                new SelectEntityThenContinueTask(new SelectorSpec(SelectorSource.Hand,cardType:CardType.SPELL,spellSchool:7)),
                new CustomTask((g,c,s,t,stack)=> {
                    var selected=stack.Playables.LastOrDefault();
                    if(selected?.Zone==c.HandZone)Generic.Copy(c,s,selected,Zone.HAND);
                }))};
        }
        private static OfflinePoolFilter SpellpowerPool()=>OfflinePoolFilter.Discover(type:CardType.MINION,keyword:GameTag.SPELLPOWER);
        [OfflinePool("SCH_270",59213)]
        internal static PoolRequirement[] Pools()=>new[]{new PoolRequirement("spell-damage",SpellpowerPool(),new[]{"MAGE","SHAMAN"})};
        [StandardCard("SCH_270",59213)]
        internal static void Studies(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {PowerTask=StateTaskList.Suspendable("replay-dependency/SCH_270/v1",
                new DiscoverThenContinueTask(SpellpowerPool(),recipeDbfId:59213),new CustomTask((g,c,s,t,stack)=> {
                    var chosen=stack.Playables.LastOrDefault();
                    if(chosen!=null)Generic.AddHandPhase(c,c.SetasideZone.Remove(chosen));
                    Generic.AddEnchantmentBlock(g,Cards.FromId("SCH_270e"),(IPlayable)s,c);
                }))};
        }
        [StandardCard("SCH_270e",59700)]
        internal static void StudiesDiscount(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            var spellpower=new SelfCondition(p=>p is Minion&&p[GameTag.SPELLPOWER]>0);
            card.Power=new Power {Aura=new Aura(AuraType.HAND,Effects.ReduceCost(1)){Condition=spellpower},
                Trigger=new Trigger(TriggerType.PLAY_MINION){TriggerSource=TriggerSource.FRIENDLY,Condition=spellpower,SingleTask=RemoveEnchantmentTask.Task}};
        }
        internal static bool NagaWhileHolding(IPlayable source)
        {
            var q=source.Game.HistoryFacts.Query;
            var held=q.Residence(source.Id,Zone.HAND);
            return q.Plays(held).Any(f=>f.ControllerId==source.Controller.Id && f.Races.Contains(Race.NAGA));
        }
        [StandardCard("TSC_948",72929)]
        internal static void GiftOfAzshara(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;card.ConsumesHistory=true;
            card.PoweredUpWhen(NagaWhileHolding);
            card.Power=new Power {PowerTask=new CustomTask((g,c,s,t,stack)=> {
                bool playedNaga=NagaWhileHolding((IPlayable)s);
                Generic.Draw(c);
                if(playedNaga && g.State==State.RUNNING)Generic.Draw(c);
            })};
        }
        [StandardCard("ETC_205",97360)]
        internal static void Volume(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            card.Power=new Power {PowerTask=StateTaskList.Suspendable("replay-dependency/ETC_205/v1",
                new CustomTask((g,c,s,t,stack)=> {
                    bool finale=FinaleRules.Qualified((IPlayable)s);var drawn=new List<IPlayable>();
                    var ctx=new EffectContext(g,c.Id,s.Id);
                    for(int i=0;i<3&&g.State==State.RUNNING;i++) {
                        var p=ctx.DrawWhere(p=>p.Card.Type==CardType.SPELL);if(p!=null)drawn.Add(p);
                    }
                    stack.Playables=finale?drawn.ToArray():Array.Empty<IPlayable>();
                }),new DiscoverThenContinueTask((g,c,s,stack)=>stack.Playables.Select(p=>p.Card).Distinct().ToArray()),
                new CustomTask((g,c,s,t,stack)=> {
                    var chosen=stack.Playables.LastOrDefault();if(chosen!=null)Generic.AddHandPhase(c,c.SetasideZone.Remove(chosen));
                }))};
        }
    }
}
