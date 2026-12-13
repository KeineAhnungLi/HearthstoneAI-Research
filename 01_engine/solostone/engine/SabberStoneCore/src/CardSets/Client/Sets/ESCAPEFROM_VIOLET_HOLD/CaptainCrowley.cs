using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class CaptainCrowley
    {
        internal const int DbfId = 127019;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                if(s is Minion source&&source.Zone==c.BoardZone) {
                    ctx.Summon("CAP_107t",source.ZonePosition+1);
                    ctx.Summon("CAP_107t",source.ZonePosition);
                } else {
                    ctx.Summon("CAP_107t");
                    ctx.Summon("CAP_107t");
                }
            }) };
        }
    }
}
