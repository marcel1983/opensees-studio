using System.Collections.Generic;
using System.IO;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;

namespace OpenSeesStudio.Revit
{
    /// <summary>
    /// The file OpenSees Studio writes with what changed there. Its format and conventions
    /// are in src/opensees_studio/core/revit_changes.py: SI units and global axes. A list
    /// that is not in the file stays null: read it through <c>Or</c>.
    /// </summary>
    [DataContract]
    internal sealed class ChangesFile
    {
        public const string Format = "opensees-studio-revit-changes";
        public const int Version = 1;

        [DataMember(Name = "format")] public string FormatName { get; set; }
        [DataMember(Name = "version")] public int FormatVersion { get; set; }
        [DataMember(Name = "document")] public string Document { get; set; }
        [DataMember(Name = "sections")] public List<SectionRecord> Sections { get; set; }
        [DataMember(Name = "section_changes")] public List<SectionChangeRecord> SectionChanges { get; set; }
        [DataMember(Name = "new_members")] public List<MemberRecord> NewMembers { get; set; }
        [DataMember(Name = "moved")] public List<string> Moved { get; set; }
        [DataMember(Name = "deleted")] public List<string> Deleted { get; set; }
        [DataMember(Name = "not_written")] public List<string> NotWritten { get; set; }

        /// <summary>The file, or an exception whose message can be shown.</summary>
        public static ChangesFile Read(string path)
        {
            ChangesFile file = null;
            try
            {
                using (FileStream stream = File.OpenRead(path))
                    file = new DataContractJsonSerializer(typeof(ChangesFile)).ReadObject(stream) as ChangesFile;
            }
            catch (SerializationException)
            {
                // Not JSON, or not of this shape: said below.
            }
            if (file == null || file.FormatName != Format)
                throw new InvalidDataException(App.Tr(
                    "This is not a file of changes from OpenSees Studio.",
                    "Este no es un archivo de cambios de OpenSees Studio."));
            if (file.FormatVersion > Version)
                throw new InvalidDataException(App.Tr(
                    "The file was written by a newer OpenSees Studio. Update this add-in.",
                    "El archivo lo escribió un OpenSees Studio más nuevo. Actualice este complemento."));
            return file;
        }

        public static List<T> Or<T>(List<T> list) => list ?? new List<T>();
    }

    [DataContract]
    internal sealed class SectionRecord
    {
        [DataMember(Name = "id")] public string Id { get; set; }
        [DataMember(Name = "name")] public string Name { get; set; }
        [DataMember(Name = "type_id")] public string TypeId { get; set; }
        [DataMember(Name = "shape")] public ShapeRecord Shape { get; set; }
    }

    [DataContract]
    internal sealed class ShapeRecord
    {
        [DataMember(Name = "kind")] public string Kind { get; set; }
        [DataMember(Name = "d")] public double Depth { get; set; }
        [DataMember(Name = "b")] public double Width { get; set; }
    }

    [DataContract]
    internal sealed class SectionChangeRecord
    {
        [DataMember(Name = "member")] public string Member { get; set; }
        [DataMember(Name = "label")] public string Label { get; set; }
        [DataMember(Name = "was")] public string Was { get; set; }
        [DataMember(Name = "section")] public string Section { get; set; }
    }

    [DataContract]
    internal sealed class MemberRecord
    {
        [DataMember(Name = "mark")] public string Mark { get; set; }
        [DataMember(Name = "role")] public string Role { get; set; }
        [DataMember(Name = "axis")] public List<List<double>> Axis { get; set; }
        [DataMember(Name = "section")] public string Section { get; set; }
        [DataMember(Name = "material")] public string Material { get; set; }
        [DataMember(Name = "depth_direction")] public List<double> DepthDirection { get; set; }
        [DataMember(Name = "releases")] public ReleasesRecord Releases { get; set; }
    }

    [DataContract]
    internal sealed class ReleasesRecord
    {
        [DataMember(Name = "start")] public List<string> Start { get; set; }
        [DataMember(Name = "end")] public List<string> End { get; set; }
    }
}
