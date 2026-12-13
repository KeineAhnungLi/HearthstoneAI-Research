using System.Linq;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class RavenousFelhunter
    {
        internal const int DbfId = 114497;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { DeathrattleTask = new CustomTask((g, c, s, t, stack) => {
                if (c.BoardZone.IsFull) return;
                // Use recorded death facts. A restored graveyard entity's current
                // flags do not reconstruct the death that placed it there.
                var pool = g.HistoryFacts.Query.Deaths().Where(death => death.ControllerId == c.Id)
                    .Select(death => death.Definition.Materialize())
                    .Where(card => card.Deathrattle && card.Cost <= 4).ToArray();
                if (pool.Length == 0) return;
                int? observed = g.AnalysisPoolPick?.Invoke(s, DbfId, pool);
                var selected = pool[observed ?? (pool.Length == 1 ? 0 : g.Random.Next(pool.Length))];
                if (pool.Length > 1) g.OnRandomHappened(true);
                int position = EffectContext.DeathrattlePosition(c, s);
                var raised = (Minion)Entity.FromCard(c, selected);
                Actions.Generic.SummonBlock(g, raised, position, s);
                if (raised.Zone == c.BoardZone)
                    new SummonCopyTask(EntityType.TARGET, side: SummonSide.NUMBER)
                        .Process(g, c, s, raised, new TaskStack { Number = position + 2 });
            }) };
        }
    }
}
