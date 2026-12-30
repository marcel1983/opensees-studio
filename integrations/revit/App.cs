using System;
using System.IO;
using System.Reflection;
using Autodesk.Revit.ApplicationServices;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace OpenSeesStudio.Revit
{
    /// <summary>The OpenSees Studio tab of Revit's ribbon.</summary>
    public class App : IExternalApplication
    {
        internal static bool Spanish;

        internal static string Tr(string english, string spanish) => Spanish ? spanish : english;

        public Result OnStartup(UIControlledApplication application)
        {
            Spanish = application.ControlledApplication.Language == LanguageType.Spanish;
            const string tab = "OpenSees Studio";
            application.CreateRibbonTab(tab);
            RibbonPanel panel = application.CreateRibbonPanel(tab, Tr("Analytical model", "Modelo analítico"));
            var export = new PushButtonData(
                "OpenSeesStudioExport",
                Tr("Export", "Exportar"),
                Assembly.GetExecutingAssembly().Location,
                typeof(ExportCommand).FullName)
            {
                ToolTip = Tr(
                    "Write the analytical model to a file that OpenSees Studio imports (File → Import → Revit Model).",
                    "Escribe el modelo analítico en un archivo que OpenSees Studio importa (Archivo → Importar → Modelo de Revit).")
            };
            panel.AddItem(export);
            panel.AddItem(new PushButtonData(
                "OpenSeesStudioBring",
                Tr("Bring\nchanges", "Traer\ncambios"),
                Assembly.GetExecutingAssembly().Location,
                typeof(BringCommand).FullName)
            {
                ToolTip = Tr(
                    "Bring in the sections changed and the members added in OpenSees Studio (File → Export → Changes for Revit).",
                    "Incorpora las secciones cambiadas y las barras agregadas en OpenSees Studio (Archivo → Exportar → Cambios para Revit).")
            });
            return Result.Succeeded;
        }

        public Result OnShutdown(UIControlledApplication application) => Result.Succeeded;
    }

    /// <summary>Asks where to save and writes the file. It never changes the Revit model.</summary>
    [Transaction(TransactionMode.ReadOnly)]
    public class ExportCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            Document document = data.Application.ActiveUIDocument?.Document;
            if (document == null || document.IsFamilyDocument)
            {
                message = App.Tr("Open a project first.", "Abra primero un proyecto.");
                return Result.Failed;
            }
            var extractor = new Extractor(document);
            if (!extractor.HasAnalyticalModel)
            {
                message = App.Tr(
                    "This project has no analytical members nor panels. Create them first with Analyze → Analytical Automation.",
                    "Este proyecto no tiene barras ni paneles analíticos. Créelos primero con Analizar → Automatización analítica.");
                return Result.Failed;
            }

            var dialog = new FileSaveDialog("OpenSees Studio (*.osrevit)|*.osrevit")
            {
                Title = App.Tr("Export the analytical model", "Exportar el modelo analítico"),
                InitialFileName = Path.GetFileNameWithoutExtension(document.Title) + ".osrevit"
            };
            if (dialog.Show() != ItemSelectionDialogResult.Confirmed) return Result.Cancelled;
            string path = ModelPathUtils.ConvertModelPathToUserVisiblePath(dialog.GetSelectedModelPath());

            try
            {
                string text = Json.Write(extractor.Read(data.Application.Application));
                // Whole or not at all: a failed write must not leave half a file behind.
                string temporary = path + ".tmp";
                File.WriteAllText(temporary, text);
                if (File.Exists(path)) File.Delete(path);
                File.Move(temporary, path);
            }
            catch (Exception exception) when (exception is IOException || exception is UnauthorizedAccessException)
            {
                message = exception.Message;
                return Result.Failed;
            }

            var done = new TaskDialog("OpenSees Studio")
            {
                MainInstruction = App.Tr("Analytical model exported", "Modelo analítico exportado"),
                MainContent = extractor.Summary() + "\n\n" + path
            };
            if (extractor.Notes.Count > 0) done.ExpandedContent = string.Join("\n", extractor.Notes);
            done.Show();
            return Result.Succeeded;
        }
    }
}
