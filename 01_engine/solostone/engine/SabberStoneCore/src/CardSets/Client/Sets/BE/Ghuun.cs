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
    internal static class Ghuun
    {
        [StandardCard("BE_287",130341)]
        internal static void Configure(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;card.ConsumesHistory=true;
            card.HistoryDisplay(GameTag.TAG_SCRIPT_DATA_NUM_1,Budget);
            card.Power=new Power { PowerTask=new CustomTask((g,c,s,t,stack)=>{
                int budget=Budget((IPlayable)s);
                int stolen=0;
                for(int i=0;i<budget;i++)
                {
                    var enemies=c.Opponent.BoardZone.Where(m=>!m.Untouchable).Cast<ICharacter>()
                        .Append(c.Opponent.Hero).Where(e=>!e.IsDead).ToArray();
                    if(enemies.Length==0) break;
                    int lowest=enemies.Min(e=>e.Health);
                    var tied=enemies.Where(e=>e.Health==lowest).ToArray();
                    int sampled=g.Random.Next(tied.Length);
                    var observed=g.AnalysisTargets?.Invoke(s,tied.Cast<IPlayable>().ToArray(),1);
                    var victim=tied[observed?[0]??sampled];
                    Generic.AddEnchantmentBlock(g,Cards.FromId("BE_287e2"),(IPlayable)s,victim);
                    if(victim.Health<=0) victim.ToBeDestroyed=true;
                    stolen++;
                }
                // A repeated Battlecry can run after all eligible enemies are dead.
                // Retail still records the zero-health Boon for that activation.
                if (stolen > 0 || Balance3702.Enabled)
                    Generic.AddEnchantmentBlock(g, Cards.FromId("BE_287e"), (IPlayable)s, s, stolen);
            }) };
        }
        internal const GameTag ObservedBudgetOffset=(GameTag)31273;
        internal const GameTag VerifiedBattlecryBudget=(GameTag)31275;
        private static int Budget(IPlayable source)=>source[VerifiedBattlecryBudget] is >0 and var quote
            ? quote : LedgerBudget(source)+source[ObservedBudgetOffset];
        internal static int LedgerBudget(IPlayable source)=>6+source.Game.HistoryFacts.Query.CompletedPlays()
            .Where(f=>f.ControllerId==source.Controller.Id && f.DefinitionKnown).Sum(f=>f.Definition.Materialize()[GameTag.COST_BLOOD]);
        [StandardCard("BE_287e",130637)]
        internal static void Boon(Card card)
        { card.Implemented=true;card.Power=new Power { Enchant=new Enchant(Effects.Health_N(0)) { UseScriptTag=true } }; }
        [StandardCard("BE_287e2",131129)]
        internal static void Curse(Card card)
        { card.Implemented=true;card.Power=new Power { Enchant=new Enchant(Effects.Health_N(-1)) }; }
    }
}
