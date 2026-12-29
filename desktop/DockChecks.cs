using System;
using System.IO;
using System.Windows;
using System.Windows.Interop;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Linq;
using Forms = System.Windows.Forms;

partial class PuppyWindow {
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern bool CreateCaret(IntPtr owner,IntPtr bitmap,int width,int height);
    [DllImport("user32.dll")] static extern bool SetCaretPos(int x,int y);
    [DllImport("user32.dll")] static extern bool DestroyCaret();
    [DllImport("user32.dll")] static extern bool ShowCaret(IntPtr owner);
    [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr hwnd);
    Rect SurfaceBounds(){
        var matrix=PresentationSource.FromVisual(this).CompositionTarget.TransformFromDevice;
        return new Rect(matrix.Transform(shell.PointToScreen(new Point())),shell.RenderSize);
    }
    void ExpectBounds(Rect expected,string name){
        Rect actual=SurfaceBounds();
        Expect((actual.TopLeft-expected.TopLeft).Length<2.5 &&
            (actual.BottomRight-expected.BottomRight).Length<2.5,name+" actual="+actual+" expected="+expected);
    }
    void ExpectInsideWindow(){
        // Screen coordinates alone don't detect a visual clipped by its own host.
        var local=new Rect(shell.TranslatePoint(new Point(),stage),shell.RenderSize);
        var client=new Rect(stage.RenderSize);
        client.Inflate(.5,.5);
        Expect(client.Contains(local),"surface clipped by window: "+local+" in "+client);
    }
    async Task CheckShorterHost(Rect area,List<string> log){
        // Model a bottom-docked capsule crossing to a shorter work area,
        // independent of which monitor sizes are available to the test.
        double original=H;
        anchorX=anchorY=1;
        try{
            H=600;Height=HostHeight;
            ArrangeHome(area);
            UpdateLayout();
            var released=Place(area,MiniW,MiniH);
            H=480;Height=HostHeight;
            Build();
            ParkWindow(area,released);
            await Task.Delay(330);
            ExpectBounds(released,"shorter host");
            ExpectInsideWindow();
            log.Add("shorter host 600 -> 480 PASS");
        }finally{
            H=original;Height=HostHeight;
            Build();
            ArrangeHome(area);
            UpdateLayout();
        }
    }
    async Task CheckDrop(Point pointer,bool magnet=true,bool steady=false){
        // Supply desktop pixels to the same movement and release code as mouse
        // input, without moving the user's cursor or synthesizing clicks.
        BeginDrag(compact?new Point(MiniW/2,MiniH/2):new Point(83,32));
        var start=shell.PointToScreen(dragGrab);
        int steps=Math.Max(1,(int)Math.Ceiling((pointer-start).Length/24));
        for(int i=1;i<=steps;i++){
            var next=start+(pointer-start)*i/steps;
            MoveDrag(next);
            var actual=shell.PointToScreen(dragGrab);
            Expect((actual-next).Length<2.5,"follow pointer "+next+" actual="+actual);
        }
        // Equal final bounds can hide a native move followed by an opposite
        // visual translation. Measure both, including any deferred DPI refit.
        var window=PointToScreen(new Point());
        var held=shell.PointToScreen(dragGrab);
        double drift=0;
        EventHandler sample=(s,e)=>{
            drift=Math.Max(drift,(PointToScreen(new Point())-window).Length);
            drift=Math.Max(drift,(shell.PointToScreen(dragGrab)-held).Length);
        };
        if(steady)System.Windows.Media.CompositionTarget.Rendering+=sample;
        try{
            FinishDrag(pointer,magnet);
            if(steady)sample(null,null);
            await Task.Delay(330);
            if(steady){
                sample(null,null);
                Expect(drift<1,"release moved window or capsule by "+drift+"px at "+pointer);
            }
        }finally{
            if(steady)System.Windows.Media.CompositionTarget.Rendering-=sample;
        }
        var area=WorkArea(MonitorAt(pointer));
        var source=(HwndSource)PresentationSource.FromVisual(this);
        Expect(Math.Abs(source.CompositionTarget.TransformToDevice.M11*96-GetDpiForWindow(source.Handle))<1,
            "window and WPF scale disagree");
        Expect(WorkArea()==area && area.Contains(SurfaceBounds()),"drop visible on target "+area+" actual="+SurfaceBounds());
        ExpectBounds(Place(area,compact?MiniW:W,compact?MiniH:H),"drop");
        ExpectInsideWindow();
    }
    async Task CheckInterruptedDrag(Rect area,string animation,List<string> log){
        var matrix=PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice;
        var pointer=matrix.Transform(new Point(area.Left+area.Width*.6,area.Top+area.Height*.4));
        BeginDrag(new Point(MiniW/2,MiniH/2));
        MoveDrag(pointer);
        var held=shell.PointToScreen(dragGrab);
        Expect((held-pointer).Length<2.5,"initial grab during "+animation);
        // The simulated drag has no mouse capture. Moving the window under
        // the system cursor can send unrelated input during this wait.
        var move=new System.Windows.Input.MouseEventArgs(System.Windows.Input.Mouse.PrimaryDevice,Environment.TickCount){
            RoutedEvent=System.Windows.Input.Mouse.PreviewMouseMoveEvent
        };
        RaiseEvent(move);
        Expect(!move.Handled && dragging,"uncaptured mouse move interrupted "+animation);
        var up=new System.Windows.Input.MouseButtonEventArgs(System.Windows.Input.Mouse.PrimaryDevice,
            Environment.TickCount,System.Windows.Input.MouseButton.Left){RoutedEvent=PreviewMouseLeftButtonUpEvent};
        RaiseEvent(up);
        Expect(!up.Handled && dragging,"uncaptured mouse up interrupted "+animation);
        await Task.Delay(350);
        var drift=(shell.PointToScreen(dragGrab)-held).Length;
        Expect(drift<1,"pointer drift during "+animation+": "+drift);
        // Mouse up can be ahead of the last move delivered to WPF.
        var release=pointer-new Vector(0,15);
        FinishDrag(release,false);
        await Task.Delay(300);
        Expect((shell.PointToScreen(dragGrab)-release).Length<2.5,"last position during "+animation);
        ExpectBounds(Place(area,MiniW,MiniH),"settled "+animation);
        log.Add("grab during "+animation+" PASS drift="+drift+"px");
    }
    async void CheckDock(){
        var log=new List<string>();
        try{
            Title="Puppy · 定位实测";
            await AwaitLive();
            var a=WorkArea();
            log.Add("live sessions="+packet.rows.Length+" work="+a.Width+"x"+a.Height);
            foreach(var screen in new[]{a,new Rect(-1440,0,1440,900),new Rect(0,-720,1024,680)}){
                foreach(double x in new[]{0,.25,.5,.75,1}){
                    foreach(double y in new[]{0,.25,.5,.75,1}){
                        anchorX=x;anchorY=y;
                        var full=Place(screen,W,H);
                        Expect(screen.Contains(full) && full.Contains(Place(screen,CardW,CardH)) &&
                            full.Contains(Place(screen,MiniW,MiniH)),"work area");
                    }
                }
            }
            log.Add("geometry 75 positions PASS");
            SetQuiet(-1);
            anchorX=anchorY=1;
            ArrangeHome(a);
            Toggle(true);await Task.Delay(120);
            await CheckInterruptedDrag(a,"fold",log);
            Expect(compact && active==null,"need an idle capsule");
            BeginDrag(new Point(MiniW/2,MiniH/2));
            var nearEdge=PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice.Transform(
                new Point(a.Left+30+dragGrab.X,a.Top+30+dragGrab.Y));
            MoveDrag(nearEdge);
            FinishDrag(nearEdge,true);
            await Task.Delay(40);
            await CheckInterruptedDrag(a,"snap",log);
            await CheckShorterHost(a,log);
            var displays=Forms.Screen.AllScreens.OrderBy(s=>s.Primary).ToArray();
            foreach(var display in displays){
              var work=display.WorkingArea;
              var center=new Point(work.Left+work.Width/2,work.Top+work.Height/2);
              var previous=shell.PointToScreen(new Point(MiniW/2,MiniH/2));
              var seam=new Point(Bound(previous.X,work.Left+3,work.Right-3),
                  Bound(previous.Y,work.Top+3,work.Bottom-3));
              await CheckDrop(seam);
              await CheckDrop(center,steady:true);
              Expect((shell.PointToScreen(dragGrab)-center).Length<2.5,"capsule release at center");
              var saved=AnchorText();
              Expect(ReadAnchor(saved)==MonitorAt(center) && restoreCompact,"saved display");
              FitScreen(ReadAnchor("1 1 "+center.X+" "+center.Y+" 1"));
              await Task.Delay(330);
              var screen=WorkArea(MonitorAt(center));
              log.Add("monitor="+work+" scale="+PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice.M11+
                  " area="+screen+" actual="+SurfaceBounds());
              ExpectBounds(Place(screen,MiniW,MiniH),"restore on monitor");
              var bottom=shell.PointToScreen(dragGrab);
              var shortPull=bottom-new Vector(0,12);
              await CheckDrop(shortPull,steady:true);
              Expect((shell.PointToScreen(dragGrab)-shortPull).Length<2.5,"short pull away from bottom");
              await CheckDrop(bottom-new Vector(0,3));
              Expect(anchorY==1,"snap on return to bottom");
              var above=new Point(bottom.X,work.Top+work.Height*.21);
              await CheckDrop(above,steady:true);
              Expect((shell.PointToScreen(dragGrab)-above).Length<2.5,"bottom to top, no horizontal motion");
              var moved=AnchorText();
              anchorY=1;
              FitScreen(ReadAnchor(moved));
              await Task.Delay(100);
              Expect((shell.PointToScreen(dragGrab)-above).Length<2.5,"restore upward drop");
              foreach(double x in new[]{0.0,1.0}){
                foreach(double y in new[]{0.0,1.0}){
                    var drop=new Point(x==0?screen.Left+25+dragGrab.X:screen.Right-25-dragGrab.X,
                        y==0?screen.Top+25+dragGrab.Y:screen.Bottom-25-dragGrab.Y);
                    var pointer=PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice.Transform(drop);
                    await CheckDrop(pointer);
                    Expect(Math.Abs(anchorX-x)<.0001 && Math.Abs(anchorY-y)<.0001,"snap "+anchorX+","+anchorY);
                    ExpectBounds(Place(screen,MiniW,MiniH),"capsule");
                    Toggle(false);await Task.Delay(435);
                    ExpectBounds(Place(screen,W,H),"panel");
                    Toggle(true);await Task.Delay(415);
                    ExpectBounds(Place(screen,MiniW,MiniH),"return");
                }
              }
              log.Add("capsule crossing, vertical drag, stable release, 4 corners, panel, restore PASS "+screen.Width+"x"+screen.Height);
            }
            Toggle(false);await Task.Delay(435);
            foreach(var display in displays){
                var work=display.WorkingArea;
                await CheckDrop(new Point(work.Left+work.Width/3,work.Top+work.Height/5));
                var screen=WorkArea();
                var inside=new Point(screen.Left+(screen.Width-W)/2+83,screen.Top+(screen.Height-H)/2+32);
                await CheckDrop(PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice.Transform(inside),
                    magnet:false,steady:true);
                var backupPanel=AnchorText();
                Expect(ReadAnchor(backupPanel)==MonitorAt(shell.PointToScreen(dragGrab)) && !restoreCompact,"panel display");
            }
            log.Add("expanded panel crossing PASS");
            Toggle(true);await Task.Delay(415);
            await CheckDrop(PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice.Transform(
                new Point(a.Left+25+MiniW/2,a.Top+CapsuleTop+11+MiniH/2)),false);
            ExpectBounds(new Rect(a.Left+25,a.Top+CapsuleTop+11,MiniW,MiniH),"alt");
            var backup=AnchorText();
            anchorX=anchorY=1;
            ReadAnchor(backup);
            Expect(restoreCompact && backup==AnchorText(),"saved anchor");
            ReadAnchor("NaN -3 0 0 1");
            Expect(backup==AnchorText(),"invalid anchor");
            log.Add("free position, anchor roundtrip PASS");
            // Use a native caret on our own UI thread, even when the test is in the background.
            anchorX=.18;anchorY=.27;
            ArrangeHome(a);await Task.Delay(180);
            var home=SurfaceBounds();
            var host=new Window{Title="Puppy · 光标测试",ShowInTaskbar=false,WindowStyle=WindowStyle.None,
                ResizeMode=ResizeMode.NoResize,Left=home.Left+15,Top=home.Top+3,Width=150,Height=36};
            host.Show();host.Activate();
            bool created=false;
            try{
                await Task.Delay(200);
                var hwnd=new WindowInteropHelper(host).Handle;
                created=CreateCaret(hwnd,IntPtr.Zero,2,18);
                Expect(created && SetCaretPos(15,9) && ShowCaret(hwnd),"native caret");
                await Task.Delay(90);
                var caret=CaretArea();
                Expect(!caret.IsEmpty && home.IntersectsWith(caret),"test window caret");
                CheckCaret();await Task.Delay(330);
                Expect(displaced && !SurfaceBounds().IntersectsWith(caret),"avoid");
                DestroyCaret();created=false;
                CheckCaret();CheckCaret();
                Expect(displaced,"debounce");
                CheckCaret();await Task.Delay(340);
                ExpectBounds(home,"return when text input ends");
                log.Add("native caret avoidance, hold and return PASS");
            }finally{
                if(created)DestroyCaret();
                host.Close();
            }
            File.WriteAllLines(Report,log);
            Application.Current.Shutdown(0);
        }catch(Exception e){
            log.Add("FAIL "+e.Message+" "+e.StackTrace);
            File.WriteAllLines(Report,log);
            Application.Current.Shutdown(1);
        }
    }
}
