using System;
using SabberStoneCore.Actions;
using System.Linq;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Decimation
    {
        internal const int DbfId = 123056;
        private static System.Collections.Generic.IEnumerable<Minion> ActiveMinions(Controller owner) =>
            owner.BoardZone.GetAll().Concat(owner.Opponent.BoardZone.GetAll()).Where(m => !m.Untouchable && !m.IsDead);

        private static int DamageDisplay(IPlayable p) => 1 + ActiveMinions(p.Controller).Count();

        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.HistoryDisplay(GameTag.TAG_SCRIPT_DATA_NUM_1, DamageDisplay);
            if (Balance3702.Enabled) card.SetPrintedCost(Balance3702.DecimationCost);
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var minions = ActiveMinions(c).Select(m => m.Id).ToArray();
                int spellPower = SabberStoneCore.Actions.SpellDamageRules.Bonus((SabberStoneCore.Model.Entities.IPlayable)s);
                int damage = (1 + minions.Length + spellPower) * (int)Math.Pow(2, c.ControllerAuraEffects[GameTag.SPELLPOWER_DOUBLE]);
                new EffectContext(g, c.Id, s.Id).DamageBatch(minions, damage);
            }) };
        }
    }
}
