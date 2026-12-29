using System;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;

partial class PuppyWindow {
    enum Spot { Head, LeftEar, RightEar, Nose, LeftPaw, RightPaw, Envelope }

    sealed partial class Puppy {
        // Petting has its own clock: it never restarts the entrance or hides a letter.
        static readonly DependencyProperty TouchTimeProperty=DependencyProperty.Register(
            "TouchTime",typeof(double),typeof(Puppy),
            new FrameworkPropertyMetadata(1.0,FrameworkPropertyMetadataOptions.AffectsRender));
        double TouchTime {get{return (double)GetValue(TouchTimeProperty);}}
        public Spot Touched {get;private set;}
        int touchVersion;
        double? strokeStart;
        bool still;

        public void EnablePetting(bool reduced){
            still=reduced;
            IsHitTestVisible=true;
            Cursor=Cursors.Hand;
            MouseLeftButtonDown+=(s,e)=>{
                e.Handled=true;
                PetAt(e.GetPosition(this));
            };
            MouseMove+=(s,e)=>StrokeHead(e.GetPosition(this));
            MouseLeave+=(s,e)=>strokeStart=null;
        }
        // Map pointer coordinates back to the original drawing, including when
        // Windows DPI scaling or the capsule size changes.
        Point Local(Point p){
            return new Point(p.X*128/ActualWidth,p.Y*128/ActualHeight);
        }
        Spot Identify(Point p){
            bool left=p.X<64;
            if(Scene==Pose.Letter && p.Y>=62){
                if(p.Y>86 || (p.X>47 && p.X<82))return Spot.Envelope;
                return left?Spot.LeftPaw:Spot.RightPaw;
            }
            if(p.Y>=85)return left?Spot.LeftPaw:Spot.RightPaw;
            if(p.X<34 || p.X>94)return left?Spot.LeftEar:Spot.RightEar;
            if(Math.Abs(p.X-64)<19 && p.Y>=(Scene==Pose.Letter?37:46))return Spot.Nose;
            return Spot.Head;
        }
        public void PetAt(Point position){
            React(Identify(Local(position)));
        }
        public void StrokeHead(Point position){
            var p=Local(position);
            if(TouchTime<1 || p.Y>44 || p.X<32 || p.X>96){
                strokeStart=null;
                return;
            }
            if(!strokeStart.HasValue)strokeStart=p.X;
            if(Math.Abs(p.X-strokeStart.Value)>=20)React(Spot.Head);
        }
        void React(Spot part){
            Touched=part;
            strokeStart=null;
            int version=++touchVersion;
            if(still){
                SetValue(TouchTimeProperty,.4);
                InvalidateVisual();
                Later(520,()=>{if(version==touchVersion)SetValue(TouchTimeProperty,1.0);});
            }else{
                BeginAnimation(TouchTimeProperty,new DoubleAnimation(0,1,TimeSpan.FromMilliseconds(850)){
                    FillBehavior=FillBehavior.Stop});
            }
        }
        double Response(Spot part){
            if(part!=Touched || TouchTime>=1)return 0;
            return Math.Sin(Math.PI*Math.Pow(TouchTime,.72));
        }
        double EarFlick(Spot ear){
            return Response(ear)*(30-19*Math.Cos(TouchTime*4*Math.PI));
        }
        double Lean {
            get {
                return 9*(Response(Spot.RightEar)-Response(Spot.LeftEar))+
                    7*Response(Spot.Head)*Math.Sin(2*Math.PI*TouchTime);
            }
        }
        void Heart(DrawingContext dc,double x,double y,double size){
            dc.PushTransform(new TranslateTransform(x,y));
            dc.PushTransform(new ScaleTransform(size,size));
            Draw(dc,"M0 10 C-4 6 -13 1 -12 -5 C-11 -12 -4 -12 0 -6 C5 -13 13 -10 12 -4 Q11 2 0 10 Z",pink);
            dc.Pop();
            dc.Pop();
        }
        void PetAccents(DrawingContext dc){
            double love=Response(Spot.Head)+Response(Spot.Envelope);
            if(love>0){
                Heart(dc,16-12*TouchTime,31-36*TouchTime,love);
                if(Touched==Spot.Envelope)Heart(dc,116+20*TouchTime,42-28*TouchTime,.75*love);
            }
            double boop=Response(Spot.Nose);
            if(boop>0){
                dc.PushTransform(new TranslateTransform(119+12*TouchTime,23-10*TouchTime));
                dc.PushTransform(new ScaleTransform(boop,boop));
                Draw(dc,"M0 -16 Q1 -2 12 0 Q1 2 0 16 Q-1 2 -12 0 Q-1 -2 0 -16 Z",B("#FFB434"));
                dc.Pop();
                dc.Pop();
            }
        }
        void Nose(DrawingContext dc,string path,double y){
            double tap=Response(Spot.Nose);
            dc.PushTransform(new ScaleTransform(1+.55*tap,1+.4*tap,64,y));
            Draw(dc,path,black);
            dc.Pop();
        }
        void PawPads(DrawingContext dc,double x,double y){
            dc.DrawEllipse(cheek,null,new Point(x,y+3),6.5,4.8);
            for(int i=-1;i<=1;i++)
                dc.DrawEllipse(pink,null,new Point(x+6*i,y-6+2*Math.Abs(i)),2.2,2.6);
        }
    }
}
