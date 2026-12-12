// GloryMouseUnlock's desktop window. It only shows settings and passes on clicks: all the work is done by gmu.exe (Python), which it
// talks to through Bridge.cs. Built with the C# compiler that comes with Windows: see build.ps1.
//
//     GloryMouseUnlock.exe --background     just start the background service, no window (used for "Start with Windows")
using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

[assembly: AssemblyTitle("GloryMouseUnlock")]
[assembly: AssemblyProduct("GloryMouseUnlock")]
[assembly: AssemblyVersion("1.3.1.0")]
[assembly: AssemblyInformationalVersion("1.3.1")]  // shown in the window
[assembly: TargetFramework(".NETFramework,Version=v4.8")]

class App : Application
{
    public static readonly string Version = Assembly.GetExecutingAssembly().GetCustomAttribute<AssemblyInformationalVersionAttribute>().InformationalVersion;

    [STAThread]
    static void Main(string[] args)
    {
        if (args.Contains("--background"))
        {
            using (System.Diagnostics.Process.Start(Bridge.Gmu("service"))) { }
            return;
        }
        bool first;
        var call = new EventWaitHandle(false, EventResetMode.AutoReset, "GloryMouseUnlock window", out first);
        if (!first)  // it's open already: show that window instead of opening another
        {
            AllowSetForegroundWindow(-1);
            call.Set();
            return;
        }
        var app = Begin();
        var window = app.MainWindow;
        var waiting = ThreadPool.RegisterWaitForSingleObject(call, delegate { app.Dispatcher.BeginInvoke(new Action(() => ToFront(window))); },
                                                             null, Timeout.Infinite, false);
        window.Closed += delegate { waiting.Unregister(null); call.Dispose(); };  // from here on, a new one may open
        app.Run();
    }

    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int process);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] static extern IntPtr GetLastActivePopup(IntPtr window);

    static void ToFront(Window w)
    {
        if (!w.IsVisible) return;  // still starting: it's about to appear
        if (w.WindowState == WindowState.Minimized) w.WindowState = WindowState.Normal;
        SetForegroundWindow(GetLastActivePopup(new WindowInteropHelper(w).Handle));  // the pop-up, if one is open
    }

    /// The program with its main window, which opens once it's filled in, but no later than after 1.5 seconds.
    public static App Begin()
    {
        var app = new App { ShutdownMode = ShutdownMode.OnMainWindowClose };
        app.Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Load(Resource("Styles.xaml")));
        Look.Use(Look.SystemIsDark());
        var window = new MainWindow();
        app.MainWindow = window;
        app.DispatcherUnhandledException += (s, e) =>  // keep the window alive whatever happens
        {
            e.Handled = true;
            window.Bridge.Send(Bridge.Ask("log", "text", e.Exception.ToString()));
            window.Status(e.Exception.Message, true);
        };
        var wait = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(1500) };
        wait.Tick += delegate { wait.Stop(); window.Appear(); };
        wait.Start();
        return app;
    }

    static Stream Resource(string name) { return Assembly.GetExecutingAssembly().GetManifestResourceStream(name); }

    public static BitmapSource Picture(string name)
    {
        return BitmapFrame.Create(Resource(name), BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
    }

    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr window, int what, ref int value, int size);

    /// What every window here has in common, and its title bar: dark or light like the rest.
    public static void Dress(Window w)
    {
        w.SetResourceReference(Control.BackgroundProperty, w is MainWindow ? "bg" : "panel");
        w.FontFamily = new FontFamily("Segoe UI");
        w.UseLayoutRounding = w.SnapsToDevicePixels = true;
        TextOptions.SetTextFormattingMode(w, TextFormattingMode.Display);
        Action paint = delegate
        {
            var handle = new WindowInteropHelper(w).Handle;
            int dark = Look.Dark ? 1 : 0;
            DwmSetWindowAttribute(handle, 20, ref dark, 4);
            HwndSource.FromHwnd(handle).CompositionTarget.RenderMode = RenderMode.SoftwareOnly;  // it's a still picture: no need to wake the graphics card
        };
        if (new WindowInteropHelper(w).Handle != IntPtr.Zero) paint();
        else w.SourceInitialized += delegate { paint(); };
    }

    /// A drop-down list that the mouse wheel only scrolls while it's open, so that it can't change a setting by accident.
    public static void Tame(ComboBox box) { box.PreviewMouseWheel += (s, e) => { if (!box.IsDropDownOpen) e.Handled = true; }; }

    class Owner : System.Windows.Forms.IWin32Window
    {
        public IntPtr Handle { get; set; }
    }

    static readonly int[] kept = Enumerable.Repeat(0xFFFFFF, 16).ToArray();  // the colour window's own "custom colors"

    /// Windows' colour picker. "rrggbb" -> the new one, or null.
    public static Func<Window, string, string> AskColour = (window, now) =>
    {
        using (var d = new System.Windows.Forms.ColorDialog { FullOpen = true, AnyColor = true, CustomColors = kept })
        {
            d.Color = System.Drawing.ColorTranslator.FromHtml("#" + now);
            if (d.ShowDialog(new Owner { Handle = new WindowInteropHelper(window).Handle }) != System.Windows.Forms.DialogResult.OK) return null;
            d.CustomColors.CopyTo(kept, 0);
            return (d.Color.ToArgb() & 0xFFFFFF).ToString("x6");
        }
    };

    public static Func<Window, string, string, bool> Confirm = (window, text, title) =>
        MessageBox.Show(window, text, title, MessageBoxButton.OKCancel, MessageBoxImage.Warning, MessageBoxResult.Cancel) == MessageBoxResult.OK;
}
