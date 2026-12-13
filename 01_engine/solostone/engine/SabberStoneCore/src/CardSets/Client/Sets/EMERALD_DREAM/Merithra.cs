using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Merithra
    {
        internal const int DbfId = 114284;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.ConsumesHistory = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                if (c.BoardZone.IsFull) return;
                var pool = g.HistoryFacts.Query.Deaths()
                    .Where(f => f.ControllerId == c.Id && f.Definition.ReadDefinition().Cost >= 8)
                    .GroupBy(f => f.DbfId).Select(group => group.First().Definition.Materialize()).ToArray();
                if (pool.Length == 0) return;
                var order = pool.OrderBy(definition => g.Random.Next()).ToArray();
                if (pool.Length > 1) g.OnRandomHappened(true);
                for (int i = 0; i < order.Length && !c.BoardZone.IsFull; i++)
                {
                    int position=s is Minion source && source.Zone==c.BoardZone
                        ? source.ZonePosition+(i%2==0?1:0) : c.BoardZone.SlotCount;
                    Generic.SummonBlock(g,(Minion)Entity.FromCard(c,order[i]),position,(IPlayable)s);
                }
            }) };
        }
    }
}
