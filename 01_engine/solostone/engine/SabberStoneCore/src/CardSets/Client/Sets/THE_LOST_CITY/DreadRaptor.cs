using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Conditions;
using SabberStoneCore.Enchants;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class DreadRaptor
    {
        internal const int DbfId = 117423;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var context=new EffectContext(g,c.Id,s.Id,stack:stack);
                var drawn=context.DrawWhere(p=>p is Minion&&p.HasDeathrattle&&p.Cost<=3);
                int repeats=KindredRules.BeginMatchedClause((IPlayable)s);
                if(drawn is Playable cardInHand&&drawn.Zone==c.HandZone&&repeats>0) {
                    var discount=Enchantment.GetInstance(c,(IPlayable)s,drawn,Cards.FromId("GBL_009e"));
                    CostRules.AddModifier(cardInHand,EffectOperator.SET,0,enchantmentId:discount.Id);
                }
            }) };
        }
    }
}
