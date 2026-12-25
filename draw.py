# -*- coding: utf-8 -*-
"""参考视频抽卡 · MiniMax H3 Ref2VA（ComfyUI 8188）

喂一段参考视频 + 一段提示词 → 按随机种子批量出 N 条（抽卡），每条自带音轨。
既可从命令行跑，也被同目录 server.py（网页）调用。

命令行：
  C:/py/python.exe -I draw.py --ref <WORKSPACE>/path/ref.mp4 --prompt "..." --cards 4
  C:/py/python.exe -I draw.py --ref ... --prompt ... --size 768x1344 --seconds 5 --steps 8

提示词里用 <Video 1> 指参考视频（视频帧以 24fps 送进模型），如：
  "保持 <Video 1> 的动作节奏和镜头运动，人物换成……"
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
COMFY = 'http://127.0.0.1:8188'
COMFY_ROOT = r'<WORKSPACE>\ml\ComfyUI'
COMFY_INPUT = os.path.join(COMFY_ROOT, 'input')
COMFY_OUTPUT = os.path.join(COMFY_ROOT, 'output')
REF_SUBDIR = 'draw_ref'
JOB_ROOT = os.path.join(HERE, 'output')

# ---- 模型：ref2va（参考视频/图/音频）与 fl2va（文本/首尾帧）两条分支 ----
MODEL_UNET = 'minimax_h3_ref2va_pruned_w6a8.safetensors'
MODEL_UNET_FL = 'minimax_h3_fl2va_pruned_w6a8.safetensors'
MODEL_CLIP = 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors'
VAE_V = 'minimax_h3_video_vae_int8_convrot.safetensors'
VAE_A = 'minimax_h3_audio_vae_fp32.safetensors'
LORA = 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors'
LORA_FL = 'minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors'
PIH3_ADAPTERS = {
    2: 'pi_h3_1_5_2step_dwd_adapter_int8_convrot.safetensors',
    4: 'pi_h3_1_5_4step_dwd_adapter_int8_convrot.safetensors',
}

FPS = 24
MAX_REF_SECONDS = 15

SIZES = {
    '1344x768': (1344, 768),   # 横屏 16:9（原生 768p）
    '768x1344': (768, 1344),   # 竖屏 9:16
    '1024x1024': (1024, 1024), # 方形
    '1152x768': (1152, 768),   # 3:2
    '864x480': (864, 480),     # 草稿（快，~75s/张 @4步）
}

FFMPEG_CANDIDATES = [
    r'<DRIVE>\tools\ffmpeg81\ffmpeg-n8.1.2-21-gce3c09c101-win64-gpl-8.1\bin\ffmpeg.exe',
    shutil.which('ffmpeg') or '',
]

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ---------------------------------------------------------------- HTTP
def _http(method, path, payload=None, timeout=60):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(COMFY + path, data=data, headers=headers, method=method)
    with _opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def comfy_health():
    try:
        s = _http('GET', '/system_stats', timeout=8)
        return bool(s.get('system'))
    except Exception:
        return False


# ---------------------------------------------------------------- ref 视频预处理
def ffmpeg_bin():
    for p in FFMPEG_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    raise RuntimeError('找不到 ffmpeg（检查 FFMPEG_CANDIDATES）')


def align_frames(seconds):
    """帧数对齐到 17k+5（H3 合法长度），最小 5 帧。"""
    n = max(5, round(seconds * FPS))
    return n + (5 - n % 17) % 17


def prepare_ref(src, tag, max_seconds=MAX_REF_SECONDS, max_edge=1344):
    """参考视频 → 24fps / 去音轨 / 限长≤15s / 长边≤1344 的 mp4，放进 ComfyUI input/draw_ref/。

    返回 (相对 input 的路径, 绝对路径, 时长秒)。
    """
    if not os.path.isfile(src):
        raise FileNotFoundError(src)
    out_dir = os.path.join(COMFY_INPUT, REF_SUBDIR)
    os.makedirs(out_dir, exist_ok=True)
    safe_tag = re.sub(r'[^0-9A-Za-z_\-]', '_', tag)
    dst = os.path.join(out_dir, safe_tag + '_ref.mp4')
    vf = (f"scale='min({max_edge},iw)':'min({max_edge},ih)'"
          f":force_original_aspect_ratio=decrease:force_divisible_by=32,fps={FPS}")
    cmd = [ffmpeg_bin(), '-y', '-v', 'error', '-i', src, '-t', str(max_seconds),
           '-vf', vf, '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
           '-pix_fmt', 'yuv420p', '-movflags', '+faststart', dst]
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace')
    if r.returncode != 0 or not os.path.isfile(dst):
        raise RuntimeError('ffmpeg 预处理参考视频失败: ' + (r.stderr or '')[-400:])
    # 时长
    probe = subprocess.run([ffmpeg_bin().replace('ffmpeg.exe', 'ffprobe.exe'), '-v', 'error',
                            '-show_entries', 'format=duration', '-of', 'csv=p=0', dst],
                           capture_output=True, text=True, errors='replace')
    try:
        dur = float(probe.stdout.strip())
    except Exception:
        dur = float(max_seconds)
    return f'{REF_SUBDIR}/{os.path.basename(dst)}', dst, dur


def prepare_asset(src, tag, kind, idx):
    """参考图/音频/首尾帧：原样拷进 ComfyUI input/draw_ref/，返回相对 input 的路径。"""
    if not os.path.isfile(src):
        raise FileNotFoundError(src)
    out_dir = os.path.join(COMFY_INPUT, REF_SUBDIR)
    os.makedirs(out_dir, exist_ok=True)
    ext = os.path.splitext(src)[1].lower() or '.bin'
    safe_tag = re.sub(r'[^0-9A-Za-z_\-]', '_', tag)
    dst = os.path.join(out_dir, f'{safe_tag}_{kind}{idx}{ext}')
    shutil.copyfile(src, dst)
    return f'{REF_SUBDIR}/{os.path.basename(dst)}', dst


# ---------------------------------------------------------------- API 图
def build_graph(ref_file, prompt, width, height, length, steps, seed, prefix,
                use_lora=True, lora_strength=1.0, ref_image_size='match',
                ref_images=None, ref_audios=None, ref_video_audio=False,
                mode='ref2va', first_frame=None, last_frame=None,
                sparse_attn='none', sparse_keep=20.0, sparse_tau=1.0,
                sparse_sink='exact_kv_and_rows'):
    """mode='ref2va'：参考视频/图/音频；mode='fl2va'：文本 + 可选首尾帧。
    *_file / *_images / *_audios 都是 ComfyUI input 下的相对路径，可为 None。"""
    g = {}
    unet = MODEL_UNET_FL if mode == 'fl2va' else MODEL_UNET
    lora = LORA_FL if mode == 'fl2va' else LORA
    g['1'] = {'class_type': 'UNETLoader',
              'inputs': {'unet_name': unet, 'weight_dtype': 'default'}}
    g['2'] = {'class_type': 'CLIPLoader',
              'inputs': {'clip_name': MODEL_CLIP, 'type': 'minimax', 'device': 'default'}}
    g['3'] = {'class_type': 'VAELoader', 'inputs': {'vae_name': VAE_V}}
    g['4'] = {'class_type': 'VAELoader', 'inputs': {'vae_name': VAE_A}}
    if use_lora:
        g['5'] = {'class_type': 'LoraLoaderModelOnly',
                  'inputs': {'model': ['1', 0], 'lora_name': lora, 'strength_model': lora_strength}}
        model_ref = ['5', 0]
    else:
        model_ref = ['1', 0]

    if mode == 'fl2va':
        inputs = {'clip': ['2', 0], 'vae': ['3', 0], 'prompt': prompt,
                  'width': width, 'height': height, 'length': length}
        if first_frame:
            g['30'] = {'class_type': 'LoadImage', 'inputs': {'image': first_frame}}
            inputs['first_frame'] = ['30', 0]
        if last_frame:
            g['31'] = {'class_type': 'LoadImage', 'inputs': {'image': last_frame}}
            inputs['last_frame'] = ['31', 0]
        g['8'] = {'class_type': 'MiniMaxH3ImageToVideo', 'inputs': inputs}
    else:
        inputs = {'clip': ['2', 0], 'vae': ['3', 0], 'audio_vae': ['4', 0],
                  'prompt': prompt, 'width': width, 'height': height, 'length': length,
                  'ref_image_size': ref_image_size}
        if ref_file:
            g['6'] = {'class_type': 'LoadVideo', 'inputs': {'file': ref_file}}
            g['7'] = {'class_type': 'GetVideoComponents', 'inputs': {'video': ['6', 0]}}
            inputs['ref_videos.ref_video_0'] = ['7', 0]
            if ref_video_audio:
                inputs['ref_video_audios.ref_video_audio_0'] = ['7', 1]
        for i, img in enumerate(ref_images or []):
            nid = str(30 + i)
            g[nid] = {'class_type': 'LoadImage', 'inputs': {'image': img}}
            inputs[f'ref_images.ref_image_{i}'] = [nid, 0]
        for i, aud in enumerate(ref_audios or []):
            nid = str(40 + i)
            g[nid] = {'class_type': 'LoadAudio', 'inputs': {'audio': aud}}
            inputs[f'ref_audios.ref_audio_{i}'] = [nid, 0]
        g['8'] = {'class_type': 'MiniMaxH3ReferenceToVideo', 'inputs': inputs}

    g['9'] = {'class_type': 'BasicGuider', 'inputs': {'model': model_ref, 'conditioning': ['8', 0]}}
    g['10'] = {'class_type': 'BasicScheduler',
               'inputs': {'model': model_ref, 'scheduler': 'simple', 'steps': steps, 'denoise': 1.0}}
    g['11'] = {'class_type': 'KSamplerSelect', 'inputs': {'sampler_name': 'res_multistep'}}
    g['12'] = {'class_type': 'RandomNoise', 'inputs': {'noise_seed': seed}}
    g['13'] = {'class_type': 'SamplerCustomAdvanced',
               'inputs': {'noise': ['12', 0], 'guider': ['9', 0], 'sampler': ['11', 0],
                          'sigmas': ['10', 0], 'latent_image': ['8', 1]}}
    g['14'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['13', 0], 'vae': ['3', 0]}}
    g['15'] = {'class_type': 'VAEDecodeAudio', 'inputs': {'samples': ['13', 0], 'vae': ['4', 0]}}
    g['16'] = {'class_type': 'CreateVideo', 'inputs': {'images': ['14', 0], 'audio': ['15', 0], 'fps': FPS}}
    g['17'] = {'class_type': 'SaveVideo', 'inputs': {'video': ['16', 0], 'filename_prefix': prefix,
                                                      'format': 'auto', 'codec': 'auto'}}
    if sparse_attn and sparse_attn != 'none':
        if sparse_attn not in ('spark-attn', 'sol-attn'):
            raise ValueError('sparse_attn 只支持 none / spark-attn / sol-attn')
        src_model = ['5', 0] if use_lora else ['1', 0]
        scfg = {
            'model': src_model,
            'selection': sparse_attn,
            'start_percent': 0.0,
            'end_percent': 1.0,
            'dense_blocks': '0, 1',
            'min_tokens': 12288,
            'extra_tokens': 0,
            'sink_conditioning': sparse_sink,
            'verbose': False,
        }
        if sparse_attn == 'spark-attn':
            scfg['selection.keep_percent'] = float(sparse_keep)
        else:
            scfg['selection.tau'] = float(sparse_tau)
        g['20'] = {'class_type': 'BlockSparseAttention', 'inputs': scfg}
        g['9']['inputs']['model'] = ['20', 0]
        g['10']['inputs']['model'] = ['20', 0]
    return g


def build_pih3_graph(prompt, width, height, length, steps, seed, prefix,
                     first_frame=None, last_frame=None,
                     sparse_attn='spark-attn', sparse_keep=20.0):
    """pi-H3 1.5 DWD FL2VA 图：2/4 步直出像素，跳过视频 VAE 解码；依赖 ComfyUI-piFlow + 适配器。"""
    if int(steps) not in PIH3_ADAPTERS:
        raise ValueError('pi-H3 steps 只支持 2 或 4')
    adapter = PIH3_ADAPTERS[int(steps)]
    g = {
        '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': MODEL_UNET_FL, 'weight_dtype': 'default'}},
        '2': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': MODEL_CLIP, 'type': 'minimax', 'device': 'default'}},
        '3': {'class_type': 'VAELoader', 'inputs': {'vae_name': VAE_V}},
        '4': {'class_type': 'VAELoader', 'inputs': {'vae_name': VAE_A}},
        '19': {'class_type': 'MiniMaxH3SigmaShift', 'inputs': {'model': ['1', 0], 'shift_video': 12.0, 'shift_audio': 3.0}},
        '5': {'class_type': 'Load LakonLab Adapter', 'inputs': {'model': ['19', 0], 'adapter_name': adapter, 'adapter_strength': 1.0}},
    }
    model_ref = ['5', 0]
    if sparse_attn and sparse_attn != 'none':
        scfg = {
            'model': ['19', 0], 'selection': sparse_attn, 'start_percent': 0.0, 'end_percent': 1.0,
            'dense_blocks': '0, 1', 'min_tokens': 12288, 'extra_tokens': 0,
            'sink_conditioning': 'exact_kv_and_rows', 'verbose': False,
        }
        if sparse_attn == 'spark-attn':
            scfg['selection.keep_percent'] = float(sparse_keep)
        g['20'] = {'class_type': 'BlockSparseAttention', 'inputs': scfg}
        g['5']['inputs']['model'] = ['20', 0]
    inputs = {'clip': ['2', 0], 'vae': ['3', 0], 'prompt': prompt, 'width': width, 'height': height, 'length': length}
    if first_frame:
        g['30'] = {'class_type': 'LoadImage', 'inputs': {'image': first_frame}}
        inputs['first_frame'] = ['30', 0]
    if last_frame:
        g['31'] = {'class_type': 'LoadImage', 'inputs': {'image': last_frame}}
        inputs['last_frame'] = ['31', 0]
    g['8'] = {'class_type': 'MiniMaxH3ImageToVideo', 'inputs': inputs}
    g['9'] = {'class_type': 'BasicGuider', 'inputs': {'model': model_ref, 'conditioning': ['8', 0]}}
    g['7'] = {'class_type': 'KSamplerSelect', 'inputs': {'sampler_name': 'euler'}}
    g['8s'] = {'class_type': 'pi-Flow Scheduler', 'inputs': {'model': model_ref, 'steps': int(steps),
                                                             'min_raw_t': 0.0, 'max_raw_t': 1.0,
                                                             'final_step_size_scale': 0.5}}
    g['10'] = {'class_type': 'RandomNoise', 'inputs': {'noise_seed': seed}}
    g['11'] = {'class_type': 'SamplerCustomAdvanced', 'inputs': {'noise': ['10', 0], 'guider': ['9', 0],
                                                                  'sampler': ['7', 0], 'sigmas': ['8s', 0],
                                                                  'latent_image': ['8', 1]}}
    g['12'] = {'class_type': 'DWD Decode', 'inputs': {'samples': ['11', 0]}}
    g['13'] = {'class_type': 'VAEDecodeAudio', 'inputs': {'samples': ['11', 0], 'vae': ['4', 0]}}
    g['14'] = {'class_type': 'CreateVideo', 'inputs': {'images': ['12', 0], 'audio': ['13', 0], 'fps': FPS}}
    g['15'] = {'class_type': 'SaveVideo', 'inputs': {'video': ['14', 0], 'filename_prefix': prefix,
                                                      'format': 'auto', 'codec': 'auto'}}
    return g


def _collect_outputs(rec):
    """从 /history 记录里取 SaveVideo（节点 17）的产物；跳过 LoadVideo 的 input 预览项。"""
    outs = rec.get('outputs') or {}
    order = ['17'] + [k for k in outs if k != '17']
    for node_id in order:
        out = outs.get(node_id)
        if not isinstance(out, dict):
            continue
        for key in ('images', 'videos', 'gifs'):
            items = out.get(key)
            if isinstance(items, list):
                for it in items:
                    if (isinstance(it, dict) and isinstance(it.get('filename'), str)
                            and it['filename'].lower().endswith('.mp4') and it.get('type', 'output') == 'output'):
                        return it
    return None


def _file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _same_content(a, b):
    try:
        sa, sb = os.path.getsize(a), os.path.getsize(b)
        if sa <= 0 or sa != sb:
            return False
        return _file_sha256(a) == _file_sha256(b)
    except OSError:
        return False


def _move_card(src, dst):
    """同盘优先改名。源被占用时，先校验私有临时副本，保留原件。"""
    import tempfile
    def existing():
        if os.path.isfile(dst) and _same_content(src, dst):
            return {'ok': True, 'source_retained': True}
        return {'ok': False, 'error': '目标已存在且内容不同，拒绝覆盖: ' + dst}

    tmp = None
    try:
        root = os.path.normcase(os.path.realpath(COMFY_OUTPUT))
        actual = os.path.normcase(os.path.realpath(src))
        if os.path.commonpath([root, actual]) != root or not actual.endswith('.mp4'):
            return {'ok': False, 'error': '返回的视频不在输出目录或格式不符'}
        if not os.path.isfile(src) or os.path.getsize(src) == 0:
            return {'ok': False, 'error': '产物不存在或为空: ' + src}
        if os.path.lexists(dst):
            return existing()
        if os.name == 'nt':
            # Windows rename 不覆盖既有文件。shutil.move 的回退复制可能覆盖并误删。
            try:
                os.rename(src, dst)
                return {'ok': True}
            except FileExistsError:
                return existing()
            except OSError:
                pass
        # 同目录临时文件创建与发布均使用独占语义，不删除冲突目标。
        with tempfile.NamedTemporaryFile(dir=os.path.dirname(dst), suffix='.partial',
                                         prefix='.recv-', delete=False) as out:
            tmp = out.name
            with open(src, 'rb') as inp:
                shutil.copyfileobj(inp, out, 1 << 20)
        if not _same_content(src, tmp):
            return {'ok': False, 'error': '视频复制校验失败，原件已保留'}
        try:
            if os.name == 'nt':
                os.rename(tmp, dst)
                tmp = None
            else:
                os.link(tmp, dst)
        except FileExistsError:
            return existing()
        return {'ok': True, 'source_retained': True}
    except (OSError, ValueError) as exc:
        return {'ok': False, 'error': '视频归档失败: %s' % exc}
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def run_job(ref_path, prompt, cards=4, size='1344x768', seconds=5, steps=8,
            seed_base=None, lora_strength=1.0, use_lora=True, job_name=None,
            max_ref_seconds=MAX_REF_SECONDS, ref_image_size='match', timeout=3600,
            progress=None, ref_images=None, ref_audios=None, ref_video_audio=False,
            mode='ref2va', first_frame=None, last_frame=None,
            pih3_steps=0, sparse_attn='none', sparse_keep=20.0, sparse_tau=1.0,
            sparse_sink='exact_kv_and_rows'):
    """跑一次抽卡，返回 job dict。progress(dict) 可选回调。
    mode='ref2va'：ref_path 参考视频 + ref_images/ref_audios 可选；
    mode='fl2va'：first_frame/last_frame 可选（可全空 = 纯文生视频）。"""
    def emit(**kw):
        if progress:
            try:
                progress(kw)
            except Exception:
                pass

    if size in SIZES:
        width, height = SIZES[size]
    else:
        m = re.match(r'^(\d+)x(\d+)$', str(size))
        if not m:
            raise ValueError('size 格式应为 1344x768 或 SIZES 里的预设')
        width, height = int(m.group(1)), int(m.group(2))
    width = max(32, round(width / 32) * 32)
    height = max(32, round(height / 32) * 32)
    length = align_frames(float(seconds))
    seconds_real = length / FPS

    job_id = time.strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(2)
    os.makedirs(JOB_ROOT, exist_ok=True)
    job_dir = os.path.join(OUTPUT_JOB_DIR(job_name, job_id))
    os.makedirs(job_dir, exist_ok=True)
    prefix = f'video/draw/{job_id}/card'

    emit(stage='prepare_ref', job_id=job_id, job_dir=job_dir)
    ref_rel, ref_abs, ref_dur = None, '', 0.0
    if mode != 'fl2va' and ref_path:
        ref_rel, ref_abs, ref_dur = prepare_ref(ref_path, job_id, max_seconds=max_ref_seconds)
    img_rels = []
    for i, p in enumerate(ref_images or []):
        img_rels.append(prepare_asset(p, job_id, 'img', i + 1)[0])
    aud_rels = []
    for i, p in enumerate(ref_audios or []):
        aud_rels.append(prepare_asset(p, job_id, 'aud', i + 1)[0])
    ff_rel = prepare_asset(first_frame, job_id, 'first', 1)[0] if first_frame else None
    lf_rel = prepare_asset(last_frame, job_id, 'last', 1)[0] if last_frame else None

    # 种子：给了 seed_base 就连续 seed_base+i，否则每张独立随机
    if seed_base is None:
        seeds = [secrets.randbelow(2 ** 31 - 1) + 1 for _ in range(cards)]
    else:
        seeds = [int(seed_base) + i for i in range(cards)]

    if pih3_steps and mode != 'fl2va':
        raise ValueError('pih3_steps 只支持 --mode fl2va')
    meta = {
        'job_id': job_id, 'job_dir': job_dir, 'created': time.strftime('%Y-%m-%d %H:%M:%S'),
        'ref_original': os.path.abspath(ref_path) if ref_path else '', 'ref_prepared': ref_abs,
        'ref_seconds': round(ref_dur, 2),
        'ref_images': [os.path.abspath(p) for p in (ref_images or [])],
        'ref_audios': [os.path.abspath(p) for p in (ref_audios or [])],
        'ref_video_audio': bool(ref_video_audio),
        'first_frame': os.path.abspath(first_frame) if first_frame else '',
        'last_frame': os.path.abspath(last_frame) if last_frame else '',
        'mode': 'pih3-fl2va' if pih3_steps else mode,
        'prompt': prompt,
        'params': {'width': width, 'height': height, 'length': length, 'seconds': round(seconds_real, 2),
                   'steps': steps, 'use_lora': use_lora, 'lora_strength': lora_strength,
                   'ref_image_size': ref_image_size, 'fps': FPS, 'cards': cards,
                   'mode': mode, 'pih3_steps': int(pih3_steps or 0), 'sparse_attn': sparse_attn,
                   'sparse_keep': float(sparse_keep), 'sparse_tau': float(sparse_tau),
                   'sparse_sink': sparse_sink},
        'cards': [],
    }
    with open(os.path.join(job_dir, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    # 一次把全部卡片塞进队列（模型保持热加载）
    client_id = 'video-draw-' + job_id
    pending = []
    for i, seed in enumerate(seeds):
        if pih3_steps:
            g = build_pih3_graph(prompt, width, height, length, int(pih3_steps), seed,
                                 f'{prefix}_{i + 1:02d}', first_frame=ff_rel, last_frame=lf_rel,
                                 sparse_attn=sparse_attn, sparse_keep=sparse_keep)
        else:
            g = build_graph(ref_rel, prompt, width, height, length, steps, seed,
                            f'{prefix}_{i + 1:02d}', use_lora=use_lora, lora_strength=lora_strength,
                            ref_image_size=ref_image_size, ref_images=img_rels, ref_audios=aud_rels,
                            ref_video_audio=bool(ref_video_audio), mode=mode,
                            first_frame=ff_rel, last_frame=lf_rel,
                            sparse_attn=sparse_attn, sparse_keep=sparse_keep,
                            sparse_tau=sparse_tau, sparse_sink=sparse_sink)
        r = _http('POST', '/prompt', {'prompt': g, 'client_id': client_id})
        if 'prompt_id' not in r:
            raise RuntimeError(f'提交第 {i + 1} 张失败: ' + json.dumps(r, ensure_ascii=False)[:500])
        card = {'index': i + 1, 'seed': seed, 'prompt_id': r['prompt_id'], 'status': 'queued'}
        pending.append(card)
        meta['cards'].append(card)
    emit(stage='queued', job_id=job_id, job_dir=job_dir, cards=meta['cards'])
    with open(os.path.join(job_dir, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    # 轮询（按未完成数计数；终态 done/error 不再重复轮询或重复计数）
    t0 = time.time()
    unfinished = len(pending)
    while unfinished > 0 and time.time() - t0 < timeout:
        for c in pending:
            if c['status'] in ('done', 'error'):
                continue
            try:
                h = _http('GET', '/history/' + c['prompt_id'], timeout=30)
            except Exception:
                continue
            if not isinstance(h, dict):
                continue
            rec = h.get(c['prompt_id'])
            if not isinstance(rec, dict):
                continue
            st = (rec.get('status') or {}).get('status_str')
            if st == 'error':
                c['status'] = 'error'
                c['error'] = json.dumps(rec.get('status', {}), ensure_ascii=False)[:800]
                unfinished -= 1
                continue
            if st != 'success':
                continue
            item = _collect_outputs(rec)
            if not item:
                c['status'] = 'error'
                c['error'] = '输出里没有视频文件'
                unfinished -= 1
                continue
            src = os.path.join(COMFY_OUTPUT, item.get('subfolder', ''), item['filename'])
            dst = os.path.join(job_dir, f"card_{c['index']:02d}_seed_{c['seed']}.mp4")
            res = _move_card(src, dst)
            if not res.get('ok'):
                c['status'] = 'error'
                c['error'] = res.get('error') or f'move 失败: {src}'
                unfinished -= 1
                continue
            c['status'] = 'done'
            c['file'] = os.path.basename(dst)
            c['path'] = dst
            c['size'] = os.path.getsize(dst)
            if res.get('source_retained'):
                c['source_retained'] = True
            unfinished -= 1
            emit(stage='card_done', job_id=job_id, job_dir=job_dir, cards=meta['cards'],
                 elapsed=round(time.time() - t0, 1))
        if unfinished > 0:
            time.sleep(4)

    for c in pending:
        if c['status'] not in ('done', 'error'):
            c['status'] = 'timeout'
    meta['cards'] = pending
    meta['elapsed'] = round(time.time() - t0, 1)
    with open(os.path.join(job_dir, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    write_gallery(job_dir, meta)
    emit(stage='finished', job_id=job_id, job_dir=job_dir, cards=meta['cards'])
    return meta


def OUTPUT_JOB_DIR(job_name, job_id):
    if job_name:
        safe = re.sub(r'[\\/:*?"<>|\s]+', '_', job_name).strip('_') or job_id
        d = os.path.join(JOB_ROOT, f'{safe}_{job_id}')
    else:
        d = os.path.join(JOB_ROOT, job_id)
    return d


def write_gallery(job_dir, meta):
    """生成抽卡看板 index.html（本地直接打开就能对照挑片）。"""
    cards_html = []
    for c in meta.get('cards', []):
        if c.get('file'):
            cards_html.append(
                f'<div class="card"><div class="hd">#{c["index"]:02d} · seed {c["seed"]}'
                f' · {c.get("size", 0) / 1048576:.1f} MB</div>'
                f'<video src="{c["file"]}" controls loop preload="metadata"></video>'
                f'<div class="fn">{c["file"]}</div></div>')
        else:
            cards_html.append(
                f'<div class="card bad"><div class="hd">#{c["index"]:02d} · seed {c["seed"]}'
                f' · {c.get("status")}</div><pre>{str(c.get("error", ""))[:300]}</pre></div>')
    p = meta['params']
    html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>抽卡 · {meta['job_id']}</title>
<style>
body{{margin:0;background:#12151b;color:#e6ebf5;font:14px/1.5 "Segoe UI","Microsoft YaHei",sans-serif}}
header{{padding:12px 18px;border-bottom:1px solid #262c3a;background:#191d26}}
h1{{font-size:15px;margin:0 0 6px}}
.meta{{color:#8b94a7;font-size:12px}}
.prompt{{white-space:pre-wrap;background:#0f1218;border:1px solid #262c3a;border-radius:8px;padding:10px;margin:10px 18px;}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(380px,1fr));gap:12px;padding:14px 18px}}
.card{{background:#191d26;border:1px solid #262c3a;border-radius:10px;overflow:hidden}}
.card .hd{{padding:6px 10px;color:#8b94a7;font-size:12px}}
.card video{{width:100%;display:block;background:#000}}
.card .fn{{padding:5px 10px;color:#5d6678;font-size:11px;word-break:break-all}}
.card.bad{{padding:10px;color:#e0a458}}
</style></head><body>
<header><h1>参考视频抽卡 · {meta['job_id']}</h1>
<div class="meta">{p['width']}×{p['height']} · {p['seconds']}s · {p['steps']} 步 · LoRA {'on' if p['use_lora'] else 'off'} {p['lora_strength']} · {p['cards']} 张 · 耗时 {meta.get('elapsed', '?')}s<br>参考视频：{meta['ref_original']}</div></header>
<div class="prompt">{meta['prompt']}</div>
<div class="grid">{''.join(cards_html)}</div>
</body></html>"""
    with open(os.path.join(job_dir, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(html)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description='参考视频抽卡 · MiniMax H3 Ref2VA')
    ap.add_argument('--ref', default=None, help='参考视频路径（2–15s）；fl2va 模式下可省')
    ap.add_argument('--ref-image', action='append', default=[], help='参考图路径，可重复（最多 9 张）')
    ap.add_argument('--ref-audio', action='append', default=[], help='参考音频路径，可重复（最多 3 个）')
    ap.add_argument('--ref-video-audio', action='store_true', help='把参考视频的原声也作为参考音轨（成对 <Audio>）')
    ap.add_argument('--mode', default='ref2va', choices=['ref2va', 'fl2va'], help='ref2va=参考素材；fl2va=文本/首尾帧')
    ap.add_argument('--pih3-steps', type=int, default=0, choices=[0, 2, 4], help='pi-H3 1.5 DWD 加速（仅 fl2va：2/4 步直出像素，需 ComfyUI-piFlow）')
    ap.add_argument('--sparse-attn', default='none', choices=['none', 'spark-attn', 'sol-attn'], help='BlockSparseAttention 加速（spark-attn / sol-attn）')
    ap.add_argument('--sparse-keep', type=float, default=20.0, help='spark-attn 保留块百分比（默认 20）')
    ap.add_argument('--sparse-tau', type=float, default=1.0, help='sol-attn 阈值 tau（默认 1.0）')
    ap.add_argument('--sparse-sink', default='exact_kv_and_rows', choices=['exact_kv', 'exact_kv_and_rows', 'text_and_audio', 'off'], help='稀疏注意力条件行保护策略')
    ap.add_argument('--first-frame', default=None, help='fl2va 首帧图路径')
    ap.add_argument('--last-frame', default=None, help='fl2va 尾帧图路径')
    ap.add_argument('--prompt', default=None)
    ap.add_argument('--prompt-file', default=None, help='从 UTF-8 文本文件读提示词（长提示词/命令行转义麻烦时用）')
    ap.add_argument('--cards', type=int, default=4, help='抽几张（默认 4）')
    ap.add_argument('--size', default='1344x768', help='1344x768 | 768x1344 | 1024x1024 | 1152x768 | WxH')
    ap.add_argument('--seconds', type=float, default=5)
    ap.add_argument('--steps', type=int, default=8)
    ap.add_argument('--seed-base', type=int, default=None, help='不给则每张独立随机种子')
    ap.add_argument('--lora-strength', type=float, default=1.0)
    ap.add_argument('--no-lora', action='store_true')
    ap.add_argument('--job-name', default=None)
    ap.add_argument('--max-ref-seconds', type=float, default=MAX_REF_SECONDS)
    ap.add_argument('--ref-image-size', default='match', choices=['match', 'max'])
    ap.add_argument('--timeout', type=int, default=3600)
    a = ap.parse_args()
    if not a.prompt and a.prompt_file:
        with open(a.prompt_file, encoding='utf-8') as f:
            a.prompt = f.read().strip()
    if not a.prompt:
        ap.error('需要 --prompt 或 --prompt-file')
    if not comfy_health():
        print('ComfyUI 8188 没响应', file=sys.stderr)
        sys.exit(2)

    def prog(**kw):
        if kw.get('stage') == 'card_done':
            cs = kw['cards']
            nd = sum(1 for c in cs if c['status'] == 'done')
            print(f"  [{nd}/{len(cs)}] {kw['elapsed']}s", flush=True)

    meta = run_job(a.ref, a.prompt, cards=a.cards, size=a.size, seconds=a.seconds, steps=a.steps,
                   seed_base=a.seed_base, lora_strength=a.lora_strength, use_lora=not a.no_lora,
                   job_name=a.job_name, max_ref_seconds=a.max_ref_seconds,
                   ref_image_size=a.ref_image_size, timeout=a.timeout, progress=prog,
                   ref_images=a.ref_image, ref_audios=a.ref_audio,
                   ref_video_audio=a.ref_video_audio, mode=a.mode,
                   first_frame=a.first_frame, last_frame=a.last_frame,
                   pih3_steps=a.pih3_steps, sparse_attn=a.sparse_attn,
                   sparse_keep=a.sparse_keep, sparse_tau=a.sparse_tau, sparse_sink=a.sparse_sink)
    job_dir = meta.get('job_dir', '')
    print('DONE', meta['job_id'], 'elapsed', meta.get('elapsed'))
    for c in meta['cards']:
        print(' ', c['status'], c.get('file') or c.get('error', ''))
    if job_dir:
        print('目录:', job_dir)
        print('看板:', os.path.join(job_dir, 'index.html'))
    bad = [c for c in meta.get('cards', []) if c.get('status') != 'done']
    if not meta.get('cards') or bad:
        print(f'FAILED: {len(bad)}/{len(meta.get("cards", []))} card(s) not done', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
