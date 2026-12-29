using System;
using System.Linq;
using System.IO;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;

partial class PuppyWindow {
    // Stopwatch measures WPF callbacks on the UI thread, not GPU presentation.
    sealed class Frames {
        Stopwatch clock=new Stopwatch();
        double last;
        TimeSpan stamp;
        public readonly List<double> gaps=new List<double>();
        public readonly List<double> firsts=new List<double>();
        void Frame(object sender,EventArgs args){
            TimeSpan tick=((RenderingEventArgs)args).RenderingTime;
            if(stamp==tick)return;
            stamp=tick;
            double now=clock.Elapsed.TotalMilliseconds;
            if(last<0)firsts.Add(now);else gaps.Add(now-last);
            last=now;
        }
        public void Begin(){ last=-1; stamp=TimeSpan.MinValue; clock.Restart();CompositionTarget.Rendering+=Frame; }
        public void End(){CompositionTarget.Rendering-=Frame;}
        double Percentile(double p){
            return gaps.Count==0?0:gaps.OrderBy(x=>x).ElementAt((int)Math.Ceiling(p*gaps.Count)-1);
        }
        public string Stats(){
            return String.Format(System.Globalization.CultureInfo.InvariantCulture,
                "intervals={0} median={1:F1}ms p95={2:F1}ms max={3:F1}ms over33={4} over50={5} firstMax={6:F1}ms",
                gaps.Count,Percentile(.5),Percentile(.95),Percentile(1),
                gaps.Count(n=>n>33.4),gaps.Count(n=>n>50),firsts.DefaultIfEmpty(0).Max());
        }
    }
    async Task AwaitLive(){
        for(int i=0;i<80&&!loaded;i++)await Task.Delay(100);
        Expect(loaded && privacy && String.IsNullOrEmpty(packet.error as string),"live source unavailable");
        await Task.Delay(640);
    }
    Frames alertFrames;
    async void VerifyAlert(){
        try {
            Title="Puppy · 提醒实测";
            var folder=Environment.GetEnvironmentVariable("PULSE_CHECK_DIR");
            var target=Environment.GetEnvironmentVariable("CODEX_THREAD_ID");
            Expect(!String.IsNullOrEmpty(target) && Directory.Exists(folder),"check environment");
            Func<string,string> file=name=>Path.Combine(folder,name);
            var timer=Stopwatch.StartNew();
            Func<Func<bool>,Task> wait=async predicate=>{
                while(!predicate()){
                    if(timer.Elapsed.TotalSeconds>180 || File.Exists(file("stop")))throw new TimeoutException();
                    await Task.Delay(24);
                }
            };
            await AwaitLive();
            Expect(packet.rows.Any(r=>r.id==target && r.status!="待回复"),"need a fresh question");
            ClickControl("收起");
            await Task.Delay(470);
            File.WriteAllText(file("ready"),"1");
            await wait(()=>active!=null && active.id==target && active.status=="待回复" &&
                alertSlot.IsVisible && alertSlot.Opacity>.96 && shell.ActualHeight>=CardH-1);
            string token=active.token;
            File.WriteAllText(file("shown"),token);
            await Task.Delay(245);
            if(alertFrames!=null){
                alertFrames.End();
                File.WriteAllText(file("motion"),alertFrames.Stats()+" glow="+(aura.Opacity>.12 && rim.Opacity>.32));
                alertFrames=null;
            }
            await wait(()=>File.Exists(file("go")));
            Expect(compact && active!=null && active.id==target && active.token==token &&
                token==File.ReadAllText(file("go")),"request changed");
            var button=(Button)alertSlot.Children[0];
            Point point=button.TranslatePoint(new Point(94,32),this);
            var hit=InputHitTest(point) as DependencyObject;
            Expect(button.IsVisible && button.IsEnabled && hit!=null &&
                (hit==button || button.IsAncestorOf(hit)),"card hit test");
            var invoke=(IInvokeProvider)new ButtonAutomationPeer(button).GetPattern(PatternInterface.Invoke);
            File.WriteAllText(file("clicked"),"1");
            invoke.Invoke();
            await wait(()=>pendingOpen.Contains(token));
            await Task.Delay(220);
            Expect(active!=null && active.token==token,"early dismissal");
            File.WriteAllText(file("kept"),"1");
            await wait(()=>!packet.alerts.Any(a=>a.token==token) &&
                packet.rows.Any(r=>r.id==target && r.status!="待回复") &&
                compact && Math.Abs(shell.ActualHeight-IslandHeight)<1 &&
                (active!=null || alertSlot.Children.Count==0));
            File.WriteAllText(file("cleared"),active==null?"folded":"next");
            Application.Current.Shutdown(0);
        } catch(Exception ex){
            File.WriteAllText(Report,"FAIL "+ex.GetType().Name+" "+ex.StackTrace);
            Application.Current.Shutdown(1);
        }
    }
    async void ProfileIsland(){
        try {
            Title="Puppy · 动效采样";
            var log=new List<string>();
            var demo=Examples();
            demo.rows=Enumerable.Range(0,23).Select(i=>new Row{id="sample"+i,token="idle"+i,
                title="演示会话 "+i,project_key="p0",project="Atlas",updated=Now,
                status=i==0?"运行中":"本轮结束",group=i==0?2:3}).ToArray();
            Receive(demo);
            await Task.Delay(740);
            Toggle(true);
            await Task.Delay(1200);
            for(int i=0;i<3;i++){
                var r=demo.rows[0];
                r.status=new[]{"待回复","待审批","本轮结束"}[i];
                r.group=i<2?1:3;
                r.token="alert"+i;
                demo.alerts=new[]{new Alert{id=r.id,token=r.token}};
                var f=new Frames();
                f.Begin();
                var clock=Stopwatch.StartNew();
                Receive(demo);
                var ms=clock.ElapsedMilliseconds;
                await Task.Delay(500);
                f.End();
                log.Add("sample "+i+" update="+ms+"ms "+f.Stats());
                Expect(active==r && Math.Abs(shell.ActualHeight-CardH)<1,"sample alert");
                demo.alerts=new Alert[0];
                r.token="idle"; r.status="运行中"; r.group=2;
                Receive(demo);
                await Task.Delay(750);
            }
            File.WriteAllLines(Report,log);
            Application.Current.Shutdown(0);
        }catch(Exception ex){File.WriteAllText(Report,ex.ToString());Application.Current.Shutdown(1);}
    }
    async void Performance(){
        var samples=new Dictionary<string,Frames>();
        var log=new List<string>();
        Func<string,int,Action,Task> measure=async(name,ms,action)=>{
            if(!samples.ContainsKey(name))samples.Add(name,new Frames());
            var f=samples[name];
            f.Begin();
            try { action(); await Task.Delay(ms); }
            finally { f.End(); }
            await Task.Delay(95);
        };
        try {
            await AwaitLive();
            log.Add("sessions="+packet.rows.Length+" projects="+packet.projects.Length+
                    " renderTier="+(RenderCapability.Tier>>16)+" motion="+(!reduced));
            for(int k=0;k<3;k++){
                await measure("fold",345,()=>ClickControl("收起"));
                Expect(compact && Math.Abs(shell.ActualWidth-IslandWidth)<1.2,"fold");
                await measure("expand",405,()=>Toggle(false));
                Expect(!compact && Math.Abs(shell.ActualWidth-W)<1.2,"open");
                await measure("filter",250,()=>Filter(2));
                await measure("all",255,()=>Filter(0));
                if(list.ScrollableHeight>0){
                    await measure("scroll",205,()=>{
                        var ev=new MouseWheelEventArgs(Mouse.PrimaryDevice,Environment.TickCount,-120);
                        ev.RoutedEvent=Mouse.PreviewMouseWheelEvent;list.RaiseEvent(ev);
                    });
                    Expect(list.VerticalOffset>0,"wheel");
                }
                await measure("projects",265,ProjectSheet);
                DismissSheets();await Task.Delay(225);
            }
            double pos=list.VerticalOffset;
            Refresh();await Task.Delay(540);
            log.Add("scroll retained="+(Math.Abs(list.VerticalOffset-pos)<1));
            for(int n=0;n<6;n++){Toggle(!compact);await Task.Delay(85);}
            await Task.Delay(500);
            Expect(!compact && panel.IsVisible && !island.IsVisible && Math.Abs(shell.ActualWidth-W)<1,"interrupted");
            log.Add("rapid reversal=PASS");
            foreach(var entry in samples)log.Add(entry.Key+" "+entry.Value.Stats());
            File.WriteAllLines(Report,log);
            Application.Current.Shutdown(0);
        } catch(Exception ex) {
            File.WriteAllText(Report,"FAIL "+ex.GetType().Name+" "+ex.StackTrace);
            Application.Current.Shutdown(1);
        }
    }
}
