using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;

partial class PuppyWindow {
    // The WIC GIF writer's default dither flickers on the pale window surface.
    static BitmapSource Indexed(RenderTargetBitmap bitmap) {
        var palette=new BitmapPalette(bitmap,256);
        int width=bitmap.PixelWidth,height=bitmap.PixelHeight;
        var colors=palette.Colors.ToArray();
        var cache=new Dictionary<int,byte>();
        var source=new int[width*height];
        var pixels=new byte[source.Length];
        bitmap.CopyPixels(source,4*width,0);
        for(int i=0;i<pixels.Length;i++){
            int pixel=source[i];
            byte best;
            if(!cache.TryGetValue(pixel,out best)){
                int min=int.MaxValue;
                for(int j=0;j<colors.Length;j++){
                    int dr=((pixel>>16)&255)-colors[j].R;
                    int dg=((pixel>>8)&255)-colors[j].G;
                    int db=(pixel&255)-colors[j].B;
                    int distance=dr*dr+dg*dg+db*db;
                    if(distance<min){min=distance;best=(byte)j;if(min==0)break;}
                }
                cache[pixel]=best;
            }
            pixels[i]=best;
        }
        return BitmapSource.Create(width,height,96,96,PixelFormats.Indexed8,palette,pixels,width);
    }
    async Task CheckHeaderMail(Packet baseline){
        Expect(backend==null && mode=="--preview","sample mode required");
        var mark=Walk<Image>(browseHeader).Single(i=>i.Source==headerIcon);
        var hit=InputHitTest(mark.TranslatePoint(new Point(17,17),this));
        Expect(hit==mark,"icon hover target");
        var sample=Examples();
        sample.alerts=new[]{new Alert{id=sample.rows[0].id,token=sample.rows[0].token}};
        var frames=new List<RenderTargetBitmap>();
        var area=new Rect(0,3,136,60);
        var brush=new VisualBrush(panel){ViewboxUnits=BrushMappingMode.Absolute,Viewbox=area};
        var visual=new DrawingVisual();
        using(var dc=visual.RenderOpen())dc.DrawRectangle(brush,null,new Rect(area.Size));
        headerMail.Stop();
        int split=0;
        foreach(bool alert in new[]{false,true}){
            if(alert){
                split=frames.Count;
                Receive(sample);
            }else{
                mark.RaiseEvent(new MouseEventArgs(Mouse.PrimaryDevice,Environment.TickCount){RoutedEvent=Mouse.MouseEnterEvent});
            }
            bool moving=false;
            for(int i=0;i<45;i++){
                var frame=new RenderTargetBitmap(408,180,288,288,PixelFormats.Pbgra32);
                frame.Render(visual);
                frames.Add(frame);
                if(headerMail.Phase>0 && headerMail.Alert==alert)moving=true;
                if(moving && headerMail.Phase==0)break;
                await Task.Delay(36);
            }
            Expect(moving && headerMail.Phase==0,"header animation starts and settles");
        }
        Receive(sample);
        await Task.Delay(90);
        Expect(headerMail.Phase==0,"no repeated mail on refresh");
        SetQuiet(-1);
        PlayHeaderMail(true);
        await Task.Delay(90);
        Expect(headerMail.Phase==0,"quiet header");
        SetQuiet(0);
        reduced=true;
        PlayHeaderMail(false);
        await Task.Delay(90);
        Expect(headerMail.Phase==0,"reduced header");
        reduced=false;
        Receive(baseline);
        SaveMotion(frames,"pulse-header.gif",i=>(byte)(i==0 || i==split?55:5));
    }
    void TouchSpot(Spot expected,double x,double y){
        var dog=capsulePuppy;
        var point=new Point(x*dog.ActualWidth/128,y*dog.ActualHeight/128);
        var location=dog.TranslatePoint(point,this);
        var hit=InputHitTest(location);
        Expect(hit==dog,"puppy hit: "+expected+" at "+location+" got "+hit+" pose "+dog.Scene+
            " visible="+dog.IsVisible+" bounds="+dog.RenderSize+" time="+dog.Time);
        dog.PetAt(point);
        Expect(dog.Touched==expected && compact,"puppy response: "+expected);
    }
    // RaiseEvent exercises the routed handlers, but does not update WPF's
    // physical pointer. Pair each synthetic event with its own hover state.
    sealed class PreviewHover : MouseEventArgs {
        public PreviewHover(RoutedEvent action):base(Mouse.PrimaryDevice,Environment.TickCount){
            RoutedEvent=action;
        }
    }
    async Task RecordPetting(){
        Expect(backend==null && mode=="--preview","puppy samples only");
        var frames=new List<RenderTargetBitmap>();
        var area=new Rect(shell.TranslatePoint(new Point(-24,-90),stage),new Size(MiniW+48,MiniH+110));
        var visual=new DrawingVisual();
        using(var dc=visual.RenderOpen()){
            dc.DrawRectangle(B("#F1F4FA"),null,new Rect(area.Size));
            dc.DrawRectangle(new VisualBrush(stage){ViewboxUnits=BrushMappingMode.Absolute,Viewbox=area},
                null,new Rect(area.Size));
        }
        Func<int,Task> record=async n=>{
            for(int i=0;i<n;i++){
                await Task.Delay(40);
                var bmp=new RenderTargetBitmap((int)area.Width*2,(int)area.Height*2,192,192,PixelFormats.Pbgra32);
                bmp.Render(visual);
                frames.Add(bmp);
            }
        };
        var before=SurfaceBounds();
        miniRow.RaiseEvent(new PreviewHover(Mouse.MouseEnterEvent));
        await record(27);
        var dog=capsulePuppy;
        Expect(dog!=null && dog.Scene==Pose.Peek && dog.IsHitTestVisible && Canvas.GetTop(dog)<0,"peek");
        ExpectBounds(before,"hover must not move the capsule");
        Save("puppy-peek");
        miniRow.RaiseEvent(new PreviewHover(Mouse.MouseLeaveEvent));
        await Task.Delay(75);
        perch.RaiseEvent(new PreviewHover(Mouse.MouseEnterEvent));
        TouchSpot(Spot.Head,64,29);
        await record(23);
        Expect(capsulePuppy==dog,"crossing onto the puppy keeps it visible");
        TouchSpot(Spot.LeftEar,16,59);
        await record(23);
        TouchSpot(Spot.RightEar,111,59);
        await record(23);
        TouchSpot(Spot.Nose,63,63);
        await record(23);
        TouchSpot(Spot.LeftPaw,35,101);
        await record(23);
        TouchSpot(Spot.RightPaw,93,101);
        await record(23);
        dog.StrokeHead(new Point(dog.ActualWidth*.35,dog.ActualHeight*.24));
        dog.StrokeHead(new Point(dog.ActualWidth*.65,dog.ActualHeight*.24));
        Expect(dog.Touched==Spot.Head,"horizontal stroke");
        await record(23);
        perch.RaiseEvent(new PreviewHover(Mouse.MouseLeaveEvent));
        await record(12);
        // Dispatcher timers can be deferred by frame capture. Still require
        // both leave timers to have finished before the preview succeeds.
        for(int i=0;i<20 && capsulePuppy!=null;i++)await Task.Delay(25);
        Expect(capsulePuppy==null,"leave capsule and puppy");
        SaveMotion(frames,"puppy-petting.gif",i=>(byte)(i==0 || i==frames.Count-1?36:5));
    }
    async Task CheckPuppies(Packet baseline){
        Expect(backend==null && mode=="--preview","puppy samples only");
        var sample=Examples();
        Filter(1);
        sample.rows=sample.rows.Skip(2).ToArray();
        Receive(sample);
        await Task.Delay(1150);
        Expect(emptyPuppy!=null && emptyPuppy.Scene==Pose.Friends && emptyPuppy.IsVisible,"pending cleared");
        Save("puppy-friends");
        StartSearch();
        sessionSearch.Text="海边散步";
        await Task.Delay(1100);
        Expect(emptyPuppy!=null && emptyPuppy.Scene==Pose.Search,"search overrides empty pending");
        var search=emptyPuppy;
        sessionSearch.Text+="中";
        Receive(sample);
        Expect(emptyPuppy==search,"no restart for another empty search");
        Save("puppy-search");
        EndSearch();
        Filter(0);
        Receive(baseline);
        Expect(emptyPuppy==null,"remove empty illustration");

        anchorY=1;
        ArrangeHome(WorkArea());
        Toggle(true);
        await Task.Delay(450);
        await RecordPetting();
        SetQuiet(-1);
        await Task.Delay(1370);
        Expect(capsulePuppy!=null && capsulePuppy.Scene==Pose.Sleep && miniMoon.IsVisible,"sleep");
        Save("puppy-sleep");
        sample=Examples();
        sample.alerts=new[]{new Alert{id=sample.rows[1].id,token=sample.rows[1].token}};
        Receive(sample);
        Expect(active==null && capsulePuppy.Scene==Pose.Sleep,"quiet blocks incoming mail");
        SetQuiet(0);
        var frames=new List<RenderTargetBitmap>();
        var area=new Rect(Pad+W-CardW-22,TopPad+H-CardH-92,CardW+44,CardH+120);
        var visual=new DrawingVisual();
        using(var dc=visual.RenderOpen()){
            dc.DrawRectangle(B("#DFE7F5"),null,new Rect(area.Size));
            dc.DrawRectangle(new VisualBrush(stage){ViewboxUnits=BrushMappingMode.Absolute,Viewbox=area},
                null,new Rect(area.Size));
        }
        bool moving=false;
        for(int i=0;i<53;i++){
            await Task.Delay(36);
            var frame=new RenderTargetBitmap((int)area.Width,(int)area.Height,96,96,PixelFormats.Pbgra32);
            frame.Render(visual);
            frames.Add(frame);
            if(capsulePuppy!=null && capsulePuppy.Time>0 && capsulePuppy.Time<1000)moving=true;
        }
        var mail=capsulePuppy;
        Expect(moving && mail!=null && mail.Scene==Pose.Letter && Canvas.GetTop(mail)<0,"new mail above card");
        Receive(sample);
        Expect(capsulePuppy==mail && mail.Time>=1400,"same alert settles");
        Save("puppy-letter");
        TouchSpot(Spot.Envelope,64,83);
        SaveMotion(frames,"pulse-puppy-letter.gif",i=>(byte)(i==frames.Count-1?125:4));
        Receive(baseline);
        Toggle(false);
        await Task.Delay(430);
        Expect(capsulePuppy==null,"no leftover puppy on panel");
        anchorY=0;
        ArrangeHome(WorkArea());
    }
    // Record only the in-process sample panel, with no desktop pixels or live data.
    async Task RecordMotion(){
        Expect(backend==null && mode=="--preview","sample mode required");
        var data=Examples();
        var states=data.rows.Take(2).Select(r=>new Alert {id=r.id,token=r.token}).ToArray();
        Receive(data);
        await Task.Delay(450);
        int w=(int)Width,h=(int)(H+2*Pad);
        var backdrop=B("#DFE7F5");
        var frames=new List<RenderTargetBitmap>();
        int movingFrames=0;
        for(int i=0;i<103;i++){
            if(i==3)Filter(1);
            if(i==15)Filter(0);
            if(i==26)Toggle(true);
            if(i==42){data.alerts=states;Receive(data);}
            if(i==60)NextAlert();
            if(i==75){data.alerts=new Alert[0];Receive(data);}
            if(i==87)Toggle(false);
            await Task.Delay(30);
            UpdateLayout();
            if(shell.ActualWidth>MiniW+1 && shell.ActualWidth<W-1)movingFrames++;
            var visual=new DrawingVisual();
            using(var dc=visual.RenderOpen()){
                dc.DrawRectangle(backdrop,null,new Rect(0,0,w,h));
                var content=new VisualBrush(stage){ ViewboxUnits=BrushMappingMode.Absolute,Viewbox=new Rect(0,TopPad-Pad,w,h) };
                dc.DrawRectangle(content,null,new Rect(0,0,w,h));
            }
            var bmp=new RenderTargetBitmap(w,h,96,96,PixelFormats.Pbgra32);
            bmp.Render(visual);
            frames.Add(bmp);
        }
        Hide();
        Expect(movingFrames>2,"animation frames missing");
        SaveMotion(frames,"pulse-05-motion.gif",i=>(byte)(i==0 || i==73 || i==57?68:5));
    }
    void SaveMotion(List<RenderTargetBitmap> frames,string name,Func<int,byte> frameDelay){
        var gif=new GifBitmapEncoder();
        foreach(var frame in frames)gif.Frames.Add(BitmapFrame.Create(Indexed(frame)));
        using(var stream=new MemoryStream()){
            gif.Save(stream);
            byte[] dataBytes=stream.ToArray();
            // WIC resets frame delay metadata to zero when encoding multiple frames.
            int index=0;
            int p=13+((dataBytes[10]&128)==0?0:(6<<(dataBytes[10]&7)));
            using(var file=new MemoryStream()){
                dataBytes[4]=(byte)'9';
                file.Write(dataBytes,0,p);
                file.Write(new byte[]{33,255,11},0,3);
                file.Write(System.Text.Encoding.ASCII.GetBytes("NETSCAPE2.0"),0,11);
                file.Write(new byte[]{3,1,0,0,0},0,5);
                while(p<dataBytes.Length && dataBytes[p]!=59){
                    int start=p;
                    if(dataBytes[p]==33){
                        p+=2;
                        while(dataBytes[p]!=0)p+=1+dataBytes[p];
                        p++;
                        continue;
                    }
                    Expect(dataBytes[p]==44,"GIF image block");
                    int flags=dataBytes[p+9];
                    p+=10+((flags&128)==0?0:(6<<(flags&7)));
                    p++;
                    while(dataBytes[p]!=0)p+=1+dataBytes[p];
                    p++;
                    byte delay=frameDelay(index);
                    file.Write(new byte[]{33,249,4,4,delay,0,0,0},0,8);
                    file.Write(dataBytes,start,p-start);
                    index++;
                }
                file.WriteByte(59);
                Expect(index==frames.Count,"GIF frame timing");
                File.WriteAllBytes(Path.Combine(workspace,"design",name),file.ToArray());
            }
        }
    }
}
