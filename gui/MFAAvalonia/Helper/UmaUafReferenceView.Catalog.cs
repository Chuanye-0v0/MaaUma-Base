using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaUafReferenceView
{
    private enum Kind { Trainee, Support, Skill, Event }
    private static readonly string[] Tabs = ["育成马娘", "支援卡", "技能", "事件"];
    private static readonly string[] Files = ["roster.json", "supports.json", "skills.json", "events.json"];
    private static readonly string[] Keys = ["card_id", "card_id", "skill_id", "story_id"];

    private sealed record Entry(string Id, string Title, string Caption, string Terms, JObject Row)
    {
        public string Source => Row.Str("source") ?? "jp";
        public bool Added => Row.Bool("added") == true;
    }

    private static string[] Ids(JObject data, string field) =>
        data.Arr(field)?.Values<string>().OfType<string>().ToArray() ?? [];

    private static string Joined(params string?[] fields) =>
        string.Join(" · ",fields.Where(s=>!string.IsNullOrWhiteSpace(s)).Distinct());

    private static string SupportType(JObject row) => row.Str("type") switch
    {
        "speed"=>"速度", "stamina"=>"耐力", "power"=>"力量", "guts"=>"毅力",
        "intelligence"=>"智力", "friend"=>"友人", "group"=>"团队", _=>""
    };

    private static string SkillType(JObject row) => row.Str("inherited_from") != null ? "继承技能" :
        row.Str("rarity") switch { "1"=>"普通技能", "2"=>"稀有技能", "3" or "4" or "5"=>"固有技能", "6"=>"进化技能", _=>"技能" };

    private static string EventType(JObject row) =>
        row.Str("scenario_id")=="uaf" ? "UAF 剧本" : row.Arr("support_ids")?.Count>0 ? "支援卡事件" :
        row.Arr("trainee_ids")?.Count>0 ? "衣装事件" : row.Arr("character_ids")?.Count>0 ? "角色事件" : "其他事件";

    // Accessed off the UI thread. Each file is parsed once and only when the
    // current view or a detail/owner lookup needs it. Never load an event
    // catalog just to show a link to it.
    private sealed class Library
    {
        private readonly Dictionary<Kind, Lazy<Dictionary<string,Entry>>> indexes;
        private readonly Lazy<ILookup<string?,Entry>> characters;
        public Library()
        {
            indexes = Enum.GetValues<Kind>().ToDictionary(k=>k, k=>new Lazy<Dictionary<string,Entry>>(()=>Read(k)));
            characters = new(()=>this[Kind.Trainee].Values.ToLookup(e=>e.Row.Str("character_id")));
        }
        public Dictionary<string,Entry> this[Kind k] => indexes[k].Value;
        public IEnumerable<Entry> Character(string id) => characters.Value[id];

        public Entry[] Prepare(Kind kind)
        {
            var table=this[kind];
            // Related names resolve from these three small tables as well.
            _=this[Kind.Skill];
            if(kind is Kind.Skill or Kind.Event) { _=this[Kind.Trainee]; _=this[Kind.Support]; }
            return table.Values.OrderByDescending(e=>e.Added)
                .ThenByDescending(e=>e.Row.Str("scenario_id")=="uaf")
                .ThenByDescending(e=>e.Row.Arr("options")?.Count>0)
                .ToArray();
        }

        private Dictionary<string,Entry> Read(Kind kind)
        {
            var result=new Dictionary<string,Entry>(StringComparer.Ordinal);
            try
            {
                foreach(var row in UmaUafPreviewCatalog.Entries(AppContext.BaseDirectory,Files[(int)kind]))
                {
                    var id=row.Str(Keys[(int)kind])!;
                    var title=UmaUafPreviewCatalog.First(row.Str("name"),row.Str("name_tw"),row.Str("name_ja"));
                    if(string.IsNullOrEmpty(title)||title==id)title="名称待补充";
                    var caption=kind switch
                    {
                        Kind.Trainee=>row.Str("outfit")??"",
                        Kind.Support=>Joined(row.Str("rarity"),SupportType(row)),
                        Kind.Skill=>SkillType(row),
                        _=>EventType(row)
                    };
                    var terms=string.Join(" ",id,title,caption,row.Str("name_tw"),row.Str("name_ja"),row.Str("character_id"),
                        row.Str("outfit_tw"),row.Str("outfit_ja"),UmaUafPreviewCatalog.Aliases(row));
                    if(kind==Kind.Event) terms+=" "+string.Join(" ",OwnerTerms(row));
                    result[id]=new(id,title,caption," "+terms+" ",row);
                }
            }
            catch(Exception e) when(e is IOException or InvalidDataException or UnauthorizedAccessException or JsonException)
            {
                // Older packages may lack a referenced table. Keep the other
                // categories searchable and show unresolved IDs as text.
            }
            return result;
        }

        private IEnumerable<string> OwnerTerms(JObject row)
        {
            var outfits=Ids(row,"trainee_ids");
            foreach(var character in Ids(row,"character_ids"))
            {
                yield return character;
                if(outfits.Length==0)
                    foreach(var trainee in Character(character)) yield return trainee.Terms;
            }
            foreach(var id in outfits) yield return this[Kind.Trainee].GetValueOrDefault(id)?.Terms??id;
            foreach(var id in Ids(row,"support_ids")) yield return this[Kind.Support].GetValueOrDefault(id)?.Terms??id;
        }
    }
}
