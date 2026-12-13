using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class CoreFreezingTrap
    {
        internal const int DbfId = 69604;
        internal static void Configure(Card card)
        {
            card.Power = new Power {
                Trigger = new Trigger(TriggerType.ATTACK) {
                    TriggerSource = TriggerSource.OP_MINIONS,
                    SingleTask = ComplexTask.Create(
                        new ConditionTask(EntityType.TARGET, Conditions.SelfCondition.IsNotDead),
                        new FlagTask(true, ComplexTask.Secret(new CustomTask((g, c, source, target, stack) => {
                            if (target is not Minion attacker || !Generic.ReturnToHandBlock(attacker.Controller, attacker))
                                return;
                            var enchantment = Enchantment.GetInstance(c, (IPlayable)source, attacker, Cards.FromId("GBL_005e"));
                            enchantment[(GameTag)1284] = DbfId;
                            CostRules.AddModifier(attacker, EffectOperator.ADD, 2, enchantmentId: enchantment.Id);
                        }))))
                }
            };
            card.Implemented = true;
        }
    }
}
