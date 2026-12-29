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
            provider=new[]{"Codex","DSH","WorkBuddy"}[i%3],
            title=s,status=states[i],updated=Now-times[i],group=1+i/2,source="示例",evidence="预览会话"
        }).ToArray();
        return new Packet {type="snapshot",rows=rows,projects=projects.Take(3).ToArray(),alerts=new Alert[0],
            sources=new[]{"Codex","DSH","WorkBuddy"},error="",notice="示例数据"};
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
        notices=NoticeMode.Standard;
        sample.alerts=sample.alerts.Skip(4).ToArray();
        Expect(NewNotification(sample,false)=="1 条已完成 · 1 条已中断","standard grouping");
        knownAlerts.Clear();
        notices=NoticeMode.Silent;
        Expect(NewNotification(sample,false)==null,"silent");
        notices=NoticeMode.Focus;
        knownAlerts.Clear();
    }
    void CheckSessionTools(Packet demo){
        const string uuid="11111111-2222-3333-4444-555555555555";
        Expect(ValidPin(uuid) && ValidPin("workbuddy:"+uuid) && ValidPin("dsh:session-"+uuid) &&
            ValidPin("dsh:"+uuid) && !ValidPin("unknown:"+uuid) && !ValidPin("workbuddy:test"),"source pins");
        ClickControl("置顶会话 · 修复导出数据格式");
        Expect(content.Children[0]==sections[PinnedSection] && counts[0].Text=="6","pin above groups");
        ClickControl("搜索会话");
        sessionSearch.Text="eval";
        UpdateLayout();
        Expect(results.Length==2 && counts[1].Text=="1" && miniCount[0].Text=="2","project search");
        Save("search");
        sessionSearch.Text="workbuddy";
        Expect(results.Length==2 && results.All(r=>r.provider=="WorkBuddy"),"source search");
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
            await Task.Delay(65);
            UpdateLayout();
            Expect(capsulePuppy!=null && capsulePuppy.Scene==Pose.Letter && !capsulePuppy.HasAnimatedProperties,
                "reduced motion keeps the heart visible without animation");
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
            ClickControl("会话来源");await Task.Delay(270);
            Save("sources");
            ClickControl("Codex");ClickControl("WorkBuddy");ClickControl("DSH");
            Expect(!Walk<Button>(sheet).Single(b=>AutomationProperties.GetName(b)=="应用会话来源").IsEnabled,
                "empty source selection");
            ClickControl("DSH");ClickControl("WorkBuddy");ClickControl("应用会话来源");
            Expect(operations.Last().Contains("\"sources\":[\"DSH\",\"WorkBuddy\"]"),"source selection");
            await Task.Delay(210);
            ClickControl("更多选项");await Task.Delay(270);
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
            reduced=false;
            Toggle(false);
            await RecordMotion();
            File.WriteAllText(Report,"PASS preview, header mail motion, puppy scenes, search, pins, capsule controls, project and day filters, notifications, quiet timer, shortcut settings, scaling, theme, privacy, alert, reduce motion. Mid width="+partial);
            Application.Current.Shutdown(0);
        } catch(Exception e){File.WriteAllText(Report,e.ToString());Application.Current.Shutdown(1);}
    }
    async void CheckLive(){
        try {
            for(int i=0;i<60&&!loaded;i++)await Task.Delay(150);
            Expect(loaded && String.IsNullOrEmpty(packet.error as string),"snapshot unavailable");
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
            File.WriteAllText(Report,"PASS live, privacy, refresh, picker, collapse, expand, tray and restore. Sessions="+count+
                " projects="+packet.projects.Length+" animations="+(!reduced));
            Application.Current.Shutdown(0);
        } catch(Exception e){File.WriteAllText(Report,e.GetType().Name+" check failed");Application.Current.Shutdown(1);}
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
