using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media.Animation;
using System.Windows.Input;

partial class PuppyWindow {
    static readonly int[] opacityChoices={70,80,90,100}, sizeChoices={85,100,120};
    static readonly string[] sizeLabels={"小","标准","大"};
    int opacityPercent=100, capsulePercent=100;
    double CapsuleScale { get { return capsulePercent/100.0; } }
    double HomeWidth { get { return MiniW*CapsuleScale; } }
    double HomeHeight { get { return MiniH*CapsuleScale; } }
    static string LookFile {
        get { return Path.Combine(DataFolder,"appearance.txt"); }
    }
    static bool ValidPin(string key){
        Guid id;
        string prefix=new[]{"dsh:session-","dsh:","workbuddy:","claudecode:local_","claudecode:","antigravity:"}.FirstOrDefault(p=>key.StartsWith(p,StringComparison.Ordinal))??"";
        return Guid.TryParseExact(key.Substring(prefix.Length),"D",out id);
    }
    void LoadLook() {
        if (!String.IsNullOrEmpty(mode))return;
        try {
            if (!File.Exists(LookFile))return;
            var choices=File.ReadAllLines(LookFile);
            dark=Array.IndexOf(choices,"dark")>=0;
            privacy=Array.IndexOf(choices,"privacy")>=0;
            avoid=Array.IndexOf(choices,"noavoid")<0;
            snapped=Array.IndexOf(choices,"nosnap")<0;
            glow=Array.IndexOf(choices,"noglow")<0;
            closeToTray=Array.IndexOf(choices,"closeToTray")>=0;
            if(choices.Contains("notices:Silent"))notices=NoticeMode.Silent;
            else if(choices.Contains("notices:Standard"))notices=NoticeMode.Standard;
            foreach(string line in choices){
                var pair=line.Split(':');
                long value;
                if(pair.Length!=2 || !Int64.TryParse(pair[1],out value))continue;
                if(pair[0]=="opacity" && opacityChoices.Any(v=>v==value))opacityPercent=(int)value;
                if(pair[0]=="size" && sizeChoices.Any(v=>v==value))capsulePercent=(int)value;
                if(pair[0]=="quiet" && (value==-1 || (value>Now && value<=Now+3600)))quietUntil=value;
                if(pair[0]=="hotkey" && ValidShortcut(value))shortcut=(int)value;
            }
            foreach(string line in choices.Where(s=>s.StartsWith("pin:"))){
                string key=line.Substring(4);
                if(ValidPin(key) && !pins.Contains(key))pins.Add(key);
            }
            reduced=reduced || Array.IndexOf(choices,"reduce")>=0;
        } catch(IOException){} catch(UnauthorizedAccessException){}
    }
    void SaveLook() {
        if (!String.IsNullOrEmpty(mode))return;
        try {
            Directory.CreateDirectory(Path.GetDirectoryName(LookFile));
            File.WriteAllLines(LookFile,new[]{dark?"dark":"light",privacy?"privacy":"titles",reduced?"reduce":"motion",
                avoid?"avoid":"noavoid",snapped?"snap":"nosnap",glow?"glow":"noglow",
                closeToTray?"closeToTray":"closeToExit","notices:"+notices,
                "opacity:"+opacityPercent,"size:"+capsulePercent,"quiet:"+quietUntil,
                "hotkey:"+shortcut}.Concat(pins.Select(id=>"pin:"+id)));
        } catch(IOException){SaveError();}
          catch(UnauthorizedAccessException){SaveError();}
    }
    void SaveError(){
        if(background)tray.Text="Puppy · 无法保存设置";
        else Toast("无法保存设置，重启后将恢复之前的选择",true);
    }

    static readonly DependencyProperty ScrollPosition = DependencyProperty.RegisterAttached(
        "ScrollPosition", typeof(double), typeof(PuppyWindow),
        new PropertyMetadata(0.0, (d,e)=>((ScrollViewer)d).ScrollToVerticalOffset((double)e.NewValue)));
    void SmoothScroll(ScrollViewer scroll) {
        double destination=0;
        var until=DateTime.MinValue;
        scroll.PreviewMouseWheel+=(s,e)=>{
            if(reduced || scroll.ScrollableHeight<=0)return;
            var now=DateTime.UtcNow;
            if(now>=until)destination=scroll.VerticalOffset;
            destination=Math.Max(0,Math.Min(scroll.ScrollableHeight,destination-e.Delta*.74));
            until=now.AddMilliseconds(180);
            var progress=new DoubleAnimation(scroll.VerticalOffset,destination,TimeSpan.FromMilliseconds(175)){
                EasingFunction=new CubicEase{EasingMode=EasingMode.EaseOut}};
            scroll.BeginAnimation(ScrollPosition,progress);
            e.Handled=true;
        };
    }
}
