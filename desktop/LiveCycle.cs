using System;
using System.IO;
using System.Linq;
using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Threading.Tasks;

partial class PuppyWindow {
    async void VerifyCycle(){
        try {
            Title="Puppy · 实测 0.6";
            string folder=Environment.GetEnvironmentVariable("PULSE_CHECK_DIR");
            string target=Environment.GetEnvironmentVariable("PULSE_VERIFY_THREAD");
            bool manual=target=="manual";
            Expect(Directory.Exists(folder) && !String.IsNullOrEmpty(target),"missing test environment");
            Func<string,string> path=name=>Path.Combine(folder,name);
            var timer=Stopwatch.StartNew();
            Func<Func<bool>,Task> wait=async predicate=>{
                while(!predicate()){
                    if(timer.Elapsed.TotalSeconds>300 || File.Exists(path("stop")))throw new TimeoutException();
                    await Task.Delay(18);
                }
            };
            await AwaitLive();
            Expect(manual || packet.rows.Any(r=>r.id==target && r.status=="本轮结束"),"baseline");
            ClickControl("收起");await Task.Delay(460);
            File.WriteAllText(path("ready"),"1");
            if(manual){
                await wait(()=>File.Exists(path("target")));
                target=File.ReadAllText(path("target"));
            }
            for(int i=0;i<2;i++){
                await wait(()=>active!=null && active.id==target &&
                    (active.status=="待审批" || active.status=="核实审批" || active.status=="本轮结束") &&
                    alertSlot.IsVisible && alertSlot.Opacity>.96 && shell.ActualHeight>=CardH-1);
                bool end=active.status=="本轮结束";
                string id=end?"end":"approval",token=active.token;
                File.WriteAllText(path(id+".shown"),token);
                // Read the actual WPF animation, including both peaks and final resting opacity.
                double min=1,max=0;
                int peaks=0;
                bool high=false;
                var watch=Stopwatch.StartNew();
                while(watch.ElapsedMilliseconds<3100 && active!=null && active.token==token){
                    double alpha=aura.Opacity;
                    min=Math.Min(alpha,min);max=Math.Max(alpha,max);
                    if(!high && alpha>.25 && rim.Opacity>.65){peaks++;high=true;}
                    if(alpha<.16)high=false;
                    await Task.Delay(30);
                }
                File.WriteAllText(path(id+".light"),String.Format(
                    "peaks={0} min={1:F2} max={2:F2} settled={3} height={4}",peaks,min,max,
                    Math.Abs(aura.Opacity-.11)<.01, shell.ActualHeight));
                if(active==null || active.token!=token){
                    File.WriteAllText(path(id+".expired"),"1");
                    if(end || manual)throw new InvalidOperationException("expired before click");
                    continue;
                }
                await wait(()=>File.Exists(path(id+".go")) || active==null || active.token!=token);
                if(active==null || active.token!=token){
                    File.WriteAllText(path(id+".expired"),"1");
                    if(end || manual)throw new InvalidOperationException("expired");
                    continue;
                }
                Expect(token==File.ReadAllText(path(id+".go")) && active.id==target && compact,"wrong event");
                var button=(Button)alertSlot.Children[0];
                var hit=InputHitTest(button.TranslatePoint(new Point(92,33),this)) as DependencyObject;
                Expect(button.IsVisible && button.IsEnabled && hit!=null && (hit==button ||
                    button.IsAncestorOf(hit)),"hit test");
                var invoke=(IInvokeProvider)new ButtonAutomationPeer(button).GetPattern(PatternInterface.Invoke);
                File.WriteAllText(path(id+".clicked"),"1");
                invoke.Invoke();
                await wait(()=>pendingOpen.Contains(token));
                if(!end){
                    await Task.Delay(240);
                    if(active!=null && active.token==token)File.WriteAllText(path(id+".kept"),"1");
                }
                await wait(()=>!packet.alerts.Any(a=>a.token==token) && compact &&
                    (active!=null || (alertSlot.Children.Count==0 && Math.Abs(shell.ActualHeight-MiniH)<1)));
                File.WriteAllText(path(id+".cleared"),active==null?"folded":"next");
                if(end || manual)break;
            }
            if(manual)await wait(()=>File.Exists(path("finish")));
            Application.Current.Shutdown(0);
        }catch(Exception e){
            File.WriteAllText(Report,"FAIL "+e.GetType().Name+" "+e.StackTrace);
            Application.Current.Shutdown(1);
        }
    }
}
