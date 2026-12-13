using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Bloodfiend
    {
        internal const int DbfId = 130395;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.PoweredUpWhen(CanSpendCorpse);
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                if (!CanSpendCorpse((IPlayable)s)) return;
                var damage = new DamageTask(1, EntityType.ALLMINIONS_NOSOURCE) { InPlayOrder = true };
                // Each wave is paid separately. Deaths from this wave can fund the next.
                SplitHits.Inline(g, c, s, 4, new CustomTask((game, owner, source, target, wave) => {
                    if (game.State == Enums.State.RUNNING && CorpseRules.TrySpend(owner, 1, source))
                        damage.Process(game, owner, source, target, wave);
                }), deathProcessing: true);
            }) };
        }

        private static bool CanSpendCorpse(IPlayable source) =>
            source.Game.EnableCorpses && CorpseRules.Available(source.Controller) >= 1;
    }
}
