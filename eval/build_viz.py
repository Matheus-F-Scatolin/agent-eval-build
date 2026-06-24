#!/usr/bin/env python3
"""
Generate a self-contained HTML to INSPECT the agentic retriever (no CDN — works
offline). It embeds: the whole corpus, the compact catalog, the system prompt and
the tools (the SAME ones retriever.py uses — single source of truth), and a results
JSON (agentic_*.json). Two tabs:

  1. "Be the LLM" simulator: you see the full prompt, emit tool calls, and get the
     tool_result computed FOR REAL against the corpus (same logic as the retriever).
  2. Inspector: pick a question and see every field of the result.

Usage:
  python eval/build_viz.py [--results <file.json>]
  (no --results: uses the most recent agentic_*.json in eval/results/)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from corpus import REPO_ROOT, load_corpus
from retriever import CATALOG_PATH, SYSTEM_RULES, TOOLS, build_compact_catalog
from run_eval_set import PRICES

OUT = REPO_ROOT / "eval" / "inspector.html"
RESULTS_DIR = REPO_ROOT / "eval" / "results"

HTML_TEMPLATE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agentic Eval — Inspector</title>
<style>
:root{--bg:#0f1419;--panel:#1a2027;--panel2:#222b34;--bd:#2d3742;--fg:#d6dde6;--mut:#8a97a6;
--acc:#4ea1ff;--grn:#2ec16b;--yel:#e0b341;--red:#e5604d;--mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
header{padding:10px 16px;border-bottom:1px solid var(--bd);display:flex;gap:14px;align-items:center;background:var(--panel)}
header b{font-size:15px}
.tab{padding:6px 12px;border:1px solid var(--bd);border-radius:7px;cursor:pointer;color:var(--mut);background:none}
.tab.on{color:#fff;background:var(--acc);border-color:var(--acc)}
.muted{color:var(--mut)}
main{padding:14px 16px;max-width:1180px;margin:0 auto}
.hide{display:none}
select,input,textarea,button{font:inherit;color:var(--fg);background:var(--panel2);border:1px solid var(--bd);border-radius:6px;padding:6px 8px}
button{cursor:pointer}button:hover{border-color:var(--acc)}
textarea{width:100%;min-height:70px;font-family:var(--mono);font-size:12.5px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.card{background:var(--panel);border:1px solid var(--bd);border-radius:9px;padding:12px 14px;margin:10px 0}
.k{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.04em}
pre{white-space:pre-wrap;word-break:break-word;font-family:var(--mono);font-size:12px;margin:0;background:var(--panel2);
border:1px solid var(--bd);border-radius:7px;padding:10px;max-height:340px;overflow:auto}
.badge{padding:2px 8px;border-radius:20px;font-size:12px;font-weight:600}
.correct{background:rgba(46,193,107,.16);color:var(--grn)} .partial{background:rgba(224,179,65,.16);color:var(--yel)}
.incorrect{background:rgba(229,96,77,.16);color:var(--red)}
.msg{border:1px solid var(--bd);border-radius:8px;margin:8px 0;overflow:hidden}
.msg .h{padding:5px 10px;font-size:11px;font-weight:700;letter-spacing:.05em;text-transform:uppercase}
.msg .b{padding:10px}
.sys .h{background:#2a2140;color:#c5a3ff} .usr .h{background:#13314a;color:#8fc4ff}
.ast .h{background:#1d3326;color:#86e0a6} .tr .h{background:#3a2a1c;color:#e8be79}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
table{border-collapse:collapse;width:100%;font-size:12.5px} td,th{border:1px solid var(--bd);padding:5px 8px;text-align:left;vertical-align:top}
th{background:var(--panel2)}
.md h2,.md h3,.md h4{margin:.5em 0 .3em} .md table{margin:.4em 0} .md ul,.md ol{margin:.3em 0;padding-left:1.3em}
.md code{background:var(--panel2);padding:1px 4px;border-radius:4px;font-family:var(--mono);font-size:12px}
.li{padding:7px 9px;border:1px solid var(--bd);border-radius:7px;margin:5px 0;cursor:pointer;display:flex;gap:8px;align-items:center}
.li:hover{border-color:var(--acc)} .li.on{border-color:var(--acc);background:var(--panel2)}
.li .q{flex:1;font-size:13px} .pill{font-size:11px;color:var(--mut)}
.summary{display:flex;gap:18px;flex-wrap:wrap;align-items:center}
.big{font-size:26px;font-weight:700}
small.hint{color:var(--mut);font-size:11.5px}
a.dl{color:var(--acc);cursor:pointer;text-decoration:underline}
</style></head>
<body>
<header>
  <b>Agentic Eval</b><span class="muted" id="srcinfo"></span>
  <span style="flex:1"></span>
  <button class="tab on" id="tab-sim" onclick="setTab('sim')">Be the LLM (simulator)</button>
  <button class="tab" id="tab-res" onclick="setTab('res')">Question inspector</button>
</header>
<main>

<section id="sim">
  <div class="card">
    <div class="row">
      <label>Question:</label>
      <select id="simq" style="flex:1;min-width:320px" onchange="simStart()"></select>
      <button onclick="simReset()">reset conversation</button>
    </div>
    <small class="hint">You are the LLM. Read the prompt below, emit a tool call (or write the final answer). The tool_result comes back exactly as the model sees it. Logic identical to retriever.py (case-insensitive grep, 40-hit cap, read_doc truncated at 20k chars).</small>
  </div>

  <div class="card">
    <div class="k">Your move</div>
    <div class="row" style="margin:8px 0">
      <select id="tool" onchange="toolArgs()"></select>
      <span id="targs" class="row"></span>
      <button onclick="callTool()">call tool</button>
    </div>
    <textarea id="finalans" placeholder="...or type your message / final answer here as the LLM and click below"></textarea>
    <div class="row" style="margin-top:8px">
      <button onclick="sendFinal()">send as assistant</button>
      <button onclick="revealReal()">reveal what the real agent did</button>
    </div>
    <div id="realbox"></div>
  </div>

  <div id="transcript"></div>
</section>

<section id="res" class="hide">
  <div class="card summary" id="summary"></div>
  <div class="card">
    <div class="row">
      <input id="search" placeholder="search question..." style="flex:1;min-width:240px" oninput="renderList()">
      <select id="fcat" onchange="renderList()"></select>
      <select id="fver" onchange="renderList()">
        <option value="">all verdicts</option><option>correct</option><option>partial</option><option>incorrect</option>
      </select>
      <label class="muted">load another json: <input type="file" id="file" accept="application/json" onchange="loadFile(event)"></label>
    </div>
  </div>
  <div class="grid">
    <div><div id="list"></div></div>
    <div><div id="detail" class="card muted">Select a question on the left.</div></div>
  </div>
</section>

</main>
<script>const DATA = __DATA__;</script>
<script>
// ---------- corpus helpers (mirror retriever.py) ----------
const MAX_GREP=40, READ_CAP=20000;
const PAGE_RE=/^##\s+Page\s+(\d+)\/(\d+)\s*$/;
function splitPages(body){
  const lines=body.split('\n'); const marks=[];
  lines.forEach((l,i)=>{const m=l.match(PAGE_RE); if(m)marks.push({i,num:+m[1],total:+m[2]});});
  if(!marks.length) return [{num:1,total:1,text:body.trim()}];
  const out=[];
  for(let k=0;k<marks.length;k++){
    const s=marks[k].i+1, e=(k+1<marks.length)?marks[k+1].i:lines.length;
    out.push({num:marks[k].num,total:marks[k].total,text:lines.slice(s,e).join('\n').trim()});
  }
  return out;
}
const PAGES={}; for(const id in DATA.docs){PAGES[id]=splitPages(DATA.docs[id].body);}
function grep(pat){
  let rx; try{rx=new RegExp(pat,'i');}catch(e){return 'invalid regex: '+e.message;}
  const hits=[];
  for(const id in DATA.docs){ for(const p of PAGES[id]){ for(const ln of p.text.split('\n')){
    if(ln.trim() && rx.test(ln)){ hits.push(id+' (p'+p.num+'): '+ln.trim());
      if(hits.length>=MAX_GREP){hits.push('... [truncated at '+MAX_GREP+' hits — refine the pattern]');return hits.join('\n');}
    }}}}
  return hits.length?hits.join('\n'):'no matches';
}
function readPage(id,pg){ if(!DATA.docs[id])return 'unknown doc_id: '+id;
  for(const p of PAGES[id]) if(p.num===+pg) return '# '+id+' — page '+p.num+'/'+p.total+'\n'+p.text;
  return id+' has no page '+pg+' (pages: 1..'+PAGES[id].length+')';
}
function readDoc(id){ if(!DATA.docs[id])return 'unknown doc_id: '+id;
  let b=DATA.docs[id].body.trim();
  if(b.length>READ_CAP) b=b.slice(0,READ_CAP)+'\n\n... [truncated at '+READ_CAP+' chars — use grep/read_page]';
  return '# '+id+' (full)\n'+b;
}
function dispatch(name,args){
  if(name==='grep_corpus')return grep(args.pattern);
  if(name==='read_page')return readPage(args.doc_id,args.page);
  if(name==='read_doc')return readDoc(args.doc_id);
  return 'unknown tool';
}

// ---------- minimal markdown (offline, no CDN) ----------
function esc(s){return (s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function inline(s){return esc(s).replace(/\*\*(.+?)\*\*/g,'<b>$1</b>').replace(/`([^`]+)`/g,'<code>$1</code>');}
function md(t){
  const L=(t||'').split('\n'); let o=[],i=0;
  const isRow=s=>/^\s*\|.*\|\s*$/.test(s), isSep=s=>/^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(s)&&s.includes('-');
  while(i<L.length){ let l=L[i];
    if(isRow(l)&&i+1<L.length&&isSep(L[i+1])){
      const cells=r=>r.replace(/^\s*\|/,'').replace(/\|\s*$/,'').split('|').map(c=>c.trim());
      const head=cells(l); i+=2; let rows=[];
      while(i<L.length&&isRow(L[i])){rows.push(cells(L[i]));i++;}
      o.push('<table><tr>'+head.map(h=>'<th>'+inline(h)+'</th>').join('')+'</tr>'+
        rows.map(r=>'<tr>'+r.map(c=>'<td>'+inline(c)+'</td>').join('')+'</tr>').join('')+'</table>'); continue;
    }
    let m;
    if(m=l.match(/^(#{1,6})\s+(.*)/)){const n=Math.min(m[1].length+1,6);o.push('<h'+n+'>'+inline(m[2])+'</h'+n+'>');i++;continue;}
    if(/^\s*[-*]\s+/.test(l)){let it=[];while(i<L.length&&/^\s*[-*]\s+/.test(L[i])){it.push('<li>'+inline(L[i].replace(/^\s*[-*]\s+/,''))+'</li>');i++;}o.push('<ul>'+it.join('')+'</ul>');continue;}
    if(/^\s*\d+\.\s+/.test(l)){let it=[];while(i<L.length&&/^\s*\d+\.\s+/.test(L[i])){it.push('<li>'+inline(L[i].replace(/^\s*\d+\.\s+/,''))+'</li>');i++;}o.push('<ol>'+it.join('')+'</ol>');continue;}
    if(/^\s*>\s?/.test(l)){o.push('<blockquote>'+inline(l.replace(/^\s*>\s?/,''))+'</blockquote>');i++;continue;}
    if(l.trim()==='') {i++;continue;}
    let para=[];while(i<L.length&&L[i].trim()!==''&&!/^(#|\s*[-*]\s|\s*\d+\.\s|\s*\|)/.test(L[i])){para.push(L[i]);i++;}
    o.push('<p>'+para.map(inline).join('<br>')+'</p>');
  }
  return o.join('\n');
}

// ---------- tabs ----------
function setTab(t){document.getElementById('sim').classList.toggle('hide',t!=='sim');
  document.getElementById('res').classList.toggle('hide',t!=='res');
  document.getElementById('tab-sim').classList.toggle('on',t==='sim');
  document.getElementById('tab-res').classList.toggle('on',t==='res');}

// ---------- state ----------
let RES=DATA.results, MSGS=[], curQ=null;
function costOf(r){ if(typeof r.cost_usd==='number')return r.cost_usd;
  const P=DATA.prices||{}, c=(u,m)=>{const p=P[m];return (p&&u)?(u.in/1e6*p[0]+u.out/1e6*p[1]):0;};
  return c(r.ret_usage,RES.retriever_model)+c(r.judge_usage,RES.judge_model);}
function fmtCost(x){return '$'+(x<0.1?x.toFixed(4):x.toFixed(3));}

// ---------- simulator ----------
function fillQ(){const s=document.getElementById('simq');s.innerHTML='';
  RES.results.forEach((r,idx)=>{const o=document.createElement('option');o.value=idx;
    o.textContent='QID '+r.question_id+' · '+r.category+' · '+r.verdict;s.appendChild(o);});}
function toolList(){const s=document.getElementById('tool');s.innerHTML='';
  DATA.tools.forEach(t=>{const o=document.createElement('option');o.value=t.name;o.textContent=t.name;s.appendChild(o);});toolArgs();}
function toolArgs(){const name=document.getElementById('tool').value;const t=DATA.tools.find(x=>x.name===name);
  const box=document.getElementById('targs');box.innerHTML='';
  t.args.forEach(a=>{let el; if(a==='doc_id'){el=document.createElement('input');el.setAttribute('list','docids');el.style.width='320px';}
    else el=document.createElement('input');
    el.id='arg_'+a;el.placeholder=a;el.style.width=(a==='pattern')?'380px':(a==='page'?'70px':'200px');box.appendChild(el);});}
function simStart(){const idx=document.getElementById('simq').value;curQ=RES.results[idx];simReset();}
function simReset(){ if(!curQ)curQ=RES.results[0];
  const user=(curQ.subject?('[Subject in scope: '+curQ.subject+']\n\n'):'')+curQ.question;
  MSGS=[{role:'sys',label:'SYSTEM — rules',body:DATA.systemRules},
        {role:'sys',label:'SYSTEM — catalog (compact, cached)',body:DATA.catalog},
        {role:'usr',label:'USER',body:user}];
  document.getElementById('realbox').innerHTML='';document.getElementById('finalans').value='';render();}
function callTool(){const name=document.getElementById('tool').value;const t=DATA.tools.find(x=>x.name===name);
  const args={};t.args.forEach(a=>args[a]=document.getElementById('arg_'+a).value);
  const label=name+'('+t.args.map(a=>args[a]).filter(Boolean).join(', ')+')';
  const out=dispatch(name,args);
  MSGS.push({role:'ast',label:'ASSISTANT → tool_use',body:label});
  MSGS.push({role:'tr',label:'TOOL_RESULT (what the LLM sees)',body:out});render();}
function sendFinal(){const v=document.getElementById('finalans').value.trim();if(!v)return;
  MSGS.push({role:'ast',label:'ASSISTANT (your message)',body:v});document.getElementById('finalans').value='';render();}
function revealReal(){const r=curQ;document.getElementById('realbox').innerHTML=
  '<div class="card" style="margin-top:10px"><div class="k">Real agent · <span class="badge '+r.verdict+'">'+r.verdict+
  '</span> · '+r.tool_calls+' tool calls · '+fmtCost(costOf(r))+'</div><div class="md" style="margin-top:6px">'+md(r.answer)+
  '</div><div class="k" style="margin-top:8px">Judge verdict</div><div>'+esc(r.reason)+'</div></div>';}
function render(){let h='';
  MSGS.forEach(m=>{const cls=m.role;
    if(m.role==='sys'){h+='<details class="msg sys"><summary class="h" style="cursor:pointer">'+m.label+'</summary><div class="b"><pre>'+esc(m.body)+'</pre></div></details>';}
    else{h+='<div class="msg '+cls+'"><div class="h">'+m.label+'</div><div class="b"><pre>'+esc(m.body)+'</pre></div></div>';}});
  document.getElementById('transcript').innerHTML=h;}

// ---------- results inspector ----------
function fillCats(){const s=document.getElementById('fcat');s.innerHTML='<option value="">all categories</option>';
  [...new Set(RES.results.map(r=>r.category))].sort().forEach(c=>{const o=document.createElement('option');o.value=c;o.textContent=c;s.appendChild(o);});}
function summary(){const c=RES.counts||{};const by=RES.by_category||{};
  let cats=Object.keys(by).sort().map(k=>'<tr><td>'+k+'</td><td>'+Math.round(by[k].score*100)+'%</td><td>'+by[k].n+'</td></tr>').join('');
  document.getElementById('summary').innerHTML=
   '<div><div class="k">Score</div><div class="big">'+Math.round((RES.score||0)*100)+'%</div></div>'+
   '<div><div class="k">Verdicts</div><div><span class="badge correct">'+(c.correct||0)+' correct</span> '+
   '<span class="badge partial">'+(c.partial||0)+' partial</span> <span class="badge incorrect">'+(c.incorrect||0)+' incorrect</span></div>'+
   '<div class="muted" style="margin-top:4px">n='+RES.n+' · retriever '+(RES.retriever_model||'?')+' · judge '+(RES.judge_model||'?')+
   (RES.cost_usd?(' · ~$'+RES.cost_usd):'')+'</div></div>'+
   '<div style="flex:1;min-width:260px"><div class="k">By category</div><table><tr><th>category</th><th>score</th><th>n</th></tr>'+cats+'</table></div>';}
let selIdx=null;
function renderList(){const q=document.getElementById('search').value.toLowerCase();
  const fc=document.getElementById('fcat').value, fv=document.getElementById('fver').value;
  let h='';RES.results.forEach((r,idx)=>{
    if(fc&&r.category!==fc)return; if(fv&&r.verdict!==fv)return;
    if(q&&!(r.question||'').toLowerCase().includes(q))return;
    h+='<div class="li '+(idx===selIdx?'on':'')+'" onclick="showDetail('+idx+')"><span class="badge '+r.verdict+'">'+r.verdict[0].toUpperCase()+'</span>'+
       '<span class="q">'+esc(r.question)+'</span><span class="pill">QID '+r.question_id+' · '+r.category+' · '+fmtCost(costOf(r))+'</span></div>';});
  document.getElementById('list').innerHTML=h||'<div class="muted">nothing found</div>';}
function showDetail(idx){selIdx=idx;renderList();const r=RES.results[idx];
  const u=(x)=>x?('in='+x.in+' out='+x.out):'—';
  document.getElementById('detail').classList.remove('muted');
  document.getElementById('detail').innerHTML=
    '<div class="row" style="justify-content:space-between"><div><span class="k">QID '+r.question_id+'</span> · '+r.category+
    ' · '+r.data_type+' · subject '+(r.subject||'—')+'</div><span class="badge '+r.verdict+'">'+r.verdict+'</span></div>'+
    '<h3 style="margin:.4em 0">'+esc(r.question)+'</h3>'+
    '<div class="k">Expected (ground truth)</div><div class="md">'+md(r.expected)+'</div>'+
    '<div class="k" style="margin-top:10px">Answer (agent)</div><div class="md">'+md(r.answer)+'</div>'+
    '<div class="k" style="margin-top:10px">Judge verdict</div><div>'+esc(r.reason)+'</div>'+
    (r.cited_doc ? '<div class="k" style="margin-top:10px">Cited source (ground truth) · recall</div><div>'+esc(r.cited_doc)+' p'+JSON.stringify(r.cited_pages||[])+' · read doc: <b>'+(r.doc_hit?'yes':'no')+'</b> · read cited page: <b>'+(r.page_hit?'yes':'no')+'</b></div>' : '')+
    '<div class="muted" style="margin-top:10px;font-size:12px">tool calls: '+r.tool_calls+
    ' · tokens retriever '+u(r.ret_usage)+' · judge '+u(r.judge_usage)+' · cost '+fmtCost(costOf(r))+'</div>';}

function loadFile(ev){const f=ev.target.files[0];if(!f)return;const rd=new FileReader();
  rd.onload=()=>{try{RES=JSON.parse(rd.result);initAll();document.getElementById('srcinfo').textContent='· '+f.name;}
  catch(e){alert('invalid JSON: '+e.message);}};rd.readAsText(f);}

function initAll(){fillQ();fillCats();summary();renderList();simReset();}
// docids datalist
const dl=document.createElement('datalist');dl.id='docids';
Object.keys(DATA.docs).sort().forEach(id=>{const o=document.createElement('option');o.value=id;dl.appendChild(o);});
document.body.appendChild(dl);
document.getElementById('srcinfo').textContent='· '+(DATA.resultsName||'');
toolList();initAll();
</script>
</body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate the agentic retriever inspector HTML.")
    ap.add_argument("--results", default=None, help="Results JSON; default = most recent agentic_*.json.")
    ap.add_argument("--out", default=None, help="Output HTML path (default: inspector.html).")
    args = ap.parse_args()

    if args.results:
        res_path = Path(args.results)
    else:
        # prefer the full eval set (answerable + negatives) over the negatives-only run
        cands = sorted(RESULTS_DIR.glob("agentic_evalset_*.json")) or sorted(RESULTS_DIR.glob("agentic_*.json"))
        if not cands:
            print("error: no agentic_*.json in eval/results/ (run run_eval_set.py first).", file=sys.stderr)
            return 2
        res_path = cands[-1]
    results = json.loads(res_path.read_text(encoding="utf-8"))

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    docs = {d.doc_id: {"title": d.title, "as_of": d.as_of, "source_format": d.source_format,
                       "pages_total": d.pages_total, "body": d.body} for d in load_corpus()}
    tools = [{"name": t["name"], "args": list(t["input_schema"]["properties"].keys())} for t in TOOLS]

    data = {
        "systemRules": SYSTEM_RULES,
        "catalog": build_compact_catalog(catalog),
        "tools": tools,
        "docs": docs,
        "results": results,
        "prices": PRICES,
        "resultsName": res_path.name,
    }
    outp = Path(args.out) if args.out else OUT
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    outp.write_text(HTML_TEMPLATE.replace("__DATA__", blob), encoding="utf-8")
    size_mb = outp.stat().st_size / 1e6
    print(f"OK -> {outp}  ({size_mb:.2f} MB, results source: {res_path.name})")
    print(f"Open in a browser: file://{outp.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
