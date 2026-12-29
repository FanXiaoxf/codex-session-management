using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

partial class PuppyWindow {
    readonly string loginMode, pythonPath;
    static readonly string[] loginModes={"panel","capsule","tray"};
    static readonly string[] loginNames={"关闭","显示面板","显示胶囊","后台运行"};
    const string shortcutDescription="Puppy · Codex 会话浮窗";

    // Target the launcher so changing the build hash does not break a user's shortcut.
    // A read (choice == null) never creates a file. Leave unrelated shortcuts alone.
    int LoginChoice(int? choice=null){
        if(mode!="")return 0;
        object shellObject=null, linkObject=null;
        try {
            string folder=Environment.GetFolderPath(Environment.SpecialFolder.Startup);
            if(String.IsNullOrEmpty(folder))return -1;
            string currentPath=Path.Combine(folder,"Puppy - Codex.lnk");
            string oldPath=Path.Combine(folder,"Pulse - Codex.lnk");
            bool legacy=!File.Exists(currentPath) && File.Exists(oldPath);
            string path=legacy?oldPath:currentPath;
            bool exists=File.Exists(path);
            if(!exists && choice.GetValueOrDefault()==0)return 0;
            string launcher=Portable ? typeof(PuppyWindow).Assembly.Location : Path.Combine(workspace,"pulse_desktop.py");
            string target=Portable ? launcher : Path.Combine(Path.GetDirectoryName(pythonPath),"pythonw.exe");
            string launchArgs=Portable ? "--login=" : "-B \""+launcher+"\" --login=";
            shellObject=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell",true));
            linkObject=((dynamic)shellObject).CreateShortcut(path);
            dynamic link=linkObject;
            int current=0;
            if(exists){
                string args=link.Arguments;
                current=Array.FindIndex(loginModes,m=>String.Equals(args,launchArgs+m,StringComparison.OrdinalIgnoreCase))+1;
                string existing=link.TargetPath;
                bool matches=Portable ? String.Equals(existing,target,StringComparison.OrdinalIgnoreCase) :
                    String.Equals(Path.GetFileName(existing),"pythonw.exe",StringComparison.OrdinalIgnoreCase);
                if(legacy && Portable)
                    matches=matches || String.Equals(existing,Path.Combine(Path.GetDirectoryName(launcher),"Pulse.exe"),
                        StringComparison.OrdinalIgnoreCase);
                string expected=legacy?"Pulse · Codex 会话浮窗":shortcutDescription;
                if(link.Description!=expected || current==0 || !matches)return -1;
            }
            if(!choice.HasValue)return current;
            if(choice.Value==0){
                File.Delete(path);
                return 0;
            }
            if(!File.Exists(target) || !File.Exists(launcher))return -1;
            link.TargetPath=target;
            link.Arguments=launchArgs+loginModes[choice.Value-1];
            link.WorkingDirectory=Path.GetDirectoryName(launcher);
            link.Description=shortcutDescription;
            link.IconLocation=(Portable ? launcher : Path.Combine(workspace,"desktop","Puppy.ico"))+",0";
            link.Save();
            if(legacy)File.Move(oldPath,currentPath);
            return choice.Value;
        } catch(Exception){return -1;}
        finally {
            if(linkObject!=null)Marshal.ReleaseComObject(linkObject);
            if(shellObject!=null)Marshal.ReleaseComObject(shellObject);
        }
    }
    void LoginOptions(){
        int current=LoginChoice();
        ChoicePage("开机自启动",loginNames,new[]{
            "仅在手动打开时启动 Puppy","登录后展开会话列表",
            "登录后只显示悬浮胶囊","登录后隐藏到系统托盘，继续监听"
        },current,index=>{
            if(LoginChoice(index)!=index){
                Toast("无法更改自启动，请检查启动文件夹及同名快捷方式。",true);
                return;
            }
            Settings();
        },"在当前 Windows 用户登录时生效。开启后会在启动文件夹中添加 Puppy 快捷方式，关闭后移除。移动程序前请先关闭。");
    }

    // Windows delivers just the registered combination to this window, even when hidden.
    [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr hwnd,int id,uint modifiers,uint key);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr hwnd,int id);
    int shortcut,shortcutId;
    IntPtr shortcutHandle;
    TextBox shortcutInput;
    static bool ValidShortcut(long key){
        return (key>='A' && key<='Z') || (key>='0' && key<='9');
    }
    string ShortcutLabel {
        get {
            if(shortcut==0)return "已关闭";
            return shortcutId==0?"快捷键不可用":"Ctrl + Alt + "+(char)shortcut;
        }
    }
    void SetupShortcut(IntPtr hwnd){
        shortcutHandle=hwnd;
        if(shortcut!=0)ChangeShortcut(shortcut);
        Closed+=(s,e)=>{if(shortcutId!=0)UnregisterHotKey(hwnd,shortcutId);};
    }
    bool ChangeShortcut(int key){
        if(key==shortcut && shortcutId!=0)return true;
        int next=key==0?0:(shortcutId==1?2:1);
        // Reserve the new combination first so a conflict leaves the old one working.
        if(key!=0 && (!ValidShortcut(key) || (mode=="" &&
                !RegisterHotKey(shortcutHandle,next,0x4000 | 0x0002 | 0x0001,(uint)key))))return false;
        if(mode=="" && shortcutId!=0)UnregisterHotKey(shortcutHandle,shortcutId);
        shortcutId=next;
        shortcut=key;
        return true;
    }
    void ToggleWindow(){
        if(background || compact || WindowState==WindowState.Minimized)RestoreWindow(false);
        else RunInBackground();
    }
    bool CaptureShortcut(KeyEventArgs e){
        if(e.Key==Key.Escape || e.Key==Key.Tab || e.Key==Key.Enter)return false;
        int key=KeyInterop.VirtualKeyFromKey(e.Key==Key.System?e.SystemKey:e.Key);
        if(ValidShortcut(key))shortcutInput.Text=((char)key).ToString();
        return true;
    }
    void ShortcutOptions(){
        var items=OptionPage("全局快捷键",Settings);
        var body=new Grid{Height=172};
        items.Children.Add(Box(Paper,18,body));
        var current=Text("当前  ·  "+ShortcutLabel,13,Sub);
        current.TextAlignment=TextAlignment.Center;
        Put(body,current,12,8,W-56,32);
        var row=Across();
        foreach(var key in new[]{"Ctrl","Alt"}){
            var label=Text(key,16,Ink,true);
            label.TextAlignment=TextAlignment.Center;
            row.Children.Add(new Border{Width=74,Height=45,Background=B(Surface),CornerRadius=new CornerRadius(11),Child=label});
            var plus=Text("+",17,Sub);
            plus.Width=32;plus.TextAlignment=TextAlignment.Center;
            row.Children.Add(plus);
        }
        var field=new TextBox{Width=66,Height=45,FontFamily=Heavy,FontSize=17,IsReadOnly=true,
            BorderThickness=new Thickness(0),Background=Brushes.Transparent,Foreground=B(Blue),
            TextAlignment=TextAlignment.Center,VerticalContentAlignment=VerticalAlignment.Center,
            Text=shortcut==0?"J":((char)shortcut).ToString(),ToolTip="按一个字母或数字"};
        shortcutInput=field;
        AutomationProperties.SetName(field,"快捷键字母或数字");
        var keycap=Box(Surface,11,field);
        keycap.BorderThickness=new Thickness(1.5);
        keycap.BorderBrush=B(Blue);
        row.Children.Add(keycap);
        Put(body,row,59,43,282,50);
        Action<int> save=key=>{
            if(!ChangeShortcut(key)){
                current.Foreground=B(Tone("失败",dark));
                current.Text="此快捷键不可用，请换一个字母或数字";
                field.Focus();
                return;
            }
            Settings();SaveLook();
        };
        var off=Text("关闭快捷键",14,shortcut==0?Quiet:Ink,true);
        off.TextAlignment=TextAlignment.Center;
        var disable=Tap(off,"关闭快捷键",()=>save(0));
        disable.IsEnabled=shortcut!=0;
        Put(body,Box(Surface,13,disable),16,114,178,42);
        var apply=Text("应用快捷键",14,"#FFFFFF",true);
        apply.TextAlignment=TextAlignment.Center;
        var submit=Tap(apply,"应用快捷键",()=>save(field.Text[0]));
        submit.IsDefault=true;
        Put(body,Box("#006EE6",13,submit),206,114,178,42);
        AddHint(items,"按一个字母（A–Z）或数字（0–9），再点「应用快捷键」。在其他应用中也可使用。面板打开时按下可隐藏到托盘，处于胶囊或后台时按下可展开面板。");
        Dispatcher.InvokeAsync(()=>{if(shortcutInput==field)field.Focus();});
    }
}
