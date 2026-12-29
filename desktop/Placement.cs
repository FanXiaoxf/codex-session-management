using System;
using System.IO;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Input;
using System.Windows.Threading;

partial class PuppyWindow {
    const double Inset=12, Magnet=32;
    // Reserve headroom before hover so the mouse never chases a moving button.
    double CapsuleTop {get{return 76*CapsuleScale;}}
    double anchorX=1, anchorY=0;
    bool dragging, avoid=true, snapped=true, restoreCompact;
    Point dragGrab, dragStart;
    Point? lastDragPointer;
    Point? parkedOrigin;
    readonly TranslateTransform offset=new TranslateTransform();
    readonly DispatcherTimer guard=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(450)};
    int clearTicks;
    bool displaced;
    static double Bound(double n,double low,double high){return Math.Max(low,Math.Min(n,high));}
    static double Dock(double start,double size,double low,double high,bool magnet,double travel){
        if(magnet && travel<=0 && start-low<=Magnet)return low+Inset;
        if(magnet && travel>=0 && high-start-size<=Magnet)return high-size-Inset;
        return Bound(start,low+Inset,high-size-Inset);
    }
    // Save the small capsule's home, independent of the size of the alert or panel.
    void Anchor(Rect area,Rect released,bool magnet,Vector travel){
        // Let a short pull away from an edge detach. Ignore sideways jitter
        // so dragging along the edge still keeps the capsule aligned.
        bool horizontal=Math.Abs(travel.X)>Math.Abs(travel.Y);
        double x=Dock(released.X,released.Width,area.Left,area.Right,magnet,horizontal?travel.X:0);
        double top=compact?CapsuleTop:Inset;
        double y=Dock(released.Y,released.Height,area.Top+top-Inset,area.Bottom,magnet,horizontal?0:travel.Y);
        if(y<=area.Top+top+.01)y=area.Top+Inset;
        if(x+released.Width/2>=area.Left+area.Width/2)x+=released.Width-HomeWidth;
        if(y+released.Height/2>=area.Top+area.Height/2)y+=released.Height-HomeHeight;
        anchorX=Bound((x-area.Left-Inset)/Math.Max(1,area.Width-HomeWidth-Inset*2),0,1);
        anchorY=Bound((y-area.Top-Inset)/Math.Max(1,area.Height-HomeHeight-Inset*2),0,1);
    }
    Rect Place(Rect a,double w,double h){
        double x=a.Left+Inset+anchorX*Math.Max(0,a.Width-2*Inset-HomeWidth);
        double y=a.Top+Inset+anchorY*Math.Max(0,a.Height-2*Inset-HomeHeight);
        if(anchorX>=.5)x+=HomeWidth-w;
        if(anchorY>=.5)y+=HomeHeight-h;
        double top=h<H?CapsuleTop:Inset;
        return new Rect(Bound(x,a.Left+Inset,a.Right-Inset-w),
                        Bound(y,a.Top+top,a.Bottom-Inset-h),w,h);
    }
    static Rect Dodge(Rect box,Rect panelBounds,Rect caret){
        if(caret.IsEmpty)return box;
        caret.Inflate(18,16);
        if(!box.IntersectsWith(caret))return box;
        double up=caret.Top-box.Height-1,down=caret.Bottom+1;
        if(up>=panelBounds.Top && (down+box.Height>panelBounds.Bottom || box.Top-up<=down-box.Top))
            box.Y=up;
        else if(down+box.Height<=panelBounds.Bottom)box.Y=down;
        return box;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Pixels {public int x,y;}
    [StructLayout(LayoutKind.Sequential)]
    struct GuiInfo {
        public int size,flags;
        public IntPtr active,focus,capture,menu,move,caret;
        public BoxRect bounds;
    }
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint id,ref GuiInfo data);
    [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr hwnd,ref Pixels p);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromPoint(Pixels p,uint flags);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out Pixels p);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hwnd,IntPtr after,int x,int y,int w,int h,uint flags);
    Point PointerPixels(){
        Pixels p;
        return GetCursorPos(out p)?new Point(p.x,p.y):PointToScreen(Mouse.GetPosition(this));
    }
    static IntPtr MonitorAt(Point p){
        return MonitorFromPoint(new Pixels{x=(int)Math.Round(p.X),y=(int)Math.Round(p.Y)},2);
    }
    void MoveWindowTo(Point pixels){
        // Move both axes together, without resizing, reordering or activating the window.
        const uint flags=0x0001|0x0004|0x0010;
        SetWindowPos(new WindowInteropHelper(this).Handle,IntPtr.Zero,
            (int)Math.Round(pixels.X),(int)Math.Round(pixels.Y),0,0,flags);
    }
    void BeginDrag(Point grab){
        dragging=true;
        SyncPuppy();
        dragGrab=grab;
        dragStart=shell.PointToScreen(grab);
        lastDragPointer=null;
        // Hold the displayed frame if a fold, snap or caret dodge is still in
        // progress. FinishDrag lays out the final state at the release point.
        Animate(offset,TranslateTransform.XProperty,offset.X,0);
        Animate(offset,TranslateTransform.YProperty,offset.Y,0);
        Animate(shell,WidthProperty,shell.Width,0);
        Animate(shell,HeightProperty,shell.Height,0);
    }
    void MoveDrag(Point pointer){
        // Moving the HWND can itself generate another mouse move.
        if(lastDragPointer==pointer)return;
        lastDragPointer=pointer;
        // DragMove constrains the top of the full transparent window. A bottom-docked
        // capsule must be able to move hundreds of pixels above that limit.
        var target=PresentationSource.FromVisual(this).CompositionTarget;
        var matrix=target.TransformToDevice;
        var grab=(Vector)shell.TranslatePoint(dragGrab,this);
        MoveWindowTo(pointer-matrix.Transform(grab));
        // Windows may have applied a new DPI and a suggested window position mid-move.
        if(matrix!=target.TransformToDevice)MoveWindowTo(pointer-target.TransformToDevice.Transform(grab));
    }
    void EndDrag(){
        if(!dragging)return;
        FinishDrag(PointerPixels(),snapped && (Keyboard.Modifiers&ModifierKeys.Alt)==0);
    }
    void FinishDrag(Point pointer,bool magnet){
        dragging=false;
        if(IsMouseCaptured)ReleaseMouseCapture();
        if(!IsLoaded)return;
        MoveDrag(pointer);
        // The pointer can already be on the next screen while most of the
        // transparent backing window is still on the previous one.
        FitScreen(MonitorAt(pointer),pointer,magnet);
        // FitScreen already handled any DPI change during the drag.
        ++displayChanges;
        SaveAnchor();
    }
    Rect CaretArea(){
        // Only the foreground native insertion point. No keystrokes, text or title access.
        if(!avoid || (mode!="" && mode!="--check-dock") || IsActive)return Rect.Empty;
        var gui=new GuiInfo{size=Marshal.SizeOf(typeof(GuiInfo))};
        // The dock test owns its caret. Don't depend on which app has focus during the test.
        uint thread=mode=="--check-dock"?GetCurrentThreadId():0;
        if(!GetGUIThreadInfo(thread,ref gui) || gui.caret==IntPtr.Zero)return Rect.Empty;
        var p=new Pixels{x=gui.bounds.left,y=gui.bounds.top};
        int height=gui.bounds.bottom-gui.bounds.top;
        if(height<=0 || height>240 || !ClientToScreen(gui.caret,ref p))return Rect.Empty;
        var source=PresentationSource.FromVisual(this);
        if(source==null)return Rect.Empty;
        var matrix=source.CompositionTarget.TransformFromDevice;
        return new Rect(matrix.Transform(new Point(p.x,p.y)),
            matrix.Transform(new Point(p.x+Math.Max(2,gui.bounds.right-gui.bounds.left),p.y+height)));
    }
    void CheckCaret(){
        if(!compact || !avoid || dragging || shell.IsMouseOver || OverCapsule || Mouse.Captured!=null ||
           Mouse.LeftButton==MouseButtonState.Pressed || Math.Abs(shell.ActualHeight-IslandHeight)>1)return;
        var area=WorkArea();
        var home=Place(area,IslandWidth,IslandHeight);
        var frame=Place(area,W,H);
        var caret=CaretArea();
        var target=Dodge(home,frame,caret);
        if(target==home){
            if(!displaced || ++clearTicks<3)return;
        }else{
            clearTicks=0;
            var origin=parkedOrigin??frame.TopLeft;
            var current=new Rect(origin.X+offset.X,origin.Y+offset.Y,home.Width,home.Height);
            if(displaced && Dodge(current,frame,caret)==current)return;
        }
        displaced=target!=home;
        var basis=OriginFor(frame,target);
        Animate(offset,TranslateTransform.YProperty,target.Top-basis.Y,240);
        SyncPuppy(250);
    }
    void Shape(double width,double height,int duration,bool spring=false){
        if(dragging)return;
        Shape(WorkArea(),width,height,duration,spring);
    }
    void Shape(Rect area,double width,double height,int duration,bool spring=false){
        var frame=Place(area,W,H);
        var home=Place(area,width,height);
        var target=compact && !shell.IsMouseOver ? Dodge(home,frame,CaretArea()) : home;
        displaced=target!=home;clearTicks=0;
        var basis=OriginFor(frame,target);
        Morph(offset,TranslateTransform.XProperty,target.Left-basis.X,duration,spring);
        Morph(offset,TranslateTransform.YProperty,target.Top-basis.Y,duration,spring);
        Morph(shell,WidthProperty,width,duration,spring);
        Morph(shell,HeightProperty,height,duration,spring);
    }
    Point OriginFor(Rect frame,Rect target){
        if(parkedOrigin.HasValue){
            var origin=parkedOrigin.Value;
            if(new Rect(origin,frame.Size).Contains(target))return origin;
            // Only a later expansion or a caret dodge needs more drawing room.
            PositionFrame(frame,origin+new Vector(offset.X,offset.Y));
        }
        return frame.TopLeft;
    }
    void PositionFrame(Rect frame,Point? released){
        parkedOrigin=null;
        var origin=new Point(frame.Left-Pad,frame.Top-TopPad);
        MoveWindowTo(PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice.Transform(origin));
        offset.BeginAnimation(TranslateTransform.XProperty,null);
        offset.BeginAnimation(TranslateTransform.YProperty,null);
        offset.X=released.HasValue?Bound(released.Value.X-frame.Left,-Pad,W+Pad-shell.ActualWidth):0;
        offset.Y=released.HasValue?Bound(released.Value.Y-frame.Top,-Pad,H+Pad-shell.ActualHeight):0;
    }
    void ArrangeHome(Rect area,Point? released=null){
        PositionFrame(Place(area,W,H),released);
        Shape(area,compact?IslandWidth:W,compact?IslandHeight:H,released.HasValue?210:0);
    }
    void ParkWindow(Rect area,Rect released){
        // Re-centering the large HWND and counter-moving the WPF visual can
        // show the old bitmap hundreds of pixels away for one compositor frame.
        // Keep both where the drag left them. Only a real snap needs motion.
        var home=Place(area,released.Width,released.Height);
        var origin=released.TopLeft-new Vector(offset.X,offset.Y);
        var delta=home.TopLeft-released.TopLeft;
        displaced=false;clearTicks=0;
        // Normal magnetic travel fits in the transparent margin. For a drop
        // outside the work area, bring the surface back without changing its
        // position inside the HWND.
        var available=new Rect(origin,new Size(W,H));
        available.Inflate(Pad-1,Pad-1);
        // On a shorter display the old bottom offset may lie outside the
        // resized HWND. Rebase the frame before preserving the drop position.
        if(!available.Contains(released)){
            ArrangeHome(area,released.TopLeft);
            return;
        }
        if(!available.Contains(home)){
            origin+=delta;
            var matrix=PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice;
            MoveWindowTo(matrix.Transform(origin-new Vector(Pad,TopPad)));
        }else{
            if(Math.Abs(delta.X)>.001)Animate(offset,TranslateTransform.XProperty,offset.X+delta.X,135);
            if(Math.Abs(delta.Y)>.001)Animate(offset,TranslateTransform.YProperty,offset.Y+delta.Y,135);
        }
        if(Math.Abs(shell.Width-home.Width)>.001)Animate(shell,WidthProperty,home.Width,180);
        if(Math.Abs(shell.Height-home.Height)>.001)Animate(shell,HeightProperty,home.Height,180);
        parkedOrigin=origin;
    }
    static string AnchorPath {get{return Path.Combine(Path.GetDirectoryName(LookFile),"anchor.txt");}}
    string AnchorText(){
        var a=WorkArea();
        var p=PresentationSource.FromVisual(this).CompositionTarget.TransformToDevice.Transform(
            new Point(a.Left+a.Width/2,a.Top+a.Height/2));
        return String.Format(CultureInfo.InvariantCulture,"{0:R} {1:R} {2} {3} {4}",anchorX,anchorY,
            (int)p.X,(int)p.Y,compact?1:0);
    }
    void SaveAnchor(){
        if(mode!="" || !IsLoaded)return;
        try{
            Directory.CreateDirectory(Path.GetDirectoryName(AnchorPath));
            File.WriteAllText(AnchorPath,AnchorText());
        } catch(IOException){} catch(UnauthorizedAccessException){}
    }
    IntPtr ReadAnchor(string line){
        var values=line.Trim().Split(' ');
        double x,y;
        var p=new Pixels();
        if(values.Length!=5 || !Double.TryParse(values[0],NumberStyles.Float,CultureInfo.InvariantCulture,out x) ||
           !Double.TryParse(values[1],NumberStyles.Float,CultureInfo.InvariantCulture,out y) ||
           !(x>=0 && x<=1 && y>=0 && y<=1) || !Int32.TryParse(values[2],out p.x) ||
           !Int32.TryParse(values[3],out p.y))return IntPtr.Zero;
        anchorX=x;anchorY=y;restoreCompact=values[4]=="1";
        return MonitorFromPoint(p,1);
    }
    void BeginPlacement(){
        PreviewMouseMove+=(s,e)=>{
            if(!dragging || !IsMouseCaptured)return;
            e.Handled=true;
            if(e.LeftButton==MouseButtonState.Pressed)MoveDrag(PointerPixels());
            else EndDrag();
        };
        PreviewMouseLeftButtonUp+=(s,e)=>{
            if(!dragging || !IsMouseCaptured)return;
            e.Handled=true;
            EndDrag();
        };
        LostMouseCapture+=(s,e)=>{if(e.OriginalSource==this)EndDrag();};
        var monitor=IntPtr.Zero;
        if(mode=="" || mode=="--check-dock")
            ((HwndSource)PresentationSource.FromVisual(this)).AddHook(DisplayEvent);
        if(mode==""){
            try{if(File.Exists(AnchorPath))monitor=ReadAnchor(File.ReadAllText(AnchorPath));}
            catch(IOException){}catch(UnauthorizedAccessException){}
            var source=(HwndSource)PresentationSource.FromVisual(this);
            SetupShortcut(source.Handle);
            if(loginMode!=null)restoreCompact=loginMode=="capsule";
            guard.Tick+=(s,e)=>CheckCaret();
            Closed+=(s,e)=>guard.Stop();
            if(restoreCompact){
                compact=true; panel.Visibility=Visibility.Hidden;panel.Opacity=0;
                island.Visibility=Visibility.Visible;island.Opacity=1;
                shell.Background=B("#17181D");
                if(avoid)guard.Start();
            }
        }
        FitScreen(monitor);
    }
    int displayChanges;
    IntPtr DisplayEvent(IntPtr hwnd,int message,IntPtr w,IntPtr l,ref bool handled){
        if(message==0x312 && shortcutId!=0 && w.ToInt32()==shortcutId){
            handled=true;
            if(!dragging && !quitting)ToggleWindow();
        }
        if(message==0x7e || message==0x2e0 || (message==0x1a && w.ToInt64()==47)){
            lastDragPointer=null;
            int ticket=++displayChanges;
            Later(230,()=>{if(IsLoaded && !dragging && ticket==displayChanges)FitScreen();});
        }
        return IntPtr.Zero;
    }
    void FitScreen(IntPtr monitor=default(IntPtr),Point? pointer=null,bool magnet=false){
        var target=PresentationSource.FromVisual(this).CompositionTarget;
        // On a drop near a seam or startup on another display, the backing window
        // can still have the old DPI. Recalculate once if moving it changed scale.
        for(int pass=0;pass<2;pass++){
            var matrix=target.TransformFromDevice;
            var a=WorkArea(monitor);
            double next=Math.Max(372,Math.Min(600,a.Height-60));
            if(H!=next){H=next;Height=HostHeight;Build();}
            Point? released=null;
            if(pointer.HasValue){
                var travel=MonitorAt(dragStart)==monitor?pointer.Value-dragStart:new Vector();
                var size=new Size(compact?IslandWidth:W,compact?IslandHeight:H);
                bool park=pass==0 && shell.Width>=size.Width-.01 && shell.Height>=size.Height-.01 &&
                    MonitorFromWindow(new WindowInteropHelper(this).Handle,2)==monitor;
                // SetWindowPos rounds the HWND origin to physical pixels. When keeping
                // that HWND in place, use its actual origin plus the fractional WPF
                // offset. Reconstructing it from the pointer can cause a 1 px snap.
                released=park
                    ? matrix.Transform(PointToScreen(new Point()))+(Vector)shell.TranslatePoint(new Point(),this)
                    : matrix.Transform(pointer.Value)-(Vector)dragGrab;
                var drop=new Rect(released.Value,size);
                Anchor(a,drop,magnet,travel);
                if(park){
                    ParkWindow(a,drop);
                    if(matrix==target.TransformFromDevice)break;
                    continue;
                }
            }
            ArrangeHome(a,released);
            if(matrix==target.TransformFromDevice)break;
        }
        SyncPuppy(pointer.HasValue?225:1);
    }
}
