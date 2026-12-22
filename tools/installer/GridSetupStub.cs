using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

static class GridSetup
{
    const string PayloadResource = "GridPayload.zip";
    const string AppTitle = "GRID";
    static string InstallDirOverride = null;
    static bool SkipShellIntegration = false;

    static string InstallDir
    {
        get
        {
            if (!string.IsNullOrEmpty(InstallDirOverride))
            {
                return InstallDirOverride;
            }
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "GRID",
                "app"
            );
        }
    }

    static string StartupDir
    {
        get { return Environment.GetFolderPath(Environment.SpecialFolder.Startup); }
    }

    static string StartMenuLink
    {
        get
        {
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                "GRID.lnk"
            );
        }
    }

    static string DesktopLink
    {
        get
        {
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                "GRID.lnk"
            );
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        for (int i = 0; i < args.Length; i++)
        {
            string option = args[i];
            if (option == "--install-dir" && i + 1 < args.Length)
            {
                InstallDirOverride = Path.GetFullPath(args[++i]);
            }
            else if (option.StartsWith("--install-dir=", StringComparison.OrdinalIgnoreCase))
            {
                InstallDirOverride = Path.GetFullPath(
                    option.Substring("--install-dir=".Length)
                );
            }
            else if (option == "--no-shortcuts")
            {
                SkipShellIntegration = true;
            }
        }
        if (args.Length >= 1)
        {
            string extractDir = null;
            if (args[0] == "--extract-only" && args.Length >= 2)
            {
                extractDir = args[1];
            }
            else if (args[0].StartsWith("--extract-only=", StringComparison.OrdinalIgnoreCase))
            {
                extractDir = args[0].Substring("--extract-only=".Length);
            }
            if (extractDir != null)
            {
                try
                {
                    ExtractPayload(Path.GetFullPath(extractDir), null);
                    return 0;
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine(ex.Message);
                    return 1;
                }
            }
        }

        bool silent = false;
        foreach (string arg in args)
        {
            if (arg == "--silent" || arg == "/S") silent = true;
        }
        if (silent)
        {
            try
            {
                string optionsPath = Path.Combine(InstallDir, "install_options.json");
                bool tray = ReadOptionBool(optionsPath, "autostart_tray");
                bool life = ReadOptionBool(optionsPath, "autostart_life");
                PerformInstall(tray, life, null);
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.Message);
                return 1;
            }
        }

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupForm());
        return 0;
    }

    static bool ReadOptionBool(string path, string key)
    {
        try
        {
            if (!File.Exists(path)) return false;
            string text = File.ReadAllText(path);
            int index = text.IndexOf("\"" + key + "\"", StringComparison.OrdinalIgnoreCase);
            if (index < 0) return false;
            int colon = text.IndexOf(':', index);
            if (colon < 0) return false;
            string rest = text.Substring(colon + 1).TrimStart();
            return rest.StartsWith("true", StringComparison.OrdinalIgnoreCase);
        }
        catch
        {
            return false;
        }
    }

    static string ReadInstalledVersion(string installDir)
    {
        try
        {
            string versionFile = Path.Combine(installDir, "VERSION");
            if (File.Exists(versionFile))
            {
                string value = File.ReadAllText(versionFile).Trim();
                if (value.Length > 0) return value;
            }
        }
        catch
        {
        }
        return "0.0.0";
    }

    static void ExtractPayload(string targetDir, Action<int> progress)
    {
        Directory.CreateDirectory(targetDir);
        Assembly assembly = Assembly.GetExecutingAssembly();
        using (Stream stream = assembly.GetManifestResourceStream(PayloadResource))
        {
            if (stream == null)
            {
                throw new InvalidOperationException("Installer payload is missing.");
            }
            string tempZip = Path.Combine(
                Path.GetTempPath(),
                "grid-payload-" + Guid.NewGuid().ToString("N") + ".zip"
            );
            try
            {
                using (FileStream output = File.Create(tempZip))
                {
                    stream.CopyTo(output);
                }
                string fullRoot = Path.GetFullPath(targetDir)
                    .TrimEnd(Path.DirectorySeparatorChar)
                    + Path.DirectorySeparatorChar;
                using (ZipArchive archive = ZipFile.OpenRead(tempZip))
                {
                    int total = Math.Max(1, archive.Entries.Count);
                    int done = 0;
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        string relative = entry.FullName.Replace(
                            '/',
                            Path.DirectorySeparatorChar
                        );
                        string destination = Path.Combine(targetDir, relative);
                        string fullDest = Path.GetFullPath(destination);
                        if (
                            !fullDest.StartsWith(
                                fullRoot,
                                StringComparison.OrdinalIgnoreCase
                            )
                        )
                        {
                            throw new InvalidOperationException(
                                "Unsafe path in installer payload: " + entry.FullName
                            );
                        }
                        if (string.IsNullOrEmpty(entry.Name))
                        {
                            Directory.CreateDirectory(fullDest);
                        }
                        else
                        {
                            Directory.CreateDirectory(Path.GetDirectoryName(fullDest));
                            if (File.Exists(fullDest))
                            {
                                try
                                {
                                    File.SetAttributes(fullDest, FileAttributes.Normal);
                                }
                                catch
                                {
                                }
                            }
                            entry.ExtractToFile(fullDest, true);
                        }
                        done++;
                        if (progress != null && (done % 20 == 0 || done == total))
                        {
                            progress((int)((long)done * 100 / total));
                        }
                    }
                }
            }
            finally
            {
                try
                {
                    if (File.Exists(tempZip)) File.Delete(tempZip);
                }
                catch
                {
                }
            }
        }
        if (progress != null) progress(100);
    }

    sealed class InstallTransactionException : Exception
    {
        public readonly bool RolledBack;

        public InstallTransactionException(
            string message,
            bool rolledBack,
            Exception inner
        )
            : base(message, inner)
        {
            RolledBack = rolledBack;
        }
    }

    sealed class ApplyFileState
    {
        public string Target;
        public string Backup;
        public bool Existed;
    }

    sealed class ApplyDirState
    {
        public string Name;
        public string Target;
        public string Backup;
        public bool HadOld;
        public bool NewApplied;
    }

    static void TryDeleteDirectory(string path)
    {
        if (string.IsNullOrEmpty(path) || !Directory.Exists(path)) return;
        for (int attempt = 0; attempt < 8; attempt++)
        {
            try
            {
                Directory.Delete(path, true);
                return;
            }
            catch (IOException)
            {
                Thread.Sleep(150);
            }
            catch (UnauthorizedAccessException)
            {
                Thread.Sleep(150);
            }
        }
    }

    static void RetryIo(Action action, int attempts, int delayMs)
    {
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                action();
                return;
            }
            catch (IOException)
            {
                if (attempt >= attempts - 1) throw;
            }
            catch (UnauthorizedAccessException)
            {
                if (attempt >= attempts - 1) throw;
            }
            Thread.Sleep(delayMs);
        }
    }

    static void ReportProgress(Action<int> progress, int value)
    {
        if (progress == null) return;
        progress(Math.Max(0, Math.Min(100, value)));
    }

    static List<Process> FindGridInstallProcesses(string installDir)
    {
        string prefix = Path.GetFullPath(installDir)
            .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
            + Path.DirectorySeparatorChar;
        List<Process> matches = new List<Process>();
        string[] names = new string[] { "GRID", "python", "pythonw" };
        int selfPid = Process.GetCurrentProcess().Id;
        foreach (string name in names)
        {
            Process[] found;
            try
            {
                found = Process.GetProcessesByName(name);
            }
            catch
            {
                continue;
            }
            foreach (Process process in found)
            {
                bool match = false;
                try
                {
                    string file = process.MainModule.FileName;
                    if (!string.IsNullOrEmpty(file))
                    {
                        string full = Path.GetFullPath(file);
                        match = full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase);
                    }
                }
                catch
                {
                    if (string.Equals(name, "GRID", StringComparison.OrdinalIgnoreCase))
                    {
                        match = true;
                    }
                }
                if (match && process.Id != selfPid)
                {
                    matches.Add(process);
                }
                else
                {
                    try
                    {
                        process.Dispose();
                    }
                    catch
                    {
                    }
                }
            }
        }
        return matches;
    }

    static void DisposeProcesses(List<Process> processes)
    {
        foreach (Process process in processes)
        {
            try
            {
                process.Dispose();
            }
            catch
            {
            }
        }
    }

    static void StopRunningGrid(string installDir)
    {
        List<Process> processes = FindGridInstallProcesses(installDir);
        if (processes.Count == 0) return;
        foreach (Process process in processes)
        {
            try
            {
                if (!process.HasExited) process.CloseMainWindow();
            }
            catch
            {
            }
        }
        Stopwatch watch = Stopwatch.StartNew();
        while (watch.ElapsedMilliseconds < 5000)
        {
            Thread.Sleep(150);
            DisposeProcesses(processes);
            processes = FindGridInstallProcesses(installDir);
            if (processes.Count == 0) return;
        }
        for (int attempt = 0; attempt < 12; attempt++)
        {
            foreach (Process process in processes)
            {
                try
                {
                    if (!process.HasExited) process.Kill();
                }
                catch
                {
                }
            }
            DisposeProcesses(processes);
            Thread.Sleep(250);
            processes = FindGridInstallProcesses(installDir);
            if (processes.Count == 0) return;
        }
        DisposeProcesses(processes);
        throw new IOException(
            "Could not close the running GRID process. Close GRID from Task Manager and try again."
        );
    }

    static bool RollbackApply(
        string backupDir,
        List<ApplyDirState> dirStates,
        List<ApplyFileState> fileStates
    )
    {
        bool ok = true;
        for (int i = fileStates.Count - 1; i >= 0; i--)
        {
            ApplyFileState state = fileStates[i];
            try
            {
                string target = state.Target;
                string backup = state.Backup;
                if (state.Existed)
                {
                    RetryIo(delegate
                    {
                        Directory.CreateDirectory(Path.GetDirectoryName(target));
                        if (File.Exists(target))
                        {
                            try
                            {
                                File.SetAttributes(target, FileAttributes.Normal);
                            }
                            catch
                            {
                            }
                        }
                        File.Copy(backup, target, true);
                    }, 20, 200);
                }
                else
                {
                    RetryIo(delegate
                    {
                        if (File.Exists(target))
                        {
                            try
                            {
                                File.SetAttributes(target, FileAttributes.Normal);
                            }
                            catch
                            {
                            }
                            File.Delete(target);
                        }
                    }, 20, 200);
                }
            }
            catch
            {
                ok = false;
            }
        }
        for (int i = dirStates.Count - 1; i >= 0; i--)
        {
            ApplyDirState state = dirStates[i];
            try
            {
                string target = state.Target;
                string backup = state.Backup;
                if (state.NewApplied)
                {
                    RetryIo(delegate
                    {
                        if (Directory.Exists(target))
                        {
                            Directory.Delete(target, true);
                        }
                        else if (File.Exists(target))
                        {
                            File.Delete(target);
                        }
                    }, 20, 200);
                }
                if (state.HadOld && Directory.Exists(backup))
                {
                    RetryIo(delegate
                    {
                        if (Directory.Exists(target))
                        {
                            Directory.Delete(target, true);
                        }
                        else if (File.Exists(target))
                        {
                            File.Delete(target);
                        }
                        Directory.Move(backup, target);
                    }, 20, 200);
                }
            }
            catch
            {
                ok = false;
            }
        }
        if (ok) TryDeleteDirectory(backupDir);
        return ok;
    }

    static void ApplyStagedPayload(
        string stageDir,
        string backupDir,
        string installDir,
        Action<int> progress
    )
    {
        HashSet<string> managed = new HashSet<string>(
            StringComparer.OrdinalIgnoreCase
        );
        managed.Add("desktop");
        managed.Add("runtime");
        managed.Add("web");
        managed.Add("android");
        managed.Add("docs");
        managed.Add("grid_core");
        managed.Add("third_party");

        Directory.CreateDirectory(installDir);
        StopRunningGrid(installDir);
        ReportProgress(progress, 45);

        string[] stageDirs = Directory.GetDirectories(stageDir);
        Array.Sort(stageDirs, StringComparer.OrdinalIgnoreCase);
        string stagePrefix = stageDir.TrimEnd(
            Path.DirectorySeparatorChar,
            Path.AltDirectorySeparatorChar
        ) + Path.DirectorySeparatorChar;
        List<string> otherFiles = new List<string>();
        foreach (string file in Directory.GetFiles(stageDir))
        {
            otherFiles.Add(Path.GetFileName(file));
        }
        foreach (string dir in stageDirs)
        {
            string name = Path.GetFileName(dir);
            if (managed.Contains(name)) continue;
            foreach (
                string file in Directory.GetFiles(
                    dir,
                    "*",
                    SearchOption.AllDirectories
                )
            )
            {
                otherFiles.Add(file.Substring(stagePrefix.Length));
            }
        }
        otherFiles.Sort(StringComparer.OrdinalIgnoreCase);
        int managedCount = 0;
        foreach (string dir in stageDirs)
        {
            if (managed.Contains(Path.GetFileName(dir))) managedCount++;
        }
        int totalSteps = Math.Max(1, managedCount + otherFiles.Count);
        int doneSteps = 0;

        List<ApplyDirState> dirStates = new List<ApplyDirState>();
        List<ApplyFileState> fileStates = new List<ApplyFileState>();
        bool committed = false;
        try
        {
            foreach (string dir in stageDirs)
            {
                string name = Path.GetFileName(dir);
                if (!managed.Contains(name)) continue;
                string target = Path.Combine(installDir, name);
                string backup = Path.Combine(backupDir, name);
                ApplyDirState state = new ApplyDirState();
                state.Name = name;
                state.Target = target;
                state.Backup = backup;
                dirStates.Add(state);
                if (Directory.Exists(target))
                {
                    Directory.CreateDirectory(backupDir);
                    RetryIo(delegate { Directory.Move(target, backup); }, 30, 250);
                    state.HadOld = true;
                }
                else if (File.Exists(target))
                {
                    throw new IOException(
                        "Cannot replace a file with a directory: " + target
                    );
                }
                string sourceDir = dir;
                RetryIo(delegate { Directory.Move(sourceDir, target); }, 30, 250);
                state.NewApplied = true;
                doneSteps++;
                ReportProgress(
                    progress,
                    45 + (int)((long)doneSteps * 45 / totalSteps)
                );
            }
            foreach (string relative in otherFiles)
            {
                string source = Path.Combine(stageDir, relative);
                string target = Path.Combine(installDir, relative);
                string backup = Path.Combine(backupDir, "files", relative);
                ApplyFileState state = new ApplyFileState();
                state.Target = target;
                state.Backup = backup;
                state.Existed = File.Exists(target);
                if (state.Existed)
                {
                    string backupParent = Path.GetDirectoryName(backup);
                    string existingTarget = target;
                    string backupTarget = backup;
                    RetryIo(delegate
                    {
                        Directory.CreateDirectory(backupParent);
                        File.Copy(existingTarget, backupTarget, true);
                    }, 30, 250);
                }
                fileStates.Add(state);
                string sourceFile = source;
                string targetFile = target;
                string targetParent = Path.GetDirectoryName(target);
                RetryIo(delegate
                {
                    Directory.CreateDirectory(targetParent);
                    if (File.Exists(targetFile))
                    {
                        try
                        {
                            File.SetAttributes(targetFile, FileAttributes.Normal);
                        }
                        catch
                        {
                        }
                    }
                    File.Copy(sourceFile, targetFile, true);
                }, 30, 250);
                doneSteps++;
                ReportProgress(
                    progress,
                    45 + (int)((long)doneSteps * 45 / totalSteps)
                );
            }
            committed = true;
        }
        catch (Exception error)
        {
            bool rolledBack = RollbackApply(backupDir, dirStates, fileStates);
            string message = error.Message;
            if (!rolledBack)
            {
                message += " Rollback was incomplete; backup kept at " + backupDir;
            }
            throw new InstallTransactionException(message, rolledBack, error);
        }
        finally
        {
            if (committed) TryDeleteDirectory(backupDir);
        }
    }

    static string FindDesktopExe(string installDir)
    {
        string desktop = Path.Combine(installDir, "desktop");
        if (!Directory.Exists(desktop)) return null;
        string[] preferred = new string[] { "GRID.exe", "grid.exe", "DesktopApp.exe" };
        foreach (string name in preferred)
        {
            string[] matches = Directory.GetFiles(desktop, name, SearchOption.AllDirectories);
            if (matches.Length > 0)
            {
                Array.Sort(matches, StringComparer.OrdinalIgnoreCase);
                return matches[0];
            }
        }
        string[] any = Directory.GetFiles(desktop, "*.exe", SearchOption.AllDirectories);
        if (any.Length > 0)
        {
            Array.Sort(any, StringComparer.OrdinalIgnoreCase);
            return any[0];
        }
        return null;
    }

    static void CreateShortcut(
        string shortcutPath,
        string targetPath,
        string arguments,
        string workingDir,
        string iconPath
    )
    {
        Directory.CreateDirectory(Path.GetDirectoryName(shortcutPath));
        Type shellType = Type.GetTypeFromProgID("WScript.Shell");
        if (shellType == null)
        {
            throw new InvalidOperationException("Windows Script Host is unavailable.");
        }
        object shell = Activator.CreateInstance(shellType);
        object shortcut = shellType.InvokeMember(
            "CreateShortcut",
            BindingFlags.InvokeMethod,
            null,
            shell,
            new object[] { shortcutPath }
        );
        Type shortcutType = shortcut.GetType();
        shortcutType.InvokeMember(
            "TargetPath",
            BindingFlags.SetProperty,
            null,
            shortcut,
            new object[] { targetPath }
        );
        shortcutType.InvokeMember(
            "Arguments",
            BindingFlags.SetProperty,
            null,
            shortcut,
            new object[] { arguments ?? "" }
        );
        shortcutType.InvokeMember(
            "WorkingDirectory",
            BindingFlags.SetProperty,
            null,
            shortcut,
            new object[] { workingDir }
        );
        shortcutType.InvokeMember(
            "Description",
            BindingFlags.SetProperty,
            null,
            shortcut,
            new object[] { "GRID local-first AI agent" }
        );
        if (!string.IsNullOrEmpty(iconPath) && File.Exists(iconPath))
        {
            shortcutType.InvokeMember(
                "IconLocation",
                BindingFlags.SetProperty,
                null,
                shortcut,
                new object[] { iconPath + ",0" }
            );
        }
        shortcutType.InvokeMember(
            "Save",
            BindingFlags.InvokeMethod,
            null,
            shortcut,
            null
        );
    }

    static void RemoveStartupLink(string fileName)
    {
        try
        {
            string path = Path.Combine(StartupDir, fileName);
            if (File.Exists(path)) File.Delete(path);
        }
        catch
        {
        }
    }

    static long DirectorySizeBytes(string path)
    {
        try
        {
            if (!Directory.Exists(path)) return 0;
            long total = 0;
            foreach (string file in Directory.GetFiles(path, "*", SearchOption.AllDirectories))
            {
                try
                {
                    total += new FileInfo(file).Length;
                }
                catch
                {
                }
            }
            return total;
        }
        catch
        {
            return 0;
        }
    }

    static void PerformInstall(bool autostartTray, bool autostartLife, Action<int> progress)
    {
        string installDir = InstallDir;
        string parent = Path.GetDirectoryName(
            installDir.TrimEnd(
                Path.DirectorySeparatorChar,
                Path.AltDirectorySeparatorChar
            )
        );
        if (string.IsNullOrEmpty(parent)) parent = installDir;
        Directory.CreateDirectory(parent);
        string stageDir = Path.Combine(
            parent,
            ".grid-s-" + Guid.NewGuid().ToString("N").Substring(0, 10)
        );
        string backupDir = Path.Combine(
            parent,
            ".grid-b-" + Guid.NewGuid().ToString("N").Substring(0, 10)
        );
        Directory.CreateDirectory(stageDir);
        try
        {
            ExtractPayload(stageDir, delegate(int percent)
            {
                if (progress != null)
                {
                    progress((int)((long)percent * 40 / 100));
                }
            });
            ApplyStagedPayload(stageDir, backupDir, installDir, progress);
            if (progress != null) progress(95);
        }
        finally
        {
            TryDeleteDirectory(stageDir);
        }

        string version = ReadInstalledVersion(installDir);
        string optionsJson = string.Format(
            "{{\n  \"version\": \"{0}\",\n  \"autostart_tray\": {1},\n  \"autostart_life\": {2}\n}}\n",
            version.Replace("\"", ""),
            autostartTray ? "true" : "false",
            autostartLife ? "true" : "false"
        );
        File.WriteAllText(
            Path.Combine(installDir, "install_options.json"),
            optionsJson,
            new UTF8Encoding(false)
        );

        if (!SkipShellIntegration)
        {
            string desktopExe = FindDesktopExe(installDir);
            string shortcutTarget = desktopExe;
            if (string.IsNullOrEmpty(shortcutTarget))
            {
                shortcutTarget = Path.Combine(installDir, "launch_grid.cmd");
            }
            string iconPath = desktopExe ?? "";

            CreateShortcut(DesktopLink, shortcutTarget, "", installDir, iconPath);
            CreateShortcut(
                StartMenuLink,
                shortcutTarget,
                "",
                installDir,
                iconPath
            );

            RemoveStartupLink("GRID Tray.lnk");
            RemoveStartupLink("GRID Life.lnk");
            string pythonw = Path.Combine(
                installDir,
                "runtime",
                "python",
                "pythonw.exe"
            );
            if (autostartTray && File.Exists(pythonw))
            {
                CreateShortcut(
                    Path.Combine(StartupDir, "GRID Tray.lnk"),
                    pythonw,
                    "grid_tray.py",
                    installDir,
                    ""
                );
            }
            if (autostartLife && File.Exists(pythonw))
            {
                CreateShortcut(
                    Path.Combine(StartupDir, "GRID Life.lnk"),
                    pythonw,
                    "grid_agent.py --no-input --no-banner --resident",
                    installDir,
                    ""
                );
            }

            try
            {
                using (
                    RegistryKey key = Registry.CurrentUser.CreateSubKey(
                        @"Software\Microsoft\Windows\CurrentVersion\Uninstall\GRID"
                    )
                )
                {
                    if (key != null)
                    {
                        key.SetValue("DisplayName", "GRID");
                        key.SetValue("DisplayVersion", version);
                        key.SetValue("Publisher", "GRID");
                        key.SetValue("InstallLocation", installDir);
                        key.SetValue("DisplayIcon", iconPath);
                        key.SetValue(
                            "UninstallString",
                            "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \""
                                + Path.Combine(installDir, "uninstall.ps1")
                                + "\""
                        );
                        key.SetValue(
                            "QuietUninstallString",
                            "powershell.exe -NoProfile -ExecutionPolicy Bypass -File \""
                                + Path.Combine(installDir, "uninstall.ps1")
                                + "\" -Quiet"
                        );
                        key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                        key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                        long bytes = DirectorySizeBytes(installDir);
                        key.SetValue(
                            "EstimatedSize",
                            (int)Math.Min(int.MaxValue, Math.Max(1, bytes / 1024)),
                            RegistryValueKind.DWord
                        );
                    }
                }
            }
            catch
            {
                // Shortcut creation and file install still succeed if registry
                // write is blocked by policy.
            }
        }
    }

    static void LaunchInstalledApp(string installDir)
    {
        string desktopExe = FindDesktopExe(installDir);
        string target = desktopExe;
        if (string.IsNullOrEmpty(target))
        {
            target = Path.Combine(installDir, "launch_grid.cmd");
        }
        ProcessStartInfo info = new ProcessStartInfo(target);
        info.WorkingDirectory = installDir;
        info.UseShellExecute = true;
        Process.Start(info);
    }

    sealed class SetupForm : Form
    {
        readonly CheckBox trayCheck;
        readonly CheckBox lifeCheck;
        readonly Button installButton;
        readonly Button cancelButton;
        readonly ProgressBar progressBar;
        readonly Label statusLabel;
        readonly bool updating;

        public SetupForm()
        {
            string optionsPath = Path.Combine(InstallDir, "install_options.json");
            updating = File.Exists(optionsPath);
            bool previousTray = updating && ReadOptionBool(optionsPath, "autostart_tray");
            bool previousLife = updating && ReadOptionBool(optionsPath, "autostart_life");

            Text = updating ? "GRID Setup - Update" : "GRID Setup";
            ClientSize = new Size(580, 420);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(7, 17, 14);
            ForeColor = Color.FromArgb(232, 255, 245);
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);

            Label title = new Label();
            title.Text = updating ? "Update GRID" : "Install GRID";
            title.Font = new Font("Segoe UI", 22f, FontStyle.Bold);
            title.ForeColor = Color.FromArgb(141, 255, 200);
            title.AutoSize = true;
            title.Location = new Point(28, 22);
            Controls.Add(title);

            Label subtitle = new Label();
            subtitle.Text =
                "Local-first AI agent for your computer. GRID starts only when you open it.";
            subtitle.AutoSize = false;
            subtitle.Size = new Size(524, 42);
            subtitle.Location = new Point(30, 70);
            subtitle.ForeColor = Color.FromArgb(185, 217, 203);
            Controls.Add(subtitle);

            Label destination = new Label();
            destination.Text = "Installs for this user to:\n" + InstallDir;
            destination.AutoSize = false;
            destination.Size = new Size(524, 46);
            destination.Location = new Point(30, 118);
            destination.ForeColor = Color.FromArgb(160, 200, 184);
            Controls.Add(destination);

            Label optionalLabel = new Label();
            optionalLabel.Text =
                "Optional background options (both are OFF by default):";
            optionalLabel.AutoSize = true;
            optionalLabel.Location = new Point(30, 174);
            optionalLabel.ForeColor = Color.FromArgb(255, 190, 89);
            Controls.Add(optionalLabel);

            trayCheck = new CheckBox();
            trayCheck.Text = "Start the GRID tray icon when I sign in (opt-in)";
            trayCheck.Location = new Point(34, 200);
            trayCheck.AutoSize = true;
            trayCheck.Checked = previousTray;
            trayCheck.ForeColor = Color.FromArgb(232, 255, 245);
            Controls.Add(trayCheck);

            lifeCheck = new CheckBox();
            lifeCheck.Text =
                "Run GRID Life in the background at sign-in (opt-in; may use CPU/GPU)";
            lifeCheck.Location = new Point(34, 228);
            lifeCheck.AutoSize = true;
            lifeCheck.Checked = previousLife;
            lifeCheck.ForeColor = Color.FromArgb(232, 255, 245);
            Controls.Add(lifeCheck);

            Label note = new Label();
            note.Text =
                "No Startup shortcuts are added unless you tick these boxes. Existing config, memory and refs are kept on update.";
            note.AutoSize = false;
            note.Size = new Size(524, 40);
            note.Location = new Point(30, 260);
            note.ForeColor = Color.FromArgb(126, 165, 151);
            Controls.Add(note);

            statusLabel = new Label();
            statusLabel.Text = "Ready to " + (updating ? "update." : "install.");
            statusLabel.AutoSize = false;
            statusLabel.Size = new Size(524, 24);
            statusLabel.Location = new Point(30, 306);
            statusLabel.ForeColor = Color.FromArgb(185, 217, 203);
            Controls.Add(statusLabel);

            progressBar = new ProgressBar();
            progressBar.Location = new Point(30, 332);
            progressBar.Size = new Size(520, 16);
            progressBar.Minimum = 0;
            progressBar.Maximum = 100;
            progressBar.Value = 0;
            Controls.Add(progressBar);

            installButton = new Button();
            installButton.Text = updating ? "Update GRID" : "Install GRID";
            installButton.Location = new Point(354, 366);
            installButton.Size = new Size(120, 34);
            installButton.BackColor = Color.FromArgb(36, 120, 88);
            installButton.ForeColor = Color.White;
            installButton.FlatStyle = FlatStyle.Flat;
            installButton.FlatAppearance.BorderColor = Color.FromArgb(72, 255, 165);
            installButton.Click += delegate { RunInstall(); };
            Controls.Add(installButton);

            cancelButton = new Button();
            cancelButton.Text = "Cancel";
            cancelButton.Location = new Point(484, 366);
            cancelButton.Size = new Size(74, 34);
            cancelButton.BackColor = Color.FromArgb(18, 38, 31);
            cancelButton.ForeColor = Color.FromArgb(232, 255, 245);
            cancelButton.FlatStyle = FlatStyle.Flat;
            cancelButton.FlatAppearance.BorderColor = Color.FromArgb(96, 232, 182);
            cancelButton.Click += delegate { Close(); };
            Controls.Add(cancelButton);

            AcceptButton = installButton;
            CancelButton = cancelButton;
        }

        void RunInstall()
        {
            installButton.Enabled = false;
            cancelButton.Enabled = false;
            trayCheck.Enabled = false;
            lifeCheck.Enabled = false;
            Cursor = Cursors.WaitCursor;
            try
            {
                PerformInstall(
                    trayCheck.Checked,
                    lifeCheck.Checked,
                    delegate(int percent)
                    {
                        int value = Math.Max(0, Math.Min(100, percent));
                        progressBar.Value = value;
                        statusLabel.Text = (updating ? "Updating" : "Installing")
                            + " GRID... "
                            + value
                            + "%";
                        Application.DoEvents();
                    }
                );
                statusLabel.Text = "GRID is installed.";
                progressBar.Value = 100;
                Cursor = Cursors.Default;
                DialogResult answer = MessageBox.Show(
                    this,
                    "GRID is installed."
                        + Environment.NewLine
                        + Environment.NewLine
                        + "Launch GRID now?",
                    "GRID Setup",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Information
                );
                if (answer == DialogResult.Yes)
                {
                    try
                    {
                        LaunchInstalledApp(InstallDir);
                    }
                    catch (Exception ex)
                    {
                        MessageBox.Show(
                            this,
                            "Could not launch GRID: " + ex.Message,
                            "GRID Setup",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Warning
                        );
                    }
                }
                Close();
            }
            catch (Exception ex)
            {
                Cursor = Cursors.Default;
                installButton.Enabled = true;
                cancelButton.Enabled = true;
                trayCheck.Enabled = true;
                lifeCheck.Enabled = true;
                statusLabel.Text = "Install failed.";
                string hint =
                    "Close GRID if it is running, then run the installer again.";
                InstallTransactionException transaction = ex as InstallTransactionException;
                if (transaction != null && transaction.RolledBack)
                {
                    hint =
                        "The previous GRID installation was restored automatically. "
                        + "Close GRID if it is running, then run the installer again.";
                }
                else if (transaction != null && !transaction.RolledBack)
                {
                    hint =
                        "The update did not complete and rollback needs attention. "
                        + "Use the backup path in the message above if needed.";
                }
                MessageBox.Show(
                    this,
                    "GRID could not be installed."
                        + Environment.NewLine
                        + Environment.NewLine
                        + ex.Message
                        + Environment.NewLine
                        + Environment.NewLine
                        + hint,
                    "GRID Setup",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }
    }
}
