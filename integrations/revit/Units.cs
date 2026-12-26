namespace OpenSeesStudio.Revit
{
    /// <summary>
    /// SI per Revit internal unit. Revit keeps lengths in feet and everything else in
    /// kilograms, feet and seconds, so a force is kg·ft/s² and a stress kg/(ft·s²)
    /// ("newtons per foot meter" in the API's own words).
    /// </summary>
    internal static class Si
    {
        public const double Length = 0.3048;
        public const double Area = Length * Length;
        public const double Inertia = Area * Area;
        public const double Force = Length;
        public const double Moment = Length * Length;
        public const double ForcePerLength = 1.0;
        public const double MomentPerLength = Length;
        public const double Pressure = 1.0 / Length;
        public const double Density = 1.0 / (Length * Length * Length);
        public const double Spring = 1.0;
        public const double RotationalSpring = Length * Length;
    }
}
