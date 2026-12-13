using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.Model
{
    public sealed class ObservedRuleHistory
    {
        public int Version;
        public Dictionary<int,int> FriendlyCombatCounts=new Dictionary<int,int>();
        public Dictionary<int,int> FriendlyHeroCombatCounts=new Dictionary<int,int>();
        public Dictionary<int,ObservedLeylineState> LeylineUpgrades = new Dictionary<int,ObservedLeylineState>();
        public string[] Coverage=Array.Empty<string>();
        public Dictionary<int,int> LatestPaidPlays=new Dictionary<int,int>();
        public ObservedRuleFact[] Facts=Array.Empty<ObservedRuleFact>();
    }
    public sealed class ObservedLeylineState
    {
        public int Discount, ExtraTriggers, EffectIncrease;
    }
    public sealed class ObservedRuleFact
    {
        public string Kind="",CardId="";
        public int Event,Turn,Controller,Active,Entity,InitialOwner,Cost,Position,HandCount,Start,Zone,FromZone,Mana;
        public int Victim,VictimController,VictimType,SourceType,ArmorDamage,HealthDamage,OldHealth,NewHealth,Returned,Amount;
        public bool Entered,Countered,PlayerCast,Combat;
        public Dictionary<string,int> Tags=new Dictionary<string,int>();
    }
    public partial class Game
    {
        private static Card ObservedHistoryDefinition(ObservedRuleFact fact)
        {
            var card = Cards.All.FirstOrDefault(c => c.Id == fact.CardId);
            if (card == null && (fact.CardId is "BE_COIN4" or "CATA_COIN1"))
                card = Cards.FromId("GAME_005");
            if (card == null && fact.CardId == "SCH_713")
                card = Cards.FromId("CORE_SCH_713");
            card = ObservedGolemDefinition(card, fact.Tags.GetValueOrDefault("466"),
                fact.Tags.GetValueOrDefault("479"), fact.Tags.GetValueOrDefault("3085"));
            if (card == null)
                return null;
            int upper = fact.Tags.GetValueOrDefault("4572");
            int lower = fact.Tags.GetValueOrDefault("4573");
            if (upper <= 1 && lower <= 1)
                return card;
            var top = upper > 1 ? Cards.All.FirstOrDefault(c => c.AssetId == upper) : card;
            var bottom = lower > 1 ? Cards.All.FirstOrDefault(c => c.AssetId == lower) : card;
            return Loader.AssembleCatalog.Supports(card) && Loader.AssembleCatalog.Supports(top)
                && Loader.AssembleCatalog.Supports(bottom) && Actions.AssembleRules.Compatible(top, bottom)
                ? Card.CreateAssembledCard(card, top, bottom)
                : null;
        }

        // Translate evidence once into the engine's existing serializable ledger.
        // No simulated play, draw, damage or trigger runs while importing it.
        private HashSet<string> RestoreRuleHistory(ObservedRuleHistory input,IReadOnlyList<ObservedTurn> turns,
            IReadOnlyList<ObservedEntity> rows,ObservedRestoreResult report)
        {
            var coverage=new HashSet<string>(input?.Version==1?input.Coverage:Array.Empty<string>());
            HistoryFacts=new HistoryFacts();_facts=null;
            var h=HistoryFacts;var plays=new Dictionary<int,CardPlayedFact>();var casts=new Dictionary<int,SpellCastFact>();
            var observedSummons = new Dictionary<int, MinionSummonedFact>();
            var observedDeaths = new Dictionary<int, MinionDiedFact>();
            var events=new List<(int Event,ObservedRuleFact Fact,ObservedTurn Turn)>();
            foreach(var f in input?.Facts??Array.Empty<ObservedRuleFact>())events.Add((f.Event,f,null));
            foreach(var t in turns??Array.Empty<ObservedTurn>())events.Add((t.Event,null,t));
            var previousOwnTurns = (turns ?? Array.Empty<ObservedTurn>())
                .Where(t => t.Turn < Turn).GroupBy(t => t.Controller)
                .ToDictionary(group => group.Key, group => group.Max(t => t.Turn));
            foreach(var item in events.OrderBy(x=>x.Event)) {
                if(item.Turn is ObservedTurn t) {
                    h.Append(new TurnStartedFact(h.Sequence,t.Turn,t.Controller,t.TurnsTaken,t.Health,t.MaxHealth,t.Armor,
                        t.Hand,t.Deck,t.Board,t.OpposingHealth,t.OpposingArmor,t.BaseMana,t.OpposingBaseMana));continue;
                }
                var f=item.Fact;
                if(f.Controller is not (2 or 3))continue;
                // Scalar facts, including a passive hero power's damage, carry their own evidence.
                var card = f.Kind is "summon" or "death" or "reborn" or "play" or "cast"
                    ? ObservedHistoryDefinition(f)
                    : null;
                bool original=f.InitialOwner+1==f.Controller;
                switch(f.Kind) {
                    case "ritual_complete":
                        Actions.ObjectiveRules.ObserveCompletedRitual(f.Controller==2?Player1:Player2);break;
                    case "discover_flag":
                        if(f.Turn==Turn)Actions.DiscoveryStateRules.Mark(f.Controller==2?Player1:Player2);break;
                    case "damage":
                        h.Append(new DamageResolvedHistoryFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,(CardType)f.SourceType,0,0,0,
                            f.Combat?HistoryDamageCause.Combat:f.SourceType==10?HistoryDamageCause.HeroPower:
                            f.CardId=="JAIL_319" && f.VictimType==3 && f.Controller==f.VictimController
                                && f.ArmorDamage+f.HealthDamage==5
                                ?HistoryDamageCause.DiscoverRefresh:HistoryDamageCause.SpellOrEffect,
                            f.Victim,f.VictimController,(CardType)f.VictimType,f.ArmorDamage,f.HealthDamage,f.OldHealth));break;
                    case "armor_gain":
                        if (f.Amount > 0 && f.Entity > 3)
                            h.Append(new ArmorGainedFact(h.Sequence, f.Turn, f.Controller, f.Active, f.Entity, f.Amount));
                        else if (f.Turn == Turn)
                            coverage.Remove($"armor_this_turn:{f.Controller}");
                        break;
                    case "heal":
                        h.Append(new HeroHealthChangedFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,f.OldHealth,f.NewHealth,HistoryHealthChangeReason.Heal));break;
                    case "summon":
                        if(card==null){coverage.Remove("summons");break;}
                        var summon = new MinionSummonedFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,h.Definition(card),card,original,h.NextIncarnation++,0);
                        h.Append(summon);
                        observedSummons[f.Entity] = summon;
                        break;
                    case "death":
                        if(card==null){coverage.Remove("deaths");break;}
                        var died = new MinionDiedFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,h.Definition(card),card,original,h.NextIncarnation++,0,0,
                            card.Name=="Treant",f.Cost,0,0,HistoryDeathCause.None,0,0,0);
                        h.Append(died);
                        observedDeaths[f.Entity] = died;
                        break;
                    case "reborn":
                        if (card == null || !observedDeaths.TryGetValue(f.Entity, out var previousDeath)
                            || !observedSummons.TryGetValue(f.Returned, out var returned)
                            || previousDeath.ControllerId != f.Controller || returned.ControllerId != f.Controller
                            || previousDeath.Turn != f.Turn || returned.Turn != f.Turn)
                        {
                            coverage.Remove("reborns");
                            break;
                        }
                        h.Append(new MinionRebornFact(h.Sequence, f.Turn, f.Controller, f.Active, f.Entity,
                            previousDeath.Definition, previousDeath.Definition.ReadDefinition(), previousDeath.StartedInDeck,
                            previousDeath.Incarnation, returned.EntityId, returned.Incarnation));
                        break;
                    case "play":
                        if (f.CardId=="CATA_557" && (f.Zone!=(int)Enums.Zone.HAND || card==null
                                || !input.Facts.Any(end=>end.Kind=="play_end"&&end.Start==f.Event))) {
                            if (f.Zone==0 || f.Zone==(int)Enums.Zone.HAND || card==null)
                                coverage.Remove($"plays_cata_557:{f.Controller}");
                            break;
                        }
                        if (card == null) {
                            coverage.Remove("plays");
                            if (previousOwnTurns.TryGetValue(f.Controller, out int previous) && previous == f.Turn)
                                coverage.Remove($"previous_own_turn_plays:{f.Controller}");
                            report.Restored.Add($"history_definition_unavailable:play:{f.CardId}");
                            break;
                        }
                        long payment=h.Sequence;
                        h.Append(new ManaSpentFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,f.Mana,0,HistoryPaymentKind.Play,payment));
                        var play=new CardPlayedFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,h.Definition(card),card,original,
                            payment,f.Cost,f.Position,f.HandCount);
                        h.Append(play);plays[f.Event]=play;break;
                    case "hero_power_payment":
                        if (f.Turn==Turn && f.Controller==f.Active && f.Entity>3
                            && f.Mana>=0 && f.Start<f.Event && f.Tags.GetValueOrDefault("202")==10)
                            h.Append(new ManaSpentFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,
                                f.Mana,0,HistoryPaymentKind.HeroPower,0));
                        else if (f.Turn==Turn)
                            coverage.Remove("hero_power_this_turn:"+f.Controller);
                        break;
                    case "play_end":
                        if(plays.TryGetValue(f.Start,out var p))h.Append(new CardPlayCompletedFact(h.Sequence,f.Turn,p.ControllerId,f.Active,p.PlayId));break;
                    case "cast":
                        if(card==null){
                            coverage.Remove("casts");
                            if(f.Turn==Turn)coverage.Remove("casts_this_turn:"+f.Controller);
                            report.Restored.Add($"history_definition_unavailable:cast:{f.CardId}");break;
                        }
                        var cast=new SpellCastFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,h.Definition(card),card,original,
                            h.NextCast++,f.PlayerCast?HistoryCastKind.Player:HistoryCastKind.Effect,HistoryCastOutcome.Started);
                        h.Append(cast);casts[f.Event]=cast;break;
                    case "cast_end":
                        if(casts.TryGetValue(f.Start,out var c))h.Append(new SpellCastFact(h.Sequence,f.Turn,c.ControllerId,f.Active,c.EntityId,
                            c.Definition,c.Definition.ReadDefinition(),c.StartedInDeck,c.CastId,c.CasterKind,
                            f.Countered?HistoryCastOutcome.Countered:HistoryCastOutcome.Completed));break;
                    case "residence":
                        if(f.Zone>0)h.Append(new ResidenceChangedFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,(Zone)f.Zone,f.Entered));break;
                    case "hand":
                        h.Append(new HandEnteredFact(h.Sequence,f.Turn,f.Controller,f.Active,f.Entity,
                            f.FromZone==2?HistoryHandEntryKind.Draw:HistoryHandEntryKind.Other,from:(Zone)f.FromZone));break;
                }
            }
            h.CurrentTurn=Turn;
            if (input?.Version==1 && input.FriendlyCombatCounts?.Count==2
                && input.FriendlyCombatCounts.TryGetValue(1,out int firstAttacks)
                && input.FriendlyCombatCounts.TryGetValue(2,out int secondAttacks)
                && firstAttacks>=0 && secondAttacks>=0) {
                Player1[CardSets.Client.Sets.MuradinsLastStand.ObservedCombatCount]=firstAttacks;
                Player2[CardSets.Client.Sets.MuradinsLastStand.ObservedCombatCount]=secondAttacks;
                coverage.Add("friendly_combat_count");
                if (input.FriendlyHeroCombatCounts?.Count==2
                    && input.FriendlyHeroCombatCounts.TryGetValue(1,out int firstHeroAttacks)
                    && input.FriendlyHeroCombatCounts.TryGetValue(2,out int secondHeroAttacks)
                    && firstHeroAttacks>=0 && firstHeroAttacks<=firstAttacks
                    && secondHeroAttacks>=0 && secondHeroAttacks<=secondAttacks) {
                    Player1[CardSets.Client.Sets.InfestTheScullery.ObservedHeroCombatCount]=firstHeroAttacks;
                    Player2[CardSets.Client.Sets.InfestTheScullery.ObservedHeroCombatCount]=secondHeroAttacks;
                    coverage.Add("friendly_hero_combat_count");
                }
            }
            foreach(var c in new[]{Player1,Player2}) {
                int previousTurn=Turn-(c==CurrentPlayer?2:1);
                var observedPlays=plays.Values.Where(p=>p.ControllerId==c.Id).OrderBy(p=>p.Sequence).ToArray();
                c.RestorePlayedTurnWindows(observedPlays.Where(p=>p.Turn==previousTurn)
                    .Select(p=>p.Definition.ReadDefinition()).ToArray(),observedPlays.Where(p=>p.Turn==Turn)
                    .Select(p=>p.Definition.ReadDefinition()));
            }
            foreach(var c in new[]{Player1,Player2})foreach(var held in c.HandZone.Concat(c.DeckZone)) {
                var residence=h.Query.Residences(held.Id,held.Zone.Type).LastOrDefault();
                if(residence.EntrySequence==0||residence.ExitSequence.HasValue) {
                    if(coverage.Contains("residences"))report.Limitations.Add($"residence_boundary_missing:{held.Id}");
                    h.Append(new ResidenceChangedFact(h.Sequence,Turn,c.Id,CurrentPlayer.Id,held.Id,held.Zone.Type,true));
                }
            }
            h.RestoreObservedInitial(rows.Where(r=>r.RuleDeckOwner>0&&IdEntityDic.ContainsKey(r.Id))
                .Select(r=>new KeyValuePair<int,int>(r.Id,r.RuleDeckOwner==1?2:3)));
            // Death bookkeeping needs a live incarnation even when no past summon is known.
            foreach(var m in Player1.BoardZone.Concat(Player2.BoardZone)) {
                var play=h.Query.Plays().LastOrDefault(f=>f.EntityId==m.Id);
                h.SetBoard(m.Id,new HistoryBoardIdentity(h.NextIncarnation++,play?.PlayId??0,play?.Turn??0));
            }
            foreach(var p in IdEntityDic.Values)if(p.Card!=null)h.Enroll(p.Card);
            // A local suffix can establish the current Gronn Giant quote, never global play history.
            coverage.RemoveWhere(x => x.StartsWith("latest_paid_play:",StringComparison.Ordinal));
            if (ReplayDrivesAutonomousTurns && input?.Version==1 && input.LatestPaidPlays!=null)
                foreach (var pair in input.LatestPaidPlays) {
                    if (pair.Key is not (2 or 3)) continue;
                    var last = input.Facts.LastOrDefault(f => f.Kind=="play" && (f.Controller==pair.Key || f.Controller<2));
                    if (last?.Event==pair.Value && last.Controller==pair.Key && last.Cost>0 && last.Cost==last.Mana
                        && last.Active==pair.Key && plays.ContainsKey(last.Event)
                        && input.Facts.Any(f => f.Kind=="play_end" && f.Start==last.Event && !f.Countered))
                        coverage.Add($"latest_paid_play:{pair.Key}");
                }
            report.Restored.Add($"rule_history:records={h.Count}:coverage={string.Join(",",coverage.OrderBy(x=>x))}");
            return coverage;
        }
        private static bool ObservedHistoryReady(IPlayable p,HashSet<string> coverage,bool turns,int initialVerifiedPlayer,
            ObservedEntity observed,HashSet<int> observedYshaarj)
        {
            switch(p.Card.Id) {
                // These read current board state, or only events generated after their next play.
                case "EDR_810t":case "JAIL_800":case "JAIL_444":case "BE_EVENT_103":
                case "CORE_CATA_007":case "EDR_950":case "BE_094":case "TLC_EVENT_400":
                case "DINO_137":case "CATA_581":case "BE_086":return true;
                case "EDR_421":
                    // On board Omen restores its payload in ObservedRestore. In hand the
                    // native printed counter of one certifies that no attack bonus is owed.
                    return p.Zone==p.Controller.HandZone && !observed.Hidden && observed.CardId==p.Card.Id
                        && observed.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1,out int heldOmenDamage)
                        && heldOmenDamage==1
                        && !Actions.PayloadRules.Entries(p,CardSets.Client.Sets.Omen.DbfId).Any();
                case "TIME_048":
                    // Match the battlecry and HistoryDisplay query, counting actual
                    // owner turn starts (including extra turns), never global turn/2.
                    return turns && !observed.Hidden && observed.CardId==p.Card.Id
                        && (p.Zone==p.Controller.HandZone || p.Zone==p.Controller.BoardZone)
                        && observed.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1,out int observedRagerTurns)
                        && observedRagerTurns>0 && observedRagerTurns==p.Game.HistoryFacts.Query.TurnsTaken(p.Controller.Id);
                case "TIME_714":return p.Zone==p.Controller.BoardZone||turns&&coverage.Contains("plays");
                case "CATA_493":
                    // A recorded fresh summon with its untouched printed body proves zero realized discard scaling.
                    return p.Game.ReplayDrivesAutonomousTurns&&p.Zone==p.Controller.BoardZone
                        &&observed.BoardEntryTurn==p.Game.Turn&&observed.Tag(GameTag.SILENCED)==0
                        &&observed.Tag(GameTag.ATK)==p.Card.ATK&&observed.Tag(GameTag.HEALTH)==p.Card.Health
                        &&!p.Game.HistoryFacts.Query.Discards().Any(f=>f.ControllerId==p.Controller.Id);
                case "EDR_844":return coverage.Contains("plays")||coverage.Contains("plays_this_turn:"+p.Controller.Id)
                    ||p.Game.HistoryFacts.Query.Plays().Any(f=>f.ControllerId==p.Controller.Id&&f.Turn==p.Game.Turn
                        &&f.Definition.ReadDefinition().IsRace(Race.DRAGON));
                case "BE_784":return p.Zone==p.Controller.BoardZone||observedYshaarj.Contains(p.Id);
                case "BE_055t":return Actions.PayloadRules.WeaponSpellDbfId(p)>0;
                case "FIR_908":return p.Zone==p.Controller.BoardZone
                    || coverage.Contains("hero_power_this_turn:"+p.Controller.Id)
                    || p.Game.HistoryFacts.Query.Payments(p.Game.HistoryFacts.Query.ThisTurn)
                        .Any(f=>f.ControllerId==p.Controller.Id&&f.ActionKind==HistoryPaymentKind.HeroPower);
                case "BE_227":return p.Zone==p.Controller.HandZone||p.Controller!=p.Game.CurrentPlayer
                    ||coverage.Contains("casts_this_turn:"+p.Controller.Id);
                case "JAIL_470":
                    return coverage.Contains("plays") && coverage.Contains("residences")
                        // Replay receipts from direct board generation or transformation.
                        // The visible effective counter must agree with zero qualifying plays.
                        || p.Game.ReplayDrivesAutonomousTurns && p.Zone == p.Controller.BoardZone
                        && !observed.Hidden && observed.VerificationEnteredPlayEvent >= 0
                        && observed.Tag(GameTag.CREATOR) > 0
                        && observed.Tag((GameTag)1284) is 122963 or 129892 or 127716
                        && observed.Tag(GameTag.TAG_SCRIPT_DATA_NUM_1) == 1
                        && p.Game.HistoryFacts.Query.TwoManaPlaysWhileInHandOrDeck(p.Id, p.Controller.Id) == 0;
                case "CATA_131":case "CATA_140":return p.Zone?.Type==Enums.Zone.PLAY
                    ||coverage.Contains("plays")&&coverage.Contains("residences");
                case "BE_287":return p.Zone?.Type==Enums.Zone.PLAY||coverage.Contains("plays");
                case "ETC_409":return p.Zone==p.Controller.BoardZone||coverage.Contains("plays")
                    ||p.Game.ReplayDrivesAutonomousTurns && observed.Tags.ContainsKey(GameTag.TAG_SCRIPT_DATA_NUM_1);
                case "CATA_529":return p.Zone?.Type==Enums.Zone.PLAY||coverage.Contains("casts");
                case "TLC_819":return p.Zone==p.Controller.BoardZone||coverage.Contains("casts")
                    ||coverage.Contains("casts_this_turn:"+p.Controller.Id);
                // These powers count or sample the owner's completed player casts this turn.
                case "JAIL_735":case "TLC_430":return coverage.Contains("casts")
                    ||coverage.Contains("casts_this_turn:"+p.Controller.Id);
                case "CATA_190h":
                    // The battlecry reads only the controller's Herald tier.
                    return p is Hero&&p.Zone?.Type==Enums.Zone.PLAY
                        || coverage.Contains("herald_progress:"+p.Controller.Id)
                        || observed.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1,out var heraldChoices)
                        && heraldChoices==(1<<Actions.HeraldRules.Tier(p.Controller));
                case "JAIL_800hp1":return turns;
                case "CATA_616":
                    return coverage.Contains("plays") || coverage.Contains($"latest_paid_play:{p.Controller.Id}");
                case "CATA_584":
                    return p.Controller != p.Game.CurrentPlayer
                        || coverage.Contains("plays") || coverage.Contains("plays_this_turn:" + p.Controller.Id)
                        || CardSets.Client.Sets.EruptingVolcano.HasFirePlay(p.Controller);
                case "JAIL_800hp2":case "EDR_540":
                case "TIME_103":case "TIME_609":case "TIME_609t1":
                    return coverage.Contains("plays");
                case "JAIL_321":case "ETC_532":return coverage.Contains("casts");
                case "TIME_614":return p.Zone==p.Controller.BoardZone
                    ||coverage.Contains("damage")&&coverage.Contains("healing");
                case "EDR_526":return p.Zone==p.Controller.BoardZone||coverage.Contains("plays");
                case "MEND_046t":return p.Zone?.Type==Enums.Zone.PLAY||Actions.PayloadRules.FirstReference(p)>0;
                case "MEND_500":case "MEND_502":case "MEND_504":
                    return coverage.Contains($"leyline_state:{p.Controller.Id}")
                        && (!observed.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1, out int magnitude)
                            || magnitude == Actions.LeylineRules.Magnitude(p))
                        && (!observed.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_2, out int repeats)
                            || repeats == Actions.LeylineRules.Times(p));
                case "TIME_609t2":return p.Zone?.Type==Enums.Zone.PLAY||coverage.Contains("plays");
                case "TIME_005":case "TIME_005t7":
                    // Progress and adaptive cost both query committed Rafaam plays.
                    return p.Zone==p.Controller.BoardZone||coverage.Contains("plays");
                case "BE_012":return p.Zone?.Type==Enums.Zone.PLAY||coverage.Contains("casts")&&coverage.Contains("residences");
                case "CATA_132":return p.Zone?.Type==Enums.Zone.PLAY||coverage.Contains("plays")&&coverage.Contains("residences");
                case "CORE_RLK_116":return p.Zone?.Type==Enums.Zone.PLAY||coverage.Contains("deaths");
                case "JAIL_732":return coverage.Contains("casts");
                case "FIR_911":return turns&&coverage.Contains("residences");
                case "FIR_914":case "FIR_916":
                    return turns && coverage.Contains("residences")
                        && (!observed.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1, out int smolderingTier)
                            || smolderingTier == CardSets.Client.Sets.SmolderingStrength.Magnitude(p));
                case "TLC_364":return p.Controller.PlayerId==initialVerifiedPlayer
                    ||coverage.Contains("initial_membership:"+p.Controller.Id);
                case "TLC_365":case "TLC_462":return coverage.Contains("discoveries:"+p.Controller.Id);
                case "END_019":return p.Zone==p.Controller.BoardZone
                    || coverage.Contains("hero_damage_this_turn:"+p.Controller.Id)
                    || p.Game.HistoryFacts.Query.HeroTookDamage(p.Controller.Id,p.Game.HistoryFacts.Query.ThisTurn);
                case "CATA_557":return coverage.Contains("plays_cata_557:"+p.Controller.Id)
                    || p.Game.HistoryFacts.Query.Plays().Any(f=>f.ControllerId==p.Controller.Id
                        &&f.DefinitionKnown&&f.DbfId==CardSets.Client.Sets.SylvanassTriumph.DbfId);
                case "TSC_948":return coverage.Contains("plays")&&coverage.Contains("residences");
                case "TIME_047":case "CATA_452":case "CATA_483":case "JAIL_421":return coverage.Contains("damage");
                case "AV_135":return turns&&coverage.Contains("damage");
                case "CORE_ETC_523":return coverage.Contains("healing");
                case "CORE_CATA_002":case "TLC_106":case "EDR_430":case "EDR_238":
                case "EDR_465":case "TIME_616":return coverage.Contains("deaths");
                case "END_009":return coverage.Contains("deaths")
                    && observed.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1, out int treantDeaths)
                    && treantDeaths == CardSets.Client.Sets.SplinteredReality.TreantDeaths(p);
                case "EDR_941":return coverage.Contains("deaths")
                    && (!observed.Tags.TryGetValue(GameTag.TAG_SCRIPT_DATA_NUM_1, out int observedStarsurgeDamage)
                        || observedStarsurgeDamage == 1 + p.Game.HistoryFacts.Query.FriendlyDeathCount(p.Controller.Id));
                case "CAP_806":return p.Zone==p.Controller.BoardZone||coverage.Contains("reborns");
                case "TLC_818":case "JAIL_940":return coverage.Contains("deaths");
                case "CATA_568":return coverage.Contains("friendly_combat_count");
                case "JAIL_200":return coverage.Contains("friendly_hero_combat_count")
                    ||coverage.Contains($"friendly_hero_combat_count:{p.Controller.Id}");
                case "BE_997":return true; // Each trigger reads the hand-entry source of its new event.
                case "BE_565":return p.Zone==p.Controller.BoardZone||coverage.Contains("deaths");
                case "MEND_041":return coverage.Contains($"previous_own_turn_plays:{p.Controller.Id}");
                case "BE_559":return coverage.Contains($"armor_this_turn:{p.Controller.Id}");
                case "MEND_043":case "CORE_TRL_345":return turns&&coverage.Contains("plays");
                case "CATA_785":return coverage.Contains("residences")
                    &&coverage.Contains("herald_progress:"+p.Controller.Id);
                case "TLC_520":
                    // The shuffle discount applies only in the hand. No prior
                    // shuffle count is needed for the printed board price.
                    return p.Zone == p.Controller.BoardZone && !observed.Hidden
                        && observed.Tag(GameTag.COST,-1) == p.Card.Cost;
                case "TLC_515":return true; // The first choice reads the current deck, and the watcher carries its own state.
                case "TLC_464":return coverage.Contains("plays");
                case "TIME_619":return p.Zone==p.Controller.BoardZone||coverage.Contains("deaths")
                    && (p.Game.HistoryFacts.Query.Deaths().Any(f=>f.ControllerId==p.Controller.Id
                            &&f.DefinitionKnown&&f.Definition.ReadDefinition().Id=="TIME_619t")
                        ||p.Controller.DeckZone.Any(card=>card.Card.Id=="TIME_619t"));
                case "BE_017":return coverage.Contains("deaths")&&coverage.Contains("summons");
                default:return false;
            }
        }
    }
}
