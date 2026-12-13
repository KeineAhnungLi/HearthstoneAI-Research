using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class SleetStorm
    {
        internal const int DbfId = 123410;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.SetPlayRequirements(new Dictionary<PlayReq, int> { { PlayReq.REQ_TARGET_TO_PLAY, 0 } });
            card.Power = new Power { PowerTask = ComplexTask.Create(
                new DamageTask(2, EntityType.TARGET, true),
                new CustomTask((g, c, s, t, stack) => {
                    // Damage reactions can change spell power before the second
                    // hit. Deathrattles and Reborn wait until both hits finish.
                    g.AuraUpdate();
                    stack.Playables = c.Opponent.BoardZone.GetAll().Where(m => !m.IsDead).Cast<IPlayable>().ToArray();
                }),
                new RandomTask(1, EntityType.STACK), new DamageTask(1, EntityType.STACK, true)) };
        }
    }
}
