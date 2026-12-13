using SabberStoneCore.Auras;
using SabberStoneCore.Conditions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class WaveOfTar
    {
        internal const int DbfId = 117604;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new DamageTask(2, EntityType.OP_MINIONS, true) };
            card.Power.PowerTask = Tasks.ComplexTask.Create(card.Power.PowerTask,
                new AddEnchantmentTask("TLC_439e2", EntityType.OP_CONTROLLER));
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
