using SabberStoneCore.Actions;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    /// <summary>Use a stats-only summon in the frozen 37.0.2 training engine.</summary>
    internal static class AmberWarden
    {
        internal const int DbfId = 120951;
        internal const string TrainingToken = "SOLO_AMBER_BLANK";
        internal const int TrainingTokenDbfId = 1900052;
        // Uniform over these printings. There are no races, keywords, or card effects.
        private static readonly (int Cost, int Attack, int Health)[] Printings = {
            (1, 1, 2), (2, 2, 2), (2, 1, 4), (3, 3, 3), (3, 2, 5), (4, 4, 4),
            (4, 3, 6), (5, 5, 5), (5, 4, 7), (6, 6, 6), (7, 7, 7), (8, 8, 8)
        };
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { DeathrattleTask = new CustomTask((g, c, s, t, stack) => {
                int position = EffectContext.DeathrattlePosition(c, s);
                if (Balance3702.Enabled) {
                    if (c.BoardZone.IsFull) return;
                    var stats = Printings[g.Random.Next(Printings.Length)];
                    g.OnRandomHappened(true);
                    var definition = Cards.FromId(TrainingToken).WithBaseStats(stats.Cost, stats.Attack, stats.Health);
                    var body = (Minion)Entity.FromCard(c, definition, new EntityData {
                        [GameTag.CREATOR] = s.Id, [GameTag.DISPLAYED_CREATOR] = s.Id
                    });
                    Generic.SummonBlock.Invoke(g, body, position, s);
                    return;
                }
                var ctx = new EffectContext(g, c.Id, s.Id, stack: stack);
                var chosen = ctx.PickRandomCard(TimeTravelPools.PastMinion(), recipeDbfId: DbfId);
                if (chosen != null) ctx.Summon(chosen.Id, position);
            }) };
        }
    }
}
