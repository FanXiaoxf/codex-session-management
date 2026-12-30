using System;
using System.Linq;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Input;

partial class PuppyWindow {
    double IslandWidth {get{return active==null?HomeWidth:CardW*CapsuleScale;}}
    double IslandHeight {get{return active==null?HomeHeight:CardH*CapsuleScale;}}
    FrameworkElement miniArrow,miniMoon;
    Action sheetBack;
    Row active;
    TextBlock[] miniCount=new TextBlock[3];
    Grid alertSlot, miniRow;
    Button noticeButton,advanceButton,removeButton,quietButton;
    string alertKey="", pickedToken=null;
    int previousRunning=-1;
    FrameworkElement bars;
    void SetupIsland(){
        alertKey="";previousRunning=-1;active=null;
        island=new Grid {Opacity=compact?1:0, Visibility=compact?Visibility.Visible:Visibility.Collapsed,
            LayoutTransform=new ScaleTransform(CapsuleScale,CapsuleScale),
            Background=new LinearGradientBrush(B("#202127").Color,B("#0A0A0D").Color,95)};
        viewport.Children.Add(island);
        aura=new Border{Opacity=0,IsHitTestVisible=false};
        island.Children.Add(aura);
        miniRow=new Grid{Width=MiniW,Height=MiniH,VerticalAlignment=VerticalAlignment.Top,
                          HorizontalAlignment=HorizontalAlignment.Center,Cursor=Cursors.Hand,
                          Background=Brushes.Transparent};
        island.Children.Add(miniRow);
        WatchCapsule();
        for(int i=0;i<3;i++){
            string name=new[]{"bell","wave","done"}[i];
            string color=new[]{"#FFBC61","#6BBAFF","#57D8A8"}[i];
            var icon=Glyphs.Icon(name,19,color);
            if(i==1)bars=icon;
            Put(miniRow,icon,16+i*54,13,19,19);
            miniCount[i]=Text("0",15,"#FAFAFC",true);
            Put(miniRow,miniCount[i],40+i*54,0,32,MiniH);
        }
        miniArrow=Glyphs.Icon("down",14,"#AAABB5");
        miniMoon=Glyphs.Icon("moon",16,"#C9BBFF");
        Put(miniRow,miniArrow,175,16,14,14);
        Put(miniRow,miniMoon,174,15,16,16);
        for(int i=0;i<4;i++){
            int tab=(i+1)%4;
            var target=Box("#00FFFFFF",14);
            var button=Tap(target,"展开"+titles[tab],()=>{Toggle(false);Filter(tab);},14,false);
            button.MouseEnter+=(s,e)=>target.Background=B("#1AFFFFFF");
            button.MouseLeave+=(s,e)=>target.Background=Brushes.Transparent;
            button.ToolTipOpening+=(s,e)=>{
                var rows=packet.rows.Where(r=>tab==0 || r.group==tab).Take(3).Select(RowName);
                button.ToolTip=(Muted?QuietLabel+" · ":"")+titles[tab]+" · 单击展开，拖动移动"+
                    String.Concat(rows.Select(name=>"\n"+(name.Length>28?name.Substring(0,28)+"…":name)));
            };
            double left=i==0?0:9+54*i, right=i==3?MiniW:9+54*(i+1);
            Put(miniRow,button,left,0,right-left,MiniH);
        }
        Drag(miniRow,true);
        island.MouseRightButtonUp+=(s,e)=>{Toggle(false); Later(370,()=>{if(!compact)Settings();});};
        alertSlot=new Grid {Width=CardW,Height=CardH-MiniH,Margin=new Thickness(0,MiniH,0,0),
            HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Top};
        island.Children.Add(alertSlot);
        var line=Box("#00000000",23);
        line.IsHitTestVisible=false;line.BorderBrush=B("#29FFFFFF");line.BorderThickness=new Thickness(1);
        island.Children.Add(line);
        rim=new Border{IsHitTestVisible=false,CornerRadius=new CornerRadius(24),
            BorderThickness=new Thickness(1.25),Opacity=0};
        island.Children.Add(rim);
        var noticeArea=new Grid {Background=Brushes.Transparent};
        noticeButton=Tap(noticeArea,"打开提醒对应的会话",()=>{if(active!=null)Activate(active);},13);
        Put(footer,noticeButton,0,6,211,32);
        quietButton=Tap(new Grid(),"调整勿扰时间或恢复提醒",QuietOptions);
        Put(footer,quietButton,0,6,211,32);
        advanceButton=Tap(Glyphs.Icon("right",14,Sub),"查看下一条",NextAlert,14);
        removeButton=Tap(Glyphs.Icon("close",14,Sub),"忽略当前提醒",()=>{if(active!=null)Activate(active,"dismiss");},14);
        Put(footer,advanceButton,213,7,28,28);
        Put(footer,removeButton,246,7,28,28);
    }
    readonly HashSet<string> foldedAlerts=new HashSet<string>();
    Alert[] VisibleAlerts(){
        if(Muted)return new Alert[0];
        if(foldedAlerts.Count==0)return packet.alerts;
        return packet.alerts.Where(a=>!foldedAlerts.Contains(a.token)).ToArray();
    }
    void NextAlert(){
        var all=VisibleAlerts();
        if(active==null || all.Length<2)return;
        pickedToken=all[(Array.FindIndex(all,a=>a.token==active.token)+1)%all.Length].token;
        RenderIsland();
    }
    void RenderIsland(){
        for(int i=0;i<3;i++){
            var n=packet.rows.Count(r=>r.group==i+1);
            string v=String.IsNullOrEmpty(packet.error as string)?(n>99?"99+":n.ToString()):"–";
            if(miniCount[i].Text!=v){
                miniCount[i].Text=v; miniCount[i].FontSize=v.Length>=3?12:15;
                if(compact) Enter(miniCount[i],4,225);
            }
            if(i==1 && previousRunning!=n){
                previousRunning=n;
                miniRow.Children.Remove(bars);
                bars=Glyphs.Icon("wave",19,"#6BBAFF",n>0&&!reduced);
                Put(miniRow,bars,70,13,19,19);
            }
        }
        miniMoon.Visibility=Muted?Visibility.Visible:Visibility.Hidden;
        miniArrow.Visibility=Muted?Visibility.Hidden:Visibility.Visible;
        quietButton.Visibility=Muted && loaded && String.IsNullOrEmpty(packet.error as string)?Visibility.Visible:Visibility.Collapsed;
        if(foldedAlerts.Count!=0)foldedAlerts.IntersectWith(packet.alerts.Select(a=>a.token));
        var all=VisibleAlerts();
        int index=Math.Max(0,Array.FindIndex(all,a=>a.token==pickedToken));
        var row=all.Length==0?null:packet.rows.FirstOrDefault(r=>r.token==all[index].token && r.id==all[index].id);
        if(active!=null && (row==null || row.token!=active.token)){
            if(noticeButton.IsMouseCaptured)noticeButton.ReleaseMouseCapture();
            if(removeButton.IsMouseCaptured)removeButton.ReleaseMouseCapture();
        }
        var previous=active;
        active=row;
        noticeButton.Visibility=active==null?Visibility.Collapsed:Visibility.Visible;
        removeButton.Visibility=noticeButton.Visibility;
        advanceButton.Visibility=all.Length>1?Visibility.Visible:Visibility.Collapsed;
        syncTitle.Width=active==null?242:188;
        syncTitle.HorizontalAlignment=HorizontalAlignment.Left;
        if(row!=null){
            syncTitle.Text=row.status+"  ·  "+row.Client+"  ·  "+RowName(row);
            noticeButton.ToolTip=(OfflineDemo?"切换模拟状态":row.OpensManager?"打开 "+row.provider+" 主窗口":"打开会话")+"  ·  "+RowName(row);
            syncTitle.Foreground=B(Tone(row.status,dark));
            syncLamp.Background=B(Accent(row.status,dark));
            syncTitle.ToolTip=privacy?"查看提醒":RowName(row);
        } else {syncTitle.Foreground=B(Sub);pickedToken=null;}
        string key=(row==null?"":row.token+RowName(row)+ProjectName(row)+all.Length+"/"+index);
        if(key==alertKey){
            SyncPuppy();
            return;
        }
        alertKey=key;
        bool replacement=previous!=null && row!=null;
        bool fresh=row!=null && (previous==null || previous.token!=row.token);
        if(mode=="--verify-alert" && compact && fresh && row.status=="待回复" &&
            row.id==Environment.GetEnvironmentVariable("CODEX_THREAD_ID") && alertFrames==null){
            alertFrames=new Frames();
            alertFrames.Begin();
        }
        if(compact && !replacement)Shape(IslandWidth,IslandHeight,row==null?295:345,true);
        SyncPuppy(compact && !replacement?350:0);
        if(compact && replacement && fresh && !reduced && capsulePuppy!=null) capsulePuppy.Play();
        if(compact && (fresh || row==null))Light(row,fresh);
        if(row==null){
            alertSlot.IsHitTestVisible=false;
            Animate(alertSlot,OpacityProperty,0,115);
            Later(130,()=>{if(active==null)alertSlot.Children.Clear();});
            return;
        }
        alertSlot.Children.Clear();
        alertSlot.IsHitTestVisible=true;
        alertSlot.Opacity=1;
        alertSlot.BeginAnimation(OpacityProperty,null);
        var card=new Grid();
        Put(card,new Border{Background=B("#21FFFFFF")},18,0,CardW-36,1);
        Put(card,Badge(row,true),17,14,37,37);
        Put(card,Text(RowName(row),15,"#FFFFFF",true),66,9,215,24);
        var sub=Text(row.status+"  ·  "+row.Client+"  ·  "+ProjectName(row),12.5,Tone(row.status,true),true);
        Put(card,sub,66,33,230,21);
        Put(card,Text(OfflineDemo?"切换模拟":row.OpensManager?"打开主窗口":"打开会话",12,"#E8E8EC",true),66,58,66,24);
        Put(card,Glyphs.Icon("right",12,"#C5C5CE"),row.OpensManager && !OfflineDemo?130:119,64,12,12);
        Put(alertSlot,Tap(card,RowName(row),()=>Activate(row),18),0,0,CardW,CardH-MiniH);
        var close=Box("#16FFFFFF",13,Glyphs.Icon("close",13,"#CDCED4"));
        Put(alertSlot,Tap(close,"关闭这条提醒",()=>Activate(row,"dismiss"),14),282,10,26,26);
        if(all.Length>1){
            var next=Text((index+1)+" / "+all.Length+"    下一条",11.8,"#E6E6EC",true);
            next.TextAlignment=TextAlignment.Center;
            Put(alertSlot,Tap(Box("#17FFFFFF",14,next),"下一条提醒",NextAlert,14),199,56,106,28);
        }
        if(fresh && compact)Reveal(replacement);
    }
    void DismissSheets(){
        if(sheet==null)return;
        Grid old=sheet;
        sheet=null;
        sheetBack=null;
        shortcutInput=null;
        old.IsHitTestVisible=false;
        var shift=new TranslateTransform();
        old.RenderTransform=shift;
        Animate(shift,TranslateTransform.YProperty,16,150);
        Animate(old,OpacityProperty,0,150);
        var parent=panel;
        Later(reduced?1:160,()=>{
            if(old==sheet)return;
            if(old==preparedPicker)old.Visibility=Visibility.Hidden;
            else parent.Children.Remove(old);
        });
    }
    Grid OpenSheet(string title,Action back=null){
        if(sheet!=null)panel.Children.Remove(sheet);
        sheetBack=back;
        shortcutInput=null;
        sheet=new Grid{Background=B(Surface)};
        var content=SheetContent(sheet,title,back);
        panel.Children.Add(sheet);
        Enter(sheet,18,225);
        return content;
    }
    Grid SheetContent(Grid sheet,string title,Action onBack=null){
        var head=new Grid {Background=Brushes.Transparent};
        Drag(head,false);
        Put(sheet,head,0,0,W,64);
        var back=Box(Paper,17,Tap(Glyphs.Icon("left",17,Ink),"返回",onBack??DismissSheets,17));
        Put(head,back,17,16,34,34);
        var heading=Text(title,17,Ink,true); heading.TextAlignment=TextAlignment.Center;
        Put(head,heading,60,10,W-120,45);
        var content=new Grid();
        Put(sheet,content,16,64,W-32,H-86);
        return content;
    }
    Border toast;
    void Toast(string message,bool error){
        if(compact){Toggle(false);}
        if(toast!=null)panel.Children.Remove(toast);
        var body=Text(message,13,"#FFFFFF",true);
        body.Margin=new Thickness(16,12,16,12);body.TextWrapping=TextWrapping.Wrap;
        body.TextAlignment=TextAlignment.Center;
        var box=Box(error?"#A33140":"#20232B",16,body);
        box.VerticalAlignment=VerticalAlignment.Bottom;
        box.Margin=new Thickness(18,0,18,49);
        box.Effect=Soft(14,4,.16);toast=box;
        panel.Children.Add(box);Enter(box);
        var owner=panel;
        Later(4000,()=>{if(toast==box) {owner.Children.Remove(box);toast=null;}});
    }
}
