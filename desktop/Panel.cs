using System;
using System.Linq;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Input;

partial class PuppyWindow {
    static readonly BitmapSource headerIcon=LoadHeaderIcon();
    static BitmapSource LoadHeaderIcon(){
        // Use the same artwork as the executable, including in standalone previews.
        using(var stream=typeof(PuppyWindow).Assembly.GetManifestResourceStream("Puppy.ico")){
            var icon=new IconBitmapDecoder(stream,BitmapCreateOptions.PreservePixelFormat,BitmapCacheOption.OnLoad);
            var frame=icon.Frames.OrderByDescending(f=>f.PixelWidth).First();
            frame.Freeze();
            return frame;
        }
    }
    readonly string[] titles={"全部","待处理","运行中","已结束"};
    int selectedTab;
    Border selection, syncLamp;
    TextBlock projectTitle, rangeTitle, syncTitle;
    readonly TextBlock[] labels=new TextBlock[4], counts=new TextBlock[4];
    Grid listFrame, sheet, footer;
    ScrollViewer list;
    RotateTransform refreshAngle;
    readonly Dictionary<int,Border> sections=new Dictionary<int,Border>();
    StackPanel content;
    FrameworkElement emptyState;
    readonly HashSet<string> pendingOpen = new HashSet<string>();
    static long Now {get{return (long)(DateTime.UtcNow-new DateTime(1970,1,1)).TotalSeconds;}}
    static string Age(long stamp) {
        if(stamp<=0)return "更新时间未知";
        var diff=Math.Max(0,Now-stamp);
        if(diff<60)return "刚刚";
        if(diff<3600)return diff/60+" 分钟前";
        if(diff<86400)return diff/3600+" 小时前";
        return diff/86400+" 天前";
    }
    static string Clean(string s) { return (s??"").Replace('\r',' ').Replace('\n',' ').Trim(); }
    string RowName(Row r) {
        return privacy || String.IsNullOrWhiteSpace(r.title) ? "会话 "+r.id.Substring(Math.Max(0,r.id.Length-6)):Clean(r.title);
    }
    string ProjectName(Row r){
        return privacy?"项目 "+(1+Array.FindIndex(packet.projects,p=>p.key==r.project_key)):Clean(r.project);
    }
    static string Glyph(string state) {
        switch(state){
            case "待审批": case "核实审批":return "shield";
            case "待回复":case "待确认":return "question";
            case "运行中": case "重连中": case "权限检查":return "running";
            case "本轮结束":return "done";
            case "已中断":return "stop";
            case "失败":return "error";
            default:return "info";
        }
    }
    static string Tone(string state,bool night){
        switch(Glyph(state)){
            case "shield":return night?"#FFBC52":"#BF6500";
            case "question":return night?"#C398FF":"#8245D6";
            case "running":return night?"#61B5FF":"#006DE5";
            case "done":return night?"#50D6A3":"#008261";
            case "error":return night?"#FF8882":"#C43E3B";
            default:return night?"#B6B9C4":"#707783";
        }
    }
    static string Accent(string state,bool night) {
        if(night)return Tone(state,true);
        switch(Glyph(state)){
            case "shield":return "#EE8900";
            case "running":return "#0A84FF";
            case "done":return "#06A478";
            case "question":return "#9654EC";
            default:return Tone(state,false);
        }
    }
    Border Badge(Row r,bool night){
        string color=Accent(r.status,night);
        var icon=Glyphs.Icon(Glyph(r.status),22,color,!reduced);
        var badge=Box((night?"#23":"#19")+color.Substring(1),12,icon);
        badge.Height=badge.Width=37;
        return badge;
    }
    void Build(){
        viewport.Children.Clear(); sheet=null;sheetBack=null;shortcutInput=null;
        preparedPicker=null;
        pickerValid=null;
        updateEstimate=null;
        panel=new Grid{Width=W,Height=H,VerticalAlignment=VerticalAlignment.Top,HorizontalAlignment=HorizontalAlignment.Right};
        panel.Background=new LinearGradientBrush(B(dark?"#303137":"#F8F9FC").Color,B(Surface).Color,90);
        viewport.Children.Add(panel);
        var header=new Grid{Background=Brushes.Transparent};
        Put(panel,header,0,0,W,68);
        Drag(header,false);
        AddHeaderIcon(header);
        var logo=OfflineDemo?Text("离线模拟",18,Blue,true):Text("Puppy",24,Ink,true);
        logo.FontFamily=new FontFamily("Segoe UI");logo.FontWeight=FontWeights.Bold;
        Put(header,logo,59,15,85,36);
        var folder=Across();
        folder.Margin=new Thickness(13,0,11,0);
        folder.Children.Add(Glyphs.Icon("folder",17,Sub));
        projectTitle=Text("全部项目",13,Ink,true);
        projectTitle.TextAlignment=TextAlignment.Center;
        projectTitle.Width=78;
        folder.Children.Add(projectTitle);
        rangeTitle=Text("",12,Blue,true);
        rangeTitle.Margin=new Thickness(0,0,8,0);
        folder.Children.Add(rangeTitle);
        folder.Children.Add(Glyphs.Icon("down",14,Sub));
        var pick=Box(Paper,17,Tap(folder,"选择监控项目和会话时间  Ctrl+P",ProjectSheet,17));
        pick.Effect=Soft(5,1,.09);
        pick.Height=33;
        var tools=Across();
        tools.HorizontalAlignment=HorizontalAlignment.Right;
        tools.Margin=new Thickness(0,0,63,0);
        var find=Box(Paper,17,Circular("search","搜索会话  Ctrl+F",StartSearch));
        find.Width=find.Height=33;
        find.Effect=Soft(5,1,.09);
        find.Margin=new Thickness(0,0,10,0);
        tools.Children.Add(find);
        tools.Children.Add(pick);
        header.Children.Add(tools);
        BuildSearch(header);
        var fold=Box(Paper,17,Circular("up","收起  Esc",()=>Toggle(true)));
        fold.Effect=Soft(5,1,.09);
        Put(panel,fold,W-52,18,34,33);
        var track=new Grid();
        Put(panel,Box(Track,13,track),16,68,W-32,38);
        selection=Box(Paper,10);
        selection.Effect=Soft(5,1,.13);
        selection.RenderTransform=new TranslateTransform(98.5*selectedTab,0);
        Put(track,selection,3,3,98.5,32);
        for(int i=0;i<4;i++){
            int k=i;
            var group=Across();
            group.HorizontalAlignment=HorizontalAlignment.Center;
            labels[i]=Text(titles[i],13,Ink,true);
            counts[i]=Text("0",12,Sub,true); counts[i].Margin=new Thickness(6,0,0,0);
            group.Children.Add(labels[i]); group.Children.Add(counts[i]);
            Put(track,Tap(group,titles[i],()=>Filter(k),10),3+98.5*i,3,98.5,32);
        }
        listFrame=new Grid();
        Put(panel,listFrame,16,119,W-32,H-169);
        list=new ScrollViewer{VerticalScrollBarVisibility=ScrollBarVisibility.Hidden,
            HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled, PanningMode=PanningMode.VerticalOnly};
        SmoothScroll(list);
        listFrame.Children.Add(list);
        listFrame.SizeChanged+=(s,e)=>listFrame.Clip=new RectangleGeometry(new Rect(e.NewSize),17,17);
        footer=new Grid();
        Put(panel,footer,16,H-48,W-32,44);
        syncLamp=Box("#28B780",4);
        Put(footer,syncLamp,5,18,7,7);
        syncTitle=Text("正在连接…",12,Sub);
        Put(footer,syncTitle,20,4,245,35);
        var refresh=Glyphs.Icon("refresh",16,Sub);
        refreshAngle=new RotateTransform();
        var swivel=new Grid{RenderTransformOrigin=new Point(.5,.5),RenderTransform=refreshAngle};
        swivel.Children.Add(refresh);
        Put(footer,Tap(swivel,"刷新  Ctrl+R",Refresh,16),289,6,32,32);
        Put(footer,Tap(Glyphs.Icon(privacy?"hidden":"eye",18,privacy?Blue:Sub),privacy?"显示标题  Ctrl+I":"隐藏标题  Ctrl+I",Privacy,16),327,6,32,32);
        Put(footer,Tap(Glyphs.Icon("more",19,Sub),"更多选项",Settings,16),365,6,32,32);
        var stroke=Box("#00000000",25);
        stroke.BorderBrush=B(dark?"#33FFFFFF":"#DCFFFFFF");stroke.BorderThickness=new Thickness(1);
        stroke.IsHitTestVisible=false;panel.Children.Add(stroke);
        SetupIsland();
        panel.Visibility=compact?Visibility.Collapsed:Visibility.Visible;
        panel.Opacity=compact?0:1;
        sections.Clear();
        content=new StackPanel();
        list.Content=content;
        emptyState=null;
        emptyPuppy=null;
        Render(false);
        if(loaded)WarmPicker();
    }

    void Refresh(){
        refreshAngle.BeginAnimation(RotateTransform.AngleProperty,null);
        refreshAngle.Angle=0;
        Animate(refreshAngle,RotateTransform.AngleProperty,360,490);
        Send(new {op="refresh"});
    }
    void Privacy(){
        double old=list.VerticalOffset;
        privacy=!privacy; Build(); SaveLook(); list.ScrollToVerticalOffset(old);
        if(!compact) Enter(listFrame,3,145);
    }
    void Filter(int index){
        bool changed=index!=selectedTab;
        selectedTab=index;
        Animate((TranslateTransform)selection.RenderTransform,TranslateTransform.XProperty,index*98.5,225);
        Render(changed);
        list.BeginAnimation(ScrollPosition,null);
        list.ScrollToTop();
    }
    void Send(object cmd) {
        if(mode=="--profile-island")return;
        if(backend!=null) backend.Send(cmd);
        else Simulate(cmd);
    }
    void Activate(Row r,string op="open"){
        if(!pendingOpen.Add(r.token))return;
        Later(420,()=>pendingOpen.Remove(r.token));
        CancelSideChat();
        if(op=="open" && mode=="" && r.provider=="Codex")BeginSideChat(r);
        Send(new {op=op,id=r.id,token=r.token,split=sideRequest!=null,jump_id=sideJumpId});
    }
    void Receive(Packet state){
        if(state.type=="side_chat"){
            if(mode=="" && CurrentSideChat(state) &&
               packet.rows.Any(r=>r.provider=="Codex" && r.id==state.id && r.token==state.token))OpenSideChat(state);
            return;
        }
        if(state.type=="message"){
            if(background){
                deferredMessage=state;
                UpdateTray();
                return;
            }
            Toast(state.text,Object.Equals(state.error,true));
            return;
        }
        if(state.type!="snapshot"||state.rows==null||state.alerts==null||state.projects==null) return;
        bool first=!loaded; loaded=true;
        bool newAlert=state.alerts.Any(a=>!packet.alerts.Any(x=>x.token==a.token));
        if(newAlert)pickedToken=null;
        packet=state;
        if(sideRequest!=null && !state.rows.Any(r=>r.token==sideRequest))CancelSideChat();
        if(sheet!=null && sheet==preparedPicker)updateEstimate();
        if(background){
            BackgroundUpdate(first);
            return;
        }
        Render(first);
        if(!first && newAlert && active!=null && String.IsNullOrEmpty(state.error as string))
            PlayHeaderMail(true);
        if(first)WarmPicker();
    }
    int refreshVersion;
    bool listPending;
    void Render(bool enter){
        projectTitle.Text=packet.selected==null?"全部项目":packet.selected.Length==0?"选择项目":"已选 "+packet.selected.Length+" 项";
        rangeTitle.Visibility=packet.max_days>0?Visibility.Visible:Visibility.Collapsed;
        rangeTitle.Text="近 "+packet.max_days+" 天";
        rangeTitle.ToolTip=packet.keep_active?"待处理和运行中不受时间限制":"按最后更新时间筛选";
        var error=String.IsNullOrEmpty(packet.error as string)?packet.warning:packet.error as string;
        syncLamp.Background=B(!String.IsNullOrEmpty(error)?"#EF8E26":loaded?"#29B580":Quiet);
        syncTitle.Text=!loaded?"正在连接…":!String.IsNullOrEmpty(error)?error:
            Muted?QuietLabel+"   ·   监听中":
            "监听中   ·   "+(packet.selected==null?packet.projects.Length:packet.selected.Length)+" 个项目";
        if(Muted && String.IsNullOrEmpty(error))syncLamp.Background=B(dark?"#B5A5FF":"#8666DB");
        syncTitle.ToolTip=String.IsNullOrEmpty(error)?packet.notice:error;
        results=SearchRows();
        for(int i=0;i<4;i++){
            var total=results.Count(x=>i==0 || x.group==i);
            counts[i].Text=total>999?"999+":total.ToString();
            labels[i].Foreground=B(i==selectedTab?Ink:Sub);
            counts[i].Foreground=B(i==1&&total>0?Tone("待审批",dark):i==selectedTab?Blue:Sub);
        }
        string previous=alertKey;
        RenderIsland();
        int version=++refreshVersion;
        if(compact && !reduced && (listPending || previous!=alertKey)){
            // Layout of a hidden list can block the first frame of an incoming alert.
            // Update the card immediately, defer the background list until it settles.
            listPending=true;
            Later(415,()=>{if(version==refreshVersion && listPending)RenderList(false);});
            return;
        }
        RenderList(enter);
    }
    void RenderList(bool enter){
        listPending=false;
        // Keep unchanged groups attached. Switching tabs only changes visibility.
        int index=0, visible=0;
        // Remove missing groups first so that their neighbours need not be detached.
        var groups=ListGroups().ToArray();
        foreach(int id in sections.Keys.Where(k=>!groups.Any(g=>g.Key==k)).ToArray()){
            content.Children.Remove(sections[id]);
            sections.Remove(id);
        }
        foreach(var grouped in groups){
            Border card;
            if(!sections.TryGetValue(grouped.Key,out card)){
                sections[grouped.Key]=card=Box(Paper,17,new StackPanel());
            }
            var key=grouped.Select((r,i)=>new {r.token, first=i==0, title=RowName(r), project=ProjectName(r),
                r.evidence, r.source, r.provider, age=Age(r.updated)}).ToArray();
            var old=card.Tag as object[];
            if(old==null || !old.SequenceEqual(key)){
                var group=(StackPanel)card.Child;
                var wanted=new HashSet<object>(key);
                for(int i=group.Children.Count-1;i>=0;i--){
                    var button=(FrameworkElement)group.Children[i];
                    if(!wanted.Contains(button.Tag))group.Children.RemoveAt(i);
                }
                int position=0;
                foreach(var r in grouped){
                    var button=position<group.Children.Count?(FrameworkElement)group.Children[position]:null;
                    if(button==null || !Equals(button.Tag,key[position])){
                        button=SessionRow(r,position==0);
                        button.Tag=key[position];
                        group.Children.Insert(position,button);
                    }
                    position++;
                }
                if(group.Children.Count>position)group.Children.RemoveRange(position,group.Children.Count-position);
                card.Tag=key;
            }
            if(content.Children.IndexOf(card)!=index){
                content.Children.Remove(card);
                content.Children.Insert(index,card);
            }
            index++;
            bool show=selectedTab==0||grouped.Key==selectedTab||grouped.Key==PinnedSection;
            card.Visibility=show?Visibility.Visible:Visibility.Collapsed;
            card.Margin=new Thickness(0,show && visible>0?10:0,0,0);
            if(show)visible++;
        }
        bool searching=sessionSearch.Text.Trim().Length>0;
        bool illustrate=loaded && String.IsNullOrEmpty(packet.error as string) && (searching || selectedTab==1);
        string emptyKey=loaded+"-"+selectedTab+"-"+packet.max_days+"-"+searching+"-"+illustrate;
        if(emptyState!=null && (visible>0 || !Equals(emptyState.Tag,emptyKey))){
            content.Children.Remove(emptyState);
            emptyState=null;
            emptyPuppy=null;
        }
        if(visible==0 && emptyState==null){
            var empty=new StackPanel { Margin=new Thickness(0,Math.Max(20,(H-280)/2),0,0) };
            if(illustrate){
                emptyPuppy=new Puppy(searching?Pose.Search:Pose.Friends,88);
                empty.Children.Add(emptyPuppy);
                if(!reduced && !Muted && !compact && sheet==null)emptyPuppy.Play();
            }else empty.Children.Add(Glyphs.Icon(selectedTab==1?"done":"wave",35,Quiet,!reduced&&!loaded));
            string message=selectedTab==1?"暂无待处理事项":"暂无匹配的会话";
            if(searching)message="没有匹配的会话，试试其他关键词";
            else if(packet.max_days>0)message="近 "+packet.max_days+" 天"+message;
            else if(selectedTab==0 && packet.selected==null && packet.projects.Length==0)
                message="暂无会话，可在「…」中选择会话来源";
            var title=Text(!loaded?"正在读取本机会话":message,14,Sub,true);
            title.HorizontalAlignment=HorizontalAlignment.Center;title.Margin=new Thickness(0,12,0,0);
            empty.Children.Add(title);content.Children.Add(empty);
            emptyState=empty; empty.Tag=emptyKey;
        }
        if(enter&&!compact)Enter(content,5,180,.55);
    }
    Grid SessionRow(Row r,bool first){
        var line=new Grid { Height=first?68:69 };
        if(!first)line.Children.Add(new Border{Height=1,Margin=new Thickness(64,0,15,0),
            VerticalAlignment=VerticalAlignment.Top,Background=B(Line)});
        Put(line,Badge(r,dark),14,15,37,37);
        string title=RowName(r), subtitle=r.Client+"  ·  "+ProjectName(r)+"  ·  "+Age(r.updated);
        string status=r.status=="本轮结束" && !r.OpensManager?"已完成":r.status;
        double right=status.Length>=4?108:96;
        Put(line,Text(title,14.5,Ink,true),64,10,W-32-64-right,24);
        Put(line,Text(subtitle,12.5,Sub),64,35,W-32-64-right,22);
        var label=Text(status,12.5,Tone(r.status,dark),true); label.TextAlignment=TextAlignment.Right;
        Put(line,label,W-32-right,0,right-43,68);
        string hint=privacy?title:title+"\n"+subtitle+"\n"+r.source+" · "+r.evidence;
        if(r.provider=="DSH")hint+="\n点击打开 DSH 主窗口，需手动选择会话";
        if(r.provider=="Antigravity" && !OfflineDemo)hint+="\n打开 Agent Manager 后按 Ctrl+K 搜索会话";
        if(OfflineDemo)hint+="\n点击切换模拟状态，不会打开真实客户端";
        else if(r.provider=="Claude Code")hint+=r.source=="桌面版"?"\n请求 Claude 桌面版打开会话":
            r.source=="VS Code"?"\n优先在 VS Code 中恢复会话":"\n在原项目的终端中恢复会话";
        return WithPin(line,r,hint);
    }
}
