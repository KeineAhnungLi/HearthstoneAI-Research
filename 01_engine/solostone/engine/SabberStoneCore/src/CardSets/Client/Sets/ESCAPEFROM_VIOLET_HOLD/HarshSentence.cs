using SabberStoneCore.Auras;
using SabberStoneCore.Conditions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class HarshSentence
    {
        internal const int DbfId = 127058;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                new AddCardTo("CAP_400t2t", EntityType.OP_DECK, 2).Process(g, c, s, t, stack);
                var tax = Cards.FromId("CAP_404e");
                var enchantment = Enchantment.GetInstance(c, (IPlayable)s, c.Opponent, tax);
                enchantment.CancelEndOfTurnExpiry();
                tax.Power.Aura.Activate(enchantment);
            }) };
        }

        internal static void ConfigureTax(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Aura = new Aura(AuraType.OP_HAND, Effects.AddCost(2)) {
                Condition = SelfCondition.IsMinion,
                RemoveTrigger = (TriggerType.TURN_END, SelfCondition.IsOpTurn)
            } };
        }
    }
}
