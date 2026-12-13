using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Loader;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;

namespace SabberStoneCore.CardSets.Client.Sets
{
    internal static class TreasureFiend
    {
        const string Link = "BE_EVENT_103e";
        const GameTag FirstResidence = (GameTag)32540, SecondResidence = (GameTag)32541, Pending = (GameTag)32542;
        // Hand-authored missing definitions. No client binaries or exported tables are embedded here.
        internal static Card[] AddDefinitions(Card[] existing)
        {
            var cards=existing.ToList();
            void Add(string id,int dbf,string name,string text,Dictionary<GameTag,int> tags)
            {
                if(cards.Any(c=>c.Id==id))return;
                if(cards.Any(c=>c.AssetId==dbf))throw new InvalidOperationException("Treasure Fiend definition ID collision");
                var values=tags.Select(p=>new Tag(p.Key,(TagValue)p.Value)).ToList();
                values.Add(new Tag(GameTag.CARDNAME,(TagValue)name));values.Add(new Tag(GameTag.CARDTEXT,(TagValue)text));
                cards.Add(CardLoader.Build(new CardFacts.Entity { Id=id,AssetId=dbf,Tags=values.ToArray() },overlay:true));
            }
            Add("BE_EVENT_103",129818,"Treasure Fiend","Battlecry: Draw two cards. After you play one, discard the other.",
                new Dictionary<GameTag,int>{{GameTag.CARD_SET,1941},{GameTag.CARDTYPE,4},{GameTag.CLASS,9},
                    {GameTag.COST,2},{GameTag.ATK,2},{GameTag.HEALTH,2},{GameTag.CARDRACE,15},
                    {GameTag.RARITY,4},{GameTag.COLLECTIBLE,1},{GameTag.BATTLECRY,1}});
            Add(Link,130664,"Dazzled","",new Dictionary<GameTag,int>{{GameTag.CARD_SET,1941},{GameTag.CARDTYPE,6},{GameTag.CLASS,12}});
            return cards.ToArray();
        }
        static int Residence(IPlayable card)=>checked((int)card.Game.HistoryFacts.Query.Residences(card.Id,Zone.HAND).LastOrDefault().EntrySequence);
        static Enchantment[] Links(Controller owner)=>owner.AppliedEnchantments?.Where(e=>e.Card.Id==Link).ToArray()??Array.Empty<Enchantment>();
        [StandardCard("BE_EVENT_103",129818)]
        internal static void Configure(Card card)
        {
            card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;card.ConsumesHistory=true;
            card.Power=new Power { PowerTask=new CustomTask((g,c,s,t,stack)=>{
                var first=Generic.Draw(c);
                if(g.State!=State.RUNNING||c.Hero.IsDead||c.Opponent.Hero.IsDead)return;
                int beforeSecond=g.HistoryFacts.Count;
                int fatigueBefore=c.Hero.Fatigue;
                var second=Generic.Draw(c);
                if(first==null||first.Zone!=c.HandZone)return;
                // Draw returns null on an empty deck. A nonlethal fatigue draw still
                // leaves a visible, non-discarding marker on the first card.
                if(second==null) {
                    if(g.State==State.RUNNING && !c.Hero.IsDead && !c.Opponent.Hero.IsDead
                        && c.Hero.Fatigue>fatigueBefore && c.Hero.Fatigue-fatigueBefore==1)
                        AttachBurnSurvivor((IPlayable)s,first);
                    return;
                }
                if(second.Zone==c.HandZone) AttachPair((IPlayable)s,first,second);
                else if(second.Zone==c.GraveyardZone&&g.HistoryFacts.Query.Burns(
                    new HistoryWindow(beforeSecond+1L,g.HistoryFacts.Count+1L)).Any(
                        burn=>burn.CardId==second.Id&&burn.Reason==HistoryBurnReason.FullHand))
                    AttachBurnSurvivor((IPlayable)s,first);
            }) };
        }
        // The client still marks the first successful draw when its counterpart
        // burns. The marker has no discard target and ends on leaving this hand.
        internal static Enchantment AttachBurnSurvivor(IPlayable source,IPlayable held)
        {
            var marker=Enchantment.GetInstance(held.Controller,source,held,Cards.FromId(Link));
            marker[(GameTag)1284]=source.Card.AssetId;
            return marker;
        }
        static bool Marker(ObservedEntity m,IPlayable source,int host) =>
            m.CardId==Link && source.Card.Id=="BE_EVENT_103" && m.Tag(GameTag.ATTACHED)==host
            && m.Tag(GameTag.CREATOR)==source.Id && m.Tag((GameTag)1284)==source.Card.AssetId
            && m.Tag(GameTag.CONTROLLER)==source.Controller.PlayerId;
        internal static bool RestoreDepartedPair(IPlayable source,ObservedTreasureFiendPair pair,
            IReadOnlyDictionary<int,ObservedEntity> rows,IReadOnlyDictionary<int,IEntity> entities,
            HashSet<int> restored,ObservedRestoreResult report)
        {
            bool isFirst=pair.DepartedCard==pair.FirstCard;
            int heldId=isFirst?pair.SecondCard:pair.FirstCard,markerId=isFirst?pair.SecondMarker:pair.FirstMarker;
            int formerId=isFirst?pair.FirstMarker:pair.SecondMarker;
            if((!isFirst && pair.DepartedCard!=pair.SecondCard) || pair.DepartureEvent<=0
                || pair.FirstCard==pair.SecondCard || pair.FirstMarker==pair.SecondMarker
                || !rows.TryGetValue(formerId,out var former) || !Marker(former,source,pair.DepartedCard)
                || former.Tag(GameTag.ZONE) is not (4 or 5)
                || !rows.TryGetValue(pair.DepartedCard,out var departed) || departed.Tag(GameTag.ZONE)==3
                || !rows.TryGetValue(markerId,out var marker) || !Marker(marker,source,heldId)
                || marker.Hidden || marker.Tag(GameTag.ZONE)!=1 || restored.Contains(markerId)
                || !rows.TryGetValue(heldId,out var host) || host.Hidden || host.Tag((GameTag)401)!=1
                || host.Tag(GameTag.ZONE) is not (3 or 6) || !entities.TryGetValue(heldId,out var p)
                || p is not IPlayable held || held.Controller!=source.Controller
                || (held.Zone!=held.Controller.HandZone && held.Zone!=held.Controller.SetasideZone))return false;
            var indicator=AttachBurnSurvivor(source,held);
            restored.Add(markerId);report.EntityMap[markerId]=indicator.Id;
            report.Restored.Add($"{markerId}:treasure_fiend_departed_mate:{pair.DepartedCard}:{heldId}");
            return true;
        }
        internal static bool RestoreCopiedMarker(IPlayable source,IPlayable target,ObservedEntity marker,
            IReadOnlyDictionary<int,ObservedEntity> rows,ObservedRestoreResult report)
        {
            // The original discard pair belongs to the old hand residences. A copied
            // set-aside entity inherits the indicator only, even across controllers.
            if(marker.Hidden || !Marker(marker,source,target.Id) || marker.Tag(GameTag.ZONE)!=1
                || target.Zone!=target.Controller.SetasideZone || !rows.TryGetValue(target.Id,out var host)
                || host.Hidden || host.Tag(GameTag.ZONE)!=6 || host.Tag((GameTag)401)!=1
                || !rows.TryGetValue(host.Tag((GameTag)1565),out var original) || original.Id==target.Id
                || !rows.TryGetValue(marker.Tag((GameTag)1565),out var parent) || parent.Id==marker.Id
                || original.Tag(GameTag.CONTROLLER)!=source.Controller.PlayerId
                || parent.Tag(GameTag.CONTROLLER)!=source.Controller.PlayerId
                || (!string.IsNullOrEmpty(original.CardId) && original.CardId!=host.CardId)
                || (!string.IsNullOrEmpty(parent.CardId) ? !Marker(parent,source,original.Id) :
                    !parent.Hidden || parent.Tag(GameTag.ZONE)!=1 || original.Tag(GameTag.ZONE)!=3 || original.Tag((GameTag)401)!=1))
                return false;
            var clone=Enchantment.GetInstance(source.Controller,source,target,Cards.FromId(Link));
            clone[(GameTag)1284]=source.Card.AssetId;clone[(GameTag)1565]=parent.Id;
            report.EntityMap[marker.Id]=clone.Id;
            report.Restored.Add($"{marker.Id}:treasure_fiend_copied_marker:{target.Id}");
            return true;
        }
        internal static void HandExit(IPlayable held)
        {
            if(held.AppliedEnchantments==null)return;
            for(int i=held.AppliedEnchantments.Count-1;i>=0;i--)
            {
                var marker=held.AppliedEnchantments[i];
                if(marker.Card.Id==Link&&marker.Creator?.Card.Id=="BE_EVENT_103"&&marker.Target==held)
                    marker.Remove();
            }
        }
        internal static void AttachPair(IPlayable source,IPlayable first,IPlayable second)
        {
            var owner=first.Controller;
            var link=Enchantment.GetInstance(owner,source,owner,Cards.FromId(Link),first.Id,second.Id);
            link[FirstResidence]=Residence(first);
            link[SecondResidence]=Residence(second);
        }
        [StandardCard(Link,130664)]
        internal static void ConfigureLink(Card card){card.Implemented=true;card.ExcludeFromLegacyRandomPools=true;card.Power=new Power();}
        internal static void PlayCommitted(IPlayable played)
        {
            foreach(var link in Links(played.Controller))
            {
                int first=link[GameTag.TAG_SCRIPT_DATA_NUM_1],second=link[GameTag.TAG_SCRIPT_DATA_NUM_2];
                if((played.Id==first&&Residence(played)==link[FirstResidence])||
                   (played.Id==second&&Residence(played)==link[SecondResidence]))link[Pending]=played.Id;
            }
        }
        internal static void PlayCompleted(Controller owner,IPlayable played)
        {
            foreach(var link in Links(owner).Where(e=>e[Pending]==played.Id))
            {
                bool first=link[GameTag.TAG_SCRIPT_DATA_NUM_1]==played.Id;
                int other=link[first?GameTag.TAG_SCRIPT_DATA_NUM_2:GameTag.TAG_SCRIPT_DATA_NUM_1];
                int residence=link[first?SecondResidence:FirstResidence];
                // Consume before discard triggers, so nested effects cannot fire this pair twice.
                link.Remove();
                if(owner.Game.State==State.RUNNING&&owner.Game.IdEntityDic.TryGetValue(other,out var card)&&
                    card.Controller==owner&&card.Zone==owner.HandZone&&Residence(card)==residence)
                    Generic.DiscardBlock(owner,card);
            }
        }
    }
}
