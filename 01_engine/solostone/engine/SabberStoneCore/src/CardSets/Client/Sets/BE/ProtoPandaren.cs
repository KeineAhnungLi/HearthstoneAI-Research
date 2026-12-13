using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Auras;
using SabberStoneCore.Conditions;
using SabberStoneCore.EffectSystem;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class ProtoPandaren
    {
        // 1118 user confirmation: separate Pandaren instances must not feed one another.
        // Share the exclusion with assembled/passive copies of this header.
        internal static bool CanTrigger(IEntity source, IPlayable entered)
        {
            if (entered == null) return false;
            int origin = source.Game.HistoryFacts.Query.LatestHandEntry(entered.Id)?.SourceId ?? 0;
            if (origin == source.Id) return false;
            if (origin == 0 || !source.Game.IdEntityDic.TryGetValue(origin, out var generator)) return true;
            int header = generator.Card[AssembleRules.FirstHalf];
            return header != 132135 && (header != 0 || generator.Card.Id != "BE_997");
        }
        [StandardCard("BE_997",132135)]
        internal static void Configure(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;card.ConsumesHistory=true;
            card.Power=new Power { Trigger=new Trigger(TriggerType.ZONE) { TriggerSource=TriggerSource.FRIENDLY,
                Condition=new SelfCondition(p=>p.Zone==p.Controller.HandZone),
                SingleTask=new CustomTask((g,c,s,t,stack)=>{
                    if(!CanTrigger(s,t)) return;
                    var chosen=new EffectContext(g,c.Id,s.Id,stack:stack).PickRandomCard(BEHistoryExtPools.Spell(),recipeDbfId:132135);
                    if(chosen==null) return;
                    new EffectContext(g,c.Id,s.Id).AddToHand(chosen.Id);
                    new EffectContext(g,c.Opponent.Id,s.Id).AddToHand(chosen.Id);
                }) } };
        }
    }
}
