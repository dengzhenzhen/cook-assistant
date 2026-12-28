"""Create a standalone review worksheet without modifying App training labels."""

import argparse
import hashlib
import json
from pathlib import Path

from audit_app_dependencies import audit
from pack_app_sft import unique
from run_app_sft import _file_sha, dataset
from score_app_smoke import indexed

LABELS = {"train": "训练集 · 教师", "validation": "验证集 · 教师", "adapter": "验证集 · 模型预测"}


def worksheet(data, evaluation):
    report = audit(data, evaluation)
    train, val = dataset(data)
    predictions = indexed(evaluation / "adapter.jsonl")
    if (
        _file_sha(evaluation / "adapter.jsonl") != report["adapter_sha256"]
        or _file_sha(data / "manifest.json") != report["binding"]["training"]["manifest"]
    ):
        raise ValueError("Inputs changed during review")
    items = []
    for side, label in LABELS.items():
        for item in report[side]["review"]:
            row = (train if side == "train" else val)[item["line"] - 1]
            receipt = row["receipt"]
            if receipt != item["receipt"]:
                raise ValueError("Receipt mismatch")
            raw = (
                predictions[receipt]["prediction"]
                if side == "adapter"
                else row["messages"][-1]["content"]
            )
            tasks = json.loads(raw, object_pairs_hook=unique)["tasks"]
            names = {task["id"]: task.get("name", "未命名") for task in tasks}
            groups = []
            for group in item["components"]:
                groups.append(
                    [
                        dict(
                            id=t["id"],
                            name=names[t["id"]],
                            seconds=t.get("duration_seconds", "未知"),
                            deps=[f"{names[d]}（{d}）" for d in t.get("dependencies", [])],
                        )
                        for t in tasks
                        if t["id"] in group
                    ]
                )
            items.append(
                dict(
                    key=f"{side}/{receipt}",
                    label=label,
                    line=item["line"],
                    name=row["name"],
                    source=row["messages"][-2]["content"],
                    groups=groups,
                    parsed=item["app_parse"],
                )
            )
    return dict(
        scope="dependency_review_only_v1",
        binding=report["binding"],
        predictions=report["adapter_sha256"],
        items=items,
    )


HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>菜谱依赖复核</title><style>
body{font:16px/1.6 system-ui;margin:2em auto;padding:0 1em;max-width:1100px;color:#20332e;background:#f4f6f4;overflow-wrap:anywhere}
button,select,input,textarea{font:inherit;padding:.35em;margin:.2em;max-width:100%;box-sizing:border-box}
main{display:grid;grid-template-columns:1fr 1fr;gap:1em}section{background:white;padding:1em;border-radius:12px}
#source{white-space:pre-wrap}h2,h3{margin:.3em 0}small{color:#49635a;display:block}
textarea{width:100%}li{margin-bottom:.6em} @media(max-width:700px){main{display:block}}
</style><h2>菜谱依赖复核</h2>
<p>看右边各组能否独立操作。若某组必须等另一组完成，选“漏依赖”，在备注写明哪一步应等待哪一步。这里只记录意见，不修改训练数据，也不计入金标准。</p>
<button id="prev">上一条</button><select id="jump" aria-label="选择菜谱"></select><button id="next">下一条</button> <span id="count"></span>
<h3 id="title"></h3><main><section><b>菜谱原文</b><p id="source"></p></section><section><b id="status"></b><div id="groups"></div></section></main>
<label>判断<select id="choice"><option value="">未填写</option><option>漏依赖</option><option>正常并行</option><option>需复核</option></select></label>
<textarea id="note" placeholder="备注，例如：炒肉前要先切肉" maxlength="2000" rows="2"></textarea>
<p>关闭或刷新前请导出进度。导入将替换当前页面中的记录。</p>
<button id="save">导出进度 JSON</button><label>导入进度<input type="file" id="load" accept=".json"></label>
<p role="status" id="msg"></p>
<script type="application/json" id="payload">PAYLOAD</script>
<script>
"use strict";
const el=id=>document.getElementById(id), data=JSON.parse(el("payload").textContent);
const {items,scope,version}=data;
let pos=0, entries=items.map(r=>({key:r.key,choice:"",note:""}));
function add(parent,tag,text){const n=document.createElement(tag); n.textContent=text; parent.append(n); return n;}
items.forEach((r,i)=>add(el("jump"),"option",(i+1)+" · "+r.label+" · "+r.name));
function count(){el("count").textContent="已判断 "+entries.filter(e=>e.choice).length+" / "+items.length;}
function show(i){
 pos=i; const r=items[i]; el("jump").selectedIndex=i;
 el("prev").disabled=i===0;el("next").disabled=i===items.length-1;
 el("title").textContent=r.label+" · 第 "+r.line+" 行 · "+r.name;
 el("source").textContent=r.source; el("status").textContent="步骤依赖 · App 解析"+(r.parsed?"通过":"失败");
 const box=el("groups");box.replaceChildren();
 r.groups.forEach((g,j)=>{
 add(box,"h3","第 "+(j+1)+" 组");const list=add(box,"ol","");
 g.forEach(t=>{const li=add(list,"li",t.name+" · "+t.seconds+" 秒");
 add(li,"small","原 ID "+t.id);add(li,"small","前置步骤："+(t.deps.join("、")||"无"));});});
 el("choice").value=entries[i].choice;el("note").value=entries[i].note;count();
}
el("prev").onclick=()=>show(pos-1);el("next").onclick=()=>show(pos+1);
el("jump").onchange=e=>show(e.target.selectedIndex);
el("choice").onchange=e=>{entries[pos].choice=e.target.value;count();};
el("note").oninput=e=>{entries[pos].note=e.target.value;};
el("save").onclick=()=>{
 const url=URL.createObjectURL(new Blob([JSON.stringify({scope,version,entries},null,2)],{type:"application/json"}));
 const a=document.createElement("a");a.href=url;a.download="dependency-review-"+version.slice(0,10)+".json";a.click();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
};
function validate(p){
 if(p.scope!==scope||p.version!==version||!Array.isArray(p.entries)||p.entries.length!==items.length)throw Error();
 return p.entries.map((e,i)=>{
 if(e.key!==items[i].key||!["","漏依赖","正常并行","需复核"].includes(e.choice)||typeof e.note!=="string"||e.note.length>2000)throw Error();
 return {key:e.key,choice:e.choice,note:e.note};
 });
}
el("load").onchange=async e=>{
 const file=e.target.files[0];if(!file)return;
 try{if(file.size>2000000)throw Error();const incoming=validate(JSON.parse(await file.text()));
 entries=incoming;show(0);el("msg").textContent="已导入进度。";
 }catch{el("msg").textContent="导入失败，文件格式、版本或样本不符。原进度已保留。";}
 e.target.value="";
};
show(0);
</script></html>"""


def render(payload):
    if not payload["items"]:
        raise ValueError("No review rows")
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
    version = hashlib.sha256(raw.encode()).hexdigest()
    safe = json.dumps(dict(payload, version=version), ensure_ascii=False, allow_nan=False).replace(
        "<", r"\u003c"
    )
    return HTML.replace("PAYLOAD", safe)


def write(output, payload):
    html = render(payload)
    with output.open("x", encoding="utf8") as stream:
        stream.write(html)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("data", "evaluation", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    write(args.output, worksheet(args.data, args.evaluation))
