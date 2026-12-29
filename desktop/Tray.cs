using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows;
using Forms = System.Windows.Forms;

partial class PuppyWindow {
    Forms.NotifyIcon tray;
    bool closeToTray, background, quitting;
    Packet deferredMessage;
    enum NoticeMode { Focus, Standard, Silent }
    NoticeMode notices=NoticeMode.Focus;
    static readonly string[] noticeNames={"专注","标准","静默"};
    readonly HashSet<string> knownAlerts=new HashSet<string>();

    string NewNotification(Packet state,bool baseline){
        if(!String.IsNullOrEmpty(state.error as string))return null;
        var fresh=new HashSet<string>();
        foreach(var a in state.alerts)if(knownAlerts.Add(a.token))fresh.Add(a.token);
        if(baseline || Muted || notices==NoticeMode.Silent || fresh.Count==0)return null;
        var labels=state.rows.Where(r=>fresh.Contains(r.token) &&
                (notices==NoticeMode.Standard || r.status=="待审批" || r.status=="待回复" || r.status=="待确认"))
            .GroupBy(r=>r.status=="本轮结束" && r.provider!="DSH"?"已完成":r.status)
            .Select(g=>g.Count()+" 条"+g.Key);
        string summary=String.Join(" · ",labels);
        return summary.Length==0?null:summary;
    }

    void BackgroundUpdate(bool first){
        UpdateTray();
        // Merge simultaneous changes into a single local notice, omitting names.
        string summary=NewNotification(packet,first);
        if(summary==null || mode!="")return;
        try {
            tray.ShowBalloonTip(5000,"Puppy · 会话更新",summary+"\n单击查看会话",Forms.ToolTipIcon.None);
        } catch(System.ComponentModel.Win32Exception) {
            tray.Text="Puppy · 无法发送系统通知，请打开查看";
        }
    }

    void SetupTray(){
        var stream=typeof(PuppyWindow).Assembly.GetManifestResourceStream("Puppy.ico");
        var icon=new System.Drawing.Icon(stream,Forms.SystemInformation.SmallIconSize);
        var menu=new Forms.ContextMenu();
        menu.MenuItems.Add("显示 Puppy", (s,e)=>RestoreWindow(false));
        menu.MenuItems.Add("显示胶囊", (s,e)=>RestoreWindow(true));
        var quiet=menu.MenuItems.Add("勿扰模式");
        quiet.MenuItems.Add("恢复提醒",(s,e)=>SetQuiet(0));
        quiet.MenuItems.Add("30 分钟",(s,e)=>SetQuiet(30));
        quiet.MenuItems.Add("1 小时",(s,e)=>SetQuiet(60));
        quiet.MenuItems.Add("直到手动关闭",(s,e)=>SetQuiet(-1));
        menu.Popup+=(s,e)=>{
            quiet.Text=Muted?QuietLabel:"勿扰模式";
            quiet.MenuItems[0].Enabled=Muted;
            quiet.MenuItems[3].Checked=quietUntil==-1;
        };
        menu.MenuItems.Add("-");
        menu.MenuItems.Add("退出 Puppy", (s,e)=>QuitPuppy());
        tray=new Forms.NotifyIcon {Icon=icon, ContextMenu=menu};
        tray.MouseClick+=(s,e)=>{
            if(e.Button==Forms.MouseButtons.Left)RestoreWindow(false);
        };
        tray.BalloonTipClicked+=(s,e)=>{
            if(background){RestoreWindow(false);Filter(0);}
        };
        Closed+=(s,e)=>{
            tray.Visible=false;
            tray.Dispose();
            menu.Dispose();
            icon.Dispose();
            stream.Dispose();
        };
    }

    void UpdateTray(){
        // Keep session and project names out of the notification area.
        string status=!loaded ? "正在连接…" :
            "待处理 "+packet.rows.Count(r=>r.group==1)+" · 运行中 "+packet.rows.Count(r=>r.group==2)
            +" · 提醒 "+packet.alerts.Length;
        if(!String.IsNullOrEmpty(packet.error as string) ||
           (deferredMessage!=null && Object.Equals(deferredMessage.error,true)))status="同步异常，请打开查看";
        tray.Text="Puppy · "+(Muted?QuietLabel+" · ":"")+status;
    }

    void RunInBackground(){
        if(background || quitting)return;
        try {
            if(tray==null)SetupTray();
            UpdateTray();
            tray.Visible=true;
        } catch(Exception) {
            Toast("无法显示系统托盘图标，已保留浮窗",true);
            return;
        }
        DismissSheets();
        EndSearch();
        knownAlerts.Clear();
        knownAlerts.UnionWith(packet.alerts.Select(a=>a.token));
        guard.Stop();
        background=true;
        Hide();
    }

    void RestoreWindow(bool fold){
        if(quitting)return;
        if(WindowState==WindowState.Minimized)WindowState=WindowState.Normal;
        if(background){
            background=false;
            knownAlerts.Clear();
            Show();
            tray.Visible=false;
            Render(false);
            FitScreen();
            if(compact && avoid && mode=="")guard.Start();
        }
        Toggle(fold);
        Activate();
        if(deferredMessage!=null){
            var message=deferredMessage;
            deferredMessage=null;
            Receive(message);
        }
    }

    void QuitPuppy(){
        quitting=true;
        Close();
    }

    void SetupClosing(){
        Application.Current.SessionEnding+=(s,e)=>quitting=true;
        Closing+=(s,e)=>{
            if(!closeToTray || quitting || background)return;
            e.Cancel=true;
            Dispatcher.InvokeAsync(RunInBackground);
        };
    }

    // Running the launcher again also recovers a window hidden in the tray overflow.
    static int RunDesktop(Application app,string python,string login=null){
        bool first;
        string name=@"Local\"+AppDomain.CurrentDomain.FriendlyName+".Show";
        using(var wake=new EventWaitHandle(false,EventResetMode.AutoReset,name,out first)){
            if(!first){if(login==null)wake.Set();return 0;}
            var window=new PuppyWindow(python,"",login);
            var listener=ThreadPool.RegisterWaitForSingleObject(wake,(s,timeout)=>{
                window.Dispatcher.InvokeAsync(()=>window.RestoreWindow(false));
            },null,Timeout.Infinite,false);
            try {return app.Run(window);}
            finally {listener.Unregister(null);}
        }
    }
}
