using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

partial class PuppyWindow {
    // Keep the artwork outside the rounded viewport. It follows the same
    // translation as the shell without resizing the window or its buttons.
    // No background: only the painted puppy can receive pointer input.
    readonly Canvas perch=new Canvas();
    Puppy capsulePuppy,emptyPuppy;
    Pose? requestedPose;
    int perchVersion,hoverVersion;
    bool peeking;
    bool previewInside;
    bool OverCapsule {get{return mode=="--preview"?previewInside:miniRow.IsMouseOver || perch.IsMouseOver;}}

    void SetupPerch(){
        perch.Margin=shell.Margin;
        perch.RenderTransform=offset;
        stage.Children.Add(perch);
        perch.MouseEnter+=(s,e)=>HoverPuppy(e,true);
        perch.MouseLeave+=(s,e)=>HoverPuppy(e,false);
        IsVisibleChanged+=(s,e)=>SyncPuppy();
        StateChanged+=(s,e)=>SyncPuppy();
    }
    void WatchCapsule(){
        ++hoverVersion;
        peeking=false;
        miniRow.MouseEnter+=(s,e)=>{if(s==miniRow)HoverPuppy(e,true);};
        miniRow.MouseLeave+=(s,e)=>{if(s==miniRow)HoverPuppy(e,false);};
    }
    void HoverPuppy(MouseEventArgs input,bool inside){
        if(mode=="--preview"){
            if(!(input is PreviewHover))return;
            previewInside=inside;
        }
        int ticket=++hoverVersion;
        if(inside){
            if(dragging || (mode!="--preview" && Mouse.LeftButton!=MouseButtonState.Released))return;
            peeking=true;
            if(capsulePuppy!=null && capsulePuppy.Scene==Pose.Peek)
                Animate(capsulePuppy,OpacityProperty,1,85);
            SyncPuppy();
            return;
        }
        if(capsulePuppy==null || capsulePuppy.Scene!=Pose.Peek){
            peeking=false;
            SyncPuppy();
            return;
        }
        // The capsule and its puppy are siblings. Allow crossing their seam
        // (and the small gaps between paws) without destroying the click target.
        Later(260,()=>{
            if(ticket!=hoverVersion || OverCapsule)return;
            if(capsulePuppy!=null && capsulePuppy.Scene==Pose.Peek)
                Animate(capsulePuppy,OpacityProperty,0,145);
            Later(reduced?1:150,()=>{
                if(ticket!=hoverVersion || OverCapsule)return;
                peeking=false;
                SyncPuppy();
            });
        });
    }
    void SyncPuppy(int settle=0){
        Pose? next=null;
        if(compact && IsLoaded && IsVisible && !background && !dragging && !displaced &&
            WindowState!=WindowState.Minimized){
            if(Muted)next=Pose.Sleep;
            else if(active!=null)next=Pose.Letter;
            else if(peeking)next=Pose.Peek;
        }
        if(next==requestedPose && (settle==0 || !next.HasValue))return;
        bool changed=next!=requestedPose;
        requestedPose=next;
        int version=++perchVersion;
        perch.Children.Clear();
        capsulePuppy=null;
        if(!next.HasValue)return;
        // Wait for the actual screen and host bounds after a snap or morph.
        // A leave, drag or newer state cancels the pending reveal.
        int delay=reduced?1:Math.Max(settle,next==Pose.Peek?90:1);
        Later(delay,()=>{
            if(version!=perchVersion || !IsLoaded || !IsVisible)return;
            var pose=next.Value;
            double size=(pose==Pose.Letter?84:pose==Pose.Sleep?68:76)*CapsuleScale;
            capsulePuppy=new Puppy(pose,size);
            capsulePuppy.EnablePetting(reduced);
            Canvas.SetLeft(capsulePuppy,(IslandWidth-size)/2);
            Canvas.SetTop(capsulePuppy,(pose==Pose.Letter?17:18)*CapsuleScale-size);
            perch.Children.Add(capsulePuppy);
            if(changed && !reduced)capsulePuppy.Play();
        });
    }
}
