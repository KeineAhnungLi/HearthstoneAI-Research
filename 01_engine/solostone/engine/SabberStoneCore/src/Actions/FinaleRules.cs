using System;
using SabberStoneCore.Enums;
using SabberStoneCore.Model.Entities;
using SabberStoneCore.Model.Costs;

namespace SabberStoneCore.Actions
{
    /// <summary>Volume Up's eligibility belongs to its cast, before its effects change Mana.</summary>
    public static class FinaleRules
    {
        internal const GameTag Qualification = (GameTag)31009;
        private static bool Applies(IPlayable card) => card.Card.Id == "ETC_205";
        internal static void CapturePayment(Controller payer, IPlayable card, CostQuote payment)
        {
            if (Applies(card)) Capture(card, payer.RemainingMana - (payment.Kind == CostPaymentKind.Mana ? payment.Amount : 0) == 0);
        }
        private static void Capture(IPlayable card, bool qualifies) => card[Qualification] = card.Id * 2 + (qualifies ? 1 : 0);
        public static bool Qualified(IPlayable card) => card[Qualification] / 2 == card.Id
            ? card[Qualification] % 2 == 1 : card.Controller.RemainingMana == 0;
        internal static void Clear(IPlayable card) => card.NativeTags.Remove(Qualification);
        internal static IDisposable AutomaticCast(IPlayable card, bool automatic)
        {
            if (!automatic || !Applies(card)) return null;
            var scope = new Restore(card, card[Qualification]);
            Capture(card, card.Controller.RemainingMana == 0);
            return scope;
        }
        private sealed class Restore : IDisposable
        {
            private readonly IPlayable card; private readonly int previous;
            internal Restore(IPlayable card, int previous) { this.card=card; this.previous=previous; }
            public void Dispose() { if(previous==0) Clear(card); else card[Qualification]=previous; }
        }
    }
}
