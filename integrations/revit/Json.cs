using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace OpenSeesStudio.Revit
{
    /// <summary>
    /// Writes dictionaries, lists, strings, numbers and booleans as JSON.
    /// Revit loads every add-in into one process, so a JSON package of our own could
    /// clash with another add-in's version of it. This needs none.
    /// </summary>
    internal static class Json
    {
        public static string Write(object value)
        {
            var text = new StringBuilder();
            Append(text, value, 0);
            return text.Append('\n').ToString();
        }

        private static void Append(StringBuilder text, object value, int depth)
        {
            switch (value)
            {
                case null: text.Append("null"); break;
                case string s: AppendString(text, s); break;
                case bool b: text.Append(b ? "true" : "false"); break;
                case int i: text.Append(i.ToString(CultureInfo.InvariantCulture)); break;
                case double d:
                    if (double.IsNaN(d) || double.IsInfinity(d))
                        throw new InvalidOperationException("A value of the model is not a number.");
                    text.Append(d.ToString("R", CultureInfo.InvariantCulture));
                    break;
                case IDictionary<string, object> map: AppendMap(text, map, depth); break;
                case IEnumerable list: AppendList(text, list, depth); break;
                default: throw new InvalidOperationException("Cannot write a " + value.GetType().Name);
            }
        }

        private static void AppendMap(StringBuilder text, IDictionary<string, object> map, int depth)
        {
            text.Append('{');
            bool first = true;
            foreach (KeyValuePair<string, object> pair in map)
            {
                if (!first) text.Append(',');
                first = false;
                // The top level and its records one per line, so a file can be compared.
                if (depth < 1) text.Append('\n');
                AppendString(text, pair.Key);
                text.Append(':');
                Append(text, pair.Value, depth + 1);
            }
            text.Append('}');
        }

        private static void AppendList(StringBuilder text, IEnumerable list, int depth)
        {
            text.Append('[');
            bool first = true;
            foreach (object item in list)
            {
                if (!first) text.Append(',');
                first = false;
                if (depth == 1) text.Append('\n');
                Append(text, item, depth + 1);
            }
            text.Append(']');
        }

        private static void AppendString(StringBuilder text, string value)
        {
            text.Append('"');
            foreach (char c in value)
            {
                if (c == '"' || c == '\\') text.Append('\\').Append(c);
                else if (c < ' ') text.Append("\\u").Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                else text.Append(c);
            }
            text.Append('"');
        }
    }
}
