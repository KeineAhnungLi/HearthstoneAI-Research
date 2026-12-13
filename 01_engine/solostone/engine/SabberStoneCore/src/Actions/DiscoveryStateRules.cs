using System.Linq;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
namespace SabberStoneCore.Actions {
    public static class DiscoveryStateRules {
        internal const GameTag LastDiscoverTurn = (GameTag)33090;
        public static void Mark(Controller owner) => owner[LastDiscoverTurn] = owner.Game.Turn + 1;
        public static bool ThisTurn(Controller owner) => owner[LastDiscoverTurn] == owner.Game.Turn + 1
            || owner.Game.HistoryFacts.Query.Discoveries(owner.Game.HistoryFacts.Query.ThisTurn).Any(f=>f.ControllerId==owner.Id);
    }
}
