using System;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class KeeperOfFlame
    {
        internal const int DbfId = 115653;
        internal static void Configure(Card card)
        {
            card.Implemented = true; card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                foreach (var held in c.HandZone.OfType<Minion>().ToArray())
                {
                    Generic.AddEnchantmentBlock(g, Cards.FromId("FIR_928e"), (IPlayable)s, held);
                    AttachTimer(held,(IPlayable)s,3);
                }
            }) };
        }
        internal static void ConfigureBuff(Card card)
        {
            card.Implemented = true; card.Power = new Power { Enchant = new Enchant(Effects.Attack_N(3), Effects.Health_N(3)) };
        }
        internal static Enchantment AttachTimer(Minion held, IPlayable source, int remaining)
        {
            var timer = Enchantment.GetInstance(held.Controller,source,held,Cards.FromId("FIR_928e3"));
            timer[GameTag.TAG_SCRIPT_DATA_NUM_2] = remaining;
            timer.Power.Trigger.Activate(timer);
            return timer;
        }
        internal static void ConfigureTimer(Card card)
        {
            card.Implemented = true; card.CopyHandTrigger = true; card.ExpiresOnHandExit = true;
            card.Power = new Power { Trigger = new Trigger(TriggerType.TURN_END) {
                SingleTask = new CustomTask((g, c, s, t, stack) => {
                    var actor = (Enchantment)s; var held = (IPlayable)actor.Target;
                    // Native 64ebfeb4: turn 8/10/12, same owner END, SDN2 3->2->1->0.
                    if (held.Zone != held.Controller.HandZone || g.CurrentPlayer != held.Controller
                        || actor[GameTag.TAG_SCRIPT_DATA_NUM_2] <= 0
                        || --actor[GameTag.TAG_SCRIPT_DATA_NUM_2] > 0) return;
                    if (!DrawReplacementRules.DestroyOffboard(held)) held.Controller.GraveyardZone.Add(held.Controller.HandZone.Remove(held));
                })
            } };
        }
    }
}
