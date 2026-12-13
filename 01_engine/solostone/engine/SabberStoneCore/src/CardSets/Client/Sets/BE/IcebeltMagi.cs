using SabberStoneCore.Actions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class IcebeltMagi
    {
        internal const int DbfId = 129889;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                int summoned = 0;
                for (int i = 0; i < 2; i++)
                {
                    // Native resolves each Water Elemental between its draw and
                    // the next draw. Burned cards do not produce a summon.
                    bool hasHandSpace = !c.HandZone.IsFull;
                    var drawn = Generic.Draw(c);
                    if (!hasHandSpace || drawn == null || drawn is Minion || c.BoardZone.IsFull) continue;
                    // The first Elemental enters to the right of the Magi; the second enters to its left.
                    int position = s is Minion source && source.Zone == c.BoardZone
                        ? source.ZonePosition + (summoned == 0 ? 1 : 0) : c.BoardZone.SlotCount;
                    ctx.Summon("CS2_033", position);
                    summoned++;
                }
            }) };
        }

    }
}
