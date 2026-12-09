using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

#if SERVICE
[assembly: AssemblyTitle("CraneDiag 售后版")]
#else
[assembly: AssemblyTitle("CraneDiag 研发版")]
#endif
[assembly: AssemblyProduct("CraneDiag")]

internal static class CraneDiagLauncher
{
#if SERVICE
    private const string Edition = "service";
#else
    private const string Edition = "engineering";
#endif

    [STAThread]
    private static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, "runtime", "pythonw.exe");
        string entry = Path.Combine(root, "app", "packaging", "launch_desktop.pyw");
        if (!File.Exists(python) || !File.Exists(entry))
        {
            ShowError("请从完整的 CraneDiag 应用目录打开应用。");
            return 1;
        }

        string arguments = "-B " + QuotePath(entry) + " " + Edition;
        if (args.Length == 2 && args[0] == "--smoke-report")
            arguments += " --smoke-report " + QuotePath(Path.GetFullPath(args[1]));

        try
        {
            using (Process app = Process.Start(new ProcessStartInfo
            {
                FileName = python,
                Arguments = arguments,
                WorkingDirectory = Path.Combine(root, "app"),
                UseShellExecute = false,
                CreateNoWindow = true,
            }))
            {
                app.WaitForExit();
                return app.ExitCode;
            }
        }
        catch (Exception error)
        {
            ShowError("无法启动 CraneDiag。\n\n" + error.Message);
            return 1;
        }
    }

    private static string QuotePath(string path)
    {
        int trailingBackslashes = path.Length - path.TrimEnd('\\').Length;
        return "\"" + path + new string('\\', trailingBackslashes) + "\"";
    }

    private static void ShowError(string message)
    {
        MessageBox.Show(message, "CraneDiag", MessageBoxButtons.OK, MessageBoxIcon.Error);
    }
}
