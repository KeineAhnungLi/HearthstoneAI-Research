using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.CardSets.Client;
using SabberStoneCore.CardSets.Client.Sets;
using SabberStoneCore.Conditions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.Loader
{
    // A declared component is not necessarily executable. Conditions before '&' belong
    // to the upper half; only complete, independently executable lower recipes are admitted.
    public static class AssembleSplitRecipes
    {
        private static ISimpleTask FrostburnTwins()
        {
            var ordinary = new SummonTask("FIR_901t",2,SummonSide.RIGHT);
            return new CustomTask((g,c,s,t,k) => {
                if (s is not Minion dead || dead.Zone != c.GraveyardZone)
                {
                    ordinary.Process(g,c,s,t,k);
                    return;
                }
                // The right twin leaves one occupied slot beside the original gap; the left twin fills the gap.
                var ctx = new EffectContext(g,c.Id,s.Id,stack:k);
                ctx.Summon("FIR_901t", Math.Min(dead.LastBoardPosition + 1, c.BoardZone.SlotCount));
                if (!c.BoardZone.IsFull && ctx.Summon("FIR_901t",Math.Min(dead.LastBoardPosition,c.BoardZone.SlotCount))!=0)
                    dead.LastBoardPosition++;
            });
        }
        private static readonly HashSet<string> NativeKinds = new HashSet<string> {
            "battle", "death", "end", "battle_death", "minion", "hero_attack", "damaged",
            "attacked", "power", "spell_on", "spell_after", "holy_after", "draw",
            "self_attack_on", "self_attack_after", "all_end", "combo_after", "undead_died",
            "own_hero_hurt", "neutral_after", "elemental_summoned", "friend_shield_lost",
            "self_shield_lost", "fire_after", "hand_entry"
            , "end_full", "end_mana", "spell_minion_after", "fel_after", "survived_minion_attack",
            "all_start", "last_mana", "repeat_minion", "adjacent_attack", "stealth_friend_attack", "friend_died",
            "colossal_heal", "end_colossal", "first_spell_damage", "end_no_attack"
        };
        // These native definitions contain auxiliary behavior, card-ID dispatch, or
        // a delayed effect that cannot be transferred just by borrowing PowerTask.
        private static readonly Dictionary<string,string> Pending = new Dictionary<string,string> {
        };
        private static readonly HashSet<string> Explicit = new HashSet<string> {
            "CORE_BT_480", "TIME_021", "BE_264", "CORE_EX1_131", "DINO_138", "DINO_404", "TLC_429", "TLC_903", "END_015",
            "TIME_062", "EDR_457", "CORE_BAR_313", "CORE_RLK_814", "END_019", "FIR_961", "CATA_483", "FIR_956", "FIR_901",
            "TIME_019", "CORE_CATA_001", "END_004", "BE_550", "DINO_434", "JAIL_328", "BE_996", "CORE_NEW1_021", "TIME_049",
            "CATA_528", "FIR_902", "BE_873", "TLC_232", "CORE_EDR_003", "CORE_LOE_039", "CORE_RLK_066", "EDR_014",
            "TLC_226", "BE_270", "JAIL_462", "TIME_037", "TIME_213", "BE_994", "TLC_606", "JAIL_379", "JAIL_912", "BE_749", "TLC_522", "FIR_952", "FIR_927"
        };
        public static string Kind(Card card) => card != null && AssembleMigrationManifest.Triggers.TryGetValue(card.Id,out var kind) ? kind : null;
        public static string Limitation(Card card)
        {
            if (card == null || Kind(card) == null) return "Not in migrated component manifest";
            if (Pending.TryGetValue(card.Id,out var note)) return note;
            if (!NativeKinds.Contains(Kind(card)) && !Explicit.Contains(card.Id)) return "Conditional or compound upper/lower separation pending: " + Kind(card);
            if (!card.Implemented || NativePayload(card) == null) return "Native standalone payload unavailable";
            return null;
        }
        public static bool Supports(Card card) => Limitation(card) == null;

        private static readonly HashSet<string> CompoundHeaders = new HashSet<string> {
            "BE_270", "JAIL_462", "TIME_037", "BE_994", "TLC_606", "JAIL_379"
        };
        private static bool UsesFramePlayHeader(Card top) =>
            !AssembleCatalog.HasDeathrattle(top) && (AssembleCatalog.HasBattlecry(top)
                || Kind(top) == "outcast" || Kind(top) == "kindred" || Kind(top) == "combo")
            || Kind(top) == "kindred_draw_death"; // This header's fixed deathrattle draws, never borrows the choice.

        public static bool SupportsManualChoiceHeader(Card top) => AssembleCatalog.Supports(top);
        public static string ChoiceContinuation(Card top) => UsesFramePlayHeader(top) ? "saved_play_frame" : "checkpoint_journal";
        internal static ISimpleTask ForEvent(ISimpleTask payload) => payload is DecisionBattlecryTask decision
            ? new EventDecisionTask(decision.Recipe) : payload;

        public static string CombinationLimitation(Card top,Card bottom)
        {
            var lower=AssembleCatalog.Normalize(AssembleCatalog.Half(bottom,false));
            bool choice=lower.Contains("Discover") || bottom.Id=="BE_204";
            if(choice && AssembleCatalog.Payload(bottom) is not DecisionBattlecryTask)
                return "Choice payload has no registered continuation recipe";
            return null;
        }

        internal static ISimpleTask NativePayload(Card card)
        {
            var kind = Kind(card);
            if (kind == null || Pending.ContainsKey(card.Id)) return null;
            var custom = PayloadOverride(card);
            if (custom != null) return custom;
            if (kind == "outcast_death" || kind == "kindred_death" || kind == "battle_copies_death" || kind == "battle_one_minion_death") return card.Power?.DeathrattleTask;
            if (kind == "combo") return card.Power?.ComboTask;
            if (kind == "battle_immune" || kind == "battle_death_discount" || kind == "battle_double_corpses" || kind == "battle_combo_death") return card.Power?.PowerTask;
            if (kind == "battle" || kind == "battle_death") return card.Power?.PowerTask ?? card.Power?.DeathrattleTask;
            if (kind == "death") return card.Power?.DeathrattleTask;
            return card.Power?.Trigger?.SingleTask;
        }

        internal static Trigger WithPayload(Trigger trigger, ISimpleTask payload) => trigger == null ? null :
            new Trigger(trigger.Type) {
                TriggerSource = trigger.TriggerSource, TriggerActivation = trigger.TriggerActivation,
                Condition = trigger.Condition, OwnerCondition = trigger.OwnerCondition,
                EitherTurn = trigger.EitherTurn, FastExecution = trigger.FastExecution,
                RemoveAfterTriggered = trigger.RemoveAfterTriggered, OrderDeathByPlay = trigger.OrderDeathByPlay,
                DormantHelperAfterCounteredPlay = trigger.DormantHelperAfterCounteredPlay, SingleTask = payload
            };

        internal static Power Compose(Card top, Card bottom, ISimpleTask payload)
        {
            var kind = Kind(top);
            bool decisionPayload = payload is DecisionBattlecryTask;
            payload = ForEvent(payload);
            var power = new Power();
            if (AssembleCatalog.HasBattlecry(top)) power.PowerTask = payload;
            if (AssembleCatalog.HasDeathrattle(top)) power.DeathrattleTask = payload;
            if (Gate(top) is Func<IPlayable,bool> condition)
            {
                var guarded = new CustomTask((g,c,s,t,k) => { if(condition((IPlayable)s)) payload.Process(g,c,s,t,k); });
                if (power.PowerTask != null) power.PowerTask = guarded;
                if (power.DeathrattleTask != null) power.DeathrattleTask = guarded;
            }
            if (kind == "combo") power.ComboTask = payload;
            if (kind == "battle_combo_death") power.ComboTask = payload;
            if (kind == "outcast" || kind == "outcast_death")
                power.PowerTask = new CustomTask((g,c,s,t,k) => { if(OutcastRules.PlayedFromEdge((IPlayable)s)) payload.Process(g,c,s,t,k); });
            if (kind == "kindred" || kind == "kindred_death") power.PowerTask = KindredRules.Clause(payload);
            if (kind == "kindred_draw_death") { power.DeathrattleTask=top.Power.DeathrattleTask; power.PowerTask=KindredRules.Clause(payload); }
            if (kind == "battle_copies_death" || kind == "battle_one_minion_death") power.PowerTask = top.Power.PowerTask;
            if (CompoundHeaders.Contains(top.Id))
                power.PowerTask = new AssembleHeaderTask(top,payload);
            if (top.Id=="BE_270" && bottom.Id=="CORE_GVG_114")
                power.PowerTask=new AssembleHeaderTask(top,new CustomTask((g,c,s,t,k)=> {
                    if(c.BoardZone.IsFull)return;
                    var ctx=new EffectContext(g,c.Id,s.Id,stack:k);
                    var chosen=ctx.PickRandomCard(OfflinePoolDeclarations.LegendaryMinion(),recipeDbfId:top.AssetId);
                    if(chosen!=null)ctx.Summon(chosen.Id,EffectContext.DeathrattlePosition(c,s));
                }));
            if (top.Id=="JAIL_912") power.DeathrattleTask=ComplexTask.Create(new HealTask(6,EntityType.HERO),payload);
            if (top.Id=="BE_749") power.DeathrattleTask=new CustomTask((g,c,s,t,k)=> {
                var ctx=new EffectContext(g,c.Id,s.Id,stack:k);int position=EffectContext.DeathrattlePosition(c,s);
                for(int i=0;i<2;i++) { var chosen=ctx.PickRandomCard(OfflinePoolDeclarations.OneCostMinion(),recipeDbfId:top.AssetId); if(chosen!=null)ctx.Summon(chosen.Id,Math.Min(position+i,c.BoardZone.SlotCount)); }
                payload.Process(g,c,s,t,k);
            });
            if (kind == "battle_immune" || kind == "battle_death_discount") power.Aura = top.Power.Aura;
            // A Battlecry's helper trigger is part of its payload, not a second header.
            if (power.PowerTask == null && power.DeathrattleTask == null && power.ComboTask == null)
                power.Trigger = WithPayload(top.Power?.Trigger, payload);
            if (top.Id == "CORE_EX1_007" && bottom.Id == "CORE_NEW1_020")
            {
                // In this recursive combination a killing hit still starts a wave. Once
                // mortally wounded, its own wave cannot start another on the same body.
                power.Trigger.OwnerCondition = new SelfCondition(owner =>
                    owner.Game.CurrentEventData?.EventSource != owner ||
                    !owner.Game.CurrentEventData.DamageTargetWasDying);
            }
            if(top.Id=="BE_873" || top.Id=="TLC_232") power.Trigger=new Trigger(TriggerType.TURN_START) {RemoveAfterTriggered=true,SingleTask=payload};
            if(top.Id=="TIME_213") power.Trigger=top.Power.Trigger;
            if (top.Id=="FIR_952" || top.Id=="FIR_927" || decisionPayload && UsesFramePlayHeader(top))
                power.PowerTask=new DecisionBattlecryTask(SuspendableTask.FromDefinitionKey(RecipePrefix+top.Id+"/"+bottom.Id));
            if (top.Id == "BE_997") power.Trigger.SingleTask = new CustomTask((g,c,s,t,k) => {
                // The shared Pandaren exclusion belongs to the header, not to its borrowed payload.
                if(ProtoPandaren.CanTrigger(s,t)) payload.Process(g,c,s,t,k);
            });
            if (top.Id == "BE_996") {
                power.Trigger = WithPayload(top.Power.Trigger,payload);
                power.Trigger.OwnerCondition = new SelfCondition(p => p.Controller == p.Game.CurrentPlayer);
            }
            if(bottom.Id=="BE_734") {
                var delayed=new Trigger(TriggerType.TURN_END) {EitherTurn=true,
                    OwnerCondition=new SelfCondition(p=>p[PendingCopies]>0),SingleTask=new CustomTask((g,c,s,t,k)=>{
                        int count=s[PendingCopies];s[PendingCopies]=0;
                        if(s is not Minion m)return;
                        for(int i=0;i<count&&m.Zone==c.BoardZone&&!m.IsDead&&!c.BoardZone.IsFull;i++)
                            Generic.Copy(c,s,m,Zone.PLAY,zonePosition:m.ZonePosition+1+i,preserveBoardMinionState:true);
                    })};
                power.Trigger=power.Trigger==null?delayed:new MultiTrigger(power.Trigger,delayed);
            }
            return power;
        }

        private const GameTag PendingCopies=(GameTag)31980;
        private const string RecipePrefix="assemble/split/v1/";
        private const string DiscoverPrefix="assemble/discover-payload/v1/";
        internal static ISimpleTask[] ResolveRecipe(string key)
        {
            if(key!=null && key.StartsWith(DiscoverPrefix,StringComparison.Ordinal)) {
                var id=key.Substring(DiscoverPrefix.Length);var card=Cards.FromId(id);var discoverSteps=new List<ISimpleTask>();
                if(id=="TLC_461")discoverSteps.Add(new CustomTask((g,c,s,t,k)=>k.Number=c.RemainingMana));
                if(id=="TIME_013")discoverSteps.Add(new DiscoverThenContinueTask((g,c,s,k)=>{
                    var offers=TimeTravelPastPools.Offers(g,c,s,id,"nature");
                    return offers.Length>0?offers:TimeTravelPastPools.Offers(g,c,s,id,"fallback",CardClass.SHAMAN);
                }));
                else discoverSteps.Add(new DiscoverThenContinueTask(id=="CORE_LOE_039"?CoreCostPools.Mech():
                    id=="CORE_RLK_066"?OfflinePoolDeclarations.BloodRuneCard():TheLostCityPools.ScavengerCard(),
                    costBinding:id=="TLC_461"?PoolCostBinding.StackNumber:PoolCostBinding.None,recipeDbfId:card.AssetId));
                discoverSteps.Add(new CustomTask((g,c,s,t,k)=>{var chosen=k.Playables.FirstOrDefault();if(chosen!=null&&Generic.RemoveFromZone(c,chosen))Generic.AddHandPhase(c,chosen);}));
                return discoverSteps.ToArray();
            }
            if(key==null || !key.StartsWith(RecipePrefix,StringComparison.Ordinal))return null;
            var ids=key.Substring(RecipePrefix.Length).Split('/');
            if(ids.Length!=2)throw new ArgumentException("Invalid split continuation key");
            var top=Cards.FromId(ids[0]);var lower=AssembleCatalog.Payload(Cards.FromId(ids[1]));
            var steps=new List<ISimpleTask>();
            if(Gate(top)!=null)steps.Add(new SplitGateTask(top));
            if(Kind(top)=="outcast")steps.Add(new HeaderEligibilityTask(top));
            if(Kind(top)=="combo")steps.Add(new HeaderEligibilityTask(top));
            if(top.Id=="FIR_952" || top.Id=="FIR_927") {
                steps.Add(new DiscoverThenContinueTask(top.Id=="FIR_952"?Scorchreaver.Filter:EmberscarredWhelp.Pool,recipeDbfId:top.AssetId));
                steps.Add(new CustomTask((g,c,s,t,k)=>{var chosen=k.Playables.FirstOrDefault();if(chosen!=null&&Generic.RemoveFromZone(c,chosen))Generic.AddHandPhase(c,chosen);k.Playables.Clear();}));
            }
            var lowerRecipe = lower is DecisionBattlecryTask decision ? decision.Recipe : null;
            if(lowerRecipe != null && (CompoundHeaders.Contains(top.Id) || Kind(top)=="kindred" || Kind(top)=="kindred_draw_death"))
                steps.Add(new RepeatRecipeTask(lowerRecipe,(g,c,s,t,k)=>
                    Kind(top)=="kindred" || Kind(top)=="kindred_draw_death"
                        ? KindredRules.BeginMatchedClause((IPlayable)s) : RunHeader(top,g,c,s,t,k)));
            else steps.Add(lowerRecipe ?? lower);
            return steps.ToArray();
        }
        private sealed class HeaderEligibilityTask : SimpleTask
        {
            private readonly Card top;
            internal HeaderEligibilityTask(Card card) { top=card; }
            public override TaskState Process(in Game game,in Controller controller,in IEntity source,in IPlayable target,in TaskStack stack=null)
            {
                bool active=Kind(top)=="outcast"?OutcastRules.PlayedFromEdge((IPlayable)source):controller.IsComboActive;
                if(active && Kind(top)=="combo")game.Facts.ComboActivated((IPlayable)source);
                return active?TaskState.COMPLETE:TaskState.STOP;
            }
        }
        private sealed class SplitGateTask:SimpleTask
        {
            private readonly Card top;
            internal SplitGateTask(Card card){top=card;}
            public override TaskState Process(in Game game,in Controller controller,in IEntity source,in IPlayable target,in TaskStack stack=null)
                => Gate(top)((IPlayable)source)?TaskState.COMPLETE:TaskState.STOP;
        }

        public static string UpperId(Card card) => card[AssembleRules.FirstHalf] == 0 ? card.Id : Cards.FromAssetId(card[AssembleRules.FirstHalf]).Id;
        internal static int RunHeader(Card top,Game g,Controller c,IEntity s,IPlayable t,TaskStack k) {
            var ctx=new EffectContext(g,c.Id,s.Id,stack:k);int repeats=1;
            switch(top.Id) {
                case "BE_270": repeats=0; for(int i=0;i<2;i++){ bool space=!c.HandZone.IsFull;var drawn=Generic.Draw(c);if(space&&drawn!=null&&drawn is not Minion)repeats++; } break;
                case "JAIL_462": var first=ctx.DrawEntity();var second=ctx.DrawEntity();repeats=first is Minion && second is Minion?1:0;break;
                case "TIME_037": ComplexTask.DrawFromDeck(1,SelfCondition.IsMinion).Process(g,c,s,t,k);break;
                case "BE_994": if(t is not Minion victim)return 0;ctx.Damage(victim.Id,6);if(victim.IsDead)return 0;break;
                case "TLC_606": if(t is not Minion enemy)return 0;ctx.Damage(enemy.Id,2);if(!enemy.IsDead)return 0;break;
                case "JAIL_379": var spells=c.DeckZone.OfType<Spell>().ToArray();if(spells.Length==0)return 0;var spell=spells[g.Random.Next(spells.Length)];Generic.RevealCardBlock((IPlayable)s,spell);if(spell.Cost<5)return 0;break;
            }
            return repeats;
        }

        private static Func<IPlayable,bool> Gate(Card top) => Kind(top) switch {
            "battle_dragon" => p => p.Controller.HandZone.Any(x => x.Id != p.Id && x.Card.IsRace(Race.DRAGON)),
            "battle_healed" => p => HealingRules.RestoredHealthThisTurn(p.Controller),
            "battle_shadow" => p => p.Controller.HandZone.Any(x => x.Id != p.Id && x.Card.Type == CardType.SPELL && x.Card[GameTag.SPELL_SCHOOL] == 6),
            "battle_big_spell" => p => p.Controller.HandZone.Any(x => x.Id != p.Id && x.Card.Type == CardType.SPELL && x.Cost >= 5),
            "battle_hero_hurt" => p => p.Game.HistoryFacts.Query.HeroTookDamage(p.Controller.Id,p.Game.HistoryFacts.Query.ThisTurn),
            "battle_spell_damage" => p => p.Game.HistoryFacts.Query.AnySpellDamage(p.Controller.Id,p.Game.HistoryFacts.Query.ThisTurn),
            "battle_gift_in_hand" => p => p.Controller.HandZone.Any(x => x.Id != p.Id && x is Minion && DarkGifts.Has(x)),
            "battle_if_aura" => p => AuraSpellRules.HasActive(p.Controller),
            "battle_cost_three" => p => (p.Zone==p.Controller.HandZone?p.Cost:p[GameTag.TAG_LAST_KNOWN_COST_IN_HAND])<=3,
            "battle_other_mech" => p => p.Controller.BoardZone.Any(m=>m.Id!=p.Id&&m.Card.IsRace(Race.MECHANICAL)),
            "battle_spend_corpse" => p => CorpseRules.TrySpend(p.Controller,1,p),
            "battle_nature_in_hand" => p => p[GameTag.TAG_SCRIPT_DATA_NUM_1]!=0,
            "death_no_neutral" => p => !p.Controller.DeckZone.Any(x => x.Card.Class == CardClass.NEUTRAL),
            _ => null
        };

        private static ISimpleTask PayloadOverride(Card card) => card.Id switch {
            "TLC_461" or "TIME_013" => new DecisionBattlecryTask(SuspendableTask.FromDefinitionKey(DiscoverPrefix+card.Id)),
            "BE_734" => new CustomTask((g,c,s,t,k)=>s[PendingCopies]++),
            "CATA_487" => new AddEnchantmentTask("CATA_487e",EntityType.SOURCE),
            "FIR_927" => new CustomTask((g,c,s,t,k)=>TemporaryRules.NextTurnMana(c)),
            "FIR_952" => new CustomTask((g,c,s,t,k)=>{foreach(var spell in c.HandZone.OfType<Spell>().Where(x=>x.Card[GameTag.SPELL_SCHOOL]==7))CostRules.AddModifier(spell,EffectOperator.SUB,1);}),
            "BE_873" => new SummonTask("BE_873t",3),
            "TLC_232" => new SummonTask("TLC_237t",3),
            "TLC_226" => new SummonCopyTask(EntityType.SOURCE,side:SummonSide.RIGHT),
            "BE_270" => new SummonTask("CS2_033",SummonSide.RIGHT),
            "JAIL_462" => new SetGameTagTask(GameTag.CHARGE,1,EntityType.SOURCE),
            "TIME_037" => new CustomTask((g,c,s,t,k)=>{foreach(var m in c.HandZone.OfType<Minion>().ToArray())Generic.AddEnchantmentBlock(g,Cards.FromId("TIME_037e"),(IPlayable)s,m);}),
            "TIME_213" => ComplexTask.Create(new AddEnchantmentTask("TID_002e",EntityType.SOURCE),new DrawTask()),
            "BE_994" => ComplexTask.Create(new AddEnchantmentTask("BE_994e",EntityType.SOURCE),new SetGameTagTask(GameTag.TAUNT,1,EntityType.SOURCE)),
            "TLC_606" => new ArmorTask(5),
            "JAIL_379" => ComplexTask.Repeat(ComplexTask.DamageRandomTargets(1,EntityType.OP_MINIONS,1),5),
            "BE_749" => new AddEnchantmentTask("BE_749e",EntityType.MINIONS),
            "JAIL_912" => new CustomTask((g,c,s,t,k)=>{var ctx=new EffectContext(g,c.Id,s.Id,stack:k);var chosen=ctx.PickRandomCard(EscapeFromVioletHoldPools.SixCostMinion(),recipeDbfId:card.AssetId);if(chosen!=null)ctx.Summon(chosen.Id,EffectContext.DeathrattlePosition(c,s));}),
            "CORE_LOE_039" or "CORE_RLK_066" => new DecisionBattlecryTask(SuspendableTask.FromDefinitionKey(DiscoverPrefix+card.Id)),
            "EDR_014" => new CustomTask((g,c,s,t,k)=>{
                if(s is not Minion m)return;var targets=new EffectContext(g,c.Id,s.Id,stack:k).SampleDistinct(c.Opponent.BoardZone.GetAll(),2);
                foreach(var enemy in targets){if(m.Zone!=c.BoardZone||m.ToBeDestroyed)break;if(enemy.Zone==c.Opponent.BoardZone&&!enemy.ToBeDestroyed)new AttackTask(EntityType.SOURCE,EntityType.TARGET).Process(g,c,s,enemy,k);}
            }),
            "CORE_BT_480" => new DrawTask(),
            "TIME_021" => new AddEnchantmentTask("BE_784e",EntityType.HERO),
            "TIME_062" => ComplexTask.Create(new SetGameTagTask(GameTag.TAUNT,1,EntityType.SOURCE),new SetGameTagTask(GameTag.DIVINE_SHIELD,1,EntityType.SOURCE)),
            "EDR_457" => new WeaponTask("EDR_457t"),
            "CORE_BAR_313" => new AddEnchantmentTask("BAR_313e",EntityType.SOURCE),
            "CORE_RLK_814" => new AddEnchantmentTask("RLK_814e",EntityType.SOURCE),
            "END_019" => new AddEnchantmentTask("END_019e",EntityType.SOURCE),
            "FIR_961" => ComplexTask.Create(new SetGameTagTask(GameTag.DIVINE_SHIELD,1,EntityType.SOURCE),new SetGameTagTask(GameTag.LIFESTEAL,1,EntityType.SOURCE)),
            "CATA_483" => new SummonCopyTask(EntityType.SOURCE,side:SummonSide.RIGHT),
            "FIR_956" => ComplexTask.Create(new AddEnchantmentTask("FIR_956e",EntityType.HERO),new ArmorTask(6)),
            "FIR_901" => FrostburnTwins(),
            "TIME_019" => new DamageTask(3,EntityType.ENEMIES),
            "DINO_404" => new ApplyEffectTask(EntityType.MINIONS_NOSOURCE,Effects.Rush),
            "TLC_429" => ComplexTask.Create(new SummonTask("TLC_429t",1,SummonSide.RIGHT),
                new SummonTask("TLC_429t",1,SummonSide.LEFT)),
            "TLC_903" => new AddEnchantmentTask("TLC_903e",EntityType.HERO),
            "DINO_138" => new CustomTask((g,c,s,t,k) => {
                var enemies=c.Opponent.BoardZone.Where(m=>!m.Untouchable&&!m.IsDead).ToArray();
                if(enemies.Length==0)return;
                foreach(var enemy in new[]{enemies.First(),enemies.Last()}.Distinct()) Generic.DamageCharFunc((IPlayable)s,enemy,6,false);
            }),
            "BE_996" => new CustomTask((g,c,s,t,k) => {
                if(s is not Minion m || m.Zone!=c.BoardZone || m.IsDead)return;
                Generic.AddEnchantmentBlock(g,Cards.FromId("BE_996e"),m,m);BonusEffects.GiveRandom(m,m,1);
            }),
            "JAIL_328" => new CustomTask((g,c,s,t,k) => {
                var chosen=new EffectContext(g,c.Id,s.Id,stack:k).PickRandomCard(OfflinePoolDeclarations.PaladinCard(),recipeDbfId:card.AssetId);
                if(chosen==null)return;var generated=Entity.FromCard(c,chosen,creator:s);generated.Cost-=2;Generic.AddHandPhase(c,generated);
            }),
            "BE_997" => new CustomTask((g,c,s,t,k) => {
                var chosen=new EffectContext(g,c.Id,s.Id,stack:k).PickRandomCard(BEHistoryExtPools.Spell(),recipeDbfId:132135);
                if(chosen==null)return;
                new EffectContext(g,c.Id,s.Id).AddToHand(chosen.Id);
                new EffectContext(g,c.Opponent.Id,s.Id).AddToHand(chosen.Id);
            }),
            _ => null
        };
    }
}
