using System;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class MerithraOfTheDream
    {
        internal const int DbfId = 122978;
        [StandardCard("CATA_140", DbfId)]
        internal static void Configure(Card card)
        {
            card.Implemented = true; card.ExcludeFromLegacyRandomPools = true; card.ConsumesHistory = true;
            card.HistoryDisplay(GameTag.TAG_SCRIPT_DATA_NUM_1, Remaining);
            card.PoweredUpWhen(Ready);
            card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                bool ready = Ready((IPlayable)s);
                var ctx = new EffectContext(g,c.Id,s.Id,stack:stack);
                int slots = c.HandZone.FreeSpace;
                for (int i=0;i<slots;i++)
                {
                    var chosen = ctx.PickRandomCard(B14H4CataclysmPools.Dragon(),recipeDbfId:DbfId);
                    if (chosen == null) continue;
                    var dragon = Generic.DrawCard(c,chosen);
                    if (ready && dragon is Playable held && held.Zone == c.HandZone)
                    {
                        var price = Enchantment.GetInstance(c, (IPlayable)s, held, Cards.FromId("GBL_001e"));
                        price[GameTag.CREATOR_DBID] = DbfId;
                        CostRules.AddModifier(held, EffectOperator.SET, 1, enchantmentId: price.Id);
                    }
                }
            }) };
        }
        private const int RequiredMana = 25;
        private const GameTag ObservedResidence = (GameTag)31296, ObservedSpentOffset = (GameTag)31297;

        internal static bool RestoreObserved(IPlayable source, int remaining)
        {
            var query = source.Game.HistoryFacts.Query;
            long residence = query.Residences(source.Id, Zone.HAND).LastOrDefault().EntrySequence;
            if (residence == 0 || remaining < 0 || remaining > RequiredMana) return false;
            source[ObservedResidence] = checked((int)residence);
            source[ObservedSpentOffset] = RequiredMana - remaining
                - query.ManaSpentWhileHolding(source.Id, source.Controller.Id);
            return true;
        }

        private static int Remaining(IPlayable source)
        {
            var query = source.Game.HistoryFacts.Query;
            int paid = query.ManaSpentWhileHolding(source.Id, source.Controller.Id);
            if (source[ObservedResidence] > 0
                && source[ObservedResidence] == query.Residences(source.Id, Zone.HAND).LastOrDefault().EntrySequence)
                paid += source[ObservedSpentOffset];
            return Math.Max(0, RequiredMana - paid);
        }

        private static bool Ready(IPlayable source) => Remaining(source) == 0;
    }
}
