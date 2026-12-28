"""Render a private offline worksheet. Only human judgments and notes are editable."""

import argparse
import hashlib
import json
from pathlib import Path

from audit_gold_evidence import audit
from export_gold_evidence import protect


def payload(report, worksheet):
    checked = audit(report, worksheet)
    records = checked["records"]
    columns = [k for k in records[0] if k not in ("record", "issues")]
    sources = {}
    for entry in report["sources"]:
        src = entry["source"]
        if any(
            hashlib.sha256(src[f"{kind}_text"].encode()).hexdigest() != src[f"{kind}_hash"]
            for kind in ("raw", "clean")
        ):
            raise ValueError("Source text mismatch")
        key = protect(src["source_id"]), str(src["source_version"])
        if key in sources:
            raise ValueError("Duplicate source")
        sources[key] = dict(raw=src["raw_text"], clean=src["clean_text"])
    groups = {}
    for index, row in enumerate(records):
        source = row["source_id"], row["source_version"]
        key = (*source, row["task_id"], row["model"], row["model_revision"], row["output_sha256"])
        groups.setdefault(key, dict(**sources[source], indices=[]))["indices"].append(index)
    return dict(
        sha=checked["worksheet_sha256"], columns=columns, groups=list(groups.values()), rows=records
    )


HTML = r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>菜谱字段复核</title>
<style>
*{box-sizing:border-box}body{margin:auto;padding:16px;max-width:1450px;font:16px/1.55 system-ui;background:#f3f6f4;color:#20332e;overflow-wrap:anywhere}
h2,h3,p{margin:6px 0}button,select,textarea{padding:7px;border:1px solid #8caaa0;border-radius:6px;font:inherit;max-width:100%;background:white;color:inherit}
button{cursor:pointer}#export{background:#15644f;color:white}main{display:grid;grid-template-columns:1fr 1.1fr;gap:14px;margin-top:12px}
section,article{background:white;border-radius:10px;padding:14px;margin-bottom:10px}
#text{white-space:pre-wrap}#left{position:sticky;top:8px;max-height:95vh;overflow:auto}
small{display:block;color:#47665b}textarea{width:100%;margin-top:6px}aside{background:#fff4d8;padding:10px;border-radius:8px}
nav{display:flex;align-items:center;gap:8px;flex-wrap:wrap}#jump{flex:1}blockquote{margin:7px 0;padding:8px;border-left:3px solid #469a80;background:#eef7f2}
@media(max-width:760px){main{display:block}#left{position:relative;max-height:42vh;top:auto}}
</style>
<h2>菜谱字段复核</h2>
<p>对照原文逐项判断。选“需修改”或“不确定”时，请在备注写明理由和建议。可以留空，导出时会保留所有行。仅记录意见，不签署、不入库、不上传。</p>
<nav><button id="prev">上一组</button><select id="jump" aria-label="答案分组"></select><button id="next">下一组</button><button id="export">导出 CSV</button></nav>
<p id="count"></p><small id="storage">进度仅存本浏览器，关闭前请导出 CSV 备份。</small>
<main><section id="left"><select id="version" aria-label="正文版本"><option value="raw">来源原文</option><option value="clean">清洗全文</option></select><small id="meta"></small><div id="text"></div></section>
<div><aside id="hint"></aside><div id="fields"></div></div></main>
<script type="application/json" id="payload">__DATA__</script>
<script>
"use strict";
const el=id=>document.getElementById(id);
const {sha,columns,rows,groups}=JSON.parse(el("payload").textContent);
const key="t10-review-v1/"+sha,choices=["","正确","需修改","不确定"];
const names={ingredient_entities:"食材名称",quantity_units:"用量和单位",durations:"时长（秒）",critical_edges:"先后依赖",continuous_groups:"连续操作"};
let pos=0;
function warn(){el("storage").textContent="浏览器存储不可用或记录损坏，请及时导出 CSV。";}
try{
 const saved=JSON.parse(localStorage.getItem(key));
 if(saved!==null){
  if(!Array.isArray(saved)||saved.length!==rows.length||!saved.every(x=>Array.isArray(x)&&x.length===2&&choices.includes(x[0])&&typeof x[1]==="string"))throw Error();
  rows.forEach((r,i)=>{[r.人工判断,r.备注]=saved[i];});
 }
}catch{warn();}
function add(box,tag,text){const node=document.createElement(tag);node.textContent=text;box.append(node);return node;}
function count(){
 const done=rows.filter(r=>r.人工判断).length,missing=rows.filter(r=>["需修改","不确定"].includes(r.人工判断)&&!r.备注.trim()).length;
 const ids=groups[pos].indices;
 el("count").textContent="本组已判断 "+ids.filter(i=>rows[i].人工判断).length+" / "+ids.length+"　全部 "+done+" / "+rows.length+"　争议待补备注 "+missing;
}
function update(){
 count();try{localStorage.setItem(key,JSON.stringify(rows.map(r=>[r.人工判断,r.备注])));}catch{warn();}
}
function source(){el("text").textContent=groups[pos][el("version").value].split("\n").map((s,i)=>(i+1)+"  "+s).join("\n");el("left").scrollTop=0;}
function show(index){
 pos=index;const g=groups[pos],first=rows[g.indices[0]];
 el("jump").selectedIndex=pos;el("prev").disabled=pos===0;el("next").disabled=pos===groups.length-1;
 el("meta").textContent=first.source_id+" · 版本 "+first.source_version+" · 答案 "+first.output_sha256.slice(0,12);
 el("hint").textContent=[first.同名多版本==="是"?"同名多版本，请按本组原文核对。":"",first.依赖核对,first.T09状态==="review_required"?"存在待复核提示，注意步骤顺序。":""].filter(Boolean).join(" ")||"请逐项核对，自动检查无法代替人工判断。";
 source();count();const box=el("fields");box.replaceChildren();
 for(const i of g.indices){
  const r=rows[i],card=add(box,"article","");
  add(card,"small","表格第 "+r.record+" 行 · "+r.field_path);
  add(card,"h3",names[r.metric]+" · "+r.对象+" · "+(r.候选值||"未给出"));
  if(r.候选状态||r.估计原因)add(card,"small",[r.候选状态,r.估计原因].filter(Boolean).join(" · "));
  const quotes=JSON.parse(r.证据原文),lines=JSON.parse(r.原文行号从一开始);
  if(!quotes.length)add(card,"p","没有直接引用，请对照全文。");
  quotes.forEach((q,j)=>add(card,"blockquote","原文第 "+lines[j]+" 行　"+q));
  if(r.T09该字段提示)add(card,"aside","待核对："+r.T09该字段提示);
  const select=add(card,"select","");select.setAttribute("aria-label","人工判断 "+r.field_path);
  choices.forEach(x=>{add(select,"option",x||"未填写").value=x;});select.value=r.人工判断;
  select.onchange=()=>{r.人工判断=select.value;update();};
  const note=add(card,"textarea","");note.placeholder="备注或修改建议";note.rows=2;note.value=r.备注;note.oninput=()=>{r.备注=note.value;update();};
 }
 window.scrollTo(0,0);
}
function csv(){
 const quote=s=>'"'+s.replaceAll('"','""')+'"';
 const safe=s=>/^[\s\x00-\x1f\ufeff]*[=+@-]/u.test(s.normalize("NFKC"))||/^[\t\r\n]/.test(s)?"'"+s:s;
 return "\ufeff"+[columns,...rows.map(r=>columns.map(k=>k==="备注"?safe(r[k]):r[k]))].map(a=>a.map(quote).join(",")).join("\r\n")+"\r\n";
}
el("export").onclick=()=>{
 const url=URL.createObjectURL(new Blob([csv()],{type:"text/csv;charset=utf-8"}));
 const link=document.createElement("a");link.href=url;link.download="t10-evidence-"+sha.slice(0,10)+"-review.csv";link.click();setTimeout(()=>URL.revokeObjectURL(url),1500);
};
groups.forEach((g,i)=>{const r=rows[g.indices[0]];add(el("jump"),"option",(i+1)+" · "+r.菜名+" · 版本 "+r.source_version+" · "+r.model);});
el("jump").onchange=e=>show(e.target.selectedIndex);el("version").onchange=source;
el("prev").onclick=()=>show(pos-1);el("next").onclick=()=>show(pos+1);show(0);
</script></html>"""


def render(report, worksheet):
    data = json.dumps(payload(report, worksheet), ensure_ascii=False, allow_nan=False).replace(
        "<", r"\u003c"
    )
    return HTML.replace("__DATA__", data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("report", "worksheet", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    html = render(json.loads(args.report.read_bytes()), args.worksheet)
    with args.output.open("x", encoding="utf8") as stream:
        stream.write(html)
