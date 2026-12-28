using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;

partial class PulseWindow {
    const double CardW=322, CardH=142;
    bool glow=true;
    Border aura, rim;
    // Keep the same interpolation on size and origin so a docked edge stays still.
    void Morph(DependencyObject obj,DependencyProperty prop,double value,int ms,bool spring){
        double start=(double)obj.GetValue(prop);
        if(!spring || reduced || ms<=0 || Math.Abs(value-start)<.4){
            Animate(obj,prop,value,ms);
            return;
        }
        var target=(IAnimatable)obj;
        target.BeginAnimation(prop,null);
        obj.SetValue(prop,value);
        var frames=new DoubleAnimationUsingKeyFrames{FillBehavior=FillBehavior.Stop};
        frames.KeyFrames.Add(new LinearDoubleKeyFrame(start,KeyTime.FromTimeSpan(TimeSpan.Zero)));
        frames.KeyFrames.Add(new SplineDoubleKeyFrame(value+(value-start)*.022,
            KeyTime.FromTimeSpan(TimeSpan.FromMilliseconds(ms*.70)),new KeySpline(.19,.75,.29,1)));
        frames.KeyFrames.Add(new SplineDoubleKeyFrame(value,KeyTime.FromTimeSpan(TimeSpan.FromMilliseconds(ms)),
            new KeySpline(.32,0,.35,1)));
        target.BeginAnimation(prop,frames);
    }
    void PulseLight(Border layer,double rest,double peak,bool pulse){
        layer.BeginAnimation(OpacityProperty,null);
        layer.Opacity=rest;
        if(!pulse || reduced || !glow)return;
        var wave=new DoubleAnimation(rest,peak,TimeSpan.FromMilliseconds(760)){
            EasingFunction=new SineEase{EasingMode=EasingMode.EaseInOut},AutoReverse=true,
            RepeatBehavior=new RepeatBehavior(2),FillBehavior=FillBehavior.Stop};
        layer.BeginAnimation(OpacityProperty,wave);
    }
    void Light(Row row,bool pulse){
        if(row==null){
            Animate(aura,OpacityProperty,0,155);
            Animate(rim,OpacityProperty,0,155);
            return;
        }
        var tint=B(Tone(row.status,true)).Color;
        var soft=Color.FromArgb(0,tint.R,tint.G,tint.B);
        var bloom=new RadialGradientBrush(tint,soft){
            Center=new Point(.09,.56),GradientOrigin=new Point(.09,.56),RadiusX=.68,RadiusY=.95};
        bloom.Freeze();
        aura.Background=bloom;
        var edge=new LinearGradientBrush(tint,soft,22);
        edge.GradientStops.Add(new GradientStop(Color.FromArgb(70,tint.R,tint.G,tint.B),.64));
        edge.Freeze();
        rim.BorderBrush=edge;
        PulseLight(aura,.11,.29,pulse);
        PulseLight(rim,.30,.88,pulse);
    }
    void Reveal(bool replacement){
        if(reduced)return;
        var slide=new TranslateTransform(replacement?14:0,replacement?0:8);
        var scale=new ScaleTransform(replacement?.99:.955,replacement?.99:.955);
        var group=new TransformGroup();
        group.Children.Add(scale);group.Children.Add(slide);
        alertSlot.RenderTransformOrigin=new Point(.5,0);
        alertSlot.RenderTransform=group;
        int delay=replacement?0:55,ms=replacement?205:255;
        Animate(slide,TranslateTransform.XProperty,0,ms,delay);
        Animate(slide,TranslateTransform.YProperty,0,ms,delay);
        Animate(scale,ScaleTransform.ScaleXProperty,1,ms,delay);
        Animate(scale,ScaleTransform.ScaleYProperty,1,ms,delay);
        alertSlot.Opacity=0;
        Animate(alertSlot,OpacityProperty,1,ms,delay);
    }
}
