using SabberStoneCore.Auras;
using SabberStoneCore.Conditions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class SlowMotion
    {
        internal const int DbfId = 120829;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new AddEnchantmentTask("TIME_716e3", EntityType.OP_CONTROLLER) };
        }

        internal static void ConfigureTax(Card card)
        {
            card.Implemented = true;
            // The controller actor is pending during the caster turn. Apply
            // the hand tax only when the taxed controller takes their turn.
            card.Power = new Power { Aura = new Aura(AuraType.OP_HAND, "TIME_716e") {
                Condition = SelfCondition.IsMyTurn,
                Restless = true,
                AlwaysTrackAttachments = true,
                RemoveEnchantmentOwnerOnTrigger = true,
                RemoveTrigger = (TriggerType.TURN_END, SelfCondition.IsOpTurn)
            } };
        }

        internal static void ConfigureHandTax(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Enchant = new Enchant(Effects.AddCost(1)) };
        }
    }
}
