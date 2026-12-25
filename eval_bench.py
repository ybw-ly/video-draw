# -*- coding: utf-8 -*-
"""对 bench/*.mp4 计算客观指标并生成并排对照看板。

指标：
- dur/fps/res
- sharp: 均匀抽 12 帧的 Laplacian 方差均值（越高细节越多，过高也可能是噪点）
- temp: 相邻采样帧平均绝对差（越小越稳，太小=不动）
- audio: ffmpeg volumedetect 的 mean_volume(dB)
"""
import glob
import json
import os
import re
import subprocess
import sys

import numpy as np

sys.stdout.reconfigure(encoding='utf-8')

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.join(HERE, 'bench')
FF = r'<DRIVE>\tools\ffmpeg81\ffmpeg-n8.1.2-21-gce3c09c101-win64-gpl-8.1\bin\ffmpeg.exe'
FP = FF.replace('ffmpeg.exe', 'ffprobe.exe')
LABELS = {
    'base': '基线 8步 LoRA1.0 match',
    's4': '4步',
    's12': '12步',
    'lora08': '8步 LoRA0.8',
    'shift8': '8步 shift8',
    'easy': '8步 EasyCache',
    'dmad': '8步 dmad LoRA',
    'max': '8步 ref_size=max',
}


def run(cmd, binary=False):
    r = subprocess.run(cmd, capture_output=True)
    return r.stdout if binary else r.stdout.decode('utf-8', 'replace')


def probe(path):
    out = run([FP, '-v', 'error', '-select_streams', 'v:0', '-show_entries',
               'stream=width,height,r_frame_rate,nb_frames:format=duration', '-of', 'json', path])
    j = json.loads(out)
    st = j['streams'][0]
    return int(st['width']), int(st['height']), float(j['format']['duration'])


def frames_gray(path, count=12):
    w, h, d = probe(path)
    sw, sh = 448, 256
    raw = run([FF, '-v', 'error', '-i', path, '-vf', f'fps={count}/{max(d, 0.1):.3f},scale={sw}:{sh}',
               '-f', 'rawvideo', '-pix_fmt', 'gray', '-'], binary=True)
    n = len(raw) // (sw * sh)
    return np.frombuffer(raw[:n * sw * sh], dtype=np.uint8).reshape(n, sh, sw).astype(np.float32)


def sharp_of(imgs):
    out = []
    for im in imgs:
        lap = (-4 * im[1:-1, 1:-1] + im[:-2, 1:-1] + im[2:, 1:-1] + im[1:-1, :-2] + im[1:-1, 2:])
        out.append(float(lap.var()))
    return float(np.mean(out)) if out else 0.0


def temp_of(imgs):
    if len(imgs) < 2:
        return 0.0
    return float(np.mean([np.mean(np.abs(imgs[i + 1] - imgs[i])) for i in range(len(imgs) - 1)]))


def audio_mean(path):
    r = subprocess.run([FF, '-hide_banner', '-i', path, '-af', 'volumedetect', '-f', 'null', '-'],
                       capture_output=True, text=True, errors='replace')
    m = re.search(r'mean_volume: ([-\d.]+) dB', r.stderr or '')
    return float(m.group(1)) if m else None


def main():
    state = {}
    sp = os.path.join(BENCH, 'state.json')
    if os.path.exists(sp):
        state = json.load(open(sp, encoding='utf-8'))
    rows = []
    files = sorted(glob.glob(os.path.join(BENCH, '*.mp4')))
    for p in files:
        tag = os.path.splitext(os.path.basename(p))[0]
        try:
            w, h, d = probe(p)
            imgs = frames_gray(p)
            row = {
                'tag': tag, 'label': LABELS.get(tag, tag), 'file': os.path.basename(p),
                'res': f'{w}x{h}', 'dur': round(d, 2),
                'sharp': round(sharp_of(imgs), 1), 'temp': round(temp_of(imgs), 2),
                'audio': audio_mean(p),
                'elapsed': (state.get(tag) or {}).get('elapsed'),
                'mb': round(os.path.getsize(p) / 1048576, 2),
            }
            rows.append(row)
        except Exception as e:
            print('skip', tag, e)
    rows.sort(key=lambda r: list(LABELS).index(r['tag']) if r['tag'] in LABELS else 99)
    print('%-8s %-24s %-10s %5s %8s %6s %8s %8s %6s' % ('tag', 'label', 'res', 'dur', 'sharp', 'temp', 'audio', 'elapsed', 'MB'))
    for r in rows:
        print('%-8s %-24s %-10s %5s %8s %6s %8s %8s %6s' % (
            r['tag'], r['label'], r['res'], r['dur'], r['sharp'], r['temp'],
            r['audio'], r['elapsed'], r['mb']))
    json.dump(rows, open(os.path.join(BENCH, 'metrics.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    # 看板
    cards = []
    for r in rows:
        cards.append(
            f'<div class="card"><div class="hd"><b>{r["tag"]}</b> · {r["label"]} · {r["elapsed"]}s<br>'
            f'sharp {r["sharp"]} · temp {r["temp"]} · audio {r["audio"]} dB · {r["mb"]} MB</div>'
            f'<video src="{r["file"]}" controls loop muted preload="metadata"></video>'
            f'<div class="fn">{r["file"]}</div></div>')
    html = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>MiniMax H3 参数对照</title>
<style>body{margin:0;background:#12151b;color:#e6ebf5;font:14px/1.5 "Segoe UI","Microsoft YaHei",sans-serif}
h1{padding:14px 18px;margin:0;font-size:16px;border-bottom:1px solid #262c3a}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(440px,1fr));gap:12px;padding:14px 18px}
.card{background:#191d26;border:1px solid #262c3a;border-radius:10px;overflow:hidden}
.hd{padding:8px 10px;color:#a9b3c6;font-size:12px;line-height:1.6}.hd b{color:#fff;font-size:13px}
video{width:100%;display:block;background:#000}.fn{padding:4px 10px;color:#5d6678;font-size:11px}</style></head>
<body><h1>MiniMax H3 Ref2VA 参数对照（同参考/同种子/同提示词）</h1><div class="grid">""" + ''.join(cards) + '</div></body></html>'
    out = os.path.join(BENCH, 'index.html')
    open(out, 'w', encoding='utf-8').write(html)
    print('gallery ->', out)


if __name__ == '__main__':
    main()
