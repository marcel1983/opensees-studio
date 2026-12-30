using System;
using System.Collections.Generic;
using System.Linq;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;
using RevitApplication = Autodesk.Revit.ApplicationServices.Application;

namespace OpenSeesStudio.Revit
{
    using Record = Dictionary<string, object>;

    /// <summary>
    /// Revit's analytical model as the records of an exchange file. The file's format and
    /// its conventions are in src/opensees_studio/core/revit_exchange.py.
    /// </summary>
    internal sealed class Extractor
    {
        private readonly Document _document;
        private readonly AnalyticalToPhysicalAssociationManager _associations;
        private readonly List<AnalyticalMember> _members;
        private readonly List<AnalyticalPanel> _panels;
        private readonly Dictionary<string, Record> _materials = new Dictionary<string, Record>();
        private readonly Dictionary<string, Record> _sections = new Dictionary<string, Record>();
        private readonly SortedDictionary<string, int> _counted = new SortedDictionary<string, int>();
        private int _loads;
        private int _supports;

        public Extractor(Document document)
        {
            _document = document;
            _associations = AnalyticalToPhysicalAssociationManager.GetAnalyticalToPhysicalAssociationManager(document);
            _members = All<AnalyticalMember>();
            _panels = All<AnalyticalPanel>();
        }

        public bool HasAnalyticalModel => _members.Count + _panels.Count > 0;

        /// <summary>What was found and could not be written, one line each.</summary>
        public List<string> Notes => _counted.Select(p => "Revit: " + p.Value + " × " + p.Key).ToList();

        public string Summary() => string.Format(
            App.Tr("{0} members, {1} panels, {2} supports, {3} loads.", "{0} barras, {1} paneles, {2} apoyos, {3} cargas."),
            _members.Count, _panels.Count, _supports, _loads);

        public Record Read(RevitApplication application)
        {
            List<object> members = _members.Select(Member).Where(r => r != null).ToList<object>();
            List<object> panels = _panels.Select(Panel).Where(r => r != null).ToList<object>();
            List<object> supports = All<BoundaryConditions>().Select(Support).Where(r => r != null).ToList<object>();
            List<object> points = Loads<PointLoad>(PointLoad);
            List<object> lines = Loads<LineLoad>(LineLoad);
            List<object> areas = Loads<AreaLoad>(AreaLoad);
            _supports = supports.Count;
            _loads = points.Count + lines.Count + areas.Count;
            int links = All<AnalyticalLink>().Count;
            if (links > 0) Count("rigid analytical link", links);

            return new Record
            {
                ["format"] = "opensees-studio-revit",
                ["version"] = 1,
                ["source"] = new Record
                {
                    ["application"] = application.VersionName,
                    ["document"] = _document.Title,
                    ["exported_at"] = DateTime.Now.ToString("yyyy-MM-dd HH:mm", System.Globalization.CultureInfo.InvariantCulture)
                },
                ["levels"] = All<Level>().Select(level => new Record
                {
                    ["id"] = level.UniqueId,
                    ["name"] = level.Name,
                    ["elevation"] = level.ProjectElevation * Si.Length
                }).ToList<object>(),
                ["materials"] = _materials.Values.ToList<object>(),
                ["sections"] = _sections.Values.ToList<object>(),
                ["members"] = members,
                ["panels"] = panels,
                ["supports"] = supports,
                ["load_cases"] = All<LoadCase>().OrderBy(c => c.Number).Select(Case).ToList<object>(),
                ["point_loads"] = points,
                ["line_loads"] = lines,
                ["area_loads"] = areas,
                ["combinations"] = All<LoadCombination>().Select(Combination).ToList<object>(),
                ["notes"] = Notes
            };
        }

        // ── members ──────────────────────────────────────────────────────────

        private Record Member(AnalyticalMember member)
        {
            List<XYZ> axis = Points(member.GetCurve());
            FamilySymbol symbol = _document.GetElement(member.SectionTypeId) as FamilySymbol;
            FamilyInstance physical = Physical(member) as FamilyInstance;
            var record = new Record
            {
                ["id"] = member.UniqueId,
                ["mark"] = Mark(physical) ?? Mark(member) ?? "",
                ["role"] = Role(member.StructuralRole, physical),
                ["axis"] = axis.Select(p => Vector(p, Si.Length)).ToList<object>()
            };
            string section = Section(symbol ?? physical?.Symbol);
            if (section != null) record["section"] = section;
            string material = Material(member.MaterialId) ?? Material(physical?.StructuralMaterialId);
            if (material != null) record["material"] = material;
            Transform frame = member.GetTransform();
            record["depth_direction"] = Vector(Depth(member, frame, physical), 1.0);
            record["releases"] = new Record
            {
                ["start"] = Releases(member, true),
                ["end"] = Releases(member, false)
            };
            // Not read by the import: what the direction above was worked out from.
            record["revit_axes"] = new List<object>
            {
                Vector(frame.BasisX, 1.0), Vector(frame.BasisY, 1.0), Vector(frame.BasisZ, 1.0)
            };
            record["revit_rotation"] = member.CrossSectionRotation;
            return record;
        }

        private static string Role(AnalyticalStructuralRole role, FamilyInstance physical)
        {
            if (physical != null && physical.StructuralType == StructuralType.Brace) return "brace";
            switch (role)
            {
                case AnalyticalStructuralRole.StructuralRoleColumn: return "column";
                case AnalyticalStructuralRole.StructuralRoleBeam:
                case AnalyticalStructuralRole.StructuralRoleGirder: return "beam";
                default: return "member";
            }
        }

        /// <summary>
        /// The global direction of the section's depth. It is the local z axis, which the
        /// cross-section rotation turns about the member. The API does not say whether
        /// GetTransform already includes that turn, so the drawn element decides: its own
        /// axes are the family's (depth along z of a beam, along y of a column).
        /// </summary>
        private XYZ Depth(AnalyticalMember member, Transform frame, FamilyInstance physical)
        {
            double rotation = member.CrossSectionRotation;
            XYZ as_given = frame.BasisZ;
            XYZ turned = Math.Abs(rotation) < 1e-9
                ? as_given
                : Transform.CreateRotation(frame.BasisX, rotation).OfVector(as_given);
            if (physical == null)
            {
                if (Math.Abs(rotation) >= 1e-9) Count("turned member with no drawn element: check how its section stands");
                return turned;
            }
            Transform drawn = physical.GetTransform();
            XYZ depth = physical.StructuralType == StructuralType.Column ? drawn.BasisY : drawn.BasisZ;
            if (Aligned(depth, turned)) return turned;
            if (Aligned(depth, as_given)) return as_given;
            XYZ across = depth - frame.BasisX * depth.DotProduct(frame.BasisX);
            if (across.GetLength() < 0.1) return turned;
            Count("member whose section does not stand like its drawn element: the drawn one was used");
            return across.Normalize();
        }

        private static bool Aligned(XYZ a, XYZ b) =>
            Math.Abs(a.Normalize().DotProduct(b.Normalize())) > Math.Cos(Math.PI / 180.0);

        private static List<string> Releases(AnalyticalMember member, bool start)
        {
            var released = new List<string>();
            ReleaseType type = member.GetReleaseType(start);
            if (type == ReleaseType.Fixed) return released;
            ReleaseConditions conditions = member.GetReleaseConditions().FirstOrDefault(c => c.Start == start);
            bool pinned = type == ReleaseType.Pinned;
            bool bending = pinned || type == ReleaseType.BendingMoment;
            if (conditions == null)
            {
                if (pinned) released.Add("torsion");
                if (bending) released.AddRange(new[] { "strong", "weak" });
                return released;
            }
            if (conditions.Fx) released.Add("axial");
            if (conditions.Fy || conditions.Fz) released.Add("shear");
            if (conditions.Mx) released.Add("torsion");
            if (conditions.My) released.Add("strong");
            if (conditions.Mz) released.Add("weak");
            return released;
        }

        // ── panels ───────────────────────────────────────────────────────────

        private Record Panel(AnalyticalPanel panel)
        {
            List<XYZ> contour = Ring(panel.GetOuterContour());
            if (contour.Count < 3)
            {
                Count("panel without a contour");
                return null;
            }
            Element physical = Physical(panel);
            var openings = new List<object>();
            foreach (ElementId id in panel.GetAnalyticalOpeningsIds())
            {
                if (_document.GetElement(id) is AnalyticalOpening opening)
                    openings.Add(RingRecord(Ring(opening.GetOuterContour())));
            }
            var record = new Record
            {
                ["id"] = panel.UniqueId,
                ["mark"] = Mark(physical) ?? Mark(panel) ?? "",
                ["role"] = panel.StructuralRole == AnalyticalStructuralRole.StructuralRoleFloor ? "floor"
                    : panel.StructuralRole == AnalyticalStructuralRole.StructuralRoleWall ? "wall" : "panel",
                ["contour"] = RingRecord(contour),
                ["openings"] = openings
            };
            if (panel.Thickness > 0.0) record["thickness"] = panel.Thickness * Si.Length;
            string material = Material(panel.MaterialId);
            if (material != null) record["material"] = material;
            return record;
        }

        // ── supports ─────────────────────────────────────────────────────────

        private Record Support(BoundaryConditions support)
        {
            List<XYZ> points;
            bool line = false;
            switch (support.GetBoundaryConditionsType())
            {
                case BoundaryConditionsType.Point:
                    points = new List<XYZ> { support.Point };
                    break;
                case BoundaryConditionsType.Line:
                    line = true;
                    Curve curve = support.GetCurve();
                    if (!(curve is Line))
                    {
                        Count("support along a curve");
                        return null;
                    }
                    points = Points(curve);
                    break;
                default:
                    Count("area support");
                    return null;
            }
            var fixity = new List<object>
            {
                Fixity(support, BuiltInParameter.BOUNDARY_DIRECTION_X, line ? BuiltInParameter.BOUNDARY_LINEAR_RESTRAINT_X : BuiltInParameter.BOUNDARY_RESTRAINT_X, Si.Spring),
                Fixity(support, BuiltInParameter.BOUNDARY_DIRECTION_Y, line ? BuiltInParameter.BOUNDARY_LINEAR_RESTRAINT_Y : BuiltInParameter.BOUNDARY_RESTRAINT_Y, Si.Spring),
                Fixity(support, BuiltInParameter.BOUNDARY_DIRECTION_Z, line ? BuiltInParameter.BOUNDARY_LINEAR_RESTRAINT_Z : BuiltInParameter.BOUNDARY_RESTRAINT_Z, Si.Spring),
                Fixity(support, BuiltInParameter.BOUNDARY_DIRECTION_ROT_X, line ? BuiltInParameter.BOUNDARY_LINEAR_RESTRAINT_ROT_X : BuiltInParameter.BOUNDARY_RESTRAINT_ROT_X, Si.RotationalSpring),
                line ? "free" : Fixity(support, BuiltInParameter.BOUNDARY_DIRECTION_ROT_Y, BuiltInParameter.BOUNDARY_RESTRAINT_ROT_Y, Si.RotationalSpring),
                line ? "free" : Fixity(support, BuiltInParameter.BOUNDARY_DIRECTION_ROT_Z, BuiltInParameter.BOUNDARY_RESTRAINT_ROT_Z, Si.RotationalSpring)
            };
            Transform axes = support.GetDegreesOfFreedomCoordinateSystem();
            return new Record
            {
                ["id"] = support.UniqueId,
                ["points"] = points.Select(p => Vector(p, Si.Length)).ToList<object>(),
                ["fixity"] = fixity,
                ["axes"] = new List<object>
                {
                    Vector(axes.BasisX, 1.0), Vector(axes.BasisY, 1.0), Vector(axes.BasisZ, 1.0)
                }
            };
        }

        private object Fixity(Element support, BuiltInParameter state, BuiltInParameter spring, double scale)
        {
            Parameter parameter = support.get_Parameter(state);
            if (parameter == null || parameter.StorageType != StorageType.Integer)
            {
                Count("support direction Revit gives no state for: taken as free");
                return "free";
            }
            switch ((TranslationRotationValue)parameter.AsInteger())
            {
                case TranslationRotationValue.Fixed: return "fixed";
                case TranslationRotationValue.Release: return "free";
                default:
                    double stiffness = (support.get_Parameter(spring)?.AsDouble() ?? 0.0) * scale;
                    return stiffness > 0.0 ? (object)stiffness : "free";
            }
        }

        // ── loads ────────────────────────────────────────────────────────────

        private Record Case(LoadCase loadCase) => new Record
        {
            ["id"] = loadCase.UniqueId,
            ["name"] = loadCase.Name,
            ["nature"] = Nature(loadCase.SubcategoryId)
        };

        private static string Nature(ElementId subcategory)
        {
#if REVIT2023
            var category = (BuiltInCategory)subcategory.IntegerValue;
#else
            var category = (BuiltInCategory)subcategory.Value;
#endif
            switch (category)
            {
                case BuiltInCategory.OST_LoadCasesDead: return "dead";
                case BuiltInCategory.OST_LoadCasesLive: return "live";
                case BuiltInCategory.OST_LoadCasesRoofLive: return "roof live";
                case BuiltInCategory.OST_LoadCasesWind: return "wind";
                case BuiltInCategory.OST_LoadCasesSnow: return "snow";
                case BuiltInCategory.OST_LoadCasesSeismic: return "seismic";
                case BuiltInCategory.OST_LoadCasesTemperature: return "temperature";
                case BuiltInCategory.OST_LoadCasesAccidental: return "accidental";
                default: return "";
            }
        }

        private Record Combination(LoadCombination combination) => new Record
        {
            ["id"] = combination.UniqueId,
            ["name"] = combination.Name,
            ["envelope"] = combination.Type == LoadCombinationType.Envelope,
            ["terms"] = combination.GetComponents()
                .Select(c => new { c.Factor, Element = _document.GetElement(c.LoadCaseOrCombinationId) })
                .Where(c => c.Element != null)
                .Select(c => new Record { ["ref"] = c.Element.UniqueId, ["factor"] = c.Factor })
                .ToList<object>()
        };

        private List<object> Loads<T>(Func<T, Transform, Record> write) where T : LoadBase
        {
            var records = new List<object>();
            foreach (T load in All<T>())
            {
                if (load.IsReaction)
                {
                    Count("load that is a reaction of another analysis");
                    continue;
                }
                Element loadCase = _document.GetElement(load.LoadCaseId);
                Transform axes = LoadAxes(load);
                Record record = loadCase == null || axes == null ? null : write(load, axes);
                if (record == null)
                {
                    Count("load without a case, axes or a shape that can be written");
                    continue;
                }
                record["id"] = load.UniqueId;
                record["case"] = loadCase.UniqueId;
                Element host = load.IsHosted ? _document.GetElement(load.HostElementId) : null;
                if (host != null) record["host"] = host.UniqueId;
                records.Add(record);
            }
            return records;
        }

        /// <summary>The axes a load's vectors are given in.</summary>
        private Transform LoadAxes(LoadBase load)
        {
            switch (load.OrientTo)
            {
                case LoadOrientTo.Project:
                    return Transform.Identity;
                case LoadOrientTo.HostLocalCoordinateSystem:
                    return (_document.GetElement(load.HostElementId) as AnalyticalElement)?.GetTransform();
                default:
                    Plane plane = (_document.GetElement(load.WorkPlaneId) as SketchPlane)?.GetPlane();
                    if (plane == null) return null;
                    Transform axes = Transform.Identity;
                    axes.BasisX = plane.XVec;
                    axes.BasisY = plane.YVec;
                    axes.BasisZ = plane.Normal;
                    return axes;
            }
        }

        private static Record PointLoad(PointLoad load, Transform axes) => new Record
        {
            ["point"] = Vector(load.Point, Si.Length),
            ["force"] = Vector(axes.OfVector(load.ForceVector), Si.Force),
            ["moment"] = Vector(axes.OfVector(load.MomentVector), Si.Moment)
        };

        private Record LineLoad(LineLoad load, Transform axes)
        {
            Curve curve = load.GetCurve();
            if (!(curve is Line)) return null;
            return new Record
            {
                ["start"] = Vector(curve.GetEndPoint(0), Si.Length),
                ["end"] = Vector(curve.GetEndPoint(1), Si.Length),
                ["force_start"] = Vector(axes.OfVector(load.ForceVector1), Si.ForcePerLength),
                ["force_end"] = Vector(axes.OfVector(load.IsUniform ? load.ForceVector1 : load.ForceVector2), Si.ForcePerLength),
                ["moment_start"] = Vector(axes.OfVector(load.MomentVector1), Si.MomentPerLength),
                ["moment_end"] = Vector(axes.OfVector(load.IsUniform ? load.MomentVector1 : load.MomentVector2), Si.MomentPerLength),
                ["projected"] = load.OrientTo == LoadOrientTo.Project && load.IsProjected
            };
        }

        private Record AreaLoad(AreaLoad load, Transform axes)
        {
            List<List<XYZ>> rings = load.GetLoops().Select(Ring).Where(r => r.Count >= 3).ToList();
            if (rings.Count == 0) return null;
            List<XYZ> outer = rings.OrderByDescending(RingArea).First();
            XYZ force = load.ForceVector1;
            if (load.NumRefPoints > 1)
            {
                var vectors = new List<XYZ> { load.ForceVector1, load.ForceVector2 };
                if (load.NumRefPoints > 2) vectors.Add(load.ForceVector3);
                if (vectors.Any(v => !v.IsAlmostEqualTo(force)))
                {
                    Count("area load that varies: its mean value was written");
                    force = vectors.Aggregate(XYZ.Zero, (sum, v) => sum + v) / vectors.Count;
                }
            }
            return new Record
            {
                ["force"] = Vector(axes.OfVector(force), Si.Pressure),
                ["contour"] = RingRecord(outer),
                ["openings"] = rings.Where(r => r != outer).Select(RingRecord).ToList<object>(),
                ["projected"] = load.OrientTo == LoadOrientTo.Project && load.IsProjected
            };
        }

        // ── materials and sections ───────────────────────────────────────────

        private string Material(ElementId id)
        {
            if (id == null || id == ElementId.InvalidElementId) return null;
            if (!(_document.GetElement(id) is Material material)) return null;
            if (_materials.ContainsKey(material.UniqueId)) return material.UniqueId;
            var record = new Record { ["id"] = material.UniqueId, ["name"] = material.Name, ["kind"] = "other" };
            StructuralAsset asset = (_document.GetElement(material.StructuralAssetId) as PropertySetElement)?.GetStructuralAsset();
            if (asset == null)
            {
                Count("material without structural properties");
            }
            else
            {
                bool concrete = asset.StructuralAssetClass == StructuralAssetClass.Concrete;
                bool metal = asset.StructuralAssetClass == StructuralAssetClass.Metal;
                double density = asset.Density * Si.Density;
                // Aluminium is a metal too, and no steel is lighter than this.
                bool steel = metal && (density <= 0.0 || density > 7000.0);
                record["kind"] = concrete ? "concrete" : steel ? "steel" : "other";
                Positive(record, "E", asset.YoungModulus.X * Si.Pressure);
                Positive(record, "G", asset.ShearModulus.X * Si.Pressure);
                double nu = asset.PoissonRatio.X;
                if (nu > 0.0 && nu < 0.5) record["nu"] = nu;
                Positive(record, "density", density);
                if (metal)
                {
                    Positive(record, "fy", asset.MinimumYieldStress * Si.Pressure);
                    Positive(record, "fu", asset.MinimumTensileStrength * Si.Pressure);
                }
                if (concrete) Positive(record, "fc", asset.ConcreteCompression * Si.Pressure);
            }
            _materials[material.UniqueId] = record;
            return material.UniqueId;
        }

        private string Section(FamilySymbol symbol)
        {
            if (symbol == null) return null;
            if (!_sections.ContainsKey(symbol.UniqueId))
                _sections[symbol.UniqueId] = Sections.Read(symbol);
            return symbol.UniqueId;
        }

        internal static void Positive(Record record, string key, double value)
        {
            if (value > 0.0 && !double.IsInfinity(value)) record[key] = value;
        }

        // ── geometry ─────────────────────────────────────────────────────────

        private static List<object> Vector(XYZ v, double scale) =>
            new List<object> { v.X * scale, v.Y * scale, v.Z * scale };

        private static List<object> RingRecord(List<XYZ> ring) =>
            ring.Select(p => Vector(p, Si.Length)).ToList<object>();

        /// <summary>A curve's ends, or the vertices of its chords when it is not straight.</summary>
        private static List<XYZ> Points(Curve curve) =>
            curve is Line ? new List<XYZ> { curve.GetEndPoint(0), curve.GetEndPoint(1) } : curve.Tessellate().ToList();

        private static List<XYZ> Ring(CurveLoop loop)
        {
            var ring = new List<XYZ>();
            foreach (Curve curve in loop)
            {
                List<XYZ> points = Points(curve);
                ring.AddRange(points.Take(points.Count - 1));
            }
            return ring;
        }

        private static double RingArea(List<XYZ> ring)
        {
            XYZ sum = XYZ.Zero;
            for (int k = 1; k + 1 < ring.Count; k++)
                sum += (ring[k] - ring[0]).CrossProduct(ring[k + 1] - ring[0]);
            return sum.GetLength() / 2.0;
        }

        // ── Revit ────────────────────────────────────────────────────────────

        private List<T> All<T>() where T : Element =>
            new FilteredElementCollector(_document).OfClass(typeof(T)).Cast<T>().ToList();

        private Element Physical(AnalyticalElement analytical) =>
            _document.GetElement(_associations.GetAssociatedElementId(analytical.Id));

        private static string Mark(Element element)
        {
            string mark = element?.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)?.AsString();
            return string.IsNullOrWhiteSpace(mark) ? null : mark.Trim();
        }

        private void Count(string what, int times = 1)
        {
            _counted.TryGetValue(what, out int before);
            _counted[what] = before + times;
        }
    }
}
