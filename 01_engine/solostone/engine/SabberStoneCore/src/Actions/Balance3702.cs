namespace SabberStoneCore.Actions
{
    // Build-time selection keeps historical replay and evaluation binaries reproducible.
    public static class Balance3702
    {
        internal const int DecimationCost = 5;
#if BALANCE_3702
        public static bool Enabled => true;
#else
        public static bool Enabled => false;
#endif
        public static string Id => Enabled ? "37.2.2-standard-260263-candidate1" : "37.0.0-local";
        public static int CthunWrath => Enabled ? 6 : 7;
        public static int CthunDomainHealth => Enabled ? 2 : 3;
        public static int CthunFanaticHealth => Enabled ? 2 : 3;
        public static int CthunMultiplier => Enabled ? 4 : 3;
        public static int DarkDeaconThreshold => Enabled ? 1 : 2;
    }
}
