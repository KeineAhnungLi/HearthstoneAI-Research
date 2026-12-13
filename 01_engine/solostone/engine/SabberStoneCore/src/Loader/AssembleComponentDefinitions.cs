using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Conditions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Model;
using SabberStoneCore.Tasks;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.Loader
{
    // Three retired component definitions absent from the upstream installation.
    // Internal only: non-collectible here, never added to StandardSets or ordinary pools.
    internal static class AssembleComponentDefinitions
    {
        internal static Card[] AddTo(Card[] cards)
        {
            var additions=new[]{
                Define("BT_014",56439,"Starscryer",2,3,1,CardClass.MAGE,1414,GameTag.DEATHRATTLE),
                Define("CORE_BAR_551",111357,"Barak Kodobane",5,3,5,CardClass.HUNTER,1810,GameTag.BATTLECRY),
                Define("TTN_907",100984,"Astral Serpent",4,3,3,CardClass.PALADIN,1858,GameTag.TRIGGER_VISUAL)
            };
            return cards.Concat(additions.Where(a=>!cards.Any(c=>c.Id==a.Id))).ToArray();
        }
        private static Card Define(string id,int dbf,string name,int cost,int attack,int health,CardClass cls,int set,GameTag keyword)
        {
            var tags=new Dictionary<string,int>{["202"]=(int)CardType.MINION,["183"]=set,["321"]=0,
                ["199"]=(int)cls,["48"]=cost,["47"]=attack,["45"]=health,[(int)keyword+""]=1};
            if(id=="TTN_907")tags["200"]=(int)Race.DRAGON;
            var card=ClientOverlay.CreateCard(new ClientOverlay.Definition{CardId=id,DbfId=dbf,Name=name,
                Text=AssembleCatalog.Entries[id].Text,Tags=tags});
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;
            return card;
        }
        internal static void Configure()
        {
            Cards.FromId("BT_014").Power=new Power{DeathrattleTask=ComplexTask.DrawFromDeck(1,SelfCondition.IsSpell)};
            Cards.FromId("CORE_BAR_551").Power=new Power{PowerTask=ComplexTask.Create(
                ComplexTask.DrawFromDeck(1,SelfCondition.IsSpell,SelfCondition.IsCost(1)),
                ComplexTask.DrawFromDeck(1,SelfCondition.IsSpell,SelfCondition.IsCost(2)),
                ComplexTask.DrawFromDeck(1,SelfCondition.IsSpell,SelfCondition.IsCost(3)))};
            Cards.FromId("TTN_907").Power=new Power{Trigger=new Trigger(TriggerType.TURN_END){
                OwnerCondition=new SelfCondition(p=>p[GameTag.NUM_ATTACKS_THIS_TURN]==0),SingleTask=new DrawTask(2)}};
        }
    }
}
