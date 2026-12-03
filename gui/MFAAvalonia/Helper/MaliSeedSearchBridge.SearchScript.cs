// Request signing, factor filter schema, and rate-limiting pacing adapted from
// yyahz/umamusume-seed-optimizer (Copyright (c) 2026 yyahz, MIT License).
// Operates strictly within the user's manual login session on https://game.bilibili.com/tool/pd/.

namespace MFAAvalonia.Helper;

internal static partial class MaliSeedSearchBridge
{
    // Reviewed async search function executed only inside https://game.bilibili.com/ with credentials:"include".
    // Never stores credentials and stops cleanly on -101 (login required) or 403/429 (rate limit).
    internal const string MaliSearchAsyncFunction = """
async function runMaaUmaMaliSearch(input) {
  "use strict";
  const PUBLIC_APP_KEY = "d053991039404237a44023da011d3e08";
  const PUBLIC_SIGNING_SALT = "Hs8yIaC/AtYoBEO6jsQuNfDM9nK6ecFaXi2CttwwKxQ=";
  const API_BASE = "https://api.game.bilibili.com";
  const CATALOG_TTL_MS = 15 * 60 * 1000;

  function rotateLeft(value, amount) {
    return (value << amount) | (value >>> (32 - amount));
  }
  function wordHex(value) {
    let result = "";
    for (let byte = 0; byte < 4; byte += 1) {
      result += ((value >>> (byte * 8)) & 0xff).toString(16).padStart(2, "0");
    }
    return result;
  }
  function md5(str) {
    const bytes = new TextEncoder().encode(String(str));
    const totalLength = Math.ceil((bytes.length + 9) / 64) * 64;
    const padded = new Uint8Array(totalLength);
    padded.set(bytes);
    padded[bytes.length] = 0x80;
    const bitLength = bytes.length * 8;
    const view = new DataView(padded.buffer);
    view.setUint32(totalLength - 8, bitLength >>> 0, true);
    view.setUint32(totalLength - 4, Math.floor(bitLength / 0x100000000), true);
    let a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
    const shifts = [
      7,12,17,22, 7,12,17,22, 7,12,17,22, 7,12,17,22,
      5,9,14,20, 5,9,14,20, 5,9,14,20, 5,9,14,20,
      4,11,16,23, 4,11,16,23, 4,11,16,23, 4,11,16,23,
      6,10,15,21, 6,10,15,21, 6,10,15,21, 6,10,15,21
    ];
    const constants = Array.from({ length: 64 }, (_, i) =>
      Math.floor(Math.abs(Math.sin(i + 1)) * 0x100000000) >>> 0
    );
    for (let offset = 0; offset < padded.length; offset += 64) {
      const words = Array.from({ length: 16 }, (_, i) => view.getUint32(offset + i * 4, true));
      let a = a0, b = b0, c = c0, d = d0;
      for (let i = 0; i < 64; i += 1) {
        let mixed, wordIndex;
        if (i < 16) { mixed = (b & c) | (~b & d); wordIndex = i; }
        else if (i < 32) { mixed = (d & b) | (~d & c); wordIndex = (5 * i + 1) % 16; }
        else if (i < 48) { mixed = b ^ c ^ d; wordIndex = (3 * i + 5) % 16; }
        else { mixed = c ^ (b | ~d); wordIndex = (7 * i) % 16; }
        const nextD = c, nextC = b;
        const sum = (a + mixed + constants[i] + words[wordIndex]) >>> 0;
        const nextB = (b + rotateLeft(sum, shifts[i])) >>> 0;
        a = d; b = nextB; c = nextC; d = nextD;
      }
      a0 = (a0 + a) >>> 0; b0 = (b0 + b) >>> 0; c0 = (c0 + c) >>> 0; d0 = (d0 + d) >>> 0;
    }
    return wordHex(a0) + wordHex(b0) + wordHex(c0) + wordHex(d0);
  }
  function signingValue(value) {
    if (typeof value === "boolean") return value ? "true" : "false";
    return String(value);
  }
  function makeNonce() {
    if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
      return globalThis.crypto.randomUUID();
    }
    return `${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}`;
  }
  function signPayload(data) {
    const out = {};
    for (const [key, value] of Object.entries(data || {})) {
      if (value !== null && value !== undefined && value !== "") out[key] = value;
    }
    out.ts = Date.now();
    out.nonce = makeNonce();
    out.appkey = PUBLIC_APP_KEY;
    const unsigned = Object.keys(out).sort().map((k) => `${k}=${signingValue(out[k])}`).join("&");
    out.sign = md5(`${unsigned}&secret=${PUBLIC_SIGNING_SALT}`);
    return out;
  }
  function riskText(value) {
    return /请求.{0,4}(频繁|过快)|访问.{0,4}频繁|操作.{0,4}频繁|风控|稍后再试/i.test(String(value || ""));
  }
  function makeErr(message, opts = {}) {
    const err = new Error(message);
    err.status = opts.status || 0;
    err.code = opts.code || 0;
    err.riskControl = opts.riskControl === true;
    return err;
  }
  async function parseApi(response) {
    const text = await response.text();
    let body;
    try {
      body = JSON.parse(text);
    } catch {
      throw makeErr(`接口返回了非 JSON 内容（HTTP ${response.status}）`, { status: response.status });
    }
    if (response.status === 403 || response.status === 429 || riskText(body?.message)) {
      throw makeErr(body?.message || `触发 B 站接口访问频率限制（HTTP ${response.status}），请等待 60 秒后再试。`, {
        status: response.status,
        riskControl: true
      });
    }
    if (response.status === 401 || body?.code === -101) {
      throw makeErr("请先在下方吗哩吗哩页面手动登录 B 站账号，再点击一键检索。", {
        status: response.status,
        code: -101
      });
    }
    if (!response.ok || body?.code !== 0) {
      throw makeErr(body?.message || `接口请求失败（code=${String(body?.code ?? response.status)}）`, {
        status: response.status,
        code: Number(body?.code) || 0
      });
    }
    return body;
  }

  let lastReqAt = 0;
  async function pace() {
    if (lastReqAt > 0) {
      const targetGap = 350 + Math.floor(Math.random() * 151);
      const waitMs = lastReqAt + targetGap - Date.now();
      if (waitMs > 0) await new Promise((r) => setTimeout(r, waitMs));
    }
    lastReqAt = Date.now();
  }

  function normText(v) {
    return String(v || "").normalize("NFKC").trim().toLowerCase();
  }
  const RED_ALIAS_PAIRS = {
    "泥地": ["泥地", "沙地"],
    "沙地": ["泥地", "沙地"],
    "领跑": ["领跑", "领放", "逃"],
    "跟前": ["跟前", "前列", "先"],
    "居中": ["居中", "差"],
    "后追": ["后追", "追"]
  };

  function flattenFactors(data) {
    let groups = [];
    if (Array.isArray(data)) groups = data[0]?.factor_groups || data;
    else if (data && Array.isArray(data.factor_groups)) groups = data.factor_groups;
    const list = [];
    for (const group of groups || []) {
      for (const f of group?.factors || []) {
        const type = Number(f.type ?? group.type);
        const name = String(f.name || f.num);
        if (!Number.isFinite(type)) continue;
        list.push({ type, num: f.num, name, norm: normText(name) });
      }
    }
    return list;
  }
  function flattenRoles(data) {
    const cards = Array.isArray(data) ? data : (Array.isArray(data?.hero_cards) ? data.hero_cards : []);
    return cards
      .filter((c) => c && c.card_id !== null && c.card_id !== undefined)
      .map((c) => ({ card_id: c.card_id, name: String(c.name || c.card_name || c.card_id), norm: normText(c.name || c.card_name || "") }));
  }

  let cat = globalThis.__maaumaMaliCatalog;
  if (!cat || cat.expiresAt <= Date.now() || !cat.factors?.length || !cat.roles?.length) {
    const fQuery = new URLSearchParams(Object.entries(signPayload({})).map(([k, v]) => [k, String(v)]));
    const fRes = await fetch(`${API_BASE}/game/player/tools/uma/factors?${fQuery}`, { method: "GET", credentials: "include" }).then(parseApi);
    await pace();
    const rQuery = new URLSearchParams(Object.entries(signPayload({})).map(([k, v]) => [k, String(v)]));
    const rRes = await fetch(`${API_BASE}/game/player/tools/uma/hero_cards?${rQuery}`, { method: "GET", credentials: "include" }).then(parseApi);
    const factors = flattenFactors(fRes.data);
    const roles = flattenRoles(rRes.data);
    if (!factors.length || !roles.length) {
      throw makeErr("吗哩吗哩因子或角色目录返回为空，请刷新页面后重试。");
    }
    cat = { factors, roles, expiresAt: Date.now() + CATALOG_TTL_MS };
    globalThis.__maaumaMaliCatalog = cat;
  }

  const unmatchedTerms = [];
  const matchedFactorNames = [];

  const redCatalog = cat.factors.filter((f) => f.type === 2);
  const matchedReds = [];
  for (const rawRed of (Array.isArray(input.redFactors) ? input.redFactors : []).slice(0, 3)) {
    const key = normText(rawRed);
    if (!key) continue;
    const candidates = [key, ...(RED_ALIAS_PAIRS[rawRed] || []).map(normText)];
    let hit = null;
    for (const cand of candidates) {
      hit = redCatalog.find((f) => f.norm === cand);
      if (hit) break;
    }
    if (hit && !matchedReds.some((x) => x.num === hit.num)) {
      matchedReds.push(hit);
      matchedFactorNames.push(hit.name);
    } else if (!hit) {
      unmatchedTerms.push(String(rawRed));
    }
  }

  const whiteCatalog = cat.factors.filter((f) => f.type === 4 || f.type === 5 || f.type === 6);
  const matchedWhites = [];
  for (const rawWhite of (Array.isArray(input.whiteNames) ? input.whiteNames : []).slice(0, 8)) {
    const key = normText(rawWhite);
    if (!key) continue;
    const stripped = key.replace(/[○◎]$/u, "");
    const hit = whiteCatalog.find((f) => f.norm === key)
      || whiteCatalog.find((f) => f.norm === `${stripped}○`)
      || whiteCatalog.find((f) => f.norm === stripped)
      || whiteCatalog.find((f) => f.norm.includes(stripped));
    if (hit && !matchedWhites.some((x) => x.type === hit.type && x.num === hit.num)) {
      matchedWhites.push(hit);
      matchedFactorNames.push(hit.name);
    } else if (!hit) {
      unmatchedTerms.push(String(rawWhite));
    }
  }

  const cardIds = [];
  for (const rawChar of (Array.isArray(input.characterNames) ? input.characterNames : []).slice(0, 8)) {
    const key = normText(rawChar);
    if (!key) continue;
    const exact = cat.roles.filter((r) => r.norm === key);
    const hits = exact.length ? exact : cat.roles.filter((r) => r.norm.includes(key));
    if (!hits.length) {
      unmatchedTerms.push(String(rawChar));
      continue;
    }
    for (const r of hits) {
      if (!cardIds.includes(r.card_id) && cardIds.length < 20) cardIds.push(r.card_id);
    }
  }

  function redFilterEntry(factor, starMode) {
    if (starMode === "self3") return { num: factor.num, self_rarity: 3 };
    if (starMode === "self2") return { num: factor.num, self_rarity: 2 };
    if (starMode === "total9") return { num: factor.num, rarity: 9 };
    return { num: factor.num, rarity: 6 };
  }
  function buildFilterGroups(redFactor, whites, starMode) {
    const byType = new Map();
    if (redFactor) {
      byType.set(redFactor.type, [redFilterEntry(redFactor, starMode)]);
    }
    for (const w of whites) {
      if (!byType.has(w.type)) byType.set(w.type, []);
      byType.get(w.type).push({ num: w.num, rarity: 1 });
    }
    return [...byType.entries()].map(([type, values]) => ({ type, values }));
  }

  const starMode = String(input.starMode || "self3");
  const filterFull = input.filterFollowReachLimit === false ? 0 : 1;
  const maxPages = Math.min(2, Math.max(1, Number(input.maxPages) || 1));

  // Hard cap: max 5 HTTP search requests per click to respect official rate limits.
  const queryPlan = [];
  if (matchedWhites.length === 0) {
    const reds = matchedReds.length ? matchedReds : [null];
    for (const r of reds) {
      queryPlan.push({ filters: buildFilterGroups(r, [], starMode), pages: maxPages });
    }
  } else {
    const primaryReds = matchedReds.length ? matchedReds.slice(0, 2) : [null];
    const comboWhites = matchedWhites.slice(0, 2);
    for (const r of primaryReds) {
      const pages = matchedWhites.length === 1 ? maxPages : 1;
      queryPlan.push({ filters: buildFilterGroups(r, comboWhites, starMode), pages });
    }
    if (matchedWhites.length > 1) {
      const leadRed = primaryReds[0];
      for (const w of matchedWhites.slice(0, 4)) {
        if (queryPlan.length >= 5) break;
        queryPlan.push({ filters: buildFilterGroups(leadRed, [w], starMode), pages: 1 });
      }
    }
  }

  const recordsById = new Map();
  let queriedCount = 0;

  for (const plan of queryPlan) {
    if (queriedCount >= 5) break;
    for (let page = 1; page <= plan.pages; page += 1) {
      if (queriedCount >= 5) break;
      await pace();
      const body = signPayload({
        card_ids: cardIds.length ? cardIds.join(",") : "",
        filter_follow_reach_limit: filterFull,
        min_win_race_count: "",
        factor_filters: plan.filters.length ? JSON.stringify(plan.filters) : "",
        page_size: 20,
        page_num: page
      });
      const res = await fetch(`${API_BASE}/game/player/tools/uma/hero_card/search`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      }).then(parseApi);
      queriedCount += 1;
      const pageRecords = Array.isArray(res?.data?.records) ? res.data.records : [];
      for (const rec of pageRecords) {
        const rid = String(rec?.role_id ?? "");
        if (!rid || recordsById.has(rid)) continue;
        if (recordsById.size >= 120) break;
        const hc = rec?.hero_card || {};
        recordsById.set(rid, {
          role_id: rec.role_id,
          hero_card: {
            card_id: hc.card_id ?? null,
            name: String(hc.name || hc.card_name || ""),
            win_race_count: hc.win_race_count ?? null,
            factors: Array.isArray(hc.factors)
              ? hc.factors.map((f) => ({
                  type: Number(f.type ?? 0),
                  name: String(f.name || f.factor_name || ""),
                  rarity: Number(f.rarity ?? 0),
                  total_rarity: Number(f.total_rarity ?? 0)
                }))
              : []
          }
        });
      }
      if (!res?.data?.has_next_page || recordsById.size >= 120) break;
    }
    if (recordsById.size >= 120) break;
  }

  const desiredWhiteNorms = matchedWhites.map((w) => ({
    key: `${w.type}:${normText(w.name).replace(/[○◎]$/u, "")}`,
    stripped: normText(w.name).replace(/[○◎]$/u, ""),
    label: w.name
  }));
  const desiredRedNorms = new Set(matchedReds.map((r) => normText(r.name)));

  function scoreRecord(rec) {
    const factors = rec?.hero_card?.factors || [];
    let whiteTotalCount = 0;
    let whiteSelfCount = 0;
    let whiteTotalStars = 0;
    let whiteSelfStars = 0;
    let redTotalStars = 0;
    const redSummary = [];
    const matchedWhiteLabels = [];

    for (const f of factors) {
      const fn = normText(f.name);
      const fnStripped = fn.replace(/[○◎]$/u, "");
      if (f.type === 2 && ((f.rarity || 0) > 0 || (f.total_rarity || 0) > 0)) {
        if (!desiredRedNorms.size || desiredRedNorms.has(fn)) {
          redTotalStars += Number(f.total_rarity || f.rarity || 0);
        }
        if ((f.rarity || 0) > 0 || desiredRedNorms.has(fn)) {
          redSummary.push(`${f.name}${f.rarity ? `本体${f.rarity}★/` : ""}家系${f.total_rarity || 0}★`);
        }
      }
      if (f.type === 4 || f.type === 5 || f.type === 6) {
        const hitW = desiredWhiteNorms.find((w) => w.stripped === fnStripped);
        if (hitW) {
          const ownS = Number(f.rarity || 0);
          const totS = Number(f.total_rarity || ownS);
          if (totS > 0 || ownS > 0) {
            whiteTotalCount += 1;
            whiteTotalStars += totS;
            if (ownS > 0) {
              whiteSelfCount += 1;
              whiteSelfStars += ownS;
            }
            matchedWhiteLabels.push(`${f.name}${ownS > 0 ? `本体${ownS}★/` : ""}家系${totS}★`);
          }
        }
      }
    }
    const winCount = Number(rec?.hero_card?.win_race_count || 0);
    return {
      rec,
      whiteTotalCount,
      whiteSelfCount,
      whiteTotalStars,
      whiteSelfStars,
      redTotalStars,
      winCount,
      redSummary: redSummary.slice(0, 2).join(" · "),
      matchedWhiteLabels
    };
  }

  const scored = [...recordsById.values()].map(scoreRecord).sort((a, b) =>
    (b.whiteTotalCount - a.whiteTotalCount)
    || (b.whiteSelfCount - a.whiteSelfCount)
    || (b.whiteTotalStars - a.whiteTotalStars)
    || (b.whiteSelfStars - a.whiteSelfStars)
    || (b.redTotalStars - a.redTotalStars)
    || (b.winCount - a.winCount)
    || String(a.rec.role_id).localeCompare(String(b.rec.role_id))
  );

  const topScored = scored.slice(0, 40);
  return {
    records: topScored.map((s) => s.rec),
    preview: topScored.slice(0, 8).map((s) => ({
      role_id: s.rec.role_id,
      name: s.rec.hero_card.name,
      red_summary: s.redSummary,
      matched_whites: s.matchedWhiteLabels,
      white_hits: s.whiteTotalCount,
      white_total_stars: s.whiteTotalStars
    })),
    queried_count: queriedCount,
    matched_factors: matchedFactorNames,
    unmatched_terms: unmatchedTerms
  };
}
""";
}
