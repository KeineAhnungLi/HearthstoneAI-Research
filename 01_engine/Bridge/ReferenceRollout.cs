using System.Text.Json;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.PlayerTasks;

static partial class EngineProtocol
{
    // Fixed, local reference policy for bulk continuation labels. It uses legal
    // tasks, the acting seat's cards, and public character information.
    static double ReferenceScore(PlayerTask task)
    {
        var own=task.Controller;
        var target=task.ActionTarget as ICharacter;
        bool face=target is Hero h&&h.Controller!=own;
        bool combat=task.PlayerTaskType is PlayerTaskType.HERO_ATTACK or PlayerTaskType.MINION_ATTACK;
        if(task.PlayerTaskType==PlayerTaskType.END_TURN)return -20;
        if(task is ChooseTask)return 10;
        if(combat) {
            ICharacter source=task.PlayerTaskType==PlayerTaskType.HERO_ATTACK?own.Hero:task.Source as ICharacter;
            if(source==null||target==null)return -30;
            if(source is Hero hero&&!hero.IsImmune&&target is Minion
                &&target.AttackDamage>=hero.Health+hero.Armor)return -100;
            if(face)return source.AttackDamage>=own.Opponent.Hero.Health+own.Opponent.Hero.Armor
                ? 150 : 16+source.AttackDamage*.8;
            var kills=source.AttackDamage>=target.Health&&(target is not Minion shielded||!shielded.HasDivineShield);
            return 10+(kills?5:0)+target.AttackDamage*.65-(source.Health<=target.AttackDamage?3:0);
        }
        if(task is HeroPowerTask)return 8+(face?1:0);
        if(task is PlayCardTask) {
            double score=13+Math.Max(0,task.Source.Cost)*.65;
            if(target is Hero&&target.Controller==own)return score-7;
            if(face)score+=4;
            if(target is Minion m&&m.Controller!=own)score+=2+Math.Min(m.AttackDamage,8)*.35;
            if(task.Source.Card.Id=="GAME_005")score-=20;
            return score;
        }
        return 9;
    }

    static object FinishRollout(JsonElement r)
    {
        int futureSeed=r.GetProperty("futureSeed").GetInt32();
        int maxActions=Math.Clamp(r.GetProperty("maxActions").GetInt32(),1,650);
        Load(r);replay=null;
        game.SetRandomSeed(futureSeed);
        var policy=new Random(unchecked(futureSeed*673+13));
        int actions=0;
        while(game.State!=State.COMPLETE&&actions<maxActions) {
            var legal=Legal();
            if(legal.Count==0)break;
            var best=legal.Select((entry,index)=>(index,score:ReferenceScore(entry)+policy.NextDouble()*2.5))
                .OrderByDescending(x=>x.score).First().index;
            ActLegal(legal[best]);
            actions++;
        }
        return new {completed=game.State==State.COMPLETE,actions,turn=game.Turn,
            results=new[]{game.Player1.PlayState.ToString(),game.Player2.PlayState.ToString()}};
    }
}
