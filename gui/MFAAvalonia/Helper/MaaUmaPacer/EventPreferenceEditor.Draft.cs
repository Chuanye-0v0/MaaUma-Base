using System;
using System.IO;
using System.Threading.Tasks;
using Avalonia.Controls;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public sealed partial class EventPreferenceEditor
{
    private readonly Action<string> outerMessage;
    private readonly Action<string> message;
    private readonly bool collapseAfterSave;
    private readonly string path;
    private readonly Button save;
    private readonly WrapPanel buttons;
    private readonly CheckBox conserve;
    private readonly CheckBox preserve;
    private JObject? saved;
    private readonly JObject rules;
    private JObject savedForm;
    private bool dirty;
    private bool updating;

    private void ClearSharedFeedback()
    {
        if(!polishSharedSave){HasSaveFeedbackError=false;return;}
        if(HasSaveFeedbackError)outerMessage("");
        HasSaveFeedbackError=false;saveState.Text="";saveState.IsVisible=false;
    }

    private void ShowSaveError(string text)
    {
        HasSaveFeedbackError=true;saveState.Text=text;saveState.IsVisible=true;outerMessage(text);
    }

    internal JObject? ReadPortablePreferences()
    {
        try { return File.Exists(path) ? JObject.Parse(File.ReadAllText(path))["event_preferences"] as JObject : null; }
        catch { return null; }
    }

    private JObject CaptureForm()=>new() {
        ["uaf_extra_practice"]=extraPractice.SelectedIndex,["meal_gap"]=ReadMealGap(),["target_skills"]=targets.Values,["ignored_skills"]=ignored.Values,
        ["conserve_energy"]=conserve.IsChecked==true,["prioritize_target_routes"]=preserve.IsChecked==true,
        ["target_skill_break_chain_from"]=SelectedBreakChainKey(),
        ["manual_choices"]=rules.DeepClone(),["mei_gamble"]=meiGamble.IsChecked==true,
        ["with_priority"]=new JArray(withPriorityList),
        ["acupuncture_policy"]=inlineAcupuncture.DeepClone()};

    private JObject BuildCurrentPayload()
    {
        var preferences=(JObject?)saved?.DeepClone() ?? new JObject();
        // Keep the manual skill lists independent of the active hint mode.
        preferences["manual_choices"]=rules.DeepClone();
        preferences["conserve_energy"]=conserve.IsChecked==true;
        if (!useLarcEvents && ReadMealGap() is int gap)preferences["meal_gap"]=gap;
        else if(!useLarcEvents)preferences.Remove("meal_gap");
        if(!useLarcEvents){
            if(extraPractice.SelectedIndex is 1 or 2)preferences["uaf_extra_practice"]=extraPractice.SelectedIndex;
            else preferences.Remove("uaf_extra_practice");
        }
        preferences["target_skills"]=targets.Values;
        preferences["ignored_skills"]=ignored.Values;
        preferences["prioritize_target_routes"]=preserve.IsChecked==true;
        preferences["target_skill_break_chain_from"]=SelectedBreakChainKey();
        preferences["acupuncture_policy"]=inlineAcupuncture.DeepClone();
        preferences.Remove("acupuncture_choice");
        if(!useLarcEvents)return preferences;
        preferences["with_priority"]=new JArray(withPriorityList);
        preferences.Remove("with_target");
        // Only change a legacy policy when its owner explicitly turns it off.
        if(meiGamble.IsChecked!=true && preferences["mei_unlock_policy"] is JObject oldMei
            && (string?)oldMei["mode"]=="gamble_when_low")
            oldMei["mode"]="safe";
        return preferences;
    }

    private void HeaderText() {
        var scopeTag=getProfileLabel!=null ? $"当前配置「{getProfileLabel()}」事件设置" : "共用事件设置";
        Header=$"事件选项设置 · 已指定 {rules.Count} 项"+(dirty ? " · 未保存" : "");
        if(!polishSharedSave){saveState.Text=$"{scopeTag} · 已指定 {rules.Count} 项"+(dirty?" · 有未保存修改":" · 当前没有未保存修改");saveState.IsVisible=true;}
    }

    private void Changed()
    {
        if(updating)return;
        ClearSharedFeedback();
        RefreshActiveOverrides();
        var wasDirty=dirty;dirty=!JToken.DeepEquals(CaptureForm(),savedForm);HeaderText();
        if(writeProfileDraft!=null) { PolishOwnsDraft=true;writeProfileDraft(BuildCurrentPayload()); }
        if(dirty!=wasDirty)message(dirty
            ? (writeProfileDraft!=null ? (polishSharedSave?"已写入当前配置草稿，使用保存条提交。":"已写入当前配置草稿；点击保存事件设置提交。") : "事件设置已修改，点击“保存事件设置”后对后续事件生效。")
            : "当前事件设置没有未保存的修改。");
        PreferencesChanged?.Invoke();
    }

    private async Task SaveEventPreferencesAsync() {
        if(polishSaving)return;
        ClearSharedFeedback();
        polishSaving=true;PolishOwnsDraft=false;save.IsEnabled=false;choicesBody.IsEnabled=automaticBody.IsEnabled=buttons.IsEnabled=false;
        PreferencesChanged?.Invoke();
        try {
            var preferences=BuildCurrentPayload();
            var request=new JObject {["action"]="validate_event_preferences",["preferences"]=preferences};
            if(!useLarcEvents)request["scenario_id"]="uaf";
            var response=await bridge.Request(request);
            preferences=response.RequireObj("preferences");
            PersistPortableFallback(preferences);
            saved=(JObject)preferences.DeepClone();
            updating=true;
            LoadBreakChain(saved);
            breakChainCombo.IsEnabled=preserve.IsChecked==true;
            LoadWithList(saved);
            RefreshWithList();
            inlineAcupuncture=AcupuncturePolicyWindow.PolicyFromPreferences(saved);
            needleCombo.SelectedIndex=NeedleComboIndex(inlineAcupuncture);
            RefreshNeedleTip();
            targets.SetValues(preferences["target_skills"]);ignored.SetValues(preferences["ignored_skills"]);
            ClearConflictNotices();RefreshSkillCounts();
            savedForm=CaptureForm();updating=false;dirty=false;HeaderText();RefreshActiveOverrides();
            if(writeProfileDraft!=null)writeProfileDraft(preferences);
            if(saveProfileCallback!=null)await saveProfileCallback();
            message($"已保存 {rules.Count} 项事件指定，技能提示采用「{hintMode.SelectedItem}」。");if(collapseAfterSave)IsExpanded=false;
            PreferencesChanged?.Invoke();
        } catch(Exception error){ShowSaveError(error.Message);}
        finally {updating=false;polishSaving=false;choicesBody.IsEnabled=automaticBody.IsEnabled=buttons.IsEnabled=true;save.IsEnabled=true;PreferencesChanged?.Invoke();}
    }

    private void ReloadPreferences()
    {
        PolishOwnsDraft=false;
        ClearSharedFeedback();
        var fromProfile=readProfilePrefs?.Invoke();
        var source=fromProfile is { Count: > 0 } ? (JObject)fromProfile.DeepClone() : (useLarcEvents ? ReadPortablePreferences() : null) ?? new JObject();
        updating=true;
        try {
            saved=(JObject)source.DeepClone();
            rules.RemoveAll();
            if(source["manual_choices"] is JObject mc)
                foreach(var p in mc.Properties()) rules[p.Name]=p.Value.DeepClone();
            conserve.IsChecked=(bool?)source["conserve_energy"] ?? true;
            preserve.IsChecked=(bool?)source["prioritize_target_routes"] ?? true;
            LoadBreakChain(source);
            ReadMeal(source);
            breakChainCombo.IsEnabled=preserve.IsChecked==true;
            var mp=source["mei_unlock_policy"] as JObject;
            meiGamble.IsChecked=(string?)mp?["mode"]=="gamble_when_low";
            LoadWithList(source);
            RefreshWithList();
            inlineAcupuncture=AcupuncturePolicyWindow.PolicyFromPreferences(source);
            needleCombo.SelectedIndex=NeedleComboIndex(inlineAcupuncture);
            RefreshNeedleTip();
            targets.SetValues(source["target_skills"]);
            ignored.SetValues(source["ignored_skills"]);
            LoadHints();
            ClearConflictNotices();RefreshSkillCounts();
            savedForm=CaptureForm();
            dirty=false;
            RefreshActiveOverrides();
            HeaderText();
        } finally { updating=false; }
        PreferencesChanged?.Invoke();
    }

    public void PersistPortableFallback(JObject? preferences)
    {
        // UAF preferences belong to their workflow, not the standalone L'Arc defaults.
        if(!useLarcEvents || preferences==null)return;
        try {
            var configPath=Path.Combine(PacerRoot,"portable_config.json");
            var config=File.Exists(configPath) ? JObject.Parse(File.ReadAllText(configPath)) : new JObject();
            var shared=(JObject)preferences.DeepClone();
            if(writeHints!=null)
            {
                // Per-build manual targets are retained even when their mode is
                // inactive. Do not replace another build's portable defaults.
                var old=config["event_preferences"] as JObject;
                foreach(var key in new[]{"target_skills","ignored_skills"})
                    if(old?[key] is JToken value)shared[key]=value.DeepClone();
                    else shared.Remove(key);
                if(shared["manual_choices"]==null && old?["manual_choices"] is JObject previousChoices)
                    shared["manual_choices"]=previousChoices.DeepClone();
            }
            config["event_preferences"]=shared;
            var temporary=configPath+".events.tmp";
            File.WriteAllText(temporary,config.ToString());
            File.Move(temporary,configPath,true);
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not save portable event preferences: {failure.Message}");
        }
    }
}
