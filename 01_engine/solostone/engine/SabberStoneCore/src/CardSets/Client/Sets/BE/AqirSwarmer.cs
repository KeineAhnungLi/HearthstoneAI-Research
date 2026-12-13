using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class AqirSwarmer
    {
        internal const int DbfId = 130118;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (Balance3702.Enabled)
            {
                card.SetPrintedCost(4);
                card.SetPrintedStats(5, 4);
            }
            card.Power = new Power { DeathrattleTask = new CustomTask((g, c, s, t, stack) => Larvae.Generate(c, s, 2)) };
        }
    }
}
