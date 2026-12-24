using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.LogicalTree;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowRunConfigurationEditor
{
    private static TextBlock Note(string text)=>PacerPolishTheme.TextBlock(text,PacerPolishTheme.HintSize,PacerPolishTheme.Mute);
    private static TextBlock Heading(string text)
    {
        var heading=PacerPolishTheme.TextBlock(text,PacerPolishTheme.SectionSize);
        heading.FontWeight=FontWeight.SemiBold;
        return heading;
    }
    private static Border SettingsCard(string name,Control body)
    {
        var card=PacerPolishTheme.Card(body,16);
        card.Name=name;
        return card;
    }

    private readonly List<Action> refreshDirtyIndicators = new();
    private readonly List<Border> dirtyFieldDots = new();

    private void RefreshDirtyIndicators()
    {
        if(building)return;
        foreach(var refresh in refreshDirtyIndicators)refresh();
    }

    // Resolve through the actual draft owner, including downstream career and
    // cut budget owners. Graph nodes are matched by ID rather than array index.
    private JToken? BaselineFor(JToken? owner)
    {
        if(owner==document)return visualBaseline;
        if(owner?.Parent is JProperty property)
            return (BaselineFor(property.Parent) as JObject)?[property.Name];
        if(owner is JObject node && owner.Parent is JArray array && node["id"] is JToken id)
            return (BaselineFor(array) as JArray)?.OfType<JObject>().FirstOrDefault(n=>JToken.DeepEquals(n["id"],id));
        return null;
    }

    private static string NormalizeScalarDisplay(JToken? token,string fallback="未设/沿用") =>
        token==null||token.Type==JTokenType.Null||string.IsNullOrWhiteSpace(token.ToString())?fallback:
        token.Type==JTokenType.Boolean?BoolDisplay((bool)token):token.ToString();
    private static string BoolDisplay(bool value)=>value?"开":"关";
    private static string NumberDisplay(decimal? value)=>value?.ToString("G29",CultureInfo.InvariantCulture)??"未设/沿用";
    private static string TextDisplay(string? text,bool integer=false,bool floating=false)
    {
        var raw=(text??"").Trim();
        if(raw.Length==0)return "未设/沿用";
        if(integer&&int.TryParse(raw,NumberStyles.Integer,CultureInfo.InvariantCulture,out var iv))
            return iv.ToString(CultureInfo.InvariantCulture);
        if(floating&&double.TryParse(raw,NumberStyles.Float,CultureInfo.InvariantCulture,out var dv)&&double.IsFinite(dv))
            return dv.ToString("R",CultureInfo.InvariantCulture);
        return raw;
    }

    private sealed record DirtyComparison(Func<bool> IsDirty,Func<string> Tooltip);
    private static DirtyComparison ScalarDirty(string saved,Func<string> read,Func<bool>? active=null,Func<string,string,bool>? equals=null) =>
        new(()=> (active?.Invoke()??true)&&!(equals?.Invoke(saved,read())??saved==read()),()=> $"未保存修改：已保存「{saved}」 → 当前「{read()}」");
    private static DirtyComparison BoolDirty(bool saved,CheckBox field,Func<bool>? active=null) =>
        ScalarDirty(BoolDisplay(saved),()=>BoolDisplay(field.IsChecked==true),active);
    private static bool SameFloat(string saved,string current) =>
        saved==current||double.TryParse(saved,NumberStyles.Float,CultureInfo.InvariantCulture,out var oldValue)&&
        double.TryParse(current,NumberStyles.Float,CultureInfo.InvariantCulture,out var newValue)&&
        double.IsFinite(oldValue)&&double.IsFinite(newValue)&&Math.Abs(oldValue-newValue)<1e-9;
    private static DirtyComparison TextDirty(JToken? saved,TextBox field,bool integer=false,bool floating=false,Func<bool>? active=null) =>
        ScalarDirty(TextDisplay(saved?.Type==JTokenType.Null?null:saved?.ToString(),integer,floating),
            ()=>TextDisplay(field.Text,integer,floating),active,floating?SameFloat:null);
    private static bool SameToken(JToken? saved,JToken? current) =>
        (saved==null||saved.Type==JTokenType.Null)&&(current==null||current.Type==JTokenType.Null)||JToken.DeepEquals(saved,current);
    private static DirtyComparison TokenDirty(JToken? saved,Func<JToken?> read) =>
        new(()=>!SameToken(saved,read()),()=> $"未保存修改：已保存「{NormalizeScalarDisplay(saved)}」 → 当前「{NormalizeScalarDisplay(read())}」");

    private DirtyComparison OptionDirty(JObject owner,string key)
    {
        var saved=(BaselineFor(owner) as JObject)?[key];
        // A missing L'Arc policy inherits the previous policy. An explicit null
        // chooses the new-run defaults, so those two states are distinct.
        if(key=="larc_policy"){
            string Display(JToken? policy)=>policy==null?"沿用原局或前一步":policy.Type==JTokenType.Null?"采用新建默认策略":NormalizeScalarDisplay(policy);
            return new(()=>!JToken.DeepEquals(saved,owner[key]),
                ()=> $"未保存修改：已保存「{Display(saved)}」 → 当前「{Display(owner[key])}」");
        }
        return TokenDirty(saved,()=>owner[key]);
    }
    private Func<int> DirtyOptionCount(JObject owner,string key)
    {
        var comparison=OptionDirty(owner,key);
        return ()=>comparison.IsDirty()?1:0;
    }

    // The dot is overlaid in the left gutter of its host. It never takes
    // layout space, so toggling it does not move the label or input.
    private const double DirtyGutterInset=12;
    private static Border CreateDirtyDot()
    {
        var dot=new Border{Width=7,Height=7,CornerRadius=new CornerRadius(3.5),IsVisible=false,
            HorizontalAlignment=HorizontalAlignment.Left,VerticalAlignment=VerticalAlignment.Center,
            Margin=new Thickness(-11,0,0,0)};
        PacerPolishTheme.Bind(dot,Border.BackgroundProperty,PacerPolishTheme.Warn);
        return dot;
    }

    // Keep the existing help text while dirty. Read it when the overlay is
    // applied, since callers can set or change tooltips after creating a row.
    private static Action<string?> DirtyTooltip(Control control)
    {
        object? original=null;
        string? applied=null,lastTip=null;
        return tip=>{
            var current=ToolTip.GetTip(control);
            if(tip==null){
                if(applied!=null&&Equals(current,applied))ToolTip.SetTip(control,original);
                applied=lastTip=null;
                return;
            }
            if(applied!=null&&Equals(current,applied)&&lastTip==tip)return;
            if(applied==null||!Equals(current,applied))original=current;
            applied=original is string help&&!string.IsNullOrWhiteSpace(help)?tip+"\n"+help:tip;
            lastTip=tip;
            ToolTip.SetTip(control,applied);
        };
    }

    private Control WithDirtyDot(Control label,DirtyComparison? comparison,Control? input=null,Control? tooltipRow=null)
    {
        if(comparison==null)return label;
        var dot=CreateDirtyDot();
        dirtyFieldDots.Add(dot);
        var tooltips=new List<Action<string?>>{DirtyTooltip(dot),DirtyTooltip(label)};
        if(input!=null&&input!=label)tooltips.Add(DirtyTooltip(input));
        if(tooltipRow!=null)tooltips.Add(DirtyTooltip(tooltipRow));
        void Refresh()
        {
            var dirty=comparison.IsDirty();
            if(dot.IsVisible!=dirty){
                dot.IsVisible=dirty;
                if(input is TextBox or ComboBox or NumericUpDown)
                    input.Classes.Set("pacer-modified",dirty);
            }
            var tip=dirty?comparison.Tooltip():null;
            foreach(var update in tooltips)update(tip);
        }
        refreshDirtyIndicators.Add(Refresh);
        return new Panel{ClipToBounds=false,Children={label,dot}};
    }

    private Func<int> DirtyCountSince(int start)
    {
        var end=dirtyFieldDots.Count;
        return ()=> {
            var count=0;
            for(var i=start;i<end;i++)if(dirtyFieldDots[i].IsVisible)count++;
            return count;
        };
    }

    private static Border SubCard(Control child,double paddingH=16,double paddingV=12)
    {
        var card=new Border{Child=child,Padding=new Thickness(paddingH,paddingV),CornerRadius=new CornerRadius(10),
            BorderThickness=new Thickness(1)};
        PacerPolishTheme.Bind(card,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(card,Border.BorderBrushProperty,PacerPolishTheme.Line);
        return card;
    }

    private Control DirtySubCard(string title,Control child,Func<int> dirtyCount)
    {
        var dot=CreateDirtyDot();
        refreshDirtyIndicators.Add(()=>dot.IsVisible=dirtyCount()>0);
        var header=new Panel{ClipToBounds=false,Children={Heading(title),dot}};
        return SubCard(new StackPanel{Spacing=10,Children={header,child}});
    }

    // Ordinary option controls keep their original handlers and object bindings.
    // Only their visual presentation changes; each is parented exactly once.
    private Control SettingRow(string title,string description,Control value,DirtyComparison? dirty=null)
    {
        var label=PacerPolishTheme.TextBlock(title,PacerPolishTheme.BodySize);
        label.VerticalAlignment=VerticalAlignment.Center;
        var hint=Note(description);hint.VerticalAlignment=VerticalAlignment.Center;
        value.VerticalAlignment=VerticalAlignment.Center;
        value.HorizontalAlignment=HorizontalAlignment.Right;
        if(value is ComboBox or TextBox or NumericUpDown){
            value.Height=36;
            value.MinHeight=36;
        }
        if(value is ComboBox)value.MaxWidth=320;
        if(value is TemplatedControl editor){
            PacerPolishTheme.Bind(editor,TemplatedControl.BackgroundProperty,PacerPolishTheme.Panel2);
            PacerPolishTheme.Bind(editor,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
            if(dirty==null)PacerPolishTheme.Bind(editor,TemplatedControl.BorderBrushProperty,PacerPolishTheme.Line);
            else editor.Classes.Add("pacer-setting-row");
        }
        var row=new Grid{ColumnDefinitions=new("165,*,Auto"),ColumnSpacing=12,RowSpacing=4,MinHeight=36};
        ToolTip.SetTip(row,description);
        if(dirty!=null){
            ToolTip.SetTip(label,description);
            if(ToolTip.GetTip(value)==null)ToolTip.SetTip(value,description);
        }
        row.Children.Add(WithDirtyDot(label,dirty,value,row));Grid.SetColumn(hint,1);row.Children.Add(hint);
        Grid.SetColumn(value,2);row.Children.Add(value);
        bool? wasNarrow=null;
        row.SizeChanged+=(_,_)=>{
            var width=row.Bounds.Width;if(width<=0)return;
            var narrow=PacerLayoutGuard.NextNarrow(width,650,wasNarrow,24);
            if(wasNarrow==narrow)return;wasNarrow=narrow;
            row.ColumnDefinitions=new(narrow?"*,Auto":"165,*,Auto");
            row.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
            Grid.SetColumn(hint,narrow?0:1);Grid.SetRow(hint,narrow?1:0);
            Grid.SetColumn(value,narrow?1:2);Grid.SetRowSpan(value,narrow?2:1);
        };
        var divider=new Border{BorderThickness=new Thickness(0,0,0,1),Padding=new Thickness(3,10,3,10),Child=row};
        PacerPolishTheme.Bind(divider,Border.BorderBrushProperty,PacerPolishTheme.Line);
        return divider;
    }
    private Control CommonGroup(string name,string title,Func<string> summary,Control content,string? description=null,Func<int>? dirtyCount=null,bool expanded=false,bool exactCount=true)
    {
        description??=title switch {"人工交接"=>"到指定回合暂停，交给你手动操作","失败重赛"=>"比赛失利时使用已有闹钟重赛","策略版本"=>"选择当前培养步骤的策略",_=>"查看并调整当前设置"};
        var label=PacerPolishTheme.TextBlock(title,PacerPolishTheme.BodySize);
        label.FontWeight=FontWeight.SemiBold;
        var dot=CreateDirtyDot();
        // Suki's Basic toggle has 11px left padding, so the title gutter dot stays inside the clipped header.
        var titleRow=new Panel{ClipToBounds=false,Children={label,dot}};
        var hint=Note(description);
        var left=new StackPanel{Spacing=3,VerticalAlignment=VerticalAlignment.Center,Children={titleRow,hint}};
        var value=PacerPolishTheme.TextBlock("",PacerPolishTheme.HintSize,PacerPolishTheme.Sub);
        value.Name=name+"Summary";value.TextWrapping=TextWrapping.NoWrap;value.TextTrimming=TextTrimming.CharacterEllipsis;value.MaxWidth=260;
        value.VerticalAlignment=VerticalAlignment.Center;
        var badgeText=PacerPolishTheme.TextBlock("",PacerPolishTheme.HintSize,PacerPolishTheme.Warn);
        badgeText.TextWrapping=TextWrapping.NoWrap;
        var badge=new Border{Child=badgeText,CornerRadius=new CornerRadius(9),Padding=new Thickness(7,2),IsVisible=false};
        PacerPolishTheme.Bind(badge,Border.BackgroundProperty,PacerPolishTheme.WarnSoft);
        var right=new StackPanel{Orientation=Orientation.Horizontal,Spacing=8,VerticalAlignment=VerticalAlignment.Center,
            HorizontalAlignment=HorizontalAlignment.Right,Children={badge,value}};
        var arrow=PacerPolishTheme.TextBlock(expanded?"⌄":"›",20,PacerPolishTheme.Mute);
        arrow.VerticalAlignment=VerticalAlignment.Center;
        void Refresh(){value.Text=summary();ToolTip.SetTip(value,value.Text);}refreshSummaries.Add(Refresh);Refresh();
        var header=new Grid{ColumnDefinitions=new("*,Auto,16"),ColumnSpacing=10,RowSpacing=6,MinHeight=36,HorizontalAlignment=HorizontalAlignment.Stretch};
        header.Children.Add(left);Grid.SetColumn(right,1);header.Children.Add(right);
        Grid.SetColumn(arrow,2);header.Children.Add(arrow);
        ToolTip.SetTip(header,description+" · "+summary());
        bool? wasNarrow=null;
        header.SizeChanged+=(_,_)=>{
            var width=header.Bounds.Width;if(width<=0)return;
            var narrow=PacerLayoutGuard.NextNarrow(width,650,wasNarrow,24);
            var maximumValueWidth=narrow?Math.Max(0,width-135):Math.Max(110,width*.36-65);
            if(PacerLayoutGuard.ChangedBeyond(maximumValueWidth,value.MaxWidth,2.0))value.MaxWidth=maximumValueWidth;
            if(narrow==wasNarrow)return;wasNarrow=narrow;
            header.ColumnDefinitions=new(narrow?"*,16":"*,Auto,16");
            header.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
            Grid.SetColumn(right,narrow?0:1);Grid.SetRow(right,narrow?1:0);
            right.HorizontalAlignment=narrow?HorizontalAlignment.Left:HorizontalAlignment.Right;
            Grid.SetColumn(arrow,narrow?1:2);
            Grid.SetRowSpan(arrow,narrow?2:1);
        };
        var expander=SettingsExpander(name,header,content,expanded,customArrow:true,gutter:true);
        void RefreshGroupDirty(){
            var count=dirtyCount?.Invoke()??0;
            dot.IsVisible=count>0;
            badge.IsVisible=count>0&&!expander.IsExpanded;
            badgeText.Text=count>0?(exactCount?$"{count} 处已改":"已修改"):"";
        }
        if(dirtyCount!=null)refreshDirtyIndicators.Add(RefreshGroupDirty);
        expander.PropertyChanged+=(_,change)=>{
            if(change.Property!=Expander.IsExpandedProperty)return;
            arrow.Text=expander.IsExpanded?"⌄":"›";
            // The title dot stays visible while the detailed fields are open.
            RefreshGroupDirty();
        };
        PacerPolishTheme.Bind(expander,Expander.BackgroundProperty,PacerPolishTheme.Panel);
        return expander;
    }
    private static Expander SettingsExpander(string name,object header,Control content,bool expanded=false,bool customArrow=false,bool gutter=false)
    {
        // Suki clips the expander body at PART_InnerBorder. A gutter inset keeps
        // field-level dirty dots visible and aligns the body with the header text.
        if(gutter)content=new Border{Padding=new Thickness(DirtyGutterInset,0,0,0),Child=content};
        var expander=new Expander{Name=name,Header=header,Content=content,IsExpanded=expanded,
            HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Stretch};
        expander.TemplateApplied+=(_,args)=> {
            // Suki overlays the header and content with a fixed 48px offset.
            // Reserve the actual header height, including theme padding and divider.
            if(args.NameScope.Find<Control>("PART_ToggleTransform") is not { } frame ||
                args.NameScope.Find<Control>("PART_ContentExpand") is not { } presenter ||
                args.NameScope.Find<ToggleButton>("PART_ToggleButton") is not { } toggle)return;
            var icon=args.NameScope.Find<Control>("PART_Icon");
            if(customArrow){
                if(icon!=null)icon.IsVisible=false;
                toggle.HorizontalAlignment=HorizontalAlignment.Stretch;
                toggle.HorizontalContentAlignment=HorizontalAlignment.Stretch;
                frame.HorizontalAlignment=HorizontalAlignment.Stretch;
            }
            double lastHeaderH=-1, lastMaxW=-1;
            void ReflowHeader() {
                if(frame.Bounds.Height>0) {
                    var targetTop=Math.Ceiling(frame.Bounds.Height)+6;
                    if(PacerLayoutGuard.ChangedBeyond(targetTop,lastHeaderH,2.0)) {
                        lastHeaderH=targetTop;
                        presenter.Margin=new Thickness(0,targetTop,0,0);
                    }
                }
                if(header is not Grid row)return;
                // Suki's header presenter measures to the content's desired
                // width. A MaxWidth alone leaves a compact row on the left;
                // explicitly fill the expander's arranged width for these
                // settings rows, reserving the host padding and borders.
                var available=customArrow?Math.Max(0,expander.Bounds.Width-expander.Padding.Left-expander.Padding.Right-24):toggle.Bounds.Width;
                if(available<=0)return;
                var reserved=toggle.Padding.Left+toggle.Padding.Right+(customArrow?0:Math.Max(20,icon?.DesiredSize.Width??0));
                var targetMaxW=Math.Max(available>=160?160:1,Math.Floor(available-reserved));
                if(PacerLayoutGuard.ChangedBeyond(targetMaxW,lastMaxW,2.0)) {
                    lastMaxW=targetMaxW;
                    row.MaxWidth=targetMaxW;
                    if(customArrow)row.Width=targetMaxW;
                }
            }
            frame.SizeChanged+=(_,_)=>ReflowHeader();
            toggle.SizeChanged+=(_,_)=>ReflowHeader();
            if(customArrow)expander.SizeChanged+=(_,_)=>ReflowHeader();
            ReflowHeader();
        };
        return expander;
    }
    private Expander Section(string name,string label,Control content,bool gutter=false)=>SettingsExpander(name,label,content,section!=null&&section!="ordinary",gutter:gutter);
    private static IEnumerable<Control> Descendants(Control root)
    {
        var pending=new Stack<Control>();var seen=new HashSet<Control>();pending.Push(root);
        while(pending.Count>0) {
            var control=pending.Pop();if(!seen.Add(control))continue;yield return control;
            foreach(var logicalChild in control.GetLogicalChildren().OfType<Control>())pending.Push(logicalChild);
            if(control is Panel panel)foreach(var panelChild in panel.Children)pending.Push(panelChild);
            if(control is Decorator decorator&&decorator.Child is Control decorated)pending.Push(decorated);
            if(control is ContentControl owner&&owner.Content is Control content)pending.Push(content);
        }
    }
    private static void SetNamedScope(Control root,string replacement,Func<string,bool> matches)
    {foreach(var note in Descendants(root).OfType<TextBlock>().Where(n=>matches(n.Text??"")))note.Text=replacement;}
    private static void ObserveInputs(Control root,Action changed)
    {
        var seen=new HashSet<Control>();
        void Attach() {
            foreach(var control in Descendants(root)) {
                if(!seen.Add(control))continue;
                if(control is TextBox text)text.TextChanged+=(_,_)=>changed();
                if(control is ComboBox choice)choice.SelectionChanged+=(_,_)=>changed();
                if(control is CheckBox check)check.IsCheckedChanged+=(_,_)=>changed();
                if(control is NumericUpDown number)number.ValueChanged+=(_,_)=>changed();
                if(control is Button button)button.Click+=(_,_)=> {Attach();changed();};
            }
        }
        Attach();
    }
    private Control Text(JObject target,string key,string label,string prefix,bool settingRow=false,string? description=null,double width=120,string watermark="沿用保存值",bool compact=false)
    {
        var field=new TextBox{
            Name=prefix+key,
            Text=target[key]?.ToString(),
            Width=width,
            MinWidth=width,
            MaxWidth=width,
            Height=36,
            MinHeight=36,
            VerticalContentAlignment=VerticalAlignment.Center,
            Watermark=watermark
        };
        ScrollViewer.SetVerticalScrollBarVisibility(field,ScrollBarVisibility.Disabled);
        SukiUI.Theme.TextBoxExtensions.SetAddDeleteButton(field,false);
        var numericIntKey=key is "max_attempts" or "max_tp_items" or "max_carrots" or "borrow_card_id"
            or "borrow_min_level" or "max_actions" or "fallback_interval_turns";
        var numericFloatKey=key is "failure_limit";
        var textDirty=false;
        bool HasPendingValue()
        {
            // Legacy saves may store the displayed number as a string. Reading the
            // field or returning to its original text must not migrate its type.
            var raw=(field.Text??"").Trim();
            if(string.Equals((target[key]?.ToString()??"").Trim(),raw,StringComparison.Ordinal))return false;
            if(numericIntKey&&int.TryParse(raw,NumberStyles.Integer,CultureInfo.InvariantCulture,out var integer))
                return target[key]?.Type!=JTokenType.Integer||(int)target[key]! != integer;
            if(numericFloatKey&&double.TryParse(raw,NumberStyles.Float,CultureInfo.InvariantCulture,out var number)&&double.IsFinite(number))
                return !(target[key]?.Type is JTokenType.Integer or JTokenType.Float&&Math.Abs((double)target[key]! - number)<1e-9);
            return !(target[key]?.Type==JTokenType.String&&(string?)target[key]==raw||target[key]==null&&string.IsNullOrEmpty(raw));
        }
        polishPendingReaders.Add(()=>textDirty&&HasPendingValue()?new[]{key}:Array.Empty<string>());
        field.PropertyChanged+=(_,eventArgs)=>{if(!building&&eventArgs.Property==TextBox.TextProperty){textDirty=true;PendingChanged?.Invoke();}};
        void CommitText()
        {
            if(!textDirty)return;
            textDirty=false;
            if(!HasPendingValue())return;
            var raw=(field.Text??"").Trim();
            if(numericIntKey && int.TryParse(raw,NumberStyles.Integer,CultureInfo.InvariantCulture,out var iv))
            {
                if(target[key]?.Type==JTokenType.Integer && (int)target[key]! == iv)return;
                target[key]=new JValue(iv);Emit();return;
            }
            if(numericFloatKey && double.TryParse(raw,NumberStyles.Float,CultureInfo.InvariantCulture,out var dv) && double.IsFinite(dv))
            {
                if(target[key]?.Type is JTokenType.Integer or JTokenType.Float && Math.Abs((double)target[key]! - dv) < 1e-9)return;
                target[key]=Math.Abs(dv - Math.Truncate(dv)) < 1e-9 ? new JValue((long)Math.Truncate(dv)) : new JValue(dv);
                Emit();return;
            }
            if(target[key]?.Type==JTokenType.String && (string?)target[key]==raw)return;
            if(target[key]==null && string.IsNullOrEmpty(raw))return;
            target[key]=raw;Emit();
        }
        field.LostFocus+=(_,_)=>CommitText();
        handoffCommits.Add(()=>{CommitText();return true;});
        var comparison=TextDirty((BaselineFor(target) as JObject)?[key],field,numericIntKey,numericFloatKey);
        if(compact)return InlineChoice(label,field,comparison);
        return settingRow?SettingRow(label,description??(key=="borrow_min_level"?"符合借卡等级要求":"沿用保存值或填写新的数值"),field,comparison):Field(label,field,comparison,description);
    }
    private Control Pick(JObject target,string key,string label,string[] values,string prefix,bool compact=false)
    {
        var field=new ComboBox{Name=prefix+key,ItemsSource=values,SelectedIndex=Math.Clamp((int?)target[key]??0,0,values.Length-1),MinWidth=170,Height=36,MinHeight=36,VerticalContentAlignment=VerticalAlignment.Center};
        field.SelectionChanged+=(_,_)=> {if(field.SelectedIndex>=0){target[key]=field.SelectedIndex;Emit();}};
        var saved=Math.Clamp((int?)(BaselineFor(target) as JObject)?[key]??0,0,values.Length-1);
        if(compact){
            field.MinWidth=key=="support_deck"?126:90;
            field.Height=field.MinHeight=32;
            field.FontSize=13;
            return InlineChoice(label,field,ScalarDirty(values[saved],()=>field.SelectedIndex>=0?values[field.SelectedIndex]:"未设/沿用"));
        }
        return SettingRow(label,key=="support_deck"?"沿用游戏当前卡组或指定序号":"符合借卡突破要求",field,
            ScalarDirty(values[saved],()=>field.SelectedIndex>=0?values[field.SelectedIndex]:"未设/沿用"));
    }
    private Control Check(JObject target,string key,string label,string prefix)
    {
        var field=new CheckBox{Name=prefix+key,Content=label,IsChecked=(bool?)target[key]==true};field.IsCheckedChanged+=(_,_)=> {target[key]=field.IsChecked==true;Emit();};return WithDirtyDot(field,BoolDirty((bool?)(BaselineFor(target) as JObject)?[key]==true,field));
    }
    private Control Field(string label,Control field,DirtyComparison? dirty=null,string? description=null)
    {
        if(!double.IsNaN(field.Width))field.HorizontalAlignment=HorizontalAlignment.Left;
        var title=Note(label);
        if(description!=null){
            ToolTip.SetTip(title,description);
            if(ToolTip.GetTip(field)==null)ToolTip.SetTip(field,description);
        }
        return new StackPanel{Spacing=5,Margin=new Thickness(0,0,14,8),Children={WithDirtyDot(title,dirty,field),field}};
    }
}
