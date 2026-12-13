using SabberStoneCore.Model;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class GraftedKnight
    {
        internal const int DbfId = 130315;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (Balance3702.Enabled)
            {
                card.SetPrintedStats(3, 4);
                card.Tags[GameTag.COST_BLOOD] = 3;
            }
        }
    }
}
