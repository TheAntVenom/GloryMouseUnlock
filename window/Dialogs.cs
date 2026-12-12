// The two pop-up windows: what a mouse button does, and one macro.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

/// A small window on top of the main one, with Save and Cancel.
abstract class Popup_ : Window
{
    protected readonly MainWindow main;
    protected readonly Canvas sheet = new Canvas();
    protected readonly Push save = new Push("Save", "main"), cancel = new Push("Cancel");
    readonly TextBlock message = new TextBlock { FontSize = 13, TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center };

    protected Popup_(MainWindow main, string title, double width, double height)
    {
        this.main = main;
        Owner = main;
        Title = title;
        Icon = main.Icon;
        ShowInTaskbar = false;
        ResizeMode = ResizeMode.NoResize;
        SizeToContent = SizeToContent.WidthAndHeight;
        App.Dress(this);
        sheet.Width = width;
        sheet.Height = height;
        Content = sheet;
        Focusable = true;
        FocusVisualStyle = null;
        Left = main.Left + (main.ActualWidth - width - 16) / 2;
        Top = main.Top + (main.ActualHeight - height - 39) / 3 + 10;
        Put(cancel, width - 79, height - 47, 63, 31).Clicked += Close;
        Put(save, width - 167, height - 47, 80, 31).Clicked += Save;
        Put(new Border { Child = message }, 18, height - 55, width - 191, 47);
        Loaded += delegate { Keyboard.Focus(this); };
        KeyDown += (s, e) => { if (e.Key == Key.Escape && !e.Handled) Close(); };
    }

    protected T Put<T>(T e, double x, double y, double w, double h) where T : FrameworkElement
    {
        Canvas.SetLeft(e, x);
        Canvas.SetTop(e, y);
        e.Width = w;
        if (h > 0) e.Height = h;
        sheet.Children.Add(e);
        return e;
    }

    protected abstract void Save();

    protected void Say(string text, bool error = false)
    {
        message.Text = text;
        message.SetResourceReference(TextBlock.ForegroundProperty, error ? "error" : "dim");
    }

    public string Message { get { return message.Text; } }

    /// Send a change; close when it worked, or show what's wrong and stay open.
    protected void Send(Dictionary<string, object> request)
    {
        Say("Saving…");
        save.IsEnabled = false;
        main.Bridge.Send(request, answer =>
        {
            bool failed = answer.Has("error");
            if (!IsLoaded) { main.Finished(answer); return; }  // closed in the meantime
            save.IsEnabled = true;
            if (failed) { Say(answer.Text("error"), true); return; }
            Close();
            main.Finished(answer);
            main.Status("Saved to the mouse");
        });
    }

    [DllImport("user32.dll")] static extern uint MapVirtualKey(uint code, uint how);

    /// The key of a key event by GloryMouseUnlock's names, or null for one the mouse can't send. Keys whose meaning depends on the
    /// keyboard layout go by their place on the keyboard.
    protected string KeyName(KeyEventArgs e)
    {
        var key = e.Key == Key.System ? e.SystemKey : e.Key == Key.ImeProcessed ? e.ImeProcessedKey : e.Key == Key.DeadCharProcessed ? e.DeadCharProcessedKey : e.Key;
        int code = KeyInterop.VirtualKeyFromKey(key);
        var known = main.Fixed.At("vk")[code.ToString()] ?? main.Fixed.At("places")[MapVirtualKey((uint)code, 0).ToString()];
        return (string)known;
    }
}

/// What one mouse button does.
class ButtonDialog : Popup_
{
    const string NoKey = "(no other key)";
    static readonly string[] Mods = { "ctrl", "shift", "alt", "win" };

    readonly Map button;
    readonly Dictionary<string, string> form = new Dictionary<string, string>();  // what's chosen, by the names window.py uses
    readonly List<string> mods;
    readonly List<UIElement> area = new List<UIElement>();  // the controls that go with the kind of action
    readonly Dictionary<string, Tick> ticks = new Dictionary<string, Tick>();
    readonly HashSet<string> held = new HashSet<string>();
    ComboBox keys;
    Push press;
    bool recording;

    public ButtonDialog(MainWindow main, Map button) : base(main, button.Text("name") + (button.Text("name").Contains("button") ? "" : " button"), 402, 222)
    {
        this.button = button;
        var f = button.At("form");
        foreach (var k in f.Keys.Where(k => k != "mods")) form[k] = f.Text(k);
        mods = f.Texts("mods");
        Choice("kind", main.Fixed.At("kinds").Keys, 16, 14, 370, true);
        area.Clear();  // that one stays
        FillIn();
        PreviewKeyDown += Down;
        PreviewKeyUp += Up;
    }

    string Kind { get { return main.Fixed.At("kinds").Text(form["kind"]); } }

    T Add<T>(T e, double x, double y, double w, double h) where T : FrameworkElement { area.Add(Put(e, x, y, w, h)); return e; }

    ComboBox Choice(string name, IEnumerable<string> choices, double x, double y, double w, bool refill = false)
    {
        var box = Add(new ComboBox { ItemsSource = choices.ToList(), SelectedItem = form[name] }, x, y, w, 33);
        App.Tame(box);
        box.SelectionChanged += delegate
        {
            form[name] = (string)box.SelectedItem;
            box.IsDropDownOpen = false;
            Keyboard.Focus(this);
            if (refill) FillIn();
        };
        return box;
    }

    TextBox Field(string name, double x, double y, double w)
    {
        var box = Add(new TextBox { Text = form[name] }, x, y, w, 33);
        box.TextChanged += delegate { form[name] = box.Text; };
        box.KeyDown += (s, e) => { if (e.Key == Key.Enter) { e.Handled = true; Save(); } };
        return box;
    }

    void Note(string text, double y)
    {
        var t = Add(new TextBlock { Text = text, FontSize = 13, TextWrapping = TextWrapping.Wrap }, 18, y, 368, 0);
        t.SetResourceReference(TextBlock.ForegroundProperty, "dim");
    }

    void FillIn()
    {
        StopRecording();
        Say("");
        foreach (var e in area) sheet.Children.Remove(e);
        area.Clear();
        ticks.Clear();
        var all = main.Fixed;
        switch (Kind)
        {
            case "mouse": Choice("mouse", all.Texts("mouse"), 16, 59, 370); break;
            case "media": Choice("media", all.Texts("media"), 16, 59, 370); break;
            case "dpi":
                bool shift = all.At("dpi").Text(form["dpi"]) == "shift";
                Choice("dpi", all.At("dpi").Keys, 16, 59, shift ? 276 : 370, true);
                if (shift) Field("shift", 300, 59, 86);
                break;
            case "key":
                double x = 16;
                foreach (var m in Mods)
                {
                    string mod = m, name = char.ToUpper(m[0]) + m.Substring(1);
                    double w = m == "ctrl" ? 51 : m == "shift" ? 56 : m == "alt" ? 46 : 53;
                    var tick = Add(new Tick(name) { On = mods.Contains(m) }, x, 59, w, 23);
                    tick.Clicked += delegate { SetMod(mod, tick.On); };
                    ticks[m] = tick;
                    x += w + 14;
                }
                keys = Choice("key", all.Texts("keys"), 16, 92, 268);
                press = Add(new Push("Press it…"), 292, 92, 94, 33);
                press.Clicked += Record;
                Note("Held down for as long as you hold the mouse button.", 137);
                break;
            case "macro":
                var slots = main.View.Texts("macro_slots");
                if (slots.Count == 0) { Note("There are no macros yet. Close this and click + New under Macros.", 61); break; }
                if (!slots.Contains(form["macro"])) form["macro"] = slots[0];
                bool times = all.At("how").Text(form["how"]) == "x";
                Choice("macro", slots, 16, 59, 370);
                Choice("how", all.At("how").Keys, 16, 102, times ? 276 : 370, true);
                if (times) Field("times", 300, 102, 86);
                break;
            case "open":
                var target = Field("target", 16, 59, 283);
                Add(new Push("Browse…"), 307, 59, 79, 33).Clicked += delegate
                {
                    var d = new Microsoft.Win32.OpenFileDialog { Title = "What should the button open?", Filter = "All files|*.*", DereferenceLinks = false };
                    if (d.ShowDialog(this) == true) target.Text = d.FileName;
                };
                Note("A program, file, folder or web address. This needs GloryMouseUnlock running in the background: turn on Start with "
                     + "Windows at the bottom of the main window.", 104);
                break;
        }
    }

    void SetMod(string mod, bool on)
    {
        mods.Remove(mod);
        if (on) mods.Add(mod);
        ticks[mod].Show(on);
    }

    void Record()
    {
        recording = true;
        held.Clear();
        press.Text = "Waiting…";
        Say("Press the key or combination now");
        Keyboard.Focus(this);
    }

    void StopRecording()
    {
        if (!recording) return;
        recording = false;
        Say("");
        press.Text = "Press it…";
    }

    void Down(object sender, KeyEventArgs e)
    {
        if (!recording) return;
        e.Handled = true;
        string key = KeyName(e);
        if (key == null) { Say("The mouse can't send that key", true); return; }
        if (held.Count == 0)
        {
            foreach (var m in Mods) SetMod(m, false);
            keys.SelectedItem = NoKey;
        }
        string mod = (key.StartsWith("Right") ? key.Substring(5) : key).ToLowerInvariant();
        if (Mods.Contains(mod)) { held.Add(mod); SetMod(mod, true); }
        else
        {
            keys.SelectedItem = main.Fixed.At("key_names").Text(key);
            StopRecording();
        }
    }

    void Up(object sender, KeyEventArgs e)
    {
        if (!recording) return;
        if (e.Key == Key.Snapshot) { Down(sender, e); return; }  // Windows only tells when this one is let go
        e.Handled = true;
        if (held.Count > 0) StopRecording();  // a modifier by itself
    }

    protected override void Save()
    {
        StopRecording();
        var answer = form.ToDictionary(p => p.Key, p => (object)p.Value);
        answer["mods"] = Mods.Where(mods.Contains).ToArray();
        Send(Bridge.Ask("bind", "button", button.Text("button"), "form", answer));
    }
}

/// Record or write one macro.
class MacroDialog : Popup_
{
    static readonly string[,] Help = { { "A   F5   Enter   left-click   wheel-up", "press and let go" }, { "ctrl+shift+Escape", "a combination" },
                                       { "+W   -W", "hold down, let go" }, { "250ms", "wait" }, { "\"Hello!\"", "type this (US keyboard)" } };
    readonly int slot;
    readonly TextBox name, text;
    readonly Push record = new Push("Record") { Focusable = false };
    readonly Tick timing = new Tick("Keep my timing") { On = true, Focusable = false };
    readonly Words count = new Words("", "dim", 13, null, 1);
    readonly List<object[]> events = new List<object[]>();
    readonly Stopwatch clock = new Stopwatch();
    bool recording, writing, saveNext;

    public MacroDialog(MainWindow main, int slot, Map old) : base(main, "Macro " + slot, 468, 439)
    {
        this.slot = slot;
        Put(new Words("Name"), 18, 20, 42, 21);
        name = Put(new TextBox { Text = old == null ? "Macro " + slot : old.Text("name") }, 65, 14, 387, 33);
        text = Put(new TextBox { TextWrapping = TextWrapping.Wrap, AcceptsReturn = true, VerticalContentAlignment = VerticalAlignment.Top,
                                 Padding = new Thickness(7, 8, 4, 6), VerticalScrollBarVisibility = ScrollBarVisibility.Auto }, 16, 57, 436, 130);
        text.Text = old == null ? "" : old.Text("text");
        Put(record, 16, 197, 108, 31).Clicked += Toggle;
        Put(timing, 136, 201, 125, 23);
        Put(count, 300, 202, 150, 21);
        Put(new Words("You can also write it yourself:"), 18, 242, 300, 21);
        for (int i = 0; i < Help.GetLength(0); i++)
        {
            Put(new Words(Help[i, 0], "fg", 14), 18, 265 + 23 * i, 225, 23);
            Put(new Words(Help[i, 1]), 251, 266 + 23 * i, 200, 21);
        }
        if (old != null) Put(new Push("Delete"), 231, 392, 62, 31).Clicked += delegate { Send(Bridge.Ask("macro", "slot", slot)); };

        text.PreviewKeyDown += (s, e) => Pressed(e, "down");
        text.PreviewKeyUp += (s, e) =>
        {
            if (e.Key == Key.Snapshot) Pressed(e, "down");  // Windows only tells when this one is let go
            Pressed(e, "up");
        };
        text.PreviewMouseDown += (s, e) => Clicked_(e, "down");
        text.PreviewMouseUp += (s, e) => Clicked_(e, "up");
        text.PreviewMouseWheel += (s, e) =>
        {
            if (!recording) return;
            e.Handled = true;
            string way = e.Delta > 0 ? "wheel-up" : "wheel-down";
            Add("down", way);
            Add("up", way);
        };
        text.LostKeyboardFocus += delegate { if (recording) Toggle(); };
        text.TextChanged += delegate { Count(); };
        Count();
    }

    void Count()
    {
        main.Bridge.Send(Bridge.Ask("count", "text", text.Text), a =>
            count.Show(a["count"] == null ? "" : a.Text("count") + " of " + main.Fixed.Text("max_steps") + " steps"), "count");
    }

    void Toggle()
    {
        recording = !recording;
        record.Text = recording ? "Stop" : "Record";
        if (recording)
        {
            events.Clear();
            clock.Restart();
            Say("Recording: press keys, or click and scroll in the box");
            text.Clear();
            text.Focus();
            return;
        }
        Say("");
        if (events.Count == 0) return;
        writing = true;
        main.Bridge.Send(Bridge.Ask("record", "events", events.ToArray(), "end", clock.Elapsed.TotalMilliseconds, "timing", timing.On), a =>
        {
            writing = false;
            text.Text = a.Text("text");
            if (a.Has("error")) Say(a.Text("error"), true);
            else if (saveNext) Save();
            saveNext = false;
        });
    }

    void Add(string action, string key)
    {
        var last = events.LastOrDefault(e => (string)e[1] == key);
        if ((last == null ? "up" : (string)last[0]) != action)  // the same again: a held key repeating, or one that went down before recording started
            events.Add(new object[] { action, key, clock.Elapsed.TotalMilliseconds });
    }

    void Pressed(KeyEventArgs e, string action)
    {
        if (!recording) return;
        e.Handled = true;
        string key = KeyName(e);
        if (key != null) Add(action, key);
        else if (action == "down") Say("The mouse can't send that key, so it's left out", true);
    }

    void Clicked_(MouseButtonEventArgs e, string action)
    {
        if (!recording) return;
        e.Handled = true;
        if (e.ChangedButton <= MouseButton.Right)
            Add(action, e.ChangedButton == MouseButton.Left ? "left-click" : e.ChangedButton == MouseButton.Middle ? "middle-click" : "right-click");
    }

    protected override void Save()
    {
        if (recording) Toggle();
        if (writing) { saveNext = true; return; }
        if (text.Text.Trim() == "") { Say("A macro needs at least one key", true); return; }
        Send(Bridge.Ask("macro", "slot", slot, "name", name.Text, "text", text.Text));
    }
}
