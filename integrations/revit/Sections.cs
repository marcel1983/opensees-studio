using System.Collections.Generic;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure.StructuralSections;

namespace OpenSeesStudio.Revit
{
    using Record = Dictionary<string, object>;

    /// <summary>A framing or column type: its name, its dimensions and Revit's own properties.</summary>
    internal static class Sections
    {
        public static Record Read(FamilySymbol symbol)
        {
            var record = new Record
            {
                ["id"] = symbol.UniqueId,
                ["name"] = symbol.Name,
                ["family"] = symbol.FamilyName
            };
            StructuralSection section = symbol.GetStructuralSection();
            Record shape = section == null ? null : Shape(section);
            shape = shape ?? FromParameters(symbol);
            if (shape != null) record["shape"] = shape;
            if (section != null)
            {
                Extractor.Positive(record, "A", section.SectionArea * Si.Area);
                Extractor.Positive(record, "I_strong", section.MomentOfInertiaStrongAxis * Si.Inertia);
                Extractor.Positive(record, "I_weak", section.MomentOfInertiaWeakAxis * Si.Inertia);
                Extractor.Positive(record, "J", section.TorsionalMomentOfInertia * Si.Inertia);
            }
            return record;
        }

        private static Record Shape(StructuralSection section)
        {
            switch (section)
            {
                case StructuralSectionIWelded i:
                    return Dimensions("I", i.WebHeight + i.TopFlangeThickness + i.BottomFlangeThickness,
                        i.TopFlangeWidth, i.WebThickness, i.TopFlangeThickness);
                case StructuralSectionGeneralR tube:
                    return Dimensions("pipe", tube.Diameter, 0.0, Wall(tube.WallDesignThickness, tube.WallNominalThickness), 0.0);
                case StructuralSectionGeneralH tube:
                    return Dimensions("tube", tube.Height, tube.Width, Wall(tube.WallDesignThickness, tube.WallNominalThickness), 0.0);
                case StructuralSectionHotRolled rolled:
                    string kind = Rolled(rolled.StructuralSectionGeneralShape);
                    return kind == null ? null
                        : Dimensions(kind, rolled.Height, rolled.Width, rolled.WebThickness, rolled.FlangeThickness);
                case StructuralSectionGeneralF flat:
                    return Dimensions("rectangle", flat.Height, flat.Width, 0.0, 0.0);
                case StructuralSectionConcreteRectangle concrete:
                    return Dimensions("rectangle", concrete.Height, concrete.Width, 0.0, 0.0);
                case StructuralSectionRound round:
                    return Dimensions("round", round.Diameter, 0.0, 0.0, 0.0);
                default:
                    return null;
            }
        }

        private static string Rolled(StructuralSectionGeneralShape shape)
        {
            switch (shape)
            {
                case StructuralSectionGeneralShape.GeneralI: return "I";
                case StructuralSectionGeneralShape.GeneralU: return "channel";
                case StructuralSectionGeneralShape.GeneralT: return "tee";
                case StructuralSectionGeneralShape.GeneralW: return "angle";
                default: return null;
            }
        }

        private static double Wall(double design, double nominal) => design > 0.0 ? design : nominal;

        /// <summary>
        /// The usual concrete families state no structural section, only their b and h.
        /// </summary>
        private static Record FromParameters(FamilySymbol symbol)
        {
            double b = Length(symbol, "b"), h = Length(symbol, "h");
            if (b > 0.0) return Dimensions("rectangle", h > 0.0 ? h : b, b, 0.0, 0.0);
            double diameter = Length(symbol, "Diameter");
            return diameter > 0.0 && symbol.StructuralMaterialType == Autodesk.Revit.DB.Structure.StructuralMaterialType.Concrete
                ? Dimensions("round", diameter, 0.0, 0.0, 0.0) : null;
        }

        private static double Length(Element symbol, string name)
        {
            Parameter parameter = symbol.LookupParameter(name);
            return parameter != null && parameter.StorageType == StorageType.Double ? parameter.AsDouble() : 0.0;
        }

        private static Record Dimensions(string kind, double d, double b, double tw, double tf)
        {
            if (d <= 0.0) return null;
            var shape = new Record { ["kind"] = kind, ["d"] = d * Si.Length };
            Extractor.Positive(shape, "b", b * Si.Length);
            Extractor.Positive(shape, "tw", tw * Si.Length);
            Extractor.Positive(shape, "tf", tf * Si.Length);
            return shape;
        }
    }
}
