using System;
using System.Windows.Threading;

partial class PuppyWindow {
    // -1 means until explicitly disabled. Positive values are UTC Unix seconds.
    long quietUntil;
    readonly DispatcherTimer quietTimer=new DispatcherTimer();
    bool Muted {get{return quietUntil==-1 || quietUntil>Now;}}
    string QuietLabel {
        get {
            if(!Muted)return "已关闭";
            if(quietUntil==-1)return "勿扰中";
            var end=new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc).AddSeconds(quietUntil).ToLocalTime();
            return "勿扰至 "+(end.Date>DateTime.Today?"明天 ":"")+end.ToString("HH:mm");
        }
    }
    void SetupQuietTimer(){
        quietTimer.Tick+=(s,e)=>{
            if(!Muted)SetQuiet(0);
            else ScheduleQuietEnd();
        };
        Closed+=(s,e)=>quietTimer.Stop();
        ScheduleQuietEnd();
    }
    void ScheduleQuietEnd(){
        quietTimer.Stop();
        if(quietUntil<=0)return;
        quietTimer.Interval=TimeSpan.FromSeconds(Bound(quietUntil-Now,1,30));
        quietTimer.Start();
    }
    void SetQuiet(int minutes){
        quietUntil=minutes>0?Now+minutes*60L:minutes;
        if(Muted){
            headerMail.Stop();
            if(emptyPuppy!=null)emptyPuppy.Stop();
        }
        ScheduleQuietEnd();
        if(background)UpdateTray();
        else {
            Render(false);
            if(sheet!=null && sheet.Tag is Action)((Action)sheet.Tag)();
        }
        SaveLook();
    }
    void QuietOptions(){
        int[] values={0,30,60,-1};
        ChoicePage("勿扰模式",new[]{"关闭勿扰","30 分钟","1 小时","直到手动关闭"},
            new[]{"按原设置显示提醒","暂时静音，半小时后自动恢复","暂时静音，一小时后自动恢复","保持静音，重启 Puppy 后仍有效"},
            !Muted?0:quietUntil==-1?3:-1,i=>SetQuiet(values[i]),
            (Muted?QuietLabel+"。":"")+"勿扰期间暂停胶囊提醒和系统通知，会话列表与数量继续更新。结束后不会补发系统通知。");
        sheet.Tag=(Action)Settings;
    }
}
