using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

partial class PuppyWindow {
    const int PinnedSection=4;
    readonly List<string> pins=new List<string>();
    Grid browseHeader, searchHeader;
    TextBox sessionSearch;
    Row[] results=new Row[0];

    void BuildSearch(Grid header){
        browseHeader=header;
        searchHeader=new Grid{Visibility=Visibility.Collapsed};
        Put(panel,searchHeader,0,0,W-58,68);
        var field=new Grid();
        Put(field,Glyphs.Icon("search",17,Sub),12,9,17,17);
        var prompt=Text(privacy?"搜索会话编号或项目编号":"搜索会话、项目或来源",13,Sub);
        prompt.Margin=new Thickness(37,0,38,0);
        prompt.IsHitTestVisible=false;
        field.Children.Add(prompt);
        sessionSearch=new TextBox{
            Background=Brushes.Transparent, BorderThickness=new Thickness(0), Foreground=B(Ink),
            CaretBrush=B(Blue), FontFamily=Face, FontSize=13, MaxLength=120,
            VerticalContentAlignment=VerticalAlignment.Center, Margin=new Thickness(35,0,36,0)
        };
        AutomationProperties.SetName(sessionSearch,prompt.Text);
        field.Children.Add(sessionSearch);
        var clear=Tap(Glyphs.Icon("close",14,Sub),"清空会话搜索",()=>{
            sessionSearch.Clear(); sessionSearch.Focus();
        });
        clear.Visibility=Visibility.Hidden;
        Put(field,clear,260,4,27,27);
        var bar=Box(Paper,14,field);
        bar.BorderThickness=new Thickness(1);
        bar.BorderBrush=B(Blue);
        Put(searchHeader,bar,16,16,294,36);
        var cancel=Text("取消",13,Blue,true);
        cancel.TextAlignment=TextAlignment.Center;
        Put(searchHeader,Tap(cancel,"退出搜索  Esc",EndSearch),314,17,50,34);
        sessionSearch.TextChanged+=(s,e)=>{
            bool empty=sessionSearch.Text.Length==0;
            prompt.Visibility=empty?Visibility.Visible:Visibility.Hidden;
            clear.Visibility=empty?Visibility.Hidden:Visibility.Visible;
            Filter(selectedTab);
        };
    }
    void StartSearch(){
        if(compact || sheet!=null)return;
        browseHeader.Visibility=Visibility.Hidden;
        searchHeader.Visibility=Visibility.Visible;
        sessionSearch.Focus();
        sessionSearch.SelectAll();
    }
    void EndSearch(){
        if(searchHeader.Visibility!=Visibility.Visible)return;
        searchHeader.Visibility=Visibility.Collapsed;
        browseHeader.Visibility=Visibility.Visible;
        sessionSearch.Clear();
    }
    Row[] SearchRows(){
        string query=sessionSearch.Text.Trim();
        if(query.Length==0)return packet.rows;
        // In privacy mode only the aliases that appear on screen are searchable.
        string providerQuery=query.Replace(" ","");
        return packet.rows.Where(r=>(!privacy && (r.provider.Replace(" ","").IndexOf(providerQuery,StringComparison.OrdinalIgnoreCase)>=0 ||
            r.Client.Replace(" ","").IndexOf(providerQuery,StringComparison.OrdinalIgnoreCase)>=0)) ||
            RowName(r).IndexOf(query,StringComparison.OrdinalIgnoreCase)>=0 ||
            ProjectName(r).IndexOf(query,StringComparison.OrdinalIgnoreCase)>=0).ToArray();
    }
    IEnumerable<IGrouping<int,Row>> ListGroups(){
        if(pins.Count==0)return results.GroupBy(r=>r.group);
        // Reuse the ordinary tab sections and render each visible pin only once.
        var byId=results.ToDictionary(r=>r.id);
        var top=new List<Row>();
        foreach(string id in pins){
            Row row;
            if(!byId.TryGetValue(id,out row))continue;
            byId.Remove(id);
            if(selectedTab==0 || row.group==selectedTab)top.Add(row);
        }
        return top.GroupBy(r=>PinnedSection)
            .Concat(results.Where(r=>byId.ContainsKey(r.id)).GroupBy(r=>r.group));
    }
    void TogglePin(string id){
        if(!packet.rows.Any(r=>r.id==id))return;
        bool adding=!pins.Remove(id);
        if(adding)pins.Insert(0,id);
        SaveLook();
        RenderList(false);
        if(adding){
            list.BeginAnimation(ScrollPosition,null);
            list.ScrollToTop();
        }
    }
    Grid WithPin(Grid line,Row row,string hint){
        var cell=new Grid();
        var open=Tap(line,hint,()=>Activate(row),15);
        cell.Children.Add(open);
        bool pinned=pins.Contains(row.id);
        string command=pinned?"取消置顶":"置顶会话";
        var mark=Glyphs.Icon("pin",15,pinned?Blue:Quiet);
        var spot=Box(pinned?(dark?"#263E5A":"#E9F3FF"):"#00000000",10,mark);
        var pin=Tap(spot,command+" · "+RowName(row),()=>TogglePin(row.id),10);
        Put(cell,pin,W-32-39,20,28,28);
        cell.ContextMenuOpening+=(s,e)=>{
            e.Handled=true;
            var menu=new ContextMenu{PlacementTarget=cell};
            var action=new MenuItem{Header=command,Icon=Glyphs.Icon("pin",15,"#0878EB")};
            action.Click+=(sender,args)=>TogglePin(row.id);
            menu.Items.Add(action);
            menu.IsOpen=true;
        };
        return cell;
    }
}
