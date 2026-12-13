using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Conditions;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class WailingVapor
    {
        internal const int DbfId = 120881;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { Trigger = new Trigger(TriggerType.AFTER_PLAY_MINION) {
                TriggerSource = TriggerSource.MINIONS,
                Condition = SelfCondition.IsRace(Race.ELEMENTAL),
                SingleTask = new CustomTask((g,c,s,t,k)=> {
                    var minion=(Minion)s;
                    var layer=minion.AppliedEnchantments?.FirstOrDefault(e=>e.Card.Id=="WC_042e"&&e.Creator==minion);
                    if(layer==null) Generic.AddEnchantmentBlock(g,Cards.FromId("WC_042e"),minion,minion,1);
                    else {
                        layer[GameTag.TAG_SCRIPT_DATA_NUM_1]=System.Math.Max(1,layer.ScriptTag1)+1;
                        Effects.Attack_N(1).ApplyTo(minion);
                    }
                })
            } };
        }

        internal static void ConfigureBuff(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Enchant = new Enchant(Effects.Attack_N(1)) {UseScriptTag=true} };
        }
    }
}
