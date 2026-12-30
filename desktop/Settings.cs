using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

partial class PuppyWindow {
    ScrollViewer optionScroll;
    StackPanel OptionPage(string title,Action back=null){
        var page=OpenSheet(title,back);
        var items=new StackPanel();
        var scroll=new ScrollViewer{Content=items,VerticalScrollBarVisibility=ScrollBarVisibility.Hidden};
        SmoothScroll(scroll);
        page.Children.Add(scroll);
        optionScroll=scroll;
        scroll.Unloaded+=(s,e)=>{if(optionScroll==scroll)optionScroll=null;};
        return items;
    }
    // Toggling an option stays on the current page, including on short displays.
    void RefreshOptions(Action show,bool rebuild=false){
        double top=optionScroll==null?0:optionScroll.VerticalOffset;
        if(rebuild){
            double offset=list.VerticalOffset;
            Build();
            list.ScrollToVerticalOffset(offset);
        }
        show();
        sheet.BeginAnimation(OpacityProperty,null);
        sheet.Opacity=1;
        sheet.RenderTransform=Transform.Identity;
        optionScroll.ScrollToVerticalOffset(top);
        SaveLook();
    }
    StackPanel OptionGroup(StackPanel page){
        var group=new StackPanel();
        var card=Box(Paper,17,group);
        if(page.Children.Count>0)card.Margin=new Thickness(0,12,0,0);
        page.Children.Add(card);
        return group;
    }
    void AddHint(StackPanel items,string value){
        var note=Text(value,12,Sub);
        note.Margin=new Thickness(12,12,12,8);
        note.TextWrapping=TextWrapping.Wrap;
        note.LineHeight=19;
        items.Children.Add(note);
    }
    Button Option(StackPanel group,string icon,string title,string detail,Action action,bool? enabled=null){
        if(group.Children.Count>0)group.Children.Add(new Border{Height=1,Margin=new Thickness(49,0,16,0),Background=B(Line)});
        var row=new Grid{Height=44};
        var tint=icon=="quit"?Tone("失败",dark):icon=="moon"?Tone("待回复",dark):Blue;
        Put(row,Glyphs.Icon(icon,19,tint),16,12,19,19);
        Put(row,Text(title,14,icon=="quit"?tint:Ink,true),49,0,166,44);
        if(enabled.HasValue){
            var handle=Box("#FFFFFF",9);
            handle.Width=handle.Height=18;
            handle.Margin=new Thickness(3);
            handle.HorizontalAlignment=enabled.Value?HorizontalAlignment.Right:HorizontalAlignment.Left;
            handle.Effect=Soft(3,1,.17);
            Put(row,Box(enabled.Value?"#0878EB":dark?"#62646D":"#CBCCD4",12,handle),342,10,42,24);
        }else if(detail!=null){
            var hint=Text(detail,13,Sub);
            hint.TextAlignment=TextAlignment.Right;
            Put(row,hint,214,0,148,44);
            Put(row,Glyphs.Icon("right",14,Quiet),370,15,14,14);
        }
        var button=Tap(row,title,action);
        AutomationProperties.SetItemStatus(button,enabled.HasValue?(enabled.Value?"已开启":"已关闭"):detail??"");
        group.Children.Add(button);
        return button;
    }
    PuppyWindow demoWindow;
    void ShowDemo(string option){
        DismissSheets();
        if(demoWindow!=null && demoWindow.mode!=option)demoWindow.Close();
        if(demoWindow!=null){
            demoWindow.Toggle(false);
            demoWindow.Activate();
            return;
        }
        demoWindow=new PuppyWindow(pythonPath,option){Owner=this};
        demoWindow.Closed+=(s,e)=>demoWindow=null;
        demoWindow.Show();
    }
    void Settings(){
        var items=OptionPage("选项");
        sheet.Tag=(Action)Settings;
        var group=OptionGroup(items);
        if(OfflineDemo){
            Option(group,"quit","退出离线模拟",null,QuitPuppy);
            AddHint(items,"点击会话可以切换等待、运行中和结束状态。模拟窗口只读写临时文件，关闭后清空。");
            return;
        }
        Option(group,"window","会话来源",packet.sources.Length==1?packet.sources[0]:
            "已启用 "+packet.sources.Length+" 个",SourceOptions).IsEnabled=loaded;
        if(mode==""){
            Option(group,"beaker","模拟 Claude Code","无需登录",()=>ShowDemo("--claude-demo"));
            Option(group,"beaker","模拟 Antigravity","无需登录",()=>ShowDemo("--antigravity-demo"));
        }
        Option(group,"tray","后台运行","隐藏到系统托盘",RunInBackground);
        Option(group,"moon","勿扰模式",QuietLabel,QuietOptions);
        Option(group,"bell","后台通知",noticeNames[(int)notices],NotificationOptions);
        group=OptionGroup(items);
        int login=LoginChoice();
        Option(group,"startup","开机自启动",login<0?"请检查快捷方式":login==0?"已关闭":loginNames[login],LoginOptions);
        Option(group,"keyboard","全局快捷键",ShortcutLabel,ShortcutOptions);
        Option(group,"window","关闭时转入后台",null,()=>{closeToTray=!closeToTray;RefreshOptions(Settings);},closeToTray);
        group=OptionGroup(items);
        Option(group,"adjust","外观与位置",opacityPercent+"%  ·  "+sizeLabels[Array.IndexOf(sizeChoices,capsulePercent)]+"胶囊",AppearanceOptions);
        Option(group,privacy?"hidden":"eye","隐藏项目和会话名",null,()=>{privacy=!privacy;RefreshOptions(Settings,true);},privacy);
        if(packet.sources.Contains("Codex"))
            Option(group,"beaker","验证审批","隔离实验",()=>{DismissSheets();Send(new{op="lab"});})
                .ToolTip="隔离实验只使用本机模拟模型。「核实审批」仍需到 Codex 核实。";
        Option(group,"quit","退出 Puppy",null,QuitPuppy);
        AddHint(items,"Puppy  "+typeof(PuppyWindow).Assembly.GetName().Version.ToString(3)+"    ·    "+packet.notice);
    }
    void SourceOptions(){
        var items=OptionPage("会话来源",Settings);
        var names=new[]{"Codex","DSH","WorkBuddy","Claude Code","Antigravity"};
        var hints=new[]{"桌面会话、审批与提问，可直接打开会话",
            "DeepSeek Harness · 点击会话唤起主窗口",
            "本机任务和状态，可直接打开会话",
            "桌面版、VS Code 和终端的本机会话，自动去重",
            "Agent Manager · 打开桌面端后按 Ctrl+K 搜索会话"};
        var draft=new HashSet<string>(packet.sources);
        var group=OptionGroup(items);
        var marks=new List<Action>();
        bool filtered=false;
        Action render=null;
        for(int i=0;i<names.Length;i++){
            string name=names[i];
            var row=new Grid{Height=68};
            if(i>0)Put(row,Box(Line,0),16,0,W-64,1);
            Put(row,Text(name,15,Ink,true),16,8,190,24);
            if(packet.sources.Contains(name)){
                int visible=packet.rows.Count(r=>r.provider==name), total=0;
                bool hidden=packet.source_counts!=null && packet.source_counts.TryGetValue(name,out total) && total>visible;
                filtered|=hidden;
                var count=Text(hidden?"显示 "+visible+" / "+total+" 条":"当前 "+visible+" 条",12,Sub);
                count.TextAlignment=TextAlignment.Right;
                Put(row,count,225,8,119,24);
            }
            Put(row,Text(hints[i],12,Sub),16,33,W-106,24);
            var ring=Box(Surface,6);
            ring.BorderBrush=B(Quiet); ring.BorderThickness=new Thickness(1);
            var check=Box("#0878EB",6,Glyphs.Icon("check",14,"#FFFFFF"));
            Put(row,ring,361,24,20,20); Put(row,check,361,24,20,20);
            var button=Tap(row,name,()=>{
                if(!draft.Add(name))draft.Remove(name);
                render();
            },12);
            marks.Add(()=>{
                bool chosen=draft.Contains(name);
                check.Visibility=chosen?Visibility.Visible:Visibility.Hidden;
                AutomationProperties.SetItemStatus(button,chosen?"已选中":"未选中");
            });
            group.Children.Add(button);
        }
        AddHint(items,filtered?"部分会话被时间筛选隐藏。按 Ctrl+P，将「会话时间」改为「不限」即可查看。":
            "可多选。只读取勾选来源的本机记录，沿用当前项目和时间筛选。");
        var label=Text("应用",14,"#FFFFFF",true);
        label.TextAlignment=TextAlignment.Center;
        var apply=Tap(label,"应用会话来源",()=>{
            Send(new { op="sources", sources=names.Where(draft.Contains).ToArray() });
            DismissSheets();
            Filter(0);
        },12);
        var action=Box("#0878EB",12,apply);
        action.Height=42;
        action.Margin=new Thickness(0,8,0,0);
        items.Children.Add(action);
        render=()=>{
            foreach(Action mark in marks)mark();
            apply.IsEnabled=draft.Count>0;
            label.Text=apply.IsEnabled?"应用":"请至少选择一个来源";
            action.Opacity=apply.IsEnabled?1:.45;
        };
        render();
        if(!String.IsNullOrEmpty(packet.warning))AddHint(items,packet.warning);
    }
    void ChoicePage(string title,string[] names,string[] hints,int current,Action<int> choose,string note){
        var items=OptionPage(title,Settings);
        var group=OptionGroup(items);
        for(int i=0;i<names.Length;i++){
            int index=i;
            bool selected=i==current;
            var row=new Grid{Height=64};
            if(i>0)Put(row,Box(Line,0),16,0,W-64,1);
            Put(row,Text(names[i],14,selected?Blue:Ink,true),16,7,290,24);
            Put(row,Text(hints[i],12,Sub),16,31,W-100,24);
            if(selected)Put(row,Glyphs.Icon("check",19,Blue),W-70,22,19,19);
            var button=Tap(row,names[i]+" · "+hints[i],()=>choose(index));
            AutomationProperties.SetItemStatus(button,selected?"已选中":"");
            group.Children.Add(button);
        }
        AddHint(items,note);
    }
    void NotificationOptions(){
        ChoicePage("后台通知",noticeNames,new[]{"只通知待审批、待回复和待确认","另含核实审批、失败、完成和中断","只更新托盘数量，不发系统通知"},
            (int)notices,index=>{notices=(NoticeMode)index;Settings();SaveLook();},
            "仅在隐藏到系统托盘时生效。通知只显示状态和数量，单击可恢复面板。Windows 的通知设置可能会阻止弹窗。");
    }
    void Segments(StackPanel group,string title,string[] labels,int selected,Action<int> choose){
        var row=new Grid{Height=54};
        Put(row,Text(title,14,Ink,true),16,0,108,54);
        var track=new Grid();
        Put(row,Box(Surface,11,track),125,9,260,36);
        int width=256/labels.Length;
        for(int i=0;i<labels.Length;i++){
            int index=i;
            bool on=selected==index;
            var label=Text(labels[i],13,on?"#FFFFFF":Ink,true);
            label.TextAlignment=TextAlignment.Center;
            var button=Tap(label,title+" "+labels[i],()=>choose(index),9);
            AutomationProperties.SetItemStatus(button,on?"已选中":"");
            Put(track,Box(on?"#0878EB":Surface,9,button),2+i*width,2,width,32);
        }
        group.Children.Add(row);
    }
    void AppearanceOptions(){
        var items=OptionPage("外观与位置",Settings);
        var group=OptionGroup(items);
        Segments(group,"浮窗不透明度",opacityChoices.Select(n=>n+"%").ToArray(),Array.IndexOf(opacityChoices,opacityPercent),i=>{
            opacityPercent=opacityChoices[i];
            Opacity=opacityPercent/100.0;
            RefreshOptions(AppearanceOptions);
        });
        Segments(group,"胶囊大小",sizeLabels,Array.IndexOf(sizeChoices,capsulePercent),i=>{
            capsulePercent=sizeChoices[i];
            island.LayoutTransform=new ScaleTransform(CapsuleScale,CapsuleScale);
            ArrangeHome(WorkArea());
            RefreshOptions(AppearanceOptions);
        });
        var sample=new Grid{Width=MiniW,Height=MiniH,LayoutTransform=new ScaleTransform(CapsuleScale,CapsuleScale)};
        for(int i=0;i<3;i++){
            Put(sample,Glyphs.Icon(new[]{"bell","wave","done"}[i],19,new[]{"#FFBC61","#6BBAFF","#57D8A8"}[i]),16+i*54,13,19,19);
            Put(sample,Text(miniCount[i].Text,miniCount[i].FontSize,"#FAFAFC",true),40+i*54,0,32,MiniH);
        }
        Put(sample,Glyphs.Icon(Muted?"moon":"down",14,"#C7C7D6"),175,16,14,14);
        var preview=Box("#16171D",HomeHeight/2,sample);
        preview.HorizontalAlignment=HorizontalAlignment.Center;
        preview.Margin=new Thickness(0,8,0,16);
        group.Children.Add(preview);
        group=OptionGroup(items);
        Action<bool> update=rebuild=>RefreshOptions(AppearanceOptions,rebuild);
        Option(group,dark?"sun":"moon","深色外观",null,()=>{dark=!dark;update(true);},dark);
        Option(group,"motion","减少动态效果",null,()=>{reduced=!reduced;update(true);},reduced);
        Option(group,"bell","提醒呼吸光",null,()=>{glow=!glow;update(false);},glow);
        group=OptionGroup(items);
        Option(group,"pin","边缘磁吸",null,()=>{snapped=!snapped;update(false);},snapped);
        Option(group,"motion","避让输入光标",null,()=>{avoid=!avoid;update(false);},avoid);
        AddHint(items,"按住 Alt 松开拖动可跳过磁吸。胶囊只避让系统可识别的输入光标。减少动态效果会暂停呼吸光。");
    }
}
