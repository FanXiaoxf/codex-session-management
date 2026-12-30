using System;
using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Threading;

public class Row
{
    public string id, project_key, project, title, status, evidence, source, token;
    public string provider = "Codex";
    public bool OpensManager { get { return provider=="DSH" || provider=="Antigravity"; } }
    public string Client {
        get { return provider=="Claude Code" && (source=="桌面版" || source=="VS Code" || source=="终端")
            ? "Claude " + source : provider; }
    }
    public long updated;
    public int group;
}

public class Project
{
    public string key, label, hint;
    public int count;
    public AgeCount[] ages;
}

public class AgeCount
{
    public int days, total, active;
}

public class Alert
{
    public string id, token;
}

public class Packet
{
    public string type, text, notice;
    public string id, token, jump_id, parent_id, parent_title, side_title;
    public bool side_visible;
    public object error;
    public Row[] rows;
    public Project[] projects;
    public Alert[] alerts;
    public string[] selected;
    public string[] sources = new[] { "Codex" };
    public System.Collections.Generic.Dictionary<string,int> source_counts;
    public string warning;
    public int max_days;
    public bool keep_active;
}

public sealed class Bridge : IDisposable
{
    private static readonly Encoding Utf8 = new UTF8Encoding(false, true);
    private readonly string pythonPath, workspace;
    private readonly bool isolatedCheck;
    private readonly string demo;
    private readonly Dispatcher dispatcher;
    private readonly Action<Packet> received;
    private readonly object gate = new object();
    private readonly BlockingCollection<string> outgoing = new BlockingCollection<string>();
    private Process child;
    private bool started;
    private volatile bool disposed, failed;

    public Bridge(string pythonPath, string workspace, Dispatcher dispatcher, Action<Packet> received,
                  bool isolatedCheck=false, string demo=null)
    {
        this.isolatedCheck=isolatedCheck;
        this.demo=demo;
        this.pythonPath = pythonPath;
        this.workspace = workspace;
        this.dispatcher = dispatcher;
        this.received = received;
    }

    private static JavaScriptSerializer Serializer()
    {
        return new JavaScriptSerializer { MaxJsonLength = 16 * 1024 * 1024 };
    }

    private static void Run(ThreadStart action)
    {
        new Thread(action) { IsBackground = true }.Start();
    }

    public void Start()
    {
        lock (gate)
        {
            if (started || disposed || failed) return;
            started = true;
            try
            {
                var info = new ProcessStartInfo
                {
                    FileName = pythonPath,
                    WorkingDirectory = workspace,
                    Arguments = isolatedCheck ? "-B -u -X utf8 verify_wpf_manual.py --bridge" :
                        "-B -u -X utf8 pulse_bridge.py" + (demo==null?"":" "+demo),
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden,
                    RedirectStandardInput = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = Utf8,
                    StandardErrorEncoding = Utf8
                };
                child = Process.Start(info);
                if (child == null) throw new InvalidOperationException();
                // Framework's default stdin writer may use a local Windows code page.
                Stream input = child.StandardInput.BaseStream;
                StreamReader output = child.StandardOutput;
                Stream errors = child.StandardError.BaseStream;
                Run(delegate { WriteLoop(input); });
                Run(delegate { ReadLoop(output); });
                Run(delegate
                {
                    // Drain diagnostics without displaying or persisting sensitive text.
                    try { errors.CopyTo(Stream.Null); }
                    catch (IOException) { }
                    catch (ObjectDisposedException) { }
                });
            }
            catch (Exception)
            {
                Fail("无法启动会话监听，请检查 Python 和程序文件是否可用。");
            }
        }
    }

    public void Send(object value)
    {
        if (disposed || failed) return;
        string line;
        try { line = Serializer().Serialize(value); }
        catch (Exception)
        {
            Fail("无法编码会话操作，请重新打开应用。");
            return;
        }
        lock (gate)
        {
            if (!disposed && !failed) outgoing.Add(line);
        }
    }

    private void WriteLoop(Stream input)
    {
        try
        {
            foreach (string line in outgoing.GetConsumingEnumerable())
            {
                byte[] data = Utf8.GetBytes(line + "\n");
                input.Write(data, 0, data.Length);
                input.Flush();
            }
        }
        catch (Exception)
        {
            Fail("无法发送会话操作，监听进程已断开。");
        }
    }

    private void ReadLoop(StreamReader output)
    {
        var serializer = Serializer();
        try
        {
            string line;
            while (!disposed && !failed && (line = output.ReadLine()) != null)
            {
                Packet packet = serializer.Deserialize<Packet>(line);
                if (packet == null || (packet.type != "snapshot" && packet.type != "message" && packet.type != "side_chat")
                    || (packet.type == "snapshot" && packet.error != null && !(packet.error is string))
                    || (packet.type == "message" && packet.error != null && !(packet.error is bool)))
                    throw new InvalidDataException();
                Post(packet);
            }
            Fail("会话监听进程意外退出，请重新打开应用。");
        }
        catch (IOException)
        {
            Fail("与会话监听进程的连接已中断。");
        }
        catch (Exception)
        {
            Fail("无法解析会话状态，请检查程序组件的版本是否一致。");
        }
    }

    private void Post(Packet packet)
    {
        if (disposed || dispatcher.HasShutdownStarted) return;
        try
        {
            dispatcher.BeginInvoke(DispatcherPriority.Normal, new Action(delegate
            {
                if (!disposed) received(packet);
            }));
        }
        catch (InvalidOperationException) { } // The dispatcher has shut down.
    }

    private void Fail(string text)
    {
        lock (gate)
        {
            if (failed || disposed) return;
            failed = true;
        }
        Post(new Packet { type = "message", error = true, text = text });
        Stop();
    }

    private void Stop()
    {
        Process process;
        lock (gate)
        {
            process = child;
            child = null;
            if (process == null) return;
            outgoing.Add("{\"op\":\"quit\"}");
            outgoing.CompleteAdding();
        }
        try
        {
            // Stdin closure also stops the worker. Let a running isolated lab
            // dispose its own temporary files without blocking the UI thread.
            process.WaitForExit(450);
        }
        catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception) { }
        finally { process.Dispose(); }
    }

    public void Dispose()
    {
        lock (gate)
        {
            if (disposed) return;
            disposed = true;
        }
        Stop();
    }
}
