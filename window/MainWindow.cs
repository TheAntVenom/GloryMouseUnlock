// The main window: everything on one screen. It shows what window.py says (see view() there) and sends back what's clicked.
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Threading;

class MainWindow : Window
{
    const string Ready = "Ready", ReadyLive = "Ready. This effect keeps playing after you close the window.";
    const string CoreOpen = "Glorious Core is open and may overwrite changes made here.";
    const string Locked = "The left button always stays a left click, so you can't lose it by accident.";

    public readonly Bridge Bridge = new Bridge();
    public Map Fixed;  // choices that never change, from window.py
    public Map View;  // the settings shown
    public bool Busy;  // a pop-up is open

    readonly Canvas sheet = new Canvas { Width = 1056, Height = 628 };
    readonly DispatcherTimer poll = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(1200) };
    readonly List<Card> profiles = new List<Card>();
    readonly List<ActionRow> rows = new List<ActionRow>();
    readonly List<MacroTile> macros = new List<MacroTile>();
    readonly List<StageTile> stages = new List<StageTile>();
    readonly Words device, deviceNote, owner, version, status, statusLong, brightText, speedText, debounceText;
    readonly Words statusSecond;
    readonly Dot dot = new Dot();
    readonly ComboBox mode, idle;
    readonly Chips chips = new Chips();
    readonly Push fewer = new Push("−"), more = new Push("+"), dropper = new Push("Read from mouse"), creator = new Push("Open the effects creator", "line");
    readonly Push sync = new Push("Read settings again"), reset = new Push("Factory reset…");
    readonly TextBox hex;
    readonly Slide bright = new Slide("Brightness", 100), speed = new Slide("Speed", 100), debounce = new Slide("Debounce", 16);
    readonly Segments polling = new Segments("Polling rate", "125", "250", "500", "1000"), liftOff = new Segments("Lift-off distance", "Low", "High");
    readonly Tick motion = new Tick("Motion sync"), autostart = new Tick("Start with Windows");
    readonly Outline outline;

    bool filling;  // true while showing settings, so that doesn't send commands
    string seen;  // the settings shown last, to redraw only when something changed
    string message = "", messageColour = "dim";  // in the bottom bar
    List<string> colours = new List<string> { "ff0000" };  // of the effect shown; `picked` is the one the colour box edits
    int picked;
    readonly Dictionary<string, List<string>> palettes = new Dictionary<string, List<string>>();  // last seen, for effects that use several
    bool useColour = true;

    public MainWindow()
    {
        Title = "GloryMouseUnlock";
        Icon = App.Picture("icon.ico");
        ResizeMode = ResizeMode.CanMinimize;
        SizeToContent = SizeToContent.WidthAndHeight;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        App.Dress(this);
        Content = sheet;

        // ---- every control, with its left, top, width and height ----
        Put(new Sheet(new Rect(14, 14, 1028, 51), new Rect(14, 77, 304, 473), new Rect(330, 77, 408, 293), new Rect(330, 382, 408, 168),
                      new Rect(750, 77, 292, 473), new Rect(14, 562, 1028, 52)), 0, 0, 1056, 628);
        Put(new Logo(), 30, 28, 22, 22);
        Put(new Words("GMU Config", "fg", 17, Look.Bold), 64, 26, 110, 27);
        Put(new Words("Profile"), 197, 29, 45, 21);
        for (int i = 1; i <= 3; i++)
        {
            int n = i;
            var card = Put(new Card(i.ToString()), i == 1 ? 246 : i == 2 ? 306 : 368, 24, i == 1 ? 53 : 55, 31);
            card.Clicked += delegate { Command("profile", "profile", n.ToString()); };
            profiles.Add(card);
        }
        deviceNote = Put(new Words("", "dim", 13, null, 1), 600, 29, 426, 21);
        device = Put(new Words("Looking for the mouse…", "fg", 14, null, 1), 600, 28, 426, 23);
        Put(dot, 869, 35, 8, 8);

        // lighting
        Title_("Lighting", 30);
        mode = Choice(30, 121, 272, ChangeMode);
        Caption("Colors", 30, 166);
        Put(chips, 30, 192, 272, 34);
        chips.Picked += PickColour;
        Put(fewer, 250, 194, 24, 29).Clicked += delegate { ChangeCount(-1); };
        Put(more, 278, 194, 24, 29).Clicked += delegate { ChangeCount(1); };
        fewer.Say = "Fewer colors";
        more.Say = "More colors";
        hex = Put(new TextBox { FontFamily = Look.Mono.FontFamily, MaxLength = 9 }, 30, 232, 132, 32);
        hex.SetResourceReference(Control.ForegroundProperty, "value");
        hex.KeyDown += (s, e) => { if (e.Key == Key.Enter) { e.Handled = true; SetHex(); } };
        hex.LostKeyboardFocus += delegate { SetHex(); };
        Put(dropper, 170, 232, 132, 32).Clicked += delegate { Command("capture", "capture"); };
        brightText = Slider(bright, "Brightness", 30, 275, 272, "%", ApplyBrightness);
        speedText = Slider(speed, "Speed", 30, 332, 272, "%", ApplyLighting);
        Caption("Turn off when not moved for", 30, 390);
        idle = Choice(30, 416, 272, delegate
        {
            string m = Fixed.At("lights_off").Text((string)idle.SelectedItem);
            if (m != "") Command("idle", "lights-off-after", m);
        });
        Put(creator, 30, 467, 272, 37).Clicked += delegate
        {
            Status("Opening the effects creator in your browser…");
            Bridge.Send(Bridge.Ask("creator"), Finished);
        };
        owner = Put(new Words(""), 32, 513, 268, 21);

        // buttons
        Title_("Buttons", 346);
        outline = Put(new Outline(App.Picture("mouse.png")), 346, 146, 104, 182);
        var names = new[] { "Left", "Right", "Wheel click", "DPI button", "Side, front", "Side, back" };
        for (int i = 0; i < names.Length; i++)
        {
            int n = i;
            var row = Put(new ActionRow(i + 1, names[i], i == 0, outline.Aim), 464, 132 + 36 * i, 258, 31);
            row.Clicked += delegate
            {
                if (n == 0) Status(Locked);
                else Open(() => new ButtonDialog(this, View.Maps("buttons")[n]));
            };
            rows.Add(row);
        }

        // macros
        Title_("Macros", 346, 394);
        for (int i = 0; i < 6; i++)
        {
            int n = i, c = i % 3;
            var tile = Put(new MacroTile(), c == 0 ? 346 : c == 1 ? 479 : 604, i < 3 ? 426 : 484, c == 0 ? 125 : c == 1 ? 117 : 118, 50);
            tile.Clicked += delegate { Open(() => new MacroDialog(this, n + 1, View.Maps("macros")[n])); };
            macros.Add(tile);
        }

        // DPI
        Title_("DPI", 766);
        for (int i = 0; i < 6; i++)
        {
            int n = i;
            var tile = Put(new StageTile(), i % 2 == 0 ? 766 : 904, 121 + 59 * (i / 2), i % 2 == 0 ? 130 : 122, 51);
            tile.Clicked += delegate { UseStage(n); };
            tile.Edit += delegate { EditStage(n); };
            tile.Colour += delegate { PickStageColour(n); };
            tile.Remove += delegate { RemoveStage(n); };
            stages.Add(tile);
        }
        Caption("Polling rate (Hz)", 766, 308);
        Put(polling, 766, 334, 260, 31).Chosen += v => Command("polling", "polling", v);
        Caption("Lift-off distance", 766, 377);
        Put(liftOff, 766, 403, 260, 31).Chosen += v => Command("lod", "lod", Fixed.At("lift_off").Text(v));
        debounceText = Slider(debounce, "Debounce", 766, 445, 260, " ms", () => Command("debounce", "debounce", debounce.Value.ToString()));
        Put(motion, 766, 505, 105, 23).Clicked += delegate { Command("motion", "motion-sync", motion.On ? "on" : "off"); };

        // the bottom bar
        Put(autostart, 28, 576, 148, 23).Clicked += delegate
        {
            Bridge.Send(Bridge.Ask("autostart", "on", autostart.On), a =>
            {
                if (a["autostart"] != null) autostart.Show(a.Yes("autostart"));
                if (a.Has("error")) Status(a.Text("error"), true);
            });
        };
        status = Put(new Words(""), 200, 572, 256, 32);
        statusLong = Put(new Words("", "dim", 12), 200, 572, 256, 16);
        statusSecond = Put(new Words("", "dim", 12), 200, 587, 256, 16);
        version = Put(new Words("", "dim", 13, null, 1), 460, 577, 285, 21);
        Put(sync, 759, 572, 143, 31).Clicked += delegate { Command("sync", "sync"); };
        Put(reset, 914, 572, 114, 31).Clicked += FactoryReset;

        sheet.IsHitTestVisible = false;  // until there's something to show
        fewer.Visibility = more.Visibility = Visibility.Hidden;
        ShowVersion(null);
        Status("Looking for the mouse…");
        PreviewMouseDown += (s, e) =>  // a click anywhere else finishes typing
        {
            var box = Keyboard.FocusedElement as TextBox;
            if (box != null && !box.IsMouseOver) Keyboard.Focus(this);
        };
        Focusable = true;
        FocusVisualStyle = null;

        Bridge.Send(Bridge.Ask("hello"), a =>
        {
            if (a["fixed"] != null) Begin(a);
            if (a.Has("error")) Status(a.Text("error"), true);
            Appear();
        });
        poll.Tick += delegate { Look_(); };
        poll.Start();
    }

    public void Appear() { if (!IsVisible) Show(); }

    // ---- building blocks -------------------------------------------------------------------------------------
    T Put<T>(T e, double x, double y, double w, double h) where T : FrameworkElement
    {
        Canvas.SetLeft(e, x);
        Canvas.SetTop(e, y);
        e.Width = w;
        e.Height = h;
        sheet.Children.Add(e);
        return e;
    }

    void Title_(string text, double x, double y = 89) { Put(new Words(text, "fg", 15, Look.Strong), x + 2, y, 200, 24); }
    void Caption(string text, double x, double y) { Put(new Words(text), x + 2, y, 200, 21); }

    ComboBox Choice(double x, double y, double w, Action chosen)
    {
        var box = Put(new ComboBox(), x, y, w, 33);
        App.Tame(box);
        box.SelectionChanged += delegate
        {
            if (filling || box.SelectedItem == null) return;
            chosen();
            if (!box.IsDropDownOpen) return;
            box.IsDropDownOpen = false;
            Keyboard.Focus(this);
        };
        return box;
    }

    Words Slider(Slide slide, string caption, double x, double y, double w, string unit, Action done)
    {
        Caption(caption, x, y);
        var text = Put(new Words("", "fg", 13, null, 1), x + w - 62, y, 60, 21);
        Put(slide, x, y + 26, w, 20);
        slide.Changed += delegate { text.Show(slide.IsEnabled ? slide.Value + unit : "–"); };
        slide.Done += done;
        return text;
    }

    // ---- commands --------------------------------------------------------------------------------------------
    void Command(string key, params string[] args)
    {
        if (filling) return;
        Status("…");
        Bridge.Send(Bridge.Ask("run", "args", args), Finished, key);
    }

    /// After a command: show the new settings, and what went wrong if anything did.
    public void Finished(Map answer)
    {
        if (answer["view"] != null) Fill(answer.At("view"), true);
        if (answer.Has("error")) Status(answer.Text("error"), true);
    }

    /// Pick up changes made by the Stream Deck, the command line or outside GloryMouseUnlock.
    void Look_()
    {
        if (!Busy && Look.Dark != Look.SystemIsDark())
        {
            Look.Use(!Look.Dark);
            App.Dress(this);
            foreach (var d in sheet.Children.OfType<Drawn>()) d.Refresh();
        }
        if (!Bridge.Idle || bright.Dragging || speed.Dragging || debounce.Dragging) return;
        if (Fixed == null)
            Bridge.Send(Bridge.Ask("hello"), a =>
            {
                if (a["fixed"] != null) Begin(a);
                if (a.Has("error")) Status(a.Text("error"), true);
            });
        else
            Bridge.Send(Bridge.Ask("run"), a =>
            {
                if (a["view"] != null) Fill(a.At("view"), false);
                if (a.Has("error")) Status(a.Text("error"), true);
            }, "poll");
    }

    Map Mode()
    {
        return View.Maps("modes").FirstOrDefault(m => m.Text("label") == (string)mode.SelectedItem) ?? View.Maps("modes")[0];
    }

    string Colour { get { return colours[Math.Min(picked, colours.Count - 1)]; } }

    /// Another effect was picked: give it as many colours as it uses.
    void ChangeMode()
    {
        var m = Mode();
        string name = m.Text("name");
        if (m.Yes("color"))
        {
            List<string> last;
            if (palettes.TryGetValue(name, out last)) colours = last.ToList();
            else
            {
                colours = new List<string> { Colour };
                if (name == "rave") colours.Add(colours[0] == "0000ff" ? "ff0000" : "0000ff");
            }
            picked = 0;
        }
        ApplyLighting();
    }

    void ApplyLighting()
    {
        var m = Mode();
        string name = m.Text("name"), b = bright.Value.ToString(), s = speed.Value.ToString();
        if (m.Text("kind") == "custom") Command("lighting", "play", "--", name);  // its colours and speed are set in the effects creator
        else if (m.Text("kind") == "live") Command("lighting", "live", name, "--color", Colour, "--speed", s, "--brightness", b);
        else if (name == "off") Command("lighting", "off");
        else if (name == "solid") Command("lighting", "color", Colour, "--brightness", b);
        else
        {
            var args = new List<string> { "effect", name, "--speed", s, "--brightness", b };
            if (m.Yes("color")) { args.Add("--colors"); args.AddRange(colours.Take(m.Number("most"))); }
            Command("lighting", args.ToArray());
        }
    }

    void ApplyBrightness() { if (Mode().Text("name") != "off") Command("lighting", "brightness", bright.Value.ToString()); }

    void ChangeCount(int step)
    {
        if (step > 0) { colours.Add(Colour); picked = colours.Count - 1; }
        else { colours.RemoveAt(picked); picked = Math.Min(picked, colours.Count - 1); }
        ShowColours();
        ApplyLighting();
    }

    void SetColour(string hexadecimal)
    {
        colours[Math.Min(picked, colours.Count - 1)] = hexadecimal;
        ShowColours();
        ApplyLighting();
    }

    void PickColour(int i)
    {
        picked = i;
        ShowColours();
        string c = App.AskColour(this, Colour);
        if (c != null) SetColour(c);
    }

    void SetHex()
    {
        if (!useColour || filling) return;
        string v = hex.Text.Trim().TrimStart('#').ToLowerInvariant();
        if (Regex.IsMatch(v, "^[0-9a-f]{6}$") && v != Colour) SetColour(v);
        else ShowColours();
    }

    // ---- DPI stages ------------------------------------------------------------------------------------------
    void SendStages(List<string> all, int stage)
    {
        if (stage == View.Number("stage") && all.SequenceEqual(Stages())) return;
        Command("stages", new[] { "dpi-stages" }.Concat(all).Concat(new[] { "--stage", stage.ToString() }).ToArray());
    }

    List<string> Stages() { return View.Maps("stages").Select(s => s.Text("dpi") + ":" + s.Text("color")).ToList(); }

    void UseStage(int i)
    {
        var now = View.Maps("stages");
        if (i < now.Count) { Command("dpi", "dpi-stage", (i + 1).ToString()); return; }
        var all = Stages();
        var fresh = Fixed.Texts("stage_colors");
        string colour = fresh.FirstOrDefault(c => now.All(s => s.Text("color") != c)) ?? fresh[0];
        all.Add(Math.Min(View.Number("dpi_max"), now.Last().Number("dpi") * 2) + ":" + colour);
        SendStages(all, View.Number("stage"));
    }

    void EditStage(int i)
    {
        var tile = stages[i];
        var box = Put(new TextBox { Text = tile.Dpi, FontFamily = Look.Mono.FontFamily, Padding = new Thickness(2, 0, 2, 0), MaxLength = 6 },
                      Canvas.GetLeft(tile) + 33, Canvas.GetTop(tile) + 5, 64, 27);
        box.SetResourceReference(Control.ForegroundProperty, "value");
        bool open = true;
        Action<bool> done = keep =>
        {
            if (!open) return;
            open = false;
            string typed = box.Text.Trim();
            sheet.Children.Remove(box);
            if (keep) ChangeStage(i, typed);
        };
        box.KeyDown += (s, e) =>
        {
            if (e.Key != Key.Enter && e.Key != Key.Escape) return;
            e.Handled = true;
            done(e.Key == Key.Enter);
        };
        box.LostKeyboardFocus += delegate { done(true); };
        box.SelectAll();
        box.Focus();
    }

    void ChangeStage(int i, string typed)
    {
        var all = Stages();
        if (i >= all.Count || typed == all[i].Split(':')[0]) return;
        int v, low = Fixed.Number("dpi_min"), top = View.Number("dpi_max"), step = Fixed.Number("dpi_step");
        if (!int.TryParse(typed, out v) || v < low || v > top) { Status("DPI goes from " + low + " to " + top, true); return; }
        all[i] = (int)Math.Round(v / (double)step) * step + ":" + all[i].Split(':')[1];
        SendStages(all, View.Number("stage"));
    }

    void RemoveStage(int i)
    {
        var all = Stages();
        if (all.Count < 2) return;
        all.RemoveAt(i);
        int stage = View.Number("stage");
        SendStages(all, Math.Min(all.Count, i < stage - 1 ? stage - 1 : stage));
    }

    void PickStageColour(int i)
    {
        string c = App.AskColour(this, View.Maps("stages")[i].Text("color"));
        if (c != null) Command("dpi-color", "dpi-color", (i + 1).ToString(), c);
    }

    // ---- pop-ups ---------------------------------------------------------------------------------------------
    void Open(Func<Window> make)
    {
        if (Busy || View == null) return;
        Busy = true;
        try { make().ShowDialog(); }
        finally { Busy = false; }
    }

    void FactoryReset()
    {
        Busy = true;
        var answer = App.Confirm(this, "This puts lighting, DPI and buttons back to how the mouse came, on all 3 profiles. Your macros and saved "
                                 + "effects stay.\n\nThis can't be undone.", "Factory reset");
        Busy = false;
        if (answer) Command(null, "factory-reset", "--yes");
    }

    // ---- showing the settings --------------------------------------------------------------------------------
    void Begin(Map hello)
    {
        Fixed = hello.At("fixed");
        filling = true;
        autostart.Show(hello.Yes("autostart"));
        filling = false;
        if (hello["view"] == null) return;
        Fill(hello.At("view"), true);
    }

    void Fill(Map v, bool force)
    {
        string now = v.Json();
        bool typing = Keyboard.FocusedElement is TextBox && IsActive && !Busy;
        if (!force && (now == seen || typing || mode.IsDropDownOpen || idle.IsDropDownOpen || bright.Dragging || speed.Dragging || debounce.Dragging)) return;
        seen = now;
        bool back = View != null && !View.Yes("found");  // it was unplugged
        View = v;
        sheet.IsHitTestVisible = true;
        filling = true;
        try
        {
            var d = v.At("device");
            device.Show(d.Text("name"));
            deviceNote.Show(d.Text("note"));
            dot.Show(d.Text("dot"));
            PlaceDevice();
            owner.Show(v.At("owner").Text("text"), v.At("owner").Yes("warn") ? "warn" : "dim");
            for (int i = 0; i < 3; i++) profiles[i].Show(v.Number("profile") == i + 1);

            Offer(mode, v.Maps("modes").Select(m => m.Text("label")).ToList(), v.Text("mode"));
            var shown = Mode();
            if (v.Has("colors"))
            {
                colours = v.Texts("colors");
                picked = Math.Min(picked, colours.Count - 1);
                if (shown.Number("most") > 1) palettes[shown.Text("name")] = colours.ToList();
            }
            useColour = shown.Yes("color");
            bright.IsEnabled = shown.Text("name") != "off" || shown.Text("kind") == "custom";
            speed.IsEnabled = shown.Yes("speed");
            bright.Show(v.Number("brightness"));
            speed.Show(v.Number("speed"));
            ShowColours();
            dropper.IsEnabled = sync.IsEnabled = v.Yes("readback");
            reset.IsEnabled = idle.IsEnabled = v.Yes("extras");
            Offer(idle, Fixed.At("lights_off").Keys, v.Text("lights_off"));

            var actions = v.Maps("buttons");
            for (int i = 0; i < rows.Count; i++) rows[i].Show(actions[i].Text("action"));
            var saved = v.Maps("macros");
            for (int i = 0; i < macros.Count; i++)
                macros[i].Show(saved[i] == null ? null : saved[i].Text("name"), saved[i] == null ? null : saved[i].Text("used"), v.Yes("extras"));

            var dpi = v.Maps("stages");
            for (int i = 0; i < stages.Count; i++)
                stages[i].Show(i < dpi.Count ? dpi[i].Text("dpi") : null, i < dpi.Count ? dpi[i].Text("color") : null,
                               i == v.Number("stage") - 1, dpi.Count == 1, i == dpi.Count);
            polling.Show(v.Text("polling"));
            liftOff.Show(v.Text("lift_off"));
            debounce.Show(v.Number("debounce"));
            motion.Show(v.Yes("motion_sync"));
            ShowVersion(v.Text("firmware"));
            if (v.Yes("found") && (force || back || message == Ready || message == ReadyLive || message == CoreOpen))
                Status(v.Yes("live") ? ReadyLive : Ready);
        }
        finally { filling = false; }
    }

    /// The choices of a drop-down list; the one in use may be one it doesn't offer.
    static void Offer(ComboBox box, List<string> choices, string chosen)
    {
        if (!choices.Contains(chosen)) choices.Add(chosen);
        if (box.ItemsSource == null || !choices.SequenceEqual((List<string>)box.ItemsSource)) box.ItemsSource = choices;
        box.SelectedItem = chosen;
    }

    /// The device's name sits right before its note, and the dot before that.
    void PlaceDevice()
    {
        double note = Look.Letters(deviceNote.Text, Look.Plain, 13, Look.Of("dim")).Width;
        double name = Look.Letters(device.Text, Look.Plain, 14, Look.Of("fg")).Width;
        double right = 1026 - (note > 0 ? Math.Round(note) + 12 : 0);
        device.Width = right - 600;
        Canvas.SetLeft(dot, right - Math.Round(name) - 20);
    }

    /// The colours, or an empty crossed-out box when the effect doesn't use any.
    void ShowColours()
    {
        var m = Mode();
        bool was = filling;
        filling = true;
        hex.Text = useColour ? "#" + Colour : "";
        hex.IsEnabled = useColour;
        filling = was;
        bool count = useColour && m.Text("kind") == "builtin" && m.Number("most") > 2;  // the effect that can have more or fewer colours
        chips.Width = count ? 212 : 272;
        chips.Show(useColour ? colours : new List<string>(), picked);
        fewer.Visibility = more.Visibility = count ? Visibility.Visible : Visibility.Hidden;
        more.IsEnabled = colours.Count < m.Number("most");
        fewer.IsEnabled = colours.Count > 1;
    }

    void ShowVersion(string firmware)
    {
        version.Show("GMU GUI v" + App.Version + (string.IsNullOrEmpty(firmware) ? "" : "  ·  mouse firmware " + firmware));
    }

    /// One short message in the bottom bar: on one line, or smaller on two. The whole text of a long one is in the log.
    public void Status(string text, bool error = false)
    {
        bool core = View != null && View.Yes("core"), calm = text == Ready || text == ReadyLive || text == CoreOpen;
        if (!error && calm) text = core ? CoreOpen : text == CoreOpen ? Ready : text;
        message = text;
        messageColour = error ? "error" : text == CoreOpen ? "warn" : "dim";
        string first = text, second = "";
        bool fits = Look.Letters(text, Look.Plain, 13, Look.Of("dim")).Width <= 250;
        if (!fits)
        {
            var words = text.Split(' ');
            int n = words.Length;
            while (n > 1 && Look.Letters(string.Join(" ", words.Take(n)), Look.Plain, 12, Look.Of("dim")).Width > 250) n--;
            first = string.Join(" ", words.Take(n));
            second = string.Join(" ", words.Skip(n));
        }
        status.Show(fits ? text : "", messageColour);
        statusLong.Show(fits ? "" : first, messageColour);
        statusSecond.Show(second, messageColour);
    }
}
