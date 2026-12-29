using System;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Animation;

partial class PuppyWindow {
    enum Pose { Letter, Peek, Sleep, Friends, Search }

    // The three drawings in design/Pulse-Puppy, separated into moving parts.
    // All coordinates are in their original 128 x 128 view box.
    sealed partial class Puppy : FrameworkElement {
        public readonly Pose Scene;
        const double Rest=1450;
        static readonly DependencyProperty TimeProperty=DependencyProperty.Register(
            "Time",typeof(double),typeof(Puppy),
            new FrameworkPropertyMetadata(Rest,FrameworkPropertyMetadataOptions.AffectsRender));
        public double Time {get{return (double)GetValue(TimeProperty);}}
        static Pen Stroke(string color,double width){
            var p=new Pen(B(color),width){StartLineCap=PenLineCap.Round,EndLineCap=PenLineCap.Round,
                LineJoin=PenLineJoin.Round};
            p.Freeze();
            return p;
        }
        static readonly Pen ink=Stroke("#191919",4.2),fine=Stroke("#191919",3.5),
            blue=Stroke("#509EEA",5.5),lavender=Stroke("#998BDE",5);
        static readonly Brush black=B("#191919"),pink=B("#F1627C"),cheek=B("#FFB7AE");

        public Puppy(Pose scene,double size){
            Scene=scene;
            Width=Height=size;
            IsHitTestVisible=false;
            IsVisibleChanged+=(s,e)=>{if(!IsVisible)Stop();};
        }
        public void Stop(){
            BeginAnimation(TimeProperty,null);
            BeginAnimation(TouchTimeProperty,null);
        }
        public void Play(){
            BeginAnimation(TimeProperty,new DoubleAnimation(0,Rest,TimeSpan.FromMilliseconds(Rest)){
                FillBehavior=FillBehavior.Stop});
        }
        // Smooth steps keep each gesture local to its own time interval.
        double Step(double start,double length){
            double t=Bound((Time-start)/length,0,1);
            return t*t*(3-2*t);
        }
        double Beat(double start,double length){
            return Step(start,length/2)-Step(start+length/2,length/2);
        }
        static void Draw(DrawingContext dc,string path,Brush fill,Pen pen=null){
            dc.DrawGeometry(fill,pen,Glyphs.Path(path));
        }
        void Eyes(DrawingContext dc,string path,double y,double when){
            if(Response(Spot.Head)>.32 || Response(Spot.Envelope)>.32){
                dc.PushTransform(new TranslateTransform(0,y));
                Draw(dc,"M41 2 Q47 -7 53 2 M74 0 Q80 -9 86 0",null,ink);
                dc.Pop();
                return;
            }
            dc.PushTransform(new ScaleTransform(1,1-.91*Beat(when,155),64,y));
            Draw(dc,path,black);
            dc.Pop();
        }
        void Ears(DrawingContext dc,string left,string right,double x,double y,double when){
            double lift=30*Beat(when,300)-5*Beat(when+300,170);
            dc.PushTransform(new RotateTransform(lift+EarFlick(Spot.LeftEar),x,y));
            Draw(dc,left,Brushes.White,ink);
            dc.Pop();
            dc.PushTransform(new RotateTransform(-lift-EarFlick(Spot.RightEar),128-x,y));
            Draw(dc,right,Brushes.White,ink);
            dc.Pop();
        }
        void Cheeks(DrawingContext dc,double y){
            double blush=Response(Spot.Head);
            dc.DrawEllipse(cheek,null,new Point(39,y),7+3*blush,3.6+2*blush);
            dc.DrawEllipse(cheek,null,new Point(89,y-2),7+3*blush,3.6+2*blush);
        }
        protected override void OnRender(DrawingContext dc){
            dc.PushTransform(new ScaleTransform(ActualWidth/128,ActualHeight/128));
            // Layered windows pass fully transparent pixels through to the app
            // below. Keep the resting silhouette hittable while ears or paws lift.
            if(IsHitTestVisible){
                Draw(dc,"M5 58 Q10 13 64 10 Q118 12 123 58 L120 80 L107 89 V114 H78 V101 H50 V114 H20 V89 L6 80 Z",
                    B("#01000000"));
            }
            switch(Scene){
                case Pose.Letter: Letter(dc);break;
                case Pose.Friends: Friends(dc);break;
                default: Paws(dc);break;
            }
            PetAccents(dc);
            dc.Pop();
        }

        void Letter(DrawingContext dc){
            double enter=Step(0,220);
            dc.PushOpacity(enter);
            dc.PushTransform(new TranslateTransform(0,5*(1-enter)));
            dc.PushTransform(new RotateTransform(Lean,64,63));
            Draw(dc,"M25 30 Q30 15 49 13 C59 5 90 11 100 31 Q113 43 107 65 C102 91 35 93 25 71 Q13 62 25 30 Z",Brushes.White,ink);
            Ears(dc,"M35 27 C26 22 9 37 6 52 C3 64 10 73 19 71 Q29 71 30 55",
                "M94 24 C100 20 119 32 121 47 C125 61 117 68 111 68 Q98 68 98 52",33,25,175);
            Eyes(dc,"M43 45 C43 39 50 39 50 45 C50 51 42 51 43 45 Z M77 42 C78 37 84 38 84 42 C84 48 76 48 77 42 Z",44,790);
            Nose(dc,"M58 51 C58 46 70 45 70 50 C70 55 58 57 58 51 Z",51);
            Draw(dc,"M53 59 Q57 64 64 57 Q68 62 75 57",null,fine);
            Cheeks(dc,56);
            dc.Pop();
            dc.PushOpacity(Step(280,155));
            Draw(dc,"M102 16 L107 4 M112 23 L125 15",null,blue);
            dc.Pop();

            double lift=Step(210,190)-Step(565,190)+.55*Response(Spot.Envelope);
            dc.PushTransform(new TranslateTransform(0,-8*lift));
            dc.PushTransform(new RotateTransform(-5*lift,64,90));
            Draw(dc,"M18 82 Q18 74 26 74 Q62 73 100 74 Q109 74 109 82 L110 109 Q110 117 101 117 Q70 119 26 117 Q18 117 18 109 Z",B("#93CBFF"),ink);
            // The front fold masks the card. Draw the paws on top of both.
            dc.PushClip(Glyphs.Path("M32 61 H96 V84 L69 98 Q64 102 58 99 L32 85 Z"));
            dc.PushTransform(new TranslateTransform(0,37*(1-Step(565,310))-1.5*Beat(795,160)));
            Draw(dc,"M39 105 V73 Q39 68 44 68 Q65 66 84 68 Q89 68 89 73 V105 Z",B("#FFFDF9"),fine);
            double pulse=1+.1*Beat(915,285)+.15*Response(Spot.Envelope);
            dc.PushTransform(new ScaleTransform(pulse,pulse,64,83));
            Draw(dc,"M64 94 C61 91 51 85 51 79 C51 71 60 70 64 76 C68 69 77 71 77 79 C77 85 68 91 64 94 Z",pink);
            dc.Pop();
            dc.Pop();
            dc.Pop();
            Draw(dc,"M20 79 L58 99 Q64 102 69 98 L107 78 M21 114 Q35 101 50 95 M78 94 L107 114",null,fine);
            LetterPaw(dc,true);
            LetterPaw(dc,false);
            dc.Pop();
            dc.Pop();
            dc.Pop();
            dc.Pop();
        }

        void LetterPaw(DrawingContext dc,bool left){
            double wave=Response(left?Spot.LeftPaw:Spot.RightPaw);
            dc.PushTransform(new TranslateTransform((left?-6:6)*wave,-15*wave));
            Draw(dc,left?"M28 68 C31 61 47 63 47 73 Q47 86 35 85 C23 85 20 76 28 68 Z":
                "M82 72 C84 60 101 60 105 70 Q109 82 96 84 C86 86 79 80 82 72 Z",Brushes.White,ink);
            if(wave>.4)PawPads(dc,left?36:94,74);
            dc.Pop();
        }
        void Paw(DrawingContext dc,bool left){
            double show=Scene==Pose.Peek?Step(left?0:115,190):1;
            double wave=Response(left?Spot.LeftPaw:Spot.RightPaw);
            double x=left?35:93;
            dc.PushOpacity(show);
            dc.PushTransform(new TranslateTransform((left?-11:11)*wave,9*(1-show)-23*wave));
            dc.PushTransform(new RotateTransform(24*wave*Math.Sin(4*Math.PI*TouchTime),x,100));
            Draw(dc,left?"M47 95 C44 85 27 85 22 97 C18 105 23 112 31 113 C39 115 51 111 50 103 Q50 99 47 95 Z":
                "M82 93 Q87 86 96 89 C104 91 109 101 105 108 C101 117 82 114 79 105 Q77 100 82 93 Z",Brushes.White,ink);
            if(wave>.34)PawPads(dc,x,101);
            else Draw(dc,left?"M31 112 Q30 108 32 105 M39 112 L39.5 106":"M90 112 Q88 108 89 105 M98 112 Q99 108 97 105",null,fine);
            dc.Pop();
            dc.Pop();
            dc.Pop();
        }
        void Paws(DrawingContext dc){
            bool sleep=Scene==Pose.Sleep,find=Scene==Pose.Search;
            double nod=sleep?Step(200,590):0;
            double tilt=find?7*Step(0,220)-14*Step(370,360):-7*nod;
            double up=Scene==Pose.Peek?Step(245,430):1;
            dc.PushClip(new RectangleGeometry(new Rect(-20,-12,168,120)));
            dc.PushTransform(new TranslateTransform(0,101*(1-up)+7*nod-5*Response(Spot.Head)));
            dc.PushTransform(new RotateTransform(tilt+Lean,64,86));
            Draw(dc,"M23 54 C24 29 40 18 56 17 Q54 12 61 13 Q68 14 70 18 Q76 10 82 16 L80 20 C96 21 109 39 108 58 Q117 71 109 83 C105 94 89 101 68 102 C44 103 23 99 18 84 Q13 73 23 54 Z",Brushes.White,ink);
            Ears(dc,"M31 32 C22 31 11 45 7 57 C4 66 5 79 12 82 Q18 86 25 79 C30 74 30 65 31 61",
                "M101 34 C110 31 125 53 122 67 C122 77 114 84 108 80 Q101 78 99 64",30,34,Scene==Pose.Peek?520:Rest);
            if(sleep && Time>345)Draw(dc,"M41 56 Q47 62 54 56 M73 54 Q79 60 86 54",null,fine);
            else Eyes(dc,"M44 57 C44 51 51 51 51.6 56 Q52 62 48 62 Q43 62 44 57 Z M76 55 C76 50 83 49 83.6 55 Q84 60 80 60 Q76 60 76 55 Z",56,sleep?270:find?95:885);
            Nose(dc,"M57 63 C56 57 69 57 69 62 C70 67 58 70 57 63 Z",63);
            if(Scene==Pose.Peek){
                dc.PushTransform(new ScaleTransform(1,1+.48*Response(Spot.Nose),64,72));
                Draw(dc,"M58 74 Q57 87 64 87 Q71 87 69 73 L63 70 Z",B("#FF9B9B"),fine);
                dc.Pop();
            }
            Draw(dc,"M52 72 Q56 78 63 70 Q70 76 74 70",null,fine);
            Cheeks(dc,69);
            dc.Pop();
            dc.Pop();
            dc.Pop();
            Paw(dc,true);
            if(!find)Paw(dc,false);
            if(sleep){
                double z=Step(645,635);
                dc.PushOpacity(z);
                dc.PushTransform(new TranslateTransform(-8*(1-z),14*(1-z)));
                Draw(dc,"M103 28 H114 L103 40 H114 M120 6 H136 L120 23 H136",null,lavender);
                dc.Pop();
                dc.Pop();
            }
            if(find){
                double lens=Step(240,555);
                dc.PushOpacity(lens);
                dc.PushTransform(new TranslateTransform(16*(1-lens)-10*Beat(345,420),34*(1-lens)));
                Draw(dc,"M100 73 L115 92",null,ink);
                dc.DrawEllipse(B("#CBE7FB"),ink,new Point(84,56),23,23);
                dc.DrawEllipse(black,null,new Point(81,55),5,6);
                Draw(dc,"M71 48 Q74 42 81 41",null,highlight);
                Draw(dc,"M102 89 C96 78 110 70 118 80 C126 90 112 99 102 89 Z",Brushes.White,ink);
                dc.Pop();
                dc.Pop();
                dc.PushOpacity(Step(760,255));
                Draw(dc,"M112 8 Q112 -2 122 -2 C133 -2 134 9 127 13 Q122 16 122 21 M122 31 V31.2",null,blue);
                dc.Pop();
            }
        }
        static readonly Pen highlight=Stroke("#FFFFFF",4);

        void Friends(DrawingContext dc){
            double gold=Step(0,300),white=Step(280,365),land=Beat(560,270);
            dc.PushOpacity(gold);
            dc.PushTransform(new TranslateTransform(0,13*(1-gold)+4*land));
            Draw(dc,"M15 77 Q15 53 41 51 Q57 41 78 57 Q102 75 92 99 Q84 119 50 119 C26 119 11 104 15 77 Z",B("#FFCF80"),ink);
            Draw(dc,"M29 59 C23 56 6 74 5 86 Q3 104 14 105 Q24 105 23 92 M75 58 C91 61 111 80 105 93 Q98 106 86 96 L83 89",B("#EDAC51"),ink);
            Eyes(dc,"M33 85 C33 79 40 79 40 85 C40 90 33 91 33 85 Z M61 89 C61 82 69 82 69 89 C69 94 61 94 61 89 Z",87,690);
            Draw(dc,"M43 92 C43 87 54 89 54 93 Q53 97 47 96 Q43 95 43 92 Z",black);
            Draw(dc,"M39 99 Q42 104 48 100 Q52 105 57 101",null,fine);
            dc.Pop();
            dc.Pop();
            dc.PushOpacity(white);
            dc.PushTransform(new TranslateTransform(32*(1-white),-20*(1-white)+5*land));
            Draw(dc,"M41 37 C42 26 48 18 59 15 Q61 7 69 11 C80 6 102 11 108 33 C117 56 109 72 83 73 C66 78 43 71 40 57 Q36 45 41 37 Z",Brushes.White,ink);
            Ears(dc,"M50 23 C43 20 23 39 25 53 C26 64 40 66 44 53 L46 47",
                "M99 18 Q110 13 121 36 C128 52 116 66 107 55 Q103 50 103 44",48,21,565);
            Eyes(dc,"M59 41 C59 36 66 36 66 41 C66 47 59 47 59 41 Z M85 38 C85 32 92 32 92 38 C92 43 85 44 85 38 Z",40,825);
            Draw(dc,"M70 47 C68 42 79 40 80 45 Q81 49 75 50 Q71 50 70 47 Z",black);
            Draw(dc,"M67 55 Q72 58 76 53 Q81 57 85 52",null,fine);
            Draw(dc,"M88 69 C94 65 106 67 106 75 C107 85 95 89 88 84 Q80 79 88 69 Z",Brushes.White,ink);
            dc.Pop();
            dc.Pop();
            double heart=Step(735,250)+.12*Beat(910,210);
            dc.PushTransform(new ScaleTransform(heart,heart,16,29));
            Draw(dc,"M16 38 C12 32 0 28 3 19 Q7 10 15 18 C21 6 33 15 27 25 Z",pink);
            dc.Pop();
        }
    }
}
