"""Read-only trainee growth reference for Switch G.

Only the six-digit outfit's five growth multipliers are carried from the
existing pinned UmaAi L'Arc reference; not the simulated training gains.
Origin: hzyhhzy/UmaAi, commit d69b0c815e7e9bad503a40f0783ebb24c2f981af,
db/umaDB.json, fiveStatusBonus. JP inherited, not universal CN verification.

MIT License

Copyright (c) [year] [fullname]

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
from pathlib import Path
import json

STATS = ("speed", "stamina", "power", "guts", "wisdom")
REFERENCE_COMMIT = "d69b0c815e7e9bad503a40f0783ebb24c2f981af"
_GROWTH = {
    '100101': (0, 20, 0, 0, 10),
    '100102': (0, 10, 10, 10, 0),
    '100103': (10, 10, 0, 0, 10),
    '100201': (20, 0, 0, 10, 0),
    '100202': (15, 15, 0, 0, 0),
    '100301': (20, 10, 0, 0, 0),
    '100302': (10, 10, 0, 10, 0),
    '100303': (10, 10, 0, 0, 10),
    '100401': (10, 0, 0, 0, 20),
    '100402': (15, 0, 0, 0, 15),
    '100501': (0, 0, 20, 0, 10),
    '100502': (8, 0, 14, 0, 8),
    '100601': (20, 0, 10, 0, 0),
    '100602': (15, 15, 0, 0, 0),
    '100701': (0, 20, 10, 0, 0),
    '100702': (0, 0, 20, 0, 10),
    '100703': (8, 14, 8, 0, 0),
    '100801': (10, 0, 20, 0, 0),
    '100802': (20, 0, 0, 10, 0),
    '100901': (10, 0, 0, 20, 0),
    '100902': (20, 0, 0, 0, 10),
    '101001': (20, 0, 0, 0, 10),
    '101002': (0, 0, 30, 0, 0),
    '101101': (20, 0, 10, 0, 0),
    '101102': (0, 15, 0, 0, 15),
    '101201': (0, 0, 20, 10, 0),
    '101202': (10, 0, 10, 0, 10),
    '101301': (0, 20, 0, 0, 10),
    '101302': (0, 10, 10, 0, 10),
    '101303': (8, 8, 0, 0, 14),
    '101401': (20, 0, 0, 0, 10),
    '101402': (15, 0, 0, 15, 0),
    '101501': (0, 20, 0, 0, 10),
    '101502': (14, 8, 0, 0, 8),
    '101601': (10, 20, 0, 0, 0),
    '101602': (10, 10, 0, 10, 0),
    '101701': (0, 20, 0, 10, 0),
    '101702': (8, 14, 0, 0, 8),
    '101801': (10, 0, 20, 0, 0),
    '101802': (10, 0, 10, 10, 0),
    '101901': (8, 8, 7, 0, 7),
    '101902': (7, 7, 8, 8, 0),
    '102001': (0, 10, 0, 0, 20),
    '102002': (8, 0, 8, 14, 0),
    '102101': (0, 20, 10, 0, 0),
    '102102': (14, 8, 0, 8, 0),
    '102201': (0, 0, 15, 0, 15),
    '102202': (0, 0, 0, 10, 20),
    '102301': (0, 0, 0, 10, 20),
    '102302': (0, 12, 12, 0, 6),
    '102401': (0, 20, 0, 10, 0),
    '102402': (10, 10, 0, 0, 10),
    '102501': (0, 30, 0, 0, 0),
    '102502': (0, 20, 10, 0, 0),
    '102601': (0, 20, 10, 0, 0),
    '102602': (10, 10, 10, 0, 0),
    '102701': (0, 0, 20, 0, 10),
    '102702': (20, 0, 0, 0, 10),
    '102801': (0, 0, 20, 10, 0),
    '102901': (10, 0, 0, 20, 0),
    '102902': (8, 0, 8, 14, 0),
    '103001': (0, 10, 0, 20, 0),
    '103002': (0, 15, 15, 0, 0),
    '103101': (15, 0, 0, 15, 0),
    '103102': (14, 0, 0, 8, 8),
    '103201': (20, 0, 0, 10, 0),
    '103202': (8, 0, 8, 0, 14),
    '103301': (10, 0, 20, 0, 0),
    '103401': (0, 10, 20, 0, 0),
    '103402': (14, 0, 8, 0, 8),
    '103501': (0, 10, 20, 0, 0),
    '103502': (8, 0, 14, 8, 0),
    '103601': (0, 0, 0, 0, 30),
    '103602': (0, 14, 8, 0, 8),
    '103701': (0, 0, 10, 0, 20),
    '103702': (0, 8, 8, 0, 14),
    '103801': (10, 0, 20, 0, 0),
    '103802': (10, 0, 10, 0, 10),
    '103901': (0, 0, 10, 20, 0),
    '103902': (0, 8, 8, 14, 0),
    '104001': (0, 0, 10, 20, 0),
    '104002': (8, 0, 8, 0, 14),
    '104101': (20, 0, 0, 0, 10),
    '104102': (14, 0, 8, 0, 8),
    '104201': (10, 0, 0, 0, 20),
    '104301': (10, 0, 10, 10, 0),
    '104401': (10, 0, 20, 0, 0),
    '104501': (0, 10, 0, 0, 20),
    '104502': (14, 8, 0, 8, 0),
    '104601': (20, 0, 10, 0, 0),
    '104602': (20, 0, 0, 10, 0),
    '104701': (0, 10, 0, 0, 20),
    '104801': (10, 0, 10, 10, 0),
    '104802': (8, 8, 14, 0, 0),
    '104901': (10, 10, 10, 0, 0),
    '105001': (10, 0, 0, 20, 0),
    '105002': (0, 8, 0, 8, 14),
    '105101': (15, 0, 15, 0, 0),
    '105102': (10, 0, 0, 0, 20),
    '105201': (0, 0, 10, 20, 0),
    '105202': (0, 0, 20, 10, 0),
    '105301': (10, 0, 10, 10, 0),
    '105302': (14, 0, 8, 8, 0),
    '105401': (10, 0, 10, 10, 0),
    '105501': (0, 0, 15, 0, 15),
    '105601': (0, 20, 10, 0, 0),
    '105602': (0, 10, 0, 10, 10),
    '105701': (10, 10, 0, 0, 10),
    '105801': (0, 20, 0, 10, 0),
    '105802': (0, 0, 15, 0, 15),
    '105901': (10, 0, 0, 0, 20),
    '105902': (20, 0, 0, 0, 10),
    '106001': (0, 0, 20, 0, 10),
    '106002': (0, 10, 10, 0, 10),
    '106003': (14, 0, 8, 0, 8),
    '106101': (0, 0, 20, 10, 0),
    '106102': (10, 0, 10, 10, 0),
    '106201': (0, 20, 0, 10, 0),
    '106202': (10, 0, 20, 0, 0),
    '106301': (0, 0, 0, 20, 10),
    '106401': (10, 10, 0, 10, 0),
    '106402': (10, 20, 0, 0, 0),
    '106501': (15, 0, 15, 0, 0),
    '106601': (30, 0, 0, 0, 0),
    '106701': (0, 15, 0, 0, 15),
    '106702': (15, 15, 0, 0, 0),
    '106703': (8, 14, 0, 8, 0),
    '106801': (20, 10, 0, 0, 0),
    '106802': (10, 0, 10, 0, 10),
    '106803': (10, 0, 0, 20, 0),
    '106901': (10, 0, 0, 10, 10),
    '106902': (8, 0, 14, 0, 8),
    '107001': (0, 0, 10, 0, 20),
    '107101': (10, 0, 0, 0, 20),
    '107102': (8, 8, 0, 0, 14),
    '107201': (0, 0, 20, 10, 0),
    '107401': (0, 14, 0, 8, 8),
    '107402': (0, 20, 0, 0, 10),
    '107601': (0, 20, 10, 0, 0),
    '107701': (20, 10, 0, 0, 0),
    '107801': (10, 0, 0, 10, 10),
    '108301': (0, 15, 15, 0, 0),
    '108302': (15, 0, 15, 0, 0),
    '108401': (0, 0, 30, 0, 0),
    '108501': (0, 0, 20, 0, 10),
    '108601': (15, 0, 0, 0, 15),
    '108701': (20, 0, 0, 10, 0),
    '108801': (0, 0, 15, 15, 0),
    '108901': (0, 10, 0, 10, 10),
    '109101': (10, 0, 10, 0, 10),
    '109301': (15, 0, 0, 15, 0),
    '109801': (0, 0, 10, 0, 20),
    '109901': (10, 10, 0, 0, 10),
    '110001': (0, 0, 0, 15, 15),
    '110401': (10, 0, 10, 10, 0),
    '110501': (0, 0, 0, 0, 30),
    '110601': (7, 8, 7, 8, 0),
    '110701': (10, 0, 10, 10, 0),
    '110801': (20, 0, 10, 0, 0),
}


def load_trainee_growth_context(session, run_id):
    """Use only a completed ordinary opening's exact outfit ID for this run."""
    try:
        identity = json.loads((Path(session) / "ordinary_opening_owner.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return {}
    if (not isinstance(identity, dict) or identity.get("run_session_id") != run_id
            or identity.get("status") != "complete" or identity.get("new_career_started") is not True):
        return {}
    trainee = identity.get("trainee_identity") or {}
    if not isinstance(trainee, dict) or trainee.get("basis") != "ordinary_start_confirmed_with_selected_costume":
        return {}
    variant = trainee.get("variant_id")
    value = _GROWTH.get(variant) if isinstance(variant, str) else None
    if value is None:
        return {}
    return {"trainee_growth_rates": dict(zip(STATS, value)),
            "trainee_growth_reference": {"variant_id": variant,
                "basis": "confirmed_outfit_pinned_umaai_growth_reference",
                "source_commit": REFERENCE_COMMIT,
                "source_file": "db/umaDB.json:fiveStatusBonus",
                "source_kind": "jp_inherited", "cn_verified": False}}
