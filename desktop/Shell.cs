using System;
using System.Linq;
using System.IO;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Effects;
using System.Windows.Media.Animation;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Threading;
using System.Runtime.InteropServices;
using System.Windows.Automation;

partial class PuppyWindow : Window
{
    const double W = 432, Pad = 28, MiniW = 204, MiniH = 46;
    // A parked capsule can be anywhere inside the transparent window, even
    // above the panel's origin. Leave room for the puppy at the largest scale.
    const double TopPad=Pad+96;
    double HostHeight {get{return H+TopPad+Pad;}}
    double H = 586;
    readonly Grid stage = new Grid();
    Border shell, shadow;
    Grid panel, island, viewport;
    readonly RectangleGeometry mask = new RectangleGeometry();
    bool compact, dark, privacy, reduced = !SystemParameters.ClientAreaAnimation;
    int generation;
    readonly string mode, workspace;
    bool OfflineDemo { get { return mode=="--claude-demo" || mode=="--antigravity-demo"; } }
    Bridge backend;
    Packet packet = new Packet { rows=new Row[0], projects=new Project[0], alerts=new Alert[0] };
    bool loaded;
    string Ink { get { return dark ? "#F5F6FA" : "#15171D"; } }
    string Sub { get { return dark ? "#B2B4BE" : "#696E7B"; } }
    string Quiet { get { return dark ? "#898E9C" : "#989CA9"; } }
    string Blue { get { return dark ? "#70B6FF" : "#006EE6"; } }
    string Paper { get { return dark ? "#34353B" : "#FFFFFF"; } }
    string Line { get { return dark ? "#474951" : "#E8E9EE"; } }
    string Track { get { return dark ? "#1A1B20" : "#E3E5EB"; } }
    string Surface { get { return dark ? "#26272D" : "#F2F3F7"; } }
    static readonly FontFamily Face = new FontFamily("Segoe UI, Microsoft YaHei UI");
    static readonly FontFamily Heavy = new FontFamily("Segoe UI Semibold, Microsoft YaHei UI");
    static readonly Dictionary<string, SolidColorBrush> brushes = new Dictionary<string, SolidColorBrush>();
    static SolidColorBrush B(string hex) {
        SolidColorBrush brush;
        if(!brushes.TryGetValue(hex, out brush)) {
            brush = new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
            brush.Freeze(); brushes.Add(hex,brush);
        }
        return brush;
    }
    static Border Box(string fill, double radius, UIElement content=null) {
        return new Border { Background=B(fill), CornerRadius=new CornerRadius(radius), Child=content };
    }
    static TextBlock Text(string value, double size, string color, bool bold=false) {
        return new TextBlock { Text=value, FontSize=size, Foreground=B(color),
            FontFamily=bold?Heavy:Face, FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,
            TextTrimming=TextTrimming.CharacterEllipsis, VerticalAlignment=VerticalAlignment.Center };
    }
    static StackPanel Across() { return new StackPanel { Orientation=Orientation.Horizontal, VerticalAlignment=VerticalAlignment.Center }; }
    static void Put(Panel parent, FrameworkElement el, double x, double y, double width, double height) {
        if(el is TextBlock) {
            var slot=new Grid();
            slot.Children.Add(el);
            el=slot;
        }
        el.HorizontalAlignment=HorizontalAlignment.Left; el.VerticalAlignment=VerticalAlignment.Top;
        el.Margin=new Thickness(x,y,0,0); el.Width=width; el.Height=height;
        parent.Children.Add(el);
    }
    static DropShadowEffect Soft(double blur=7, double depth=1, double opacity=.11) {
        return new DropShadowEffect { BlurRadius=blur, ShadowDepth=depth, Direction=270, Opacity=opacity,
            Color=Color.FromRgb(18,24,44), RenderingBias=RenderingBias.Performance };
    }
    static readonly ControlTemplate bareButton = ButtonTemplate();
    static ControlTemplate ButtonTemplate() {
        var frame=new FrameworkElementFactory(typeof(Border));
        frame.SetValue(Border.BackgroundProperty, Brushes.Transparent);
        var content=new FrameworkElementFactory(typeof(ContentPresenter));
        content.SetValue(FrameworkElement.HorizontalAlignmentProperty, HorizontalAlignment.Stretch);
        content.SetValue(FrameworkElement.VerticalAlignmentProperty, VerticalAlignment.Stretch);
        frame.AppendChild(content);
        return new ControlTemplate(typeof(Button)) { VisualTree=frame };
    }
    Button Tap(UIElement el, string label, Action action, double radius=12, bool feedback=true) {
        var highlight=Box(dark?"#1FFFFFFF":"#1000276A",radius);
        highlight.Opacity=0;
        var g=new Grid();
        g.Children.Add(highlight); g.Children.Add(el);
        var scale=new ScaleTransform(1,1);
        var b=new Button { Content=g, Template=bareButton, Cursor=Cursors.Hand,
            RenderTransform=scale, RenderTransformOrigin=new Point(.5,.5), ToolTip=label };
        ToolTipService.SetInitialShowDelay(b,650);
        AutomationProperties.SetName(b,label);
        Action<bool> press=down=>{
            double v = down?(b.ActualWidth>190?.986:.93):1;
            Animate(scale, ScaleTransform.ScaleXProperty,v,down?80:155);
            Animate(scale, ScaleTransform.ScaleYProperty,v,down?80:155);
        };
        if(feedback) {
            b.MouseEnter+=(s,e)=>Animate(highlight,OpacityProperty,1,120);
            b.MouseLeave+=(s,e)=>{Animate(highlight,OpacityProperty,0,140);press(false);};
        }
        b.PreviewMouseLeftButtonDown+=(s,e)=>press(true);
        b.PreviewMouseLeftButtonUp+=(s,e)=>press(false);
        b.LostMouseCapture+=(s,e)=>press(false);
        b.Click+=(s,e)=>{ e.Handled=true; action(); };
        return b;
    }
    Button Circular(string name,string label,Action action, bool white=false){
        var b=Tap(Glyphs.Icon(name,17,Ink),label,action,18);
        if(white) b.Background=B(Paper);
        return b;
    }
    void Animate(DependencyObject obj, DependencyProperty prop, double value, int milliseconds, int delay=0) {
        var animatable=(IAnimatable)obj;
        double start=(double)obj.GetValue(prop);
        animatable.BeginAnimation(prop,null);
        obj.SetValue(prop,value);
        if (reduced || milliseconds<=0 || Math.Abs(start-value)<.001) return;
        var a = new DoubleAnimation(start,value,TimeSpan.FromMilliseconds(milliseconds)){
            BeginTime=TimeSpan.Zero, FillBehavior=FillBehavior.Stop,
            EasingFunction=new CubicEase { EasingMode=EasingMode.EaseOut } };
        if(delay>0) {
            var frames=new DoubleAnimationUsingKeyFrames{FillBehavior=FillBehavior.Stop};
            frames.KeyFrames.Add(new DiscreteDoubleKeyFrame(start,KeyTime.FromTimeSpan(TimeSpan.Zero)));
            frames.KeyFrames.Add(new DiscreteDoubleKeyFrame(start,KeyTime.FromTimeSpan(TimeSpan.FromMilliseconds(delay))));
            frames.KeyFrames.Add(new EasingDoubleKeyFrame(value,KeyTime.FromTimeSpan(TimeSpan.FromMilliseconds(delay+milliseconds)),a.EasingFunction));
            animatable.BeginAnimation(prop,frames);
        } else animatable.BeginAnimation(prop,a);
    }
    static void Later(int ms,Action action){
        var timer=new DispatcherTimer {Interval=TimeSpan.FromMilliseconds(ms)};
        timer.Tick+=(s,e)=>{timer.Stop();action();};
        timer.Start();
    }
    void Enter(FrameworkElement el,double dy=7,int ms=210,double opacity=0) {
        if(reduced) return;
        el.BeginAnimation(OpacityProperty,null);
        el.Opacity=opacity;
        var shift=new TranslateTransform(0,dy);
        el.RenderTransform=shift;
        Animate(shift,TranslateTransform.YProperty,0,ms);
        Animate(el,OpacityProperty,1,ms);
    }

    [StructLayout(LayoutKind.Sequential)]
    struct BoxRect {public int left,top,right,bottom;}
    [StructLayout(LayoutKind.Sequential)]
    struct Info {public int size;public BoxRect monitor,work; public uint flags;}
    [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr window,uint flags);
    [DllImport("user32.dll")] static extern bool GetMonitorInfo(IntPtr monitor,ref Info info);
    Rect WorkArea(IntPtr monitor=default(IntPtr)) {
        var source=PresentationSource.FromVisual(this);
        if(source==null) return SystemParameters.WorkArea;
        var info=new Info {size=Marshal.SizeOf(typeof(Info))};
        if(monitor==IntPtr.Zero)monitor=MonitorFromWindow(((HwndSource)source).Handle,2);
        if(!GetMonitorInfo(monitor,ref info)) return SystemParameters.WorkArea;
        var matrix=source.CompositionTarget.TransformFromDevice;
        return new Rect(matrix.Transform(new Point(info.work.left,info.work.top)),
                        matrix.Transform(new Point(info.work.right,info.work.bottom)));
    }
    void Drag(FrameworkElement area,bool childButtons) {
        Point? start=null;
        Point grab=new Point();
        MouseButtonEventHandler begin=(s,e)=>{
            if(e.Handled || e.ButtonState!=MouseButtonState.Pressed)return;
            start=PointerPixels();
            grab=e.GetPosition(shell);
            if(!childButtons){area.CaptureMouse();e.Handled=true;}
        };
        // The capsule buttons own a normal click. Cancel their capture only on drag.
        if(childButtons)area.PreviewMouseLeftButtonDown+=begin;
        else area.MouseLeftButtonDown+=begin;
        area.PreviewMouseMove+=(s,e)=>{
            if(!start.HasValue || e.LeftButton!=MouseButtonState.Pressed)return;
            // A moving capsule under a stationary pointer is still a click.
            var pointer=PointerPixels();
            var matrix=PresentationSource.FromVisual(this).CompositionTarget.TransformFromDevice;
            if(matrix.Transform(pointer-start.Value).Length<4)return;
            start=null;
            if(!CaptureMouse())return;
            e.Handled=true;
            BeginDrag(grab);
            MoveDrag(pointer);
        };
        area.PreviewMouseLeftButtonUp+=(s,e)=>{
            start=null;
            if(!childButtons)area.ReleaseMouseCapture();
        };
        area.LostMouseCapture+=(s,e)=>start=null;
    }
    void Toggle(bool fold) {
        if (compact==fold) return;
        DismissSheets();
        if(fold)EndSearch();
        compact=fold;
        if(!fold && foldedAlerts.Count!=0){
            foldedAlerts.Clear();
            RenderIsland();
        }
        if(!fold && listPending)RenderList(false);
        if(fold && avoid && mode=="")guard.Start();else guard.Stop();
        SaveAnchor();
        Light(fold?active:null,fold && active!=null);
        int key=++generation;
        var baseFill=new SolidColorBrush(B(fold?"#24252B":Surface).Color);
        shell.Background=baseFill;
        if(!reduced)baseFill.BeginAnimation(SolidColorBrush.ColorProperty,
            new ColorAnimation(B(fold?Surface:"#24252B").Color,baseFill.Color,TimeSpan.FromMilliseconds(265)));
        Grid incoming=fold?island:panel, outgoing=fold?panel:island;
        incoming.Visibility=Visibility.Visible;
        if(!fold && emptyPuppy!=null && !Muted && !reduced)emptyPuppy.Play();
        outgoing.IsHitTestVisible=false;
        incoming.IsHitTestVisible=true;
        Animate(outgoing,OpacityProperty,0,fold?170:150);
        Animate(incoming,OpacityProperty,1,fold?200:235,fold?83:54);
        var scale=new ScaleTransform(fold?.94:.96,fold?.94:.96);
        incoming.RenderTransformOrigin=new Point(anchorX>=.5?.86:.14,anchorY>=.5?1:0);
        incoming.RenderTransform=scale;
        Animate(scale,ScaleTransform.ScaleXProperty,1,315);
        Animate(scale,ScaleTransform.ScaleYProperty,1,315);
        Shape(fold?IslandWidth:W,fold?IslandHeight:H,fold?310:365);
        SyncPuppy(325);
        Later(reduced?1:385,()=>{if(key==generation) outgoing.Visibility=Visibility.Hidden;});
    }
    public PuppyWindow(string python, string option, string login=null) {
        workspace=Portable ? Path.GetDirectoryName(python) :
            Path.GetDirectoryName(AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar));
        mode=option;
        loginMode=login;
        pythonPath=python;
        LoadLook();
        Closed+=(s,e)=>CancelSideChat();
        if(mode=="" || mode=="--check-live")SetupClosing();
        Title=mode=="--antigravity-demo"?"Puppy · Antigravity 离线模拟":mode=="--claude-demo"?"Puppy · Claude Code 离线模拟":
            "Puppy · 会话浮窗 "+typeof(PuppyWindow).Assembly.GetName().Version.ToString(3);
        WindowStyle=WindowStyle.None; ResizeMode=ResizeMode.NoResize;
        AllowsTransparency=true; Background=Brushes.Transparent;
        Opacity=opacityPercent/100.0;
        if(login=="tray"){ShowActivated=false;ShowInTaskbar=false;Opacity=0;}
        Topmost=true; WindowStartupLocation=WindowStartupLocation.Manual;
        TextOptions.SetTextFormattingMode(this,TextFormattingMode.Ideal);
        TextOptions.SetTextRenderingMode(this,TextRenderingMode.Grayscale);
        UseLayoutRounding=true;
        var screen=SystemParameters.WorkArea;
        H=Math.Max(372,Math.Min(600,screen.Height-60));
        Width=W+Pad*2; Height=HostHeight;
        Top=screen.Top+16; Left=screen.Right-Width-4;
        Content=stage;
        shadow=Box("#24262C",25);
        shadow.HorizontalAlignment=HorizontalAlignment.Left;
        shadow.RenderTransform=offset;
        shadow.VerticalAlignment=VerticalAlignment.Top;
        shadow.Margin=new Thickness(Pad,TopPad,Pad,Pad);
        shadow.Effect=Soft(32,8,.26);
        shadow.IsHitTestVisible=false;
        stage.Children.Add(shadow);
        shell=Box("#17181D",25);
        shell.Margin=shadow.Margin;
        shell.HorizontalAlignment=HorizontalAlignment.Left;
        shell.RenderTransform=offset;
        shell.VerticalAlignment=VerticalAlignment.Top;
        shell.Width=W; shell.Height=H;
        viewport=new Grid {Clip=mask};
        shell.Child=viewport;
        shell.SizeChanged+=(s,e)=>{
            shadow.Width=e.NewSize.Width; shadow.Height=e.NewSize.Height;
            double r=Math.Min(compact?Math.Max(25,HomeHeight/2):25,e.NewSize.Height/2);
            shadow.CornerRadius=shell.CornerRadius=new CornerRadius(r);
            mask.RadiusX=mask.RadiusY=r;
            mask.Rect=new Rect(e.NewSize);
        };
        stage.Children.Add(shell);
        SetupPerch();
        Build();
        PreviewKeyDown+=Keys;
        if(option!="--preview" && option!="--profile-island"){
            backend=new Bridge(python,workspace,Dispatcher,Receive,mode=="--verify-cycle" &&
                Environment.GetEnvironmentVariable("PULSE_VERIFY_THREAD")=="manual",OfflineDemo?mode:null);
            Closed+=(s,e)=>backend.Dispose();
        }
        Loaded+=(s,e)=>{
            BeginPlacement();
            SetupQuietTimer();
            if(loginMode=="tray"){
                RunInBackground();
                ShowInTaskbar=true;
                ShowActivated=true;
                Opacity=opacityPercent/100.0;
            }
            if(mode=="--preview") Demo();
            else if(mode=="--profile-island")ProfileIsland();
            else {
                if(mode=="--check-live" || mode=="--profile-ui" || mode=="--verify-alert" || mode=="--check-dock" || mode=="--verify-cycle")privacy=true;
                backend.Start();
                if(OfflineDemo)Later(750,()=>Toast("离线模拟 · 点击会话切换状态",false));
                if(mode=="")PlayHeaderMail(false);
                if(mode=="--check-live")CheckLive();
                if(mode=="--profile-ui")Performance();
                if(mode=="--verify-alert")VerifyAlert();
                if(mode=="--verify-cycle")VerifyCycle();
                if(mode=="--check-dock")CheckDock();
            }
        };
    }
    void Keys(object sender,KeyEventArgs e){
        if(e.OriginalSource==shortcutInput && CaptureShortcut(e)){e.Handled=true;return;}
        if(e.Key==Key.Escape){
            if(sheet!=null) (sheetBack??DismissSheets)();
            else if(searchHeader.IsVisible)EndSearch();
            else Toggle(!compact);
            e.Handled=true;
        } else if((Keyboard.Modifiers&ModifierKeys.Control)!=0){
            if(e.Key==Key.F){StartSearch();e.Handled=true;}
            if(e.Key==Key.P){if(!compact){EndSearch();ProjectSheet();} e.Handled=true;}
            if(e.Key==Key.R){Refresh(); e.Handled=true;}
            if(e.Key==Key.I){Privacy();e.Handled=true;}
        }
    }
    [STAThread] public static int Main(string[] args) {
        var app=new Application();
        if(Portable){
            // A distributed executable always uses its own interpreter.
            if(args.Length>1 || (args.Length==1 && args[0]!="--check-live" && args[0]!="--claude-demo" && args[0]!="--antigravity-demo" &&
                !loginModes.Any(m=>args[0]=="--login="+m)))return 1;
            try {
                string interpreter=PrepareRuntime();
                if(args.Length==1 && args[0]=="--check-live")
                    Directory.CreateDirectory(Path.Combine(Path.GetDirectoryName(interpreter),"build"));
                args=new[]{interpreter}.Concat(args).ToArray();
            } catch(Exception e){
                MessageBox.Show("无法准备 Puppy 运行文件。请检查本机磁盘空间和用户目录权限，或重新获取完整的 Puppy.exe。\n\n"+e.Message,
                    "Puppy",MessageBoxButton.OK,MessageBoxImage.Error);
                return 1;
            }
        }
        // A development build opened directly must not pick an unrelated Python from PATH.
        string python=args.Length>0?args[0]:Path.GetFullPath(Path.Combine(
            AppDomain.CurrentDomain.BaseDirectory,@"..\.venv\Scripts\python.exe"));
        if(args.Length==0){
            var version=File.Exists(python)?System.Diagnostics.FileVersionInfo.GetVersionInfo(python):null;
            if(version==null || version.FileMajorPart!=3 || version.FileMinorPart!=12){
                MessageBox.Show("请在项目中配置 Python 3.12 并通过 Puppy.cmd 启动。","Puppy");
                return 1;
            }
        }
        if(args.Length<2)return RunDesktop(app,python);
        if(args[1].StartsWith("--login=")){
            string login=args[1].Substring(8);
            if(!loginModes.Contains(login))return 1;
            return RunDesktop(app,python,login);
        }
        var window=new PuppyWindow(python,args[1]);
        return app.Run(window);
    }
}
