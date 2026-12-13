using SabberStoneCore.Actions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Effects;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class FastForward
    {
        internal const int DbfId = 121142;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new DecisionSpellTask("client/TIME_770/v1",
                new DrawAndCaptureTask(2),
                new SelectEntityThenContinueTask(new SelectorSpec(SelectorSource.CapturedEntities)),
                new CustomTask((g,c,s,t,stack) => {
                    int selectedId = g.Resolution.CurrentEffect?.LastSelectionEntityId ?? 0;
                    if (selectedId == 0 || g.IdEntityDic[selectedId] is not Playable selected || selected.Zone != c.HandZone)
                        return;
                    var discount = Enchantment.GetInstance(c, (IPlayable)s, selected, Cards.FromId("GBL_002e"));
                    discount[(GameTag)1284] = DbfId;
                    CostRules.AddModifier(selected, EffectOperator.SUB, 2, enchantmentId: discount.Id);

                })) };
        }
    }
}
