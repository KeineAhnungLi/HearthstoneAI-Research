using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Hookfist3000
    {
        internal const int DbfId = 120574;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { Trigger = new Trigger(TriggerType.AFTER_ATTACK) {
                TriggerSource = TriggerSource.HERO,
                SingleTask = new CustomTask((g, c, s, t, stack) => {
                    // An earlier weapon reaction can remove Hookfist before its turn.
                    if (s is not Minion minion || minion.Zone != c.BoardZone
                        || minion.IsSilenced || minion.IsDormant || minion.IsDead)
                        return;
                    new ArmorTask(4).Process(g, c, s, t, stack);
                    new DrawTask().Process(g, c, s, t, stack);
                })
            } };
        }
    }
}
