"use strict";
const $=id=>document.getElementById(id);
const steps=[
 ["Study setup","Define the study question and choose how to supply your data."],
 ["Cell populations","Select the populations to study and specify each frequency denominator."],
 ["FlowJo preparation","Review the required gating hierarchy and match the export column names."],
 ["Data inputs","Provide the study manifest, FCS acquisitions and FlowJo count table, or use the synthetic cohort."],
 ["Quality control","Set sample-level thresholds, run the SQL pipeline and review any exclusions."],
 ["Final report","Review the cohort-level results and export the finalized report package."]
];
const purpose={
 leukocyte_fraction:"Overall leukocyte composition of viable cells.",
 macrophage_fraction:"Macrophage-enriched contribution to the leukocyte compartment.",
 monocyte_fraction:"Monocytic contribution to leukocytes.",
 ly6chi_fraction:"Ly6C-high fraction within the monocyte gate; inflammatory phenotype proxy.",
 neutrophil_fraction:"Neutrophil contribution to leukocytes.",
 cd4_fraction:"Helper T-cell compartment.",
 cd8_fraction:"Cytotoxic T-cell compartment.",
 b_cell_fraction:"B-cell compartment.",
 t_cell_fraction:"Total T-cell contribution.",
 myeloid_fraction:"Myeloid-enriched leukocyte compartment."
};
const recommended=["leukocyte_fraction","macrophage_fraction","monocyte_fraction","ly6chi_fraction","neutrophil_fraction"];
const markerMap={events:[],cells:["FSC-A","SSC-A"],singlets:["FSC-A","FSC-H"],live:["Viability"],cd45:["CD45"],myeloid:["CD11b","CD3","CD19","NK1.1"],neutrophils:["Ly6G"],non_neutrophils:["Ly6G"],monocytes:["CD115","F4/80","CD64"],ly6chi:["Ly6C"],macrophages:["F4/80","CD64"],t_cells:["CD3"],cd4:["CD4","CD8"],cd8:["CD4","CD8"],b_cells:["CD3","CD19"]};
const guides=[
 ["Study planning","Use a single tissue type per run. Each study stage must have a distinct genotype/diet/week combination.","Treat each mouse as a biological replicate; do not pool events across mice."],
 ["Population planning","Choose the biological question before examining the results.","The denominator determines interpretation. For example, Ly6C-high / monocytes is different from Ly6C-high / CD45+."],
 ["FlowJo responsibility","Perform compensation or unmixing, transforms and gating in FlowJo with appropriate controls.","Export whole event counts, not precomputed percentages. Real analysis requires a saved workspace."],
 ["Input integrity","Use unique FCS basenames and one sample per mouse. The manifest must match all acquisitions exactly.","The real-data import reads FCS metadata and verifies root event counts against the export."],
 ["QC review","Illustrative default thresholds are not validated laboratory acceptance criteria; set study-specific criteria before analysis.","Technical failures remain visible and are excluded from the mean. Missing denominators remain undefined."],
 ["Interpretation","Compare cohort means and sample SDs. Stage comparisons are cross-sectional, not repeated measures.","The report describes immune composition; separate histology or lesion measurements are needed for plaque progression."]
];
const state={panel:null,step:0,mode:"demo",study:"Aortic immune composition",question:"How does immune composition differ across early, intermediate and advanced stages?",run_id:"DEMO-001",
 selected:{},sample_column:"Sample",aliases:{},checks:{},flowjo_version:"",qc:{min_events:1000,min_live_pct:65,min_cd45:100},files:{},analysis:null,finalized:null,reviewed:false,notes:"",busy:false};
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt=v=>v==null?"—":Number(v).toFixed(1);
const gateMap=()=>Object.fromEntries(state.panel.gates.map(g=>[g.id,g]));
const ancestors=gate=>{const gates=gateMap(),a=[];let id=gates[gate].parent;while(id!=null){a.push(id);id=gates[id].parent;}return a;};
function neededGates(){
 const ids=new Set(["events","live","cd45"]);for(const e of state.panel.endpoints){if(state.selected[e.id]){ids.add(e.gate);ids.add(state.selected[e.id]);}}
 for(const gate of [...ids])ancestors(gate).forEach(x=>ids.add(x));return state.panel.gates.filter(g=>ids.has(g.id));
}
function chosen(){return state.panel.endpoints.filter(e=>state.selected[e.id]);}
function message(s,error=false){$("notification").textContent=s;$("notification").classList.toggle("error",error);$("notification").hidden=!s;}
function invalidate(){if(state.analysis){state.analysis=null;state.finalized=null;state.reviewed=false;state.notes="";}}
function changeStep(step){state.step=step;message("");render();window.scrollTo({top:0,behavior:"instant"});$("title").focus({preventScroll:true});}
function context(){
 $("snapshot").innerHTML=[
  ["Mode",state.mode==="demo"?"Synthetic demonstration":"FlowJo import"],["Run ID",state.run_id||"Not set"],
  ["Selected populations",chosen().length+" of "+state.panel.endpoints.length],["Required gates",neededGates().length],
  ["Biological samples",state.analysis?state.analysis.qc.length:state.mode==="demo"?"18 mice":"From manifest"],
  ["Report",state.finalized?"Finalized":state.analysis?"QC review pending":"Not generated"]
 ].map(([k,v])=>"<dt>"+esc(k)+"</dt><dd>"+esc(v)+"</dd>").join("");
 $("guidance").innerHTML="<h2>"+esc(guides[state.step][0])+"</h2><ul>"+guides[state.step].slice(1).map(v=>"<li>"+esc(v)+"</li>").join("")+"</ul>";
}
function render(){
 if(!state.panel)return;
 $("steps").innerHTML=steps.map(([label],i)=>'<button class="step '+(i===state.step?"active":i<state.step?"done":"")+'" data-step="'+i+'" '+(i>state.step||state.busy||state.finalized?"disabled":"")+' '+(i===state.step?'aria-current="step"':'')+'><span class="step-dot">'+(i<state.step?"✓":i+1)+'</span>'+esc(label)+'</button>').join("")+'<div class="progress-wrap" aria-hidden="true"><div style="width:'+((state.step+1)*100/steps.length)+'%"></div></div>';
 $("step-number").textContent="STEP "+(state.step+1)+" OF "+steps.length;
 $("title").textContent=steps[state.step][0];$("title").tabIndex=-1;$("crumb").textContent=steps[state.step][0];$("intro").textContent=steps[state.step][1];
 $("mode-badge").textContent=state.mode==="demo"?"Synthetic demonstration":"FlowJo import";
 $("content").innerHTML=[studyView,populationView,flowjoView,inputView,qcView,reportView][state.step]();
 $("back").hidden=state.step===0||!!state.finalized;$("back").disabled=state.busy;
 $("next").disabled=state.busy;$("next").textContent=state.busy?"Processing…":state.finalized?"Start new analysis":state.step===4&&!state.analysis?"Run SQL analysis →":state.step===5?"Finalize & generate report":"Continue →";
 $("action-status").textContent=state.busy?"Please wait":state.step===1?chosen().length+" selected":state.step===4&&state.analysis?"Analysis complete":state.finalized?"Report saved":"";
 context();
}
function field(label,key,value,opts=""){
 return '<label class="field">'+label+'<input data-field="'+key+'" value="'+esc(value)+'" '+opts+'></label>';
}
function studyView(){
 const cohortRows=[4,8,16].map(w=>'<tr><td>W'+String(w).padStart(2,"0")+'</td><td>'+w+' weeks</td><td>Ldlr−/−</td><td>Western diet</td><td>6 (3F / 3M)</td></tr>').join("");
 return '<div class="stack"><div class="panel"><div class="panel-header"><div><h2>Data source</h2><p>Choose a reproducible demonstration or import your own study.</p></div></div><div class="choices">'+
  [["demo","Synthetic demonstration","Generate 18 simulated FCS files and matching synthetic gate counts. No FlowJo license needed."],["flowjo","Real FlowJo analysis","Import your own FCS files, reviewed workspace and Table Editor count CSV."]].map(([id,title,body])=>'<label class="choice '+(state.mode===id?"selected":"")+'"><input type="radio" name="mode" value="'+id+'" '+(state.mode===id?"checked":"")+'><div><strong>'+title+'</strong><p>'+body+'</p></div></label>').join("")+'</div></div>'+
  '<div class="panel"><div class="panel-header"><div><h2>Study details</h2></div></div><div class="field-grid">'+field("Study title","study",state.study,'maxlength="120" required')+field("Analysis run ID","run_id",state.run_id,'maxlength="64" required')+'<label class="field full">Research question<textarea data-field="question" maxlength="500">'+esc(state.question)+'</textarea></label></div></div>'+
  '<div class="panel"><div class="panel-header"><div><h2>Cohort design</h2><p>'+(state.mode==="demo"?"Fixed independent, terminal cohorts for this synthetic demonstration.":"Cohort assignments will be read from your manifest.")+'</p></div><span class="chip">'+(state.mode==="demo"?"18 mice":"Manifest-driven")+'</span></div>'+
  (state.mode==="demo"?'<div class="table-wrap"><table><thead><tr><th>Cohort</th><th>Timepoint</th><th>Genotype</th><th>Diet</th><th>Mice</th></tr></thead><tbody>'+cohortRows+'</tbody></table></div>':'<div class="notice">Prepare one row per mouse and FCS acquisition, with cohort, genotype, diet, study week, sex, sample ID and tissue type. <a href="/api/manifest-template">Download manifest template.</a></div>')+'</div></div>';
}
function populationView(){
 const gates=gateMap();
 const categories=[["Myeloid & leukocyte populations",["leukocyte_fraction","myeloid_fraction","macrophage_fraction","monocyte_fraction","ly6chi_fraction","neutrophil_fraction"]],["Lymphocyte populations",["t_cell_fraction","cd4_fraction","cd8_fraction","b_cell_fraction"]]];
 return '<div class="panel"><div class="panel-header"><div><h2>Population endpoints</h2><p>Each selected population is analysed per mouse, then summarised by cohort.</p></div><button class="secondary" data-action="all">Select all</button></div><div class="population-list">'+categories.map(([cat,ids])=>'<div class="subsection"><strong>'+cat+'</strong></div>'+ids.map(id=>{
  const e=state.panel.endpoints.find(x=>x.id===id),g=gates[e.gate],checked=!!state.selected[id],denom=state.selected[id]||e.denominator;
  return '<div class="population '+(checked?"selected":"")+'"><div class="pop-main"><input id="pop-'+id+'" type="checkbox" data-pop="'+id+'" '+(checked?"checked":"")+'><label for="pop-'+id+'"><strong>'+esc(g.label)+(recommended.includes(id)?' <span class="chip">Core</span>':'')+'</strong><p>'+esc(g.definition)+' · '+esc(purpose[id])+'</p></label></div><label class="denominator">Frequency denominator<select aria-label="Denominator for '+esc(g.label)+'" data-denom="'+id+'" '+(checked?"":"disabled")+'>'+ancestors(e.gate).map(a=>'<option value="'+a+'" '+(a===denom?"selected":"")+'>'+esc(gates[a].label)+'</option>').join("")+'</select></label></div>';
 }).join("")).join("")+'</div><div class="spacer"></div><button class="link-button" data-action="recommended">Use atherosclerosis core selection</button></div>';
}
function flowjoView(){
 const g=neededGates(),markers=[...new Set(g.flatMap(x=>markerMap[x.id]||[]))];
 return '<div class="stack"><div class="panel"><div class="panel-header"><div><h2>Required gates</h2><p>Parent gates and QC gates are retained automatically.</p></div><button class="secondary" data-action="header-template">Export CSV template ↓</button></div><div class="gate-list">'+g.map(x=>'<div class="gate" style="margin-left:'+Math.min(5,ancestors(x.id).length)*10+'px"><span><span class="gate-name">'+esc(x.label)+'</span><span class="definition">'+esc(x.definition)+'</span></span><span class="gate-column">'+esc(state.mode==="demo"?x.column:state.aliases[x.id]??x.column)+'</span></div>').join("")+'</div><h3 style="margin-top:18px">Required marker and scatter channels</h3><div class="marker-set">'+markers.map(m=>'<span class="marker">'+esc(m)+'</span>').join("")+'</div><p class="help">Conceptual markers only; channel assignments and controls must be validated for your cytometer.</p></div>'+
 (state.mode==="flowjo"?'<div class="panel"><div class="panel-header"><div><h2>FlowJo export mapping</h2><p>Use the exact CSV header names from your Table Editor export.</p></div></div><div class="field-grid">'+field("FlowJo version","flowjo_version",state.flowjo_version,'maxlength="80" placeholder="e.g. 10.10" required')+field("Sample identifier column","sample_column",state.sample_column,'maxlength="160" required')+g.map(x=>'<label class="field">'+esc(x.label)+'<input data-alias="'+x.id+'" maxlength="160" value="'+esc(state.aliases[x.id]??x.column)+'" required></label>').join("")+'</div></div><div class="panel"><h2>Manual review checklist</h2><div class="checks">'+[
 ["compensation","Appropriate compensation/unmixing and transformations reviewed in FlowJo."],
 ["gating","Gating hierarchy and controls reviewed for the selected populations."],
 ["count_export","Table Editor contains one row per acquisition and whole event counts for each required gate."]
 ].map(([id,label])=>'<label class="check"><input type="checkbox" data-check="'+id+'" '+(state.checks[id]?"checked":"")+'>'+esc(label)+'</label>').join("")+'</div></div>':'<div class="notice"><strong>Synthetic count fixture</strong>The demonstration simulates idealised FCS events and gate counts. These are not outputs from a real FlowJo run. Real import uses the exact gate and header mapping above.</div>')+'</div>';
}
function inputView(){
 if(state.mode==="demo")return '<div class="stack"><div class="panel"><div class="panel-header"><div><h2>Synthetic input package</h2><p>The package will be generated when you run analysis.</p></div><span class="chip green">Ready</span></div><div class="table-wrap"><table><thead><tr><th>Input</th><th>Contents</th><th>Status</th></tr></thead><tbody><tr><td>FCS files</td><td>18 simulated acquisitions</td><td><span class="chip green">Generated on run</span></td></tr><tr><td>Sample manifest</td><td>18 unique mice, 3 cohorts</td><td><span class="chip green">Configured</span></td></tr><tr><td>Gate counts</td><td>'+neededGates().length+' selected and required gates</td><td><span class="chip green">Generated on run</span></td></tr></tbody></table></div></div><div class="notice warning">The simulated count table is FlowJo-shaped but not FlowJo-generated. It demonstrates the ETL, SQL and reporting workflow only.</div></div>';
 const labels=[["manifest","Sample manifest","CSV containing study metadata and FCS basenames",".csv",false],["export","FlowJo count export","CSV from Table Editor, with required gate counts",".csv",false],["workspace","Saved FlowJo workspace","Reviewed workspace file for provenance",".wsp",false],["fcs","Raw FCS acquisitions","Choose all acquisition files referenced by the manifest",".fcs",true]];
 return '<div class="stack"><div class="panel"><div class="panel-header"><div><h2>Input files</h2><p>Files are imported to your local workspace; maximum combined request size is 128 MiB.</p></div><a class="secondary" href="/api/manifest-template">Manifest template ↓</a></div><div class="upload-list">'+labels.map(([id,title,desc,accept,multi])=>{
  const files=state.files[id]||[];
  return '<div class="upload-row"><div><h3>'+title+'</h3><p>'+esc(files.length?files.length===1?files[0].name:files.length+" files selected":desc)+'</p></div><label class="upload-label">'+(files.length?"Replace":"Choose file"+(multi?"s":""))+'<input type="file" aria-label="'+title+'" data-upload="'+id+'" accept="'+accept+'" '+(multi?"multiple":"")+'></label></div>';
 }).join("")+'</div></div><div class="notice">Use unique FCS basenames. The uploaded manifest is preserved and a normalized local path copy is used for import. Input filenames and workspace fingerprints are recorded; the application does not execute FlowJo.</div></div>';
}
function qcView(){
 const a=state.analysis,pass=a?a.qc.filter(r=>r.qc_status==="PASS").length:0;
 const thresholds='<div class="panel"><div class="panel-header"><div><h2>Sample acceptance criteria</h2><p>Set thresholds before processing. The defaults are illustrative.</p></div><span class="chip amber">Review required</span></div><div class="field-grid">'+
  [["min_events","Minimum acquired events",1,2147483647,1],["min_live_pct","Minimum viable singlets (%)",0,100,.1],["min_cd45","Minimum CD45+ events",1,2147483647,1]].map(([k,l,min,max,step])=>'<label class="field">'+l+'<input data-qc="'+k+'" type="number" min="'+min+'" max="'+max+'" step="'+step+'" value="'+state.qc[k]+'" '+(state.busy?"disabled":"")+'></label>').join("")+'</div></div>';
 if(!a)return '<div class="stack">'+thresholds+'<div class="notice"><strong>Ready for validation</strong>SQL will verify FCS root counts, parent-child constraints and unique sample keys before calculating per-mouse frequencies and cohort-level descriptive statistics. No report is finalized until you review QC.</div></div>';
 const q=a.qc;
 return '<div class="stack">'+thresholds+'<div class="metric-grid"><div class="metric"><span>Samples evaluated</span><strong>'+q.length+'</strong></div><div class="metric success"><span>QC passed</span><strong>'+pass+'</strong></div><div class="metric fail"><span>Excluded</span><strong>'+(q.length-pass)+'</strong></div></div><div class="panel"><div class="panel-header"><div><h2>Sample QC results</h2><p>Excluded mice remain in the audit dataset. Only passing mice contribute to cohort means.</p></div><button class="secondary" data-action="rerun">Re-run with thresholds</button></div><div class="table-wrap"><table><thead><tr><th>Mouse</th><th>Week</th><th>Events</th><th>Viable %</th><th>CD45+</th><th>QC status</th><th>Reason</th></tr></thead><tbody>'+q.map(r=>'<tr><td>'+esc(r.mouse_id)+'</td><td>'+r.week+'</td><td>'+r.raw_events.toLocaleString()+'</td><td>'+fmt(r.viability_pct)+'</td><td>'+r.cd45_events+'</td><td><span class="chip '+(r.qc_status==="PASS"?"green":"amber")+'">'+esc(r.qc_status)+'</span></td><td>'+esc([r.low_event_count?"Low events":null,r.low_viability?"Low viability":null,r.low_cd45?"Low CD45+":null].filter(Boolean).join(", ")||"—")+'</td></tr>').join("")+'</tbody></table></div></div></div>';
}
function reportView(){
 const a=state.analysis;if(!a)return '<div class="notice warning">Run the SQL analysis first.</div>';
 const cards=a.endpoints.map(e=>{let rows=a.summary.filter(r=>r.endpoint_id===e.endpoint_id);return '<div class="report-card"><h3>'+esc(e.label)+'</h3><div class="report-chart">'+rows.map(r=>'<div class="bar-row"><span>'+esc(r.cohort_id)+' · n='+r.n_valid+'</span><div class="track"><div class="bar" style="width:'+Math.min(100,Math.max(0,r.mean_pct||0))+'%"></div></div><b>'+fmt(r.mean_pct)+(r.mean_pct==null?"":"%")+'</b></div>').join("")+'</div></div>';}).join("");
 return '<div class="stack"><div class="panel"><div class="panel-header"><div><h2>Cohort summary</h2><p>Mouse-weighted mean frequency; horizontal scale 0–100%. n = valid mice per endpoint.</p></div><span class="chip">'+a.endpoints.length+' endpoints</span></div><div class="report-grid">'+cards+'</div></div><div class="panel"><div class="panel-header"><div><h2>Descriptive results</h2><p>Sample standard deviation and changes from the earliest cohort are exported in the report.</p></div></div><div class="table-wrap"><table><thead><tr><th>Endpoint</th><th>Cohort</th><th>Valid / total</th><th>Mean %</th><th>SD %</th><th>Change (pp)</th></tr></thead><tbody>'+a.summary.map(r=>{const change=a.progression.find(x=>x.endpoint_id===r.endpoint_id&&x.cohort_id===r.cohort_id);return '<tr><td>'+esc(r.label)+'</td><td>'+esc(r.cohort_id)+'</td><td>'+r.n_valid+'/'+r.n_total+'</td><td>'+fmt(r.mean_pct)+'</td><td>'+fmt(r.sd_pct)+'</td><td>'+fmt(change?.change_pp)+'</td></tr>';}).join("")+'</tbody></table></div></div>'+
 (state.finalized?'<div class="panel"><div class="panel-header"><div><h2>Report package</h2><p>Saved locally. Includes database, selected configuration, results, QC review and provenance.</p></div><span class="chip green">Finalized</span></div><div class="download-list"><a class="primary" target="_blank" rel="noopener" href="/runs/'+a.token+'/report.html">Open HTML report ↗</a><a class="secondary" href="/runs/'+a.token+'/report-bundle.zip">Download full report ZIP ↓</a><a class="secondary" href="/runs/'+a.token+'/mouse_endpoints.csv">Mouse endpoints CSV ↓</a><a class="secondary" href="/runs/'+a.token+'/cohort_summary.csv">Cohort summary CSV ↓</a></div></div>':'<div class="panel"><div class="panel-header"><div><h2>Finalize QC review</h2><p>Confirm that exclusions were reviewed. This is a local acknowledgement, not a regulated electronic signature.</p></div></div><label class="check"><input type="checkbox" id="reviewed" '+(state.reviewed?"checked":"")+'> I reviewed sample QC and acknowledge that flagged mice are excluded from summary metrics.</label><div class="spacer"></div><label class="field">Review notes (optional)<textarea data-field="notes" maxlength="2000" placeholder="Document exclusions or interpretation considerations.">'+esc(state.notes)+'</textarea></label></div>')+'</div>';
}
function validate(step){
 if(step===0&&(!state.study.trim()||!state.run_id.trim()))return "Enter a study title and run ID.";
 if(step===1&&!chosen().length)return "Select at least one population.";
 if(step===2&&state.mode==="flowjo"){
  if(!state.flowjo_version.trim()||!state.sample_column.trim())return "Enter FlowJo version and sample column.";
  const cols=[state.sample_column.trim(),...neededGates().map(g=>(state.aliases[g.id]??g.column).trim())];
  if(cols.some(x=>!x)||new Set(cols).size!==cols.length)return "Export column names must be nonempty and unique.";
  if(!["compensation","gating","count_export"].every(k=>state.checks[k]))return "Complete the manual FlowJo preparation checklist.";
 }
 if(step===3&&state.mode==="flowjo"){
  if(["manifest","export","workspace","fcs"].some(k=>!(state.files[k]||[]).length))return "Choose all four required input types.";
  const bytes=Object.values(state.files).flat().reduce((s,f)=>s+f.size,0);
  if(bytes>127*1024*1024)return "The combined input files exceed the upload limit. Use the CLI for larger studies.";
 }
 if(step===4){
  const q=state.qc;if(!Number.isInteger(q.min_events)||q.min_events<1||!Number.isInteger(q.min_cd45)||q.min_cd45<1||!Number.isFinite(q.min_live_pct)||q.min_live_pct<0||q.min_live_pct>100)return "Enter valid numeric thresholds.";
 }
 return "";
}
function settings(){return {mode:state.mode,run_id:state.run_id,study:state.study,question:state.question,endpoints:chosen().map(e=>({id:e.id,denominator:state.selected[e.id]})),qc:state.qc,aliases:state.aliases,sample_column:state.sample_column,checks:state.checks,flowjo_version:state.flowjo_version};}
async function request(url,body,headers){
 const res=await fetch(url,{method:"POST",body,headers});let data;try{data=await res.json();}catch{throw Error("Server returned an invalid response.");}if(!res.ok)throw Error(data.error||"Request failed.");return data;
}
async function run(){
 for(let i=0;i<5;i++){const error=validate(i);if(error){changeStep(i);message(error,true);return;}}
 state.busy=true;message("Validating inputs, running SQL views and calculating mouse-level statistics.");render();
 try{
  const form=new FormData();form.append("settings",JSON.stringify(settings()));
  if(state.mode==="flowjo")for(const [key,files] of Object.entries(state.files))for(const f of files)form.append(key,f,f.name);
  state.analysis=await request("/api/analyze",form);
  state.reviewed=false;state.finalized=null;message("Analysis complete. Review every QC exclusion before continuing.");
 }catch(e){message(e.message,true);}finally{state.busy=false;render();}
}
async function complete(){
 if(!state.reviewed){message("Confirm that you reviewed the QC results before finalizing.",true);return;}
 state.busy=true;render();
 try{state.finalized=await request("/api/runs/"+state.analysis.token+"/finalize",JSON.stringify({reviewed:true,notes:state.notes}),{"Content-Type":"application/json"});message("Report finalized. Download the report package below.");}
 catch(e){message(e.message,true);}finally{state.busy=false;render();}
}
function downloadText(name,content){
 const url=URL.createObjectURL(new Blob([content],{type:"text/csv;charset=utf-8"}));const a=document.createElement("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function reset(){
 state.step=0;state.mode="demo";state.study="Aortic immune composition";state.run_id="DEMO-001";state.question="How does immune composition differ across early, intermediate and advanced stages?";state.selected=Object.fromEntries(state.panel.endpoints.filter(e=>recommended.includes(e.id)).map(e=>[e.id,e.denominator]));state.sample_column="Sample";state.aliases={};state.checks={};state.flowjo_version="";state.qc={...state.panel.qc};state.files={};state.analysis=null;state.finalized=null;state.notes="";state.reviewed=false;changeStep(0);
}
$("next").addEventListener("click",async()=>{
 if(state.busy)return;
 if(state.finalized){reset();return;}
 if(state.step===5){await complete();return;}
 const error=validate(state.step);if(error){message(error,true);return;}
 if(state.step===4&&!state.analysis){await run();return;}
 changeStep(state.step+1);
});
$("back").addEventListener("click",()=>{if(state.step>0&&!state.busy&&!state.finalized)changeStep(state.step-1);});
$("steps").addEventListener("click",event=>{const b=event.target.closest("[data-step]");if(b&&!b.disabled&&!state.busy)changeStep(Number(b.dataset.step));});
$("content").addEventListener("input",event=>{
 const t=event.target;
 if(t.dataset.field){state[t.dataset.field]=t.value;if(t.dataset.field!=="notes")invalidate();context();}
 if(t.dataset.alias){state.aliases[t.dataset.alias]=t.value;invalidate();}
 if(t.dataset.qc){state.qc[t.dataset.qc]=t.value===""?NaN:Number(t.value);invalidate();context();if(!state.analysis)$("next").textContent="Run SQL analysis →";}
});
$("content").addEventListener("change",event=>{
 const t=event.target;
 if(t.name==="mode"){state.mode=t.value;state.run_id=t.value==="demo"?"DEMO-001":"STUDY-001";state.files={};invalidate();render();}
 else if(t.dataset.pop){const preset=state.panel.endpoints.find(x=>x.id===t.dataset.pop);if(t.checked)state.selected[preset.id]=preset.denominator;else delete state.selected[preset.id];invalidate();render();}
 else if(t.dataset.denom){state.selected[t.dataset.denom]=t.value;invalidate();render();}
 else if(t.dataset.check){state.checks[t.dataset.check]=t.checked;invalidate();}
 else if(t.dataset.upload){const list=[...t.files];if(list.length)state.files[t.dataset.upload]=list;invalidate();render();}
 else if(t.id==="reviewed"){state.reviewed=t.checked;}
 else if(t.dataset.qc){render();}
});
$("content").addEventListener("click",event=>{
 const b=event.target.closest("[data-action]");if(!b||state.busy)return;
 if(b.dataset.action==="all"||b.dataset.action==="recommended"){state.selected=Object.fromEntries(state.panel.endpoints.filter(e=>b.dataset.action==="all"||recommended.includes(e.id)).map(e=>[e.id,state.selected[e.id]||e.denominator]));invalidate();render();}
 else if(b.dataset.action==="header-template"){
  const columns=[state.mode==="demo"?state.panel.sample_column:state.sample_column,...neededGates().map(g=>state.mode==="demo"?g.column:state.aliases[g.id]??g.column)];
  downloadText("flowjo-count-template.csv",columns.map(v=>'"'+v.replace(/"/g,'""')+'"').join(",")+"\r\n");
 }else if(b.dataset.action==="rerun"){invalidate();render();run();}
});
fetch("/api/panel").then(r=>{if(!r.ok)throw Error("Panel could not load.");return r.json();}).then(p=>{state.panel=p;reset();}).catch(e=>{message(e.message,true);$("next").disabled=true;});
