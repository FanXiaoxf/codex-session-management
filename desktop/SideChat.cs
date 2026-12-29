using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;

partial class PuppyWindow {
    string sideRequest, sideJumpId;
    CancellationTokenSource sideWait;
    int sideFoldGeneration;
    Alert[] sideAlertsAtClick;

    void BeginSideChat(Row row){
        sideRequest=row.token;
        sideJumpId=Guid.NewGuid().ToString("N");
        sideFoldGeneration=generation;
        sideAlertsAtClick=row.status=="本轮结束"?packet.alerts:null;
    }

    bool CurrentSideChat(Packet request){
        return sideRequest!=null && sideRequest==request.token && sideJumpId==request.jump_id;
    }

    void CancelSideChat(){
        sideRequest=sideJumpId=null;
        sideAlertsAtClick=null;
        if(sideWait!=null)sideWait.Cancel();
        sideWait=null;
    }

    // The parent URI was accepted. Hide existing cards locally, without acknowledging
    // the side chat or suppressing new alerts that arrived after the click.
    void SideChatLaunched(Packet request){
        var alerts=sideAlertsAtClick;
        sideAlertsAtClick=null;
        if(alerts==null || !CurrentSideChat(request) || sideFoldGeneration!=generation ||
           background || quitting || dragging || sheet!=null)return;
        foldedAlerts.UnionWith(alerts.Select(a=>a.token));
        RenderIsland();
        Toggle(true);
    }

    // Only a deliberate click in the normal Windows client can start this.
    // The bridge has already rechecked the child and opened its parent.
    async void OpenSideChat(Packet request){
        SideChatLaunched(request);
        using(var stop=new CancellationTokenSource()){
            sideWait=stop;
            bool selected=false;
            try {
                var token=stop.Token;
                var work=Task.Run(()=>SideChatPanel.Show(request,token),token);
                if(await Task.WhenAny(work,Task.Delay(7500,token))==work)selected=await work;
            } catch(Exception) {
                // A window may close or the accessibility provider may go away.
            } finally {
                stop.Cancel();
            }
            if(sideWait!=stop)return;
            sideWait=null;
            FinishSideChat(request,selected);
        }
    }

    void FinishSideChat(Packet request,bool selected){
        if(!CurrentSideChat(request))return;
        sideRequest=sideJumpId=null;
        if(!selected){
            if(!background && !compact)Toast("已请求打开主会话。请在「摘要 → 侧边聊天」中选择对应的聊天。",false);
            return;
        }
        Send(new {op="side_opened",id=request.id,token=request.token,jump_id=request.jump_id});
    }
}

// Codex's external thread URI only opens a main view. Its native Summary
// command also lists saved side chats that no longer have an open tab.
static class SideChatPanel {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window,out int pid);

    static bool DesktopWindow(IntPtr handle){
        int pid;
        if(handle==IntPtr.Zero || GetWindowThreadProcessId(handle,out pid)==0)return false;
        using(var p=Process.GetProcessById(pid)){
            if(!String.Equals(p.ProcessName,"ChatGPT",StringComparison.OrdinalIgnoreCase) &&
               !String.Equals(p.ProcessName,"Codex",StringComparison.OrdinalIgnoreCase))return false;
            return Regex.IsMatch(p.MainModule.FileName,@"\\OpenAI\.Codex_[^\\]+\\app\\(?:ChatGPT|Codex)\.exe$",
                RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        }
    }

    internal class Item {
        public string Name;
        public ControlType Type;
        public bool? Active;
        public bool Expandable, GroupHeader;
        public Rect Bounds;
        public AutomationElement Element;
        public Item Section;
    }
    static readonly Regex section=new Regex(@"^(?:侧边聊天|側邊聊天|Side chats)(?:\s*[·(（]?\s*\d+[)）]?)?$");
    static readonly Regex more=new Regex(@"^(?:再显示\s*\d+\s*个|再顯示\s*\d+\s*個|Show [\d,]+ more)$");
    static string Clean(string s){return Regex.Replace(s??"",@"\s+"," ").Trim();}
    static Item Unique(IEnumerable<Item> items){
        var hits=items.Take(2).ToArray();
        return hits.Length==1?hits[0]:null;
    }
    static bool Summary(Item x){
        return x.Type==ControlType.Button && (x.Name=="摘要" || x.Name=="Summary");
    }
    static bool SameHeader(Item a,Item b){
        return !a.Bounds.IsEmpty && !b.Bounds.IsEmpty && a.Bounds.Bottom>=b.Bounds.Top &&
            a.Bounds.Top<=b.Bounds.Bottom && a.Bounds.Left<b.Bounds.Left;
    }

    // The window's flat button order also includes other panes. Restrict matches
    // to the accessible section containing the heading and its list, never the
    // whole document. A provider that exposes no such boundary is ambiguous.
    static void ScopeButtons(List<Item> items,string title){
        var heading=Unique(items.Where(x=>x.Type==ControlType.Button && section.IsMatch(x.Name)));
        if(heading==null || heading.Active==false)return;
        var choices=items.Where(x=>x.Type==ControlType.Button && (x.Name==title || more.IsMatch(x.Name))).ToList();
        // A collapsed section may be an ordinary button in an accessible group.
        // A number in the name alone is also common on unrelated sidebar buttons.
        var buttonFilter=new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Button);
        var h=heading.Bounds;
        var scope=heading.Element;
        for(int i=0;i<4;i++){
            scope=TreeWalker.RawViewWalker.GetParent(scope);
            if(scope==null)return;
            var type=scope.Current.ControlType;
            if(type==ControlType.Document || type==ControlType.Window)return;
            var bounds=scope.Current.BoundingRectangle;
            if(bounds.IsEmpty)continue;
            if(bounds.Top<h.Top-h.Height)return;
            if(type==ControlType.Group && heading.Active==null){
                var first=scope.FindFirst(TreeScope.Descendants,buttonFilter);
                heading.GroupHeader=first!=null && Automation.Compare(first,heading.Element);
            }
            if(bounds.Bottom<h.Bottom+h.Height/2)continue;
            if(choices.Count==0)return;
            var buttons=scope.FindAll(TreeScope.Descendants,buttonFilter);
            foreach(var item in choices){
                var b=item.Bounds;
                if(b.Top<h.Bottom-1 || b.Left>=h.Right || b.Right<=h.Left)continue;
                if(buttons.Cast<AutomationElement>().Any(x=>Automation.Compare(x,item.Element)))
                    item.Section=heading;
            }
            return;
        }
    }

    // Keep the selection rules independent of the provider so they can be
    // exercised with synthetic controls, including stale and ambiguous views.
    internal sealed class Plan {
        readonly string parent, title;
        readonly bool restored;
        internal bool Done, Failed;
        bool openedSummary;
        Item restoredTab;
        Item[] outside=new Item[0];
        readonly HashSet<string> tried=new HashSet<string>();

        internal Plan(Packet p){
            parent=Clean(p.parent_title);
            title=Clean(p.side_title);
            restored=p.side_visible;
        }
        Item Once(string step,Item item){
            return item!=null && tried.Add(step)?item:null;
        }
        internal Item Next(List<Item> items){
            if(Done || Failed || parent.Length==0)return null;
            var previous=restoredTab;
            restoredTab=null;
            var summary=Unique(items.Where(s=>Summary(s) && items.Any(x=>x.Name==parent && SameHeader(x,s))));
            if(summary==null)return null;
            if(title.Length==0){Failed=true;return null;}
            var tabs=items.Where(x=>x.Type==ControlType.TabItem && x.Name==title).ToList();
            if(tabs.Count>1){Failed=true;return null;}
            if(tabs.Count==1){
                if(tabs[0].Active==true){
                    // A matching selected tab can belong to the previous page.
                    // Require our own selection or a verified stored route plus
                    // two consecutive observations of the same selected tab.
                    if(!tried.Contains("tab") && !tried.Contains("item")){
                        if(!restored)return null;
                        restoredTab=tabs[0];
                        if(previous==null || previous.Element==null || restoredTab.Element==null ||
                           !Automation.Compare(previous.Element,restoredTab.Element))return null;
                    }
                    Done=true;
                    if(openedSummary && summary.Active==true)return summary;
                    return null;
                }
                return Once("tab",tabs[0]);
            }
            // A stored tab can arrive a little after the parent header. It
            // is only a hint, never proof that the tab is selected now.
            if(restored && tried.Add("restore"))return null;
            var buttons=items.Where(x=>x.Type==ControlType.Button).ToList();
            var headings=buttons.Where(x=>section.IsMatch(x.Name)).ToArray();
            // When Summary is closed, every matching label is outside its list.
            // Wait for the next view instead of activating such a button.
            if(summary.Active==false || (summary.Active==null && headings.Length==0)){
                var open=Once("summary",summary);
                if(open!=null){
                    openedSummary=true;
                    outside=headings;
                }
                return open;
            }
            if(headings.Length!=1)return null;
            var heading=headings[0];
            if(outside.Any(x=>x==heading || (x.Element!=null && heading.Element!=null &&
                Automation.Compare(x.Element,heading.Element))))return null;
            if(heading.Active==false)return heading.Expandable?Once("expand",heading):null;
            var group=buttons.Skip(buttons.IndexOf(heading)+1).TakeWhile(x=>!x.Expandable)
                .Where(x=>x.Section==heading).ToList();
            if(group.Count==0 && heading.Active==null && heading.GroupHeader &&
               (openedSummary || summary.Active==true) && Regex.IsMatch(heading.Name,@"\d"))
                return Once("expand",heading);
            // Archive is a separate button in each list item. Never invoke it
            // even if a conversation is named after the action.
            if(title=="归档聊天" || title=="封存聊天" || title=="Archive chat" || more.IsMatch(title)
                || title=="Show less" || title=="收起" || title=="显示更少"){
                Failed=true;return null;
            }
            var target=group.Where(x=>x.Name==title).ToList();
            if(target.Count>1){Failed=true;return null;}
            if(target.Count==1)return Once("item",target[0]);
            var next=Unique(group.Where(x=>more.IsMatch(x.Name)));
            return next==null?null:Once("more:"+next.Name,next);
        }
    }

    internal static List<Item> Read(IntPtr window,Packet request){
        var root=AutomationElement.FromHandle(window);
        var filter=new OrCondition(
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.Button),
            new PropertyCondition(AutomationElement.ControlTypeProperty,ControlType.TabItem),
            new PropertyCondition(AutomationElement.NameProperty,request.parent_title));
        var cache=new CacheRequest();
        cache.Add(AutomationElement.NameProperty);
        cache.Add(AutomationElement.ControlTypeProperty);
        cache.Add(AutomationElement.BoundingRectangleProperty);
        cache.Add(AutomationElement.IsEnabledProperty);
        cache.Add(AutomationElement.IsOffscreenProperty);
        cache.Add(AutomationElement.IsExpandCollapsePatternAvailableProperty);
        var items=new List<Item>();
        using(cache.Activate()){
            foreach(AutomationElement element in root.FindAll(TreeScope.Descendants,filter)){
                var c=element.Cached;
                if(!c.IsEnabled || c.IsOffscreen || c.BoundingRectangle.IsEmpty)continue;
                var x=new Item{Name=Clean(c.Name),Type=c.ControlType,Element=element,Bounds=c.BoundingRectangle,
                    Expandable=(bool)element.GetCachedPropertyValue(AutomationElement.IsExpandCollapsePatternAvailableProperty)};
                object pattern;
                if(x.Type==ControlType.TabItem){
                    if(!element.TryGetCurrentPattern(SelectionItemPattern.Pattern,out pattern))continue;
                    var tab=((SelectionItemPattern)pattern).Current;
                    var owner=tab.SelectionContainer;
                    if(owner==null || !new[]{"聊天选项卡","聊天索引標籤","Chat tabs"}.Contains(owner.Current.Name))continue;
                    x.Active=tab.IsSelected;
                }
                else if(Summary(x) && element.TryGetCurrentPattern(TogglePattern.Pattern,out pattern))
                    x.Active=((TogglePattern)pattern).Current.ToggleState==ToggleState.On;
                else if(section.IsMatch(x.Name) && element.TryGetCurrentPattern(ExpandCollapsePattern.Pattern,out pattern))
                    x.Active=((ExpandCollapsePattern)pattern).Current.ExpandCollapseState==ExpandCollapseState.Expanded;
                items.Add(x);
            }
        }
        ScopeButtons(items,Clean(request.side_title));
        return items;
    }

    internal static bool Invoke(Item item){
        var el=item.Element;
        object pattern;
        if(item.Type==ControlType.TabItem && el.TryGetCurrentPattern(SelectionItemPattern.Pattern,out pattern))
            ((SelectionItemPattern)pattern).Select();
        else if(section.IsMatch(item.Name) && el.TryGetCurrentPattern(ExpandCollapsePattern.Pattern,out pattern))
            ((ExpandCollapsePattern)pattern).Expand();
        else if(Summary(item) && el.TryGetCurrentPattern(TogglePattern.Pattern,out pattern))
            ((TogglePattern)pattern).Toggle();
        else if(el.TryGetCurrentPattern(InvokePattern.Pattern,out pattern))
            ((InvokePattern)pattern).Invoke();
        else return false;
        return true;
    }

    internal static bool Show(Packet request,CancellationToken cancel){
        var plan=new Plan(request);
        var start=Stopwatch.StartNew();
        IntPtr target=IntPtr.Zero;
        while(!cancel.IsCancellationRequested && start.ElapsedMilliseconds<7000){
            Thread.Sleep(200);
            var window=GetForegroundWindow();
            if(target!=IntPtr.Zero && window!=target)return false;
            if(target==IntPtr.Zero){
                if(!DesktopWindow(window))continue;
                target=window;
            }
            List<Item> view;
            try {view=Read(target,request);}
            catch(ElementNotAvailableException) {continue;} // React is replacing the view.
            var item=plan.Next(view);
            if(cancel.IsCancellationRequested || target!=GetForegroundWindow())return false;
            // Abort on a stale action. A planned click is not a successful click.
            if(item!=null && !Invoke(item))return false;
            if(plan.Done || plan.Failed)return plan.Done;
        }
        return false;
    }
}
