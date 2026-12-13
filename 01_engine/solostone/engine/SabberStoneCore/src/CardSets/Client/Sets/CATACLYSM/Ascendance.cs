using System;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;
using SabberStoneCore.CardSets.Client;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Ascendance
    {
        internal const int DbfId = 122963;
        internal const PayloadPolicy ReturnPayload = PayloadPolicy.Copy | PayloadPolicy.Silence | PayloadPolicy.ShowAll;
        private static OfflinePoolFilter Filter() => OfflinePoolFilter.Random(type: CardType.MINION);
        internal static PoolRequirement[] DeclarePools() => new[] { new PoolRequirement("evolve-minion", Filter(), new[] { "SHAMAN" },
            PoolCostBinding.StackNumber, 2, allowThinExactCost: true, destination: PoolDestination.Transform) };
        [StandardCard("CATA_567", DbfId)]
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var work = new TaskStack();
                int ceiling=OfflineCardPools.RandomCandidates(g,Filter(),c.HeroClass,s.Card.AssetId,PoolDestination.Transform)
                    .Select(candidate=>candidate.Cost).DefaultIfEmpty(0).Max();
                // Native Ascendance stops at the 10-mana tier in the replayed Standard ruleset.
                if (Balance3702.Enabled) ceiling = Math.Min(10, ceiling);
                foreach (var minion in c.BoardZone.GetAll().Where(m => !m.IsDormant).OrderBy(m=>m.OrderOfPlay).ToArray())
                {
                    if (minion.Zone != c.BoardZone || minion.IsDead || minion.IsDormant) continue;
                    var original = minion.Card;
                    var factor = minion[HeraldRules.RealizedFactor];
                    // Native Ascendance uses the definition's cost, including the realized Herald tier.
                    // Discounts carried onto the board (such as Wanted Poster) are ignored.
                    int cost = Balance3702.Enabled ? original.Cost : minion.Cost;
                    if (Balance3702.Enabled && HeraldRules.IsSoldier(original))
                        cost = factor > 0 ? original.Cost * factor : minion.Cost;
                    int appendageFactor = 0;
                    if (Balance3702.Enabled && ColossalRules.HasScriptedAppendageCost(original))
                    {
                        int magnitude = minion[GameTag.TAG_SCRIPT_DATA_NUM_1];
                        cost = magnitude > 0 ? magnitude : minion.Cost;
                        appendageFactor = ColossalRules.ScriptedAppendageFactor(original, magnitude);
                    }
                    work.Number = cost>=ceiling ? ceiling : cost+1;
                    // D2: offline-empty exact tiers do nothing, never substitute a nearby tier.
                    var chosen = new EffectContext(g, c.Id, s.Id, stack: work)
                        .PickRandomCard(Filter(), PoolCostBinding.StackNumber, DbfId,
                            Balance3702.Enabled ? ObservedStandardCandidates(work.Number) : null);
                    if (chosen == null) continue;
                    var result = Generic.ChangeEntityBlock(c, minion, chosen, true);
                    // "Summon {0}" (builder 19) names an entity: a stored copy of the original, made first so the attachment's first
                    // snapshots carry its id. The original stood face up on the board, so both players may read its name while the
                    // Ascended minion is on the board (SharedWith, ShowAll).
                    var stored = PayloadRules.PrepareCard(c, original);
                    if (HeraldRules.IsSoldier(original)) stored[HeraldRules.RealizedFactor] = factor;
                    if (appendageFactor > 0) stored[ColossalRules.RealizedFactor] = appendageFactor;
                    Generic.AddEnchantmentBlock(g, Cards.FromId("CATA_567e"), (IPlayable)s, result, original.AssetId, entityId: stored.Id);
                    var ascended = result.AppliedEnchantments.Last(e => e.Card.Id == "CATA_567e");
                    ascended.CapturedCard = original;
                    PayloadRules.Bind(ascended, 1, stored, ReturnPayload);
                }
            }) };
        }
        // Native cast receipts 27019047:5967 and 3456e973:5341 confirm these
        // Standard definitions in the exact tier, although the older proof catalog omitted them.
        private static Card[] ObservedStandardCandidates(int cost) => cost switch
        {
            3 => new[] { Cards.FromId("JAIL_860") },
            7 => new[] { Cards.FromId("CS3_035") },
            8 => new[] { Cards.FromId("JAIL_384") },
            _ => null
        };

        [StandardCard("CATA_567e", 122965)]
        internal static void ConfigureReturn(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { DeathrattleTask = ComplexTask.Create(GetCapturedCardTask.Task,
                new CustomTask((g, c, s, t, stack) => {
                    var returned = stack.Playables[0];
                    if (PayloadRules.Entries(t, 1).FirstOrDefault() is not IPlayable original) return;
                    if (HeraldRules.IsSoldier(returned.Card))
                    {
                        int factor = original[HeraldRules.RealizedFactor];
                        if (factor is 1 or 2 or 4) HeraldRules.ConfigureSummon(returned, factor == 4 ? 2 : factor - 1);
                    }
                    if (Balance3702.Enabled && returned is Minion appendage && ColossalRules.HasScriptedAppendageCost(appendage.Card))
                    {
                        int factor = original[ColossalRules.RealizedFactor];
                        if (factor is 1 or 2 or 4) ColossalRules.ConfigureAppendage(appendage, factor == 4 ? 2 : factor - 1);
                    }
                }),
                new SummonTask(SummonSide.DEATHRATTLE, useReplacementSlot: true)) };
        }
    }
}
