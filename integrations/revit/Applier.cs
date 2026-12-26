using System;
using System.Collections.Generic;
using System.Linq;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;

namespace OpenSeesStudio.Revit
{
    /// <summary>
    /// Makes in the Revit model the changes of a file. Each member is done whole or not at
    /// all, and what could not be done is said; nothing is moved nor deleted.
    /// Needs an open transaction.
    /// </summary>
    internal sealed class Applier
    {
        private const double SameEnd = 0.01 / Si.Length; // 10 mm: a member is already there

        private static readonly string[] OneSided = { "tee", "channel", "angle" };

        private readonly Document _document;
        private readonly ChangesFile _file;
        private readonly AnalyticalToPhysicalAssociationManager _associations;
        private readonly Dictionary<string, SectionRecord> _sections = new Dictionary<string, SectionRecord>();

        public Applier(Document document, ChangesFile file)
        {
            _document = document;
            _file = file;
            _associations = AnalyticalToPhysicalAssociationManager.GetAnalyticalToPhysicalAssociationManager(document);
            foreach (SectionRecord section in ChangesFile.Or(file.Sections)) _sections[section.Id] = section;
        }

        public int Changed { get; private set; }

        public int Added { get; private set; }

        public int AlreadyThere { get; private set; }

        /// <summary>What was not done, or was done with something to check.</summary>
        public List<string> Notes { get; } = new List<string>();

        public void Run()
        {
            foreach (SectionChangeRecord change in ChangesFile.Or(_file.SectionChanges))
                Try(change.Label, () => ChangeSection(change));
            List<AnalyticalMember> present = new FilteredElementCollector(_document)
                .OfClass(typeof(AnalyticalMember)).Cast<AnalyticalMember>().ToList();
            foreach (MemberRecord member in ChangesFile.Or(_file.NewMembers))
            {
                string label = string.IsNullOrEmpty(member.Mark) ? App.Tr("New member", "Barra nueva") : member.Mark;
                Try(label, () => Add(label, member, present));
            }
        }

        /// <summary>One member: when something fails, nothing of it stays.</summary>
        private void Try(string label, Func<bool> action)
        {
            using (var step = new SubTransaction(_document))
            {
                step.Start();
                try
                {
                    if (action()) step.Commit();
                    else step.RollBack();
                }
                catch (Exception exception) when (
                    exception is Autodesk.Revit.Exceptions.ApplicationException || exception is ChangeException)
                {
                    if (step.HasStarted() && !step.HasEnded()) step.RollBack();
                    Notes.Add(label + ": " + exception.Message);
                }
            }
        }

        // ── sections ─────────────────────────────────────────────────────────

        private bool ChangeSection(SectionChangeRecord change)
        {
            if (!(_document.GetElement(change.Member) is AnalyticalMember member))
                throw new ChangeException(App.Tr(
                    "it is no longer in this model.", "ya no está en este modelo."));
            var physical = _document.GetElement(_associations.GetAssociatedElementId(member.Id)) as FamilyInstance;
            FamilySymbol present = _document.GetElement(member.SectionTypeId) as FamilySymbol ?? physical?.Symbol;
            SectionRecord target = Target(change.Section);
            bool drawn_too = physical == null || Same(physical.Symbol.Name, target.Name);
            if (present != null && Same(present.Name, target.Name) && drawn_too)
            {
                AlreadyThere++;
                return false;
            }
            if (present != null && !Same(present.Name, change.Was) && !Same(present.Name, target.Name))
                throw new ChangeException(string.Format(App.Tr(
                    "in Revit it is now {0} and not {1}, so it was left as it is ({2} in OpenSees Studio).",
                    "en Revit ahora es {0} y no {1}, así que quedó como está ({2} en OpenSees Studio)."),
                    present.Name, change.Was, target.Name));
            // The drawn element takes only types of its own category.
            FamilySymbol model = physical?.Symbol ?? present;
            FamilySymbol symbol = Find(target, model, model == null ? Framing : BuiltIn(model));
            member.SectionTypeId = symbol.Id;
            if (physical != null) physical.Symbol = symbol;
            Changed++;
            return true;
        }

        private SectionRecord Target(string id)
        {
            if (id != null && _sections.TryGetValue(id, out SectionRecord section)) return section;
            throw new ChangeException(App.Tr("the file does not say its section.", "el archivo no dice su sección."));
        }

        private const BuiltInCategory Framing = BuiltInCategory.OST_StructuralFraming;
        private const BuiltInCategory Columns = BuiltInCategory.OST_StructuralColumns;

        private BuiltInCategory BuiltIn(FamilySymbol symbol) =>
            Types(Columns).Any(s => s.Id == symbol.Id) ? Columns : Framing;

        private List<FamilySymbol> Types(BuiltInCategory category) =>
            new FilteredElementCollector(_document).OfCategory(category).OfClass(typeof(FamilySymbol))
                .Cast<FamilySymbol>().ToList();

        /// <summary>
        /// The type of a category that is this section: the one it came from, one with its
        /// name (of the present family when several have it), or a copy of a type of
        /// rectangular concrete or timber with other dimensions.
        /// </summary>
        private FamilySymbol Find(SectionRecord section, FamilySymbol present, BuiltInCategory category)
        {
            List<FamilySymbol> types = Types(category);
            FamilySymbol found = types.FirstOrDefault(s => s.UniqueId == section.TypeId && Same(s.Name, section.Name))
                ?? types.Where(s => Same(s.Name, section.Name))
                    .OrderByDescending(s => present != null && s.FamilyName == present.FamilyName)
                    .FirstOrDefault();
            if (found == null) found = Copy(section, present, types);
            if (found == null)
                throw new ChangeException(string.Format(App.Tr(
                    "there is no type {0} in this model. Load its family and bring the file again.",
                    "no hay un tipo {0} en este modelo. Cargue su familia y traiga de nuevo el archivo."),
                    section.Name));
            if (!found.IsActive)
            {
                found.Activate();
                _document.Regenerate();
            }
            CheckDepth(section, found);
            return found;
        }

        private FamilySymbol Copy(SectionRecord section, FamilySymbol present, List<FamilySymbol> types)
        {
            if (section.Shape == null || section.Shape.Kind != "rectangle" || section.Shape.Width <= 0.0) return null;
            // A copy is made only of what is a rectangle with b and h: a steel family may
            // have a "b" and an "h" too.
            FamilySymbol model = present != null && IsRectangle(present) ? present
                : present == null ? types.FirstOrDefault(IsRectangle) : null;
            if (model == null) return null;
            var copy = (FamilySymbol)model.Duplicate(section.Name);
            copy.LookupParameter("b").Set(section.Shape.Width / Si.Length);
            copy.LookupParameter("h").Set(section.Shape.Depth / Si.Length);
            Notes.Add(string.Format(App.Tr("Type {0} was made from {1}.", "Se creó el tipo {0} a partir de {1}."),
                section.Name, model.Name));
            return copy;
        }

        private static bool IsRectangle(FamilySymbol symbol)
        {
            StructuralMaterialType material = symbol.StructuralMaterialType;
            return (material == StructuralMaterialType.Concrete || material == StructuralMaterialType.PrecastConcrete
                    || material == StructuralMaterialType.Wood)
                && Writable(symbol, "b") && Writable(symbol, "h");
        }

        private static bool Writable(Element symbol, string name)
        {
            Parameter parameter = symbol.LookupParameter(name);
            return parameter != null && !parameter.IsReadOnly && parameter.StorageType == StorageType.Double;
        }

        /// <summary>Two sections may share a name and not be the same.</summary>
        private void CheckDepth(SectionRecord section, FamilySymbol symbol)
        {
            if (section.Shape == null || !(Sections.Read(symbol).TryGetValue("shape", out object value))) return;
            double there = (double)((Dictionary<string, object>)value)["d"];
            if (Math.Abs(there - section.Shape.Depth) <= 0.03 * section.Shape.Depth) return;
            string note = string.Format(App.Tr(
                "Check type {0}: its depth is {1:0} mm in Revit and {2:0} mm in OpenSees Studio.",
                "Revise el tipo {0}: su altura es {1:0} mm en Revit y {2:0} mm en OpenSees Studio."),
                symbol.Name, there * 1000.0, section.Shape.Depth * 1000.0);
            if (!Notes.Contains(note)) Notes.Add(note);
        }

        private static bool Same(string a, string b) => Plain(a) == Plain(b);

        private static string Plain(string name) =>
            new string((name ?? "").Where(c => !char.IsWhiteSpace(c)).ToArray()).ToUpperInvariant().Replace('×', 'X');

        // ── new members ──────────────────────────────────────────────────────

        private bool Add(string label, MemberRecord record, List<AnalyticalMember> present)
        {
            if (record.Axis == null || record.Axis.Count != 2 || record.Axis.Any(p => p == null || p.Count != 3))
                throw new ChangeException(App.Tr("the file does not say where it is.", "el archivo no dice dónde está."));
            XYZ start = Point(record.Axis[0], Si.Length), end = Point(record.Axis[1], Si.Length);
            if (present.Any(m => Joins(m.GetCurve(), start, end)))
            {
                AlreadyThere++;
                return false;
            }
            AnalyticalMember member = AnalyticalMember.Create(_document, Line.CreateBound(start, end));
            bool column = record.Role == "column";
            member.StructuralRole = column ? AnalyticalStructuralRole.StructuralRoleColumn
                : record.Role == "beam" ? AnalyticalStructuralRole.StructuralRoleBeam
                : AnalyticalStructuralRole.StructuralRoleMember;
            if (record.Material != null && _document.GetElement(record.Material) is Material material)
                member.MaterialId = material.Id;
            try
            {
                member.SectionTypeId = Find(Target(record.Section), null, column ? Columns : Framing).Id;
            }
            catch (ChangeException exception)
            {
                Notes.Add(label + App.Tr(": added without a section, ", ": agregada sin sección, ") + exception.Message);
            }
            _sections.TryGetValue(record.Section ?? "", out SectionRecord section);
            Turn(member, record.DepthDirection, section?.Shape);
            Release(member, true, record.Releases?.Start);
            Release(member, false, record.Releases?.End);
            Added++;
            return true;
        }

        private static bool Joins(Curve curve, XYZ a, XYZ b)
        {
            if (!(curve is Line)) return false;
            XYZ p = curve.GetEndPoint(0), q = curve.GetEndPoint(1);
            return (p.DistanceTo(a) < SameEnd && q.DistanceTo(b) < SameEnd)
                || (p.DistanceTo(b) < SameEnd && q.DistanceTo(a) < SameEnd);
        }

        /// <summary>
        /// Turns the section until its depth, the local z axis, is where the file says: the
        /// same reading the export makes of a member with no drawn element.
        /// </summary>
        private void Turn(AnalyticalMember member, List<double> direction, ShapeRecord shape)
        {
            if (direction == null || direction.Count != 3) return;
            _document.Regenerate();
            Transform frame = member.GetTransform();
            XYZ depth = Point(direction, 1.0);
            double angle = Math.Atan2(-depth.DotProduct(frame.BasisY), depth.DotProduct(frame.BasisZ));
            // Upside down is the same section, but for a tee, a channel or an angle.
            if (!OneSided.Contains(shape?.Kind)) angle -= Math.PI * Math.Round(angle / Math.PI);
            if (Math.Abs(angle) > 1e-6) member.CrossSectionRotation = angle;
        }

        private static void Release(AnalyticalMember member, bool start, List<string> released)
        {
            if (released == null || released.Count == 0) return;
            member.SetReleaseType(start, ReleaseType.UserDefined);
            member.SetReleaseConditions(new ReleaseConditions(
                start, false, false, false,
                released.Contains("torsion"), released.Contains("strong"), released.Contains("weak")));
        }

        private static XYZ Point(List<double> p, double scale) => new XYZ(p[0] / scale, p[1] / scale, p[2] / scale);

        /// <summary>A change that cannot be made, with the reason to show.</summary>
        private sealed class ChangeException : Exception
        {
            public ChangeException(string message) : base(message)
            {
            }
        }
    }
}
