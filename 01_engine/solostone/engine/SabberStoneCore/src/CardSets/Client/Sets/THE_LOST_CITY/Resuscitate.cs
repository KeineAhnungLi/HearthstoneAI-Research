using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Resuscitate
    {
        internal const int DbfId = 117557;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.ConsumesHistory = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                // Use actual deaths, including those restored from native history.
                // Each death is a separate ticket, even for identical definitions.
                var dead = g.HistoryFacts.Query.Deaths().Where(f => f.ControllerId == c.Id && f.DefinitionKnown)
                    .Select(f => f.Definition.ReadDefinition()).ToArray();
                var resurrected = new List<Minion>();
                for (int cost = 1; cost <= 3 && !c.BoardZone.IsFull; cost++)
                {
                    var pool = dead.Where(card => card.Cost == cost).ToArray();
                    if (pool.Length == 0) continue;
                    if (pool.Length > 1) g.OnRandomHappened(true);
                    int picked = pool.Length == 1 ? 0 : g.Random.Next(pool.Length);
                    int? recorded = g.AnalysisPoolPick?.Invoke(s, DbfId, pool);
                    var cardToRaise = pool[recorded ?? picked];
                    var raised = (Minion)Entity.FromCard(c, cardToRaise);
                    // Resuscitate uses the printed cost bucket and summons its base form.
                    // Being summoned this way does not perform a new Herald resolution.
                    HeraldRules.ConfigureSummon(raised, 0);
                    Generic.SummonBlock(g, raised, -1, s);
                    resurrected.Add(raised);
                }
                foreach (var raised in resurrected) raised[GameTag.REBORN] = 1;
            }) };
        }
    }
}
