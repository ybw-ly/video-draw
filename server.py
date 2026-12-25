# -*- coding: utf-8 -*-
"""参考视频抽卡 · 网页界面（端口 8782）

启动: C:/py/pythonw.exe server.py      (或 C:/py/python.exe server.py 看日志)
页面: http://127.0.0.1:8782/
"""
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import draw

HERE = os.path.dirname(os.path.abspath(__file__))
REF_INBOX = os.path.join(HERE, 'refs')
PORT = 8782
JOBS = {}
JOBS_LOCK = threading.Lock()

HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>参考视频抽卡 · MiniMax H3</title>
<style>
:root{--bg:#12151b;--panel:#191d26;--line:#262c3a;--ink:#e6ebf5;--dim:#8b94a7;--accent:#6ea8fe;--warm:#e0a458;--ok:#4fb3a3}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 "Segoe UI","Microsoft YaHei",sans-serif}
header{padding:12px 18px;border-bottom:1px solid var(--line);background:var(--panel);display:flex;gap:12px;align-items:center;flex-wrap:wrap}
header h1{font-size:15px;margin:0;font-weight:600}
.stat{color:var(--dim);font-size:12px}
main{padding:14px 18px;display:grid;grid-template-columns:minmax(320px,420px) 1fr;gap:16px;align-items:start}
@media (max-width:900px){main{grid-template-columns:1fr}}
.form{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px;display:flex;flex-direction:column;gap:10px;position:sticky;top:10px}
label{font-size:12px;color:var(--dim);display:block;margin-bottom:3px}
textarea,input[type=text],input[type=number],select{width:100%;background:#0f1218;border:1px solid var(--line);color:var(--ink);padding:8px 10px;border-radius:6px;font:inherit;outline:none}
textarea{min-height:150px;resize:vertical}
textarea:focus,input:focus,select:focus{border-color:var(--accent)}
.row{display:flex;gap:8px}.row>div{flex:1}
button{background:#27406b;border:1px solid #35578f;color:#dbe8ff;padding:9px 14px;border-radius:6px;cursor:pointer;font:inherit}
button:hover{background:#2f4d82}
button:disabled{opacity:.5;cursor:default}
button.ghost{background:#0f1218;border-color:var(--line);color:var(--ink)}
.hint{font-size:11.5px;color:#5d6678}
.filebox{border:1px dashed var(--line);border-radius:8px;padding:10px;background:#0f1218}
.filebox video{width:100%;max-height:200px;border-radius:6px;margin-top:6px;display:block;background:#000}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;overflow:hidden}
.card .hd{padding:6px 10px;color:var(--dim);font-size:12px;display:flex;justify-content:space-between}
.card video{width:100%;display:block;background:#000}
.card .fn{padding:5px 10px;color:#5d6678;font-size:11px;word-break:break-all}
.card.pending{padding:18px;text-align:center;color:var(--dim)}
.badge{display:inline-block;padding:1px 7px;border-radius:999px;font-size:11px;border:1px solid var(--line)}
.badge.ok{color:var(--ok);border-color:#2f5c55}
.badge.warn{color:var(--warm);border-color:#6b5330}
.badge.err{color:#e06c6c;border-color:#6b3030}
.promptbox{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin-bottom:12px;white-space:pre-wrap;word-break:break-word;font-size:12.5px}
a{color:var(--accent)}
</style></head><body>
<header><h1>参考视频抽卡 · MiniMax H3 Ref2VA</h1><span class="stat" id="stat">检查服务…</span>
<a href="/jobs" style="margin-left:auto;font-size:12px">历史任务</a></header>
<main>
<div class="form">
  <div><label>模式</label><select id="mode">
    <option value="ref2va">参考式 Ref2VA（参考视频 / 参考图 / 参考音频）</option>
    <option value="fl2va">首尾帧 FL2VA（图生视频 / 纯文本）</option>
  </select></div>
  <div id="refbox"><label>参考视频（2–15 秒，建议动作/构图清晰的短片）</label>
    <div class="filebox"><input type="file" id="ref" accept="video/*">
      <div class="hint" id="refhint">选一个视频，或直接粘贴本机绝对路径</div>
      <video id="refprev" controls muted playsinline style="display:none"></video>
    </div>
    <input type="text" id="refpath" placeholder="或本机绝对路径：<WORKSPACE>\...\ref.mp4" style="margin-top:6px">
    <label style="margin-top:8px"><input type="checkbox" id="refaudioflag"> 同时用参考视频的原声（占一个 &lt;Audio&gt;）</label>
    <div style="margin-top:8px"><label>参考图（可选，可多选，最多 9 张 → &lt;Picture 1..n&gt;）</label>
      <input type="file" id="refimgs" accept="image/*" multiple>
      <div class="hint" id="refimghint">不选则纯视频参考</div></div>
    <div style="margin-top:8px"><label>参考音频（可选，可多选，最多 3 个 → &lt;Audio j&gt;）</label>
      <input type="file" id="refauds" accept="audio/*,video/*" multiple>
      <div class="hint" id="refaudhint">不选则不接参考音轨</div></div>
  </div>
  <div id="flbox" style="display:none">
    <div><label>首帧图（可选，不选 = 纯文生视频）</label>
      <div class="filebox"><input type="file" id="ff" accept="image/*">
        <img id="ffprev" style="display:none;width:100%;border-radius:6px;margin-top:6px">
        <div class="hint" id="ffhint">选一张图，或填本机路径</div></div>
      <input type="text" id="ffpath" placeholder="或本机绝对路径：<WORKSPACE>\...\first.png" style="margin-top:6px"></div>
    <div style="margin-top:8px"><label>尾帧图（可选）</label>
      <div class="filebox"><input type="file" id="lf" accept="image/*">
        <img id="lfprev" style="display:none;width:100%;border-radius:6px;margin-top:6px">
        <div class="hint" id="lfhint">选一张图，或填本机路径</div></div>
      <input type="text" id="lfpath" placeholder="或本机绝对路径：<WORKSPACE>\...\last.png" style="margin-top:6px"></div>
  </div>
  <div><label>提示词（Ref2VA 用 &lt;Video 1&gt;/&lt;Picture 1&gt;/&lt;Audio 1&gt; 指代素材）</label>
    <textarea id="prompt" placeholder="例：保持 &lt;Video 1&gt; 的动作节奏和镜头运动，主角换成一名红发女剑士，雨夜街道，电影感布光……"></textarea>
    <div class="hint">Ref2VA：视频/图/音频都可以单独或同时用；FL2VA 用首帧时第一行写 For the target video, at 0.00 seconds into the target video, &lt;Picture 1&gt; is fully referenced.</div>
  </div>
  <div class="row">
    <div><label>抽几张</label><input type="number" id="cards" value="4" min="1" max="12"></div>
    <div><label>时长（秒）</label><select id="seconds"><option>5</option><option>8</option><option>10</option><option>15</option></select></div>
  </div>
  <div class="row">
    <div><label>分辨率</label><select id="size">
      <option value="1344x768">横屏 1344×768</option>
      <option value="768x1344">竖屏 768×1344</option>
      <option value="1024x1024">方形 1024×1024</option>
      <option value="1152x768">3:2 1152×768</option>
      <option value="864x480">草稿 864×480（快，~75s/张@4步）</option></select></div>
    <div><label>步数</label><input type="number" id="steps" value="8" min="1" max="50"></div>
  </div>
  <div class="row">
    <div><label>LoRA 强度</label><input type="number" id="lora" value="1.0" step="0.05" min="0" max="2"></div>
    <div><label>任务名（可空）</label><input type="text" id="name" placeholder="例如 继母-触手"></div>
  </div>
  <button id="go">开始抽卡</button>
  <div class="hint" id="msg"></div>
</div>
<div>
  <div id="result"><div class="hint">还没有任务。左边填好再点「开始抽卡」。</div></div>
</div>
</main>
<script>
const $=s=>document.querySelector(s);
let refFile=null, refPath='', curJob=null, timer=null;
let ffFile=null, lfFile=null;

function updMode(){
  const m=$('#mode').value;
  $('#refbox').style.display = m==='ref2va' ? '' : 'none';
  $('#flbox').style.display = m==='fl2va' ? '' : 'none';
}
$('#mode').onchange=updMode;
$('#refimgs').onchange=e=>{
  const n=(e.target.files||[]).length;
  $('#refimghint').textContent = n ? ('已选 '+n+' 张（按文件选择顺序 = Picture 1..n）') : '不选则纯视频参考';
};
$('#refauds').onchange=e=>{
  const n=(e.target.files||[]).length;
  $('#refaudhint').textContent = n ? ('已选 '+n+' 个（按顺序 = Audio 1..n）') : '不选则不接参考音轨';
};
$('#ff').onchange=e=>{ ffFile=e.target.files[0]||null; if(ffFile){ const u=URL.createObjectURL(ffFile); const im=$('#ffprev'); im.src=u; im.style.display='block'; $('#ffhint').textContent=ffFile.name; } };
$('#lf').onchange=e=>{ lfFile=e.target.files[0]||null; if(lfFile){ const u=URL.createObjectURL(lfFile); const im=$('#lfprev'); im.src=u; im.style.display='block'; $('#lfhint').textContent=lfFile.name; } };
async function up(file){
  const r=await fetch('/api/upload?name='+encodeURIComponent(file.name), {method:'POST', body:file});
  const j=await r.json(); if(!j.ok){ throw new Error(j.error||'上传失败'); }
  return j.path;
}

async function loadJobs(){
  try{
    const r=await fetch('/api/jobs'); const j=await r.json();
    if(j.jobs && j.jobs.length){ showJob(j.jobs[0]); }
  }catch(e){}
  fetch('/api/health').then(r=>r.json()).then(j=>{
    $('#stat').textContent = j.comfy ? 'ComfyUI 8188 在线' : '⚠ ComfyUI 8188 不在线';
  }).catch(()=>{ $('#stat').textContent='服务异常'; });
}
$('#ref').onchange=e=>{
  refFile=e.target.files[0]||null;
  if(refFile){ const u=URL.createObjectURL(refFile); const v=$('#refprev'); v.src=u; v.style.display='block';
    $('#refhint').textContent = refFile.name+' · '+(refFile.size/1048576).toFixed(1)+' MB'; refPath=''; }
};

function cardHtml(c){
  if(c.status==='done' && c.file){
    return `<div class="card"><div class="hd"><span>#${String(c.index).padStart(2,'0')} · seed ${c.seed}</span><span>${(c.size/1048576).toFixed(1)} MB</span></div>
      <video src="/j/${curJob}/${c.file}" controls loop preload="metadata"></video>
      <div class="fn">${c.file} · <a href="/j/${curJob}/${c.file}" download>下载</a></div></div>`;
  }
  const st=c.status||'queued';
  if(st==='error'||st==='timeout') return `<div class="card pending"><span class="badge err">${st}</span> #${c.index} seed ${c.seed}<br>${(c.error||'').slice(0,200)}</div>`;
  return `<div class="card pending"><span class="badge warn">${st==='queued'?'排队中':'生成中'}</span> #${c.index} · seed ${c.seed}</div>`;
}

function render(d){
  if(!d) return;
  curJob=d.job_id;
  const p=d.params||{};
  let html=`<div class="promptbox"><b>${d.job_id}</b> · ${p.width}×${p.height} · ${p.seconds}s · ${p.steps} 步 · ${p.cards} 张`
    + (d.stage?` · <span class="badge">${d.stage}</span>`:'')
    + (d.job_dir?`<br><span class="hint">${d.job_dir} · <a href="/j/${d.job_id}/index.html" target="_blank">打开看板</a></span>`:'')
    + `<br><span class="hint">参考：${(d.ref_original||'').replace(/</g,'&lt;')}`
    + ((d.ref_images||[]).length?` · 图×${d.ref_images.length}`:'')
    + ((d.ref_audios||[]).length?` · 音频×${d.ref_audios.length}`:'')
    + (d.ref_video_audio?' · 含视频原声':'')
    + (d.first_frame?` · 首帧 ${String(d.first_frame).split(/[\\/]/).pop()}`:'')
    + (d.last_frame?` · 尾帧 ${String(d.last_frame).split(/[\\/]/).pop()}`:'')
    + `</span></div>`
    + `<div class="promptbox">${(d.prompt||'').replace(/</g,'&lt;')}</div>`
    + `<div class="cards">${(d.cards||[]).map(cardHtml).join('')}</div>`;
  $('#result').innerHTML=html;
  const done=(d.cards||[]).filter(c=>c.status==='done').length, n=(d.cards||[]).length;
  if(d.stage==='finished'){ $('#msg').textContent=`完成 ${done}/${n}，耗时 ${d.elapsed||'?'}s`; $('#go').disabled=false; if(timer){clearInterval(timer);timer=null;} }
  else { $('#msg').textContent=`进行中 ${done}/${n} …`; }
}

async function poll(){
  if(!curJob) return;
  try{ const r=await fetch('/api/job/'+curJob); const d=await r.json(); if(d.job_id) render(d); }catch(e){}
}
function showJob(id){
  fetch('/api/job/'+id).then(r=>r.json()).then(d=>{ if(d.job_id){ curJob=id; render(d);
    if(d.stage!=='finished' && !timer){ timer=setInterval(poll,3000); $('#go').disabled=true; } } });
}
$('#go').onclick=async()=>{
  const prompt=$('#prompt').value.trim();
  const mode=$('#mode').value;
  if(!prompt){ alert('先填提示词'); return; }
  let path=refPath || $('#refpath').value.trim();
  const imgFiles=Array.from($('#refimgs').files||[]);
  const audFiles=Array.from($('#refauds').files||[]);
  const refVideoAudio=$('#refaudioflag').checked;
  let ffPath=$('#ffpath').value.trim();
  let lfPath=$('#lfpath').value.trim();
  if(mode==='ref2va' && !path && !refFile && !imgFiles.length && !audFiles.length){ alert('先喂一个参考视频/参考图/参考音频'); return; }
  $('#go').disabled=true; $('#msg').textContent='提交中…';
  try{
    let imgPaths=[], audPaths=[];
    if(mode==='ref2va'){
      if(!path && refFile){ $('#msg').textContent='上传参考视频…'; path=await up(refFile); }
      for(let i=0;i<imgFiles.length;i++){ $('#msg').textContent=`上传参考图 ${i+1}/${imgFiles.length}…`; imgPaths.push(await up(imgFiles[i])); }
      for(let i=0;i<audFiles.length;i++){ $('#msg').textContent=`上传参考音频 ${i+1}/${audFiles.length}…`; audPaths.push(await up(audFiles[i])); }
    }else{
      if(!ffPath && ffFile){ $('#msg').textContent='上传首帧…'; ffPath=await up(ffFile); }
      if(!lfPath && lfFile){ $('#msg').textContent='上传尾帧…'; lfPath=await up(lfFile); }
    }
    const body={mode, ref_path:mode==='ref2va'?path:'', prompt, cards:+$('#cards').value, seconds:+$('#seconds').value,
      size:$('#size').value, steps:+$('#steps').value, lora_strength:+$('#lora').value, job_name:$('#name').value.trim(),
      ref_images:imgPaths, ref_audios:audPaths, ref_video_audio:refVideoAudio,
      first_frame:ffPath, last_frame:lfPath};
    const r=await fetch('/api/run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const j=await r.json(); if(!j.ok){ throw new Error(j.error||'提交失败'); }
    curJob=j.job_id;
    if(timer) clearInterval(timer);
    timer=setInterval(poll,3000); poll();
  }catch(e){ $('#msg').textContent='✗ '+e.message; $('#go').disabled=false; }
};
loadJobs();
</script></body></html>"""


# ---------------------------------------------------------------- job state
def _snapshot(job_id):
    with JOBS_LOCK:
        st = JOBS.get(job_id)
        return json.loads(json.dumps(st)) if st else None


def _update(job_id, **kw):
    with JOBS_LOCK:
        st = JOBS.setdefault(job_id, {})
        st.update(kw)


def _run_thread(job_id, kwargs):
    def prog(**kw):
        if kw.get('stage') == 'card_done':
            with JOBS_LOCK:
                JOBS[job_id]['cards'] = kw.get('cards', [])
                JOBS[job_id]['stage'] = f"生成中 {sum(1 for c in kw['cards'] if c['status']=='done')}/{len(kw['cards'])}"
        elif kw.get('stage') == 'queued':
            with JOBS_LOCK:
                JOBS[job_id]['cards'] = kw.get('cards', [])
                JOBS[job_id]['stage'] = '排队中'
        elif kw.get('stage') == 'prepare_ref':
            with JOBS_LOCK:
                JOBS[job_id]['job_dir'] = kw.get('job_dir')
                JOBS[job_id]['stage'] = '预处理参考视频'
    try:
        meta = draw.run_job(progress=prog, **kwargs)
        _update(job_id, stage='finished', cards=meta['cards'], elapsed=meta.get('elapsed'),
                params=meta['params'], prompt=meta['prompt'], ref_original=meta['ref_original'],
                ref_images=meta.get('ref_images', []), ref_audios=meta.get('ref_audios', []),
                ref_video_audio=meta.get('ref_video_audio', False),
                first_frame=meta.get('first_frame', ''), last_frame=meta.get('last_frame', ''),
                mode=meta.get('mode', 'ref2va'))
    except Exception as e:
        _update(job_id, stage='finished', error=str(e),
                cards=[{'index': 1, 'seed': 0, 'status': 'error', 'error': str(e)}])


def _disk_jobs():
    """扫 output/*/meta.json，把磁盘上的历史任务读出来。"""
    res = []
    try:
        for name in os.listdir(draw.JOB_ROOT):
            d = os.path.join(draw.JOB_ROOT, name)
            mp = os.path.join(d, 'meta.json')
            if not os.path.isfile(mp):
                continue
            try:
                with open(mp, encoding='utf-8') as f:
                    m = json.load(f)
            except Exception:
                continue
            m.setdefault('job_dir', d)
            m['stage'] = 'finished'
            res.append(m)
    except OSError:
        pass
    res.sort(key=lambda m: m.get('job_id', ''), reverse=True)
    return res


def get_job(jid):
    st = _snapshot(jid)
    if st:
        return st
    for m in _disk_jobs():
        if m.get('job_id') == jid:
            return m
    return None


def list_jobs():
    seen = set()
    out = []
    for jid, st in sorted(JOBS.items(), key=lambda kv: kv[0], reverse=True):
        seen.add(jid)
        out.append({'job_id': jid, **{k: st.get(k) for k in ('stage', 'prompt', 'params', 'ref_original', 'elapsed')}})
    for m in _disk_jobs():
        if m['job_id'] in seen:
            continue
        out.append({'job_id': m['job_id'], **{k: m.get(k) for k in ('stage', 'prompt', 'params', 'ref_original', 'elapsed')}})
    return out[:30]


class Handler(BaseHTTPRequestHandler):
    server_version = 'VideoDraw/1.0'

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(b)

    def _bytes(self, b, ctype, code=200, extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(b)))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _serve_file(self, path, ctype):
        if not os.path.isfile(path):
            self._json({'error': 'not found'}, 404)
            return
        size = os.path.getsize(path)
        rng = self.headers.get('Range')
        if rng:
            m = re.match(r'bytes=(\d*)-(\d*)', rng)
            if m:
                a = int(m.group(1)) if m.group(1) else 0
                b = int(m.group(2)) if m.group(2) else size - 1
                b = min(b, size - 1)
                if a > b:
                    self._bytes(b'', ctype, 416)
                    return
                with open(path, 'rb') as f:
                    f.seek(a)
                    data = f.read(b - a + 1)
                self.send_response(206)
                self.send_header('Content-Type', ctype)
                self.send_header('Accept-Ranges', 'bytes')
                self.send_header('Content-Range', f'bytes {a}-{b}/{size}')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        with open(path, 'rb') as f:
            data = f.read()
        self._bytes(data, ctype, extra={'Accept-Ranges': 'bytes'})

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p = u.path
        if p == '/' or p == '/index.html':
            self._bytes(HTML.encode('utf-8'), 'text/html; charset=utf-8')
            return
        if p == '/api/health':
            ready = draw.comfy_health() is True
            self._json({'service': 'video-draw', 'ok': ready, 'comfy': ready})
            return
        if p == '/api/jobs':
            self._json({'jobs': list_jobs()})
            return
        if p.startswith('/api/job/'):
            jid = urllib.parse.unquote(p[len('/api/job/'):])
            st = get_job(jid)
            if not st:
                self._json({'error': 'no such job'}, 404)
                return
            self._json(st)
            return
        if p.startswith('/j/'):
            parts = p[3:].split('/', 1)
            jid = urllib.parse.unquote(parts[0])
            rel = urllib.parse.unquote(parts[1]) if len(parts) > 1 and parts[1] else 'index.html'
            st = get_job(jid)
            if not st or not st.get('job_dir'):
                self._json({'error': 'no such job'}, 404)
                return
            base = os.path.abspath(st['job_dir'])
            target = os.path.abspath(os.path.join(base, rel))
            if not target.startswith(base) or not os.path.isfile(target):
                self._json({'error': 'not found'}, 404)
                return
            ext = os.path.splitext(target)[1].lower()
            ctype = {'.mp4': 'video/mp4', '.html': 'text/html; charset=utf-8',
                     '.json': 'application/json; charset=utf-8'}.get(ext, 'application/octet-stream')
            self._serve_file(target, ctype)
            return
        self._json({'error': 'not found'}, 404)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        p = u.path
        if p == '/api/upload':
            n = int(self.headers.get('Content-Length') or 0)
            if n <= 0:
                self._json({'ok': False, 'error': '空文件'}, 400)
                return
            qs = urllib.parse.parse_qs(u.query)
            name = (qs.get('name') or ['ref.mp4'])[0]
            name = os.path.basename(name.replace('\\', '/')) or 'ref.mp4'
            os.makedirs(REF_INBOX, exist_ok=True)
            dst = os.path.join(REF_INBOX, time.strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(2) + '-' + name)
            with open(dst, 'wb') as f:
                left = n
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    f.write(chunk)
                    left -= len(chunk)
            self._json({'ok': True, 'path': dst})
            return
        if p == '/api/run':
            try:
                n = int(self.headers.get('Content-Length') or 0)
                body = json.loads(self.rfile.read(n).decode('utf-8'))
            except Exception as e:
                self._json({'ok': False, 'error': 'bad json: %s' % e}, 400)
                return
            prompt = (body.get('prompt') or '').strip()
            mode = body.get('mode') if body.get('mode') in ('ref2va', 'fl2va') else 'ref2va'
            ref_path = (body.get('ref_path') or '').strip()
            ref_images = [p for p in (body.get('ref_images') or []) if p]
            ref_audios = [p for p in (body.get('ref_audios') or []) if p]
            ref_video_audio = bool(body.get('ref_video_audio'))
            first_frame = (body.get('first_frame') or '').strip()
            last_frame = (body.get('last_frame') or '').strip()
            if not prompt:
                self._json({'ok': False, 'error': '需要提示词'}, 400)
                return
            if mode == 'ref2va' and not (ref_path or ref_images or ref_audios):
                self._json({'ok': False, 'error': 'Ref2VA 需要至少一个参考视频/参考图/参考音频'}, 400)
                return
            for p in [ref_path] + ref_images + ref_audios + [first_frame, last_frame]:
                if p and not os.path.isfile(p):
                    self._json({'ok': False, 'error': '文件不存在: ' + p}, 400)
                    return
            if len(ref_images) > 9 or len(ref_audios) > 3:
                self._json({'ok': False, 'error': '参考图最多 9 张、参考音频最多 3 个'}, 400)
                return
            if not draw.comfy_health():
                self._json({'ok': False, 'error': 'ComfyUI 8188 不在线'}, 503)
                return
            jid = time.strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(2)
            kwargs = dict(ref_path=ref_path or None, prompt=prompt, cards=int(body.get('cards') or 4),
                          size=body.get('size') or '1344x768', seconds=float(body.get('seconds') or 5),
                          steps=int(body.get('steps') or 8),
                          lora_strength=float(body.get('lora_strength') if body.get('lora_strength') is not None else 1.0),
                          job_name=(body.get('job_name') or None),
                          ref_images=ref_images, ref_audios=ref_audios, ref_video_audio=ref_video_audio,
                          mode=mode, first_frame=first_frame or None, last_frame=last_frame or None)
            with JOBS_LOCK:
                JOBS[jid] = {'job_id': jid, 'stage': '准备中', 'prompt': prompt,
                             'ref_original': ref_path, 'mode': mode,
                             'ref_images': ref_images, 'ref_audios': ref_audios,
                             'ref_video_audio': ref_video_audio,
                             'first_frame': first_frame, 'last_frame': last_frame,
                             'params': {'width': kwargs['size'], 'height': '', 'seconds': kwargs['seconds'],
                                        'steps': kwargs['steps'], 'cards': kwargs['cards']},
                             'cards': [{'index': i + 1, 'seed': 0, 'status': 'queued'} for i in range(kwargs['cards'])]}
            threading.Thread(target=_run_thread, args=(jid, kwargs), daemon=True).start()
            self._json({'ok': True, 'job_id': jid})
            return
        self._json({'error': 'not found'}, 404)


if __name__ == '__main__':
    import sys
    if '--once' in sys.argv:
        print('comfy online:', draw.comfy_health())
        sys.exit(0)
    print('video-draw listening on http://127.0.0.1:%d' % PORT, flush=True)
    ThreadingHTTPServer(('127.0.0.1', PORT), Handler).serve_forever()
