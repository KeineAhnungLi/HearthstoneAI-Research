using System;
using System.Collections.Generic;
using System.Linq;
using SabberStoneCore.Actions;
using SabberStoneCore.Enchants;
using SabberStoneCore.Enums;
using SabberStoneCore.Loader;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.SimpleTasks;
using SabberStoneCore.Triggers;

namespace SabberStoneCore.Model
{
    public static partial class Cards
    {
        // One process owns one workshop duel. Register before constructing either deck.
        public static string RegisterWorkshopCard(int slot,string name, int cost, int attack, int health,
            (string When, string Op, int Amount)[] effects)
        {
            if (slot < 0 || slot > 29 || string.IsNullOrWhiteSpace(name) || name.Trim().Length > 64 || cost < 0 || cost > 8 ||
                attack < 0 || attack > 12 || health < 1 || health > 12 || effects.Length > 3 ||
                effects.Any(e => !new[]{"enter","fall","survive","end"}.Contains(e.When) ||
                    !new[]{"draw","heal_self","hit_enemy","gain_fish"}.Contains(e.Op) || e.Amount < 1 || e.Amount > 5))
                throw new ArgumentException("Invalid workshop minion");
            void Add(string id, int dbf, string title, int mana, int atk, int hp, Power power,string text="")
            {
                var tags = new Dictionary<GameTag,int> { [GameTag.CARDTYPE]=4, [GameTag.CLASS]=12,
                    [GameTag.CARD_SET]=2, [GameTag.RARITY]=1, [GameTag.COST]=mana, [GameTag.ATK]=atk, [GameTag.HEALTH]=hp };
                if (power.PowerTask != null) tags[GameTag.BATTLECRY]=1;
                if (power.DeathrattleTask != null) tags[GameTag.DEATHRATTLE]=1;
                var values=tags.Select(pair=>new Tag(pair.Key,(TagValue)pair.Value)).ToList();
                values.Add(new Tag(GameTag.CARDNAME,(TagValue)title));
                values.Add(new Tag(GameTag.CARDTEXT,(TagValue)text));
                var card=CardLoader.Build(new CardFacts.Entity {Id=id,AssetId=dbf,Tags=values.ToArray()},overlay:true);
                card.Implemented=true;
                card.ExcludeFromLegacyRandomPools=true;
                card.Power=power;
                Data.Cards.Add(id,card);
            }
            var fish=new[]{"DIY_FISH1","DIY_FISH2","DIY_FISH3"};
            if(!Data.Cards.ContainsKey(fish[0]))
            {
                Add(fish[0],2000001,"银梭鱼",1,2,1,new Power());
                Add(fish[1],2000002,"睡莲鲤",2,2,3,new Power());
                Add(fish[2],2000003,"礁石鲈",3,3,4,new Power());
            }
            CustomTask TaskFor(string timing)
            {
                var list=effects.Where(e=>e.When==timing).ToArray();
                if (list.Length==0) return null;
                return new CustomTask((g,c,s,t,stack)=>{
                    var source=(IPlayable)s;
                    if(timing=="survive" && (!(source is Minion unit) || unit.IsDead || unit.ToBeDestroyed)) return;
                    foreach(var e in list)
                    {
                        switch(e.Op)
                        {
                            case "draw": for(int i=0;i<e.Amount;i++) Generic.Draw(c); break;
                            case "heal_self": HealingRules.Heal(source,new[]{c.Hero},e.Amount); break;
                            case "hit_enemy": c.Opponent.Hero.TakeDamage(source,e.Amount); break;
                            case "gain_fish":
                                for(int i=0;i<e.Amount;i++)
                                {
                                    var picked=FromId(fish[g.Random.Next(fish.Length)]);
                                    g.OnRandomHappened(true);
                                    Generic.AddHandPhase(c,Entity.FromCard(c,picked,new EntityData {
                                        [GameTag.CREATOR]=s.Id,[GameTag.DISPLAYED_CREATOR]=s.Id }));
                                }
                                break;
                        }
                    }
                });
            }
            var power=new Power {PowerTask=TaskFor("enter"),DeathrattleTask=TaskFor("fall")};
            var triggers=new List<Trigger>();
            var survive=TaskFor("survive");
            if(survive!=null) triggers.Add(new Trigger(TriggerType.TAKE_DAMAGE){TriggerSource=TriggerSource.SELF,SingleTask=survive});
            var end=TaskFor("end");
            if(end!=null) triggers.Add(new Trigger(TriggerType.TURN_END){SingleTask=end});
            if(triggers.Count>0) power.Trigger=triggers.Count==1?triggers[0]:new MultiTrigger(triggers.ToArray());
            var id=slot==0?"DIY_STUDIO":"DIY_STUDIO_"+slot;
            string Describe((string When,string Op,int Amount) e)
            {
                var when=e.When=="enter"?"战吼":e.When=="fall"?"亡语":e.When=="end"?"在你的回合结束时":"每当本随从受到伤害并存活";
                var operation=e.Op=="draw"?$"抽 {e.Amount} 张牌":e.Op=="gain_fish"?$"随机获得 {e.Amount} 张鱼群伙伴":
                    e.Op=="hit_enemy"?$"对敌方英雄造成 {e.Amount} 点伤害":$"为你的英雄恢复 {e.Amount} 点生命";
                return when+"，"+operation+"。";
            }
            Add(id,2000100+slot,name.Trim(),cost,attack,health,power,string.Join(" ",effects.Select(Describe)));
            return id;
        }
    }
}
