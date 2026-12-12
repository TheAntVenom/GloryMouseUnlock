// The line to the rest of GloryMouseUnlock: it starts `gmu window` and exchanges one JSON message per line with it. See window.py.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Threading;

/// A JSON object, with short ways to read it.
class Map
{
    readonly IDictionary<string, object> d;
    public Map(object o) { d = o as IDictionary<string, object> ?? new Dictionary<string, object>(); }
    public object this[string k] { get { object v; return d.TryGetValue(k, out v) ? v : null; } }
    public bool Has(string k) { return this[k] != null; }
    public Map At(string k) { return new Map(this[k]); }
    public string Text(string k) { return Convert.ToString(this[k]); }
    public int Number(string k) { return this[k] == null ? 0 : Convert.ToInt32(this[k]); }
    public bool Yes(string k) { return this[k] is bool && (bool)this[k]; }
    public List<Map> Maps(string k) { return All(k).Select(x => x == null ? null : new Map(x)).ToList(); }
    public List<string> Texts(string k) { return All(k).Select(Convert.ToString).ToList(); }
    public string Json() { return new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.Serialize(d); }
    public List<string> Keys { get { return d.Keys.ToList(); } }
    IEnumerable<object> All(string k) { var l = this[k] as IEnumerable; return l == null || l is string ? new object[0] : l.Cast<object>(); }
}

/// Sends requests one at a time, away from the window so that it never freezes. A newer request with the same key
/// replaces an older one still waiting, so dragging through many values sends only the last.
class Bridge
{
    class Job { public string Key; public Dictionary<string, object> Request; public Action<Map> Done; }

    readonly LinkedList<Job> jobs = new LinkedList<Job>();
    readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
    readonly Dispatcher window = Dispatcher.CurrentDispatcher;
    Process program;
    StreamWriter input;
    int number;
    bool busy;

    public Bridge() { new Thread(Work) { IsBackground = true, Name = "bridge" }.Start(); }

    public bool Idle { get { lock (jobs) return jobs.Count == 0 && !busy; } }

    public static Dictionary<string, object> Ask(string what, params object[] pairs)
    {
        var r = new Dictionary<string, object> { { "do", what } };
        for (int i = 0; i < pairs.Length; i += 2) r[(string)pairs[i]] = pairs[i + 1];
        return r;
    }

    public void Send(Dictionary<string, object> request, Action<Map> done = null, string key = null)
    {
        lock (jobs)
        {
            request = new Dictionary<string, object>(request);
            var old = key == null ? null : jobs.FirstOrDefault(j => j.Key == key);
            if (old != null) { old.Request = request; old.Done = done; }
            else jobs.AddLast(new Job { Key = key, Request = request, Done = done });
            Monitor.Pulse(jobs);
        }
    }

    void Work()
    {
        while (true)
        {
            Job job;
            lock (jobs)
            {
                busy = false;
                while (jobs.Count == 0) Monitor.Wait(jobs);
                job = jobs.First.Value;
                jobs.RemoveFirst();
                busy = true;
            }
            Map answer = null;
            string problem = null;
            for (int attempt = 0; attempt < 2 && answer == null; attempt++)  // it may have been stopped: start it again once
                try { answer = Exchange(job.Request); }
                catch (Exception e) { problem = e.Message; Drop(); }
            if (answer == null)
                answer = new Map(new Dictionary<string, object> { { "error", problem } });
            if (job.Done != null) window.BeginInvoke(job.Done, answer);
        }
    }

    Map Exchange(Dictionary<string, object> request)
    {
        if (program == null || program.HasExited) Start();
        request["id"] = ++number;
        input.Write(json.Serialize(request) + "\n");
        input.Flush();
        while (true)
        {
            string line = program.StandardOutput.ReadLine();
            if (line == null) throw new IOException("GloryMouseUnlock's background program stopped");
            if (!line.StartsWith("{")) continue;
            var answer = new Map(json.DeserializeObject(line));
            if (answer.Number("id") == number) return answer;
        }
    }

    void Start()
    {
        Drop();
        var start = Gmu("window");
        start.RedirectStandardInput = start.RedirectStandardOutput = true;
        start.StandardOutputEncoding = Encoding.UTF8;
        program = Process.Start(start);
        input = new StreamWriter(program.StandardInput.BaseStream, new UTF8Encoding(false));
    }

    void Drop()
    {
        try { if (input != null) input.Close(); } catch (Exception) { }
        program = null;
        input = null;
    }

    /// How to run gmu.exe, which sits beside this program, without a console window.
    /// GMU_PROGRAM can name another one, for running from source: "python.exe|o2mini.py".
    public static ProcessStartInfo Gmu(string command)
    {
        string here = AppDomain.CurrentDomain.BaseDirectory, file = Path.Combine(here, "gmu.exe"), args = command;
        var other = (Environment.GetEnvironmentVariable("GMU_PROGRAM") ?? "").Split('|');
        if (other.Length == 2) { file = other[0]; args = "\"" + other[1] + "\" " + command; }
        if (!File.Exists(file)) throw new FileNotFoundException("gmu.exe is missing: it belongs in the same folder as this program");
        return new ProcessStartInfo(file, args) { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = here };
    }
}
