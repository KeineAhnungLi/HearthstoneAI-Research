using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;
using SabberStoneCore.Model.Entities;

namespace SabberStoneCore.Model
{
    public partial class Game
    {
        /// <summary>Analysis-only callback. Never serialized, never copied to forks.
        /// The caller must clear it in finally and discard interrupted clones.</summary>
        public long VerificationRandomDrawCount => Random.DrawCount;
        public void SetAnalysisRandomChoice(Func<int,int> chooser) => Random.AnalysisChoice=chooser;
        private int analysisReadyPlay;
        public void SetAnalysisReadyPlay(int source) => analysisReadyPlay=source;
        internal bool IsAnalysisReadyPlay(IPlayable source) => source.Id==analysisReadyPlay;

        private static readonly ConditionalWeakTable<Game,object> RecordedRewindKeeps = new();
        public void SetAnalysisRecordedRewindKeep(bool enabled)
        {
            if (enabled) RecordedRewindKeeps.GetValue(this, _ => new object());
            else RecordedRewindKeeps.Remove(this);
        }
        internal bool HasAnalysisRecordedRewindKeep => RecordedRewindKeeps.TryGetValue(this, out _);

        private sealed class AutomaticOffer
        {
            internal Func<IEntity,int,IReadOnlyList<Card>,(Card[] Offers,string Selected)?> Resolve;
            internal readonly Dictionary<int,string> Selections = new();
        }
        private static readonly ConditionalWeakTable<Game,AutomaticOffer> AutoOffers = new();
        public void SetAnalysisAutomaticOffer(Func<IEntity,int,IReadOnlyList<Card>,(Card[] Offers,string Selected)?> resolve)
        {
            AutoOffers.Remove(this);
            if (resolve != null) AutoOffers.Add(this, new AutomaticOffer { Resolve = resolve });
        }
        internal bool HasAnalysisAutomaticOffer => AutoOffers.TryGetValue(this, out _);
        internal Card[] AnalysisAutomaticOffers(IEntity source, int recipe, IReadOnlyList<Card> candidates, int count)
        {
            if (!AutoOffers.TryGetValue(this, out var resolver)) return null;
            var observed = resolver.Resolve(source, recipe, candidates);
            if (!observed.HasValue) return null;
            if (observed.Value.Offers.Length != count)
                throw new InvalidOperationException("Recorded automatic offer has incompatible size");
            resolver.Selections.Add(source.Id, observed.Value.Selected);
            return observed.Value.Offers;
        }
        internal string TakeAnalysisAutomaticSelection(int source)
        {
            if (!AutoOffers.TryGetValue(this,out var resolver) || !resolver.Selections.Remove(source,out var card))
                return null;
            return card;
        }

        private sealed class OutcomeSelectors
        {
            internal Func<IEntity,int,IReadOnlyList<Card>,int?> Pick;
            internal Func<IEntity,Controller,IReadOnlyList<IPlayable>,int?> Draw;
            internal Func<IEntity,IReadOnlyList<IPlayable>,int,IReadOnlyList<int>> Targets;
            internal Func<IEntity,IPlayable,bool> OpaqueDraw;
            internal Func<IEntity,bool> ConfirmedScarletDeck;
        }
        private static readonly ConditionalWeakTable<Game,OutcomeSelectors> ReplaySelectors = new();
        internal Func<IEntity,int,IReadOnlyList<Card>,int?> AnalysisPoolPick =>
            ReplaySelectors.TryGetValue(this,out var selectors)?selectors.Pick:null;
        internal Func<IEntity,Controller,IReadOnlyList<IPlayable>,int?> AnalysisFilteredDraw =>
            ReplaySelectors.TryGetValue(this,out var selectors)?selectors.Draw:null;

        internal Func<IEntity,IReadOnlyList<IPlayable>,int,IReadOnlyList<int>> AnalysisTargets =>
            ReplaySelectors.TryGetValue(this,out var selectors)?selectors.Targets:null;

        internal Func<IEntity,IPlayable,bool> AnalysisOpaqueDraw =>
            ReplaySelectors.TryGetValue(this,out var selectors)?selectors.OpaqueDraw:null;
        internal Func<IEntity,bool> AnalysisScarletDeck =>
            ReplaySelectors.TryGetValue(this,out var selectors)?selectors.ConfirmedScarletDeck:null;

        // Scoped to one discarded verification branch. Clones and saves omit these delegates.
        public void SetAnalysisOutcomes(Func<IEntity,int,IReadOnlyList<Card>,int?> poolPick,
            Func<IEntity,Controller,IReadOnlyList<IPlayable>,int?> draw,
            Func<IEntity,IReadOnlyList<IPlayable>,int,IReadOnlyList<int>> targets=null,
            Func<IEntity,IPlayable,bool> opaqueDraw=null, Func<IEntity,bool> confirmedScarletDeck=null)
        {
            ReplaySelectors.Remove(this);
            if(poolPick!=null||draw!=null||targets!=null||opaqueDraw!=null||confirmedScarletDeck!=null)
                ReplaySelectors.Add(this,new OutcomeSelectors {Pick=poolPick,Draw=draw,Targets=targets,
                    OpaqueDraw=opaqueDraw,ConfirmedScarletDeck=confirmedScarletDeck});
        }
    }
}
