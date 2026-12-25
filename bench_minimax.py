# -*- coding: utf-8 -*-
"""MiniMax H3 Ref2VA 参数对照基准（固定参考视频 + 固定种子 + 固定提示词）。

基线（8 步 / LoRA 1.0 / match / 默认 shift / 无 EasyCache）来自
test-ref2va_20261219-065947-a04a 的 card_01_seed_259681198.mp4，不重跑。

用法: C:/py/python.exe -I bench_minimax.py [tag ...]
  tag 不给 = 跑全部未完成的
断点续跑：bench/state.json 记录每个 tag 状态。
"""
import glob
import json
import os
import shutil
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')

BASE = 'http://127.0.0.1:8188'
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'bench')
COMFY_OUT = r'<WORKSPACE>\ml\ComfyUI\output\bench'
COMFY_IN = r'<WORKSPACE>\ml\ComfyUI\input'
STATE = os.path.join(OUT, 'state.json')
LOG = os.path.join(OUT, 'log.tsv')

REF = 'draw_ref/20261219-065947-a04a_ref.mp4'
PROMPT = '保持 <Video 1> 的镜头运动和构图，把主体换成一位穿黑色礼服的红发女性在霓虹雨夜街道行走，电影感实拍，浅景深，细节清晰。'
SEED = 259681198
W, H, LEN = 1344, 768, 124
BASE_MP4 = r'<WORKSPACE>\agentworkplace3\video-draw\output\test-ref2va_20261219-065947-a04a\card_01_seed_259681198.mp4'

UNET = 'minimax_h3_ref2va_pruned_w6a8.safetensors'
CLIP = 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors'
VAE_V = 'minimax_h3_video_vae_int8_convrot.safetensors'
VAE_A = 'minimax_h3_audio_vae_fp32.safetensors'
LORA_REF = 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors'

# tag -> 参数；只有和基线不同的才写
VARIANTS = [
    ('s4',     dict(steps=4)),
    ('s12',    dict(steps=12)),
    ('lora08', dict(steps=8, lora_strength=0.8)),
    ('shift8', dict(steps=8, shift_video=8.0)),
    ('easy',   dict(steps=8, easycache=True)),
    ('dmad',   dict(steps=8, lora='dmad_minimax_h3_4step_full_critic_comfyui.safetensors')),
    ('max',    dict(steps=8, ref_image_size='max')),
]


def http(path, payload=None, timeout=60):
    if payload is None:
        return json.loads(urllib.request.urlopen(BASE + path, timeout=timeout).read().decode())
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode())


def build(tag, p):
    steps = p.get('steps', 8)
    lora = p.get('lora', LORA_REF)
    lora_strength = p.get('lora_strength', 1.0)
    shift_video = p.get('shift_video')
    easycache = p.get('easycache', False)
    ref_image_size = p.get('ref_image_size', 'match')
    prefix = 'bench/' + tag

    g = {}
    g['1'] = {'class_type': 'UNETLoader', 'inputs': {'unet_name': UNET, 'weight_dtype': 'default'}}
    g['2'] = {'class_type': 'CLIPLoader', 'inputs': {'clip_name': CLIP, 'type': 'minimax', 'device': 'default'}}
    g['3'] = {'class_type': 'VAELoader', 'inputs': {'vae_name': VAE_V}}
    g['4'] = {'class_type': 'VAELoader', 'inputs': {'vae_name': VAE_A}}
    g['5'] = {'class_type': 'LoraLoaderModelOnly',
              'inputs': {'model': ['1', 0], 'lora_name': lora, 'strength_model': lora_strength}}
    model_ref = ['5', 0]
    nid = 20
    if shift_video is not None:
        g['21'] = {'class_type': 'MiniMaxH3SigmaShift',
                   'inputs': {'model': model_ref, 'shift_video': shift_video, 'shift_audio': 3.0}}
        model_ref = ['21', 0]
    if easycache:
        g['22'] = {'class_type': 'EasyCache',
                   'inputs': {'model': model_ref, 'reuse_threshold': 0.2, 'start_percent': 0.15,
                              'end_percent': 0.95, 'verbose': False}}
        model_ref = ['22', 0]
    g['6'] = {'class_type': 'LoadVideo', 'inputs': {'file': REF}}
    g['7'] = {'class_type': 'GetVideoComponents', 'inputs': {'video': ['6', 0]}}
    g['8'] = {'class_type': 'MiniMaxH3ReferenceToVideo',
              'inputs': {'clip': ['2', 0], 'vae': ['3', 0], 'audio_vae': ['4', 0], 'prompt': PROMPT,
                         'width': W, 'height': H, 'length': LEN, 'ref_image_size': ref_image_size,
                         'ref_videos.ref_video_0': ['7', 0]}}
    g['9'] = {'class_type': 'BasicGuider', 'inputs': {'model': model_ref, 'conditioning': ['8', 0]}}
    g['10'] = {'class_type': 'BasicScheduler',
               'inputs': {'model': model_ref, 'scheduler': 'simple', 'steps': steps, 'denoise': 1.0}}
    g['11'] = {'class_type': 'KSamplerSelect', 'inputs': {'sampler_name': 'res_multistep'}}
    g['12'] = {'class_type': 'RandomNoise', 'inputs': {'noise_seed': SEED}}
    g['13'] = {'class_type': 'SamplerCustomAdvanced',
               'inputs': {'noise': ['12', 0], 'guider': ['9', 0], 'sampler': ['11', 0],
                          'sigmas': ['10', 0], 'latent_image': ['8', 1]}}
    g['14'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['13', 0], 'vae': ['3', 0]}}
    g['15'] = {'class_type': 'VAEDecodeAudio', 'inputs': {'samples': ['13', 0], 'vae': ['4', 0]}}
    g['16'] = {'class_type': 'CreateVideo', 'inputs': {'images': ['14', 0], 'audio': ['15', 0], 'fps': 24}}
    g['17'] = {'class_type': 'SaveVideo', 'inputs': {'video': ['16', 0], 'filename_prefix': prefix,
                                                     'format': 'auto', 'codec': 'auto'}}
    return g


def collect_files(rec):
    files = []
    outs = rec.get('outputs') or {}
    order = ['17'] + [k for k in outs if k != '17']
    for nid in order:
        v = outs.get(nid)
        if not isinstance(v, dict):
            continue
        for k in ('images', 'gifs', 'videos', 'audio'):
            for i in v.get(k, []):
                if isinstance(i, dict) and i.get('filename') and i.get('type', 'output') == 'output' and i['filename'].lower().endswith(('.mp4', '.webm', '.mkv')):
                    files.append((i.get('subfolder', ''), i['filename']))
    return files


def wait_comfy(timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            http('/system_stats', timeout=5)
            return True
        except Exception:
            print('ComfyUI 8188 down, waiting... %.0fs' % (time.time() - t0), flush=True)
            time.sleep(10)
    return False


def _in_queue(pid):
    q = http('/queue')
    for it in q.get('queue_running', []) + q.get('queue_pending', []):
        if len(it) > 1 and it[1] == pid:
            return True
    return False


def run_variant(tag, params, state):
    g = build(tag, params)
    attempt = 0
    while True:
        attempt += 1
        try:
            r = http('/prompt', {'prompt': g, 'client_id': 'bench_minimax'})
        except Exception as e:
            print('[%s] submit connection error %r, wait and retry' % (tag, e), flush=True)
            wait_comfy()
            if attempt >= 8:
                raise
            continue
        if 'prompt_id' not in r:
            raise RuntimeError('submit failed: ' + json.dumps(r, ensure_ascii=False)[:800])
        pid = r['prompt_id']
        t0 = time.time()
        print('[%s] submitted %s (attempt %d)' % (tag, pid, attempt), flush=True)
        gone_streak = 0
        while True:
            try:
                h = http('/history/' + pid)
            except Exception as e:
                print('[%s] poll connection error %r' % (tag, e), flush=True)
                wait_comfy()
                h = {}
            if h:
                rec = list(h.values())[0]
                st = (rec.get('status') or {}).get('status_str')
                elapsed = time.time() - t0
                files = collect_files(rec)
                print('[%s] %s in %.0fs files=%s' % (tag, st, elapsed, files), flush=True)
                if st != 'success' or not files:
                    return {'status': st or 'unknown', 'elapsed': round(elapsed, 1), 'error': str(rec.get('status'))[:800]}
                final = None
                for sub, f in files:
                    cand = os.path.join(COMFY_OUT, f)  # COMFY_OUT 已含 bench 子目录
                    if os.path.exists(cand):
                        dst = os.path.join(OUT, tag + '.mp4')
                        shutil.move(cand, dst)
                        final = dst
                        break
                return {'status': 'success', 'elapsed': round(elapsed, 1), 'file': final,
                        'params': params, 'prompt_id': pid}
            # 不在历史里也不在队列里 = 被清队列/取消了/重启了 → 重提（最多 5 次）
            try:
                inq = _in_queue(pid)
            except Exception:
                inq = True
            if not inq:
                gone_streak += 1
                if gone_streak >= 2:
                    print('[%s] job %s vanished from queue, resubmit' % (tag, pid), flush=True)
                    if attempt >= 6:
                        return {'status': 'vanished', 'params': params}
                    break
            else:
                gone_streak = 0
            time.sleep(4)


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(COMFY_OUT, exist_ok=True)
    state = json.load(open(STATE, encoding='utf-8')) if os.path.exists(STATE) else {}
    want = sys.argv[1:]
    # 基线：复用已有测试卡
    if 'base' not in state and os.path.exists(BASE_MP4):
        dst = os.path.join(OUT, 'base.mp4')
        if not os.path.exists(dst):
            shutil.copyfile(BASE_MP4, dst)
        state['base'] = {'status': 'success', 'elapsed': 502.0, 'file': dst, 'params': {}}
        json.dump(state, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if not os.path.exists(LOG):
        with open(LOG, 'w', encoding='utf-8') as f:
            f.write('tag\tstatus\telapsed\tparams\tfile\n')
    for tag, params in VARIANTS:
        if want and tag not in want:
            continue
        if not wait_comfy():
            print('ComfyUI never came back', flush=True)
            return
        if state.get(tag, {}).get('status') == 'success' and os.path.exists(state[tag].get('file') or ''):
            print('[%s] already done, skip' % tag, flush=True)
            continue
        res = None
        for retry in range(3):
            try:
                res = run_variant(tag, params, state)
                break
            except Exception as e:  # noqa
                print('[%s] EXC %r (retry %d)' % (tag, e, retry + 1), flush=True)
                wait_comfy()
                time.sleep(5)
        if res is None:
            res = {'status': 'error', 'error': 'exhausted retries', 'params': params}
        state[tag] = res
        json.dump(state, open(STATE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write('%s\t%s\t%s\t%s\t%s\n' % (tag, res.get('status'), res.get('elapsed'), json.dumps(res.get('params'), ensure_ascii=False), res.get('file')))
    print('BENCH DONE', flush=True)


if __name__ == '__main__':
    main()
