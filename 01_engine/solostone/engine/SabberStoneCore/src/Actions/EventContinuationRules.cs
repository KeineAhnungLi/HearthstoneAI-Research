using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Runtime.Serialization;
using System.Text;
using SabberStoneCore.Config;
using SabberStoneCore.Model;
using SabberStoneCore.Model.Decisions;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Tasks.PlayerTasks;

namespace SabberStoneCore.Actions
{
    // Durable checkpoint/journal continuation, not a suspended CLR stack. Only the
    // current action is replayed; receipts validate every prior choice and RNG state.
    public static class EventContinuationRules
    {
        private static readonly byte[] Magic=Encoding.ASCII.GetBytes("SSEVENT1");
        private const int MaxBytes=64*1024*1024, MaxChoices=4096;
        private sealed class Context {
            internal bool Running,Pending;
            internal byte[] Baseline;
            internal Input Input;
            internal readonly List<Receipt> Answers=new List<Receipt>();
            internal int Cursor;
            internal Receipt Frontier;
            internal Choice Choice;
        }
        private sealed class Paused:Exception { }
        private sealed class Input {
            internal bool Answer,Skip;
            internal int Type,Owner,Source,Target,Branch,Position;
            internal long Decision;
            internal int[] Picks=Array.Empty<int>();
            internal static Input From(PlayerTask t)=>new Input {
                Type=(int)t.PlayerTaskType,Owner=t.Controller.Id,Source=t.Source?.Id??0,Target=t.ActionTarget?.Id??0,
                Branch=t.ChooseOne,Skip=t.SkipPrePhase,Position=t is PlayCardTask p?p.ZonePosition:-1,
                Picks=t is ChooseTask c?c.Choices.ToArray():Array.Empty<int>()
            };
            internal PlayerTask Build(Game g) {
                var c=g.ControllerById(Owner);var s=Source==0?null:g.IdEntityDic[Source];var t=Target==0?null:g.IdEntityDic[Target];
                return (PlayerTaskType)Type switch {
                    PlayerTaskType.CHOOSE=>ChooseTask.Mulligan(c,Picks.ToList()),
                    PlayerTaskType.CONCEDE=>ConcedeTask.Any(c),PlayerTaskType.END_TURN=>EndTurnTask.Any(c),
                    PlayerTaskType.MINION_ATTACK=>MinionAttackTask.Any(c,s,(ICharacter)t,Skip),
                    PlayerTaskType.HERO_ATTACK=>HeroAttackTask.Any(c,(ICharacter)t,Skip),
                    PlayerTaskType.HERO_POWER=>HeroPowerTask.Any(c,(ICharacter)t,Branch,Skip,Source),
                    PlayerTaskType.PLAY_CARD=>new PlayCardTask(c,s,t,Position,Branch,Skip),
                    PlayerTaskType.TRADE_CARD=>TradeCardTask.Any(c,s),PlayerTaskType.PREPARE_CARD=>PrepareCardTask.Any(c,s),
                    PlayerTaskType.ACTIVATE_LOCATION=>new ActivateLocationTask(c,s,t),
                    PlayerTaskType.ACTIVATE_OLD_GOD=>new ActivateOldGodTask(c,(Minion)s),
                    _=>throw new SerializationException("Unknown recorded player action.")
                };
            }
        }
        private sealed class Receipt {
            internal int Owner,Source,Selected;
            internal long Decision;
            internal string Recipe;
            internal int[] Offers;
            internal RngState Rng;
            internal static Receipt Capture(Game g,Controller c)=>new Receipt {
                Owner=c.Id,Source=c.Choice.SourceId,Decision=c.Choice.DecisionId,
                Recipe=g.Resolution.SuspendedEffect?.RecipeKey??"",Offers=c.Choice.Choices.ToArray(),Rng=g.Random.CaptureState()
            };
            internal bool Matches(Receipt o)=>o!=null&&Owner==o.Owner&&Source==o.Source&&Decision==o.Decision
                &&Recipe==o.Recipe&&Offers.SequenceEqual(o.Offers)&&Rng.AlgorithmVersion==o.Rng.AlgorithmVersion
                &&Rng.State0==o.Rng.State0&&Rng.State1==o.Rng.State1&&Rng.DrawCount==o.Rng.DrawCount;
        }
        private static readonly ConditionalWeakTable<Game,Context> Games=new ConditionalWeakTable<Game,Context>();
        public static void Enable(Game g)=>Games.GetValue(g,_=>new Context());
        public static bool HasPending(Game g)=>Games.TryGetValue(g,out var c)&&c.Pending;
        public static int OwnerId(Game g)=>Games.TryGetValue(g,out var c)&&c.Pending?c.Frontier.Owner:0;
        public static long DecisionId(Game g)=>Games.TryGetValue(g,out var c)&&c.Pending?c.Frontier.Decision:0;
        internal static bool Enabled(Game g)=>Games.TryGetValue(g,out _);
        internal static Func<Controller,int> Selector(Game g,Controller owner)=>owner==g.CurrentPlayer
            &&Games.TryGetValue(g,out var c)&&c.Running?new Func<Controller,int>(p=>Select(g,c,p)):null;
        private static int Select(Game g,Context ctx,Controller owner) {
            var actual=Receipt.Capture(g,owner);
            if(ctx.Cursor<ctx.Answers.Count) {
                var saved=ctx.Answers[ctx.Cursor++];
                if(!actual.Matches(saved)||!actual.Offers.Contains(saved.Selected))
                    throw new SerializationException("Event continuation diverged from recorded choice/RNG.");
                return saved.Selected;
            }
            ctx.Frontier=actual;ctx.Choice=owner.Choice;throw new Paused();
        }
        internal static bool? Process(Game g,PlayerTask task) {
            if(!Games.TryGetValue(g,out var ctx)||ctx.Running)return null;
            if(ctx.Pending) {
                if(task is ChooseTask pick&&pick.Choices.Count==1)
                    return Answer(g,new DecisionAnswer(ctx.Frontier.Decision,task.Controller.Id,pick.Choices),out _);
                return false;
            }
            return Begin(g,ctx,Input.From(task));
        }
        internal static bool? TryAnswer(Game g,DecisionAnswer answer,out string error) {
            error=null;
            if(!Games.TryGetValue(g,out var ctx)||ctx.Running)return null;
            if(ctx.Pending)return Answer(g,answer,out error);
            bool result=Begin(g,ctx,new Input {Answer=true,Owner=answer.ControllerId,Decision=answer.DecisionId,Picks=answer.SelectedOptionIds.ToArray()});
            if(!result)error="Invalid decision answer.";return result;
        }
        private static bool Begin(Game g,Context ctx,Input input) {
            ctx.Baseline=g.SaveSnapshotCore();ctx.Input=input;ctx.Answers.Clear();ctx.Frontier=null;
            return Execute(g,ctx,false);
        }
        private static bool Execute(Game g,Context ctx,bool restore) {
            if(restore)g.RestoreSnapshotInPlace(ctx.Baseline);
            ctx.Pending=false;ctx.Running=true;ctx.Cursor=0;ctx.Choice=null;
            try {
                bool result=ctx.Input.Answer?g.TryAnswer(new DecisionAnswer(ctx.Input.Decision,ctx.Input.Owner,ctx.Input.Picks),out _):g.Process(ctx.Input.Build(g));
                if(ctx.Cursor!=ctx.Answers.Count)throw new SerializationException("Continuation ended before its recorded answers.");
                ctx.Baseline=null;ctx.Input=null;ctx.Answers.Clear();ctx.Frontier=null;return result;
            }
            catch(Exception ex) when(IsPause(ex)) {
                // All finally scopes unwind. This projected state is never executed
                // directly; answering first restores the complete action checkpoint.
                g.Player1.Choice=null;g.Player2.Choice=null;
                g.ControllerById(ctx.Frontier.Owner).Choice=ctx.Choice;ctx.Pending=true;return true;
            }
            finally {ctx.Running=false;}
        }
        internal static bool IsPause(Exception ex) => ex is Paused || ex.InnerException!=null && IsPause(ex.InnerException);
        public static bool Answer(Game g,DecisionAnswer answer,out string error) {
            error=null;
            if(!Games.TryGetValue(g,out var ctx)||!ctx.Pending||answer==null||answer.ControllerId!=ctx.Frontier.Owner
                ||answer.DecisionId!=ctx.Frontier.Decision||answer.SelectedOptionIds.Count!=1||!ctx.Frontier.Offers.Contains(answer.SelectedOptionIds[0]))
                {error="Stale, invalid or cross-owner event answer.";return false;}
            if(ctx.Answers.Count>=MaxChoices)throw new NotSupportedException("Event journal exceeds 4096 decisions.");
            var receipt=ctx.Frontier;receipt.Selected=answer.SelectedOptionIds[0];ctx.Answers.Add(receipt);
            return Execute(g,ctx,true);
        }
        // Closed envelope: no delegates or arbitrary CLR type names. The nested
        // checkpoint already pins the engine build, schema and offline pool hash.
        internal static bool IsEnvelope(byte[] data)=>data!=null&&data.Length>=Magic.Length&&data.Take(Magic.Length).SequenceEqual(Magic);
        internal static byte[] Save(Game g) {
            if(!Games.TryGetValue(g,out var ctx)||ctx.Running)return null;
            using var stream=new MemoryStream();using var w=new BinaryWriter(stream,Encoding.UTF8,true);
            w.Write(Magic);w.Write(ctx.Pending);
            var baseline=ctx.Pending?ctx.Baseline:g.SaveSnapshotCore();w.Write(baseline.Length);w.Write(baseline);
            if(ctx.Pending) {
                var a=ctx.Input;w.Write(a.Answer);w.Write(a.Type);w.Write(a.Owner);w.Write(a.Source);w.Write(a.Target);
                w.Write(a.Branch);w.Write(a.Position);w.Write(a.Skip);w.Write(a.Decision);WriteInts(w,a.Picks);
                w.Write(ctx.Answers.Count);foreach(var receipt in ctx.Answers)WriteReceipt(w,receipt);WriteReceipt(w,ctx.Frontier);
            }
            if(stream.Length>MaxBytes)throw new NotSupportedException("Event checkpoint exceeds 64 MiB.");return stream.ToArray();
        }
        internal static Game Load(byte[] data,OfflinePoolManifest pools,GameConfig config) {
            if(data.Length>MaxBytes)throw new SerializationException("Event checkpoint exceeds 64 MiB.");
            using var stream=new MemoryStream(data,false);using var r=new BinaryReader(stream,Encoding.UTF8,true);
            if(!r.ReadBytes(Magic.Length).SequenceEqual(Magic))throw new SerializationException("Unknown event checkpoint format.");
            bool pending=r.ReadBoolean();int length=Count(r,MaxBytes);var baseline=r.ReadBytes(length);
            if(baseline.Length!=length||IsEnvelope(baseline))throw new SerializationException("Invalid nested checkpoint.");
            var g=Game.LoadSnapshotWithPools(baseline,pools,config);Enable(g);var ctx=Games.GetValue(g,_=>new Context());
            if(pending) {
                ctx.Baseline=baseline;ctx.Input=new Input {Answer=r.ReadBoolean(),Type=r.ReadInt32(),Owner=r.ReadInt32(),Source=r.ReadInt32(),
                    Target=r.ReadInt32(),Branch=r.ReadInt32(),Position=r.ReadInt32(),Skip=r.ReadBoolean(),Decision=r.ReadInt64(),Picks=ReadInts(r)};
                int count=Count(r,MaxChoices);for(int i=0;i<count;i++)ctx.Answers.Add(ReadReceipt(r));var expected=ReadReceipt(r);
                if(stream.Position!=stream.Length)throw new SerializationException("Trailing event checkpoint data.");
                Execute(g,ctx,false);
                if(!ctx.Pending||!expected.Matches(ctx.Frontier))throw new SerializationException("Restored event frontier or RNG differs.");
            }
            if(stream.Position!=stream.Length)throw new SerializationException("Trailing event checkpoint data.");return g;
        }
        internal static Game Clone(Game g)=>Load(Save(g),g.OfflinePools,null);
        private static int Count(BinaryReader r,int max) {int n=r.ReadInt32();if(n<0||n>max)throw new SerializationException("Invalid checkpoint length.");return n;}
        private static void WriteInts(BinaryWriter w,int[] ids) {w.Write(ids.Length);foreach(int id in ids)w.Write(id);}
        private static int[] ReadInts(BinaryReader r) {int count=Count(r,MaxChoices);var ids=new int[count];for(int i=0;i<count;i++)ids[i]=r.ReadInt32();return ids;}
        private static void WriteReceipt(BinaryWriter w,Receipt s) {
            w.Write(s.Owner);w.Write(s.Source);w.Write(s.Selected);w.Write(s.Decision);w.Write(s.Recipe);WriteInts(w,s.Offers);
            w.Write(s.Rng.AlgorithmVersion);w.Write(s.Rng.State0);w.Write(s.Rng.State1);w.Write(s.Rng.DrawCount);
        }
        private static Receipt ReadReceipt(BinaryReader r) {
            var s=new Receipt {Owner=r.ReadInt32(),Source=r.ReadInt32(),Selected=r.ReadInt32(),Decision=r.ReadInt64(),Recipe=r.ReadString(),Offers=ReadInts(r)};
            int version=r.ReadInt32();s.Rng=new RngState(r.ReadInt64(),r.ReadInt64(),r.ReadInt64(),version);return s;
        }
    }
}
