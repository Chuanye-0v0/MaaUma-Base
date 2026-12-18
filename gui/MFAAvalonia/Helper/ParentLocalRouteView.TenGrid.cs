using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Avalonia.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

using UmaCutPanel;
using Avalonia.Styling;

namespace MFAAvalonia.Helper;

public sealed partial class ParentLocalRouteView
{
    private static readonly string[] StartRanks=["G","F","E","D","C","B","A"];
    private static readonly string[] AllRanks=["G","F","E","D","C","B","A","S"];
    private static readonly int[] StarThresholds=[0,1,4,7,10];
    private sealed record AptitudeSpec(string FactorKey,string ProfileKey,string Label);
    private static readonly AptitudeSpec[] GridSpecs=
    [
        new("red:草地","turf","草地"), new("red:泥地","dirt","泥地"),
        new("red:短距离","short","短距离"), new("red:英里","mile","英里"),
        new("red:中距离","middle","中距离"), new("red:长距离","long","长距离"),
        new("red:领跑","nige","领跑"), new("red:跟前","senko","跟前"),
        new("red:居中","sashi","居中"), new("red:后追","oikomi","后追"),
    ];
    private readonly ComboBox targetVariant=new(){Name="LocalRouteTargetVariant",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly StackPanel tenGridSection=new(){Name="LocalRouteTenGrid",Spacing=6};
    private readonly TextBlock tenGridBudget=Note("当前不改开局适性（保持先天等级开局）。");
    private readonly Button lockNonGoals=new(){Name="LocalRouteLockNonGoals",Content="🔒 一键锁非目标(防污染)",FontSize=12};
    private readonly Button clearGoals=new(){Name="LocalRouteClearAptitudeGoals",Content="清空十格设置",FontSize=12};
    private readonly AptitudeCell[] cells;
    private readonly Dictionary<string,ToggleButton> chaseSToggles=new(StringComparer.Ordinal);
    private readonly TextBlock chaseSSummaryText=Note("局中追 S 目标（不占开局 6 槽名额；靠双亲+祖辈叠加红星在继承事件触发 S）。");
    private Choice[] redFactorChoices;

    private Control BuildChaseSBar()
    {
        var specs=new (string Key,string Id,string Label)[]
        {
            ("red:中距离","middle","中S"),("red:泥地","dirt","泥S"),("red:英里","mile","英S"),("red:长距离","long","长S"),("red:短距离","short","短S"),
            ("red:草地","turf","草S"),("red:领跑","nige","逃S"),("red:跟前","senko","先S"),("red:居中","sashi","差S"),("red:后追","oikomi","追S")
        };
        var row=new WrapPanel{VerticalAlignment=VerticalAlignment.Center};
        Styles.Add(new Style(x=>x.OfType<ToggleButton>().Class("parent-chase-s"))
        {
            Setters={new Setter(ToggleButton.ForegroundProperty,new DynamicResourceExtension(PacerPolishTheme.Text))}
        });
        Styles.Add(new Style(x=>x.OfType<ToggleButton>().Class("parent-chase-s").Not(s=>s.Class(":checked")).Not(s=>s.Class(":pointerover")).Not(s=>s.Class(":focus")))
        {
            Setters={
                new Setter(ToggleButton.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.Panel2)),
                new Setter(ToggleButton.BorderBrushProperty,new DynamicResourceExtension(PacerPolishTheme.Line))
            }
        });
        Styles.Add(new Style(x=>x.OfType<ToggleButton>().Class("parent-chase-s").Class(":checked"))
        {
            Setters={
                new Setter(ToggleButton.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.AccentSoft)),
                new Setter(ToggleButton.BorderBrushProperty,new DynamicResourceExtension(PacerPolishTheme.Accent)),
                new Setter(ToggleButton.FontWeightProperty,FontWeight.SemiBold)
            }
        });
        var title=Note("🎯 局中追 S 目标（不占开局 6 槽）：");
        title.FontWeight=FontWeight.SemiBold;title.Margin=new Thickness(0,2,8,4);title.VerticalAlignment=VerticalAlignment.Center;
        row.Children.Add(title);
        foreach(var s in specs)
        {
            var btn=new ToggleButton{Name="LocalRouteChaseS_"+s.Id,Content=s.Label,FontSize=13,Padding=new Thickness(10,5),MinHeight=32,BorderThickness=new Thickness(1),Margin=new Thickness(0,0,6,4),CornerRadius=new CornerRadius(6)};
            btn.Classes.Add("parent-chase-s");btn.IsCheckedChanged+=(_,_)=>{if(!loading)Changed();};
            chaseSToggles[s.Key]=btn;
            row.Children.Add(btn);
        }
        var box=new StackPanel{Spacing=4,Children={row,chaseSSummaryText}};
        var bar=PacerPolishTheme.Card(box,12);bar.Name="LocalRouteChaseSBar";
        return bar;
    }

    private static string ShortFactorTag(string fk)
    {
        var key=fk.StartsWith("red:",StringComparison.Ordinal)?fk[4..]:fk.StartsWith("pink:",StringComparison.Ordinal)?fk[5..]:fk;
        return key switch
        {
            "草地" or "turf"=>"草","泥地" or "dirt"=>"泥","短距离" or "short"=>"短","英里" or "mile"=>"英","中距离" or "middle"=>"中",
            "长距离" or "long"=>"长","领跑" or "nige"=>"逃","跟前" or "senko"=>"先","居中" or "sashi"=>"差","后追" or "oikomi"=>"追",
            _=>key
        };
    }

    internal static string? ConfirmedStartRank(string? baseRank,int stars)
    {
        var bi=baseRank==null?-1:Array.IndexOf(StartRanks,baseRank);
        if(bi<0)return null;
        var raises=stars>=10?4:stars>=7?3:stars>=4?2:stars>=1?1:0;
        return StartRanks[Math.Min(6,bi+raises)];
    }

    private static void AccumulateRedList(JArray? factors,Dictionary<string,int> dest)
    {
        if(factors==null)return;
        foreach(var f in factors.OfType<JObject>())
        {
            if(Str(f["kind"]) is {Length:>0} k&&k!="red")continue;
            var fk=Str(f["factor_key"]);
            if(fk.StartsWith("pink:",StringComparison.Ordinal))fk="red:"+fk[5..];
            var st=Number(f["stars"])??0;
            if(fk.Length>0&&st>=1&&st<=3)dest[fk]=dest.GetValueOrDefault(fk)+st;
        }
    }

    private static JObject? MakeRedBadgeObj(string fk,int stars)
    {
        if(string.IsNullOrWhiteSpace(fk)||stars<=0)return null;
        var label=fk.Contains(':')?fk.Split(':',2)[1]:fk;
        return new JObject{["factor_key"]=fk,["label"]=label,["short_label"]=ShortFactorTag(fk),["stars"]=stars};
    }

    private JArray? BuildClientAptitudeGrid(int? charId,string? vid,Dictionary<string,int>? confStars,Dictionary<string,int>? planStars,Dictionary<string,string>? manualBaselines=null)
    {
        var matches=charId!=null?aptitudeProfiles.Where(r=>Number(r["character_id"])==charId&&(string.IsNullOrEmpty(vid)||Str(r["variant_id"])==vid)).ToArray():[];
        if(matches.Length==0&&(manualBaselines==null||manualBaselines.Count==0))return null;
        var grid=new JArray();
        var anyKnown=false;
        foreach(var spec in GridSpecs)
        {
            string? baseRank=null;
            if(manualBaselines!=null&&manualBaselines.TryGetValue(spec.FactorKey,out var man)&&Array.IndexOf(StartRanks,man)>=0)
                baseRank=man;
            else if(matches.Length>0)
            {
                var distinct=matches.Select(r=>Str((r["aptitudes"] as JObject)?[spec.ProfileKey])).Where(r=>Array.IndexOf(StartRanks,r)>=0).Distinct().ToArray();
                if(distinct.Length==1)baseRank=distinct[0];
                else if(distinct.Length>1)baseRank=distinct.OrderBy(r=>Array.IndexOf(StartRanks,r)).First();
            }
            if(baseRank!=null)anyKnown=true;
            var conf=confStars?.GetValueOrDefault(spec.FactorKey,0)??0;
            var plan=planStars?.GetValueOrDefault(spec.FactorKey,0)??0;
            var eff=ConfirmedStartRank(baseRank,conf);
            var planRank=ConfirmedStartRank(baseRank,conf+plan);
            grid.Add(new JObject
            {
                ["factor_key"]=spec.FactorKey,
                ["profile_key"]=spec.ProfileKey,
                ["label"]=spec.Label,
                ["short_label"]=ShortFactorTag(spec.FactorKey),
                ["baseline_rank"]=baseRank!=null?new JValue(baseRank):JValue.CreateNull(),
                ["effective_rank"]=eff!=null?new JValue(eff):JValue.CreateNull(),
                ["planned_rank"]=planRank!=null?new JValue(planRank):JValue.CreateNull(),
                ["confirmed_stars"]=conf,
                ["planned_stars"]=plan,
                ["upgraded"]=eff!=null&&baseRank!=null&&eff!=baseRank,
                ["planned_upgraded"]=planRank!=null&&baseRank!=null&&planRank!=baseRank
            });
        }
        return anyKnown?grid:null;
    }

    private static string? FormatUpgradeSubBadge(JArray? grid)
    {
        if(grid==null)return null;
        var parts=new List<string>();
        foreach(var item in grid.OfType<JObject>())
        {
            var baseR=Str(item["baseline_rank"]);
            var planR=Str(item["planned_rank"]);
            var effR=Str(item["effective_rank"]);
            var targetR=planR.Length>0?planR:effR;
            if(baseR.Length>0&&targetR.Length>0&&targetR!=baseR&&((bool?)item["upgraded"]==true||(bool?)item["planned_upgraded"]==true))
                parts.Add($"{Str(item["short_label"])}{baseR}→{targetR}");
        }
        if(parts.Count==0)return null;
        return parts.Count<=2?string.Join(" ",parts):string.Join(" ",parts.Take(2))+$" +{parts.Count-2}";
    }

    private void BuildTenGridUi()
    {
        // Select a single palette state per cell rather than replacing bindings on every edit.
        foreach(var (css,background,line) in new[]{
            ("parent-aptitude-normal",PacerPolishTheme.Panel2,PacerPolishTheme.Line),
            ("parent-aptitude-lock",PacerPolishTheme.WarnSoft,PacerPolishTheme.Warn),
            ("parent-aptitude-goal",PacerPolishTheme.AccentSoft,PacerPolishTheme.Accent)})
        {
            Styles.Add(new Style(x=>x.Is<Border>().Class(css))
            {
                Setters={
                    new Setter(Border.BackgroundProperty,new DynamicResourceExtension(background)),
                    new Setter(Border.BorderBrushProperty,new DynamicResourceExtension(line))
                }
            });
        }
        var header=new StackPanel{Spacing=6};
        var title=Heading("十格适性 · 开局目标");
        var actions=new WrapPanel();
        CompactSecondary(lockNonGoals);CompactSecondary(clearGoals);
        lockNonGoals.Margin=new Thickness(0,0,6,0);
        actions.Children.Add(lockNonGoals);
        actions.Children.Add(clearGoals);
        header.Children.Add(title);header.Children.Add(Note("选目标等级，或设为「禁升 A」保护红因子池；不改则保持原开局等级。"));header.Children.Add(actions);
        tenGridSection.Children.Add(header);
        AddGroupRow("场地适性",0,2);
        AddGroupRow("距离适性",2,4);
        AddGroupRow("跑法适性",6,4);
        tenGridSection.Children.Add(tenGridBudget);
    }

    private void AddGroupRow(string heading,int start,int count)
    {
        var label=PacerPolishTheme.TextBlock(heading,13,PacerPolishTheme.Sub);label.FontWeight=FontWeight.SemiBold;label.Margin=new Thickness(0,4,0,0);
        tenGridSection.Children.Add(label);
        var grid=new Grid{ColumnDefinitions=new("*,*"),ColumnSpacing=6,RowSpacing=6};
        var rows=(count+1)/2;
        grid.RowDefinitions=new(string.Join(",",Enumerable.Repeat("Auto",rows)));
        for(var i=0;i<count;i++)
        {
            var cell=cells[start+i];
            Grid.SetRow(cell,i/2);Grid.SetColumn(cell,i%2);
            grid.Children.Add(cell);
        }
        tenGridSection.Children.Add(grid);
    }

    private void LockNonGoalAptitudes()
    {
        if(loading)return;
        if(cells.All(c=>c.EffectiveBaseline==null))
        {
            status.Text="请先在上方选择育成目标（必要时指定衣装），再一键锁定先天 B～E 的非目标适性。";
            return;
        }
        var lockedCount=0;
        var was=loading;loading=true;
        try
        {
            foreach(var cell in cells)
            {
                if(!cell.IsGoalActive&&cell.EffectiveBaseline is "B" or "C" or "D" or "E")
                {
                    cell.SetAvoidA();
                    lockedCount++;
                }
            }
        }
        finally{loading=was;}
        Changed();
        if(lockedCount==0)
            status.Text="当前没有未设目标且先天为 B～E 的适性可锁（F/G 天然不升 A，A 已是先天 A）。";
        else
            status.Text=$"已锁定 {lockedCount} 项先天 B～E 非目标适性为 🔒 禁升 A，防止稀释红因子池。";
    }

    private void ClearAllGoals()
    {
        if(loading)return;
        var was=loading;loading=true;
        try{foreach(var cell in cells)cell.ClearGoal();}
        finally{loading=was;}
        Changed();
    }

    private (string? Rank,bool Ambiguous,bool Known) LookupBaseline(string profileKey)
    {
        var id=Number(context()["target_character_id"]);
        if(id==null)return (null,false,false);
        var vid=(targetVariant.SelectedItem as Choice)?.Id??"";
        var matches=aptitudeProfiles.Where(r=>Number(r["character_id"])==id&&(vid.Length==0||Str(r["variant_id"])==vid)).ToArray();
        if(matches.Length==0)return (null,false,false);
        var distinct=matches.Select(r=>Str((r["aptitudes"] as JObject)?[profileKey])).Where(r=>Array.IndexOf(StartRanks,r)>=0).Distinct().ToArray();
        if(distinct.Length==1)return (distinct[0],false,true);
        return distinct.Length>1?(null,true,false):(null,false,false);
    }

    private void RefreshTenGridBaselines(bool clearExceeded)
    {
        var was=loading;loading=true;
        try{foreach(var cell in cells)cell.SyncBaseline(clearExceeded);}
        finally{loading=was;}
        RefreshBudgetSummary();
    }

    private void RefreshBudgetSummary()
    {
        var active=cells.Where(c=>c.IsGoalActive).ToArray();
        var locked=cells.Where(c=>c.IsAvoidA).ToArray();
        clearGoals.IsEnabled=active.Length>0||locked.Length>0;
        var lines=new List<string>();
        if(active.Length==0)
        {
            lines.Add(locked.Length>0?"当前不改开局适性。":"当前不改开局适性（保持先天等级开局）。");
        }
        else
        {
            var pills=active.Select(c=>c.ShortTag()).ToArray();
            var allKnown=active.All(c=>c.RequiredStars!=null);
            var totalStars=allKnown?active.Sum(c=>c.RequiredStars!.Value):(int?)null;
            var totalSlots=active.All(c=>c.MinSlots!=null)?active.Sum(c=>c.MinSlots!.Value):(int?)null;
            lines.Add("已选 "+active.Length+" 项："+string.Join(" · ",pills));
            if(totalStars is int stars&&totalSlots is int minSlots)
                lines.Add($"预计合计至少 {stars}★（理论 ≥{minSlots}/6 槽）"+(minSlots>6?" ⚠ 超出 6 槽上限，请减少目标！":""));
            else if(active.Any(c=>c.IsS))
                lines.Add("⚠ 包含 S 目标：开局仅红因子不可达，请在上方『局中追 S 目标』勾选并堆高红星池。");
            else if(active.Any(c=>c.ExceedsFourRaises))
                lines.Add("⚠ 有目标超出开局 +4 阶提升上限。");
            else
                lines.Add("部分先天等级待核对；选择衣装或手填后可估算红星与槽位。");
        }
        if(locked.Length>0)
        {
            lines.Add($"🔒 防污染锁 {locked.Length} 项：{string.Join(" · ",locked.Select(c=>c.ShortLockTag()))}");
            if(locked.Any(c=>c.EffectiveBaseline=="A"))
                lines.Add("⚠ 含先天已为 A 的防污染项，请检查衣装或改回“不改”。");
        }
        tenGridBudget.Text=string.Join("\n",lines);
    }

    private string[] ActiveGoalKeys()=>cells.Where(c=>c.IsActive).Select(c=>c.FactorKey).ToArray();
    private string DefaultRedFactorKey()=>cells.FirstOrDefault(c=>c.IsActive)?.FactorKey??"red:泥地";

    private sealed class AptitudeCell : Border
    {
        public const string AvoidAId="avoid_a";
        private readonly ParentLocalRouteView owner;
        private readonly AptitudeSpec spec;
        private readonly TextBlock titleLabel=new(){FontSize=12,FontWeight=FontWeight.SemiBold};
        private readonly TextBlock baseLabel=new(){FontSize=11,HorizontalAlignment=HorizontalAlignment.Right};
        private readonly ComboBox targetBox=new(){HorizontalAlignment=HorizontalAlignment.Stretch,MinWidth=78};
        private readonly ComboBox manualBox=new(){ItemsSource=new[]{"自动参考","G","F","E","D","C","B","A"},SelectedIndex=0,IsVisible=false,HorizontalAlignment=HorizontalAlignment.Stretch,Margin=new Thickness(0,4,0,0)};
        private readonly TextBlock hintLabel=new(){FontSize=12,TextWrapping=TextWrapping.Wrap,IsVisible=false};
        private string? catalogRank;
        private bool applying,ambiguous,known;
        public string FactorKey=>spec.FactorKey;
        public bool IsAvoidA=>SelectedTargetRank==AvoidAId;
        public bool IsGoalActive=>SelectedTargetRank.Length>0&&!IsAvoidA;
        public bool IsActive=>IsGoalActive;
        public string SelectedTargetRank=>(targetBox.SelectedItem as Choice)?.Id??"";
        public string? ManualRank=>manualBox.SelectedIndex>0?(string?)manualBox.SelectedItem:null;
        public string? EffectiveBaseline=>ManualRank??catalogRank;
        public bool IsS=>SelectedTargetRank=="S";
        public int? MaxSafeStars=>EffectiveBaseline switch
        {
            "B"=>0,
            "C"=>3,
            "D"=>6,
            "E"=>9,
            "F" or "G"=>18,
            "A"=>-1,
            _=>null
        };
        public bool ExceedsFourRaises
        {
            get
            {
                if(!IsGoalActive||IsS||EffectiveBaseline is not string b)return false;
                var bi=Array.IndexOf(StartRanks,b);var ti=Array.IndexOf(StartRanks,SelectedTargetRank);
                return bi>=0&&ti>bi&&ti-bi>4;
            }
        }
        public int? RequiredStars
        {
            get
            {
                if(!IsGoalActive||IsS||EffectiveBaseline is not string b)return null;
                var bi=Array.IndexOf(StartRanks,b);var ti=Array.IndexOf(StartRanks,SelectedTargetRank);
                if(bi<0||ti<0)return null;
                if(ti<=bi)return 0;
                return ti-bi>4?null:StarThresholds[ti-bi];
            }
        }
        public int? MinSlots=>RequiredStars is int r?(r==0?0:(r+2)/3):null;

        public AptitudeCell(ParentLocalRouteView owner,AptitudeSpec spec)
        {
            this.owner=owner;this.spec=spec;
            Name="AptitudeCell_"+spec.ProfileKey;
            targetBox.Name="AptitudeTarget_"+spec.ProfileKey;
            manualBox.Name="AptitudeManualBase_"+spec.ProfileKey;
            Padding=new Thickness(7,6);CornerRadius=new CornerRadius(8);BorderThickness=new Thickness(1);
            PacerPolishTheme.Bind(titleLabel,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
            PacerPolishTheme.Bind(baseLabel,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
            PacerPolishTheme.Bind(hintLabel,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
            var top=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=4};
            titleLabel.Text=spec.Label;top.Children.Add(titleLabel);Grid.SetColumn(baseLabel,1);top.Children.Add(baseLabel);
            var body=new StackPanel{Spacing=3,Children={top,targetBox,manualBox,hintLabel}};
            Child=body;
            targetBox.SelectionChanged+=(_,_)=>{if(applying)return;UpdateVisual();owner.Changed();};
            manualBox.SelectionChanged+=(_,_)=>{if(applying)return;RebuildTargets(preserveCurrent:SelectedTargetRank,clearExceeded:true);UpdateVisual();owner.Changed();};
            RebuildTargets(preserveCurrent:"",clearExceeded:false);UpdateVisual();
        }

        public void SyncBaseline(bool clearExceeded)
        {
            var (rank,isAmbiguous,isKnown)=owner.LookupBaseline(spec.ProfileKey);
            catalogRank=rank;ambiguous=isAmbiguous;known=isKnown;
            RebuildTargets(preserveCurrent:SelectedTargetRank,clearExceeded:clearExceeded);
            UpdateVisual();
        }

        public void ClearGoal()
        {
            var was=applying;applying=true;
            try{manualBox.SelectedIndex=0;RebuildTargets(preserveCurrent:"",clearExceeded:false);}
            finally{applying=was;}
            UpdateVisual();
        }

        public void SetAvoidA()
        {
            var was=applying;applying=true;
            try{RebuildTargets(preserveCurrent:AvoidAId,clearExceeded:false);}
            finally{applying=was;}
            UpdateVisual();
        }

        public void LoadAvoidA(string baselineRank)
        {
            var was=applying;applying=true;
            try
            {
                var idx=Array.IndexOf(["","G","F","E","D","C","B","A"],baselineRank);
                manualBox.SelectedIndex=idx>=0?idx:0;
                RebuildTargets(preserveCurrent:AvoidAId,clearExceeded:false);
            }
            finally{applying=was;}
            UpdateVisual();
        }

        public void LoadGoal(string baselineRank,string targetRank)
        {
            var was=applying;applying=true;
            try
            {
                var idx=Array.IndexOf(["","G","F","E","D","C","B","A"],baselineRank);
                manualBox.SelectedIndex=idx>=0?idx:0;
                RebuildTargets(preserveCurrent:targetRank,clearExceeded:false);
            }
            finally{applying=was;}
            UpdateVisual();
        }

        public JObject? ReadGoal()
        {
            if(!IsGoalActive)return null;
            return new JObject{["factor_key"]=spec.FactorKey,["baseline_rank"]=ManualRank is string m?new JValue(m):JValue.CreateNull(),["target_rank"]=SelectedTargetRank};
        }

        public JObject? ReadAvoidA()
        {
            if(!IsAvoidA)return null;
            return new JObject{["factor_key"]=spec.FactorKey,["baseline_rank"]=ManualRank is string m?new JValue(m):JValue.CreateNull()};
        }

        public string ShortTag()
        {
            var abbr=spec.Label.Length<=2?spec.Label:spec.Label[..1];
            var b=EffectiveBaseline??"?";
            var req=RequiredStars is int r?$"({r}★)":"";
            return $"{abbr}{b}→{SelectedTargetRank}{req}";
        }

        public string ShortLockTag()
        {
            var abbr=spec.Label.Length<=2?spec.Label:spec.Label[..1];
            var b=EffectiveBaseline??"?";
            return MaxSafeStars switch
            {
                >=0 and <18=>$"🔒{abbr}{b}(≤{MaxSafeStars}★)",
                18=>$"🔒{abbr}{b}(不升A)",
                -1=>$"⚠{abbr}已A",
                _=>$"🔒{abbr}{b}"
            };
        }

        private void RebuildTargets(string preserveCurrent,bool clearExceeded)
        {
            var was=applying;applying=true;
            try
            {
                var choices=new List<Choice>{new("","不改")};
                var baseRank=EffectiveBaseline;
                var baseIdx=baseRank!=null?Array.IndexOf(StartRanks,baseRank):-1;
                if(baseIdx>=0)
                {
                    for(var i=baseIdx+1;i<=Math.Min(6,baseIdx+4);i++)
                        choices.Add(new Choice(StartRanks[i],"→ "+StartRanks[i]));
                }
                else
                {
                    foreach(var rank in StartRanks)
                        choices.Add(new Choice(rank,"→ "+rank));
                }
                if(baseIdx!=6)choices.Add(new Choice(AvoidAId,"🔒 禁升 A"));
                var desired=preserveCurrent;
                if(clearExceeded&&desired.Length>0&&baseIdx>=0)
                {
                    if(desired==AvoidAId)
                    {
                        if(baseIdx==6)desired="";
                    }
                    else
                    {
                        var ti=Array.IndexOf(StartRanks,desired);
                        if(ti>=0&&ti<=baseIdx)desired="";
                    }
                }
                if(desired==AvoidAId&&choices.All(c=>c.Id!=AvoidAId))
                {
                    choices.Add(new Choice(AvoidAId,"🔒 禁升 A（先天已A·无效）"));
                }
                else if(desired.Length>0&&choices.All(c=>c.Id!=desired)&&Array.IndexOf(AllRanks,desired)>=0)
                {
                    choices.Add(new Choice(desired,desired=="S"?"S（仅局内继承·不可达）":"→ "+desired+"（待核）"));
                }
                targetBox.ItemsSource=choices;
                targetBox.SelectedItem=choices.FirstOrDefault(c=>c.Id==desired)??choices[0];
            }
            finally{applying=was;}
        }

        private void UpdateVisual()
        {
            var baseText=ManualRank is string m?$"手填 {m}":known&&catalogRank!=null?$"先天 {catalogRank}":ambiguous?"多衣装不同":"先天待核";
            baseLabel.Text=baseText;
            manualBox.IsVisible=(!known||ManualRank!=null)&&(IsGoalActive||IsAvoidA||ambiguous||ManualRank!=null);
            ToolTip.SetTip(targetBox,EffectiveBaseline=="A"?"先天已达 A（开局红因子最高改到 A；S 仅能局内继承）":"选择开局目标适性（最多 +4 阶且最高 A），或设为 🔒 禁升 A 保护红因子池");
            Classes.Set("parent-aptitude-normal",!IsAvoidA&&!IsGoalActive);
            Classes.Set("parent-aptitude-lock",IsAvoidA);
            Classes.Set("parent-aptitude-goal",IsGoalActive);
            if(IsAvoidA)
            {
                BorderThickness=new Thickness(1.5);
                hintLabel.Text=EffectiveBaseline switch
                {
                    "B"=>"🔒 容忍 0★（沾 1★ 即升 A 污染！）",
                    "C"=>"🔒 最多容忍 3★（≥4★ 升 A）",
                    "D"=>"🔒 最多容忍 6★（≥7★ 升 A）",
                    "E"=>"🔒 最多容忍 9★（≥10★ 升 A）",
                    "F" or "G"=>"🔒 先天 F/G 开局最高 B/C，天然免疫",
                    "A"=>"⚠ 先天已为 A，无法防升 A",
                    _=>"🔒 请选准确衣装或手填先天"
                };
                hintLabel.IsVisible=true;
                return;
            }
            if(!IsGoalActive)
            {
                hintLabel.IsVisible=false;
                BorderThickness=new Thickness(1);
                return;
            }
            BorderThickness=new Thickness(1.5);
            if(IsS)hintLabel.Text="开局仅红因子不可达（最高 A）";
            else if(EffectiveBaseline is string b)
            {
                var bi=Array.IndexOf(StartRanks,b);var ti=Array.IndexOf(StartRanks,SelectedTargetRank);
                if(bi>=0&&ti>bi)
                {
                    if(ti-bi>4)hintLabel.Text=$"超+4阶上限（最高 {StartRanks[Math.Min(6,bi+4)]}）";
                    else{var req=StarThresholds[ti-bi];hintLabel.Text=$"需 {req}★ · ≥{(req+2)/3} 槽";}
                }
                else hintLabel.Text="无需补星";
            }
            else hintLabel.Text="请选准确衣装或手填先天";
            hintLabel.IsVisible=true;
        }
    }

}
