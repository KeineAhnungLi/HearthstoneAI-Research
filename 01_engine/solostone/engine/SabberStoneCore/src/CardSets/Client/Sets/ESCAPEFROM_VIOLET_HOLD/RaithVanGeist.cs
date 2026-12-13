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
    internal static class RaithVanGeist
    {
        [StandardCard("CAP_806",127068)]
        internal static void Configure(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;card.ConsumesHistory=true;
            card.Power=new Power { PowerTask=new CustomTask((g,c,s,t,stack)=>{
                var entries=g.HistoryFacts.Query.Reborns().Where(f=>f.ControllerId==c.Id).ToArray();
                var raised=new List<Minion>();
                foreach(var entry in entries)
                {
                    if(c.BoardZone.IsFull) break;
                    var body=(Minion)Entity.FromCard(c,entry.Definition.Materialize());
                    int position = s is Minion source && source.Zone == c.BoardZone
                        ? source.ZonePosition + (raised.Count % 2 == 0 ? 0 : 1)
                        : c.BoardZone.SlotCount;
                    Generic.SummonBlock(g,body,position,s);raised.Add(body);
                }
                foreach(var body in raised)
                {
                    if(body.Zone!=c.BoardZone || body.IsDead || body.Untouchable) continue;
                    var enemies=c.Opponent.BoardZone.Where(m=>!m.IsDead && !m.Untouchable).ToArray();
                    if(enemies.Length==0) break;
                    var recorded = g.AnalysisTargets?.Invoke(s, enemies, 1);
                    int randomIndex = g.Random.Next(enemies.Length);
                    var target = enemies[recorded?.Count == 1 ? recorded[0] : randomIndex];
                    var result = new AttackTask(EntityType.SOURCE, EntityType.TARGET).Process(g, c, body, target);
                    // Raith's commanded attack consumes the restored minion's attack.
                    if (result == TaskState.COMPLETE && body.Zone == c.BoardZone)
                    {
                        body.NumAttacksThisTurn++;
                        if (body.NumAttacksThisTurn >= CombatRules.AttackLimit(body)) body.IsExhausted = true;
                    }
                }
            }) };
        }
    }
}
