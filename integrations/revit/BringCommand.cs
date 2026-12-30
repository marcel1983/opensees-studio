using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace OpenSeesStudio.Revit
{
    /// <summary>
    /// Brings the changes made in OpenSees Studio into the open model: asks first, and one
    /// Undo of Revit takes them all back.
    /// </summary>
    [Transaction(TransactionMode.Manual)]
    public class BringCommand : IExternalCommand
    {
        private const string Title = "OpenSees Studio";

        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            Document document = data.Application.ActiveUIDocument?.Document;
            if (document == null || document.IsFamilyDocument || document.IsReadOnly)
            {
                message = App.Tr("Open a project that can be changed first.", "Abra primero un proyecto que se pueda modificar.");
                return Result.Failed;
            }
            var dialog = new FileOpenDialog("OpenSees Studio (*.oschanges)|*.oschanges")
            {
                Title = App.Tr("Changes from OpenSees Studio", "Cambios de OpenSees Studio")
            };
            if (dialog.Show() != ItemSelectionDialogResult.Confirmed) return Result.Cancelled;
            ChangesFile file;
            try
            {
                file = ChangesFile.Read(ModelPathUtils.ConvertModelPathToUserVisiblePath(dialog.GetSelectedModelPath()));
            }
            catch (Exception exception) when (exception is IOException || exception is InvalidDataException
                || exception is UnauthorizedAccessException)
            {
                message = exception.Message;
                return Result.Failed;
            }

            List<SectionChangeRecord> sections = ChangesFile.Or(file.SectionChanges);
            List<MemberRecord> added = ChangesFile.Or(file.NewMembers);
            if (sections.Count + added.Count == 0)
            {
                Show(App.Tr("There is nothing to change here", "No hay nada que cambiar acá"), "", ByHand(file));
                return Result.Cancelled;
            }
            if (!Confirm(document, file, sections, added)) return Result.Cancelled;

            var applier = new Applier(document, file);
            using (var transaction = new Transaction(document, App.Tr("Changes from OpenSees Studio", "Cambios de OpenSees Studio")))
            {
                transaction.Start();
                applier.Run();
                if (transaction.Commit() != TransactionStatus.Committed)
                {
                    message = App.Tr("Revit did not accept the changes: the model is as it was.",
                        "Revit no aceptó los cambios: el modelo quedó como estaba.");
                    return Result.Failed;
                }
            }
            string content = string.Format(App.Tr(
                "{0} sections changed, {1} members added, {2} already as in the file.",
                "{0} secciones cambiadas, {1} barras agregadas, {2} ya estaban como en el archivo."),
                applier.Changed, applier.Added, applier.AlreadyThere);
            if (applier.Added > 0)
                content += "\n\n" + App.Tr(
                    "The new members are analytical only: draw their elements with Analyze → Analytical Automation.",
                    "Las barras nuevas son solo analíticas: dibuje sus elementos con Analizar → Automatización analítica.");
            List<string> details = applier.Notes.Concat(ByHand(file)).ToList();
            if (details.Count > 0)
                content += "\n\n" + App.Tr("See the details for what is left to do or to check.",
                    "Vea en los detalles lo que queda por hacer o revisar.");
            Show(App.Tr("Changes brought in", "Cambios incorporados"), content, details);
            return Result.Succeeded;
        }

        private static bool Confirm(Document document, ChangesFile file, List<SectionChangeRecord> sections, List<MemberRecord> added)
        {
            Dictionary<string, string> names = ChangesFile.Or(file.Sections)
                .GroupBy(s => s.Id).ToDictionary(g => g.Key, g => g.First().Name);
            string content = string.Format(App.Tr(
                "{0} sections to change and {1} members to add. The drawn elements take the new section too.",
                "{0} secciones para cambiar y {1} barras para agregar. Los elementos dibujados también toman la sección nueva."),
                sections.Count, added.Count);
            if (!string.IsNullOrEmpty(file.Document) && file.Document != document.Title)
                content += "\n\n" + string.Format(App.Tr(
                    "Careful: the file is of {0}, and this model is {1}.",
                    "Cuidado: el archivo es de {0}, y este modelo es {1}."), file.Document, document.Title);
            var ask = new TaskDialog(Title)
            {
                MainInstruction = App.Tr("Bring these changes into the model?", "¿Incorporar estos cambios al modelo?"),
                MainContent = content,
                CommonButtons = TaskDialogCommonButtons.Yes | TaskDialogCommonButtons.No,
                DefaultButton = TaskDialogResult.No,
                ExpandedContent = string.Join("\n", sections.Select(c =>
                    c.Label + ": " + c.Was + " → " + (c.Section != null && names.TryGetValue(c.Section, out string name) ? name : "?")))
            };
            return ask.Show() == TaskDialogResult.Yes;
        }

        /// <summary>What the file only tells about.</summary>
        private static List<string> ByHand(ChangesFile file)
        {
            var lines = new List<string>();
            void List(string english, string spanish, List<string> labels)
            {
                if (ChangesFile.Or(labels).Count > 0) lines.Add(App.Tr(english, spanish) + string.Join(", ", labels));
            }
            List("Moved in OpenSees Studio, move them here by hand: ", "Movidas en OpenSees Studio, muévalas acá a mano: ", file.Moved);
            List("Deleted in OpenSees Studio, delete them here by hand: ", "Borradas en OpenSees Studio, bórrelas acá a mano: ", file.Deleted);
            List("Changed in a way the file cannot say: ", "Cambiadas de un modo que el archivo no puede decir: ", file.NotWritten);
            return lines;
        }

        private static void Show(string instruction, string content, List<string> details)
        {
            var dialog = new TaskDialog(Title) { MainInstruction = instruction, MainContent = content };
            if (details.Count > 0) dialog.ExpandedContent = string.Join("\n", details);
            dialog.Show();
        }
    }
}
