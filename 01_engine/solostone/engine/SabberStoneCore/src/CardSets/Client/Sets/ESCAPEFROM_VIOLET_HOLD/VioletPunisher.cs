using System.Collections.Generic;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class VioletPunisher
    {
        internal const int DbfId = 124003;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.SetPlayRequirements(new Dictionary<PlayReq,int> { { PlayReq.REQ_TARGET_IF_AVAILABLE, 0 }, { PlayReq.REQ_MINION_TARGET, 0 }, { PlayReq.REQ_ENEMY_TARGET, 0 } });
            card.Power = new Power { PowerTask = new CustomTask((g,c,s,t,stack) => {
                if (!(s is Minion thief) || !(t is Minion victim)) return;
                BonusEffects.Steal(thief, victim, Cards.FromId("JAIL_101e"));
            }) };
        }
        internal static void ConfigureBuff(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { Enchant = new StealBuff() };
        }

        private sealed class StealBuff : Enchant
        {
            internal StealBuff() : base(SabberStoneCore.Enchants.Effects.Attack_N(1),
                SabberStoneCore.Enchants.Effects.Health_N(1)) { UseScriptTag = true; }

            public override void ActivateTo(IEntity entity, int num1 = -1, int num2 = -1)
            {
                // Old saves have one actor with the total scripted gain.
                int attack = num1 > 0 ? num1 : 1;
                base.ActivateTo(entity, attack, num2 > 0 ? num2 : attack);
            }
        }
    }
}
