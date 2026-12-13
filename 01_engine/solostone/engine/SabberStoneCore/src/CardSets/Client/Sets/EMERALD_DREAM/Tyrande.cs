using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Tyrande
    {
        internal const int DbfId = 114326;
        internal static void Configure(Card card)
        {
            card.Implemented=true;
            card.ExcludeFromLegacyRandomPools=true;
            card.Power = new Power { PowerTask = new CustomTask((g, c, s, t, k) => {
                if (c.AppliedEnchantments != null)
                    foreach (var previous in c.AppliedEnchantments.Where(e => e.Card.Id == "EDR_464e2").ToArray())
                        previous.Remove();
                RepeatRules.Grant(c, (IPlayable)s, "EDR_464e2", 3);
            }) };
        }
    }
}
