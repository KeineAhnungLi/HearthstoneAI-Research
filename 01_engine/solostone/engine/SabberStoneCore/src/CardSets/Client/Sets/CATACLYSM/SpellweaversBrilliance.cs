using System.Linq;
using SabberStoneCore.Auras;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class SpellweaversBrilliance
    {
        internal const int DbfId = 122454;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.ConsumesHistory = true;
            card.Power = new Power {
                Aura = new AdaptiveCostEffect(Discount, evaluatesOnRead: true),
                PowerTask = new SummonTask("CATA_452t")
            };
        }

        private static int Discount(IPlayable spell)
        {
            var history = spell.Game.HistoryFacts.Query;
            var owner = spell.Controller;
            int current = history.SpellDamageAmount(owner.Id, history.ThisTurn);
            if (current != 0 || spell.Game.CurrentPlayer != owner.Opponent || spell.Zone != owner.HandZone)
                return current;

            // Off-turn draws retain the previous owner's spell-damage quote until the
            // next turn. Use only already recorded draw/damage facts, never an observed
            // post-action COST. A generated or previously held spell is not such a draw.
            var entry = history.HandEntries(history.ThisTurn).LastOrDefault(e => e.EntityId == spell.Id);
            if (entry == null || entry.ControllerId != owner.Id || entry.EntryKind != HistoryHandEntryKind.Draw
                || entry.FromZone != Zone.DECK || entry.ActiveControllerId != owner.Opponent.Id)
                return current;
            var previous = history.PreviousTurnOf(owner.Id);
            return previous.Turn == spell.Game.Turn - 1 ? history.SpellDamageAmount(owner.Id, previous) : current;
        }
    }
}
