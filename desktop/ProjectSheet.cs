using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

partial class PulseWindow
{
    Grid preparedPicker;
    Func<bool> pickerValid;
    Action updateEstimate;
    void WarmPicker(){
        // Pay first-use WPF text-input/template setup once, outside the opening animation.
        var owner=panel;
        Later(310,()=>Dispatcher.InvokeAsync(()=>{
            if(panel==owner && sheet==null && !compact && preparedPicker==null &&
               packet.projects.Length>0 && packet.projects.Length<=40)PreparePicker();
        },System.Windows.Threading.DispatcherPriority.ApplicationIdle));
    }
    void ProjectSheet()
    {
        if(sheet!=null)panel.Children.Remove(sheet);
        if(preparedPicker==null || !pickerValid() || preparedPicker.Parent!=panel){
            if(preparedPicker!=null)panel.Children.Remove(preparedPicker);
            PreparePicker();
        }
        sheetBack=null;
        shortcutInput=null;
        sheet=preparedPicker;
        sheet.Visibility=Visibility.Visible;
        sheet.IsHitTestVisible=true;
        updateEstimate();
        Enter(sheet,18,225);
    }
    Grid DayFilter(int initial, Action<int> changed){
        var card = new Grid();
        var hint = Text("",12,Sub);
        Put(card, Text("会话时间",14,Ink,true),15,4,70,26);
        Put(card, hint,85,4,305,26);

        int[] presets = {0,1,3,7,30};
        int preset = presets.Contains(initial) ? initial : 0;
        var track = new Grid();
        Put(card,Box(Surface,10,track),12,33,279,32);
        var custom = new TextBox {
            Background=Brushes.Transparent, Foreground=B(Ink), CaretBrush=B(Blue),
            BorderThickness=new Thickness(0), Padding=new Thickness(2,0,22,0),
            VerticalContentAlignment=VerticalAlignment.Center, FontFamily=Face, FontSize=13,
            TextAlignment=TextAlignment.Center, MaxLength=12,
            Text=preset==initial ? "" : initial.ToString(), ToolTip="输入 1 至 9999 的整数"
        };
        AutomationProperties.SetName(custom,"自定义天数");
        var field = new Grid();
        var placeholder = Text("自定义",13,Sub);
        placeholder.TextAlignment=TextAlignment.Center;
        placeholder.IsHitTestVisible=false;
        var unit=Text("天",13,Sub);
        unit.IsHitTestVisible=false;
        field.Children.Add(placeholder);
        Put(field,unit,64,0,18,30);
        field.Children.Add(custom);
        var box = Box(Surface,10,field);
        box.BorderThickness=new Thickness(1);
        Put(card,box,300,33,88,32);

        var marks = new List<Action<int>>();
        Action<bool> display = notify => {
            bool empty=custom.Text.Length==0;
            int days=preset;
            if(!empty && (custom.Text.Length>4 ||
                !Int32.TryParse(custom.Text,NumberStyles.None,CultureInfo.InvariantCulture,out days) || days<1))
                days=-1;
            bool showUnit=custom.IsKeyboardFocused || !empty;
            placeholder.Visibility=showUnit ? Visibility.Hidden : Visibility.Visible;
            unit.Visibility=showUnit ? Visibility.Visible : Visibility.Hidden;
            box.BorderBrush=B(days<0 ? Tone("失败",dark) : showUnit ? Blue : Line);
            hint.Foreground=B(days<0 ? Tone("失败",dark) : Sub);
            hint.Text=days<0 ? "请输入 1 至 9999 的整数" : days==0 ? "按最后更新时间筛选会话和提醒"
                : "显示最近 "+days+" 天更新的会话和提醒";
            foreach(var mark in marks)mark(empty ? days : -1);
            if(notify)changed(days);
        };
        for(int i=0;i<presets.Length;i++){
            int value=presets[i];
            string label=value==0 ? "不限" : value+" 天";
            var text=Text(label,13,Ink,true);
            text.TextAlignment=TextAlignment.Center;
            var button=Tap(text,value==0 ? "不限会话时间" : "最近 "+label,()=>{
                preset=value;
                if(custom.Text.Length>0)custom.Clear();
                else display(true);
            },8);
            var chip=Box(Surface,8,button);
            Put(track,chip,2+55*i,2,55,28);
            marks.Add(days=>{
                bool selected=days==value;
                chip.Background=B(selected ? "#0878EB" : Surface);
                text.Foreground=B(selected ? "#FFFFFF" : Ink);
                AutomationProperties.SetItemStatus(button,selected ? "已选中" : "");
            });
        }
        display(false);
        custom.TextChanged+=(s,e)=>display(true);
        custom.IsKeyboardFocusedChanged+=(s,e)=>display(false);
        return card;
    }
    static int Estimate(Project p,int days,bool keep){
        if(days<=0 || p.ages==null)return p.count;
        return p.ages.Sum(a=>a.days<=days ? a.total : keep ? a.active : 0);
    }
    void PreparePicker(){
        preparedPicker=new Grid{Background=B(Surface),Visibility=Visibility.Hidden};
        Grid page=SheetContent(preparedPicker,"监控项目");
        panel.Children.Add(preparedPicker);
        double width = W - 32, height = H - 86;
        // Keep the draft independent of incoming snapshots, including archived keys.
        Project[] projects = packet.projects ?? new Project[0];
        var draft = new HashSet<string>(packet.selected ?? new string[0]);
        bool all = packet.selected == null;
        var saved=packet.selected;
        int days=packet.max_days;
        bool keep=packet.keep_active;
        bool small=height<340;
        bool edited=false;
        // A cancelled draft must never become the next draft, even after a fast reopen.
        pickerValid=()=>!edited && days==packet.max_days && keep==packet.keep_active && (saved==null ? packet.selected==null :
            packet.selected!=null && saved.SequenceEqual(packet.selected)) &&
            projects.Length==packet.projects.Length && projects.Zip(packet.projects,
                (a,b)=>a.key==b.key && a.count==b.count && a.label==b.label && a.hint==b.hint).All(x=>x);
        var current = new HashSet<string>(projects.Select(p => p.key));
        var missing = draft.Where(k => !current.Contains(k)).OrderBy(k => k)
                           .Select(k => new Project { key = k });
        Project[] options = projects.Concat(missing).ToArray();
        var shown = new List<string>();
        var markers = new List<Action>();
        Action render = null;
        Func<string, string, TextBlock> center = (value, color) => {
            var t = Text(value, 13, color, true);
            t.TextAlignment = TextAlignment.Center;
            return t;
        };

        var header = new Grid();
        var title = Text("全部项目", 14, Ink, true);
        title.Margin = new Thickness(15,0,0,0);
        header.Children.Add(title);
        var subtitle = Text("自动包含新增项目", 12, Sub);
        subtitle.Margin = new Thickness(85,0,0,0);
        header.Children.Add(subtitle);
        var thumb = Box("#FFFFFF", 11);
        thumb.Width = thumb.Height = 21;
        thumb.HorizontalAlignment = HorizontalAlignment.Left;
        thumb.Margin = new Thickness(2,0,0,0);
        thumb.Effect = Soft(4,1,.17);
        var shift = new TranslateTransform(all ? 18 : 0, 0);
        thumb.RenderTransform = shift;
        var toggle = Box(Track, 13, thumb);
        Put(header, toggle, width-57, small?8:12, 43, 25);
        var follow = Tap(header, "自动监控全部项目，包括以后新增的项目", () => {
            edited=true; all = !all;
            render();
        }, 14);
        Put(page, Box(Paper,14,follow), 0,0,width,small?42:49);

        var timeCard=DayFilter(days,value=>{
            edited=true;
            days=value;
            render();
        });
        var keepRow=new Grid();
        var tick=Box("#0878EB",5,Glyphs.Icon("check",13,"#FFFFFF"));
        var outline=Box(Surface,5);
        outline.BorderBrush=B(Quiet);
        outline.BorderThickness=new Thickness(1);
        Put(keepRow,outline,5,6,16,16);
        Put(keepRow,tick,5,6,16,16);
        Put(keepRow,Text("始终显示待处理和运行中的会话",12.5,Ink),29,0,335,28);
        var keepButton=Tap(keepRow,"始终显示待处理和运行中的会话",()=>{
            edited=true; keep=!keep; render();
        },8);
        Put(timeCard,keepButton,10,70,width-20,28);
        Put(page,Box(Paper,14,timeCard),0,small?47:59,width,small?103:105);
        double searchY=small?155:174, listY=searchY+(small?39:44);
        double listHeight=height-listY-(small?47:54);
        var field = new Grid();
        Put(field, Glyphs.Icon("search",16,Sub), 10,9,16,16);
        var placeholder = Text("搜索项目", 13, Sub);
        placeholder.Margin = new Thickness(33,0,0,0);
        placeholder.IsHitTestVisible = false;
        field.Children.Add(placeholder);
        var search = new TextBox {
            Background=Brushes.Transparent, Foreground=B(Ink), CaretBrush=B(Blue),
            BorderThickness=new Thickness(0), Padding=new Thickness(0),
            VerticalContentAlignment=VerticalAlignment.Center, FontFamily=Face, FontSize=13,
            Margin=new Thickness(31,0,31,0), MaxLength=100
        };
        AutomationProperties.SetName(search, "搜索项目");
        field.Children.Add(search);
        var reset = Tap(Glyphs.Icon("close",14,Sub), "清除搜索", () => {
            search.Clear(); search.Focus();
        });
        Put(field, reset, width-156,4,26,26);
        Put(page, Box(Paper,11,field), 0,searchY,width-122,34);
        var choose = Tap(center("全选当前", Blue), "选中当前列表中的项目，不自动加入新增项目", () => {
            edited=true; all = false;
            draft.UnionWith(shown);
            render();
        }, 9);
        Put(page, choose, width-117,searchY,70,34);
        Put(page, Tap(center("清空", Blue), "清空全部选择", () => {
            edited=true; all = false; draft.Clear(); render();
        },9), width-45,searchY,45,34);

        var list = new StackPanel();
        var scroll = new ScrollViewer {
            Content=list, VerticalScrollBarVisibility=ScrollBarVisibility.Hidden,
            HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled, CanContentScroll=false,
            PanningMode=PanningMode.VerticalOnly
        };
        SmoothScroll(scroll);
        var card = Box(Paper,15,scroll);
        Put(page, card, 0,listY,width,listHeight);
        var info = Text("", 12, Sub);
        info.Margin = new Thickness(5,0,0,0);
        Put(page, new Border { Child=info }, 0,height-39,width-169,37);
        Put(page, Box(Paper,11,Tap(center("取消", Ink), "放弃更改", () => DismissSheets(),11)),
            width-161,height-39,71,37);
        var apply = Tap(center("应用", "#FFFFFF"), "应用监控范围", () => {
            if (days<0 || (!all && draft.Count == 0)) return;
            Send(new { op="select", keys=all ? null : draft.OrderBy(k => k).ToArray(),
                max_days=days, keep_active=keep });
            DismissSheets();
            Filter(0);
        },11);
        var action = Box("#0878EB",11,apply);
        Put(page, action, width-81,height-39,81,37);

        updateEstimate = () => {
            if(!all && draft.Count==0){info.Text="请至少选择一个项目";return;}
            var matched=packet.projects.Where(p=>all || draft.Contains(p.key)).ToArray();
            int total=matched.Sum(p=>p.count);
            string summary=(all?"全部 "+matched.Length:"已选 "+draft.Count)+" 个项目";
            info.Text=days<=0 ? summary+" · 共 "+total+" 条会话" :
                summary+" · 预计显示 "+matched.Sum(p=>Estimate(p,days,keep))+" / "+total+" 条";
            info.ToolTip=days>0?"新选项目按会话更新时间估算，应用后按实际状态统计":null;
        };
        render = () => {
            toggle.Background = B(all ? "#0878EB" : Track);
            Animate(shift, TranslateTransform.XProperty, all ? 18 : 0, 165);
            AutomationProperties.SetName(follow, all ? "全部项目，已开启" : "全部项目，已关闭");
            foreach (Action mark in markers) mark();
            tick.Visibility=keep?Visibility.Visible:Visibility.Hidden;
            AutomationProperties.SetItemStatus(keepButton,keep?"已选中":"未选中");
            bool hasProjects = all || draft.Count > 0;
            bool valid = hasProjects && days>=0;
            updateEstimate();
            apply.IsEnabled = valid;
            action.Opacity = valid ? 1 : .4;
            choose.IsEnabled = shown.Count > 0;
            choose.Opacity = choose.IsEnabled ? 1 : .45;
        };
        Action rebuild = () => {
            list.Children.Clear(); markers.Clear(); shown.Clear();
            string query = search.Text.Trim();
            placeholder.Visibility = search.Text.Length > 0 ? Visibility.Hidden : Visibility.Visible;
            reset.Visibility = search.Text.Length > 0 ? Visibility.Visible : Visibility.Hidden;
            double extent = 0;
            for (int i = 0; i < options.Length; i++) {
                Project project = options[i];
                bool exists = current.Contains(project.key);
                string name = privacy ? "项目 " + (i+1) : exists ? project.label : "已保存的项目 " + (i+1);
                string hint = !exists ? "暂无会话" : privacy ? "" : project.hint;
                if ((name + " " + hint).IndexOf(query, StringComparison.OrdinalIgnoreCase) < 0) continue;
                if (exists) shown.Add(project.key);
                double h = String.IsNullOrEmpty(hint) ? 45 : 56;
                var row = new Grid { Height=h };
                if (extent > 0) Put(row,Box(Line,0),47,0,width-61,1);
                var check = Box("#0878EB",10,Glyphs.Icon("check",15,"#FFFFFF"));
                var ring = Box(Paper,10);
                ring.BorderBrush = B(dark ? "#717580" : "#B8BEC9");
                ring.BorderThickness = new Thickness(1.3);
                Put(row,ring,14,(h-20)/2,20,20);
                Put(row,check,14,(h-20)/2,20,20);
                var labels = new StackPanel { VerticalAlignment=VerticalAlignment.Center,
                    Margin=new Thickness(47,0,84,0) };
                labels.Children.Add(Text(name,14,Ink));
                if (!String.IsNullOrEmpty(hint)) labels.Children.Add(Text(hint,11,Sub));
                row.Children.Add(labels);
                var count = Text("共 " + project.count + " 条",12,Sub);
                count.TextAlignment = TextAlignment.Right;
                count.Margin = new Thickness(width-82,0,15,0);
                row.Children.Add(count);
                var select = Tap(row, name, () => {
                    edited=true;
                    if (all) { all=false; draft.Clear(); }
                    if (!draft.Add(project.key)) draft.Remove(project.key);
                    render();
                },10);
                select.ToolTip = privacy || String.IsNullOrEmpty(hint) ? name : name + "\n" + hint;
                markers.Add(() => {
                    bool picked = !all && draft.Contains(project.key);
                    check.Opacity = picked ? 1 : 0;
                    AutomationProperties.SetName(select, name + (picked ? "，已选中" : "，未选中"));
                });
                extent += h;
                list.Children.Add(select);
            }
            if (extent == 0) {
                var empty = center(options.Length == 0 ? "暂无可选项目" : "没有匹配的项目",Sub);
                list.Children.Add(new Border { Child=empty, Height=82 });
                extent = 82;
            }
            card.Height = Math.Min(listHeight,extent);
            card.Clip = new RectangleGeometry(new Rect(0,0,width,card.Height),15,15);
            scroll.ScrollToTop();
            render();
        };
        search.TextChanged += (s,e) => {edited=true;rebuild();};
        rebuild();
    }
}
