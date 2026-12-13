using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class BroxigarsLastStand
    {
        internal const int DbfId = 122770;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, stack) => {
                var minions = c.BoardZone.GetAll().Concat(c.Opponent.BoardZone.GetAll()).ToArray();
                new DamageTask(1, EntityType.ALLMINIONS, true).Process(g, c, s, t, stack);
                int deaths = minions.Count(m => m.Health <= 0);
                // Count lethal damage from this wave. A damage trigger can separately destroy
                // its recipient, such as Bloodthistle Illusionist's copy.
                g.DeathProcessingAndAuraUpdate();
                for (int i = 0; i < deaths; i++) Generic.Draw(c);
            }) };
        }
    }
}
