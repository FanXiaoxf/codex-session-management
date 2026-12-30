using System;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Input;
using System.Threading.Tasks;
using System.Linq;
using System.Windows.Automation;
using System.Collections.Generic;
using System.Web.Script.Serialization;

partial class PuppyWindow {
    // Preview mode runs without starting the backend. Never render private sessions to disk.
    readonly List<string> operations = new List<string>();
    void Simulate(object value) {
        if(mode!="--preview")throw new InvalidOperationException();
        operations.Add(new JavaScriptSerializer().Serialize(value));
    }
    Packet Examples(){
        var projects=new[]{"Atlas API","Eval Kit","Console","Data Studio","Mobile","Docs","Gateway","Design System"}
            .Select((s,i)=>new Project{key="p"+i,label=s,hint="",count=i<3?2:0}).ToArray();
        var names=new[]{"应用数据库迁移","选择评测数据集","补齐路由单元测试","优化首屏加载","修复导出数据格式","执行回归测试"};
        var states=new[]{"待审批","待回复","运行中","运行中","本轮结束","已中断"};
        var order=new[]{0,1,0,2,1,2};
        var times=new[]{75,180,480,240,120,960};
        var rows=names.Select((s,i)=>new Row {
            id="test000"+i,token="t"+i,project_key=projects[order[i]].key,project=projects[order[i]].label,
            provider=new[]{"Codex","DSH","WorkBuddy","Claude Code","Antigravity","WorkBuddy"}[i],
            title=s,status=states[i],updated=Now-times[i],group=1+i/2,source=i==3?"桌面版":"示例",evidence="预览会话"
        }).ToArray();
        return new Packet {type="snapshot",rows=rows,projects=projects.Take(3).ToArray(),alerts=new Alert[0],
            sources=new[]{"Codex","DSH","WorkBuddy","Claude Code","Antigravity"},error="",notice="示例数据"};
    }
    static IEnumerable<T> Walk<T>(DependencyObject root) where T:DependencyObject {
        int n=VisualTreeHelper.GetChildrenCount(root);
        for(int i=0;i<n;i++){
            var child=VisualTreeHelper.GetChild(root,i);
            if(child is T) yield return (T)child;
            foreach(var item in Walk<T>(child))yield return item;
        }
    }
    void ClickControl(string prefix){
        UpdateLayout();
        var b=Walk<Button>(stage).FirstOrDefault(x=>x.IsVisible && x.IsEnabled && AutomationProperties.GetName(x).StartsWith(prefix));
        Expect(b!=null,"missing button: "+prefix);
        b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    }
    TextBox PickerInput(string name){
        return Walk<TextBox>(sheet).Single(x=>AutomationProperties.GetName(x)==name);
    }
    static void Expect(bool ok,string test) { if(!ok)throw new InvalidOperationException(test); }
    string Report {get{return Path.Combine(workspace,"build",mode.Substring(2)+".txt");}}
    void Save(string state){
        Expect(mode=="--preview" && backend==null,"preview only");
        UpdateLayout();
        if(state=="light" || state=="dark")
            Expect(Walk<Image>(browseHeader).Any(i=>i.Source==headerIcon && i.IsVisible && i.ActualWidth>0),"header app icon");
        var crop=new Rect(shell.TranslatePoint(new Point(),stage),shell.RenderSize);
        if(capsulePuppy!=null)crop.Union(new Rect(capsulePuppy.TranslatePoint(new Point(),stage),capsulePuppy.RenderSize));
        crop.Inflate(Pad,Pad);
        double w=crop.Width,h=crop.Height;
        var visual=new DrawingVisual();
        using(var context=visual.RenderOpen()){
            context.DrawRectangle(new VisualBrush(stage){ViewboxUnits=BrushMappingMode.Absolute,
                Viewbox=crop,Stretch=Stretch.Fill},
                null,new Rect(0,0,w,h));
        }
        var bmp=new RenderTargetBitmap((int)(w*2),(int)(h*2),192,192,PixelFormats.Pbgra32);
        bmp.Render(visual);
        var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
        using(var f=File.Create(Path.Combine(workspace,"design","pulse-05-"+state+".png")))enc.Save(f);
    }
    void CheckNotifications(){
        var sample=Examples();
        sample.alerts=sample.rows.Take(1).Select(r=>new Alert{id=r.id,token=r.token}).ToArray();
        Expect(NewNotification(sample,true)==null,"existing alerts");
        sample.alerts=sample.rows.Select(r=>new Alert{id=r.id,token=r.token}).ToArray();
        Expect(NewNotification(sample,false)=="1 条待回复","focus, no names");
        Expect(NewNotification(sample,false)==null,"no duplicate");
        knownAlerts.Clear();
        sample.rows[2].status="待确认";
        sample.alerts=new[]{sample.alerts[2]};
        Expect(NewNotification(sample,false)=="1 条待确认","WorkBuddy pending notification");
        knownAlerts.Clear();
        notices=NoticeMode.Standard;
        sample.alerts=sample.rows.Skip(4).Select(r=>new Alert{id=r.id,token=r.token}).ToArray();
        Expect(NewNotification(sample,false)=="1 条本轮结束 · 1 条已中断","Antigravity outcome unknown");
        knownAlerts.Clear();
        sample.rows[4].provider="DSH";
        Expect(NewNotification(sample,false)=="1 条本轮结束 · 1 条已中断","DSH outcome unknown");
        knownAlerts.Clear();
        sample.rows[4].provider="Codex";
        Expect(NewNotification(sample,false)=="1 条已完成 · 1 条已中断","standard grouping");
        knownAlerts.Clear();
        notices=NoticeMode.Silent;
        Expect(NewNotification(sample,false)==null,"silent");
        notices=NoticeMode.Focus;
        knownAlerts.Clear();
    }
    async Task CheckClaudeClients(Packet original){
        var sample=Examples();
        sample.sources=new[]{"Claude Code"};
        sample.rows=sample.rows.Skip(1).ToArray();
        var clients=new[]{"桌面版","桌面版","VS Code","终端","桌面版"};
        var titles=new[]{"确认配色方案","整理目录结构","检查页面布局","运行构建检查","补齐单元测试"};
        for(int i=0;i<sample.rows.Length;i++){
            var row=sample.rows[i];
            row.provider="Claude Code";row.source=clients[i];row.title=titles[i];
        }
        sample.rows[4].status="本轮结束";
        Receive(sample);await Task.Delay(450);
        Save("claude");
        StartSearch();sessionSearch.Text="桌面版";
        Expect(results.Length==3 && results.All(r=>r.source=="桌面版"),"Claude Desktop filter");
        sessionSearch.Text="vscode";
        Expect(results.Length==1 && results[0].source=="VS Code","Claude VS Code filter");
        sessionSearch.Text="终端";
        Expect(results.Length==1 && results[0].source=="终端","Claude terminal filter");
        EndSearch();Receive(original);await Task.Delay(400);
    }
    void CheckSessionTools(Packet demo){
        const string uuid="11111111-2222-3333-4444-555555555555";
        Expect(ValidPin(uuid) && ValidPin("workbuddy:"+uuid) && ValidPin("dsh:session-"+uuid) &&
            ValidPin("dsh:"+uuid) && ValidPin("claudecode:"+uuid) && ValidPin("claudecode:local_"+uuid) &&
            ValidPin("antigravity:"+uuid) && !ValidPin("unknown:"+uuid) && !ValidPin("workbuddy:test"),"source pins");
        ClickControl("置顶会话 · 修复导出数据格式");
        Expect(content.Children[0]==sections[PinnedSection] && counts[0].Text=="6","pin above groups");
        ClickControl("搜索会话");
        sessionSearch.Text="eval";
        UpdateLayout();
        Expect(results.Length==2 && counts[1].Text=="1" && miniCount[0].Text=="2","project search");
        Save("search");
        sessionSearch.Text="workbuddy";
        Expect(results.Length==2 && results.All(r=>r.provider=="WorkBuddy"),"source search");
        sessionSearch.Text="antigravity";
        Expect(results.Length==1 && results[0].OpensManager,"Agent Manager search");
        sessionSearch.Text="claudecode";
        Expect(results.Length==1 && results[0].provider=="Claude Code","Claude Code search");
        sessionSearch.Text="桌面版";
        Expect(results.Length==1 && results[0].Client=="Claude 桌面版","Claude Desktop search");
        sessionSearch.Text="导出";
        Receive(demo);
        Expect(results.Length==1 && results[0].id=="test0004","search after refresh");
        Filter(1);
        Expect(emptyState!=null && !sections.ContainsKey(PinnedSection),"pin respects tabs");
        Filter(0);
        ClickControl("退出搜索");
        Expect(results.Length==6 && pins.Count==1,"clear search");
        ClickControl("取消置顶 · 修复导出数据格式");
        Expect(pins.Count==0 && !sections.ContainsKey(PinnedSection),"unpin");
        Privacy();
        StartSearch();
        sessionSearch.Text="workbuddy";
        Expect(results.Length==0,"source privacy");
        sessionSearch.Text="Atlas";
        Expect(results.Length==0,"search privacy");
        EndSearch();Privacy();
        CheckNotifications();
    }
    async Task CheckOptions(Packet demo){
        ClickControl("开机自启动");await Task.Delay(270);
        Save("login");ClickControl("返回");
        ClickControl("全局快捷键");await Task.Delay(270);
        Save("shortcut");
        Expect(!ValidShortcut(0) && !ValidShortcut(91) && ValidShortcut('7'),"shortcut range");
        var key=new KeyEventArgs(Keyboard.PrimaryDevice,PresentationSource.FromVisual(this),Environment.TickCount,Key.K){
            RoutedEvent=Keyboard.PreviewKeyDownEvent};
        shortcutInput.RaiseEvent(key);
        ClickControl("应用快捷键");
        Expect(ShortcutLabel=="Ctrl + Alt + K","set shortcut");
        ClickControl("全局快捷键");ClickControl("关闭快捷键");
        Expect(shortcutId==0 && shortcut==0,"clear shortcut");
        ClickControl("勿扰模式");await Task.Delay(270);
        Save("quiet");
        ClickControl("30 分钟");
        Expect(Muted && quietTimer.IsEnabled && quietUntil-Now<=1800 && quietUntil-Now>1797,"quiet schedule");
        demo.alerts=new[]{new Alert{id=demo.rows[0].id,token=demo.rows[0].token}};
        Receive(demo);
        Expect(active==null && miniMoon.Visibility==Visibility.Visible && miniCount[0].Text=="2" &&
            NewNotification(demo,false)==null && syncTitle.Text.Contains("勿扰"),"quiet with live counts");
        quietUntil=Now+1;ScheduleQuietEnd();
        await Task.Delay(1260);
        Expect(!Muted && !quietTimer.IsEnabled && active!=null && NewNotification(demo,false)==null,"quiet expiry without replay");
        knownAlerts.Clear();
        ClickControl("勿扰模式");ClickControl("直到手动关闭");
        Expect(Muted && !quietTimer.IsEnabled && active==null,"manual quiet");
        DismissSheets();await Task.Delay(200);
        ClickControl("调整勿扰时间");ClickControl("关闭勿扰");
        demo.alerts=new Alert[0];Receive(demo);
        ClickControl("外观与位置");
        ClickControl("浮窗不透明度 80%");
        ClickControl("胶囊大小 大");await Task.Delay(270);
        Expect(Opacity==.8 && HomeWidth>MiniW,"appearance");
        Save("appearance");
        ClickControl("浮窗不透明度 100%");
        DismissSheets();
        reduced=true;
        foreach(int percent in sizeChoices){
            capsulePercent=percent;
            island.LayoutTransform=new ScaleTransform(CapsuleScale,CapsuleScale);
            var area=WorkArea();
            var frame=Place(area,W,H);
            Expect(frame.Contains(Place(area,HomeWidth,HomeHeight)) &&
                frame.Contains(Place(area,CardW*CapsuleScale,CardH*CapsuleScale)),"scaled dock bounds");
            Toggle(true);UpdateLayout();
            Expect(Math.Abs(shell.ActualWidth-HomeWidth)<1,"scaled capsule");
            var item=Walk<Button>(miniRow).Last();
            var hit=InputHitTest(item.TranslatePoint(new Point(14,20),this)) as DependencyObject;
            Expect(hit!=null && (hit==item || item.IsAncestorOf(hit)),"scaled button");
            demo.alerts=new[]{new Alert{id=demo.rows[0].id,token=demo.rows[0].token}};
            Receive(demo);UpdateLayout();
            Expect(Math.Abs(shell.ActualHeight-CardH*CapsuleScale)<1,"scaled alert");
            // The perch is attached by a background-priority DispatcherTimer.
            // Wait for it to run even on a busy desktop before checking its state.
            for(int wait=0;wait<40 && capsulePuppy==null;wait++)await Task.Delay(25);
            UpdateLayout();
            Expect(capsulePuppy!=null && capsulePuppy.Scene==Pose.Letter && !capsulePuppy.HasAnimatedProperties,
                "static letter at "+percent+"%: requested="+requestedPose+", loaded="+(capsulePuppy!=null));
            var dogBounds=new Rect(capsulePuppy.TranslatePoint(new Point(),stage),capsulePuppy.RenderSize);
            var cardBounds=new Rect(shell.TranslatePoint(new Point(),stage),shell.RenderSize);
            Expect(new Rect(stage.RenderSize).Contains(dogBounds) && dogBounds.Top<cardBounds.Top &&
                dogBounds.Bottom>cardBounds.Top && dogBounds.Bottom<cardBounds.Top+21*CapsuleScale &&
                Math.Abs(dogBounds.Left+dogBounds.Width/2-cardBounds.Left-cardBounds.Width/2)<1.5 &&
                SurfaceBounds().Top-WorkArea().Top+Canvas.GetTop(capsulePuppy)>=0,
                "top-docked puppy sits on the card at "+percent);
            TouchSpot(Spot.Envelope,64,83);
            Expect(!capsulePuppy.HasAnimatedProperties,"static reaction with reduced motion");
            if(percent==120)Save("large-alert");
            demo.alerts=new Alert[0];Receive(demo);
            Toggle(false);
        }
        reduced=false;
        Settings();ClickControl("外观与位置");ClickControl("胶囊大小 标准");
    }
    async void Demo(){
        try {
            reduced=false;
            var demo=Examples();Receive(demo);
            await Task.Delay(470);
            Save("light");
            await CheckClaudeClients(demo);
            await CheckHeaderMail(demo);
            await CheckPuppies(demo);
            var previous=sections[3].Child;
            ClickControl("待处理");await Task.Delay(270);
            Expect(selectedTab==1 && list.ExtentHeight<=list.ViewportHeight+1,"filter");
            ClickControl("全部");await Task.Delay(270);
            Expect(previous==sections[3].Child && sections[3].IsVisible,"tab reuse");
            CheckSessionTools(demo);
            demo.projects[0].ages=new[]{new AgeCount{days=1,total=1},new AgeCount{days=8,total=1,active=1}};
            demo.projects[1].ages=new[]{new AgeCount{days=1,total=1},new AgeCount{days=8,total=1}};
            ClickControl("选择监控项目");await Task.Delay(320);
            ClickControl("最近 7 天");
            Expect(Walk<TextBlock>(sheet).Any(t=>t.Text.Contains("预计显示 4 / 6")),"age preview");
            ClickControl("始终显示待处理");
            Expect(Walk<TextBlock>(sheet).Any(t=>t.Text.Contains("预计显示 5 / 6")),"protected preview");
            Save("projects");
            PickerInput("搜索项目").Text="Atlas"; UpdateLayout();
            ClickControl("选中当前列表"); ClickControl("放弃更改");
            ProjectSheet(); await Task.Delay(260);
            Expect(PickerInput("搜索项目").Text=="" && Walk<TextBlock>(sheet).Any(t=>t.Text=="Eval Kit") &&
                Walk<Button>(sheet).Any(b=>AutomationProperties.GetName(b)=="不限会话时间" &&
                    AutomationProperties.GetItemStatus(b)=="已选中") && operations.Count==0,"discard filter draft");
            ClickControl("最近 7 天");
            ClickControl("始终显示待处理");
            PickerInput("搜索项目").Text="Atlas"; UpdateLayout();
            ClickControl("选中当前列表");ClickControl("应用监控范围");
            Expect(operations.Last().Contains("p0") && !operations.Last().Contains("p1") &&
                operations.Last().Contains("\"max_days\":7") &&
                operations.Last().Contains("\"keep_active\":true"),"project and day filters");
            demo.max_days=7; Receive(demo);
            Expect(rangeTitle.Text=="近 7 天" && rangeTitle.IsVisible,"active filter");
            ProjectSheet(); await Task.Delay(260);
            var custom=PickerInput("自定义天数");
            var apply=Walk<Button>(sheet).Single(b=>AutomationProperties.GetName(b)=="应用监控范围");
            foreach(string bad in new[]{"0","-1","1.5","10000","abc"}){
                custom.Text=bad;
                Expect(!apply.IsEnabled,"invalid day filter");
            }
            custom.Text="14";
            ClickControl("应用监控范围");
            Expect(operations.Last().Contains("\"max_days\":14"),"custom day filter");
            demo.max_days=14; Receive(demo);
            ProjectSheet(); await Task.Delay(260);
            Expect(PickerInput("自定义天数").Text=="14","restore custom days");
            ClickControl("不限会话时间"); ClickControl("应用监控范围");
            Expect(operations.Last().Contains("\"max_days\":0"),"clear day filter");
            demo.max_days=0; Receive(demo);
            await Task.Delay(210);
            ClickControl("更多选项");await Task.Delay(270);
            Save("settings");
            Expect(Walk<Button>(sheet).Any(b=>AutomationProperties.GetName(b)=="退出 Puppy") &&
                   Walk<Button>(sheet).Any(b=>AutomationProperties.GetName(b)=="验证审批"),"Puppy and Codex options");
            demo.source_counts=new Dictionary<string,int>{{"Claude Code",5}};
            ClickControl("会话来源");await Task.Delay(270);
            Expect(Walk<TextBlock>(sheet).Any(t=>t.Text=="显示 1 / 5 条"),"time-filtered source count");
            Save("sources");
            demo.source_counts=null;
            ClickControl("Codex");ClickControl("WorkBuddy");ClickControl("DSH");ClickControl("Claude Code");ClickControl("Antigravity");
            Expect(!Walk<Button>(sheet).Single(b=>AutomationProperties.GetName(b)=="应用会话来源").IsEnabled,
                "empty source selection");
            ClickControl("DSH");ClickControl("WorkBuddy");ClickControl("Claude Code");ClickControl("Antigravity");ClickControl("应用会话来源");
            Expect(operations.Last().Contains("\"sources\":[\"DSH\",\"WorkBuddy\",\"Claude Code\",\"Antigravity\"]"),"source selection");
            await Task.Delay(210);
            demo.sources=new[]{"DSH","WorkBuddy"};
            Receive(demo);
            ClickControl("更多选项");await Task.Delay(270);
            Expect(!Walk<Button>(sheet).Any(b=>AutomationProperties.GetName(b)=="验证审批"),"Codex disabled");
            demo.sources=new[]{"Codex","DSH","WorkBuddy"};
            Receive(demo);
            ClickControl("后台通知");await Task.Delay(270);
            Save("notifications");
            ClickControl("标准 ·");
            Expect(notices==NoticeMode.Standard,"notification choice");
            ClickControl("后台通知");ClickControl("专注 ·");
            await CheckOptions(demo);
            ClickControl("深色外观");await Task.Delay(320);
            Save("appearance-dark");
            ClickControl("返回");ClickControl("返回");await Task.Delay(250);
            Save("dark");
            ClickControl("隐藏标题");await Task.Delay(240);
            Expect(!Walk<TextBlock>(list).Any(t=>t.Text.Contains("Atlas")||t.Text.Contains("迁移")),"privacy");
            ClickControl("显示标题");await Task.Delay(220);
            dark=false;Build();await Task.Delay(180);
            ClickControl("收起");
            await Task.Delay(120);
            double partial=shell.ActualWidth;
            await Task.Delay(390);
            Expect(compact && Math.Abs(shell.ActualWidth-MiniW)<1,"collapse");
            Save("mini");
            demo.alerts=demo.rows.Take(2).Select(x=>new Alert{id=x.id,token=x.token}).ToArray();
            double widest=0;
            EventHandler sample=(s,e)=>widest=Math.Max(widest,shell.ActualWidth);
            CompositionTarget.Rendering+=sample;
            Receive(demo);await Task.Delay(420);
            CompositionTarget.Rendering-=sample;
            Expect(widest>CardW && Math.Abs(shell.ActualWidth-CardW)<1,"island settling");
            Expect(aura.Opacity>.12 && rim.Opacity>.32,"breathing");
            Save("alert");
            await Task.Delay(2770);
            Expect(Math.Abs(aura.Opacity-.11)<.01 && Math.Abs(rim.Opacity-.30)<.01,"quiet after two breaths");
            ClickControl("应用数据库迁移");Expect(operations.Last().Contains("test0000"),"open");
            ClickControl("下一条提醒");await Task.Delay(275);
            Expect(active.id=="test0001","alert selection");
            ClickControl("关闭这条提醒");Expect(operations.Last().Contains("dismiss"),"dismiss");
            demo.alerts=new Alert[0];Receive(demo);await Task.Delay(370);
            Toggle(false);await Task.Delay(465);
            Expect(!compact && Math.Abs(shell.ActualWidth-W)<1,"expand");
            reduced=true;Toggle(true);await Task.Delay(80);
            Expect(Math.Abs(shell.ActualWidth-MiniW)<1,"reduced motion");
            demo.alerts=new[]{new Alert{id=demo.rows[1].id,token=demo.rows[1].token}};
            Receive(demo); UpdateLayout();
            Expect(Math.Abs(shell.ActualHeight-CardH)<1 && !aura.HasAnimatedProperties &&
                !rim.HasAnimatedProperties && alertSlot.Opacity==1,"static alert");
            demo.alerts=new Alert[0];Receive(demo);UpdateLayout();
            Expect(!alertSlot.IsHitTestVisible && Math.Abs(shell.ActualWidth-MiniW)<1,"stale hit");
            foreach(int tab in new[]{1,2,3,0}){
                UpdateLayout();
                var item=Walk<Button>(miniRow).Single(b=>AutomationProperties.GetName(b)=="展开"+titles[tab]);
                var hit=InputHitTest(item.TranslatePoint(new Point(14,20),this)) as DependencyObject;
                Expect(hit!=null && (hit==item || item.IsAncestorOf(hit)),"capsule hit test "+tab);
                ClickControl("展开"+titles[tab]);
                Expect(!compact && selectedTab==tab,"capsule status filter");
                Toggle(true);
            }
            Toggle(false);
            await CheckSideChatFold();
            reduced=false;
            await RecordMotion();
            File.WriteAllText(Report,"PASS preview, header mail motion, puppy scenes, search, pins, capsule controls, project and day filters, notifications, quiet timer, shortcut settings, scaling, theme, privacy, alert, completed side chat auto-fold, reduce motion. Mid width="+partial);
            Application.Current.Shutdown(0);
        } catch(Exception e){File.WriteAllText(Report,e.ToString());Application.Current.Shutdown(1);}
    }
    // Simulate the selection result without invoking Codex or its accessibility tree.
    async Task CheckSideChatFold(){
        var sample=Examples();
        var done=sample.rows[4];
        done.provider="Codex";
        done.title="侧边聊天 · 预览";
        sample.alerts=new[]{new Alert{id=done.id,token=done.token}};
        Receive(sample);
        var request=new Packet{id=done.id,token=done.token};
        int sent=operations.Count;
        Toggle(true);
        BeginSideChat(done);
        var stale=new Packet{id=done.id,token=done.token,jump_id=sideJumpId};
        CancelSideChat();
        BeginSideChat(done);request.jump_id=sideJumpId;
        FinishSideChat(stale,true);
        Expect(!CurrentSideChat(stale) && CurrentSideChat(request) && operations.Count==sent,
            "older click cannot complete a repeated jump");
        SideChatLaunched(request);
        UpdateLayout();
        Expect(compact && active==null && !alertSlot.IsHitTestVisible &&
            Math.Abs(shell.ActualHeight-HomeHeight)<1,"card folds before selection confirmation");
        FinishSideChat(request,false);
        Receive(sample);
        Expect(compact && active==null && toast==null && operations.Count==sent,"timeout never reopens card");
        Toggle(false);
        Expect(active==done && noticeButton.IsVisible,"unconfirmed reminder restored on expand");
        BeginSideChat(done);request.jump_id=sideJumpId;
        CancelSideChat();
        SideChatLaunched(request);
        FinishSideChat(request,true);
        Expect(!compact && operations.Count==sent,"cancelled side jump");
        BeginSideChat(sample.rows[0]);
        var pending=new Packet{id=sample.rows[0].id,token=sample.rows[0].token,jump_id=sideJumpId};
        SideChatLaunched(pending);
        FinishSideChat(pending,true);
        Expect(!compact,"pending side chat stays open");
        BeginSideChat(done);request.jump_id=sideJumpId;
        Toggle(true);Toggle(false);
        SideChatLaunched(request);
        FinishSideChat(request,true);
        Expect(!compact,"keep manually reopened panel");
        reduced=false;
        BeginSideChat(done);request.jump_id=sideJumpId;
        SideChatLaunched(request);
        FinishSideChat(request,true);
        Expect(operations.Last().Contains("\"side_opened\"") && operations.Last().Contains(done.token),"side acknowledgement");
        sample.alerts=new Alert[0];
        Receive(sample);
        await Task.Delay(480);
        UpdateLayout();
        Expect(compact && island.IsVisible && !panel.IsVisible && Math.Abs(shell.ActualWidth-HomeWidth)<1 &&
            Math.Abs(shell.ActualHeight-HomeHeight)<1,
            "completed side chat folds to capsule");
        reduced=true;
        var next=sample.rows[0];
        var queued=new Alert{id=next.id,token=next.token};
        sample.alerts=new[]{new Alert{id=done.id,token=done.token},queued};
        Receive(sample);
        BeginSideChat(done);request.jump_id=sideJumpId;
        SideChatLaunched(request);
        FinishSideChat(request,true);
        sample.alerts=new[]{queued};
        Receive(sample);
        Expect(compact && active==null && packet.alerts.Length==1,"backlog stays queued off the capsule");
        var fresh=sample.rows[1];
        sample.alerts=new[]{queued,new Alert{id=fresh.id,token=fresh.token}};
        Receive(sample);
        Expect(active==fresh && advanceButton.Visibility!=Visibility.Visible,"fresh alerts bypass folded backlog");
        Toggle(false);
        Expect(active==next && advanceButton.Visibility==Visibility.Visible,"expanded panel restores backlog");
    }
    async void CheckLive(){
        try {
            for(int i=0;i<60&&!loaded;i++)await Task.Delay(150);
            Expect(loaded && String.IsNullOrEmpty(packet.error as string),"snapshot unavailable");
            await CheckSideChats();
            int count=packet.rows.Length;
            Refresh();
            await Task.Delay(440);
            if(list.ScrollableHeight>0){
                var wheel=new MouseWheelEventArgs(Mouse.PrimaryDevice,Environment.TickCount,-120);
                wheel.RoutedEvent=Mouse.PreviewMouseWheelEvent;
                list.RaiseEvent(wheel);
                await Task.Delay(350);
                Expect(reduced || list.VerticalOffset>0,"scroll");
                Filter(0);
            }
            ProjectSheet();await Task.Delay(350);
            Expect(PickerInput("搜索项目").IsVisible && PickerInput("自定义天数").IsVisible,"picker");
            Expect(rangeTitle.IsVisible==(packet.max_days>0),"day filter indicator");
            DismissSheets();await Task.Delay(200);
            Toggle(true);await Task.Delay(450);
            Expect(island.IsVisible && !panel.IsVisible,"pill");
            Toggle(false);await Task.Delay(470);
            Expect(panel.IsVisible && !island.IsVisible,"panel");
            await CheckTray();
            File.WriteAllText(Report,"PASS live, privacy, side chat selection, refresh, picker, collapse, expand, tray and restore. Sessions="+count+
                " projects="+packet.projects.Length+" animations="+(!reduced));
            Application.Current.Shutdown(0);
        } catch(Exception e){File.WriteAllText(Report,e.GetType().Name+" check failed");Application.Current.Shutdown(1);}
    }
    // Exercise the accessibility adapter only on synthetic controls in this
    // check window. No protocol launch or access to another window.
    async Task CheckSideChats(){
        var request=new Packet{parent_title="Fixture main",side_title="Fixture side"};
        var plan=new SideChatPanel.Plan(request);
        var box=new StackPanel{Width=340,Background=Brushes.White};
        var header=Across();
        var title=new TextBlock{Text=request.parent_title,Width=196};
        var summary=new System.Windows.Controls.Primitives.ToggleButton{Content="摘要",Width=80};
        header.Children.Add(title);header.Children.Add(summary);box.Children.Add(header);
        var decoy=new Button{Content="Side chats 8"};
        box.Children.Add(decoy);
        var heading=new Button{Content="侧边聊天 7"};
        var more=new Button{Content="再显示 1 个"};
        var child=new Button{Content=request.side_title};
        var group=new StackPanel();
        group.Children.Add(heading);
        var section=new GroupBox{Content=group,HorizontalContentAlignment=HorizontalAlignment.Stretch};
        var outside=new Button{Content=request.side_title};
        bool clickedOutside=false;
        decoy.Click+=(s,e)=>clickedOutside=true;
        outside.Click+=(s,e)=>clickedOutside=true;
        var tabs=new TabControl{Height=52};
        AutomationProperties.SetName(tabs,"聊天选项卡");
        tabs.Items.Add(new TabItem{Header="Other"});
        tabs.Items.Add(new TabItem{Header=request.side_title});
        summary.Checked+=(s,e)=>{box.Children.Remove(decoy);box.Children.Add(section);box.Children.Add(outside);};
        heading.Click+=(s,e)=>{heading.Content="侧边聊天";group.Children.Add(more);};
        more.Click+=(s,e)=>{group.Children.Remove(more);group.Children.Add(child);};
        child.Click+=(s,e)=>box.Children.Add(tabs);
        stage.Children.Add(box);
        var own=new System.Windows.Interop.WindowInteropHelper(this).Handle;
        try {
            for(int pass=0;pass<14 && !plan.Done;pass++){
                UpdateLayout();
                await Task.Run(()=>{
                    var view=SideChatPanel.Read(own,request);
                    if(view.Any(x=>x.Name=="Side chats 8")){
                        var toggle=view.Single(x=>x.Name=="摘要" && x.Type==ControlType.Button);
                        var probe=new SideChatPanel.Plan(request);
                        Expect(toggle.Active==false && probe.Next(view)==toggle && probe.Next(view)==null,
                            "open summary first, wait for a new view");
                        toggle.Active=true;
                        Expect(probe.Next(view)==null && new SideChatPanel.Plan(request).Next(view)==null,
                            "ordinary numbered button is not a section");
                        toggle.Active=false;
                    }
                    var choices=view.Where(x=>x.Name==request.side_title && x.Type==ControlType.Button).ToList();
                    if(view.Any(x=>x.Name=="再显示 1 个")){
                        Expect(choices.Count==1 && choices[0].Section==null,"unrelated button after side list");
                        var probe=new SideChatPanel.Plan(request);
                        var action=probe.Next(view);
                        Expect(action!=null && action.Name=="再显示 1 个","only use list controls");
                    }
                    if(choices.Any(x=>x.Section!=null) &&
                       !view.Any(x=>x.Name==request.side_title && x.Type==ControlType.TabItem)){
                        var row=choices.Single(x=>x.Section!=null);
                        var duplicate=new SideChatPanel.Plan(request);
                        var doubled=view.Concat(new[]{row}).ToList();
                        Expect(duplicate.Next(doubled)==null && duplicate.Failed,"ambiguous chat");
                        var stale=new SideChatPanel.Plan(new Packet{parent_title="Other main",side_title=request.side_title});
                        Expect(stale.Next(view)==null,"wrong parent");
                    }
                    var next=plan.Next(view);
                    if(next!=null)Expect(SideChatPanel.Invoke(next),"side chat action");
                });
                await Task.Delay(75);
            }
            Expect(plan.Done && tabs.SelectedIndex==1 && !clickedOutside,"side chat selection");
            await Task.Run(()=>{
                var view=SideChatPanel.Read(own,request);
                var stale=new SideChatPanel.Plan(request);
                Expect(stale.Next(view)==null && !stale.Done,"same titles alone do not confirm selection");
                var restored=new SideChatPanel.Plan(new Packet{parent_title=request.parent_title,
                    side_title=request.side_title,side_visible=true});
                Expect(restored.Next(view)==null && !restored.Done,"wait for stable restored tab");
                var next=SideChatPanel.Read(own,request);
                Expect(stale.Next(next)==null && !stale.Done,"unverified selected tab remains pending");
                Expect(restored.Next(next)==null && restored.Done,"confirmed already selected tab");
            });
        } finally {stage.Children.Remove(box);}
    }
    async Task CheckTray(){
        ClickControl("更多选项");
        await Task.Delay(255);
        Expect(!closeToTray,"default close");
        ClickControl("后台运行");
        await Task.Delay(250);
        Expect(background && !IsVisible && tray.Visible && tray.Icon!=null,"hidden to tray");
        tray.ContextMenu.MenuItems[2].MenuItems[2].PerformClick();
        Expect(Muted && quietUntil-Now>3597 && tray.Text.Contains("勿扰"),"tray quiet");
        tray.ContextMenu.MenuItems[2].MenuItems[0].PerformClick();
        Expect(!Muted && !tray.Text.Contains("勿扰"),"tray resume");
        var before=packet;
        Send(new {op="refresh"});
        for(int i=0;i<40 && packet==before;i++)await Task.Delay(100);
        Expect(packet!=before && !IsVisible && tray.Text.Contains("待处理"),"listen while hidden");
        tray.ContextMenu.MenuItems[0].PerformClick();
        await Task.Delay(300);
        Expect(IsVisible && !tray.Visible && !compact && sheet==null,"restore panel");
        ClickControl("更多选项");
        await Task.Delay(255);
        ClickControl("关闭时转入后台");
        Expect(closeToTray,"opt in");
        Close();
        await Task.Delay(255);
        Expect(background && !IsVisible && tray.Visible,"close to tray");
        tray.ContextMenu.MenuItems[1].PerformClick();
        await Task.Delay(450);
        Expect(IsVisible && !tray.Visible && island.IsVisible && compact,"restore capsule");
        closeToTray=false;
    }
}
