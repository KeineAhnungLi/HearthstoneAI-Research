using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Auras;
using SabberStoneCore.Conditions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class SuccumbToMadness
    {
        internal const int DbfId = 114217;
        [StandardCard("EDR_455", DbfId)]
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.ConsumesHistory = true;
            card.PlayAvailabilityPredicate += (controller, _) => controller.Game.HistoryFacts.Query.Deaths()
                .Any(death => IsFriendlyDragonDeath(death, controller.Id));
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var ctx = new EffectContext(g, c.Id, s.Id);
                var dragons = ctx.History.Deaths().Where(death => IsFriendlyDragonDeath(death, c.Id))
                    .GroupBy(f => f.DbfId).Select(group => group.First().Definition.Materialize()).ToArray();
                if (ctx.Discover(ctx.SampleDistinct(dragons, 3), ChoiceAction.SUMMON))
                    foreach (int offer in c.Choice.Choices)
                        g.IdEntityDic[offer][Generic.PrivateDecisionOfferTag] = c.PlayerId;
            }) };
        }

        private static bool IsFriendlyDragonDeath(MinionDiedFact death, int controllerId) =>
            death.ControllerId == controllerId && (death.Races.Contains(Race.DRAGON) || death.Races.Contains(Race.ALL));
    }
}
