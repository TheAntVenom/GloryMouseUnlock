// The window's own controls. Each draws itself as part of one picture that Windows keeps, so nothing has to be drawn again
// when the window comes back. All places and sizes are in pixels at 100% scaling.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Windows;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Input;
using System.Windows.Media;

/// Colours and fonts. The names are also the resource names used in Styles.xaml.
static class Look
{
    static readonly Dictionary<string, string[]> Colours = new Dictionary<string, string[]> {  // dark, light
        { "bg", new[] { "#111111", "#e9ebf0" } }, { "panel", new[] { "#1a1a1e", "#ffffff" } }, { "field", new[] { "#242834", "#f3f4f8" } },
        { "hover", new[] { "#2c3140", "#e7e9f0" } }, { "edge", new[] { "#333846", "#cdd1db" } }, { "idle", new[] { "#565b6b", "#a3a8b5" } },
        { "fg", new[] { "#f2f4f8", "#1b1c20" } }, { "dim", new[] { "#a6a9b3", "#5d606a" } }, { "accent", new[] { "#ff5a1f", "#ff5a1f" } },
        { "wash", new[] { "#3a2729", "#ffe9e0" } }, { "value", new[] { "#ff9d7a", "#b03a08" } }, { "warn", new[] { "#ffb547", "#8a5200" } },
        { "error", new[] { "#ff6b6b", "#c22a2a" } }, { "good", new[] { "#3ecf6e", "#1f9d4d" } }, { "onaccent", new[] { "#1b0a03", "#1b0a03" } } };
    static readonly Dictionary<string, Brush> brushes = new Dictionary<string, Brush>();

    public static bool Dark;
    public static readonly Typeface Plain = new Typeface("Segoe UI"), Strong = new Typeface("Segoe UI Semibold"), Mono = new Typeface(
        Fonts.SystemFontFamilies.Any(f => f.Source == "Cascadia Mono") ? "Cascadia Mono" : "Consolas"),
        Bold = new Typeface(new FontFamily("Segoe UI"), FontStyles.Normal, FontWeights.Bold, FontStretches.Normal);

    /// Windows' "Choose your mode" setting for apps.
    public static Func<bool> SystemIsDark = () =>
        (Microsoft.Win32.Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme", 1) as int?) == 0;

    public static void Use(bool dark)
    {
        Dark = dark;
        foreach (var c in Colours)
            Application.Current.Resources[c.Key] = brushes[c.Key] = Hex(c.Value[dark ? 0 : 1]);
    }

    public static Brush Of(string name) { return brushes[name]; }

    public static Brush Hex(string colour)
    {
        var b = new SolidColorBrush((Color)ColorConverter.ConvertFromString("#" + colour.TrimStart('#')));
        b.Freeze();
        return b;
    }

    public static FormattedText Letters(string text, Typeface font, double size, Brush colour)
    {
#pragma warning disable 618
        return new FormattedText(text ?? "", CultureInfo.CurrentCulture, FlowDirection.LeftToRight, font, size, colour, null, TextFormattingMode.Display);
#pragma warning restore 618
    }
}

/// A control that draws itself: subclasses fill in Draw(). Enter and the space bar do the same as a click.
abstract class Drawn : FrameworkElement
{
    public string Say;  // its name for screen readers
    public event Action Clicked;
    protected DrawingContext dc;
    protected bool Hot { get { return IsMouseOver && IsEnabled; } }
    protected bool Lit { get { return IsEnabled && (IsMouseOver || IsKeyboardFocused); } }

    protected Drawn()
    {
        Focusable = true;
        FocusVisualStyle = null;
        Cursor = Cursors.Hand;
        MouseEnter += delegate { Refresh(); };
        MouseLeave += delegate { Refresh(); };
        IsKeyboardFocusedChanged += delegate { Refresh(); };
        IsEnabledChanged += delegate { Refresh(); };
    }

    /// For the ones that are only there to look at.
    protected void Passive() { Focusable = false; Cursor = null; IsHitTestVisible = false; }

    public void Refresh() { InvalidateVisual(); }
    public void Click() { if (IsEnabled && Clicked != null) Clicked(); }
    protected virtual void Press(Point p) { Click(); }
    protected abstract void Draw(int w, int h);

    protected override void OnRender(DrawingContext context)
    {
        dc = context;
        dc.DrawRectangle(Brushes.Transparent, null, new Rect(RenderSize));  // so that all of it can be clicked
        if (ActualWidth > 0) Draw((int)Math.Round(ActualWidth), (int)Math.Round(ActualHeight));
        dc = null;
    }

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e) { e.Handled = true; Press(e.GetPosition(this)); }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        if (e.Key == Key.Enter || e.Key == Key.Space) { e.Handled = true; Click(); }
    }

    // right and bottom are just outside the box
    protected void Box(double left, double top, double right, double bottom, Brush fill, Brush edge, double r = 6, bool dashed = false)
    {
        dc.PushGuidelineSet(new GuidelineSet(new[] { left, right }, new[] { top, bottom }));
        var area = new Rect(left, top, Math.Max(0, right - left), Math.Max(0, bottom - top));
        if (edge == null) dc.DrawRoundedRectangle(fill, null, area, r, r);
        else
        {
            var pen = new Pen(edge, 1);
            if (dashed) pen.DashStyle = new DashStyle(new double[] { 3, 3 }, 0);
            if (area.Width > 1 && area.Height > 1) area.Inflate(-.5, -.5);
            dc.DrawRoundedRectangle(fill, pen, area, r - .5, r - .5);
        }
        dc.Pop();
    }

    /// side: -1 starts at x, 0 is centred on it, 1 ends there. y is the middle. Cut off with … when wider than `most`.
    protected double Write(string text, double x, double y, int side, Brush colour, Typeface font = null, double size = 13, double most = 0)
    {
        var t = Look.Letters(text, font ?? Look.Plain, size, colour);
        double w = t.WidthIncludingTrailingWhitespace;
        if (most > 0 && w > most) { w = t.MaxTextWidth = most; t.MaxLineCount = 1; t.Trimming = TextTrimming.CharacterEllipsis; w = t.Width; }
        dc.DrawText(t, new Point(Math.Round(side < 0 ? x : side == 0 ? x - w / 2 : x - w), Math.Round(y - t.Height / 2)));
        return w;
    }

    /// The square that shows whether something is chosen.
    protected void Mark(double x, double y, bool on, bool lit = false)
    {
        dc.PushTransform(new TranslateTransform(x, y));
        dc.DrawRoundedRectangle(Look.Of("field"), new Pen(Look.Of(on || lit ? "accent" : "dim"), 1.5), new Rect(.75, .75, 15.5, 15.5), 3.3, 3.3);
        if (on) dc.DrawRoundedRectangle(Look.Of("accent"), null, new Rect(3.5, 3.5, 10, 10), 2, 2);
        dc.Pop();
    }

    protected override AutomationPeer OnCreateAutomationPeer() { return new Peer(this); }

    class Peer : FrameworkElementAutomationPeer, IInvokeProvider
    {
        readonly Drawn d;
        public Peer(Drawn d) : base(d) { this.d = d; }
        protected override string GetNameCore() { return d.Say ?? ""; }
        protected override AutomationControlType GetAutomationControlTypeCore()
        {
            return d.Focusable ? AutomationControlType.Button : AutomationControlType.Text;
        }
        public override object GetPattern(PatternInterface p) { return p == PatternInterface.Invoke && d.Focusable ? this : base.GetPattern(p); }
        public void Invoke() { d.Dispatcher.BeginInvoke(new Action(d.Click)); }
    }
}

/// The rounded boxes behind everything.
class Sheet : Drawn
{
    readonly Rect[] boxes;
    public Sheet(params Rect[] boxes) { this.boxes = boxes; Passive(); }
    protected override void Draw(int w, int h)
    {
        dc.DrawRectangle(Look.Of("bg"), null, new Rect(0, 0, w, h));
        foreach (var b in boxes) Box(b.Left, b.Top, b.Right, b.Bottom, Look.Of("panel"), Look.Of("edge"));
    }
}

/// Text that can't be clicked, in the middle of its own height.
class Words : Drawn
{
    string text, colour;
    readonly Typeface font;
    readonly double size;
    readonly int side;
    public Words(string text, string colour = "dim", double size = 13, Typeface font = null, int side = -1)
    {
        this.text = Say = text; this.colour = colour; this.size = size; this.font = font ?? Look.Plain; this.side = side;
        Passive();
    }
    public string Text { get { return text; } }
    public void Show(string text, string colour = null)
    {
        if (text == this.text && (colour == null || colour == this.colour)) return;
        this.text = Say = text; this.colour = colour ?? this.colour;
        Refresh();
    }
    protected override void Draw(int w, int h)
    {
        Write(text, side < 0 ? 0 : side > 0 ? w : w / 2.0, h / 2.0, side, Look.Of(colour), font, size, w);
    }
}

/// An ordinary button: "plain", "line" (accent outline) or "main" (filled).
class Push : Drawn
{
    string text;
    readonly string kind;
    public Push(string text, string kind = "plain") { this.text = Say = text; this.kind = kind; }
    public string Text { get { return text; } set { text = Say = value; Refresh(); } }
    protected override void Draw(int w, int h)
    {
        bool main = kind == "main", line = kind == "line", on = IsEnabled;
        string fill = !on ? main ? "edge" : "panel" : main ? "accent" : line ? Lit ? "wash" : "panel" : Hot ? "hover" : "field";
        string edge = !on ? "edge" : main ? Lit ? "fg" : "accent" : line ? "accent" : Hot ? "idle" : IsKeyboardFocused ? "dim" : "edge";
        Box(0, 0, w, h, Look.Of(fill), Look.Of(edge), 5);
        bool sign = text.Length == 1;  // + and −
        Write(text, w / 2.0, h / 2.0, 0, Look.Of(main ? on ? "onaccent" : "dim" : on ? "fg" : "idle"), sign ? Look.Plain : Look.Strong, sign ? 14 : 13);
    }
}

/// A profile button.
class Card : Drawn
{
    readonly string text;
    bool on;
    public Card(string text) { this.text = text; Say = "Profile " + text; }
    public void Show(bool on) { if (on != this.on) { this.on = on; Refresh(); } }
    protected override void Draw(int w, int h)
    {
        Box(0, 0, w, h, Look.Of("field"), Look.Of(on || Lit ? "accent" : "edge"));
        Mark(10, 7, on);
        Write(text, 38, h / 2.0, 0, Look.Of("fg"), Look.Strong, 14);
    }
}

/// A box to tick.
class Tick : Drawn
{
    readonly string text;
    public bool On;
    public Tick(string text) { this.text = Say = text; Clicked += delegate { On = !On; Refresh(); }; }
    public void Show(bool on) { if (on != On) { On = on; Refresh(); } }
    protected override void Draw(int w, int h)
    {
        Mark(2, 3, On, Lit);
        Write(text, 27, h / 2.0, -1, Look.Of("fg"), null, 14);
    }
}

/// A box to click.
abstract class Tile : Drawn
{
    protected bool chosen, empty;
    protected void Frame(int w, int h)
    {
        Box(0, 0, w, h, empty ? null : Look.Of(chosen ? "wash" : "field"), Look.Of(chosen || Lit ? "accent" : "edge"), 6, empty);
    }
}

/// One mouse button and what it does.
class ActionRow : Drawn
{
    readonly int number;
    readonly string name;
    readonly bool locked;
    string action = "";
    public ActionRow(int number, string name, bool locked, Action<int> pointed)
    {
        this.number = number; this.name = Say = name; this.locked = locked;
        if (locked) Cursor = Cursors.Arrow;
        DependencyPropertyChangedEventHandler told = delegate { pointed(IsMouseOver || IsKeyboardFocused ? number : 0); };
        IsMouseDirectlyOverChanged += told;
        IsKeyboardFocusedChanged += told;
    }
    public string Action { get { return action; } }
    public void Show(string action) { if (action != this.action) { this.action = action; Say = name + ": " + action; Refresh(); } }
    protected override void Draw(int w, int h)
    {
        bool lit = Lit && !locked;
        Box(0, 0, w, h, locked ? null : Look.Of("field"), Look.Of(lit ? "accent" : "edge"));
        Write(number.ToString(), 12, h / 2.0, -1, Look.Of(lit ? "accent" : "dim"));
        double end = 29 + Write(name, 29, h / 2.0, -1, Look.Of("dim"));
        Write(action, w - 12, h / 2.0, 1, Look.Of(locked ? "dim" : "fg"), locked ? Look.Plain : Look.Strong, 13, w - 12 - end - 12);
    }
}

class MacroTile : Tile
{
    string title, note;
    public MacroTile() { empty = true; Say = "New macro"; }
    public void Show(string title, string note, bool enabled)
    {
        this.title = title; this.note = note; empty = title == null; IsEnabled = enabled; Say = empty ? "New macro" : title + ", " + note;
        Refresh();
    }
    protected override void Draw(int w, int h)
    {
        Frame(w, h);
        if (empty) { Write("+ New", w / 2.0, h / 2.0, 0, Look.Of("dim")); return; }
        Write(title, 11, 17.5, -1, Look.Of("fg"), Look.Strong, 13, w - 22);
        Write(note, 11, 34.5, -1, Look.Of("dim"), null, 12, w - 22);
    }
}

/// A DPI stage: click it to use it, its number to type another, its bar for the colour, its cross to remove it.
class StageTile : Tile
{
    public event Action Edit, Colour, Remove;
    public string Dpi;
    string colour, part;
    bool alone, add;

    public StageTile() { IsEnabled = false; }

    public void Show(string dpi, string colour, bool chosen, bool alone, bool add)
    {
        Dpi = dpi; this.colour = colour; this.chosen = chosen; this.alone = alone; this.add = empty = add;
        IsEnabled = dpi != null || add;
        Say = add ? "Add a DPI stage" : dpi + " DPI";
        Refresh();
    }

    string At(Point p)
    {
        if (Dpi == null) return null;
        if (p.Y >= 31) return "bar";
        if (p.X >= ActualWidth - 28 && !alone) return "cross";
        return p.X >= 33 && p.X <= 42 + Look.Letters(Dpi, Look.Mono, 14, Brushes.Black).Width ? "number" : null;
    }

    protected override void OnMouseMove(MouseEventArgs e) { Aim(At(e.GetPosition(this))); }
    protected override void OnMouseLeave(MouseEventArgs e) { Aim(null); base.OnMouseLeave(e); }
    void Aim(string now) { if (now != part) { part = now; Refresh(); } }

    protected override void Press(Point p)
    {
        string at = At(p);
        if (at == "number") Raise(Edit);
        else if (at == "bar") Raise(Colour);
        else if (at == "cross") Raise(Remove);
        else Click();
    }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        if (Dpi != null && e.Key == Key.F2) { e.Handled = true; Raise(Edit); }
        else if (Dpi != null && !alone && e.Key == Key.Delete) { e.Handled = true; Raise(Remove); }
        else base.OnKeyDown(e);
    }

    static void Raise(Action a) { if (a != null) a(); }

    protected override void Draw(int w, int h)
    {
        if (add) { Frame(w, h); Write("+ Add", w / 2.0, h / 2.0, 0, Look.Of("dim")); }
        if (Dpi == null) return;
        Frame(w, h);
        Mark(11, 10, chosen);
        Write(Dpi, 37, 19.5, -1, Look.Of(part == "number" ? "fg" : "value"), Look.Mono, 14);
        if (!alone)
        {
            var pen = new Pen(Look.Of(part == "cross" ? "fg" : "dim"), 1);
            dc.DrawLine(pen, new Point(w - 20, 14), new Point(w - 11, 23));
            dc.DrawLine(pen, new Point(w - 20, 23), new Point(w - 11, 14));
        }
        Box(11, part == "bar" ? 34 : 36, w - 11, 42, Look.Hex(colour), null, 3);
    }
}

/// A few values side by side, one of them chosen.
class Segments : Drawn
{
    public event Action<string> Chosen;
    readonly List<string> values;
    string value;
    int over = -1;
    public Segments(string say, params string[] values) { Say = say; this.values = values.ToList(); }
    public string Value { get { return value; } }
    public void Show(string value) { if (value != this.value) { this.value = value; Refresh(); } }
    int At(Point p) { return Math.Max(0, Math.Min(values.Count - 1, (int)(p.X * values.Count / Math.Max(1, ActualWidth)))); }
    protected override void OnMouseMove(MouseEventArgs e) { int now = At(e.GetPosition(this)); if (now != over) { over = now; Refresh(); } }
    protected override void Press(Point p) { Choose(At(p)); }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        int step = e.Key == Key.Left ? -1 : e.Key == Key.Right ? 1 : 0;
        if (step == 0) return;
        e.Handled = true;
        Choose(values.IndexOf(value) + step);
    }

    public void Choose(int i)
    {
        if (i < 0 || i >= values.Count || values[i] == value) return;
        Show(values[i]);
        if (Chosen != null) Chosen(value);
    }

    protected override void Draw(int w, int h)
    {
        Box(0, 0, w, h, Look.Of("field"), Look.Of(IsKeyboardFocused ? "dim" : "edge"), 5);
        for (int i = 0; i < values.Count; i++)
        {
            double a = Math.Round(i * w / (double)values.Count), b = Math.Round((i + 1) * w / (double)values.Count);
            bool on = values[i] == value;
            if (on) Box(a, 0, b, h, Look.Of("wash"), Look.Of("accent"), 5);
            Write(values[i], (a + b) / 2, h / 2.0, 0, Look.Of(on || (IsMouseOver && i == over) ? "fg" : "dim"), on ? Look.Strong : Look.Plain);
        }
    }
}

/// A row of colours to click. One of them can be marked as the chosen one. No colours at all shows an empty, crossed-out box.
class Chips : Drawn
{
    const int Gap = 6;
    public event Action<int> Picked;
    List<string> colours = new List<string>();
    int chosen;
    public Chips() { Say = "Colors"; Clicked += delegate { if (colours.Count > 0 && Picked != null) Picked(Math.Min(chosen, colours.Count - 1)); }; }
    public void Show(List<string> colours, int chosen)
    {
        this.colours = colours.ToList(); this.chosen = chosen;
        IsEnabled = colours.Count > 0;
        Refresh();
    }
    double Left(int i) { return 2 + Math.Round(i * (ActualWidth - 4 + Gap) / Math.Max(1, colours.Count)); }

    protected override void Press(Point p)
    {
        for (int i = 0; i < colours.Count; i++)
            if (Left(i) <= p.X && p.X <= Left(i + 1) - Gap) { if (Picked != null) Picked(i); return; }
    }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        int step = e.Key == Key.Left ? -1 : e.Key == Key.Right ? 1 : 0;
        if (step == 0) { base.OnKeyDown(e); return; }
        e.Handled = true;
        chosen = Math.Max(0, Math.Min(colours.Count - 1, chosen + step));
        Refresh();
    }

    protected override void Draw(int w, int h)
    {
        if (colours.Count == 0)
        {
            Box(2, 2, w - 2, h - 2, null, Look.Of("edge"), 5);
            dc.DrawLine(new Pen(Look.Of("edge"), 1), new Point(6, h - 5), new Point(w - 6, 5));
        }
        for (int i = 0; i < colours.Count; i++)
        {
            double a = Left(i), b = Left(i + 1) - Gap;
            if (i == chosen && (colours.Count > 1 || IsKeyboardFocused))
            {
                Box(a - 2, 0, b + 2, h, null, Look.Of("fg"), 7);
                Box(a + 1, 3, b - 1, h - 3, Look.Hex(colours[i]), null, 4);
            }
            else Box(a, 2, b, h - 2, Look.Hex(colours[i]), Look.Of("edge"), 5);
        }
    }
}

/// The numbered drawing beside the list of buttons.
class Outline : Drawn
{
    static readonly Point[] Places = { new Point(35, 74), new Point(74, 74), new Point(55, 46), new Point(55, 77), new Point(8, 72), new Point(8, 97) };
    readonly ImageSource lines;
    int lit;
    public Outline(ImageSource lines) { this.lines = lines; Passive(); }
    public void Aim(int number) { if (number != lit) { lit = number; Refresh(); } }
    protected override void Draw(int w, int h)
    {
        dc.DrawImage(lines, new Rect(0, 0, w, h));
        for (int n = 1; n <= Places.Length; n++)
            Write(n.ToString(), Places[n - 1].X, Places[n - 1].Y, 0, Look.Of(n == lit ? "accent" : "dim"), Look.Strong, n == 3 || n == 4 ? 10 : 12);
    }
}

/// The mouse at the top left.
class Logo : Drawn
{
    public Logo() { Passive(); }
    protected override void Draw(int w, int h)
    {
        dc.PushTransform(new ScaleTransform(w / 64.0, h / 64.0));
        dc.DrawRoundedRectangle(Brushes.White, null, new Rect(11, 1, 42, 62), 21, 21);
        dc.DrawRoundedRectangle(Look.Hex("4a4d58"), null, new Rect(14.5, 4.5, 35, 55), 17.5, 17.5);
        dc.DrawRoundedRectangle(Look.Of("accent"), null, new Rect(28.5, 12, 7, 15), 3.5, 3.5);
        dc.Pop();
    }
}

/// The dot that shows whether the mouse is there.
class Dot : Drawn
{
    string colour = "idle";
    public Dot() { Passive(); }
    public void Show(string colour) { this.colour = colour; Refresh(); }
    protected override void Draw(int w, int h) { dc.DrawEllipse(Look.Of(colour), null, new Point(w / 2.0, h / 2.0), w / 2.0, h / 2.0); }
}

/// A slider from 0 to Top. Done is raised once a change is finished: on letting go of the mouse, or on each key press.
class Slide : Drawn
{
    const int Knob = 16;
    public readonly int Top;
    public int Value;
    public event Action Done, Changed;
    int start = -1;
    public Slide(string say, int top) { Say = say; Top = top; }
    public bool Dragging { get { return start >= 0; } }
    public void Show(int value) { Value = Math.Max(0, Math.Min(Top, value)); Tell(); }
    void Tell() { Refresh(); if (Changed != null) Changed(); }

    void Move(double x)
    {
        int now = Math.Max(0, Math.Min(Top, (int)Math.Round((x - Knob / 2) * Top / Math.Max(1, ActualWidth - Knob))));
        if (now != Value) { Value = now; Tell(); }
    }

    protected override void Press(Point p)
    {
        start = Value;
        bool held = CaptureMouse();
        Move(p.X);
        if (!held) Finish();
    }
    protected override void OnMouseMove(MouseEventArgs e) { if (Dragging) Move(e.GetPosition(this).X); }
    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e) { ReleaseMouseCapture(); Finish(); }
    protected override void OnLostMouseCapture(MouseEventArgs e) { Finish(); }

    void Finish()
    {
        if (!Dragging) return;
        int before = start;
        start = -1;
        if (Value != before && Done != null) Done();
    }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        int big = Math.Max(1, Top / 10);
        int step = e.Key == Key.Left || e.Key == Key.Down ? -1 : e.Key == Key.Right || e.Key == Key.Up ? 1 : e.Key == Key.PageUp ? big : e.Key == Key.PageDown ? -big : 0;
        if (step == 0) return;
        e.Handled = true;
        int now = Math.Max(0, Math.Min(Top, Value + step));
        if (now == Value) return;
        Value = now;
        Tell();
        if (Done != null) Done();
    }

    protected override void Draw(int w, int h)
    {
        double mid = h / 2;
        Box(0, mid - 3, w, mid + 3, Look.Of("edge"), null, 3);
        if (!IsEnabled) return;
        double x = Knob / 2 + Math.Round((w - Knob) * Value / (double)Top);
        Box(0, mid - 3, Math.Max(x, 6), mid + 3, Look.Of("accent"), null, 3);
        if (IsKeyboardFocused) dc.DrawEllipse(Look.Of("fg"), null, new Point(x, mid), Knob / 2, Knob / 2);
        double r = Knob / 2 - (IsKeyboardFocused ? 2 : 0);
        dc.DrawEllipse(Look.Of("accent"), null, new Point(x, mid), r, r);
    }
}
