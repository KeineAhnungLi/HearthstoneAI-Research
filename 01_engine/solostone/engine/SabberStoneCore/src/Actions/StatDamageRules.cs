using System.Linq;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
namespace SabberStoneCore.Actions
{
    internal static class StatDamageRules
    {
        internal static void Resolved(IPlayable source, int amount)
        {
            if (!(source is Spell) || amount <= 0) return;
            foreach (var minion in source.Controller.BoardZone.Where(m => Loader.AssembleSplitRecipes.UpperId(m.Card) == "CATA_487" && !m.IsSilenced && !m.Untouchable).ToArray())
            {
                if (minion.AppliedEnchantments?.Any(e => e.Card.Id == "CATA_487e1") == true) continue;
                // Consume before victim reactions or another missile can observe this instance.
                Enchantment.GetInstance(minion.Controller, minion, minion, Cards.FromId("CATA_487e1")).ExpireAtEndOfTurn();
                var payload=minion.Card[AssembleRules.SecondHalf]==0 ? new AddEnchantmentTask("CATA_487e",EntityType.SOURCE)
                    : Loader.AssembleSplitRecipes.ForEvent(Loader.AssembleCatalog.Payload(Cards.FromAssetId(minion.Card[AssembleRules.SecondHalf])));
                source.Game.TaskQueue.Enqueue(payload, minion.Controller, minion, null);
            }
        }
    }
}
