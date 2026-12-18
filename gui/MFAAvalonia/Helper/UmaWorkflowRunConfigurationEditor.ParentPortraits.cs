using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowRunConfigurationEditor
{
    // A record may only have scanner thumbnails. They belong to the active
    // account's view, never to the workflow or its exported configuration.
    private Func<JObject,Task<JObject>> readParentData = UmaParentLibraryPage.ReadParentData;

    private static string ParentOutfitKey(string? value)
    {
        // Match the game scanner's comparison key (stars, mixed-width brackets
        // and OCR-lost Latin accents). The stored name remains unchanged.
        if (string.IsNullOrWhiteSpace(value)) return "";
        var normalized=value.Normalize(NormalizationForm.FormKC).Trim(' ','[',']','【','】','「','」')
            .ToUpperInvariant().Normalize(NormalizationForm.FormD);
        var result=new StringBuilder(normalized.Length);
        foreach (var ch in normalized)
        {
            if (char.IsWhiteSpace(ch) || ch is '☆' or '★') continue;
            if (char.GetUnicodeCategory(ch)==UnicodeCategory.NonSpacingMark && result.Length>0 &&
                result[^1] is >= 'A' and <= 'Z') continue;
            result.Append(ch);
        }
        return result.ToString().Normalize(NormalizationForm.FormC);
    }

    private static UmaTraineeChoice? ParentTrainee(JObject? member,IEnumerable<UmaTraineeChoice> roster)
    {
        if (member==null) return null;
        var id=member.Value<string>("variant_id");
        if (!string.IsNullOrWhiteSpace(id))
            return roster.FirstOrDefault(c=>!c.Manual && c.CardId==id);
        var outfit=ParentOutfitKey(member.Value<string>("variant_name"));
        if (outfit.Length==0) return null;
        var name=member.Value<string>("character_name");
        var character=member.Value<string>("character_id");
        // Never fall back to the first costume for a character. Even within
        // one character an ambiguous normalized alias is not enough to choose.
        var choices=roster.Where(c=>!c.Manual && c.CardId.Length==6 &&
               (string.IsNullOrWhiteSpace(character) ? c.CharacterName==name : c.CardId[..4]==character))
            .Where(c=>ParentOutfitKey(c.OutfitName)==outfit ||
                ParentOutfitKey(c.Label.Split(" · ").Last())==outfit ||
                (TraineeDisplay.Value[c.CardId]?["aliases"] as JArray)?.Values<string>()
                    .Any(alias=>ParentOutfitKey(alias)==outfit)==true)
            .Take(2).ToArray();
        return choices.Length==1?choices[0]:null;
    }

    internal static bool ParentRecordMatches(JObject saved,JObject row)
    {
        if (saved["entry_id"]?.ToString() is not {Length:>0} id || row["entry_id"]?.ToString()!=id)
            return false;
        bool Different(string key) => saved[key]?.ToString() is {Length:>0} oldValue &&
            row[key]?.ToString() is {Length:>0} newValue && oldValue!=newValue;
        if (Different("score") || Different("character_id") || Different("variant_id")) return false;
        if (saved["variant_id"]?.ToString() is {Length:>0} vid && row["variant_id"]?.ToString()==vid)
            return true;
        if (Different("character_name")) return false;
        var oldOutfit=ParentOutfitKey(saved.Value<string>("variant_name"));
        var newOutfit=ParentOutfitKey(row.Value<string>("variant_name"));
        return oldOutfit.Length==0 || newOutfit.Length==0 || oldOutfit==newOutfit;
    }

    private async Task<JObject?> ReadParentPortraits(JObject saved,string account)
    {
        try
        {
            var response=await readParentData(new JObject {
                ["action"]="parent_library_get", ["entry_id"]=saved["entry_id"]?.ToString(),
                ["expected_account_id"]=account
            });
            if (response["account_id"]?.ToString()!=account || response["entry"] is not JObject row ||
                !ParentRecordMatches(saved,row)) return null;
            // Older bridges don't expose this field. A manual score in the
            // local workflow may also have no corresponding scan evidence.
            if (response["score"]?.Type==JTokenType.Integer && saved["score"]?.Type==JTokenType.Integer &&
                (int)saved["score"]! != (int)response["score"]!) return null;
            return response["portraits"] as JObject ?? new JObject();
        }
        catch (Exception)
        {
            // A missing/archived scan or an account change is not an edit.
            return null;
        }
    }
}
