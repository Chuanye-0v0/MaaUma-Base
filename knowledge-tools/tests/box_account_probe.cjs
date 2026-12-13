// Load the actual account section. Only HTTP transport and DOM painting are stubbed.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(process.argv[2], "utf8");
const receipts = JSON.parse(fs.readFileSync(0, "utf8"));
const notes = [], requests = [];
const state = {accountsState:{active_account:"A"},supportBox:{account_id:"A",active_account:"A"},
               umaBox:{account_id:"A",active_account:"A"}};
const wait = () => {
  let resolve;
  const promise = new Promise(r=>{resolve=r;});
  return {promise,resolve};
};
let active = "A", oldWrite, oldRead, firstSwitch, switchEntered;
const api = async q => {
  requests.push(q);
  const account = {active_account:active, account_id:active, account_label:active,
                   accounts:[{id:"A", label:"A"}, {id:"B",label:"B"}]};
  if (q.action==="accounts.switch") {
    if (q.account_id==="missing") throw new Error("missing");
    if (firstSwitch) {
      const g=firstSwitch; firstSwitch=null; switchEntered.resolve();
      await g.promise;
    }
    active=q.account_id;
    return {...account,active_account:active,account_id:active,account_label:active};
  }
  if (q.action==="support.box.upsert" && oldWrite) return oldWrite.promise;
  if (q.action==="support.box.get" && oldRead) {const gate=oldRead;oldRead=null;return gate.promise;}
  if (q.action==="uma.box.import") return receipts.uma;
  if (q.action==="support.box.import") return receipts.support;
  return account;
};
const ctx=vm.createContext({window:{}, state, $:()=>null, api, status:s=>notes.push(s)});
vm.runInContext(source.slice(source.indexOf("function normalizeAccountsList("),
                             source.indexOf("async function recommendSupportDeck(")),ctx);
Object.assign(ctx,{renderSupportBox(){},renderUmaBox(){}});
(async()=>{
  const reading=wait(), file={text:()=>reading.promise};
  const oldRequests=[ctx.importSupportBoxFile(file), ctx.importUmaBoxFile(file)];
  oldWrite=wait();
  const write=ctx.upsertSupportBoxCard("30028",4,50);
  const oldAccount={active_account:"A",account_id:"A",count:999};
  const readGate=oldRead=wait();
  const read=ctx.loadSupportBox();
  await ctx.switchSupportBoxAccount("B");
  reading.resolve("{}");
  const cancelled=await Promise.allSettled(oldRequests);
  assert.ok(cancelled.every(r=>r.status==="rejected" && /未导入/.test(r.reason.message)));
  assert.equal(requests.filter(r=>r.action.endsWith(".import")).length,0,"pending files must not write after a switch");
  oldWrite.resolve(oldAccount);readGate.resolve(oldAccount);
  await Promise.all([write,read]);
  for (const box of [state.accountsState,state.supportBox,state.umaBox]) {
    assert.equal(box.active_account,"B","stale response changed active user");
    assert.notEqual(box.count,999);
  }
  assert.equal(requests.find(r=>r.action==="support.box.upsert").account_id,"A");
  await ctx.importSupportBoxFile(file);await ctx.importUmaBoxFile(file);
  assert.match(notes.at(-2),/1 张支援卡/);
  assert.match(notes.at(-1),/1 位马娘.*1 条/);
  await ctx.removeSupportBoxCard("30028");
  await ctx.upsertUmaBoxEntry("100101");await ctx.removeUmaBoxEntry("100101");
  for(const q of requests.filter(q=>/\.(import|remove|upsert)$/.test(q.action))) {
    assert.equal(q.account_id,q.action==="support.box.upsert"?"A":"B");
    assert.equal(q.expected_active_account_id,q.account_id);
  }
  await assert.rejects(ctx.switchSupportBoxAccount("missing"));
  const delayed=firstSwitch=wait();switchEntered=wait();
  const earlier=ctx.switchSupportBoxAccount("A");
  await switchEntered.promise;
  const later=ctx.switchSupportBoxAccount("B");
  const refresh=ctx.reloadAccountAssets();
  delayed.resolve();
  await Promise.all([earlier,later,refresh]);
  assert.equal(active,"B");
  assert.equal(state.accountsState.active_account,"B");
  assert.equal(state.supportBox.active_account,"B");
  assert.equal(state.umaBox.active_account,"B");
  await ctx.upsertUmaBoxEntry("100101");
  assert.equal(requests.at(-1).account_id,"B");
  console.log("PASS file binding, stale reads/writes, counts and rapid switching");
})().catch(e=>{console.error(e);process.exitCode=1;});
