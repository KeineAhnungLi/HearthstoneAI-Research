using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class CoreBallOfSpiders
    {
        internal const int DbfId = 111364;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            // The 37.0.2 native summon uses the original printing's entity identity.
            card.Power = new Power { PowerTask = new SummonTask(Balance3702.Enabled ? "FP1_011" : "CORE_FP1_011", 3) };
        }
    }
}
