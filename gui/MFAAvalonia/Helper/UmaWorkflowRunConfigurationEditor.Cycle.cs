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
    private Control ManualHandoff(JObject options,string prefix)
    {
        var start=dirtyFieldDots.Count;
        var baseline=(BaselineFor(options) as JObject)?["manual_handoff"] as JObject;
        var body=new StackPanel{Spacing=6};var current=options["manual_handoff"] as JObject;
        void Legacy(string key,string name,bool terminal)
        {
            if ((bool?)current?[key]!=true) return;
            var check=new CheckBox {Name=prefix+name};
            UmaCareerPauseDates.LoadLegacy(check, true, terminal);
            check.IsCheckedChanged+=(_,_)=>{Object(options,"manual_handoff")[key]=check.IsChecked==true;Emit();};
            body.Children.Add(WithDirtyDot(check,BoolDirty((bool?)baseline?[key]==true,check)));
        }
        Legacy("first_arc","ManualFirstArc",false);
        Legacy("final_arc","ManualFinalArc",true);
        var dates=new UmaCareerPauseDates{Name=prefix+"ManualPauseDates"};
        var status=Note("");status.IsVisible=false;
        try{dates.Load(current?["dates"] as JArray);}
        catch(FormatException error){dates.IsEnabled=false;status.Text=error.Message+" 原日期已保留。";status.IsVisible=true;}
        var projection=dates.IsEnabled?dates.Read():new JArray();var dirty=false;
        // Restore the original JSON when an edit is undone, including omitted enabled=true.
        var savedDates=new JArray();
        foreach(var date in (baseline?["dates"] as JArray??new JArray()).OfType<JObject>()){
            var projected=new JObject{["year_index"]=date["year_index"]?.DeepClone(),["month"]=date["month"]?.DeepClone(),
                ["half"]=date["half"]?.DeepClone(),["enabled"]=(bool?)date["enabled"]!=false};
            if(!string.IsNullOrWhiteSpace((string?)date["id"]))projected["id"]=date["id"]!.DeepClone();
            savedDates.Add(projected);
        }
        polishPendingReaders.Add(()=>dirty?new[]{"manual_handoff.dates"}:Array.Empty<string>());
        bool CommitDates(){
            if(!dirty)return true;
            JArray next;try{next=dates.Read();}catch(FormatException error){status.Text=error.Message;status.IsVisible=true;return false;}
            dirty=false;status.IsVisible=false;
            if(!JToken.DeepEquals(projection,next))
            {
                var handoff=Object(options,"manual_handoff");
                if(next.Count==0 && baseline?["dates"]==null)
                {
                    handoff.Remove("dates");
                    if(!handoff.HasValues && baseline==null)options.Remove("manual_handoff");
                }
                else handoff["dates"]=JToken.DeepEquals(savedDates,next) && baseline?["dates"] is JArray saved
                    ? saved.DeepClone() : next.DeepClone();
                projection=next;
                Emit();
            }
            else PendingChanged?.Invoke();
            return true;
        }
        dates.Changed+=()=>{dirty=true;PendingChanged?.Invoke();CommitDates();};handoffCommits.Add(CommitDates);
        var datesDirty=TokenDirty(savedDates,()=>dates.IsEnabled?projection:savedDates);
        body.Children.Add(WithDirtyDot(dates,datesDirty));body.Children.Add(status);
        return CommonGroup(prefix+"ManualHandoff","人工交接",()=>HandoffSummary(options),body,
            "到指定日期暂停，等你确认后继续",DirtyCountSince(start));
    }
    private static void StyleSsPreset(Button button,TextBox minimum,CheckBox ready,int count,bool allowReady)
    {
        PacerPolishTheme.Secondary(button);
        button.Height=34;button.FontSize=PacerPolishTheme.HintSize;
        var wasActive=false;
        void Refresh(){
            var active=int.TryParse(minimum.Text,out var current)&&current==count&&(ready.IsChecked==true)==allowReady;
            if(active==wasActive)return;
            wasActive=active;
            PacerPolishTheme.Bind(button,Button.BorderBrushProperty,active?PacerPolishTheme.Accent:PacerPolishTheme.Line);
            PacerPolishTheme.Bind(button,Button.BackgroundProperty,active?PacerPolishTheme.AccentSoft:PacerPolishTheme.Panel2);
        }
        minimum.PropertyChanged+=(_,change)=>{if(change.Property==TextBox.TextProperty)Refresh();};
        ready.IsCheckedChanged+=(_,_)=>Refresh();
        Refresh();
    }

    private Control SsSieve(JObject sieve,JObject policy,string prefix)
    {
        prefix+="SsSieve_";
        var start=dirtyFieldDots.Count;
        var baseline=BaselineFor(sieve) as JObject;
        var debut=new CheckBox{Name=prefix+"PreDebut",Content="出道前至少完成一次五人SS",HorizontalAlignment=HorizontalAlignment.Left,IsChecked=(bool?)sieve["pre_debut"]==true};
        var minimum=new TextBox{Name=prefix+"Year1Min",Text=sieve["year1_min"]?.ToString(),Width=110};
        var readyFive=new CheckBox{Name=prefix+"AllowReadyFive",Content="年末恰少一次且五人SS已满员也通过",HorizontalAlignment=HorizontalAlignment.Left,IsChecked=(bool?)sieve["allow_ready_five"]==true};
        var status=Note("");
        bool changingPreset=false,countDirty=false;
        polishPendingReaders.Add(()=>countDirty&&(!int.TryParse(minimum.Text,out var number)||!JToken.DeepEquals(sieve["year1_min"],new JValue(number)))?new[]{"ss_sieve.year1_min"}:Array.Empty<string>());
        bool CommitCount()
        {
            if(!countDirty)return true;
            if(!int.TryParse(minimum.Text,out var value)||value<1||value>24){status.Text="年末次数请填1—24的整数。";return false;}
            sieve["year1_min"]=value;
            countDirty=false;status.Text="筛局条件已更新，请保存配置。";Emit();
            return true;
        }
        minimum.PropertyChanged+=(_,e)=>{if(!changingPreset&&e.Property==TextBox.TextProperty){countDirty=true;PendingChanged?.Invoke();}};
        minimum.LostFocus+=(_,_)=>CommitCount();
        handoffCommits.Add(CommitCount);
        debut.IsCheckedChanged+=(_,_)=>{sieve["pre_debut"]=debut.IsChecked==true;Emit();};
        readyFive.IsCheckedChanged+=(_,_)=>{if(!changingPreset){sieve["allow_ready_five"]=readyFive.IsChecked==true;Emit();}};
        Button Preset(string name,string label,int count,bool allowReady)
        {
            var button=new Button{Name=prefix+name,Content=label,Margin=new Thickness(0,0,6,4)};
            StyleSsPreset(button,minimum,readyFive,count,allowReady);
            button.Click+=(_,_)=> {
                changingPreset=true;
                minimum.Text=count.ToString();readyFive.IsChecked=allowReady;
                changingPreset=false;countDirty=false;
                sieve["year1_min"]=count;sieve["allow_ready_five"]=allowReady;
                status.Text="筛局条件已更新，请保存配置。";Emit();
            };
            return button;
        }
        var shortcuts=new WrapPanel{Children={Preset("Pure4","纯4",4,false),Preset("Standard4","标准4（差一次且满员也通过）",4,true),Preset("Strict5","强筛5",5,false)}};
        var settings=ReadObject(ReadObject(policy,"cut_options"),"cut");
        var budgets=new WrapPanel{Children={Text(settings,"max_attempts","最多尝试局数",prefix),Text(settings,"max_tp_items","TP药最多用几瓶",prefix),Text(settings,"max_carrots","萝卜最多消耗",prefix)}};
        var body=new StackPanel{Spacing=8,Children={
            WithDirtyDot(debut,BoolDirty((bool?)baseline?["pre_debut"]==true,debut)),shortcuts,
            Field("初级年末至少完成的五人SS次数（1—24）",minimum,TextDirty(baseline?["year1_min"],minimum,integer:true)),
            WithDirtyDot(readyFive,BoolDirty((bool?)baseline?["allow_ready_five"]==true,readyFive)),status,
            Note("判定不明时继续原局。确认未达标会在局数和TP资源限额内弃养重开。首个正常结算、达到限额或实际失败后结束。请在马娘与卡组中选择具体角色和衣装。"),
            Note("提示：当前循环模式暂不启用「黄帽低体选2重开」与「训练失败重开」。"),budgets}};
        return CommonGroup(prefix+"Group","SS筛局",()=>
            ((bool?)sieve["pre_debut"]==true?"出道前检查 · ":"")+"年末至少 "+sieve["year1_min"]+" 次"+
            ((bool?)sieve["allow_ready_five"]==true?" · 差一次且满员也通过":""),body,dirtyCount:DirtyCountSince(start));
    }
    private Control AceCycle(JObject ace,JObject policy,string prefix)
    {
        prefix+="AceCycle_";
        var start=dirtyFieldDots.Count;
        var baseline=BaselineFor(ace) as JObject;
        var savedGrad=baseline?["graduation"] as JObject;
        var savedStats=savedGrad?["min_stats"] as JObject;
        var grad=ReadObject(ace,"graduation");
        var minStats=ReadObject(grad,"min_stats");
        var distances=ReadObject(grad,"distances");
        var surfaces=ReadObject(grad,"surfaces");
        var targetCount=new NumericUpDown{Name=prefix+"TargetGraduates",Minimum=1,Maximum=50,Increment=1,FormatString="0",Value=Math.Clamp((int?)ace["target_graduates"]??1,1,50),Width=120,Height=34,MinHeight=0,HorizontalAlignment=HorizontalAlignment.Left};
        var gradEnabled=new CheckBox{Name=prefix+"GraduationEnabled",Content="启用终局毕业验货门槛（不达标则继续下一把）",IsChecked=(bool?)grad["enabled"]==true};
        var sumBox=new TextBox{Name=prefix+"MinStatSum",Text=grad["min_stat_sum"]?.Type is JTokenType.Integer?(string?)grad["min_stat_sum"]!.ToString():"",Width=128,MinWidth=120,HorizontalAlignment=HorizontalAlignment.Left,Watermark="可留空 (0~15000)"};
        var statKeys=new[]{("speed","速度"),("stamina","耐力"),("power","力量"),("guts","毅力"),("wisdom","智力")};
        var statBoxes=statKeys.ToDictionary(pair=>pair.Item1,pair=>new TextBox{Name=prefix+"Min_"+pair.Item1,Text=minStats[pair.Item1]?.Type is JTokenType.Integer?minStats[pair.Item1]!.ToString():"",Width=92,Watermark="留空"});
        var firstDist=distances.Properties().FirstOrDefault();
        var distEnabled=new CheckBox{Name=prefix+"DistanceEnabled",Content="要求终局距离适性",IsChecked=firstDist!=null};
        var distChoices=new[]{"short","mile","medium","long"};
        var distPicker=new ComboBox{Name=prefix+"DistanceKey",ItemsSource=new[]{"短距离","英里","中距离","长距离"},SelectedIndex=firstDist!=null?Math.Max(0,Array.IndexOf(distChoices,firstDist.Name)):2,MinWidth=110};
        var rankChoices=new[]{"G","F","E","D","C","B","A","S"};
        var rankPicker=new ComboBox{Name=prefix+"DistanceRank",ItemsSource=rankChoices,SelectedIndex=firstDist!=null?Math.Max(0,Array.IndexOf(rankChoices,firstDist.Value?.ToString())):7,MinWidth=85};
        var firstSurf=surfaces.Properties().FirstOrDefault();
        var surfEnabled=new CheckBox{Name=prefix+"SurfaceEnabled",Content="要求终局场地适性",IsChecked=firstSurf!=null};
        var surfChoices=new[]{"turf","dirt"};
        var surfPicker=new ComboBox{Name=prefix+"SurfaceKey",ItemsSource=new[]{"草地","泥地"},SelectedIndex=firstSurf!=null?Math.Max(0,Array.IndexOf(surfChoices,firstSurf.Name)):0,MinWidth=100};
        var surfRankPicker=new ComboBox{Name=prefix+"SurfaceRank",ItemsSource=rankChoices,SelectedIndex=firstSurf!=null?Math.Max(0,Array.IndexOf(rankChoices,firstSurf.Value?.ToString())):6,MinWidth=85};
        var status=Note("");
        var dirty=false;
        polishPendingReaders.Add(()=>dirty?new[]{"ace_cycle.graduation"}:Array.Empty<string>());
        bool CommitAce()
        {
            if(!dirty)return true;
            if(targetCount.Value is not decimal tVal||tVal!=decimal.Truncate(tVal)||tVal<1||tVal>50){status.Text="目标成品数量请填 1～50 的整数。";return false;}
            var nextGrad=new JObject{["enabled"]=gradEnabled.IsChecked==true};
            var nextStats=new JObject();
            foreach(var pair in statKeys) {
                var raw=statBoxes[pair.Item1].Text?.Trim()??"";
                if(raw.Length==0)continue;
                if(!int.TryParse(raw,out var sv)||sv<0||sv>3000){status.Text=$"{pair.Item2}最低门槛请填 0～3000 的整数或留空。";return false;}
                nextStats[pair.Item1]=sv;
            }
            nextGrad["min_stats"]=nextStats;
            var rawSum=sumBox.Text?.Trim()??"";
            if(rawSum.Length>0) {
                if(!int.TryParse(rawSum,out var sumVal)||sumVal<0||sumVal>15000){status.Text="五维总和门槛请填 0～15000 的整数或留空。";return false;}
                nextGrad["min_stat_sum"]=sumVal;
            } else nextGrad["min_stat_sum"]=JValue.CreateNull();
            var nextDist=new JObject();
            if(distEnabled.IsChecked==true) {
                var dk=distChoices[Math.Clamp(distPicker.SelectedIndex,0,distChoices.Length-1)];
                var rk=rankChoices[Math.Clamp(rankPicker.SelectedIndex,0,rankChoices.Length-1)];
                nextDist[dk]=rk;
            }
            nextGrad["distances"]=nextDist;
            var nextSurf=new JObject();
            if(surfEnabled.IsChecked==true) {
                var sk=surfChoices[Math.Clamp(surfPicker.SelectedIndex,0,surfChoices.Length-1)];
                var srk=rankChoices[Math.Clamp(surfRankPicker.SelectedIndex,0,rankChoices.Length-1)];
                nextSurf[sk]=srk;
            }
            nextGrad["surfaces"]=nextSurf;
            if((bool)nextGrad["enabled"]!&&nextStats.Count==0&&rawSum.Length==0&&nextDist.Count==0&&nextSurf.Count==0) {
                status.Text="启用毕业验货后请至少填写一项五维、距离或场地适性门槛。";return false;
            }
            ace["target_graduates"]=(int)tVal;
            ace["graduation"]=nextGrad;
            dirty=false;status.Text="筛选后养与毕业门槛已更新，请保存配置。";Emit();
            return true;
        }
        var gradStart=dirtyFieldDots.Count;
        var gradToggle=WithDirtyDot(gradEnabled,BoolDirty((bool?)savedGrad?["enabled"]==true,gradEnabled));
        var statPanel=new WrapPanel();
        foreach(var pair in statKeys) {
            var saved=savedStats?[pair.Item1];
            statPanel.Children.Add(Field(pair.Item2+"最低",statBoxes[pair.Item1],TextDirty(
                saved?.Type==JTokenType.Integer?saved:null,statBoxes[pair.Item1],integer:true)));
        }
        var savedSum=savedGrad?["min_stat_sum"];
        var sumField=Field("五维总和最低",sumBox,TextDirty(savedSum?.Type==JTokenType.Integer?savedSum:null,sumBox,integer:true));
        Control AptitudeRow(string key,CheckBox check,ComboBox picker,ComboBox rank,string[] keys,int defaultKey,int defaultRank)
        {
            var saved=(savedGrad?[key] as JObject)?.Properties().FirstOrDefault();
            var savedKey=saved==null?defaultKey:Math.Max(0,Array.IndexOf(keys,saved.Name));
            var savedRank=saved==null?defaultRank:Math.Max(0,Array.IndexOf(rankChoices,saved.Value.ToString()));
            bool Active()=>check.IsChecked==true;
            check.VerticalAlignment=VerticalAlignment.Center;check.Height=34;check.MinHeight=0;
            foreach(var choice in new[]{picker,rank}){
                choice.VerticalAlignment=VerticalAlignment.Center;choice.Height=34;choice.MinHeight=0;
            }
            var toggle=WithDirtyDot(check,BoolDirty(saved!=null,check));toggle.VerticalAlignment=VerticalAlignment.Center;
            var choiceField=WithDirtyDot(picker,ScalarDirty(keys[savedKey],()=>keys[Math.Clamp(picker.SelectedIndex,0,keys.Length-1)],Active),picker);
            var rankField=WithDirtyDot(rank,ScalarDirty(rankChoices[savedRank],()=>rankChoices[Math.Clamp(rank.SelectedIndex,0,rankChoices.Length-1)],Active),rank);
            foreach(var view in new[]{toggle,choiceField,rankField}){
                view.VerticalAlignment=VerticalAlignment.Center;view.Margin=new Thickness(0,0,14,4);
            }
            return new WrapPanel{Children={toggle,choiceField,rankField}};
        }
        var distRow=AptitudeRow("distances",distEnabled,distPicker,rankPicker,distChoices,2,7);
        var surfRow=AptitudeRow("surfaces",surfEnabled,surfPicker,surfRankPicker,surfChoices,0,6);
        var gradPanel=new StackPanel{Spacing=8,Children={gradToggle,statPanel,sumField,distRow,surfRow}};
        var gradCard=DirtySubCard("终局毕业验货门槛",gradPanel,DirtyCountSince(gradStart));
        void RefreshGradEnabled() {
            var on=gradEnabled.IsChecked==true;
            sumBox.IsEnabled=on; foreach(var b in statBoxes.Values)b.IsEnabled=on;
            distEnabled.IsEnabled=on; distPicker.IsEnabled=on&&distEnabled.IsChecked==true; rankPicker.IsEnabled=on&&distEnabled.IsChecked==true;
            surfEnabled.IsEnabled=on; surfPicker.IsEnabled=on&&surfEnabled.IsChecked==true; surfRankPicker.IsEnabled=on&&surfEnabled.IsChecked==true;
        }
        void Changed(bool commitNow=false) {
            dirty=true;RefreshGradEnabled();PendingChanged?.Invoke();
            if(commitNow)CommitAce();
        }
        targetCount.ValueChanged+=(_,_)=>Changed(true);
        gradEnabled.IsCheckedChanged+=(_,_)=>Changed(true);
        distEnabled.IsCheckedChanged+=(_,_)=>Changed(true);
        distPicker.SelectionChanged+=(_,_)=>Changed(true);
        rankPicker.SelectionChanged+=(_,_)=>Changed(true);
        surfEnabled.IsCheckedChanged+=(_,_)=>Changed(true);
        surfPicker.SelectionChanged+=(_,_)=>Changed(true);
        surfRankPicker.SelectionChanged+=(_,_)=>Changed(true);
        sumBox.PropertyChanged+=(_,e)=>{if(e.Property==TextBox.TextProperty)Changed(false);};
        sumBox.LostFocus+=(_,_)=>CommitAce();
        foreach(var b in statBoxes.Values) {
            b.PropertyChanged+=(_,e)=>{if(e.Property==TextBox.TextProperty)Changed(false);};
            b.LostFocus+=(_,_)=>CommitAce();
        }
        handoffCommits.Add(CommitAce);
        RefreshGradEnabled();

        // Embedded SS Sieve controls inside ace_cycle["ss_sieve"]
        var ssStart=dirtyFieldDots.Count;
        var savedSs=baseline?["ss_sieve"] as JObject;
        var existingSs=ace["ss_sieve"] as JObject;
        var ssEnabled=new CheckBox{Name=prefix+"SsSieveEnabled",Content="嵌入首年五人SS前筛（第1年末未达标直接放弃重开）",IsChecked=existingSs!=null};
        var ssDebut=new CheckBox{Name=prefix+"SsPreDebut",Content="出道前至少完成一次五人SS",HorizontalAlignment=HorizontalAlignment.Left,IsChecked=(bool?)existingSs?["pre_debut"]==true};
        var ssMin=new TextBox{Name=prefix+"SsYear1Min",Text=existingSs?["year1_min"]?.ToString()??"4",Width=110};
        var ssReady=new CheckBox{Name=prefix+"SsAllowReadyFive",Content="年末恰少一次且五人SS已满员也通过",HorizontalAlignment=HorizontalAlignment.Left,IsChecked=(bool?)existingSs?["allow_ready_five"]==true};
        var ssStatus=Note("");
        bool changingSs=false, ssCountDirty=false;
        polishPendingReaders.Add(()=>ssCountDirty&&ssEnabled.IsChecked==true&&(!int.TryParse(ssMin.Text,out var number)||number<1||number>24||!JToken.DeepEquals(ace.Obj("ss_sieve").Val("year1_min"),new JValue(number)))?new[]{"ace_cycle.ss_sieve.year1_min"}:Array.Empty<string>());
        JObject EnsureAceSs()=>ace["ss_sieve"] as JObject ?? (JObject)(ace["ss_sieve"]=new JObject{["pre_debut"]=ssDebut.IsChecked==true,["year1_min"]=int.TryParse(ssMin.Text,out var v)&&v>=1&&v<=24?v:4,["allow_ready_five"]=ssReady.IsChecked==true});
        bool CommitSsCount() {
            if(!ssCountDirty||ssEnabled.IsChecked!=true)return true;
            if(!int.TryParse(ssMin.Text,out var v)||v<1||v>24){ssStatus.Text="首年SS年末次数请填 1～24 的整数。";return false;}
            EnsureAceSs()["year1_min"]=v;ssCountDirty=false;ssStatus.Text="";Emit();return true;
        }
        Button SsPreset(string name,string label,int count,bool allowReady) {
            var b=new Button{Name=prefix+"Ss_"+name,Content=label,Margin=new Thickness(0,0,6,4)};
            StyleSsPreset(b,ssMin,ssReady,count,allowReady);
            b.Click+=(_,_)=>{
                changingSs=true;
                ssEnabled.IsChecked=true;ssMin.Text=count.ToString();ssReady.IsChecked=allowReady;
                changingSs=false;ssCountDirty=false;
                var target=EnsureAceSs();target["year1_min"]=count;target["allow_ready_five"]=allowReady;
                ssStatus.Text="";Emit();
            };
            return b;
        }
        bool SsActive()=>ssEnabled.IsChecked==true;
        var ssToggle=WithDirtyDot(ssEnabled,BoolDirty(savedSs!=null,ssEnabled));
        var ssControls=new StackPanel{Spacing=6,IsVisible=existingSs!=null,Children={
            WithDirtyDot(ssDebut,BoolDirty((bool?)savedSs?["pre_debut"]==true,ssDebut,SsActive)),
            new WrapPanel{Children={SsPreset("Pure4","纯4",4,false),SsPreset("Standard4","标准4（差一次且满员也通过）",4,true),SsPreset("Strict5","强筛5",5,false)}},
            Field("初级年末至少完成的五人SS次数（1—24）",ssMin,TextDirty(savedSs?["year1_min"]??new JValue(4),ssMin,integer:true,active:SsActive)),
            WithDirtyDot(ssReady,BoolDirty((bool?)savedSs?["allow_ready_five"]==true,ssReady,SsActive)),ssStatus
        }};
        var ssCard=DirtySubCard("首年五人 SS 前筛",new StackPanel{Spacing=8,Children={ssToggle,ssControls}},DirtyCountSince(ssStart));
        ssEnabled.IsCheckedChanged+=(_,_)=>{
            if(changingSs)return;
            var on=ssEnabled.IsChecked==true;
            ssControls.IsVisible=on;
            if(on)EnsureAceSs();
            else { ace["ss_sieve"]=JValue.CreateNull(); ssCountDirty=false; }
            Emit();
        };
        ssDebut.IsCheckedChanged+=(_,_)=>{if(!changingSs&&ssEnabled.IsChecked==true){EnsureAceSs()["pre_debut"]=ssDebut.IsChecked==true;Emit();}};
        ssReady.IsCheckedChanged+=(_,_)=>{if(!changingSs&&ssEnabled.IsChecked==true){EnsureAceSs()["allow_ready_five"]=ssReady.IsChecked==true;Emit();}};
        ssMin.PropertyChanged+=(_,e)=>{if(!changingSs&&e.Property==TextBox.TextProperty){ssCountDirty=true;PendingChanged?.Invoke();}};
        ssMin.LostFocus+=(_,_)=>CommitSsCount();
        handoffCommits.Add(CommitSsCount);

        // Training failure auto-restart controls inside ace
        var tfStart=dirtyFieldDots.Count;
        bool syncingTf=false;
        var tfRestart=new CheckBox{Name=prefix+"TfRestart",Content="训练失败时自动弃养重开（适合凹上限）",IsChecked=(bool?)ace["restart_after_training_failure"]==true};
        var tfIgnoreWisdom=new CheckBox{Name=prefix+"TfIgnoreWisdom",Content="容忍智力训练失败（仅体力不足失败不算致命，推荐开启）",IsChecked=(bool?)ace["training_failure_ignore_wisdom"]!=false};
        var tfStopSenior=new CheckBox{Name=prefix+"TfStopSenior",Content="进入第3年远征（7月上半）后停止因训练失败弃养（保底养完，推荐开启）",IsChecked=(bool?)ace["training_failure_stop_at_senior_expedition"]!=false};
        void RefreshTfEnabled(){var on=tfRestart.IsChecked==true;tfIgnoreWisdom.IsEnabled=on;tfStopSenior.IsEnabled=on;}
        RefreshTfEnabled();
        void WriteTf(){
            if(syncingTf)return;
            ace["restart_after_training_failure"]=tfRestart.IsChecked==true;
            ace["training_failure_ignore_wisdom"]=tfIgnoreWisdom.IsChecked==true;
            ace["training_failure_stop_at_senior_expedition"]=tfStopSenior.IsChecked==true;
            RefreshTfEnabled();Emit();
        }
        tfRestart.IsCheckedChanged+=(_,_)=>WriteTf();
        tfIgnoreWisdom.IsCheckedChanged+=(_,_)=>WriteTf();
        tfStopSenior.IsCheckedChanged+=(_,_)=>WriteTf();
        applyScreeningTrainingFailure=tf=>{
            if(tf==null)return;
            syncingTf=true;
            var en=(bool?)tf["enabled"]==true;
            var iw=(bool?)tf["ignore_wisdom"]!=false;
            var ss=(bool?)tf["stop_at_senior_expedition"]!=false;
            tfRestart.IsChecked=en;tfIgnoreWisdom.IsChecked=iw;tfStopSenior.IsChecked=ss;
            syncingTf=false;
            ace["restart_after_training_failure"]=en;
            ace["training_failure_ignore_wisdom"]=iw;
            ace["training_failure_stop_at_senior_expedition"]=ss;
            RefreshTfEnabled();Emit();
        };
        var tfToggle=WithDirtyDot(tfRestart,BoolDirty((bool?)baseline?["restart_after_training_failure"]==true,tfRestart));
        var tfWisdom=WithDirtyDot(tfIgnoreWisdom,BoolDirty((bool?)baseline?["training_failure_ignore_wisdom"]!=false,tfIgnoreWisdom));
        var tfSenior=WithDirtyDot(tfStopSenior,BoolDirty((bool?)baseline?["training_failure_stop_at_senior_expedition"]!=false,tfStopSenior));
        tfWisdom.Margin=tfSenior.Margin=new Thickness(24,0,0,0);
        var tfPanel=new StackPanel{Spacing=8,Children={tfToggle,tfWisdom,tfSenior}};
        var tfCard=DirtySubCard("训练失败自动弃养重开",tfPanel,DirtyCountSince(tfStart));

        var budgetStart=dirtyFieldDots.Count;
        var settings=ReadObject(ReadObject(policy,"cut_options"),"cut");
        var targetField=Field("目标毕业成品数（1～50 只）",targetCount,
            ScalarDirty(NumberDisplay(Math.Clamp((int?)baseline?["target_graduates"]??1,1,50)),()=>NumberDisplay(targetCount.Value)));
        var budgets=new WrapPanel{Children={targetField,Text(settings,"max_attempts","最多尝试局数",prefix),
            Text(settings,"max_tp_items","TP药最多用几瓶",prefix),Text(settings,"max_carrots","萝卜最多消耗",prefix)}};
        var budgetCard=DirtySubCard("产出目标与资源预算",budgets,DirtyCountSince(budgetStart));
        var body=new StackPanel{Spacing=10,Children={
            Note("支持首年SS前筛、训练失败自动重开、多节点杀马线与终局属性/距离/场地验货；未识别适性或属性时保底保留马匹。"),
            budgetCard,ssCard,tfCard,gradCard,status}};
        return CommonGroup(prefix+"Group","筛选后养",()=> {
            var targetNum=ace["target_graduates"]?.ToString()??"1";
            var gEnabled=ace.Obj("graduation").Bool("enabled")==true;
            var parts=new List<string>{"目标 "+targetNum+" 只"};
            if(ace["ss_sieve"] is JObject sObj)parts.Add("SS前筛"+(sObj["year1_min"]?.ToString()??"4")+"次");
            if((bool?)ace["restart_after_training_failure"]==true)parts.Add("失败重开");
            parts.Add(gEnabled?"毕业验货已开":"完整养完即毕业");
            return string.Join(" · ",parts);
        },body,description:"前筛 · 杀马重开 · 毕业门槛",dirtyCount:DirtyCountSince(start));
    }
    private Control RaceRetry(JObject options,JObject settings,string kind,string prefix)
    {
        var start=dirtyFieldDots.Count;
        var uaf=(string?)document["scenario_id"]=="uaf";
        var saved=options["race_retry"] as JObject;
        var baseline=(BaselineFor(options) as JObject)?["race_retry"] as JObject;
        var savedSettings=BaselineFor(settings) as JObject;
        bool DefaultEnabled(JObject? obj,JObject? setup)=>obj!=null
            ? (bool?)obj["enabled"]==true
            : !uaf && (kind=="career" || kind=="cut" && (bool?)setup?["debut_clock_retry"]==true);
        var enabled=new CheckBox { Name=prefix+"RaceRetryEnabled", Content="比赛失利时按以下规则重赛",
            IsChecked=DefaultEnabled(saved,settings) };
        var count=new NumericUpDown { Name=prefix+"RaceRetryMaxClockUses", Minimum=1, Maximum=5, Increment=1,
            FormatString="0",Value=saved?["max_clock_uses"]?.Type==JTokenType.Integer?(int)saved["max_clock_uses"]!:3,
            Height=34,MinHeight=0,Width=120 };
        var rescue=new CheckBox { Name=prefix+"RaceRetryRescueMaiden", Content="仍未首胜时，优先补跑推荐零胜战",
            IsChecked=(bool?)saved?["rescue_maiden"]==true, IsVisible=uaf };
        var entries=new (string key,string title,string hint)[] {
            ("debut","出道战","初级新人战。未首胜可能无法报名后续 G1。"),
            ("maiden","零胜战","首胜前的补赛。"),
            ("goal","个人目标赛","包括目标赛程里的 G1，不含出道战与剧本决赛。"),
            ("g1","自选 G1","「赛程与跑法」中的自选 G1。"),
            ("other","其他自选赛","含 G2、G3 和补粉赛事。"),
            ("finals","剧本决赛",uaf?"URA 总决赛预赛、半决赛和决赛，不含 UAF 竞技大会。":"凯旋门奖。")
        };
        string[] modes={"off","free","clock"};
        int Initial(JObject? source,string key)
        {
            if (source?["rules"] is JObject rules)
                return Math.Max(0,Array.IndexOf(modes,(string?)rules[key]??"off"));
            if (source!=null || !uaf && kind=="career") return 2;
            return key is "debut" or "maiden" ? 2 : (uaf ? 1 : 0);
        }
        var status=Note("");
        status.Name=prefix+"RaceRetryStatus";
        var pickers=new Dictionary<string,ComboBox>();
        var buttons=new WrapPanel { Orientation=Orientation.Horizontal };
        Button Preset(string name,string label)
        {
            var b=new Button {Name=prefix+name,Content=label,Margin=new Thickness(0,0,8,4)};
            PacerPolishTheme.Secondary(b);
            buttons.Children.Add(b);
            return b;
        }
        var debut=Preset("RaceRetryFirstWin","仅出道和零胜可用闹钟");
        var free=Preset("RaceRetryFree","全部仅免费");
        var every=Preset("RaceRetryEvery","全部可用闹钟");
        var rulesPanel=new StackPanel { Spacing=3,Children={buttons} };
        foreach (var (key,title,hint) in entries)
        {
            var picker=new ComboBox { Name=prefix+"RaceRetry_"+key,
                ItemsSource=new[]{"不重赛","仅免费","可用已有闹钟"}, SelectedIndex=Initial(saved,key),Width=174 };
            pickers[key]=picker;
            rulesPanel.Children.Add(SettingRow(title,hint,picker,ScalarDirty(
                modes[Initial(baseline,key)],()=>picker.SelectedIndex<0?"":modes[picker.SelectedIndex])));
        }
        var intro=Note("每局共用预算。免费重赛不扣次数，恢复原局不会重置。只使用已有闹钟，不购买、不用萝卜。");
        var body=new StackPanel{Spacing=8,Children={
            WithDirtyDot(enabled,BoolDirty(DefaultEnabled(baseline,savedSettings),enabled)),
            SettingRow("每局闹钟上限","1 到 5 个，达到上限后仅可免费重赛。",count,
                ScalarDirty(NumberDisplay((int?)baseline?["max_clock_uses"]??3),()=>NumberDisplay(count.Value))),
            intro,rulesPanel
        }};
        if (uaf)
        {
            body.Children.Add(WithDirtyDot(rescue,BoolDirty((bool?)baseline?["rescue_maiden"]==true,rescue)));
            body.Children.Add(Note("勾选后，如果出道战或零胜战失利，或育成主页提示仍未首胜，脚本会核对推荐零胜战的场地和距离适性。确认匹配后才会占用一个非目标日参赛。是否使用闹钟由重赛设置单独决定。"));
        }
        body.Children.Add(status);
        bool dirty=false, filling=false;
        void Refresh()
        {
            rulesPanel.IsEnabled=enabled.IsChecked==true;
            count.IsEnabled=rulesPanel.IsEnabled && pickers.Values.Any(p=>p.SelectedIndex==2);
            status.Text=enabled.IsChecked!=true ? "重赛已关闭，不使用闹钟。"
                : !count.IsEnabled ? "当前没有赛事允许消耗闹钟。"
                : "可使用闹钟　"+string.Join("、",entries.Where(e=>pickers[e.key].SelectedIndex==2).Select(e=>e.title));
        }
        bool Commit()
        {
            if(!dirty)return true;
            if(count.Value is not decimal value || value!=decimal.Truncate(value)||value<1||value>5 ||
                pickers.Values.Any(p=>p.SelectedIndex<0))
            {
                status.Text="请核对每类赛事和 1 至 5 的闹钟上限。";
                return false;
            }
            var config=Object(options,"race_retry");
            config["enabled"]=enabled.IsChecked==true;
            config["max_clock_uses"]=(int)value;
            var rules=new JObject();
            foreach(var pair in pickers)rules[pair.Key]=modes[pair.Value.SelectedIndex];
            config["rules"]=rules;
            if (uaf) config["rescue_maiden"]=rescue.IsChecked==true;
            dirty=false;
            Refresh();
            Emit();
            return true;
        }
        void Changed()
        {
            if(filling)return;
            dirty=true;
            PendingChanged?.Invoke();
            Commit();
        }
        void SetAll(int mode,bool first=false)
        {
            filling=true;
            try { foreach(var pair in pickers)pair.Value.SelectedIndex=first && (pair.Key is "debut" or "maiden")?2:mode; }
            finally { filling=false; }
            Changed();
        }
        enabled.IsCheckedChanged+=(_,_)=>Changed();
        count.ValueChanged+=(_,_)=>Changed();
        rescue.IsCheckedChanged+=(_,_)=>Changed();
        foreach(var picker in pickers.Values)picker.SelectionChanged+=(_,_)=>Changed();
        debut.Click+=(_,_)=>SetAll(1,true);
        free.Click+=(_,_)=>SetAll(1);
        every.Click+=(_,_)=>SetAll(2);
        polishPendingReaders.Add(()=>dirty?new[]{"race_retry.max_clock_uses"}:Array.Empty<string>());
        handoffCommits.Add(Commit);
        Refresh();
        string Summary()=>CareerRunSettings.ClockSummary(options,defaultEnabled:DefaultEnabled(saved,settings));
        return CommonGroup(prefix+"RaceRetry","失败重赛 · 闹钟设置",Summary,body,
            "按比赛类型指定是否使用闹钟",DirtyCountSince(start));
    }
    private static string HandoffSummary(JObject options)
    {
        if(options["manual_handoff"] is not JObject handoff)return "未设置";
        var labels=new List<string>();
        if((bool?)handoff["first_arc"]==true)labels.Add("旧首凯停点");
        if((bool?)handoff["final_arc"]==true)labels.Add("旧末凯交接");
        var dates=(handoff["dates"] as JArray??new JArray()).OfType<JObject>().Where(x=>(bool?)x["enabled"]!=false).ToList();
        if(dates.Count>0)labels.Add(dates.Count==1?UmaCareerPauseDates.Describe(dates[0]):$"{dates.Count} 个日期");
        return labels.Count==0?"未设置":string.Join(" · ",labels);
    }
    private Control ParentFactorSettings(JObject options,string prefix)
    {
        var automatic=(bool?)options["terminal_skills"];
        var explicitDisabled=(bool?)options["factor_plan_disabled"]==true;
        var plan=FactorPlanPicker.EffectiveCareerPlan(options);
        if(!explicitDisabled && plan==null && options["factor_plan"] is JObject stale)
        {
            plan=(JObject)stale.DeepClone();
            FactorPlanPicker.ClearSpend(plan);
        }
        var factors=new FactorPlanPicker(prefix,plan,explicitDisabled:explicitDisabled);
        factors.SetFinish(automatic!=false);
        factors.Changed+=next=>
        {
            if(next==null)
            {
                options.Remove("factor_plan");
                options["factor_plan_disabled"]=true;
            }
            else
            {
                options.Remove("factor_plan_disabled");
                options["factor_plan"]=next.DeepClone();
                options["terminal_skills"]=true;
            }
            Emit();
        };
        return SettingsCard(prefix+"FactorSettingCard",factors);
    }

    private void BuildRunEditors(StackPanel body,JObject options,JObject settings,string kind,string prefix,bool aceCycle=false)
    {
        var cut=kind=="cut";var run=cut?settings:options;
        if(section is null or "ai") {
        var ai=new UmaAiOptions{Name=prefix+"AiOptions"};
        ai.Load(run["ai_options"] as JObject);
        var aiProjection=ai.Read();
        ai.Changed+=()=> {var next=ai.Read();WriteProjection(run,"ai_options",aiProjection,next);aiProjection=next;Emit();};
        if(bridge!=null) {
            ai.RefreshStatus=()=>bridge(new JObject{["action"]="ai_schema"});
            ai.ConfigureConnection=connection=>bridge((JObject)connection.DeepClone());
            var queried=false;
            ai.Loaded += async (_, _) =>
            {
                if (queried)
                    return;
                queried = true;
                try
                {
                    ai.SetProvider((await ai.RefreshStatus())["provider"] as JObject);
                }
                catch (Exception failure)
                {
                    LoggerHelper.Warning($"Could not read the AI provider status for the cycle editor: {failure.GetType().Name}");
                }
            };
        }
        SetNamedScope(ai,"决策方式随当前命名配置保存；AI 接口由本机全部配置共用，密钥不写入配置库。",text=>text.Contains("三组配置共用")||text.Contains("模式随配置1～3"));
        body.Children.Add(Section(prefix+"Ai","当前配置 · AI 决策",ai));
        }

        if(section is null or "continuation")body.Children.Add(ContinuationSettings(run,cut||aceCycle,prefix,ordinary:false,aceCycle:aceCycle));

        if(section is null or "mid_skills") {
        var catalog=EventSkillPicker.LoadCatalog(AppContext.BaseDirectory,out var catalogError);
        var midSkills=new MidSkillLearningEditor(catalog,catalogError,inlineTimingMode:section=="mid_skills"){Name=prefix+"MidSkillLearning"};
        midSkills.SetPresetSaveAvailable(false);midSkills.Load(options,cut,1);
        SetNamedScope(midSkills,"当前编辑：本命名配置的中途学技能。请使用底部“保存”；续跑沿用原局设置。",text=>text.StartsWith("当前编辑：",StringComparison.Ordinal));
        var skillProjection=midSkills.ReadDraft();var allowlist=midSkills.SkillValues;
        void OnMidSkillsChanged() {
            var next=midSkills.ReadDraft();var nextAllowlist=midSkills.SkillValues;
            // The editor clones the original settings, including legacy fields. An explicit
            // reset removes per-date keys, which a merge-only projection would resurrect.
            if(!JToken.DeepEquals(skillProjection,next))options["mid_skill_learning"]=next.DeepClone();
            skillProjection=next;
            if(!JToken.DeepEquals(allowlist,nextAllowlist)){options["early_skill_allowlist"]=nextAllowlist.DeepClone();allowlist=(JArray)nextAllowlist.DeepClone();}
            Emit();
        }
        midSkills.Changed+=OnMidSkillsChanged;
        midSkills.BindShared(options,Emit);
        polishPendingReaders.Add(()=>midSkills.HasPendingDate?new[]{"mid_skill_learning.dates"}:Array.Empty<string>());
        handoffCommits.Add(()=>{midSkills.Read();return true;});

        Border? factorHost=null;
        UmaArcSkillPolicyEditor CreateArcPolicy()
        {
            var editor=new UmaArcSkillPolicyEditor{Name=prefix+"ArcSkillPolicy"};
            void RefreshTrainee() => editor.SetEvolutionCharacter((string?)settings["character_id"], (string?)document["scenario_id"]);
            RefreshTrainee();
            refreshSummaries.Add(RefreshTrainee);
            editor.CourseHasOwnPage = section == "mid_skills" &&
                !(document["run_graph"]?["nodes"] as JArray ?? new JArray()).OfType<JObject>()
                    .Any(n => (string?)n["kind"] is "cut" or "restart");
            editor.LoadOptions(options);
            editor.TerminalControl.Name=prefix+"terminal_skills";
            var automatic=editor.TerminalSkills;
            void WriteSkills(bool validate)
            {
                var changed=editor.WriteOptions(options,validate);
                if(automatic!=editor.TerminalSkills)
                {
                    automatic=editor.TerminalSkills;
                    if(!editor.TerminalSkills && options["factor_plan"] is JObject existing)FactorPlanPicker.ClearSpend(existing);
                    // The picker owns a snapshot. Rebind when changing finish
                    // mode so an old spending allowance cannot reappear.
                    if(factorHost!=null)factorHost.Child=ParentFactorSettings(options,prefix);
                    changed=true;
                }
                if(changed)Emit();
            }
            editor.Changed+=()=>WriteSkills(false);
            editor.BindShared(options,Emit);
            handoffCommits.Add(()=>{WriteSkills(true);return true;});
            return editor;
        }

        if(section=="mid_skills") {
            var timingStack=new StackPanel {Spacing=12};
            var openLists=new Button { Name=prefix+"ManageSharedSkillLists",Content="管理技能清单 ›" };
            PacerPolishTheme.Secondary(openLists);
            openLists.Click+=(_,_)=>openLists.FindLogicalAncestorOfType<PacerCenterLayout>()?.OpenSkillLibrary(null);
            var heading=new DockPanel();
            DockPanel.SetDock(openLists,Dock.Right);
            heading.Children.Add(openLists);heading.Children.Add(Heading("学技计划"));
            timingStack.Children.Add(heading);
            timingStack.Children.Add(PacerPolishTheme.TextBlock("中途学技只买符合条件的目标技能。同日有人工交接时优先停下。",PacerPolishTheme.HintSize,PacerPolishTheme.Sub));
            midSkills.Name=prefix+"MidSkills";
            timingStack.Children.Add(midSkills);
            if(!cut) {
                var line=new Border {Height=1};
                PacerPolishTheme.Bind(line,Border.BackgroundProperty,PacerPolishTheme.Line);
                timingStack.Children.Add(line);
                timingStack.Children.Add(CreateArcPolicy());
            }
            body.Children.Add(SettingsCard(prefix+"SkillTimingCard",timingStack));
            if(!cut && (string?)document["purpose_id"]=="parent_career")
            {
                factorHost=new Border { Child=ParentFactorSettings(options,prefix) };
                body.Children.Add(factorHost);
            }
        } else {
            body.Children.Add(Section(prefix+"MidSkills","育成中学习 · 名单、时间与预算",midSkills));
            if(!cut)body.Children.Add(Section(prefix+"ArcCmSkillPolicy","育成结束时",CreateArcPolicy()));
        }
        }

        if(section is "custom_races") {
        if(!cut)body.Children.Add(SettingsCard(prefix+"RaceRetryCard",RaceRetry(options,settings,kind,prefix)));
        var raceEditor=new UmaCustomRaceCalendarEditor(options,kind,prefix,Emit,(string?)document["scenario_id"]=="uaf"){Name=prefix+"RaceCalendar"};
        body.Children.Add(raceEditor);
        }
    }

    private Control ContinuationSettings(JObject run,bool allowRestart,string prefix,bool ordinary=false,bool aceCycle=false)
    {
        var continuation=new UmaContinuationOptions((string?)document["scenario_id"]=="uaf"){Name=prefix+"Continuation"};
        // SetMode can reset failure choices, so apply it before loading the original draft.
        continuation.SetMode(allowRestart,aceCycle);continuation.Load(run["continuation"] as JObject);
        var continuationProjection=continuation.ReadDraft();
        var savedContinuation=(BaselineFor(run) as JObject)?["continuation"] as JObject;
        var savedProjection=continuationProjection;
        if(!JToken.DeepEquals(savedContinuation,run["continuation"] as JObject)){
            // Project the saved values through the same defaults without
            // altering the live editor's hidden picker selections.
            var savedEditor=new UmaContinuationOptions((string?)document["scenario_id"]=="uaf");
            savedEditor.SetMode(allowRestart,aceCycle);savedEditor.Load(savedContinuation);
            savedProjection=savedEditor.ReadDraft();
        }
        void SaveContinuation() {
            var next=continuation.ReadDraft();
            if(JToken.DeepEquals(continuationProjection,next))return;
            WriteProjection(run,"continuation",continuationProjection,next);continuationProjection=next;Emit();
        }
        continuation.TemplateApplied+=tf=>{
            SaveContinuation();
            if(applyScreeningTrainingFailure!=null) {
                applyScreeningTrainingFailure(tf);
            } else if(aceCycle&&tf!=null) {
                var aceNode=document.Obj("run_graph").Arr("nodes")?.OfType<JObject>().FirstOrDefault(n=>n["ace_cycle"] is JObject)?["ace_cycle"] as JObject;
                if(aceNode!=null) {
                    aceNode["restart_after_training_failure"]=(bool?)tf["enabled"]==true;
                    aceNode["training_failure_ignore_wisdom"]=(bool?)tf["ignore_wisdom"]!=false;
                    aceNode["training_failure_stop_at_senior_expedition"]=(bool?)tf["stop_at_senior_expedition"]!=false;
                    Emit();
                }
            }
        };
        ObserveInputs(continuation,SaveContinuation);
        handoffCommits.Add(()=>{
            if(!continuation.TryValidateForSave(out var validated))return false;
            if(validated!=null&&!JToken.DeepEquals(continuationProjection,validated)) {
                WriteProjection(run,"continuation",continuationProjection,validated);
                continuationProjection=validated;
                Emit();
            }
            return true;
        });
        var comparison=TokenDirty(savedProjection,()=>continuationProjection);
        return CommonGroup(prefix+"ContinuationSection",ordinary?
            (allowRestart?(aceCycle?"分阶段筛选":"刷切筛选与续养"):"育成检查点"):
            "当前方案 · 育成检查点",
            ()=>continuation.Summary,continuation,
            description:allowRestart?"设置检查日期、达标要求和未达标处理。":"按日期记录育成进度，也可设置未达标时暂停。",
            dirtyCount:()=>comparison.IsDirty()?1:0,expanded:!ordinary&&section!=null&&section!="ordinary",exactCount:false);
    }

    private static void WriteProjection(JObject owner,string key,JObject previous,JObject current)
    {
        if(JToken.DeepEquals(previous,current))return;
        if(owner[key] is not JObject target) {owner[key]=current.DeepClone();return;}
        ApplyProjectionChanges(target,previous,current);
    }
    private static void ApplyProjectionChanges(JObject target,JObject previous,JObject current)
    {
        foreach(var property in current.Properties()) {
            var before=previous[property.Name];if(JToken.DeepEquals(before,property.Value))continue;
            if(property.Value is JObject value&&before is JObject prior&&target[property.Name] is JObject original)ApplyProjectionChanges(original,prior,value);
            else if(property.Value is JArray values&&before is JArray priorValues&&target[property.Name] is JArray originals)target[property.Name]=ProjectArray(originals,priorValues,values);
            else target[property.Name]=property.Value.DeepClone();
        }
    }
    private static JArray ProjectArray(JArray originals,JArray previous,JArray current)
    {
        var available=Enumerable.Range(0,previous.Count).ToList();var mapping=new Dictionary<int,int>();
        for(var i=0;i<current.Count;i++) {
            var match=available.FirstOrDefault(n=>JToken.DeepEquals(previous[n],current[i]),-1);
            if(match>=0){mapping[i]=match;available.Remove(match);}
        }
        var remaining=Enumerable.Range(0,current.Count).Where(i=>!mapping.ContainsKey(i)).ToArray();
        if(remaining.Length==available.Count)for(var n=0;n<remaining.Length;n++)mapping[remaining[n]]=available[n];
        var result=new JArray();
        for(var i=0;i<current.Count;i++) {
            if(mapping.TryGetValue(i,out var old)&&old<originals.Count) {
                var value=originals[old].DeepClone();
                if(value is JObject target&&previous[old] is JObject before&&current[i] is JObject next)ApplyProjectionChanges(target,before,next);
                else if(!JToken.DeepEquals(previous[old],current[i]))value=current[i].DeepClone();
                result.Add(value);
            } else result.Add(current[i].DeepClone());
        }
        return result;
    }
}
