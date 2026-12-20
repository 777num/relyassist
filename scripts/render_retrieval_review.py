"""Build a self-contained rank browser from the audited ablation run. No new search."""

import json
import re

from relyassist.config import ROOT
from relyassist.ingestion import sha256
from relyassist.retrieval import Retriever, applicable

DOCS = ROOT / "docs"
DATA = ROOT / "data"
MODES = ["original", "expanded_global", "expanded_scoped", "expanded_context"]


def collect():
    report = json.loads((DOCS / "evidence/rag-ablation.json").read_text(encoding="utf-8"))
    engine = Retriever(DATA / "corpus", DATA / "corpus/unused", embedding_provider="tfidf")
    if any(report["corpus_sha256"][k] != engine.stats()["fingerprint"] for k in MODES[1:]):
        raise ValueError("Corpus changed. Rebuild the ablation report first.")
    chunks = {c.id: c for c in engine.chunks}
    links = {}
    cases = []

    def source(key):
        c = chunks[key]
        if not re.fullmatch(
            r"https://github\.com/[\w.-]+/[\w.-]+/blob/[a-f0-9]{40}/[^?#]+\?plain=1#L\d+-L\d+",
            c.source_url,
        ):
            raise ValueError(f"Missing pinned source anchor: {key}")
        links[key] = [c.heading or c.title, c.path, c.source_url]
        return key

    for suite, group in report["sets"].items():
        raw = (DATA / "eval" / group["file"]).read_text(encoding="utf-8")
        if sha256(raw) != group["sha256"]:
            raise ValueError("Question set changed. Rebuild the report first.")
        records = [json.loads(line) for line in raw.splitlines() if line.strip()]
        for q, row in zip(records, group["cases"], strict=True):
            if q["id"] != row["id"]:
                raise ValueError("Question sequence changed")
            package, version = q.get("package", "langgraph"), q["version"]
            gold = q.get("evidence") or [dict(q, snapshot_id="langgraph-docs-ba020fb8")]
            targets = []
            for idx, target in enumerate(gold):
                valid = [
                    c.id
                    for c in engine.chunks
                    if c.path == target["path"]
                    and c.snapshot_id == target["snapshot_id"]
                    and target["quote"] in c.text
                    and applicable(c, package, version)
                ]
                targets.append([source(valid[0]), target["quote"]])
                for mode in MODES:
                    hits = row["top5"][mode]
                    actual = next((i for i, key in enumerate(hits, 1) if key in valid), None)
                    if actual != row["ranks"][mode][idx] or len(hits) > 5:
                        raise ValueError(f"Inconsistent rank for {q['id']}")
            cases.append(
                dict(
                    id=q["id"],
                    question=q["query"],
                    suite=suite,
                    targets=targets,
                    package=package,
                    version=version,
                    ranks=row["ranks"],
                    eligible=row["eligible"],
                    hits={k: [source(key) for key in row["top5"][k]] for k in MODES},
                )
            )
    return dict(cases=cases, links=links)


PAGE = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RelyAssist · 检索复盘</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f2f5f6;color:#162e38;font:15px/1.55 system-ui,"Microsoft YaHei",sans-serif}
header{background:#16363e;color:white}header>div,main{max-width:1190px;margin:auto;padding:24px}
header>div,.flex{display:flex;align-items:center;flex-wrap:wrap;gap:12px;justify-content:space-between}
h1,h2,h3,p{margin:0}h1{font-size:23px}header small{color:#b6dedb;letter-spacing:1px}
h2{font-size:21px;margin-top:12px;line-height:1.55}h3{font-size:16px}small,.sub,footer{font-size:13px;color:#586e77}
main{display:grid;grid-template-columns:265px minmax(0,1fr);gap:20px;align-items:start}
article,aside,section{display:grid;gap:14px;min-width:0}aside,section{background:white;border:1px solid #dce5e8;padding:18px;border-radius:14px}
select,input,button{min-width:0;max-width:100%;font:inherit;color:inherit;border:1px solid #cbd9de;border-radius:8px;background:white;padding:8px}
button,select{cursor:pointer}button:hover{background:#eef7f6}button[aria-current=true]{background:#175e5d;color:white;border-color:#175e5d}
button:disabled{opacity:.4;cursor:default}#list{display:grid;grid-template-columns:repeat(3,1fr);gap:6px}
#list button{font:600 14px/1.45 ui-monospace,monospace;padding:7px 0}#list button.miss{box-shadow:inset 0 -3px #d68b35}
.comparison{display:grid;grid-template-columns:1fr 1fr;gap:14px}section{align-content:start}
a{color:#136565;text-underline-offset:3px;overflow-wrap:anywhere}a:hover{color:#0e4142}
.tag{font-weight:600;font-size:13px;color:#145d5a;background:#e3f3ef;border-radius:6px;padding:3px 8px}
.bad{color:#91420d;background:#fff0db}.target{border-left:3px solid #89bdb4;padding:2px 0 2px 14px;overflow-wrap:anywhere}
blockquote{margin:7px 0;font:14px/1.6 ui-monospace,monospace}.hit{padding:10px;display:flex;gap:10px;border-radius:8px;border:1px solid #e1e9ec;align-items:baseline}
.hit b{font:600 14px monospace;color:#62767d}.hit>div{min-width:0}.hit a{font-weight:600;font-size:14px}
.hit small{display:block;word-break:break-all;margin-top:5px;font-size:12px}.found{background:#eaf7f3;border-color:#b5ded4}
footer{padding:2px 4px 12px}#status{line-height:1.9}#detail{min-height:76px}
@media(max-width:820px){main{grid-template-columns:1fr}#list{grid-template-columns:repeat(auto-fit,minmax(54px,1fr))}main,header>div{padding:14px}aside,section{padding:14px}}
@media(max-width:580px){.comparison{grid-template-columns:1fr}h2{font-size:18px}}
</style>
<header><div><h1>RelyAssist　检索复盘</h1><small>离线实验　 /　 逐题核对来源</small></div></header>
<main><aside><h3>选择问题</h3>
<select id="suite" aria-label="评测集"><option value="">全部问题</option><option value="legacy">原有题集</option><option value="holdout">LangGraph 1.x 新题</option></select>
<select id="filter" aria-label="筛选条件"><option value="all">所有结果</option><option value="miss">新方案未找全</option><option value="none">新方案全部漏检</option><option value="old">原语料未覆盖</option><option value="change">两方案名次不同</option></select>
<input id="term" type="search" placeholder="搜索题号、问题、版本" aria-label="关键词">
<small id="count"></small><nav id="list" aria-label="问题列表"></nav>
<small>橙色下划线表示新方案在前五条中未找全目标证据。</small>
<h3>当前筛选内找全的题数</h3><div id="status"></div>
<small>找全要求每条目标原文都在前五条中。题目和证据由 AI 编写，仍需人工审核。</small></aside>
<article><section><div class="flex"><label>对照组　<select id="mode"><option value="expanded_global">扩库 · 全局统计</option><option value="expanded_scoped">扩库 · 版本内统计</option><option value="original">原语料 · 全局统计</option></select></label>
<div><button id="prev">上一题</button> <button id="next">下一题</button></div></div>
<div id="detail" aria-live="polite"></div></section>
<div id="panels" class="comparison"></div><section id="gold"></section>
<footer>检索以快照、文件路径和原文子串同时匹配为准，名次取首次命中。未覆盖表示语料缺少符合版本的目标证据，漏检表示已有证据未进入前五。命中不代表模型回答正确。页面读取本地实验记录，点击来源才会打开 GitHub 固定提交。　<a href="evidence/rag-ablation.json">实验记录</a></footer>
</article></main>
<script>
'use strict';
const {cases,links}=__DATA__;
const $=id=>document.getElementById(id), current='expanded_context';
const titles={expanded_global:'扩库 · 全局统计',expanded_scoped:'扩库 · 版本内统计',original:'原语料 · 全局统计',expanded_context:'新方案 · 版本内统计与上下文'};
const complete=(c,m)=>c.ranks[m].every(Boolean);
const node=(tag,txt,cls='')=>{const e=document.createElement(tag);e.className=cls;e.textContent=txt;return e};
function link(id,label){const a=node('a',label);a.href=links[id][2];a.target='_blank';a.rel='noopener noreferrer';return a}
let selected=location.hash.slice(1)||'E15', visible=[];
function panel(c,m){
 const box=node('section','');box.append(node('h3',titles[m]));
 const info=node('div','');c.ranks[m].forEach((rank,i)=>info.append(node('span','证据 '+(i+1)+' · '+(rank?'第 '+rank+' 名':c.eligible[m]?'前五漏检':'未覆盖'),rank?'tag':'tag bad'), ' '));
 box.append(info);
 c.hits[m].forEach((key,i)=>{
  const [title,path]=links[key], match=c.ranks[m].includes(i+1);
  const row=node('div','','hit'+(match?' found':'')), body=node('div','');
  body.append(link(key,title),node('small',path));row.append(node('b',String(i+1).padStart(2,'0')),body);box.append(row)
 });
 if(!c.hits[m].length)box.append(node('p','没有可展示的结果。','sub'));
 return box
}
function render(){
 const mode=$('mode').value,filter=$('filter').value,t=$('term').value.trim().toLowerCase();
 visible=cases.filter(c=>(!$('suite').value||c.suite===$('suite').value)&&
   [c.id,c.question,c.version].join(' ').toLowerCase().includes(t)&&
   ({all:true,miss:!complete(c,current),none:!c.ranks[current].some(Boolean),old:!c.eligible.original,
     change:JSON.stringify(c.ranks[mode])!==JSON.stringify(c.ranks[current])})[filter]);
 const c=visible.find(x=>x.id===selected)||visible[0];selected=c?.id;
 const i=visible.indexOf(c);$('prev').disabled=i<=0;$('next').disabled=i<0||i>=visible.length-1;
 for(const id of ['list','status','detail','panels','gold'])$(id).replaceChildren();
 $('count').textContent=visible.length+' / '+cases.length+' 题';
 for(const m of [mode,current])$('status').append(node('div',titles[m],'sub'),node('strong',visible.filter(x=>complete(x,m)).length+' / '+visible.length));
 $('gold').hidden=!c;$('gold').style.display=c?'':'none';
 if(!c){$('detail').textContent='没有匹配的问题，请调整筛选条件。';return}
 visible.forEach(x=>{const b=node('button',x.id,complete(x,current)?'':'miss');b.title=x.question;b.setAttribute('aria-current',String(x===c));b.onclick=()=>pick(x);$('list').append(b)});
 $('detail').append(node('span',[c.id,c.package,c.version||'未指定版本'].join('　·　'),'tag'),node('h2',c.question));
 $('panels').append(panel(c,mode),panel(c,current));$('gold').append(node('h3','目标证据'));
 c.targets.forEach(([key,quote],j)=>{const box=node('div','','target');box.append(node('strong','证据 '+(j+1)),node('blockquote',quote),link(key,links[key][1]+' ↗'));$('gold').append(box)})
}
function pick(c){if(c){selected=c.id;render()}}
$('prev').onclick=()=>pick(visible[visible.findIndex(c=>c.id===selected)-1]);
$('next').onclick=()=>pick(visible[visible.findIndex(c=>c.id===selected)+1]);
for(const id of ['mode','suite','filter','term'])$(id).oninput=render;
render();
</script></html>"""


if __name__ == "__main__":
    payload = json.dumps(collect(), ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    (DOCS / "retrieval-review.html").write_text(PAGE.replace("__DATA__", payload), encoding="utf-8")
