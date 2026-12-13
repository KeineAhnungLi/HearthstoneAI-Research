using SabberStoneCore.Model;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class AlgetharInstructor
    {
        internal const int DbfId = 119632;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            // The printed flag is 1; the live minion owns both points, including after transform.
            card.SetPrintedSpellPower(2);
        }
    }
}
