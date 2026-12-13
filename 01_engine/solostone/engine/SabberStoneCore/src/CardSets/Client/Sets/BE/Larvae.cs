using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;
using System.Linq;
using System.Collections.Generic;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class Larvae
    {
        // Fixed exported family, not collectible generation. Teal is a placeholder, not an eligible power.
        private static readonly string[] Tokens = { "BE_720t1", "BE_720t2", "BE_720t3", "BE_720t4", "BE_720t5",
            "BE_720t6", "BE_720t7", "BE_720t8", "BE_720t9", "BE_720t10", "BE_720t11" };
        internal static void Generate(Controller controller, IEntity source, int count)
        {
            var pool = Tokens.Select(Cards.FromId).Where(card => card.Class != controller.HeroClass).ToArray();
            for (int i = 0; i < count; i++)
            {
                int? recorded = controller.Game.AnalysisPoolPick?.Invoke(source, source.Card.AssetId, pool);
                var sampled = pool.Choose(controller.Game.Random);
                var chosen = recorded.HasValue ? pool[recorded.Value] : sampled;
                controller.Game.OnRandomHappened(true);
                var larva=Entity.FromCard(controller,chosen,new EntityData {[GameTag.CREATOR]=source.Id});
                if(Balance3702.Enabled&&source.Card.Id=="BE_722")
                {
                    var layer=Enchantment.GetInstance(controller,(IPlayable)source,larva,Cards.FromId("GBL_009e"));
                    CostRules.AddModifier((Playable)larva,EffectOperator.SET,0,enchantmentId:layer.Id);
                }
                Generic.AddHandPhase(controller,larva);
            }
        }
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.ExcludeFromLegacyRandomPools = true;
            if (card.Class == CardClass.MAGE || card.Class == CardClass.PRIEST)
                card.SetPlayRequirements(new Dictionary<PlayReq, int> { [PlayReq.REQ_TARGET_FOR_COMBO] = 0 });
            card.Power = new Power { ComboTask = new CustomTask((g, c, s, t, stack) =>
                BasicHeroPowerRules.Trigger(c, s, s.Card.Class, t as ICharacter)) };
        }
    }
}
