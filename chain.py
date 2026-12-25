# -*- coding: utf-8 -*-
"""末帧续接（MiniMax H3 FL2VA）：拿一段源视频 + 每段一条提示词 → 逐段 5s 接下去 → 拼成一条长片。

做法：ffmpeg 取上一段最后一帧 → 作为下一段 FL2VA 的 first_frame，逐段串行提交 ComfyUI。
（与 s3_extend.py 同套路，但通用化：任意源视频、任意条数、断点续跑、自动拼接。）

用法：
  C:/py/python.exe -I chain.py --src <WORKSPACE>\\path\\src.mp4 --prompts-file prompts.txt --job-name 我的续接
  prompts.txt：一行一段提示词（# 开头注释行忽略），每行对应接一段（默认 5s）
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import draw  # noqa: E402

CHAIN_ROOT = os.path.join(HERE, 'output')


def ffmpeg_run(args):
    r = subprocess.run([draw.ffmpeg_bin()] + args, capture_output=True, text=True, errors='replace')
    if r.returncode != 0:
        raise RuntimeError('ffmpeg 失败: ' + (r.stderr or '')[-500:])
    return r


def last_frame(video_path, out_png):
    # 取最后一帧（-sseof 定位到尾部再取 1 帧，写同文件名更新）
    ffmpeg_run(['-y', '-v', 'error', '-sseof', '-0.3', '-i', video_path,
                '-update', '1', '-frames:v', '1', out_png])
    if not os.path.isfile(out_png):
        raise RuntimeError('抽末帧失败: ' + video_path)


def concat(parts, out_mp4, work_dir):
    lst = os.path.join(work_dir, 'concat.txt')
    with open(lst, 'w', encoding='utf-8') as f:
        for p in parts:
            f.write("file '%s'\n" % os.path.abspath(p).replace('\\', '/'))
    ffmpeg_run(['-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', lst,
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '18', '-pix_fmt', 'yuv420p',
                '-c:a', 'aac', '-ar', '44100', '-b:a', '192k', '-movflags', '+faststart', out_mp4])


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description='MiniMax H3 FL2VA 末帧续接')
    ap.add_argument('--src', required=True, help='源视频路径')
    ap.add_argument('--prompts-file', required=True, help='每行一条提示词的 UTF-8 文本（对应每段续接）')
    ap.add_argument('--seconds', type=float, default=5)
    ap.add_argument('--size', default='1344x768')
    ap.add_argument('--steps', type=int, default=8)
    ap.add_argument('--lora-strength', type=float, default=1.0)
    ap.add_argument('--seed-base', type=int, default=None)
    ap.add_argument('--job-name', default=None)
    ap.add_argument('--timeout', type=int, default=3600, help='单段超时秒')
    a = ap.parse_args()

    if not os.path.isfile(a.src):
        ap.error('源视频不存在: ' + a.src)
    with open(a.prompts_file, encoding='utf-8') as f:
        prompts = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith('#')]
    if not prompts:
        ap.error('提示词文件是空的')
    if not draw.comfy_health():
        print('ComfyUI 8188 没响应', file=sys.stderr)
        sys.exit(2)

    chain_id = time.strftime('%Y%m%d-%H%M%S')
    name = (a.job_name or 'chain').replace('/', '_')
    chain_dir = os.path.join(CHAIN_ROOT, f'{name}_{chain_id}')
    os.makedirs(chain_dir, exist_ok=True)
    manifest_path = os.path.join(chain_dir, 'manifest.json')
    manifest = {'chain_id': chain_id, 'src': os.path.abspath(a.src), 'segments': [],
                'params': {'seconds': a.seconds, 'size': a.size, 'steps': a.steps,
                           'lora_strength': a.lora_strength}, 'prompts': prompts}
    if os.path.exists(manifest_path):
        manifest = json.load(open(manifest_path, encoding='utf-8'))
    # 断点续跑：已完成的段直接复用
    done = {s['index']: s for s in manifest['segments'] if s.get('status') == 'done' and os.path.isfile(s.get('file', ''))}

    cur_video = os.path.abspath(a.src)
    for i, prompt in enumerate(prompts, 1):
        if i in done:
            cur_video = done[i]['file']
            print('[seg %d] 复用 %s' % (i, os.path.basename(cur_video)), flush=True)
            continue
        frame_png = os.path.join(chain_dir, f'seg{i:02d}_first.png')
        last_frame(cur_video, frame_png)
        print('[seg %d] 提交 FL2VA first_frame=%s' % (i, os.path.basename(frame_png)), flush=True)
        seed = None if a.seed_base is None else a.seed_base + i - 1
        meta = draw.run_job(None, prompt, cards=1, size=a.size, seconds=a.seconds, steps=a.steps,
                            seed_base=seed, lora_strength=a.lora_strength, mode='fl2va',
                            first_frame=frame_png, timeout=a.timeout,
                            job_name=f'{name}_{chain_id}_seg{i:02d}',
                            progress=lambda **kw: print('   ', kw.get('stage'), flush=True) if kw.get('stage') in ('queued', 'card_done') else None)
        c = meta['cards'][0]
        if c.get('status') != 'done':
            manifest['segments'].append({'index': i, 'status': c.get('status'), 'error': c.get('error', '')})
            json.dump(manifest, open(manifest_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            print('seg %d 失败: %s' % (i, c.get('error')), flush=True)
            sys.exit(1)
        seg_copy = os.path.join(chain_dir, f'seg{i:02d}.mp4')
        import shutil
        shutil.copyfile(c['path'], seg_copy)
        manifest['segments'].append({'index': i, 'status': 'done', 'file': seg_copy,
                                     'prompt': prompt, 'job_dir': meta.get('job_dir'),
                                     'elapsed': c.get('elapsed') or meta.get('elapsed')})
        json.dump(manifest, open(manifest_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        cur_video = seg_copy
        print('[seg %d] done → %s' % (i, seg_copy), flush=True)

    parts = [os.path.abspath(a.src)] + [done[i]['file'] if i in done else
                                        next(s['file'] for s in manifest['segments'] if s['index'] == i and s['status'] == 'done')
                                        for i in range(1, len(prompts) + 1)]
    out_mp4 = os.path.join(chain_dir, 'chain_final.mp4')
    concat(parts, out_mp4, chain_dir)
    manifest['final'] = out_mp4
    json.dump(manifest, open(manifest_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('CHAIN DONE ->', out_mp4, flush=True)


if __name__ == '__main__':
    main()
