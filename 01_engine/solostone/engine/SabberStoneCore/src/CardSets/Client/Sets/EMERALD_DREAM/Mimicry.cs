using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Mimicry
    {
        internal const int DbfId = 114508;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            // Rule: copy each actual draw result, including burns (official 32.0 notes); fatigue supplies no card.
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                // Copy as each card is drawn, before a burn can reset its modifiers.
                void CopyDrawn(SabberStoneCore.Model.Entities.IPlayable drawn) => Generic.Copy(c, s, drawn, Zone.HAND, preserveDrawnState: true);
                Generic.DrawWithPreArrival(c.Opponent, CopyDrawn);
                Generic.DrawWithPreArrival(c.Opponent, CopyDrawn);
            }) };
        }
    }
}
