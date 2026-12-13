using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class SneedsOldShredder
    {
        internal const int DbfId = 120575;
        internal static void Configure(Card card)
        {
            card.Implemented = true;
            card.Power = new Power { DeathrattleTask = new CustomTask((g,c,s,t,stack) => {
                if(c.BoardZone.IsFull)return;
                var ctx=new EffectContext(g,c.Id,s.Id,stack:stack);
                var picked=ctx.PickRandomCard(OfflinePoolDeclarations.LegendaryMinion(),recipeDbfId:DbfId);
                if(picked!=null)ctx.Summon(picked.Id,EffectContext.DeathrattlePosition(c,s));
            }) };
        }
    }
}
