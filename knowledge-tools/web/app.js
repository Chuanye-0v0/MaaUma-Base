"use strict";
const $=(id)=>document.getElementById(id);
const state={server:"cn",characters:[],sp:[],deck:[],recommendedDeck:[],accountsState:{active_account:"default",account_label:"默认账号",accounts:[]},supportBox:{cards:{},items:[],count:0,active_account:"default",account_id:"default",account_label:"默认账号",accounts:[]},umaBox:{umas:{},items:[],count:0,active_account:"default",account_id:"default",account_label:"默认账号",accounts:[]},umaSelected:null,simBatchSkills:[],simBatchResult:null,sources:{},libraryId:"",nodes:{},page:"search",courseRows:[],coursePresetCat:"sprint",integration:null};
const pages={search:["资料查询","按名字或编号查技能、角色与支援卡。"],parents:["继承系谱","把目标、亲代、祖辈和马库放在同一张图里。"],sp:["SP 与配卡","先列技能清单，再按启发、切者和已学技能计算费用。"],box:["我的支援卡库","管理多账号支援卡盒、突破等级与 JSON 导入导出。"],umas:["我的马娘库","管理多账号已拥有马娘、星级、觉醒等级与 JSON 导入导出。"],simulation:["赛道与技能收益","在明确的面板与机制模型下，比较一项技能的参考收益。"],inventory:["我的马库","导入自己的成品，再区分已有、可借与待培养。"]};
const slots=[["target","育成目标"],["parent_a","亲代 A"],["parent_b","亲代 B"],["gp_a1","A 的祖辈 1"],["gp_a2","A 的祖辈 2"],["gp_b1","B 的祖辈 1"],["gp_b2","B 的祖辈 2"]];
function el(tag,text,className){const node=document.createElement(tag);if(text!==undefined&&text!==null)node.textContent=String(text);if(className)node.className=className;return node;}
function plain(value){return String(value??"").replace(/<br\s*\/?\s*>/gi,"\n").replace(/<[^>]*>/g,"").replace(/&nbsp;/g," ").replace(/&amp;/g,"&").replace(/&lt;/g,"<").replace(/&gt;/g,">");}
function kindName(value){return {purchasable:"可学习技能",native_unique:"原生固有",inherited_unique:"继承固有",unique:"原生固有",inherited:"继承固有",evolved:"进化技能",negative:"负面技能",support:"支援卡",character:"角色",costume:"衣装"}[value]||value||"";}
function number(value,digits=2){return typeof value==="number"?Number(value.toFixed(digits)).toLocaleString():value??"—";}
function status(text,error=false){$("global-status").textContent=text;$("global-status").className="status"+(error?" error":"");}
function changePage(id){state.page=id;document.querySelectorAll(".page").forEach(p=>p.classList.toggle("active",p.id==="page-"+id));document.querySelectorAll(".nav").forEach(p=>p.classList.toggle("active",p.dataset.page===id));$("page-title").textContent=pages[id][0];$("page-intro").textContent=pages[id][1];if(id==="parents")requestAnimationFrame(drawPedigree);}
window.__maaumaSetTheme=(t)=>{if(t==="dark"||t==="light"){document.documentElement.dataset.theme=t;if(state.page==="parents")requestAnimationFrame(drawPedigree);}};
window.__maaumaSetPage=(p)=>{if(Object.hasOwn(pages,p))changePage(p);};
window.__maaumaLoadContext=(contextId)=>{if(typeof contextId==="string"&&contextId.trim())return loadIntegrationContext(contextId.trim());};
function browserSimulation(request){return new Promise((resolve,reject)=>{const ruleset=request.ruleset==="global"?"global":"jp";const worker=new Worker(`/engine/${ruleset}.worker.js`);const id=Date.now();const timer=setTimeout(()=>{worker.terminate();reject(new Error("本地模拟超时，可减少样本后重试。"));},45000);worker.onmessage=event=>{if(event.data.id!==id)return;clearTimeout(timer);worker.terminate();const packet=event.data.result;if(!packet.ok)return reject(new Error(packet.message||packet.error||"参考计算未完成。"));resolve({...packet.result,metadata:{...packet.metadata,execution_transport:"browser_worker"}});};worker.onerror=()=>{clearTimeout(timer);worker.terminate();reject(new Error("浏览器参考引擎未能载入。"));};worker.postMessage({id,request});});}
async function api(request){const payload={server:state.server,...request};const response=await fetch("/api/tool",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});const packet=await response.json();if(!packet.ok){if(String(request.action).startsWith("simulation.")&&packet.result?.error==="simulation_runtime_unavailable")return browserSimulation(payload);throw new Error(packet.error||packet.result?.error||"这次计算未完成，输入仍保留。");}return packet.result;}
function bind(id,fn){$(id).addEventListener("click",async()=>{const button=$(id);button.disabled=true;status("正在处理…");try{await fn();if($("global-status").textContent==="正在处理…")status("已完成。");}catch(error){status(error.message,true);}finally{button.disabled=false;}});}
function sourceBlock(parent,value){const details=el("details");details.append(el("summary","来源、版本与计算条件"));details.append(el("pre",JSON.stringify(value,null,2)));parent.append(details);}
function warnings(parent,value){let rows=value.warnings||value.assumptions||value.metadata?.assumptions||[];if(!Array.isArray(rows))rows=typeof rows==="string"?[rows]:[];rows=[...new Set(rows.filter(Boolean).map(row=>typeof row==="string"?row:JSON.stringify(row)))];for(const row of rows.slice(0,3))parent.append(el("div",row,"notice warning"));if(rows.length>3){const more=el("details");more.append(el("summary",`其他计算假设（${rows.length-3}）`));const list=el("ul");for(const row of rows.slice(3))list.append(el("li",row));more.append(list);parent.append(more);}}
function listItems(result){return result.items||result.matches||result.results||[];}
function itemName(item){return item.name||item.display_name||item.reference_name||item.name_cn||item.name_ja||item.japanese_name||item.db_id||item.id||"未命名";}
function itemId(item){return String(item.db_id||item.id||item.skill_id||item.character_id||item.card_id||"");}
function renderList(container,items,onSelect){container.replaceChildren();if(!items.length){container.append(el("div","当前条件没有找到资料。可换个名字、编号或区服再查。","empty"));return;}for(const item of items){const card=el("div",null,"item");card.tabIndex=0;card.append(el("div",itemName(item),"item-title"));const info=[kindName(item.kind||item.variant||item.type),itemId(item),plain(item.description||item.description_cn)].filter(Boolean);card.append(el("div",info.join(" · "),"item-sub"));card.addEventListener("click",()=>onSelect(item));card.addEventListener("keydown",e=>{if(e.key==="Enter")onSelect(item);});container.append(card);}}
function addButton(parent,text,callback,className=""){const button=el("button",text,className);button.addEventListener("click",callback);parent.append(button);return button;}
function summarize(parent,result){parent.replaceChildren();if(result.message)parent.append(el("p",result.message));warnings(parent,result);const labels={factor:"适性类型",baseline_rank:"原始适性",target_rank:"目标适性",required_stars:"所需红星总数",known_stars:"已确认红星",additional_stars:"还缺红星",max_start_rank:"开局提升上限",confirmed_start_rank_lower_bound:"已确认开局适性",planned_target_stars:"待培养目标红星",name:"马库名称",entry_count:"成品数量",server:"资料区服",revision:"保存版本"};const simple={};for(const [key,value]of Object.entries(result))if(labels[key]&&(value===null||["string","number"].includes(typeof value)))simple[labels[key]]=value;if(Object.keys(simple).length){const dl=el("dl",null,"key-values");for(const [key,value]of Object.entries(simple)){dl.append(el("dt",key),el("dd",value===null?"尚未确定":({cn:"国服／简中",tw:"繁中服",jp:"日服",dirt:"泥地",turf:"草地"}[value]||String(value))));}parent.append(dl);}sourceBlock(parent,result);}

async function search(){const action=$("search-kind").value;const result=await api({action,query:$("search-query").value,limit:50});renderList($("search-results"),listItems(result),item=>detail(action,item));state.sources.search=result.dataset||result.sources||{};status(`找到 ${result.total??listItems(result).length} 条。`);}
async function detail(kind,item){
  try{
    const action=kind==="entity.search"?"entity.names":kind.replace(".search",".detail");
    const result=await api({action,id:itemId(item),query:kind==="entity.search"?itemId(item):undefined,kind:item.kind,skill_id:itemId(item),character_id:item.character_id,card_id:item.card_id});
    const value=result.skill||result.entity||result.support||(result.items||[]).find(row=>itemId(row)===itemId(item))||(result.items||[])[0]||result,target=$("search-detail");
    target.replaceChildren(el("h2",itemName(value)||itemName(item)));
    target.append(el("span",kindName(value.kind),"badge"));
    if(value.mechanics_in_selected_snapshot===false)target.append(el("div","当前区服快照没有这条效果记录，以下对应名或外部资料仅作参考。","notice warning"));
    if(value.description)target.append(el("p",plain(value.description)));
    if(value.names){
      const dl=el("dl");
      for(const [lang,name]of Object.entries(value.names))dl.append(el("dt",{zh_cn:"简中名",zh_tw:"繁中名",ja:"日文名",en:"英文名"}[lang]||lang),el("dd",plain(typeof name==="string"?name:JSON.stringify(name))));
      target.append(dl);
    }
    for(const branch of value.activation_branches||[]){
      target.append(el("h3",`触发分支 ${branch.branch||""}`));
      const phrases=[];
      for(const group of branch.condition_explanation||[]){
        const terms=(group.all||[]).map(term=>{
          const label=term.label_zh_cn||term.variable;
          if(term.random_position&&term.value===1)return label;
          const operator={">=":"≥","<=":"≤","==":"=","!=":"≠"}[term.operator]||term.operator||"";
          return `${label} ${operator} ${term.value??""}`.trim();
        });
        if(terms.length)phrases.push(terms.join("，且 "));
      }
      target.append(el("p",phrases.length?phrases.join("；或 "):branch.condition_code||"条件信息见来源"));
      if(branch.precondition_code)target.append(el("p","前置条件："+branch.precondition_code,"hint"));
      for(const effect of branch.effects||[]){
        const label={target_speed:"目标速度",current_speed:"当前速度",acceleration:"加速度",hp_recovery:"耐力恢复"}[effect.kind]||effect.kind||`效果${effect.ability_type}`;
        const unit=["target_speed","current_speed"].includes(effect.kind)?" m/s":effect.kind==="acceleration"?" m/s²":"";
        target.append(el("p",`${label} ${Number(effect.value)>0?"+":""}${effect.value??effect.raw_value??"待解释"}${unit}`));
      }
      if(branch.duration?.base_seconds!==undefined)target.append(el("p",`基础持续 ${branch.duration.base_seconds} 秒；实际触发与时长可在赛道模拟中查看。`,"hint"));
    }
    if(kind==="skill.search"){
      const tools=el("div",null,"form-line");
      addButton(tools,"加入 SP 清单",()=>{addSp({...item,...value});changePage("sp");});
      addButton(tools,"拿去模拟比较",async()=>{changePage("simulation");await chooseSimulationSkill({...item,...value});});target.append(tools);
      if(value.relations?.lower?.length){const related=el("div",null,"chips");related.append(el("span","下位 / 前置技能：","hint"));for(const id of value.relations.lower)addButton(related,"查看 "+id,()=>detail("skill.search",{id}),"chip");target.append(related);}
    }
    if(kind==="support.search"&&(value.effects_max_reference||value.unique_effect_summary)){
      target.append(el("h3","关键面板（满破参考）"));
      const eff=value.effects_max_reference||{};
      const effLabels=[["race_bonus","赛后加成","%"],["hint_levels","启发等级","Lv"],["hint_frequency","启发发生率","%"],["training_effectiveness","训练效果","%"],["friendship_bonus","友情加成","%"],["specialty_priority","得意率",""],["mood_effect","干劲效果","%"],["fan_bonus","粉丝加成","%"],["skill_pt_bonus","技能Pt加成",""]];
      const edl=el("dl",null,"key-values");let anyEff=false;
      for(const [k,label,unit]of effLabels){if(typeof eff[k]==="number"){edl.append(el("dt",label),el("dd",k==="hint_levels"?`+${eff[k]} ${unit}`:`+${eff[k]}${unit}`));anyEff=true;}}
      if(anyEff)target.append(edl);
      const u=value.unique_effect_summary;
      if(u){
        const uParts=(u.unconditional_effects||[]).map(e=>`${e.label} +${e.value}${e.unit||""}`);
        if(Array.isArray(u.conditional_descriptions)&&u.conditional_descriptions.length)uParts.push(...u.conditional_descriptions);
        else if(u.has_conditional_unique)uParts.push("含条件触发固有");
        if(uParts.length)target.append(el("p",`固有效果（Lv${u.level??"?"}）：${uParts.join("、")}`,"hint"));
      }
      target.append(el("p",value.effects_reference_note||"满破基础效果参考（不含固有合并，实际按持有突破为准）。","hint"));
    }
    warnings(target,result);sourceBlock(target,result);
  }catch(error){status(error.message,true);}
}

function characterId(value){if(!value)return null;const match=String(value).match(/#(\d+)\s*$/);if(match)return Number(match[1]);if(/^\d+$/.test(String(value)))return Number(value);const key=String(value).trim();const found=state.characters.filter(row=>[itemName(row),row.japanese_name,...(row.aliases||[])].includes(key));return found.length===1?Number(found[0].character_id||found[0].id):null;}
function characterLabel(id){const row=state.characters.find(row=>Number(row.character_id||row.id)===Number(id));return row?`${itemName(row)} · #${id}`:id?`#${id}`:"";}
function assignNodeCharacter(key,id,locked){
  const previous=state.nodes[key]||{},same=Number(previous.character_id||0)===Number(id||0);
  state.nodes[key]=same?{...previous,character_id:id,locked}:{character_id:id,locked,status:"unknown"};
  if(!same&&(key==="parent_a"||key==="parent_b")){
    const side=key==="parent_a"?"a":"b";
    for(const childKey of [`gp_${side}1`,`gp_${side}2`]){
      const child=state.nodes[childKey]||{};
      if(child.ancestry_bound_to_entry!==true&&child.source_kind!=="recorded_ancestor")continue;
      state.nodes[childKey]={character_id:null,locked:false,status:"unknown"};
      const input=document.querySelector(`[data-character=${childKey}]`),lock=document.querySelector(`[data-lock=${childKey}]`);
      if(input)input.value="";if(lock)lock.checked=false;
      const label=document.querySelector(`[data-node=${childKey}] .node-status`);if(label)label.textContent="祖辈需重新选择";
    }
  }
  return state.nodes[key];
}
function renderPedigree(){const graph=$("pedigree");graph.replaceChildren();for(const [key,label]of slots){const node=el("div",null,"pedigree-node "+key+(key.startsWith("gp")?" gp":""));node.dataset.node=key;const heading=el("div",null,"node-label");heading.append(el("span",label));const lockLabel=el("label",null,"node-lock");const lock=document.createElement("input");lock.type="checkbox";lock.checked=Boolean(state.nodes[key]?.locked);lock.dataset.lock=key;lockLabel.append(lock,el("span","锁定"));heading.append(lockLabel);const input=document.createElement("input");input.className="node-input";input.setAttribute("list","character-options");input.placeholder="输入名字选择";input.dataset.character=key;input.value=characterLabel(state.nodes[key]?.character_id);input.addEventListener("change",()=>{const id=characterId(input.value);assignNodeCharacter(key,id,Boolean(id));lock.checked=Boolean(id);if(id)input.value=characterLabel(id);node.querySelector('.node-status').textContent={owned:"已有",borrowable:"可借",planned:"待培养",unknown:"持有状态未知"}[state.nodes[key].status]||state.nodes[key].status;});lock.addEventListener("change",()=>{state.nodes[key]={...(state.nodes[key]||{}),locked:lock.checked};});node.append(heading,input,el("div",state.nodes[key]?.status?({owned:"已有",borrowable:"可借",planned:"待培养",unknown:"持有状态未知"}[state.nodes[key].status]||state.nodes[key].status):"角色参考","node-status"));graph.append(node);}requestAnimationFrame(drawPedigree);}
function drawPedigree(){const root=$("pedigree");root.querySelector("svg")?.remove();if(!root.offsetWidth)return;const ns="http://www.w3.org/2000/svg";const svg=document.createElementNS(ns,"svg");svg.setAttribute("width",root.clientWidth);svg.setAttribute("height",root.clientHeight);svg.classList.add("pedigree-lines");const base=root.getBoundingClientRect();const stroke=getComputedStyle(document.documentElement).getPropertyValue("--line").trim()||"#b3c4df";for(const [from,to]of [["target","parent_a"],["target","parent_b"],["parent_a","gp_a1"],["parent_a","gp_a2"],["parent_b","gp_b1"],["parent_b","gp_b2"]]){const a=root.querySelector(`[data-node=${from}]`).getBoundingClientRect(),b=root.querySelector(`[data-node=${to}]`).getBoundingClientRect();const x1=a.left+a.width/2-base.left,y1=a.bottom-base.top,x2=b.left+b.width/2-base.left,y2=b.top-base.top;const path=document.createElementNS(ns,"path");path.setAttribute("d",`M ${x1} ${y1} V ${(y1+y2)/2} H ${x2} V ${y2}`);path.setAttribute("stroke",stroke);path.setAttribute("stroke-width","2");path.setAttribute("fill","none");svg.append(path);}root.prepend(svg);}
async function parentProfiles(){const result=await api({action:"parents.profiles"});state.characters=result.characters||result.selected_profile?.characters||[];const options=$("character-options");options.replaceChildren();for(const row of state.characters){const option=document.createElement("option");option.value=characterLabel(row.character_id||row.id);options.append(option);}state.sources.parents=result.selected_profile||result.profiles||result;renderPedigree();}
function readNodes(){for(const [key]of slots){const input=document.querySelector(`[data-character=${key}]`);if(input){const id=characterId(input.value);assignNodeCharacter(key,id,document.querySelector(`[data-lock=${key}]`).checked);}}return state.nodes;}
function renderParentResult(result){
  const value=result.best||result.suggestions?.[0]||result,target=$("parents-result");target.replaceChildren();
  const compatibility=value.compatibility||value,strip=el("div",null,"score-strip");
  for(const [title,score]of [["基础相性",compatibility.total],["已知分项小计",compatibility.known_subtotal]]){
    if(score===undefined)continue;const tile=el("div",null,"score-tile");tile.append(el("small",title),el("strong",score===null?"待补齐":number(score)));strip.append(tile);
  }
  target.append(strip);
  for(const issue of value.feasibility?.issues||[])target.append(el("div",issue.message||"当前组合有待调整的位置。","notice warning"));
  if(value.feasibility?.planned_nodes?.length)target.append(el("p",`包含 ${value.feasibility.planned_nodes.length} 个待培养节点，目标因子不会计作已拥有。`,"hint"));
  if(compatibility.detail){const labels={target_parent_a:"目标与亲代 A",target_parent_b:"目标与亲代 B",parents:"两亲代之间",ancestor_a1:"目标、亲代 A 与祖辈 1",ancestor_a2:"目标、亲代 A 与祖辈 2",ancestor_b1:"目标、亲代 B 与祖辈 1",ancestor_b2:"目标、亲代 B 与祖辈 2"};const table=el("table");for(const row of compatibility.detail){const tr=el("tr");tr.append(el("td",row.label||labels[row.key]||row.key),el("td",row.score===null?"待补资料":number(row.score)));table.append(tr);}target.append(table);}
  const probability=value.probability;
  if(probability){
    target.append(el("h3","所选模型下的继承概率参考"));
    if(probability.message)target.append(el("p",probability.message));
    const row=el("div",null,"score-strip");
    for(const [key,label]of [["probability_A","到 A 的参考概率"],["probability_S","到 S 的参考概率"],["probability_goal","达到目标的参考概率"]]){
      if(probability[key]===undefined)continue;const tile=el("div",null,"score-tile");tile.append(el("small",label),el("strong",probability[key]===null?"资料未全":number(probability[key]*100)+"%"));row.append(tile);
    }
    target.append(row,el("p","这是具名参考模型的假设结果，未按真实国服概率校准。","hint"));
  }
  warnings(target,result);target.append(el("p","基础分、实际胜场与后续继承概率分别记录。","hint"));sourceBlock(target,result);
}
function parentRequest(action){return {action,nodes:readNodes(),library_id:$("parent-library").value||state.libraryId||undefined,replace_unlocked:$("replace-unlocked").checked,probability_model:$("probability-model").value||undefined,forecast_planned:$("forecast-planned").checked,aptitude_goal:$("include-aptitude-goal").checked?{factor:"dirt",baseline_rank:$("aptitude-from").value,target_rank:$("aptitude-to").value}:undefined,limit:5};}
async function parentAction(action){const result=await api(parentRequest(action));if(action==="parents.suggest"&&result.best_nodes){for(const [key]of slots){const node=result.best_nodes[key];if(node!==undefined)state.nodes[key]=typeof node==="number"?{character_id:node}:node||{};}renderPedigree();}renderParentResult(result);}

function knowledgeDbId(item){const value=item.db_id;return ["string","number"].includes(typeof value)&&/^[1-9]\d*$/.test(String(value))?String(value):undefined;}
function addSp(item){const id=itemId(item);if(!state.sp.some(row=>row.id===id))state.sp.push({id,name:itemName(item),target_skill_id:item.skill_id||id,db_id:knowledgeDbId(item),hint_level:0,learned:false});renderSp();}
function renderSp(){const body=$("sp-rows");body.replaceChildren();for(const row of state.sp){const tr=el("tr");tr.append(el("td",row.name));const hint=el("select");for(let i=0;i<=5;i++){const option=el("option",`Lv ${i}`);option.value=i;hint.append(option);}hint.value=row.hint_level;hint.addEventListener("change",()=>{row.hint_level=Number(hint.value);row.declaredHint=true;});const td=el("td");td.append(hint);tr.append(td);const own=document.createElement("input");own.type="checkbox";own.checked=row.learned;own.addEventListener("change",()=>{row.learned=own.checked;row.declaredLearned=true;});const owned=el("td");owned.append(own);tr.append(owned);const remove=el("td");addButton(remove,"移除",()=>{state.sp=state.sp.filter(item=>item!==row);renderSp();});tr.append(remove);body.append(tr);}if(!state.sp.length){const tr=el("tr");const td=el("td","还没有技能。可从搜索结果加入。","muted");td.colSpan=4;tr.append(td);body.append(tr);}}
async function spSearch(){const result=await api({action:"skill.search",query:$("sp-query").value,limit:12});const target=$("sp-candidates");target.replaceChildren();for(const item of listItems(result))addButton(target,itemName(item),()=>addSp(item),"chip");}
async function spQuote(){const result=await api({action:"sp.quote",skills:state.sp.map(row=>({skill_id:row.id,hint_level:row.hint_level,learned:row.learned})),learned:state.sp.filter(row=>row.learned).map(row=>row.id),cutting_edge:$("cutting-edge").checked,budget:$("sp-budget").value?Number($("sp-budget").value):undefined});const target=$("sp-result");target.replaceChildren();const total=result.total||{};const subtotal=total.known_subtotal||{};const title=total.low===null?`已知小计 ${number(subtotal.low)}～${number(subtotal.high)} SP`:total.low===total.high?`合计 ${number(total.low)} SP`:`合计 ${number(total.low)}～${number(total.high)} SP`;target.append(el("h2",title));for(const row of result.items||[])target.append(el("p",`${row.name||row.skill_id}：${row.cost?.low??row.low??"待确认"}${(row.cost?.high??row.high)!==(row.cost?.low??row.low)?"～"+(row.cost?.high??row.high):""} SP`));if(result.message)target.append(el("p",result.message,"hint"));warnings(target,result);sourceBlock(target,result);}
async function supportSearch(){const result=await api({action:"support.search",query:$("support-query").value,limit:12});const target=$("support-candidates");target.replaceChildren();for(const item of listItems(result))addButton(target,itemName(item),()=>{if(!state.deck.some(row=>supportCardId(row)===supportCardId(item))){const slot=nextDeckSlot();if(state.deck.length>=6||slot===undefined){status("卡组已有六张，请先移除一个卡位再添加。",true);return;}state.deck.push({...item,slot});}renderDeck();},"chip");}
function supportCardId(card){const id=card.card_id??card.db_id??card.id;return /^\d+$/.test(String(id??""))&&Number(id)>0?String(id):"";}
function supportLabel(card,index){const types={speed:"速度",stamina:"耐力",power:"力量",guts:"毅力",wisdom:"智力",intelligence:"智力",friend:"友人",group:"团队",unknown:"类型未知"};const id=supportCardId(card);const label=card.name||card.display_name||(id?`支援卡 #${id}`:`${types[card.type||card.support_type]||card.type||card.support_type||"类型未知"}卡`);const level=typeof card.level==="number"?`Lv ${card.level}`:"等级未知";const breaks=typeof card.limit_breaks==="number"?`${card.limit_breaks} 破`:"突破未知";return `${Number.isInteger(card.slot)?card.slot+1:index+1} · ${label} · ${level} / ${breaks}`;}
function renderDeck(){const target=$("deck");target.replaceChildren();state.deck.forEach((card,index)=>addButton(target,supportLabel(card,index)+" ×",()=>{state.deck=state.deck.filter(row=>row!==card);renderDeck();},"chip"));}
function formatCardEffects(card,effOverride=null,uniqueOverride=null){
  const eff=effOverride!==null?effOverride:card?.effects_max_reference;
  const u=uniqueOverride||card?.unique_effect_summary;
  const parts=[];
  if(eff&&typeof eff==="object"){
    if(typeof eff.race_bonus==="number"&&eff.race_bonus>0)parts.push(`赛后 +${eff.race_bonus}%`);
    const hasHintLv=typeof eff.hint_levels==="number"&&eff.hint_levels>0;
    const hasHintFreq=typeof eff.hint_frequency==="number"&&eff.hint_frequency>0;
    if(hasHintLv&&hasHintFreq)parts.push(`启发 +${eff.hint_levels}Lv/${eff.hint_frequency}%`);
    else if(hasHintLv)parts.push(`启发 +${eff.hint_levels}Lv`);
    else if(hasHintFreq)parts.push(`启发发生 +${eff.hint_frequency}%`);
    if(typeof eff.training_effectiveness==="number"&&eff.training_effectiveness>0)parts.push(`训效 +${eff.training_effectiveness}%`);
    if(typeof eff.friendship_bonus==="number"&&eff.friendship_bonus>0)parts.push(`友情 +${eff.friendship_bonus}%`);
    if(typeof eff.specialty_priority==="number"&&eff.specialty_priority>0)parts.push(`得意 ${eff.specialty_priority}`);
    if(typeof eff.fan_bonus==="number"&&eff.fan_bonus>0)parts.push(`粉丝 +${eff.fan_bonus}%`);
    if(typeof eff.skill_pt_bonus==="number"&&eff.skill_pt_bonus>0)parts.push(`SP +${eff.skill_pt_bonus}`);
  }
  if(u){
    const uList=(u.unconditional_effects||[]).map(e=>`${e.label}+${e.value}${e.unit||""}`);
    if(Array.isArray(u.conditional_descriptions)&&u.conditional_descriptions.length)uList.push(...u.conditional_descriptions);
    else if(u.has_conditional_unique)uList.push("条件固有");
    const statusTag=u.active_status==="locked"?"未解锁·":u.active_status==="unknown"?"固有未知·":"";
    if(uList.length)parts.push(`${statusTag}固有(${uList.join("/")})`);
  }
  return parts.length?parts.join(" · "):"—";
}
function normalizeAccountsList(raw){
  if(Array.isArray(raw))return raw.map(acc=>({
    id:String(acc?.id||acc?.account_id||""),
    label:String(acc?.label||acc?.name||acc?.id||acc?.account_id||"默认账号"),
    count:acc?.count,
    support_count:acc?.support_count??acc?.cards_count??acc?.count,
    uma_count:acc?.uma_count??acc?.umas_count
  })).filter(acc=>acc.id);
  if(raw&&typeof raw==="object"){
    return Object.entries(raw).map(([id,acc])=>({
      id:String(acc?.id||id),
      label:String(acc?.label||acc?.name||id||"默认账号"),
      count:acc?.count,
      support_count:acc?.support_count??acc?.cards_count??acc?.count,
      uma_count:acc?.uma_count??acc?.umas_count
    })).filter(acc=>acc.id);
  }
  return [];
}
function applyAccountState(result){
  if(!result||typeof result!=="object")return;
  const prev=state.accountsState||{active_account:"default",account_label:"默认账号",accounts:[]};
  const activeId=String(result.active_account||result.account_id||result.active_account_id||prev.active_account||"default");
  const normalized=normalizeAccountsList(result.accounts);
  const accounts=normalized.length?normalized:(prev.accounts||[]);
  const activeEntry=accounts.find(acc=>acc.id===activeId);
  const activeLabel=String(result.account_label||result.label||activeEntry?.label||prev.account_label||"默认账号");
  state.accountsState={active_account:activeId,account_label:activeLabel,accounts};
  if(prev.active_account!==activeId){
    // Never relabel a previous owner's rows while loading the next two boxes.
    state.supportBox=null;
    state.umaBox=null;
    state.recommendedDeck=[];
    if($("recommend-apply-deck"))$("recommend-apply-deck").disabled=true;
    $("recommend-result")?.replaceChildren();
    renderSupportBox();
    renderUmaBox();
  }
  if(state.supportBox){
    state.supportBox.active_account=activeId;
    state.supportBox.account_id=activeId;
    state.supportBox.account_label=activeLabel;
    if(accounts.length){
      const prevMap=new Map((state.supportBox.accounts||[]).map(a=>[String(a.id||a.account_id),a]));
      state.supportBox.accounts=accounts.map(acc=>({...acc,count:acc.support_count??acc.count??prevMap.get(acc.id)?.count??0}));
    }
  }
  if(state.umaBox){
    state.umaBox.active_account=activeId;
    state.umaBox.account_id=activeId;
    state.umaBox.account_label=activeLabel;
    if(accounts.length)state.umaBox.accounts=accounts;
  }
}
function applySupportBoxResult(result){
  const prevAcc=state.accountsState||{};
  const activeId=result.active_account||result.account_id||prevAcc.active_account||"default";
  const activeLabel=result.account_label||prevAcc.account_label||"默认账号";
  const accounts=normalizeAccountsList(result.accounts);
  state.supportBox={
    cards:result.cards||{},
    items:result.items||[],
    count:result.count??0,
    active_account:activeId,
    account_id:result.account_id||activeId,
    account_label:activeLabel,
    accounts:accounts.length?accounts:(state.supportBox?.accounts||prevAcc.accounts||[]),
  };
  if(accounts.length||result.active_account||result.account_id){
    applyAccountState({active_account:activeId,account_label:activeLabel,accounts:accounts.length?accounts:undefined});
  }
  renderSupportBox();
}
function renderSupportBox(){
  const activeLabel=state.accountsState?.account_label||state.supportBox?.account_label||"默认账号";
  const activeId=state.accountsState?.active_account||state.supportBox?.active_account||"default";
  const spLabel=$("sp-box-account-label"),spBadge=$("sp-box-count-badge");
  if(spLabel)spLabel.textContent=activeLabel;
  if(spBadge)spBadge.textContent=`${state.supportBox?.count??0} 张`;
  const accSel=$("box-account-select");
  if(accSel){
    accSel.replaceChildren();
    const accounts=(state.accountsState?.accounts?.length?state.accountsState.accounts:state.supportBox?.accounts)||[];
    const supportCounts=new Map((state.supportBox?.accounts||[]).map(a=>[String(a.id||a.account_id),a.support_count??a.count]));
    for(const acc of accounts){
      const id=String(acc.id||acc.account_id||"");
      const label=acc.label||acc.name||id;
      const cnt=acc.support_count??acc.count??supportCounts.get(id);
      const opt=el("option",cnt!==undefined&&cnt!==null?`${label} (${cnt} 张)`:label);
      opt.value=id;
      accSel.append(opt);
    }
    if(activeId)accSel.value=activeId;
  }
  const delBtn=$("box-delete-account-btn");
  if(delBtn)delBtn.disabled=activeId==="default";
  const badge=$("box-count-badge"),body=$("box-rows");
  if(!badge||!body)return;
  const rawItems=state.supportBox?.items||[];
  badge.textContent=`${state.supportBox?.count??rawItems.length} 张`;
  const filterType=$("box-filter-type")?.value||"";
  const filterRarity=$("box-filter-rarity")?.value||"";
  const sortBy=$("box-sort")?.value||"id_asc";
  const normType=t=>t==="intelligence"?"wisdom":t;
  let items=rawItems.filter(entry=>{
    const card=entry.card||{};
    if(filterType&&normType(card.type)!==filterType)return false;
    if(filterRarity&&String(card.rarity||"").toUpperCase()!==filterRarity)return false;
    return true;
  });
  const rarityRank={SSR:3,SR:2,R:1};
  items=[...items].sort((a,b)=>{
    if(sortBy==="rarity_desc"){
      const diff=(rarityRank[String(b.card?.rarity||"").toUpperCase()]||0)-(rarityRank[String(a.card?.rarity||"").toUpperCase()]||0);
      if(diff!==0)return diff;
    }else if(sortBy==="lb_desc"){
      const diff=(b.limit_breaks??-1)-(a.limit_breaks??-1);
      if(diff!==0)return diff;
    }else if(sortBy==="name_asc"){
      const diff=itemName(a.card||{}).localeCompare(itemName(b.card||{}));
      if(diff!==0)return diff;
    }
    return String(a.card_id).localeCompare(String(b.card_id));
  });
  body.replaceChildren();
  if(!items.length){
    const msg=rawItems.length?"当前筛选条件下没有支援卡。":"卡盒暂无支援卡；可在上方搜索添加或导入 JSON。";
    const tr=el("tr"),td=el("td",msg,"muted");
    td.colSpan=5;tr.append(td);body.append(tr);return;
  }
  for(const entry of items){
    const card=entry.card||{};
    const tr=el("tr");
    const typeMap={speed:"速",stamina:"耐",power:"力",guts:"根",wisdom:"智",intelligence:"智",friend:"友",group:"团"};
    tr.append(el("td",`${itemName(card)} #${entry.card_id}`));
    const tag=[card.rarity,typeMap[card.type]||card.type].filter(Boolean).join(" / ");
    tr.append(el("td",tag||"—"));
    const lbTd=el("td");
    const lbSel=document.createElement("select");
    for(const [val,label]of [["","未知"],[0,"0 破"],[1,"1 破"],[2,"2 破"],[3,"3 破"],[4,"4 破（满破）"]]){
      const opt=el("option",label);opt.value=String(val);lbSel.append(opt);
    }
    lbSel.value=entry.limit_breaks===null||entry.limit_breaks===undefined?"":String(entry.limit_breaks);
    lbSel.addEventListener("change",async()=>{
      const nextLb=lbSel.value===""?null:Number(lbSel.value);
      try{await upsertSupportBoxCard(entry.card_id,nextLb,null);}catch(error){status(error.message,true);}
    });
    lbTd.append(lbSel);tr.append(lbTd);
    const effText=entry.effects_status==="level_unknown"?"突破未知（未按满破估算）":formatCardEffects(card,entry.effects_effective,entry.unique_effect_effective);
    tr.append(el("td",effText));
    const actTd=el("td");
    addButton(actTd,"移除",()=>{removeSupportBoxCard(entry.card_id).catch(error=>status(error.message,true));});
    tr.append(actTd);
    body.append(tr);
  }
}
// Keep account changes in click order. Epoch protects A -> B -> A, including
// delayed loads, writes and file reads that outlive their original owner.
let accountEpoch=0, changingAccount=false, accountQueue=Promise.resolve();
function boxOwner(){
  return state.accountsState?.active_account||state.supportBox?.active_account||state.umaBox?.active_account||"default";
}
function boxBinding(){
  if(changingAccount)throw new Error("正在切换账号，请稍后重试。");
  return {owner:boxOwner(),epoch:accountEpoch};
}
function currentBinding(binding){
  return binding.epoch===accountEpoch && binding.owner===boxOwner();
}
async function boxRequest(payload,binding=boxBinding()){
  if(!currentBinding(binding))return null;
  const result=await api({...payload,account_id:binding.owner,expected_active_account_id:binding.owner});
  if(!currentBinding(binding))return null;
  if((result.active_account&&result.active_account!==binding.owner)||(result.account_id&&result.account_id!==binding.owner))
    throw new Error("账号已切换，请刷新账号资料。");
  return result;
}
async function loadSupportBox(binding=boxBinding()){
  const result=await boxRequest({action:"support.box.get"},binding);
  if(result)applySupportBoxResult(result);
}
async function upsertSupportBoxCard(cardId,limitBreaks=null,level=null){
  const result=await boxRequest({action:"support.box.upsert",card_id:cardId,limit_breaks:limitBreaks,level});
  if(!result)return;
  applySupportBoxResult(result);
  status(`已保存支援卡 #${cardId} 到当前卡盒。`);
}
async function removeSupportBoxCard(cardId){
  const result=await boxRequest({action:"support.box.remove",card_id:cardId});
  if(!result)return;
  applySupportBoxResult(result);
  status(`已从当前卡盒移除 #${cardId}。`);
}
async function refreshBoxes(epoch,result){
  if(epoch!==accountEpoch)return;
  applyAccountState(result);
  const binding={epoch,owner:boxOwner()};
  await Promise.allSettled([loadSupportBox(binding),loadUmaBox(binding)]);
  if(!currentBinding(binding))return;
  renderSupportBox();
  renderUmaBox();
}
async function reloadAccountAssets(){
  if(changingAccount)return accountQueue;
  const epoch=++accountEpoch;
  await refreshBoxes(epoch,await api({action:"accounts.list"}));
}
window.__maaumaReloadAccountAssets=reloadAccountAssets;
async function changeBoxAccount(payload){
  const epoch=++accountEpoch;
  changingAccount=true;
  const task=accountQueue.then(async()=>{
    try {
      await refreshBoxes(epoch,await api(payload));
      return epoch===accountEpoch;
    }catch(error){
      if(epoch!==accountEpoch)return false;
      // A previous queued switch may already have completed.
      await refreshBoxes(epoch,await api({action:"accounts.list"}));
      throw error;
    }finally{
      if(epoch===accountEpoch)changingAccount=false;
    }
  });
  accountQueue=task.catch(()=>{});
  return task;
}
async function switchSupportBoxAccount(accountId){
  if(!await changeBoxAccount({action:"accounts.switch",account_id:accountId}))return;
  status(`已切换到账号「${state.accountsState?.account_label||accountId}」。`);
}
async function createSupportBoxAccount(label){
  if(!await changeBoxAccount({action:"accounts.create",label,activate:true}))return;
  status(`已创建并切换到账号「${state.accountsState?.account_label||label}」。`);
}
async function deleteCurrentSupportBoxAccount(){
  const aid=boxBinding().owner;
  if(!await changeBoxAccount({action:"accounts.delete",account_id:aid}))return;
  status(`已删除账号，当前已切换回「${state.accountsState?.account_label||"默认账号"}」。`);
}
async function exportSupportBox(){
  const binding=boxBinding(), aid=binding.owner;
  const result=await boxRequest({action:"support.box.export"},binding);
  if(!result)return;
  const payload=result.export||{};
  const blob=new Blob([JSON.stringify(payload,null,2)+"\n"],{type:"application/json;charset=utf-8"});
  const url=URL.createObjectURL(blob);
  const a=document.createElement("a");
  a.href=url;a.download=`support_box_${aid}.json`;
  document.body.append(a);a.click();a.remove();
  URL.revokeObjectURL(url);
  status(`已导出账号「${payload.label||aid}」的支援卡库（${(payload.cards||[]).length} 张）。`);
}
async function importSupportBoxFile(file){
  const binding=boxBinding();
  const data=JSON.parse(await file.text());
  if(!currentBinding(binding))throw new Error("账号已切换，未导入支援卡。请确认账号后重新选择文件。");
  const result=await boxRequest({action:"support.box.import",data},binding);
  if(!result)return;
  applySupportBoxResult(result);
  status(`已导入 ${result.imported_count??0} 张支援卡（跳过未知 ${result.skipped_unknown??0} 张）。`);
}
async function searchSupportBox(){
  const result=await api({action:"support.search",query:$("box-search-query").value,limit:12});
  const target=$("box-search-results");
  target.replaceChildren();
  for(const item of listItems(result)){
    const cid=supportCardId(item);
    addButton(target,`${itemName(item)}${item.rarity?` [${item.rarity}]`:""}`,()=>{
      if(!cid)return;
      upsertSupportBoxCard(cid,null,null).catch(error=>status(error.message,true));
    },"chip");
  }
}
function umaEntryId(entry){
  return String(entry?.costume_id??entry?.uma_id??entry?.id??entry?.db_id??"");
}
function umaDisplayName(entry){
  if(!entry||typeof entry!=="object")return "未命名马娘";
  if(entry.full_name)return String(entry.full_name);
  const localeKey={cn:"zh_cn",tw:"zh_tw",jp:"ja"}[state.server]||"zh_cn";
  const title=entry.title||entry.costume_title||entry.costume_names?.[localeKey]||entry.costume_names?.zh_cn||entry.costume_names?.ja||"";
  const charName=entry.character_name||entry.names?.[localeKey]||entry.names?.zh_cn||entry.names?.ja||"";
  if(title&&charName)return `[${title}] ${charName}`;
  if(entry.display_name)return String(entry.display_name);
  if(entry.name)return String(entry.name);
  const uid=umaEntryId(entry);
  return uid?`马娘 #${uid}`:"未命名马娘";
}
function umaSourceLabel(source){
  const raw=String(source||"").toLowerCase();
  if(["scan","scanner","adb","ocr","emulator","扫描"].includes(raw))return {text:"扫描",cls:"scan"};
  return {text:"手动",cls:"manual"};
}
function applyUmaBoxResult(result){
  if(!result||typeof result!=="object")return;
  const rawList=Array.isArray(result.items)?result.items:(Array.isArray(result.umas)?result.umas:Object.values(result.umas||{}));
  const prevAcc=state.accountsState||{};
  const activeId=result.active_account||result.account_id||prevAcc.active_account||"default";
  const activeLabel=result.account_label||prevAcc.account_label||"默认账号";
  state.umaBox={
    umas:result.umas||{},
    items:rawList,
    count:result.count??rawList.length,
    active_account:activeId,
    account_id:result.account_id||activeId,
    account_label:activeLabel,
    accounts:normalizeAccountsList(result.accounts).length?normalizeAccountsList(result.accounts):(state.umaBox?.accounts||prevAcc.accounts||[]),
  };
  renderUmaBox();
}
function renderUmaBox(){
  const badge=$("umas-account-badge"),countBadge=$("umas-count-badge"),body=$("umas-rows");
  if(badge)badge.textContent=state.umaBox?.account_label||state.accountsState?.account_label||"默认账号";
  const rawItems=state.umaBox?.items||[];
  if(countBadge)countBadge.textContent=`${state.umaBox?.count??rawItems.length} 位`;
  if(!body)return;
  const query=normalizedText($("umas-filter-query")?.value||"");
  const filterStars=$("umas-filter-stars")?.value||"";
  const filterAw=$("umas-filter-awakening")?.value||"";
  const items=rawItems.filter(entry=>{
    const name=umaDisplayName(entry);
    const uid=umaEntryId(entry);
    if(query&&!normalizedText(`${name} ${uid} ${entry.character_id||""}`).includes(query))return false;
    const stars=Number(entry.stars??entry.rarity??0);
    if(filterStars&&stars!==Number(filterStars))return false;
    const aw=Number(entry.awakening??entry.awakening_level??entry.talent_level??0);
    if(filterAw&&aw!==Number(filterAw))return false;
    return true;
  });
  body.replaceChildren();
  if(!items.length){
    const msg=rawItems.length?"当前筛选条件下没有马娘。":"马娘库暂无记录；可在上方搜索添加或导入 JSON。";
    const tr=el("tr"),td=el("td",msg,"muted");
    td.colSpan=5;tr.append(td);body.append(tr);return;
  }
  for(const entry of items){
    const uid=umaEntryId(entry);
    const name=umaDisplayName(entry);
    const stars=Number(entry.stars??entry.rarity??3);
    const awakening=Number(entry.awakening??entry.awakening_level??entry.talent_level??1);
    const tr=el("tr");
    tr.append(el("td",uid&&!name.includes(`#${uid}`)?`${name} #${uid}`:name));
    const starTd=el("td"),starSel=document.createElement("select");
    for(let s=1;s<=5;s++){const opt=el("option",`${s}★`);opt.value=String(s);starSel.append(opt);}
    starSel.value=String(stars>=1&&stars<=5?stars:3);
    starSel.addEventListener("change",async()=>{
      try{await upsertUmaBoxEntry(uid,Number(starSel.value),awakening);}catch(error){status(error.message,true);}
    });
    starTd.append(starSel);tr.append(starTd);
    const awTd=el("td"),awSel=document.createElement("select");
    for(let a=1;a<=5;a++){const opt=el("option",`觉醒 ${a}`);opt.value=String(a);awSel.append(opt);}
    awSel.value=String(awakening>=1&&awakening<=5?awakening:1);
    awSel.addEventListener("change",async()=>{
      try{await upsertUmaBoxEntry(uid,stars,Number(awSel.value));}catch(error){status(error.message,true);}
    });
    awTd.append(awSel);tr.append(awTd);
    const srcTd=el("td"),srcInfo=umaSourceLabel(entry.source);
    srcTd.append(el("span",srcInfo.text,`badge ${srcInfo.cls}`));tr.append(srcTd);
    const actTd=el("td");
    addButton(actTd,"移除",()=>{removeUmaBoxEntry(uid).catch(error=>status(error.message,true));});
    tr.append(actTd);
    body.append(tr);
  }
}
async function loadUmaBox(binding=boxBinding()){
  try{
    const result=await boxRequest({action:"uma.box.get"},binding);
    if(result)applyUmaBoxResult(result);
  }catch(_err){
    renderUmaBox();
  }
}
async function upsertUmaBoxEntry(umaId,stars=3,awakening=1,extra={}){
  const req={action:"uma.box.upsert",costume_id:umaId,uma_id:umaId,id:umaId,stars:Number(stars),awakening:Number(awakening)};
  if(extra.character_id)req.character_id=extra.character_id;
  if(extra.source)req.source=extra.source;
  const result=await boxRequest(req);
  if(!result)return;
  applyUmaBoxResult(result);
  status(`已保存马娘 #${umaId} 到当前账号马娘库。`);
}
async function removeUmaBoxEntry(umaId){
  const result=await boxRequest({action:"uma.box.remove",costume_id:umaId,uma_id:umaId,id:umaId});
  if(!result)return;
  applyUmaBoxResult(result);
  status(`已从当前账号马娘库移除 #${umaId}。`);
}
async function searchUmaCatalog(){
  const result=await api({action:"entity.search",kind:"costume",query:$("umas-search-query").value,limit:20});
  const target=$("umas-search-results");
  target.replaceChildren();
  for(const item of listItems(result)){
    const uid=umaEntryId(item);
    const label=umaDisplayName(item);
    const btn=addButton(target,`${label}${uid?` #${uid}`:""}`,()=>{
      state.umaSelected=item;
      target.querySelectorAll(".chip").forEach(c=>c.classList.remove("selected"));
      btn.classList.add("selected");
      if($("umas-selected-name"))$("umas-selected-name").value=label;
      if($("umas-add-btn"))$("umas-add-btn").disabled=false;
    },"chip");
  }
  if(!listItems(result).length)target.append(el("span","未找到匹配的马娘衣装。","hint"));
}
async function addOrUpdateSelectedUma(){
  const item=state.umaSelected;
  const uid=umaEntryId(item);
  if(!uid)throw new Error("请先从上方搜索结果点选一位马娘。");
  const stars=Number($("umas-add-stars")?.value||3);
  const awakening=Number($("umas-add-awakening")?.value||1);
  await upsertUmaBoxEntry(uid,stars,awakening,{source:"manual",character_id:item.character_id});
}
async function exportUmaBox(){
  const binding=boxBinding(), aid=binding.owner;
  const result=await boxRequest({action:"uma.box.export"},binding);
  if(!result)return;
  const payload=result.export||result.data||result;
  const blob=new Blob([JSON.stringify(payload,null,2)+"\n"],{type:"application/json;charset=utf-8"});
  const url=URL.createObjectURL(blob);
  const a=document.createElement("a");
  a.href=url;a.download=`uma_box_${aid}.json`;
  document.body.append(a);a.click();a.remove();
  URL.revokeObjectURL(url);
  const count=Array.isArray(payload.umas)?payload.umas.length:(Array.isArray(payload.items)?payload.items.length:Object.keys(payload.umas||{}).length);
  status(`已导出账号「${payload.label||aid}」的马娘库（${count} 位）。`);
}
async function importUmaBoxFile(file){
  const binding=boxBinding();
  const data=JSON.parse(await file.text());
  if(!currentBinding(binding))throw new Error("账号已切换，未导入马娘。请确认账号后重新选择文件。");
  const result=await boxRequest({action:"uma.box.import",data},binding);
  if(!result)return;
  applyUmaBoxResult(result);
  status(`已导入 ${result.imported??result.imported_count??"—"} 位马娘（跳过 ${result.skipped??result.skipped_unknown??"—"} 条）。`);
}
async function recommendSupportDeck(){
  const target=$("recommend-result");
  const skills=state.sp.map(row=>row.db_id||row.target_skill_id||row.id).filter(Boolean);
  if(!skills.length){target.replaceChildren(el("div","请先在上方「技能费用清单」加入至少 1 个目标技能。","notice warning"));return;}
  const purpose=$("recommend-purpose").value||"parent";
  const preferRaceBonus=$("recommend-prefer-race-bonus")?.checked===true;
  const ownedOnly=$("recommend-owned-only")?.checked===true;
  const allowOneBorrow=$("recommend-allow-borrow")?.checked===true;
  const useSavedBox=(state.supportBox?.count||0)>0||ownedOnly;
  const excludeCharIds=Number(state.nodes?.target?.character_id)>0?[String(state.nodes.target.character_id)]:[];
  const result=await boxRequest({action:"support.recommend",skills,deck_purpose:purpose,prefer_race_bonus:preferRaceBonus,use_saved_box:useSavedBox,owned_only:ownedOnly,allow_one_borrow:allowOneBorrow,max_cards:6,exclude_character_ids:excludeCharIds});
  if(!result)return;
  state.recommendedDeck=result.recommended_cards||[];
  $("recommend-apply-deck").disabled=state.recommendedDeck.length===0;
  target.replaceChildren();
  const ratio=typeof result.coverage_ratio==="number"?`${Math.round(result.coverage_ratio*100)}%`:"—";
  target.append(el("h3",`推荐 ${state.recommendedDeck.length} 张卡 · 目标技能覆盖 ${result.covered_skills?.length??0}/${result.target_skills?.length??0}（${ratio}）`));
  const summary=result.deck_effects_summary;
  if(summary){
    const parts=[];
    if(typeof summary.effective_race_bonus_sum==="number")parts.push(`按当前突破赛后加成合计 +${summary.effective_race_bonus_sum}%`);
    if(typeof summary.base_race_bonus_max_sum==="number")parts.push(`满破参考合计 +${summary.base_race_bonus_max_sum}%`);
    if(result.ownership_known)parts.push(`自有 ${summary.owned_count??0} / 借用 ${summary.borrow_count??0}`);
    if(parts.length)target.append(el("p",parts.join(" · "),"hint"));
  }
  if(state.recommendedDeck.length){
    const table=el("table"),head=el("tr");
    head.append(el("th","推荐支援卡"),el("th","类型 / 稀有度"),el("th","关键面板（有效参考）"),el("th","新增覆盖目标技能"),el("th","持有状态"));
    table.append(head);
    for(const row of state.recommendedDeck){
      const card=row.card||{};
      const tr=el("tr");
      const lbTag=row.recorded_limit_breaks!==null&&row.recorded_limit_breaks!==undefined?` (${row.recorded_limit_breaks}破)`:row.ownership==="borrow_candidate"?" (借满破)":"";
      tr.append(el("td",`${itemName(card)}${lbTag}`));
      const typeMap={speed:"速",stamina:"耐",power:"力",guts:"根",wisdom:"智",intelligence:"智",friend:"友",group:"团"};
      tr.append(el("td",`${card.rarity||""} ${typeMap[card.type]||card.type||""}`.trim()));
      const effCell=row.effects_source==="owned_lb_unknown"?"突破未知（未按满破估算）":formatCardEffects(card,row.effects_effective!==undefined?row.effects_effective:null,row.unique_effect_effective||null);
      tr.append(el("td",effCell));
      const cov=(row.marginal_covered||[]).map(s=>{
        const tags=(s.source_kinds||[]).map(k=>k==="training_hint_pool"?"启发":"事件").join("/");
        return `${s.name}${tags?`(${tags})`:""}`;
      }).join("、");
      tr.append(el("td",cov||"—"));
      const ownLabel={owned:"持有",not_owned:"未持有",borrow_candidate:"可借满破",unknown:"持有未知"}[row.ownership]||row.ownership||"持有未知";
      tr.append(el("td",ownLabel));
      table.append(tr);
    }
    target.append(table);
  }
  if(result.uncovered_skills?.length){
    target.append(el("div","未覆盖技能（可留作本体/种马白因子补齐）："+result.uncovered_skills.map(s=>s.name).join("、"),"notice warning"));
  }
  warnings(target,result);sourceBlock(target,result);
}
function applyRecommendedDeck(){
  if(!state.recommendedDeck.length)return;
  state.deck=state.recommendedDeck.slice(0,6).map((row,idx)=>({...row.card,slot:idx}));
  renderDeck();
  status(`已将推荐的 ${state.deck.length} 张卡填入下方已选卡组；可点击「查看已选卡组来源」或保存草稿。`);
}
async function deckSources(){const ids=[...new Set(state.deck.map(supportCardId).filter(Boolean))],target=$("support-result");if(!ids.length){target.replaceChildren(el("div","这份卡组还没有具体支援卡编号。已保留卡片类型、未知等级和突破；确认具体卡片后即可查技能来源。","notice"));return;}renderSupportSources(await api({action:"support.skill_sources",card_ids:ids,support_ids:ids}));if(state.deck.some(card=>!supportCardId(card)))target.prepend(el("div","仅查询有具体编号的卡片；其余卡位仍是类型声明，技能与事件池待确认。","notice warning"));}
function renderSupportSources(result){const target=$("support-result");target.replaceChildren(el("h3",`找到 ${result.total??result.items?.length??0} 种技能机会`));if(result.message)target.append(el("p",result.message,"hint"));if(result.unconfirmed_card_ids?.length)target.append(el("div","部分所选卡片暂只有名称资料，未把缺少的技能来源当作零。","notice warning"));const table=el("table");const head=el("tr");head.append(el("th","技能"),el("th","来源卡与机会"),el("th","加入费用清单"));table.append(head);for(const item of result.items||[]){const row=el("tr");row.append(el("td",itemName(item)));const sources=(item.sources||[]).map(source=>`${itemName(source.card||{id:source.card_id})} · ${{training_hint_pool:"训练启发",event:"事件",support_event:"事件"}[source.source_kind]||"技能机会"}`);row.append(el("td",sources.join("；")));const control=el("td");addButton(control,"加入",()=>addSp(item));row.append(control);table.append(row);}target.append(table);sourceBlock(target,result);}

const COURSE_PRESET_CATS=[
  ["sprint","短距离"],["mile","英里"],["medium","中距离"],["long","长距离"],["dirt","泥地"]
];
const COURSE_PRESETS=[
  // 短距离
  {cat:"sprint",label:"短途马锦标 · 中山草1200",venue:"中山",surface:"turf",distance:1200,season:"autumn"},
  {cat:"sprint",label:"高松宫纪念 · 中京草1200",venue:"中京",surface:"turf",distance:1200,season:"spring"},
  {cat:"sprint",label:"千直 · 新潟草1000",venue:"新潟",surface:"turf",distance:1000,season:"summer"},
  {cat:"sprint",label:"函馆草1200",venue:"函馆",surface:"turf",distance:1200,season:"summer"},
  {cat:"sprint",label:"札幌草1200",venue:"札幌",surface:"turf",distance:1200,season:"summer"},
  {cat:"sprint",label:"小仓草1200",venue:"小仓",surface:"turf",distance:1200,season:"summer"},
  {cat:"sprint",label:"京都草1200",venue:"京都",surface:"turf",distance:1200},
  {cat:"sprint",label:"阪神草1200",venue:"阪神",surface:"turf",distance:1200},
  {cat:"sprint",label:"东京草1400",venue:"东京",surface:"turf",distance:1400},
  {cat:"sprint",label:"京都草1400",venue:"京都",surface:"turf",distance:1400},
  {cat:"sprint",label:"阪神草1400",venue:"阪神",surface:"turf",distance:1400},
  // 英里
  {cat:"mile",label:"安田/维多利亚 · 东京草1600",venue:"东京",surface:"turf",distance:1600,season:"spring"},
  {cat:"mile",label:"樱花赏/阪神JF · 阪神草1600",venue:"阪神",surface:"turf",distance:1600,season:"spring"},
  {cat:"mile",label:"英里冠军赛 · 京都草1600",venue:"京都",surface:"turf",distance:1600,season:"autumn"},
  {cat:"mile",label:"中山草1600",venue:"中山",surface:"turf",distance:1600},
  {cat:"mile",label:"中京草1600",venue:"中京",surface:"turf",distance:1600},
  {cat:"mile",label:"新潟草1600",venue:"新潟",surface:"turf",distance:1600},
  {cat:"mile",label:"东京草1800",venue:"东京",surface:"turf",distance:1800},
  {cat:"mile",label:"中山草1800",venue:"中山",surface:"turf",distance:1800},
  // 中距离
  {cat:"medium",label:"日本德比/橡树 · 东京草2400",venue:"东京",surface:"turf",distance:2400,season:"spring"},
  {cat:"medium",label:"秋天皇赏 · 东京草2000",venue:"东京",surface:"turf",distance:2000,season:"autumn"},
  {cat:"medium",label:"皋月赏 · 中山草2000",venue:"中山",surface:"turf",distance:2000,season:"spring"},
  {cat:"medium",label:"宝冢纪念 · 阪神草2200",venue:"阪神",surface:"turf",distance:2200,season:"summer"},
  {cat:"medium",label:"大阪杯 · 阪神草2000",venue:"阪神",surface:"turf",distance:2000,season:"spring"},
  {cat:"medium",label:"秋华赏 · 京都草2000",venue:"京都",surface:"turf",distance:2000,season:"autumn"},
  {cat:"medium",label:"女王杯 · 京都草2200",venue:"京都",surface:"turf",distance:2200,season:"autumn"},
  {cat:"medium",label:"京都草2400",venue:"京都",surface:"turf",distance:2400},
  {cat:"medium",label:"凯旋门赏 · 隆尚草2400",venue:"隆尚",surface:"turf",distance:2400,season:"autumn"},
  {cat:"medium",label:"札幌草2000",venue:"札幌",surface:"turf",distance:2000,season:"summer"},
  // 长距离
  {cat:"long",label:"有马纪念 · 中山草2500",venue:"中山",surface:"turf",distance:2500,season:"winter"},
  {cat:"long",label:"菊花赏 · 京都草3000",venue:"京都",surface:"turf",distance:3000,season:"autumn"},
  {cat:"long",label:"春天皇赏 · 京都草3200",venue:"京都",surface:"turf",distance:3200,season:"spring"},
  {cat:"long",label:"阪神大赏典 · 阪神草3000",venue:"阪神",surface:"turf",distance:3000,season:"spring"},
  {cat:"long",label:"长途马锦标 · 中山草3600",venue:"中山",surface:"turf",distance:3600,season:"winter"},
  {cat:"long",label:"钻石锦标 · 东京草3400",venue:"东京",surface:"turf",distance:3400,season:"winter"},
  {cat:"long",label:"目黑纪念 · 东京草2500",venue:"东京",surface:"turf",distance:2500,season:"spring"},
  // 泥地
  {cat:"dirt",label:"二月锦标 · 东京泥1600",venue:"东京",surface:"dirt",distance:1600,season:"winter"},
  {cat:"dirt",label:"东京大赏典 · 大井泥2000",venue:"大井",surface:"dirt",distance:2000,season:"winter"},
  {cat:"dirt",label:"大井泥1200",venue:"大井",surface:"dirt",distance:1200},
  {cat:"dirt",label:"冠军杯 · 中京泥1800",venue:"中京",surface:"dirt",distance:1800,season:"winter"},
  {cat:"dirt",label:"川崎纪念 · 川崎泥2100",venue:"川崎",surface:"dirt",distance:2100,season:"winter"},
  {cat:"dirt",label:"柏纪念 · 船桥泥1600",venue:"船桥",surface:"dirt",distance:1600,season:"spring"},
  {cat:"dirt",label:"盛冈泥1600",venue:"盛冈",surface:"dirt",distance:1600,season:"autumn"},
  {cat:"dirt",label:"盛冈泥2000",venue:"盛冈",surface:"dirt",distance:2000},
  {cat:"dirt",label:"中山泥1800",venue:"中山",surface:"dirt",distance:1800},
  {cat:"dirt",label:"阪神泥1800",venue:"阪神",surface:"dirt",distance:1800}
];
function displayVenue(venue){return venue==="10202"?"圣安妮塔":(venue||"赛道");}
function courseDistanceCategory(d){const n=Number(d);if(n<=1400)return "sprint";if(n<=1800)return "mile";if(n<=2400)return "medium";return "long";}
function courseOptionLabel(row,dupCount){
  const venue=displayVenue(row.venue),surf=row.surface_label||(row.surface==="turf"?"草地":"泥地"),dir=row.direction_label||"";
  const base=`${venue} ${surf}${row.distance||""}米${dir?" "+dir:""}`;
  return dupCount>1?`${base} (#${row.course_id||row.id})`:base;
}
function renderCoursePresets(){
  const tabs=$("course-preset-tabs"),host=$("course-presets");if(!host)return;
  if(tabs){
    tabs.replaceChildren();
    for(const [key,label] of COURSE_PRESET_CATS){
      const btn=addButton(tabs,label,()=>{state.coursePresetCat=key;renderCoursePresets();},"chip"+(state.coursePresetCat===key?" active":""));
      if(state.coursePresetCat===key){btn.style.background="var(--bluebg)";btn.style.color="var(--blue)";btn.style.fontWeight="600";}
    }
  }
  host.replaceChildren();
  for(const preset of COURSE_PRESETS){
    if(preset.cat!==state.coursePresetCat)continue;
    const match=state.courseRows.find(row=>[row.venue,row.venue_ja,row.venue_en].some(n=>normalizedText(n)===normalizedText(preset.venue))&&row.surface===preset.surface&&Number(row.distance)===preset.distance);
    if(!match)continue;
    const cid=String(match.course_id||match.id);
    addButton(host,preset.label,()=>{
      if($("course-filter-surface"))$("course-filter-surface").value="";
      if($("course-filter-distance"))$("course-filter-distance").value="";
      if($("course-filter-venue"))$("course-filter-venue").value="";
      applyCourseFilters(cid);
      if(preset.season&&$("sim-season"))$("sim-season").value=preset.season;
      status(`已切换赛道：${preset.label}`);
    },"chip");
  }
}
function populateCourseVenueFilter(){
  const select=$("course-filter-venue");if(!select)return;
  const prev=select.value;
  const counts=new Map();
  for(const row of state.courseRows){const v=String(row.venue||"");if(v)counts.set(v,(counts.get(v)||0)+1);}
  select.replaceChildren(el("option","全部赛场"));select.options[0].value="";
  for(const [venue,cnt] of [...counts.entries()].sort((a,b)=>displayVenue(a[0]).localeCompare(displayVenue(b[0]),"zh-Hans-CN"))){
    const opt=el("option",`${displayVenue(venue)} (${cnt})`);opt.value=venue;select.append(opt);
  }
  select.value=counts.has(prev)?prev:"";
}
function applyCourseFilters(preferId){
  const select=$("course-id");if(!select)return;
  const before=preferId||select.value;
  const surf=$("course-filter-surface")?.value||"";
  const dist=$("course-filter-distance")?.value||"";
  const venue=$("course-filter-venue")?.value||"";
  const filtered=state.courseRows.filter(row=>(!surf||row.surface===surf)&&(!dist||courseDistanceCategory(row.distance)===dist)&&(!venue||String(row.venue||"")===venue));
  const keyCounts=new Map();
  for(const row of filtered){const k=`${row.venue}|${row.surface}|${row.distance}|${row.direction}`;keyCounts.set(k,(keyCounts.get(k)||0)+1);}
  select.replaceChildren();
  for(const row of filtered){
    const k=`${row.venue}|${row.surface}|${row.distance}|${row.direction}`;
    const option=el("option",courseOptionLabel(row,keyCounts.get(k)||1));
    option.value=row.course_id||row.id;select.append(option);
  }
  if([...select.options].some(row=>row.value===before))select.value=before;
  else if([...select.options].some(row=>row.value==="10810"))select.value="10810";
  const hint=$("course-filter-count");
  if(hint)hint.textContent=`共 ${state.courseRows.length} 条官方赛道，当前筛选 ${filtered.length} 条`;
}
async function courses(){const result=await api({action:"simulation.courses",query:$("course-query").value,ruleset:$("ruleset").value,limit:500});state.courseRows=result.items||result.courses||[];populateCourseVenueFilter();applyCourseFilters();renderCoursePresets();state.sources.simulation=result.metadata||result;}
async function chooseSimulationSkill(item){const result=await api({action:"simulation.skills",query:itemName(item),ids:[itemId(item)],ruleset:$("ruleset").value,limit:20});renderSimulationSkills(result);}
function renderSimulationSkills(result){const select=$("compare-skill");select.replaceChildren();for(const row of result.items||result.skills||[]){const option=el("option",`${row.name||row.name_ja||row.name_en||row.db_id} ${row.variant?"· "+kindName(row.variant):""}`);option.value=row.db_id||row.id;select.append(option);}}
async function searchSimulationSkills(){const query=$("simulation-skill-query").value;let result=await api({action:"simulation.skills",query,ruleset:$("ruleset").value,limit:30});if(!(result.items||result.skills||[]).length){const found=await api({action:"skill.search",query,limit:12});const items=listItems(found);if(items.length){const name=items[0].names?.ja;result=await api({action:"simulation.skills",query:name||undefined,ids:name?undefined:items.map(itemId),ruleset:$("ruleset").value,limit:30});}}renderSimulationSkills(result);if(!(result.items||result.skills||[]).length)status("资料中可能有这条技能，当前模拟快照暂未覆盖；可先在资料查询中查看。",false);}
async function simulation(){
  const stats={};
  for(const key of ["speed","stamina","power","guts","wisdom"])stats[key]=Number($("stat-"+key).value);
  const result=await api({action:"simulation.run",...(state.integration?.simulationConditions||{}),course_id:$("course-id").value,stats,strategy:$("strategy").value,
    season:$("sim-season")?.value||"autumn",weather:$("sim-weather")?.value||"sunny",ground:$("sim-ground")?.value||"good",
    ruleset:$("ruleset").value,compare_skill_id:$("compare-skill").value||undefined,
    skills:$("use-sp-skills").checked?state.sp.map(row=>row.id):[],samples:Number($("samples").value),seed:Number($("seed").value)});
  const target=$("simulation-result");target.replaceChildren(el("h2","模拟参考结果"));
  const delta=result.skill_delta?.bashin;
  if(delta){
    const strip=el("div",null,"score-strip");
    for(const [key,label]of [["mean","平均马身收益"],["median","中位马身收益"],["min","样本最小"],["max","样本最大"]]){
      if(delta[key]===undefined)continue;
      const tile=el("div",null,"score-tile");tile.append(el("small",label),el("strong",number(delta[key],3)));strip.append(tile);
    }
    target.append(strip);
  }
  if(result.baseline&&result.comparison){
    const table=el("table"),head=el("tr");
    head.append(el("th","参考指标"),el("th","未加入比较技能"),el("th","加入比较技能"));table.append(head);
    for(const [key,label,percent]of [["finish_time_seconds","完成时间均值（秒）",false],["remaining_hp","终点剩余HP均值",false],["full_spurt_rate","全力冲刺样本比例",true],["hp_positive_finish_rate","终点HP为正的样本比例",true]]){
      const a=result.baseline[key],b=result.comparison[key];
      const show=value=>percent?number(Number(value)*100)+"%":number(value?.mean);
      const row=el("tr");row.append(el("td",label),el("td",show(a)),el("td",show(b)));table.append(row);
    }
    target.append(table,el("p","HP是引擎内部耐力池单位；以上样本比例不等于真实比赛胜率。","hint"));
  }
  const examples=result.skill_delta?.activation_examples||[];
  if(result.skill_delta?.activated_samples!==undefined)target.append(el("p",`比较技能在 ${result.inputs.samples} 个样本中发动了 ${result.skill_delta.activated_samples} 次。`,"hint"));
  if(examples.length){
    const event=examples[0];target.append(el("h3","一个实际触发样本"));
    for(const effect of event.current_speed||[])target.append(el("p",`跑过 ${number(event.position_m,1)} 米时，当前速度增加 ${number(effect.modifier,3)} m/s，实际持续 ${number(effect.duration_seconds,2)} 秒。`));
    for(const effect of event.acceleration||[])target.append(el("p",`加速度变化 ${number(effect.modifier,3)}，实际持续 ${number(effect.duration_seconds,2)} 秒。`));
    if(result.inputs?.unique_level_modeled===false)target.append(el("p","当前固有效果采用快照基础值，固有等级提升未单独重算。","hint"));
  }
  warnings(target,result);sourceBlock(target,result);
}
function renderSimBatchChips(){
  const host=$("sim-batch-chips");if(!host)return;
  host.replaceChildren();
  for(const item of state.simBatchSkills){
    addButton(host,`${item.name} ×`,()=>{state.simBatchSkills=state.simBatchSkills.filter(x=>x!==item);renderSimBatchChips();},"chip");
  }
}
function addBatchSkill(){
  const select=$("compare-skill");
  const id=select?.value;if(!id)return;
  const name=select.options[select.selectedIndex]?.textContent||id;
  if(!state.simBatchSkills.some(x=>x.skill_id===id)){
    if(state.simBatchSkills.length>=12){status("批量对比最多支持 12 个候选技能。",true);return;}
    state.simBatchSkills.push({skill_id:id,name});
    renderSimBatchChips();
  }
}
function importSpToBatch(){
  if(!state.sp.length){status("上方 SP 清单为空。",false);return;}
  for(const row of state.sp){
    const id=row.db_id||row.target_skill_id||row.id;
    if(!id||state.simBatchSkills.some(x=>x.skill_id===id))continue;
    if(state.simBatchSkills.length>=12)break;
    state.simBatchSkills.push({skill_id:String(id),name:row.name,hint_level:row.hint_level||0,learned:Boolean(row.learned)});
  }
  renderSimBatchChips();
}
function renderSimulationBatchResult(){
  const card=$("simulation-batch-result"),res=state.simBatchResult;
  if(!card||!res){if(card)card.hidden=true;return;}
  card.hidden=false;
  card.replaceChildren(el("h2",`批量技能边际收益排行榜（成功 ${res.succeeded_count??0} / 失败 ${res.failed_count??0}）`));
  const mode=$("sim-batch-sort")?.value||"mean";
  const rows=[...(res.results||[])].sort((a,b)=>{
    if(a.status!=="ok"&&b.status==="ok")return 1;
    if(a.status==="ok"&&b.status!=="ok")return -1;
    if(mode==="efficiency"){
      const ea=typeof a.bashin_per_100_sp==="number"?a.bashin_per_100_sp:-9999;
      const eb=typeof b.bashin_per_100_sp==="number"?b.bashin_per_100_sp:-9999;
      return eb-ea;
    }
    return (b.bashin_mean??-9999)-(a.bashin_mean??-9999);
  });
  const table=el("table"),head=el("tr");
  head.append(el("th","#"),el("th","技能"),el("th","平均马身"),el("th","中位 / 区间"),el("th","发动次数"),el("th","参考 SP"),el("th","每 100 SP 马身"));
  table.append(head);
  rows.forEach((row,idx)=>{
    const tr=el("tr");
    tr.append(el("td",idx+1),el("td",row.name||row.skill_id));
    if(row.status!=="ok"){
      const err=el("td",row.error||"未完成");err.colSpan=5;tr.append(err);
    }else{
      tr.append(el("td",number(row.bashin_mean,3)));
      const span=row.bashin_min!==undefined&&row.bashin_max!==undefined?`${number(row.bashin_median,3)} (${number(row.bashin_min,2)}~${number(row.bashin_max,2)})`:number(row.bashin_median,3);
      tr.append(el("td",span));
      tr.append(el("td",row.activated_samples??"—"));
      const spText=typeof row.sp_cost_low==="number"?(row.sp_cost_low===row.sp_cost_high?`${row.sp_cost_low}`:`${row.sp_cost_low}~${row.sp_cost_high}`):"—";
      tr.append(el("td",spText));
      tr.append(el("td",typeof row.bashin_per_100_sp==="number"?number(row.bashin_per_100_sp,3):"—"));
    }
    table.append(tr);
  });
  card.append(table);
  warnings(card,res);sourceBlock(card,res);
}
async function runSimulationBatch(){
  if(!state.simBatchSkills.length){status("请先点击「加入批量对比」或「导入 SP 清单技能」。",true);return;}
  const stats={};
  for(const key of ["speed","stamina","power","guts","wisdom"])stats[key]=Number($("stat-"+key).value);
  const payload={action:"simulation.batch",...(state.integration?.simulationConditions||{}),course_id:$("course-id").value,stats,strategy:$("strategy").value,season:$("sim-season")?.value||"autumn",weather:$("sim-weather")?.value||"sunny",ground:$("sim-ground")?.value||"good",ruleset:$("ruleset").value,skills:$("use-sp-skills").checked?state.sp.map(row=>row.id):[],candidate_skills:state.simBatchSkills,cutting_edge:$("cutting-edge")?.checked===true,samples:Number($("samples").value),seed:Number($("seed").value)};
  try{
    state.simBatchResult=await api(payload);
  }catch(err){
    // Fallback to browser worker loop when local Node runtime is absent.
    const results=[];let succeeded=0,failed=0;
    for(const cand of state.simBatchSkills.slice(0,12)){
      try{
        const single=await browserSimulation({...payload,action:"simulation.run",compare_skill_id:cand.skill_id});
        const quote=await api({action:"sp.quote",cutting_edge:payload.cutting_edge,skills:[{skill_id:cand.skill_id,hint_level:cand.hint_level||0,learned:Boolean(cand.learned)}]});
        const item=(quote.items||[])[0]||{},cost=item.cost||{},mean=single.skill_delta?.bashin?.mean;
        const per100=(typeof mean==="number"&&typeof cost.low==="number"&&typeof cost.high==="number"&&cost.low>0&&cost.high>0)?(mean/((cost.low+cost.high)/2))*100:null;
        succeeded++;
        results.push({skill_id:cand.skill_id,name:cand.name||item.name||cand.skill_id,status:"ok",bashin_mean:mean,bashin_median:single.skill_delta?.bashin?.median,bashin_min:single.skill_delta?.bashin?.min,bashin_max:single.skill_delta?.bashin?.max,activated_samples:single.skill_delta?.activated_samples,sp_cost_low:cost.low,sp_cost_high:cost.high,bashin_per_100_sp:per100});
      }catch(e){
        failed++;results.push({skill_id:cand.skill_id,name:cand.name||cand.skill_id,status:"error",error:e.message});
      }
    }
    state.simBatchResult={ok:true,results,succeeded_count:succeeded,failed_count:failed,assumptions:["每项均为「单技能边际收益」，不可直接相加当作组合总收益。"]};
  }
  renderSimulationBatchResult();
}
function staminaVerdictClient(baseline){
  const hpPos=baseline?.hp_positive_finish_rate,spurt=baseline?.full_spurt_rate;
  if(typeof hpPos!=="number"||typeof spurt!=="number")return {status:"unknown",label:"耐力状态未知",reason:"缺少有效模拟样本。"};
  if(hpPos>=0.95&&spurt>=0.90)return {status:"sufficient",label:"耐力充裕",reason:"终点HP为正率 ≥ 95% 且全力冲刺率 ≥ 90%（经验参考阈值）。"};
  if(hpPos>=0.70)return {status:"borderline",label:"耐力临界",reason:"终点HP为正率 ≥ 70%，但未达充裕线，建议适当补耐或增加回复技能（经验参考阈值）。"};
  return {status:"insufficient",label:"明显缺耐",reason:"终点HP为正率 < 70%，高概率失速，建议显著补耐或配置金回/白回（经验参考阈值）。"};
}
function renderSimulationCheckupResult(res){
  const card=$("simulation-checkup-result");if(!card)return;
  card.hidden=false;card.replaceChildren();
  const v=res.stamina_verdict||staminaVerdictClient(res.with_skills);
  const heading=el("div",null,"section-heading");
  heading.append(el("h2",`整套技能合跑耐力体检 · ${v.label}`));
  const badge=el("span",v.label,"badge "+(v.status==="sufficient"?"owned":v.status==="borderline"?"planned":"borrowable"));
  heading.append(badge);
  card.append(heading);
  card.append(el("p",v.reason||"","hint"));

  const applied=res.applied_skills||[],reqCount=res.requested_skill_count??applied.length;
  const spTotal=res.sp_summary?.total;
  const spLabel=spTotal?(spTotal.low===null?` · 参考 SP 小计 ${number(spTotal.known_subtotal?.low)}～${number(spTotal.known_subtotal?.high)}`:` · 参考 SP 合计 ${number(spTotal.low)}～${number(spTotal.high)}`):"";
  card.append(el("p",reqCount>0?`合跑技能：已纳入 ${applied.length} / ${reqCount} 个技能${spLabel}`:"当前无技能清单，按裸属性进行耐力体检","hint"));
  if(res.unavailable_skills?.length)card.append(el("div",`以下技能未在模拟快照中找到，体检结果不完整：${res.unavailable_skills.join("、")}`,"notice warning"));

  const w=res.with_skills||{},e=res.without_skills||{},cmp=res.comparison||{};
  const fmtPp=val=>typeof val==="number"?` (${val>=0?"+":""}${number(val,1)} pp)`:"";
  const strip=el("div",null,"score-strip");
  const tiles=[
    ["全力冲刺率",typeof w.full_spurt_rate==="number"?`${number(w.full_spurt_rate*100,1)}%${reqCount>0?fmtPp(cmp.delta_full_spurt_pp):""}`:"—"],
    ["终点HP为正率",typeof w.hp_positive_finish_rate==="number"?`${number(w.hp_positive_finish_rate*100,1)}%${reqCount>0?fmtPp(cmp.delta_hp_positive_pp):""}`:"—"],
    ["终点剩余HP均值",w.remaining_hp?`${number(w.remaining_hp.mean,1)} (最小 ${number(w.remaining_hp.min,1)})`:"—"],
    ["较白板节省时间",typeof cmp.finish_time_saved_seconds==="number"?`${cmp.finish_time_saved_seconds>=0?"+":""}${number(cmp.finish_time_saved_seconds,3)} 秒`:"—"],
  ];
  for(const [label,val]of tiles){const tile=el("div",null,"score-tile");tile.append(el("small",label),el("strong",val));strip.append(tile);}
  card.append(strip);

  const table=el("table"),head=el("tr");
  head.append(el("th","参考指标"),el("th","裸属性白板"),el("th","装入整套技能"),el("th","差值"));
  table.append(head);
  const rows=[
    ["完赛时间均值（秒）",number(e.finish_time_seconds?.mean,3),number(w.finish_time_seconds?.mean,3),typeof cmp.finish_time_saved_seconds==="number"?`省 ${number(cmp.finish_time_saved_seconds,3)} 秒`:"—"],
    ["终点剩余HP均值",number(e.remaining_hp?.mean,1),number(w.remaining_hp?.mean,1),typeof cmp.delta_remaining_hp_mean==="number"?`${cmp.delta_remaining_hp_mean>=0?"+":""}${number(cmp.delta_remaining_hp_mean,1)}`:"—"],
    ["全力冲刺样本比例",typeof e.full_spurt_rate==="number"?`${number(e.full_spurt_rate*100,1)}%`:"—",typeof w.full_spurt_rate==="number"?`${number(w.full_spurt_rate*100,1)}%`:"—",reqCount>0?fmtPp(cmp.delta_full_spurt_pp).trim():"—"],
    ["终点HP为正样本比例",typeof e.hp_positive_finish_rate==="number"?`${number(e.hp_positive_finish_rate*100,1)}%`:"—",typeof w.hp_positive_finish_rate==="number"?`${number(w.hp_positive_finish_rate*100,1)}%`:"—",reqCount>0?fmtPp(cmp.delta_hp_positive_pp).trim():"—"],
  ];
  for(const r of rows){const tr=el("tr");r.forEach(c=>tr.append(el("td",c)));table.append(tr);}
  card.append(table);
  warnings(card,res);sourceBlock(card,res);
}
async function runSimulationCheckup(){
  const stats={};
  for(const key of ["speed","stamina","power","guts","wisdom"])stats[key]=Number($("stat-"+key).value);
  const skillEntries=state.sp.length
    ?state.sp.map(row=>({skill_id:String(row.db_id||row.target_skill_id||row.id),name:row.name,hint_level:row.hint_level||0,learned:Boolean(row.learned)}))
    :state.simBatchSkills.map(row=>({skill_id:String(row.skill_id),name:row.name,hint_level:row.hint_level||0,learned:Boolean(row.learned)}));
  const payload={action:"simulation.checkup",...(state.integration?.simulationConditions||{}),course_id:$("course-id").value,stats,strategy:$("strategy").value,season:$("sim-season")?.value||"autumn",weather:$("sim-weather")?.value||"sunny",ground:$("sim-ground")?.value||"good",ruleset:$("ruleset").value,skills:skillEntries,cutting_edge:$("cutting-edge")?.checked===true,samples:Number($("samples").value),seed:Number($("seed").value)};
  let res;
  try{
    res=await api(payload);
  }catch(_err){
    const skillIds=skillEntries.map(s=>s.skill_id);
    const withRun=await browserSimulation({...payload,action:"simulation.run",skills:skillIds,compare_skill_id:undefined});
    const emptyRun=skillIds.length?await browserSimulation({...payload,action:"simulation.run",skills:[],compare_skill_id:undefined}):withRun;
    const wb=withRun.baseline||{},eb=emptyRun.baseline||{};
    res={
      ok:true,requested_skill_count:skillIds.length,applied_skills:withRun.inputs?.skills||[],unavailable_skills:withRun.unavailable_skills||[],
      with_skills:wb,without_skills:eb,
      comparison:{
        finish_time_saved_seconds:(eb.finish_time_seconds?.mean??0)-(wb.finish_time_seconds?.mean??0),
        delta_remaining_hp_mean:(wb.remaining_hp?.mean??0)-(eb.remaining_hp?.mean??0),
        delta_full_spurt_pp:((wb.full_spurt_rate??0)-(eb.full_spurt_rate??0))*100,
        delta_hp_positive_pp:((wb.hp_positive_finish_rate??0)-(eb.hp_positive_finish_rate??0))*100,
      },
      stamina_verdict:staminaVerdictClient(wb),
      assumptions:["耐力判定为经验参考阈值，非游戏官方判定；仅报告精确时间差与比例差，不近似换算马身。"],
    };
  }
  renderSimulationCheckupResult(res);
}

function renderInventory(result){const target=$("inventory-result");target.replaceChildren(el("h3",result.name||"已导入成品"));const table=el("table"),head=el("tr");head.append(el("th","成品 / 角色"),el("th","状态"),el("th","红因子资料"),el("th","胜场记录"));table.append(head);for(const item of result.entries||[]){const row=el("tr");row.append(el("td",item.name||item.character_name||characterLabel(item.character_id)));const statusCell=el("td");statusCell.append(el("span",{owned:"已有",borrowable:"可借",planned:"待培养",unknown:"持有情况未知"}[item.status]||item.status,"badge "+item.status));row.append(statusCell);const reds=Object.entries(item.red_factors||{}).map(([key,value])=>`${{dirt:"泥地",turf:"草地",sprint:"短距离",mile:"英里",medium:"中距离",long:"长距离"}[key]||key} ${value===null?"未知":value+"★"}`).join("、");row.append(el("td",reds||"尚未记录"));const wins=item.wins||[];row.append(el("td",wins.length?`${wins.filter(win=>win.status==="confirmed").length} 项已确认，${wins.length} 项已记录`:"尚未记录"));table.append(row);}target.append(table);if(result.library_id)addButton(target,"在系谱中使用这份马库",()=>{$("parent-library").value=result.library_id;state.libraryId=result.library_id;changePage("parents");},"primary");sourceBlock(target,result);}
async function refreshInventory(){const result=await api({action:"inventory.list"});const items=result.items||result.libraries||[];const select=$("parent-library");const previous=select.value||state.libraryId;select.replaceChildren(el("option","角色参考（尚未使用马库）"));select.options[0].value="";for(const row of items){const option=el("option",row.name||row.label||row.library_id);option.value=row.library_id||row.id;select.append(option);}if([...select.options].some(row=>row.value===previous))select.value=previous;else if(state.integration&&previous===state.integration.libraryId){const option=el("option","面板带入的本地马库副本");option.value=previous;select.append(option);select.value=previous;}state.libraryId=select.value;renderList($("library-list"),items,async row=>{try{renderInventory(await api({action:"inventory.list",library_id:row.library_id||row.id}));}catch(error){status(error.message,true);}});}
async function importInventory(payload){const value={...payload,name:$("library-name").value||payload.name};const result=await api({action:"inventory.import",library:value});renderInventory(result);await refreshInventory();const id=result.library_id||result.library?.library_id||result.library?.id;if(id)$("parent-library").value=id;}
async function chat(text){const target=$("chat-messages");target.append(el("div",text,"bubble user"));const reply=el("div","正在查询…","bubble assistant");target.append(reply);try{const result=await api({action:"chat.query",text,context:{server:state.server,nodes:readNodes(),library_id:$("parent-library").value||undefined,stats:Object.fromEntries(["speed","stamina","power","guts","wisdom"].map(key=>[key,Number($("stat-"+key).value)])),ruleset:$("ruleset").value}});reply.textContent=result.text||result.message||"已取得工具结果。";if(result.results||result.tool_results)sourceBlock(reply,result);}catch(error){reply.textContent=error.message;}target.scrollTop=target.scrollHeight;}

const targetKeys=["speed","stamina","power","guts","wisdom"];
const targetLabels={speed:"速度",stamina:"耐力",power:"力量",guts:"毅力",wisdom:"智力"};
function known(value){return value!==null&&value!==undefined&&value!==""&&value!=="unknown";}
function knownCopy(value){if(Array.isArray(value))return value.filter(known).map(knownCopy);if(value&&typeof value==="object")return Object.fromEntries(Object.entries(value).filter(([,v])=>known(v)).map(([k,v])=>[k,knownCopy(v)]));return value;}
function normalizedText(value){return String(value??"").normalize("NFKC").replace(/\s+/g,"").toLowerCase();}
function skillInputRows(value){if(Array.isArray(value))return value;if(value&&typeof value==="object")return value.skills||value.items||value.selected_skill_ids||value.allowlist||[];return [];}
function skillInput(row){if(typeof row==="string"||typeof row==="number")return {query:String(row),original:row};return {query:String(row?.skill_id||row?.db_id||row?.id||row?.name||row?.raw_name||row?.label||""),original:row};}
function renderUnresolvedSkills(){const target=$("integration-skills");target.replaceChildren();const rows=state.integration?.unresolvedSkills||[];if(!rows.length)return;target.append(el("p",`${rows.length} 项带入技能尚未唯一匹配，未猜测编号。可保留名字供面板提示，或从草稿移除。`,"hint"));for(const row of rows)addButton(target,`${row.query||"未命名技能"}（${row.reason}） ×`,()=>{state.integration.unresolvedSkills=rows.filter(item=>item!==row);renderUnresolvedSkills();},"chip");}
async function importSkillTargets(value){const rows=skillInputRows(value),integration=state.integration;integration.unresolvedSkills=[];for(const input of rows){const row=skillInput(input);if(!row.query)continue;try{const found=await api({action:"skill.search",query:row.query,limit:100}),key=normalizedText(row.query);const exact=listItems(found).filter(item=>[itemId(item),item.skill_id,item.name,...Object.values(item.names||{}),...(item.aliases||[])].some(name=>normalizedText(name)===key));const unique=[...new Map(exact.map(item=>[itemId(item),item])).values()];if(unique.length!==1){integration.unresolvedSkills.push({...row,reason:unique.length?"有同名结果":"本地资料未匹配"});continue;}const item=unique[0],original=typeof input==="object"&&input?input:{};const id=itemId(item);if(!state.sp.some(skill=>skill.id===id))state.sp.push({id,name:itemName(item),target_skill_id:item.skill_id||id,db_id:knowledgeDbId(item),hint_level:Number.isInteger(original.hint_level)&&original.hint_level>=0&&original.hint_level<=5?original.hint_level:0,learned:original.learned===true,declaredHint:Number.isInteger(original.hint_level)&&original.hint_level>=0&&original.hint_level<=5,declaredLearned:typeof original.learned==="boolean"});}catch(error){integration.unresolvedSkills.push({...row,reason:"查询暂不可用"});}}renderSp();renderUnresolvedSkills();}
function raceRequirements(context){const req=context.requirements||{};return req.race||req.race_target||(Array.isArray(req.race_targets)&&req.race_targets.length===1&&typeof req.race_targets[0]==="object"?{...req,...req.race_targets[0]}:req);}
function venueName(value){return {tokyo:"东京",nakayama:"中山",kyoto:"京都",hanshin:"阪神",chukyo:"中京",sapporo:"札幌",hakodate:"函馆",fukushima:"福岛",niigata:"新潟",kokura:"小仓",oi:"大井",kawasaki:"川崎",funabashi:"船桥",morioka:"盛冈",longchamp:"隆尚"}[value]||value;}
function raceConditions(req){const result={};for(const [key,input,choices]of [["season","season",["spring","summer","autumn","winter"]],["weather","weather",["sunny","cloudy","rainy","snowy"]],["ground","track_condition",["good","yielding","soft","heavy"]]])if(choices.includes(req[input]))result[key]=req[input];return result;}
function raceConditionNote(req){const labels={spring:"春",summer:"夏",autumn:"秋",winter:"冬",sunny:"晴",cloudy:"阴",rainy:"雨",snowy:"雪",good:"良",yielding:"稍重",soft:"重",heavy:"不良"};const conditions=raceConditions(req),declared=Object.values(conditions).map(value=>labels[value]);return (declared.length?`带入赛况：${declared.join(" / ")}。`:"")+(Object.keys(conditions).length<3?"未提供的季节、天气或场地条件仍采用模型参考默认值。":"");}
function runningStyleCandidates(req){if(req.running_styles!==undefined)return req.running_styles;if(req.running_style!==undefined)return req.running_style;if(req.styles?.preferred?.length)return req.styles.preferred;if(req.styles?.allowed?.length===1)return req.styles.allowed;return req.strategy;}
function applyRaceRequirements(context){const req=raceRequirements(context),notes=[];state.integration.simulationConditions=raceConditions(req);if(state.integration.simulationConditions.season&&$("sim-season"))$("sim-season").value=state.integration.simulationConditions.season;if(state.integration.simulationConditions.weather&&$("sim-weather"))$("sim-weather").value=state.integration.simulationConditions.weather;if(state.integration.simulationConditions.ground&&$("sim-ground"))$("sim-ground").value=state.integration.simulationConditions.ground;let rows=state.courseRows,hasCourse=false;const courseId=req.course_id??context.course_id;if(known(courseId)){rows=rows.filter(row=>String(row.course_id||row.id)===String(courseId));hasCourse=true;}else{const venue=venueName(req.venue??req.track),surface=req.surface,distance=req.distance_m??req.distance,direction={left:"counterclockwise",right:"clockwise"}[req.direction]||req.direction;const surfaceValue={"草地":"turf","芝":"turf","泥地":"dirt","ダート":"dirt",turf:"turf",dirt:"dirt"}[surface];if(known(venue)&&surfaceValue&&Number(distance)>0){rows=rows.filter(row=>[row.venue,row.venue_ja,row.venue_en].some(name=>normalizedText(name)===normalizedText(venue))&&row.surface===surfaceValue&&Number(row.distance)===Number(distance));if(known(direction))rows=rows.filter(row=>[row.direction,row.direction_label].includes(direction));hasCourse=true;}}if(hasCourse&&rows.length===1){$("course-id").value=String(rows[0].course_id||rows[0].id);notes.push("赛道已按带入条件唯一匹配。");}else notes.push("赛道仍为页面参考选择；带入条件未能唯一确定赛道。");const styles=runningStyleCandidates(req);const styleList=Array.isArray(styles)?styles:[styles];const styleMap={nige:"nige",front_runner:"nige","逃":"nige","领跑":"nige",senko:"senkou",senkou:"senkou",pace_chaser:"senkou","先行":"senkou","前列":"senkou",sashi:"sashi",late_surger:"sashi","差":"sashi","居中":"sashi",oikomi:"oikomi",end_closer:"oikomi","追":"oikomi","后追":"oikomi"};if(styleList.length===1&&styleMap[styleList[0]]){$("strategy").value=styleMap[styleList[0]];notes.push("跑法采用带入目标。");}else notes.push("跑法仍为页面参考选择。");const knownTargets=targetKeys.filter(key=>state.integration.knownTargets.has(key)).map(key=>targetLabels[key]);notes.push(raceConditionNote(req));notes.push(knownTargets.length?`${knownTargets.join("、")}采用带入目标，其他面板数值为参考默认值。`:"五维面板数值均为参考默认值，编辑后才会作为目标草稿保存。");$("simulation-context-note").textContent=notes.join(" ");$("simulation-context-note").hidden=false;}
function renderIntegrationSummary(result){const integration=state.integration,context=integration.context,target=$("integration-summary");target.replaceChildren();const account=context.account||{},library=context.library||{},cards=context.support_profile?.cards||[];const accountName=account.label||account.name||account.id||"未提供账号名称";const entries=library.entries||library.projected_entries||library.project_entries;const count=Array.isArray(entries)?entries.length:result.summary?.entry_count;target.append(el("strong",`已从面板带入：${accountName}`));const facts=[integration.libraryId?`马库本地副本${count!==undefined?` · ${count} 条可用资料`:""}`:"未带入马库",`${cards.length} 张卡片声明（${cards.filter(supportCardId).length} 张有具体编号）`,`${skillInputRows(context.skill_targets).length} 项目标技能`,context.target_character_id?`目标角色 #${context.target_character_id}`:"目标角色未提供"];target.append(el("p",facts.join(" · "),"hint"));const targets=targetKeys.filter(key=>integration.knownTargets.has(key)).map(key=>`${targetLabels[key]} ${context.targets[key]}`);target.append(el("p",targets.length?`五维目标：${targets.join(" / ")}`:"未提供五维目标；模拟页面保留标注的参考默认值。","hint"));const details=$("integration-details");details.replaceChildren();if(context.requirements)details.append(el("p","比赛条件已尝试对应赛道；只有唯一匹配才会替换参考选择。"));details.append(el("p","卡片等级、突破、持有状态与胜场缺项仍为未知。系谱中的计划只作规划，不表示游戏中已更换父母。"));const list=el("dl",null,"key-values");list.append(el("dt","资料区服"),el("dd",{cn:"国服／简中",tw:"繁中服",jp:"日服"}[state.server]||state.server),el("dt","资料版本"),el("dd",Object.keys(context.source_revisions||{}).length?Object.entries(context.source_revisions).map(([key,value])=>`${key}: ${typeof value==="object"?JSON.stringify(value):value}`).join("；"):"未提供"));details.append(list);}
function selectContextLibrary(id){state.libraryId=id||"";if(!id)return;const select=$("parent-library");if(![...select.options].some(option=>option.value===id)){const option=el("option","面板带入的本地马库副本");option.value=id;select.append(option);}select.value=id;}
async function loadIntegrationContext(explicitContextId){const contextId=explicitContextId||new URLSearchParams(location.hash.replace(/^#/,"")).get("context");if(!contextId)return;if(explicitContextId)location.hash="context="+encodeURIComponent(contextId);$("integration-panel").hidden=false;$("integration-summary").textContent="正在读取面板带入资料…";try{const result=await api({action:"integration.context.get",context_id:contextId});const context=result.context||{};const libraryId=String(result.normalized_library_id||result.library_id||context.normalized_library_id||context.library_id||"");state.integration={id:contextId,context,libraryId,knownTargets:new Set(),editedTargets:new Set(),unresolvedSkills:[]};if(["cn","tw","jp"].includes(context.server)&&context.server!==state.server){state.server=context.server;$("server").value=context.server;await parentProfiles();}selectContextLibrary(libraryId);for(const key of targetKeys){const value=context.targets?.[key];if(typeof value==="number"&&Number.isFinite(value)&&value>=0){$("stat-"+key).value=value;state.integration.knownTargets.add(key);}}if(Number(context.target_character_id)>0){state.nodes.target={character_id:Number(context.target_character_id),status:"unknown",locked:true};renderPedigree();}state.deck=Array.isArray(context.support_profile?.cards)?context.support_profile.cards.map(card=>({...card})):[];renderDeck();await importSkillTargets(context.skill_targets);renderIntegrationSummary(result);applyRaceRequirements(context);$("draft-targets").checked=state.integration.knownTargets.size>0;$("draft-support").checked=state.deck.length>0;$("draft-skills").checked=skillInputRows(context.skill_targets).length>0;$("draft-lineage").checked=false;$("integration-save").disabled=false;if(state.page==="sp"&&state.sp.length>0&&state.deck.length===0)await recommendSupportDeck();status("面板资料已带入；编辑后可保存本地草稿供面板取回。");}catch(error){$("integration-summary").replaceChildren(el("strong","面板带入资料暂不可用"),el("p",error.message,"hint"));$("integration-save").disabled=true;status("这份带入资料未能读取；工具箱其他功能仍可使用。",true);}}
function lineageDraft(){const nodes=readNodes(),result={};const fields=["character_id","entry_id","entry_character_id","recipe_from_entry_id","status","source_kind","locked","red_factors","red_observed","red_target","wins","planned_wins","wins_coverage","ancestry_bound_to_entry","source_server","cross_server_reference","identity_reference"];for(const [key]of slots){const node=nodes[key]||{};if(!known(node.character_id)&&!known(node.entry_id))continue;const copy=Object.fromEntries(fields.filter(field=>known(node[field])).map(field=>[field,knownCopy(node[field])]));if(node.status==="unknown")copy.status="unknown";if(node.wins_coverage==="unknown")copy.wins_coverage="unknown";result[key]=copy;}return {nodes:result};}
function explicitCardSlot(card){return Number.isInteger(card.slot)&&card.slot>=0&&card.slot<=5?card.slot:null;}
function supportDraftCards(cards){const fields=["card_id","type","name","level","limit_breaks","is_friend","friend","borrowed","rarity"],used=new Set(cards.map(explicitCardSlot).filter(slot=>slot!==null));return cards.map(card=>{const copy=Object.fromEntries(fields.filter(field=>known(card[field])).map(field=>[field,card[field]]));let slot=explicitCardSlot(card);if(slot===null){slot=[0,1,2,3,4,5].find(value=>!used.has(value));if(slot!==undefined)used.add(slot);}if(slot!==undefined)copy.slot=slot;const id=supportCardId(card);if(id&&!copy.card_id)copy.card_id=Number(id);return copy;});}
function nextDeckSlot(){const used=new Set(supportDraftCards(state.deck).map(card=>card.slot));return [0,1,2,3,4,5].find(slot=>!used.has(slot));}
function supportDraft(){const original=state.integration.context.support_profile||{},result={};for(const key of ["schema_version","status","deck_id","auto_select","source","reference_snapshot"])if(known(original[key]))result[key]=knownCopy(original[key]);result.cards=supportDraftCards(state.deck);const unchanged=JSON.stringify(result.cards)===JSON.stringify(supportDraftCards(original.cards||[]));if(!unchanged){result.source={kind:"toolbox_recommendation",status:"reference_only"};result.reference_snapshot={context_id:state.integration.id};for(const [sourceKey,targetKey]of [["kind","source_kind"],["status","source_status"],["revision","source_revision"]])if(known(original.source?.[sourceKey]))result.reference_snapshot[targetKey]=original.source[sourceKey];}if(known(original.friend_card_id)&&result.cards.some(card=>String(card.card_id)===String(original.friend_card_id)))result.friend_card_id=original.friend_card_id;return result;}
function createIntegrationDraft(){const integration=state.integration;if(!integration)throw new Error("先从面板带入资料，才能保存供面板取回的草稿。");const draft={schema_version:"uma.toolbox.draft.v1"};if($("draft-targets").checked){const targets={};for(const key of targetKeys){if(!integration.knownTargets.has(key)&&!integration.editedTargets.has(key))continue;const input=$("stat-"+key);if(input.value!==""&&Number.isFinite(Number(input.value))&&Number(input.value)>=0)targets[key]=Number(input.value);}draft.targets=targets;}if($("draft-support").checked)draft.support_profile=supportDraft();if($("draft-skills").checked)draft.skill_targets=[...state.sp.map(row=>({skill_id:row.target_skill_id||row.id,name:row.name,...(row.db_id?{db_id:row.db_id}:{}),...(row.declaredHint?{hint_level:row.hint_level}:{}),...(row.declaredLearned?{learned:row.learned}:{})})),...integration.unresolvedSkills.map(row=>typeof row.original==="object"?knownCopy(row.original):{name:row.query})];if($("draft-lineage").checked)draft.lineage=lineageDraft();if(!["targets","support_profile","skill_targets","lineage"].some(key=>Object.hasOwn(draft,key)))throw new Error("请至少选择一项要保存的内容。");if(integration.context.source_revisions)draft.source_revisions=knownCopy(integration.context.source_revisions);return draft;}
async function saveIntegrationDraft(){const draft=createIntegrationDraft();await api({action:"integration.draft.save",context_id:state.integration.id,draft});const names={targets:"五维目标",support_profile:"卡组声明",skill_targets:"技能清单",lineage:"系谱规划"};$("integration-save-status").textContent=`已保存${Object.keys(names).filter(key=>Object.hasOwn(draft,key)).map(key=>names[key]).join("、")}。请回面板点击“取回工具箱草稿”；这一步只保存建议。`;status("草稿已保存在本地，等待面板取回。");}

document.querySelectorAll(".nav").forEach(button=>button.addEventListener("click",()=>changePage(button.dataset.page)));
$("server").addEventListener("change",async()=>{state.server=$("server").value;try{await parentProfiles();status("资料区服已切换；已选但未收录的节点会保留为待确认。");}catch(error){status(error.message,true);}});
bind("search-button",search);$("search-query").addEventListener("keydown",e=>{if(e.key==="Enter")$("search-button").click();});
bind("parents-evaluate",()=>parentAction("parents.evaluate"));bind("parents-suggest",()=>parentAction("parents.suggest"));
bind("races-plan",async()=>{const result=await api({...parentRequest("races.plan"),limit:12});const target=$("races-result");target.replaceChildren(el("p",result.message));const table=el("table");const heading=el("tr");heading.append(el("th","比赛"),el("th","已确认胜场节点"),el("th","还需确认 / 规划"));table.append(heading);for(const row of result.races||[]){const tr=el("tr");tr.append(el("td",row.name),el("td",(row.confirmed_nodes||[]).map(key=>slots.find(s=>s[0]===key)?.[1]||key).join("、")||"暂无记录"),el("td",(row.not_confirmed_nodes||[]).map(key=>slots.find(s=>s[0]===key)?.[1]||key).join("、")));table.append(tr);}target.append(table);sourceBlock(target,result);});
bind("aptitude-button",async()=>summarize($("aptitude-result"),await api({action:"aptitude.gap",baseline_rank:$("aptitude-from").value,target_rank:$("aptitude-to").value,known_stars:Number($("aptitude-stars").value)})));
bind("sp-search",spSearch);bind("sp-quote",spQuote);bind("support-search",supportSearch);bind("deck-sources",deckSources);
$("sp-box-manage-btn")?.addEventListener("click",()=>changePage("box"));
if($("sp-box-refresh-btn"))bind("sp-box-refresh-btn",loadSupportBox);
$("box-account-select")?.addEventListener("change",e=>{switchSupportBoxAccount(e.target.value).catch(error=>status(error.message,true));});
if($("box-new-account-btn"))bind("box-new-account-btn",async()=>{const label=($("box-new-account-label")?.value||"").trim();if(!label)throw new Error("请输入新账号名称。");await createSupportBoxAccount(label);if($("box-new-account-label"))$("box-new-account-label").value="";});
if($("box-delete-account-btn"))bind("box-delete-account-btn",deleteCurrentSupportBoxAccount);
if($("box-export-btn"))bind("box-export-btn",exportSupportBox);
$("box-import-file")?.addEventListener("change",async event=>{try{const file=event.target.files[0];if(file)await importSupportBoxFile(file);}catch(error){status(error.message,true);}finally{event.target.value="";}});
for(const id of ["box-filter-type","box-filter-rarity","box-sort"])$(id)?.addEventListener("change",()=>renderSupportBox());
bind("box-search-btn",searchSupportBox);bind("box-refresh-btn",reloadAccountAssets);$("box-search-query")?.addEventListener("keydown",e=>{if(e.key==="Enter")$("box-search-btn").click();});window.__maaumaReloadSupportBox=()=>window.__maaumaReloadAccountAssets();
if($("umas-refresh-btn"))bind("umas-refresh-btn",reloadAccountAssets);
if($("umas-export-btn"))bind("umas-export-btn",exportUmaBox);
$("umas-import-file")?.addEventListener("change",async event=>{try{const file=event.target.files[0];if(file)await importUmaBoxFile(file);}catch(error){status(error.message,true);}finally{event.target.value="";}});
if($("umas-search-btn"))bind("umas-search-btn",searchUmaCatalog);
$("umas-search-query")?.addEventListener("keydown",e=>{if(e.key==="Enter")$("umas-search-btn")?.click();});
if($("umas-add-btn"))bind("umas-add-btn",addOrUpdateSelectedUma);
$("umas-filter-query")?.addEventListener("input",()=>renderUmaBox());
for(const id of ["umas-filter-stars","umas-filter-awakening"])$(id)?.addEventListener("change",()=>renderUmaBox());
bind("recommend-from-sp",recommendSupportDeck);$("recommend-apply-deck").addEventListener("click",applyRecommendedDeck);
bind("course-search",courses);bind("simulation-skill-search",searchSimulationSkills);bind("simulation-run",simulation);
$("sim-batch-add").addEventListener("click",addBatchSkill);$("sim-batch-from-sp").addEventListener("click",importSpToBatch);$("sim-batch-clear").addEventListener("click",()=>{state.simBatchSkills=[];renderSimBatchChips();});$("sim-batch-sort").addEventListener("change",renderSimulationBatchResult);bind("sim-batch-run",runSimulationBatch);bind("sim-checkup-run",runSimulationCheckup);
$("ruleset").addEventListener("change",()=>courses().catch(error=>status(error.message,true)));
for(const id of ["course-filter-surface","course-filter-distance","course-filter-venue"])$(id)?.addEventListener("change",()=>applyCourseFilters());
bind("refresh-inventory",refreshInventory);bind("load-demo",async()=>importInventory(await(await fetch("/api/demo-inventory")).json()));
$("inventory-file").addEventListener("change",async event=>{try{const file=event.target.files[0];if(file)await importInventory(JSON.parse(await file.text()));}catch(error){status(error.message,true);}});
$("chat-form")?.addEventListener("submit",async event=>{event.preventDefault();const input=$("chat-text");const text=input.value.trim();if(text){input.value="";await chat(text);}});document.querySelectorAll("[data-example]").forEach(button=>button.addEventListener("click",()=>chat(button.dataset.example)));
$("source-info").addEventListener("click",()=>{$("source-content").replaceChildren(el("pre",JSON.stringify(state.sources,null,2)));$("source-dialog").showModal();});$("source-close").addEventListener("click",()=>$("source-dialog").close());window.addEventListener("resize",drawPedigree);
renderSp();renderPedigree();
{const params=new URLSearchParams(location.search);window.__maaumaSetTheme(params.get("theme"));if(params.get("embed")==="1")document.documentElement.dataset.embed="1";window.__maaumaSetPage(params.get("page"));}
$("parent-library").addEventListener("change",()=>{state.libraryId=$("parent-library").value;});
for(const key of targetKeys)$("stat-"+key).addEventListener("input",()=>state.integration?.editedTargets.add(key));
bind("integration-save",saveIntegrationDraft);
Promise.allSettled([parentProfiles(),courses(),refreshInventory(),reloadAccountAssets(),api({action:"knowledge.summary"}).then(result=>{state.sources.knowledge=result;})]).then(async results=>{const failed=results.filter(row=>row.status==="rejected");status(failed.length?"部分模块仍在准备；已就绪的查询可以继续使用。":"本地资料已就绪，选择一个功能开始。",false);await loadIntegrationContext();});
