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

namespace MFAAvalonia.Helper;

public sealed partial class ParentLocalRouteView
{
    private readonly PedigreeNodeCard targetCard=new("target","育成目标");
    private readonly ContentControl targetCharacterEditor=new(){Name="PedigreeTargetCharacterEditor"};
    private readonly StackPanel targetInspector=new(){Name="PedigreeTargetInspector",Spacing=8};
    private readonly StackPanel editorPool=new(){Name="PedigreeEditorPool",IsVisible=false};
    private readonly ContentControl inspectorContent=new(){Name="PedigreeInspectorContent",HorizontalContentAlignment=HorizontalAlignment.Stretch};
    private readonly TextBlock inspectorTitle=Note("选择一个节点查看或编辑");
    private readonly Border inspector=new(){Name="PedigreeInspector",Padding=new Thickness(12),BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(10),IsVisible=false};
    private readonly Grid workspace=new(){Name="PedigreeWorkspace",RowSpacing=10,ColumnSpacing=14};
    private readonly PedigreeGraph graph;
    private readonly Slot[] slots;

    private void RefreshVisualCards()
    {
        if(graph==null!)return;
        var l4ByGp=new Dictionary<int,JArray>();
        foreach(var gi in new[]{1,2,4,5})
        {
            var (l4,l5)=slots[gi].BuildClientAncestors(slots[gi/3*3].IsFinished);
            l4ByGp[gi]=l4;
            graph.SetAncestorData(gi,l4,l5);
            var gpConf=new Dictionary<string,int>(StringComparer.Ordinal);
            var gpPlan=new Dictionary<string,int>(StringComparer.Ordinal);
            foreach(var item in l4.OfType<JObject>().Concat(l5.OfType<JObject>()))
            {
                if(item["red_factor"] is not JObject rf)continue;
                var fk=Str(rf["factor_key"]);var st=Number(rf["stars"])??0;
                if(fk.Length==0||st<=0)continue;
                if(Str(item["source"])=="library_snapshot")gpConf[fk]=gpConf.GetValueOrDefault(fk)+st;
                else if(Str(item["source"])=="planned_budget")gpPlan[fk]=gpPlan.GetValueOrDefault(fk)+st;
            }
            var gpGrid=BuildClientAptitudeGrid(slots[gi].CharacterId,slots[gi].SelectedVariantId,gpConf,gpPlan);
            slots[gi].ApplyClientVisuals(gpGrid);
        }
        foreach(var pi in new[]{0,3})
        {
            var pConf=new Dictionary<string,int>(StringComparer.Ordinal);
            var pPlan=new Dictionary<string,int>(StringComparer.Ordinal);
            foreach(var ci in new[]{pi+1,pi+2})
            {
                slots[ci].AccumulateDirectRedStars(pConf,pPlan);
                if(l4ByGp.TryGetValue(ci,out var l4Arr))
                {
                    foreach(var item in l4Arr.OfType<JObject>())
                    {
                        if(item["red_factor"] is not JObject rf)continue;
                        var fk=Str(rf["factor_key"]);var st=Number(rf["stars"])??0;
                        if(fk.Length==0||st<=0)continue;
                        if(Str(item["source"])=="library_snapshot")pConf[fk]=pConf.GetValueOrDefault(fk)+st;
                        else if(Str(item["source"])=="planned_budget")pPlan[fk]=pPlan.GetValueOrDefault(fk)+st;
                    }
                }
            }
            var pGrid=BuildClientAptitudeGrid(slots[pi].CharacterId,slots[pi].SelectedVariantId,pConf,pPlan);
            slots[pi].ApplyClientVisuals(pGrid);
        }
        var tConf=new Dictionary<string,int>(StringComparer.Ordinal);
        var tPlan=new Dictionary<string,int>(StringComparer.Ordinal);
        var pTot=new Dictionary<string,int>(StringComparer.Ordinal);
        var gTot=new Dictionary<string,int>(StringComparer.Ordinal);
        for(var i=0;i<6;i++)
        {
            var subConf=new Dictionary<string,int>(StringComparer.Ordinal);
            var subPlan=new Dictionary<string,int>(StringComparer.Ordinal);
            slots[i].AccumulateDirectRedStars(subConf,subPlan);
            foreach(var kv in subConf){tConf[kv.Key]=tConf.GetValueOrDefault(kv.Key)+kv.Value;if(i is 0 or 3)pTot[kv.Key]=pTot.GetValueOrDefault(kv.Key)+kv.Value;else gTot[kv.Key]=gTot.GetValueOrDefault(kv.Key)+kv.Value;}
            foreach(var kv in subPlan){tPlan[kv.Key]=tPlan.GetValueOrDefault(kv.Key)+kv.Value;if(i is 0 or 3)pTot[kv.Key]=pTot.GetValueOrDefault(kv.Key)+kv.Value;else gTot[kv.Key]=gTot.GetValueOrDefault(kv.Key)+kv.Value;}
        }
        var tManual=cells.Where(c=>c.ManualRank!=null).ToDictionary(c=>c.FactorKey,c=>c.ManualRank!,StringComparer.Ordinal);
        var tVid=Str(StrId(targetVariant));
        var tGrid=BuildClientAptitudeGrid(Number(context()["target_character_id"]),tVid,tConf,tPlan,tManual);
        targetCard.SetAptitudeGrid(tGrid);
        targetCard.SetAffinityBadge(null);
        var chaseKeys=GridSpecs.Where(s=>chaseSToggles.TryGetValue(s.FactorKey,out var btn)&&btn.IsChecked==true).Select(s=>s.FactorKey).ToArray();
        if(chaseKeys.Length>0)
        {
            var parts=new List<string>();
            var badgeParts=new List<string>();
            foreach(var fk in chaseKeys)
            {
                var ps=pTot.GetValueOrDefault(fk,0);var gs=gTot.GetValueOrDefault(fk,0);var tot=ps+gs;
                var tier=tot>=12?"高星池":tot>=6?"中星池":tot>=1?"偏薄(<6★)":"未配0★";
                parts.Add($"{ShortFactorTag(fk)}S：{tot}★（亲{ps}+祖{gs}·{tier}）");
                badgeParts.Add($"{ShortFactorTag(fk)}{tot}★");
            }
            chaseSSummaryText.Text="已选追 S（待核对预览）："+string.Join(" | ",parts);
            targetCard.SetSubBadge("追S "+string.Join("·",badgeParts.Take(2))+(badgeParts.Count>2?$" +{badgeParts.Count-2}":""));
        }
        else
        {
            chaseSSummaryText.Text="局中追 S 目标（不占开局 6 槽名额；靠双亲+祖辈叠加红星在继承事件触发 S）。";
            targetCard.SetSubBadge(FormatUpgradeSubBadge(tGrid));
        }
    }

    public void SetTargetEditor(Control editor){if(targetCharacterEditor.Content is Control prior)targetCharacterEditor.Content=null;targetCharacterEditor.Content=editor;editor.IsVisible=true;}
    public void ShowTargetEditor(){ShowInspector(targetInspector,"育成目标与十格适性");targetCard.Select(true);foreach(var slot in slots)slot.Select(false);}
    private void ShowNode(int index){ShowInspector(slots[index].EditorView,Titles[index]);targetCard.Select(false);for(var i=0;i<slots.Length;i++)slots[i].Select(i==index);}
    private void ShowInspector(Control editor,string title){if(inspectorContent.Content is Control previous){inspectorContent.Content=null;previous.IsVisible=false;editorPool.Children.Add(previous);}editorPool.Children.Remove(editor);editor.IsVisible=true;inspectorContent.Content=editor;inspectorTitle.Text=title;inspector.IsVisible=true;LayoutInspector();if(Bounds.Width<(memberMode?1240:1380))Dispatcher.UIThread.Post(()=>{if(inspector.IsVisible)inspector.BringIntoView();});}
    public void CloseInspector()=>HideInspector();
    private void HideInspector(){if(inspectorContent.Content is Control previous){inspectorContent.Content=null;previous.IsVisible=false;editorPool.Children.Add(previous);}inspector.IsVisible=false;targetCard.Select(false);foreach(var slot in slots)slot.Select(false);LayoutInspector();Dispatcher.UIThread.Post(()=>graph.BringIntoView());}
    private bool? lastInspectorSide;
    private void LayoutInspector(){var side=inspector.IsVisible&&PacerLayoutGuard.NextNarrow(Bounds.Width,memberMode?1240:1380,lastInspectorSide.HasValue?!lastInspectorSide.Value:null,24)==false;if(lastInspectorSide==side&&workspace.ColumnDefinitions.Count>0)return;lastInspectorSide=side;workspace.ColumnDefinitions=new(side?(memberMode?"*,380":"*,420"):"*");workspace.RowDefinitions=new(side?"Auto":"Auto,Auto");Grid.SetColumn(graph,0);Grid.SetRow(graph,0);Grid.SetColumn(inspector,side?1:0);Grid.SetRow(inspector,side?0:1);}
    private void RefreshTargetCard()
    {
        var row=characters.FirstOrDefault(x=>Number(x["character_id"])==Number(context()["target_character_id"]));
        var variant=(targetVariant.SelectedItem as Choice)?.Id??"";
        targetCard.SetIdentity(row==null?"点击选择育成目标":CharacterLabel(row),OutfitName(row,variant),Portrait(row,variant));
        targetCard.SetState("本次育成目标");
        var active=cells.Where(c=>c.IsGoalActive).ToArray();
        var locked=cells.Where(c=>c.IsAvoidA).ToArray();
        string badge;
        if(active.Length==0)
            badge=locked.Length>0?$"🔒防污染{locked.Length}项":"不改适性";
        else
        {
            badge=active.Length<=2?string.Join(" · ",active.Select(c=>c.ShortTag())):string.Join(" · ",active.Take(2).Select(c=>c.ShortTag()))+$" +{active.Length-2}项";
            if(locked.Length>0)badge+=$" · 🔒防污染{locked.Length}项";
        }
        targetCard.SetRed(null,true,planned:badge);
    }
    private static string OutfitName(JObject? character,string variant){if(variant.Length==0)return "衣装未指定";var outfit=(character?["outfits"] as JArray??new()).OfType<JObject>().FirstOrDefault(x=>Str(x["variant_id"])==variant);var name=Str(outfit?["name"]);return name.Length>0?name:"衣装资料待核对";}
    private static string Portrait(JObject? character,string variant){var values=(character?["outfits"] as JArray??new()).OfType<JObject>();var id=variant.Length>0?variant:Str(values.FirstOrDefault()?["variant_id"]);if(id.Length!=6||!id.All(char.IsDigit))return "";var path=System.IO.Path.Combine(AppContext.BaseDirectory,"resource","portraits",id+".png");return System.IO.File.Exists(path)?path:"";}
    private void ApplyLocks(){foreach(var side in new[]{0,3}){var locked=slots[side].IsFinished;slots[side].SetLocked(false);slots[side+1].SetLocked(locked);slots[side+2].SetLocked(locked);}}
    private sealed class Slot : Border
    {
        private static readonly Choice[] StarChoices=[new("0","0★"),new("1","1★"),new("2","2★"),new("3","3★")];
        private readonly ParentLocalRouteView owner;private readonly int index;private bool applying,locked;
        private readonly ComboBox kind=new(){ItemsSource=new[]{"未选","库内成品","待培养角色","吗哩吗哩参考"},SelectedIndex=0};
        private readonly TextBox search=new(){Watermark="输入角色、衣装或记录编号筛选"};
        private readonly ComboBox selection=new(){HorizontalAlignment=HorizontalAlignment.Stretch};
        private readonly ComboBox variant=new(){HorizontalAlignment=HorizontalAlignment.Stretch};
        private readonly ComboBox redFactor=new(){HorizontalAlignment=HorizontalAlignment.Stretch};
        private readonly StackPanel redGoal=new(){Spacing=4};
        private readonly NumericUpDown stars=new(){Minimum=0,Maximum=3,Value=0,Increment=1,FormatString="0",Width=120};
        private readonly TextBlock state=Note("快照资料未齐"),detail=Note(""),ancestorReadOnlyNote=Note("");
        private readonly Button wins=new(){Content="编辑实际胜场",IsEnabled=false},rebreed=new(){Content="调整祖辈并规划重育",IsVisible=false};
        private readonly Button external=new(){Content="用吗哩吗哩补这一侧"};
        private readonly StackPanel editor=new(){Spacing=5};private JObject? retained;
        private readonly StackPanel ancestorBudgetBox=new(){Spacing=5,IsVisible=false};
        private readonly Expander l5Expander=new(){Header="第 5 层曾曾祖辈红星预算（抬本祖辈开局适性）",IsExpanded=false};
        private readonly ComboBox[] l4Factor=new ComboBox[2],l4Stars=new ComboBox[2];
        private readonly ComboBox[] l5Factor=new ComboBox[4],l5Stars=new ComboBox[4];
        private readonly Button clearBudgets=new(){Content="清空第4/5层预算",FontSize=11,Padding=new Thickness(8,3)};
        private readonly PedigreeNodeCard compact;
        private JObject? evidence;
        public StackPanel EditorView {get;}=new(){Spacing=7};
        public int? ReferenceCharacter {get;set;}
        public bool IsManualReference=>ReferenceCharacter!=null&&Kind==null&&!locked;
        public bool IsLockedCandidate=>!locked&&(Kind is "entry" or "external"||(Kind=="planned"&&CharacterId!=null));
        public string ShortLockLabel()
        {
            var name=Kind=="external"
                ?Str(ExternalIdentity?["character_name"]??ExternalFact?["character_name"])
                :Str((selection.SelectedItem as Choice)?.Row?["character_name"]??(selection.SelectedItem as Choice)?.Row?["name"]);
            if(name.Length==0&&CharacterId is int cid)
                name=Str(owner.characters.FirstOrDefault(c=>Number(c["character_id"])==cid)?["name"]);
            return name.Length>0?$"{Titles[index]} {name}":Titles[index];
        }
        public int? CharacterId=>Number(evidence?["character_id"])
            ??(Kind=="external"||ExternalBranch?ExternalCharacterId():Number((selection.SelectedItem as Choice)?.Row?["character_id"]))
            ??Number(retained?["character_id"])??ReferenceCharacter;
        public string SelectedVariantId=>Str(evidence?["variant_id"]) is {Length:>0} ev?ev
            :(IsFinished||ExternalBranch?Str((ExternalBranch?ExternalIdentity:(selection.SelectedItem as Choice)?.Row)?["variant_id"]):(variant.SelectedItem as Choice)?.Id??"");
        public string? Kind=>kind.SelectedIndex switch{1=>"entry",2=>"planned",3=>"external",_=>null};
        public bool IsFinished=>Kind=="entry"||ExternalEntry!=null;
        private JObject? ExternalEntry=>Kind=="external"?retained?["entry"] as JObject:null;
        private JObject? ExternalFact=>index%3==0||Kind=="external"?ExternalEntry?["self"] as JObject:
            locked?(owner.slots[index/3*3].ExternalEntry?["parents"] as JArray)?.ElementAtOrDefault(index%3-1) as JObject:null;
        private JObject? ExternalIdentity=>ExternalEntry??ExternalFact;
        private bool ExternalBranch=>Kind=="external"||locked&&index%3!=0&&owner.slots[index/3*3].ExternalEntry!=null;
        private int? ExternalCharacterId()=>int.TryParse(Str(ExternalIdentity?["character_id"]??ExternalFact?["character_id"]),out var id)?id:null;
        public Slot(ParentLocalRouteView owner,int index)
        {
            this.owner=owner;this.index=index;Name="LocalRouteSlot_"+Keys[index];compact=new PedigreeNodeCard(Keys[index],Titles[index]);compact.Click+=(_,_)=>owner.ShowNode(index);Child=compact;
            kind.Name="LocalRouteKind_"+Keys[index];search.Name="LocalRouteSearch_"+Keys[index];selection.Name="LocalRouteChoice_"+Keys[index];variant.Name="LocalRouteVariant_"+Keys[index];stars.Name="LocalRouteStars_"+Keys[index];redFactor.Name="LocalRouteRedFactor_"+Keys[index];wins.Name="LocalRouteWins_"+Keys[index];rebreed.Name="LocalRouteRebreed_"+Keys[index];state.Name="LocalRouteState_"+Keys[index];
            var redPresetRow=new WrapPanel();
            foreach(var (fk,st,lbl,tag) in new[]{("red:中距离",3,"中3★","mid3"),("red:泥地",3,"泥3★","dirt3"),("red:英里",3,"英3★","mile3"),("red:长距离",3,"长3★","long3"),("",0,"清零","clear")})
            {
                var pBtn=new Button{Name=$"LocalRoutePreset_{Keys[index]}_{tag}",Content=lbl,FontSize=11,Padding=new Thickness(6,2),Margin=new Thickness(0,2,5,0)};
                CompactSecondary(pBtn);pBtn.Click+=(_,_)=>{
                    applying=true;
                    try{if(st>0&&(redFactor.ItemsSource as IEnumerable<Choice>)?.FirstOrDefault(x=>x.Id==fk) is Choice c)redFactor.SelectedItem=c;stars.Value=st;}
                    finally{applying=false;}
                    owner.Changed();
                };
                redPresetRow.Children.Add(pBtn);
            }
            foreach(var button in new[]{wins,rebreed,external,clearBudgets})CompactSecondary(button);
            EditorView.Name="PedigreeNodeEditor_"+Keys[index];EditorView.Children.Add(state);editor.Children.Add(kind);editor.Children.Add(search);editor.Children.Add(selection);editor.Children.Add(variant);redGoal.Children.Add(Note("计划培养的红因子；0 星表示未指定，不计入已确认红星"));redGoal.Children.Add(redFactor);redGoal.Children.Add(stars);redGoal.Children.Add(redPresetRow);editor.Children.Add(redGoal);
            ancestorReadOnlyNote.FontSize=11;ancestorReadOnlyNote.IsVisible=false;
            if(index is 1 or 2 or 4 or 5)
            {
                ancestorBudgetBox.Name="LocalRouteAncestorBudgets_"+Keys[index];
                var l4Note=Note("第 4 层曾祖辈红星预算（抬亲代开局适性，如 泥G→泥D / 英B）");l4Note.FontWeight=FontWeight.SemiBold;
                ancestorBudgetBox.Children.Add(l4Note);
                for(var j=0;j<2;j++)ancestorBudgetBox.Children.Add(MakeBudgetRow($"第4层#{j+1}",out l4Factor[j],out l4Stars[j],$"LocalRouteL4_{Keys[index]}_{j}"));
                var l5Stack=new StackPanel{Spacing=4};
                for(var k=0;k<4;k++)l5Stack.Children.Add(MakeBudgetRow($"第5层#{k+1}",out l5Factor[k],out l5Stars[k],$"LocalRouteL5_{Keys[index]}_{k}"));
                l5Expander.Name="LocalRouteL5BudgetExpander_"+Keys[index];
                l5Expander.Content=l5Stack;
                ancestorBudgetBox.Children.Add(l5Expander);
                clearBudgets.Name="LocalRouteClearBudgets_"+Keys[index];
                clearBudgets.Click+=(_,_)=>{applying=true;try{ResetBudgetControls();}finally{applying=false;}owner.Changed();};
                ancestorBudgetBox.Children.Add(clearBudgets);
                editor.Children.Add(ancestorBudgetBox);
            }
            EditorView.Children.Add(editor);EditorView.Children.Add(ancestorReadOnlyNote);EditorView.Children.Add(detail);EditorView.Children.Add(rebreed);EditorView.Children.Add(wins);
            external.Name="LocalRouteExternal_"+Keys[index];EditorView.Children.Add(external);
            external.Click+=(_,_)=>owner.externalPanel.ShowSlot(index,Titles[index]);
            kind.SelectionChanged+=(_,_)=>{if(applying)return;retained=null;RefreshChoices();owner.Changed();};search.TextChanged+=(_,_)=>RefreshChoices();selection.SelectionChanged+=(_,_)=>{if(applying)return;retained=null;RefreshVariants();if(index%3==0&&Kind=="entry"){owner.slots[index+1].ReferenceCharacter=null;owner.slots[index+2].ReferenceCharacter=null;}owner.Changed();};variant.SelectionChanged+=(_,_)=>{if(!applying)owner.Changed();};redFactor.SelectionChanged+=(_,_)=>{if(!applying)owner.Changed();};stars.ValueChanged+=(_,_)=>{if(!applying)owner.Changed();};wins.Click+=async(_,_)=>await owner.EditRaces(index);
            rebreed.Click+=(_,_)=>{var character=CharacterId;Load(new JObject{["kind"]="planned",["character_id"]=character is int id?new JValue(id):JValue.CreateNull(),["variant_id"]=null,["red_target"]=null});owner.Changed();detail.Text="此槽已改为待培养；下面调整的是未来祖辈，原成品记录保持原样。";};RefreshChoices();
        }
        private Control MakeBudgetRow(string lbl,out ComboBox fBox,out ComboBox sBox,string prefix)
        {
            var f=new ComboBox{Name=prefix+"_Factor",HorizontalAlignment=HorizontalAlignment.Stretch};
            var s=new ComboBox{Name=prefix+"_Stars",Width=78,ItemsSource=StarChoices,SelectedIndex=0};
            f.SelectionChanged+=(_,_)=>{
                if(applying)return;
                var hasF=!string.IsNullOrEmpty((f.SelectedItem as Choice)?.Id);
                if(hasF&&s.SelectedIndex==0){applying=true;try{s.SelectedIndex=3;}finally{applying=false;}}
                else if(!hasF&&s.SelectedIndex!=0){applying=true;try{s.SelectedIndex=0;}finally{applying=false;}}
                owner.Changed();
            };
            s.SelectionChanged+=(_,_)=>{if(!applying)owner.Changed();};
            fBox=f;sBox=s;
            var grid=new Grid{ColumnDefinitions=new("56,*,Auto"),ColumnSpacing=6};
            var cap=Note(lbl);cap.VerticalAlignment=VerticalAlignment.Center;cap.FontSize=11;
            grid.Children.Add(cap);Grid.SetColumn(f,1);grid.Children.Add(f);Grid.SetColumn(s,2);grid.Children.Add(s);
            return grid;
        }
        private Choice[] BudgetFactorChoices()=>[new Choice("","未设"),..owner.redFactorChoices];
        private void ResetBudgetControls()
        {
            foreach(var box in l4Factor)if(box!=null)box.SelectedIndex=0;
            foreach(var box in l4Stars)if(box!=null)box.SelectedIndex=0;
            foreach(var box in l5Factor)if(box!=null)box.SelectedIndex=0;
            foreach(var box in l5Stars)if(box!=null)box.SelectedIndex=0;
        }
        private void UpdateAncestorUiVisibility()=>ancestorBudgetBox.IsVisible=(index is 1 or 2 or 4 or 5)&&!locked&&!IsFinished;
        public void Select(bool selected)=>compact.Select(selected);
        public void SetLocked(bool value){var wasLocked=locked;locked=value;if(value&&!wasLocked)ReferenceCharacter=null;editor.IsVisible=external.IsVisible=!value;rebreed.IsVisible=index%3==0&&IsFinished;UpdateAncestorUiVisibility();if(value&&!wasLocked&&ExternalBranch)state.Text="吗哩吗哩祖辈参考";else if(value&&state.Text=="快照资料未齐")state.Text="随成品亲代展开真实快照，核对后显示";RefreshCompact();}
        public void ClearEvidence(){evidence=null;wins.IsEnabled=false;compact.SetAffinityBadge(null);ancestorReadOnlyNote.IsVisible=false;state.Text=ExternalBranch?(locked?"吗哩吗哩祖辈参考":"吗哩吗哩 · 待确认可借"):locked?"随成品亲代展开真实快照，待核对":Kind=="entry"&&owner.ForeignLibrary?"原成品来自另一份库，待重新关联":Kind=="planned"?"待培养（方案）":ReferenceCharacter!=null?"手动参考（未确认持有）":"快照资料未齐 / 账号状态待核对";detail.Text="";RefreshCompact();}
        public void RefreshEntries(){if(Kind=="entry")RefreshChoices();}
        public void RefreshCharacters(){if(Kind=="planned")RefreshChoices();else RefreshRedFactors();RefreshCompact();}
        private void RefreshCompact()
        {
            var character=owner.characters.FirstOrDefault(x=>Number(x["character_id"])==CharacterId);
            var source=ExternalBranch?ExternalIdentity:(selection.SelectedItem as Choice)?.Row;
            var vid=Str(evidence?["variant_id"]);
            if(vid.Length==0)vid=IsFinished||ExternalBranch?Str(source?["variant_id"]):(variant.SelectedItem as Choice)?.Id??"";
            var display=Str(evidence?["display_name"]);
            if(display.Length==0)display=Str(source?["character_name"]??ExternalFact?["character_name"]);
            var clothing=ExternalBranch?Str(source?["variant_name"]):"";
            compact.SetIdentity(character!=null?CharacterLabel(character):display.Length>0?display:
                ExternalBranch?"外部资料待补":ReferenceCharacter is int reference?"未收录角色 "+reference:"点击选择",
                clothing.Length>0?clothing:OutfitName(character,vid),Portrait(character,vid));
            compact.SetState(state.Text??"状态待核对",locked);
            if(Kind=="planned")
            {
                var target=(Read() as JObject)?["red_target"] as JObject;
                compact.SetRed(null,true,planned:target==null?"红因子目标未指定":$"计划 {ShortFactorTag(Str(target["factor_key"]))} {Str(target["stars"])}★");
            }
            else if(ExternalBranch)compact.SetRed(null,true,planned:ExternalRedLabel());
            else if(evidence?["detected_red"] is JObject det)
            {
                var rawLbl=Str(det["label"]);
                var lbl=Str(det["short_label"]).Length>0?Str(det["short_label"]):(rawLbl.Length>0?ShortFactorTag(Str(det["factor_key"]).Length>0?Str(det["factor_key"]):rawLbl):"");
                if((bool?)det["triggers_anti_a"]==true&&lbl.Length>0)lbl="⚠"+lbl;
                compact.SetRed(Number(det["stars"]),(bool?)det["unknown"]!=false,Str(det["conflict"]).Length>0,factorLabel:lbl);
            }
            else
            {
                var red=evidence?["red_summary"] as JObject;
                compact.SetRed(Number(red?["known_stars"]),(bool?)red?["unknown"]!=false,Str(red?["conflict"]).Length>0);
            }
        }
        private string ExternalRedLabel()
        {
            var active=owner.ActiveGoalKeys();
            var totals=(retained?["reference_totals"] as JArray)?.OfType<JObject>().ToArray()??[];
            if(Kind=="external"&&totals.Length>0)
            {
                var hits=(active.Length>0?totals.Where(x=>active.Contains(Str(x["factor_key"]))):totals.Where(x=>Str(x["factor_key"]).StartsWith("red:",StringComparison.Ordinal))).Where(x=>Number(x["family_stars"])!=null).Take(2).ToArray();
                if(hits.Length>0)return string.Join("·",hits.Select(x=>ShortFactorTag(Str(x["factor_key"]))+Number(x["family_stars"])))+"★参考";
            }
            var matching=(ExternalFact?["factors"] as JArray??new()).OfType<JObject>()
                .Where(x=>Str(x["factor_key"]).StartsWith("red:",StringComparison.Ordinal)&&Number(x["stars"])!=null).ToArray();
            if(matching.Length==1)return ShortFactorTag(Str(matching[0]["factor_key"]))+Number(matching[0]["stars"])+"★·参考";
            return "红星资料待补";
        }
        private void RefreshChoices()
        {
            var current=(selection.SelectedItem as Choice)?.Id;var query=(search.Text??"").Trim();var pool=Kind=="entry"?(owner.ForeignLibrary?Array.Empty<JObject>():owner.entries):owner.characters;
            var values=pool.Select(row=>Kind=="entry"?new Choice(Str(row["entry_id"]),string.Join(" · ",new[]{Str(row["character_name"]),Str(row["variant_name"]),Str(row["entry_id"])}.Where(x=>x.Length>0)),row):new Choice(Str(row["character_id"]),CharacterLabel(row),row)).Where(c=>query.Length==0||c.Label.Contains(query,StringComparison.OrdinalIgnoreCase)||(c.Row?["aliases"] as JArray??new()).Any(a=>Str(a).Contains(query,StringComparison.OrdinalIgnoreCase))).ToList();
            var prior=selection.SelectedItem as Choice;if(prior!=null&&values.All(x=>x.Id!=prior.Id)){if(Kind=="entry"&&owner.ForeignLibrary)retained=new JObject{["kind"]="entry",["entry_id"]=prior.Id};else values.Add(prior);}var was=applying;applying=true;try{selection.ItemsSource=values;selection.SelectedItem=values.FirstOrDefault(x=>x.Id==current);selection.IsVisible=search.IsVisible=Kind is "entry" or "planned";variant.IsVisible=redGoal.IsVisible=Kind=="planned";UpdateAncestorUiVisibility();RefreshVariants();RefreshRedFactors();}finally{applying=was;}
        }
        private void RefreshVariants(){var previous=(variant.SelectedItem as Choice)?.Id;var row=(selection.SelectedItem as Choice)?.Row;var values=new[]{new Choice("","衣装未指定")}.Concat((row?["outfits"] as JArray??new()).OfType<JObject>().Select(x=>new Choice(Str(x["variant_id"]),Str(x["name"])+" · "+Str(x["variant_id"]),x))).ToArray();var was=applying;applying=true;try{variant.ItemsSource=values;variant.SelectedItem=values.FirstOrDefault(x=>x.Id==previous)??values[0];}finally{applying=was;}}
        private void RefreshRedFactors()
        {
            var id=(redFactor.SelectedItem as Choice)?.Id??owner.DefaultRedFactorKey();var values=owner.redFactorChoices;redFactor.ItemsSource=values;redFactor.SelectedItem=values.FirstOrDefault(x=>x.Id==id)??values.FirstOrDefault();
            if(index is not (1 or 2 or 4 or 5))return;
            var was=applying;applying=true;
            try
            {
                var bValues=BudgetFactorChoices();
                foreach(var box in l4Factor.Concat(l5Factor))
                {
                    if(box==null)continue;
                    var prev=(box.SelectedItem as Choice)?.Id??"";
                    box.ItemsSource=bValues;
                    box.SelectedItem=bValues.FirstOrDefault(x=>x.Id==prev)??bValues[0];
                }
            }
            finally{applying=was;}
        }
        public JToken? Read(){if(Kind=="external")return retained?.DeepClone();if(Kind=="entry")return selection.SelectedItem is Choice selected?new JObject{["kind"]="entry",["entry_id"]=selected.Id}:retained?.DeepClone();if(Kind=="planned")return new JObject{["kind"]="planned",["character_id"]=int.TryParse((selection.SelectedItem as Choice)?.Id,out var id)?new JValue(id):retained?["character_id"]?.DeepClone()??JValue.CreateNull(),["variant_id"]=StrId(variant),["red_target"]=stars.Value>0?new JObject{["factor_key"]=(redFactor.SelectedItem as Choice)?.Id??owner.DefaultRedFactorKey(),["stars"]=(int)(stars.Value??0)}:JValue.CreateNull()};return null;}
        public void Load(JObject? value){applying=true;try{retained=value==null?null:(JObject)value.DeepClone();kind.SelectedIndex=Str(value?["kind"]) switch{"entry"=>1,"planned"=>2,"external"=>3,_=>0};search.Text="";selection.SelectedItem=null;RefreshChoices();var id=Kind=="entry"?Str(value?["entry_id"]):Str(value?["character_id"]);var values=selection.ItemsSource as IEnumerable<Choice>??[];selection.SelectedItem=values.FirstOrDefault(x=>x.Id==id);RefreshVariants();var vid=Str(value?["variant_id"]);var variants=variant.ItemsSource as IEnumerable<Choice>??[];if(vid.Length>0&&variants.All(x=>x.Id!=vid)){variants=variants.Append(new Choice(vid,"原衣装 #"+vid+"（待核对）")).ToArray();variant.ItemsSource=variants;}variant.SelectedItem=variants.FirstOrDefault(x=>x.Id==vid)??variants.FirstOrDefault();var red=value?["red_target"] as JObject;stars.Value=Number(red?["stars"])??0;var redChoices=redFactor.ItemsSource as IEnumerable<Choice>??[];redFactor.SelectedItem=redChoices.FirstOrDefault(x=>x.Id==Str(red?["factor_key"]))??redChoices.FirstOrDefault();}finally{applying=false;}ClearEvidence();}
        public JObject? ReadAncestorBudget()
        {
            if(index is not (1 or 2 or 4 or 5)||locked||IsFinished)return null;
            var l4Arr=new JArray();var has4=false;
            for(var j=0;j<2;j++)
            {
                var fk=(l4Factor[j]?.SelectedItem as Choice)?.Id??"";
                var st=l4Stars[j]?.SelectedIndex??0;
                if(fk.Length>0&&st>=1&&st<=3){l4Arr.Add(new JObject{["factor_key"]=fk,["stars"]=st});has4=true;}
                else l4Arr.Add(JValue.CreateNull());
            }
            var l5Arr=new JArray();var has5=false;
            for(var k=0;k<4;k++)
            {
                var fk=(l5Factor[k]?.SelectedItem as Choice)?.Id??"";
                var st=l5Stars[k]?.SelectedIndex??0;
                if(fk.Length>0&&st>=1&&st<=3){l5Arr.Add(new JObject{["factor_key"]=fk,["stars"]=st});has5=true;}
                else l5Arr.Add(JValue.CreateNull());
            }
            if(!has4&&!has5)return null;
            var obj=new JObject();if(has4)obj["l4"]=l4Arr;if(has5)obj["l5"]=l5Arr;
            return obj;
        }
        public void LoadBudget(JObject? budget)
        {
            if(index is not (1 or 2 or 4 or 5))return;
            applying=true;
            try
            {
                ResetBudgetControls();
                RefreshRedFactors();
                if(budget?["l4"] is JArray a4)
                {
                    for(var j=0;j<2&&j<a4.Count;j++)
                    {
                        if(a4[j] is not JObject row)continue;
                        var fk=Str(row["factor_key"]);if(fk.StartsWith("pink:",StringComparison.Ordinal))fk="red:"+fk[5..];
                        var st=Number(row["stars"])??0;
                        if(fk.Length>0&&st>=1&&st<=3&&(l4Factor[j].ItemsSource as IEnumerable<Choice>)?.FirstOrDefault(x=>x.Id==fk) is Choice c)
                        {
                            l4Factor[j].SelectedItem=c;l4Stars[j].SelectedIndex=Math.Clamp(st,1,3);
                        }
                    }
                }
                var any5=false;
                if(budget?["l5"] is JArray a5)
                {
                    for(var k=0;k<4&&k<a5.Count;k++)
                    {
                        if(a5[k] is not JObject row)continue;
                        var fk=Str(row["factor_key"]);if(fk.StartsWith("pink:",StringComparison.Ordinal))fk="red:"+fk[5..];
                        var st=Number(row["stars"])??0;
                        if(fk.Length>0&&st>=1&&st<=3&&(l5Factor[k].ItemsSource as IEnumerable<Choice>)?.FirstOrDefault(x=>x.Id==fk) is Choice c)
                        {
                            l5Factor[k].SelectedItem=c;l5Stars[k].SelectedIndex=Math.Clamp(st,1,3);any5=true;
                        }
                    }
                }
                l5Expander.IsExpanded=any5;
            }
            finally{applying=false;}
        }
        private void UpdateAncestorReadOnlyNote(JArray? l4)
        {
            if(index is not (1 or 2 or 4 or 5)||l4==null||Kind!="entry"){ancestorReadOnlyNote.IsVisible=false;return;}
            var parts=new List<string>();
            foreach(var item in l4.OfType<JObject>())
            {
                var cname=Str(item["character_name"]);
                var rf=item["red_factor"] as JObject;
                var rfTxt=rf!=null?$"{Str(rf["label"])}{Number(rf["stars"])??0}★":"红星未记";
                if(cname.Length>0||rf!=null)parts.Add((cname.Length>0?cname:"亲代")+"("+rfTxt+")");
            }
            ancestorReadOnlyNote.IsVisible=parts.Count>0;
            ancestorReadOnlyNote.Text=parts.Count>0?"第4层成品快照："+string.Join(" · ",parts):"";
        }
        public (JArray Layer4,JArray Layer5) BuildClientAncestors(bool parentFinished)
        {
            if(evidence?["layer4_ancestors"] is JArray ev4)
            {
                UpdateAncestorReadOnlyNote(ev4);
                return (ev4,evidence?["layer5_ancestors"] as JArray??new JArray());
            }
            var l4=new JArray();var l5=new JArray();
            var snapParents=Kind=="entry"?(selection.SelectedItem as Choice)?.Row?["parents"] as JArray
                :(ExternalBranch?ExternalEntry?["parents"] as JArray:null);
            for(var j=0;j<2;j++)
            {
                if(snapParents!=null&&j<snapParents.Count&&snapParents[j] is JObject pr)
                {
                    var bestRed=(pr["factors"] as JArray??new()).OfType<JObject>()
                        .Where(x=>(Str(x["kind"]).Length==0||Str(x["kind"])=="red")&&Str(x["factor_key"]).Length>0&&(Number(x["stars"])??0)>0)
                        .OrderByDescending(x=>Number(x["stars"])??0).FirstOrDefault();
                    var rfk=bestRed!=null?Str(bestRed["factor_key"]):"";
                    if(rfk.StartsWith("pink:",StringComparison.Ordinal))rfk="red:"+rfk[5..];
                    var rst=bestRed!=null?(Number(bestRed["stars"])??0):0;
                    var cid=Number(pr["character_id"]);
                    var cname=Str(pr["character_name"]);
                    if(cname.Length==0&&cid!=null&&owner.characters.FirstOrDefault(c=>Number(c["character_id"])==cid) is JObject ch)cname=Str(ch["name"]);
                    l4.Add(new JObject{["slot"]=j,["character_id"]=cid is int idv?new JValue(idv):JValue.CreateNull(),["character_name"]=cname,["red_factor"]=MakeRedBadgeObj(rfk,rst)??(JToken)JValue.CreateNull(),["source"]="library_snapshot"});
                }
                else if(!parentFinished&&!IsFinished&&index is 1 or 2 or 4 or 5)
                {
                    var fk=(l4Factor[j]?.SelectedItem as Choice)?.Id??"";
                    var st=l4Stars[j]?.SelectedIndex??0;
                    l4.Add(new JObject{["slot"]=j,["red_factor"]=MakeRedBadgeObj(fk,st)??(JToken)JValue.CreateNull(),["source"]=fk.Length>0&&st>0?"planned_budget":"empty"});
                }
                else l4.Add(new JObject{["slot"]=j,["red_factor"]=JValue.CreateNull(),["source"]="empty"});
            }
            for(var k=0;k<4;k++)
            {
                if(!parentFinished&&!IsFinished&&index is 1 or 2 or 4 or 5)
                {
                    var fk=(l5Factor[k]?.SelectedItem as Choice)?.Id??"";
                    var st=l5Stars[k]?.SelectedIndex??0;
                    l5.Add(new JObject{["slot"]=k,["red_factor"]=MakeRedBadgeObj(fk,st)??(JToken)JValue.CreateNull(),["source"]=fk.Length>0&&st>0?"planned_budget":"empty"});
                }
                else l5.Add(new JObject{["slot"]=k,["red_factor"]=JValue.CreateNull(),["source"]="empty"});
            }
            UpdateAncestorReadOnlyNote(l4);
            return (l4,l5);
        }
        public void AccumulateDirectRedStars(Dictionary<string,int> conf,Dictionary<string,int> plan)
        {
            if(evidence?["detected_red"] is JObject det&&(bool?)det["unknown"]!=true&&Str(det["factor_key"]) is {Length:>0} dfk&&Number(det["stars"]) is int ds&&ds>0)
            {
                var k=dfk.StartsWith("pink:",StringComparison.Ordinal)?"red:"+dfk[5..]:dfk;
                conf[k]=conf.GetValueOrDefault(k)+ds;
            }
            else if(Kind=="planned"&&stars.Value>0)
            {
                var fk=(redFactor.SelectedItem as Choice)?.Id??"";
                if(fk.Length>0)plan[fk]=plan.GetValueOrDefault(fk)+(int)(stars.Value??0);
            }
            else if(Kind=="entry"&&(selection.SelectedItem as Choice)?.Row?["factors"] is JArray ef)
                AccumulateRedList(ef,conf);
            else if(ExternalBranch&&ExternalFact?["factors"] is JArray xf)
                AccumulateRedList(xf,conf);
        }
        public void ApplyClientVisuals(JArray? clientGrid)
        {
            if(evidence!=null)return;
            compact.SetAptitudeGrid(clientGrid);
            compact.SetAffinityBadge(null);
            compact.SetSubBadge(FormatUpgradeSubBadge(clientGrid));
        }
        public void Evidence(JObject row)
        {
            evidence=(JObject)row.DeepClone();state.Text=Str(row["status_label"]) is string label&&label.Length>0?label:"状态未确认";if(Kind==null&&ReferenceCharacter!=null)state.Text="手动参考（未确认持有）";
            var name=owner.characters.FirstOrDefault(x=>Number(x["character_id"])==Number(row["character_id"]));var race=row["race_summary"] as JObject;
            string redLine;
            if(row["detected_red"] is JObject det)
            {
                var lbl=Str(det["label"]);var dStars=Number(det["stars"]);
                var tag=(bool?)det["triggers_anti_a"]==true?"（⚠ 触发禁升 A 污染！）":
                    (bool?)det["in_avoid_a"]==true?"（命中禁升 A 保护项）":
                    (bool?)det["matches_goal"]==true?"（命中当前目标）":"（非当前目标）";
                redLine=Str(det["conflict"]).Length>0?"实际红因子：记录冲突":
                    (bool?)det["unknown"]==true?(lbl.Length>0?$"实际红因子：{lbl}（星级未知）":"实际红因子：资料未知"):
                    lbl.Length>0?$"实际红因子：{lbl} {dStars}★{tag}":"实际红因子：已确认无红因子";
            }
            else
            {
                var red=row["red_summary"] as JObject;
                redLine="已确认红星："+(Number(red?["known_stars"])?.ToString()??"未知")+((bool?)red?["unknown"]==true?"（仍有未知资料）":"")+(Str(red?["conflict"]).Length>0?"（记录冲突）":"");
            }
            detail.Text=(name==null?"角色资料未齐":CharacterLabel(name))+" · 实际胜场 "+RaceSummaryLabel(race)+"\n"+redLine;
            wins.IsEnabled=!ExternalBranch&&row["record_binding"] is JObject;foreach(var note in (row["notes"] as JArray??new()).Select(Str).Where(s=>s.Length>0))detail.Text+="\n"+note;RefreshCompact();
            compact.SetAptitudeGrid(row["aptitude_grid"] as JArray);
            var ac=row["affinity_contribution"] as JObject;
            var affText=Number(ac?["total"]) is int act?$"+{act}":(Number(ac?["race_bonus"]) is int acrb&&acrb>0?$"+{acrb}胜":null);
            compact.SetAffinityBadge(affText);
            compact.SetSubBadge(FormatUpgradeSubBadge(row["aptitude_grid"] as JArray));
            if(index is 1 or 2 or 4 or 5)
            {
                var l4=row["layer4_ancestors"] as JArray;
                owner.graph?.SetAncestorData(index,l4,row["layer5_ancestors"] as JArray);
                UpdateAncestorReadOnlyNote(l4);
            }
        }
    }

}
