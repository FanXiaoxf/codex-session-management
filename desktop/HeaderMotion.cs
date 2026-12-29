using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;

partial class PuppyWindow {
    HeaderMail headerMail;

    void AddHeaderIcon(Grid header){
        var mark=new Image{Source=headerIcon};
        RenderOptions.SetBitmapScalingMode(mark,BitmapScalingMode.HighQuality);
        Put(header,mark,18,17,34,34);
        headerMail=new HeaderMail(B(Blue)){IsHitTestVisible=false};
        // Allow the notification ring to extend past the icon without enlarging its hit area.
        Put(header,headerMail,10,9,50,50);
        // Leave mouse down and capture to the draggable header.
        mark.MouseEnter+=(s,e)=>{
            if(Mouse.LeftButton==MouseButtonState.Released)PlayHeaderMail(false);
        };
    }

    void PlayHeaderMail(bool alert){
        if(reduced || Muted || compact || background || sheet!=null || dragging ||
           WindowState==WindowState.Minimized || !headerMail.IsVisible)return;
        headerMail.Play(alert);
    }

    // The icon remains still. Only the slip inside the envelope and the accent move.
    sealed class HeaderMail : FrameworkElement {
        static readonly DependencyProperty PhaseProperty=DependencyProperty.Register("Phase",typeof(double),
            typeof(HeaderMail),new FrameworkPropertyMetadata(0.0,FrameworkPropertyMetadataOptions.AffectsRender));
        // In B-Letter.svg's 128-unit coordinates, between the paws and behind the front fold.
        static readonly Geometry pocket=Geometry.Parse("M49 62 H79 V73 Q80 82 87 84 L68 95 Q64 97 59 95 L41 86 Q49 82 49 74 Z");
        static readonly Geometry heart=Geometry.Parse("M64 92 C60 88 52 84 53 78 C54 73 60 72 64 77 C69 71 76 74 75 80 Q74 85 64 92 Z");
        readonly Brush blue;
        readonly Pen rays,ring,outline=new Pen(Brushes.White,4),ink=new Pen(B("#191919"),3.5);
        public double Phase {get{return (double)GetValue(PhaseProperty);}}
        public bool Alert {get;private set;}

        public HeaderMail(Brush blue){
            this.blue=blue;
            rays=new Pen(blue,5.5){StartLineCap=PenLineCap.Round,EndLineCap=PenLineCap.Round};
            ring=new Pen(blue,3);
            IsVisibleChanged+=(s,e)=>{if(!IsVisible)Stop();};
        }
        public void Stop(){BeginAnimation(PhaseProperty,null);}
        public void Play(bool alert){
            if(Phase>0 && (Alert || !alert))return;
            Alert=alert;
            BeginAnimation(PhaseProperty,new DoubleAnimation(0,1,TimeSpan.FromMilliseconds(alert?1280:960)){
                FillBehavior=FillBehavior.Stop});
        }
        static double Smooth(double t){
            t=Bound(t,0,1);
            return t*t*(3-2*t);
        }
        protected override void OnRender(DrawingContext dc){
            double t=Phase;
            if(t<=0)return;
            dc.PushTransform(new MatrixTransform((ActualWidth-16)/128,0,0,(ActualHeight-16)/128,8,8));
            double lift=Smooth(t/.29)-Smooth((t-.68)/.32);
            dc.PushClip(pocket);
            dc.PushTransform(new TranslateTransform(0,38*(1-lift)));
            dc.DrawRoundedRectangle(Brushes.White,ink,new Rect(40,65,48,45),5,5);
            dc.DrawGeometry(Alert?blue:B("#EA6273"),null,heart);
            dc.Pop();
            dc.Pop();

            double pop=Smooth((t-.13)/.19);
            double fade=1-Smooth((t-.63)/.27);
            dc.PushOpacity(pop*fade);
            if(Alert){
                double wave=Smooth((t-.26)/.45);
                var center=new Point(111,30-18*pop+4*Smooth((t-.32)/.14));
                dc.PushOpacity(1-wave);
                dc.DrawEllipse(null,ring,center,13+wave*19,13+wave*19);
                dc.Pop();
                double radius=pop*(16-3*Smooth((t-.32)/.14));
                dc.DrawEllipse(blue,outline,center,radius,radius);
            }else{
                dc.DrawLine(rays,new Point(108,12),new Point(108+8*pop,12-13*pop));
                dc.DrawLine(rays,new Point(119,22),new Point(119+13*pop,22-5*pop));
            }
            dc.Pop();
            dc.Pop();
        }
    }
}
