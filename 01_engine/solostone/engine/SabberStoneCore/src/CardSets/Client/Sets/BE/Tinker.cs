using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Tinker
    {
        internal const int DbfId = 129821;
        [StandardCard("BE_553", DbfId)]
        internal static void Configure(Card card)
        {
            if (Balance3702.Enabled) card.SetPrintedCost(1);
            AssembleRules.Configure(card);
        }

        [OfflinePool("BE_553", DbfId)]
        internal static PoolRequirement[] DeclarePools() => new[] {
            new PoolRequirement("assemble-catalog", AssembleRules.Pool, new[] { "HUNTER" }, destination: PoolDestination.Other)
        };
    }
}
