# -*- coding: utf-8 -*-
"""生成「参考视频抽卡 · MiniMax H3 Ref2VA」ComfyUI GUI 工作流 JSON 并部署到 workflows 目录。

纯一次性构建脚本；改工作流后重跑即可。GUI 版与 draw.py 的 API 图一一对应。
"""
import json
import os
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_LOCAL = os.path.join(HERE, 'workflows', '参考视频抽卡-MiniMaxH3-Ref2VA.json')
OUT_COMFY = r'<WORKSPACE>\ml\ComfyUI\user\default\workflows\视频-参考视频抽卡-MiniMaxH3-Ref2VA.json'

DEFAULT_PROMPT = ("保持 <Video 1> 的动作节奏、镜头运动和构图，把主体换成……；"
                  "电影感实拍质感，自然布光，细节清晰。")

nodes = []
links = []


def add_node(nid, ntype, pos, size, inputs=None, outputs=None, widgets=None, widgets_named=None,
             title=None, props=None, order=None):
    n = {
        'id': nid, 'type': ntype, 'pos': pos, 'size': size, 'flags': {}, 'order': order if order is not None else nid,
        'mode': 0,
        'inputs': inputs or [], 'outputs': outputs or [],
        'properties': props or {'cnr_id': 'comfy-core', 'ver': '0.49.0', 'Node name for S&R': ntype},
    }
    if title:
        n['title'] = title
    if widgets is not None:
        n['widgets_values'] = widgets
    if widgets_named is not None:
        n['widgets_values_named'] = widgets_named
    nodes.append(n)
    return n


def inp(name, typ, link=None, widget=None, shape=None, label=None):
    d = {'name': name, 'type': typ}
    if widget:
        d['widget'] = {'name': widget}
    if shape is not None:
        d['shape'] = shape
    if label:
        d['label'] = label
    d['link'] = link
    return d


def out(name, typ, links=None):
    return {'name': name, 'type': typ, 'links': links or []}


def link(lid, src, src_slot, dst, dst_slot, typ):
    links.append([lid, src, src_slot, dst, dst_slot, typ])
    for n in nodes:
        if n['id'] == src:
            n['outputs'][src_slot]['links'].append(lid)
        if n['id'] == dst:
            n['inputs'][dst_slot]['link'] = lid


# ---- 模型 ----
add_node(1, 'UNETLoader', [-820, -40], [360, 82],
         outputs=[out('MODEL', 'MODEL')],
         widgets=['minimax_h3_ref2va_pruned_w6a8.safetensors', 'default'],
         widgets_named={'unet_name': 'minimax_h3_ref2va_pruned_w6a8.safetensors', 'weight_dtype': 'default'})
add_node(2, 'CLIPLoader', [-820, 90], [360, 106],
         outputs=[out('CLIP', 'CLIP')],
         widgets=['qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors', 'minimax', 'default'],
         widgets_named={'clip_name': 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors', 'type': 'minimax', 'device': 'default'})
add_node(3, 'VAELoader', [-820, 240], [360, 58],
         outputs=[out('VAE', 'VAE')],
         widgets=['minimax_h3_video_vae_int8_convrot.safetensors'],
         widgets_named={'vae_name': 'minimax_h3_video_vae_int8_convrot.safetensors'})
add_node(4, 'VAELoader', [-820, 330], [360, 58],
         outputs=[out('VAE', 'VAE')],
         widgets=['minimax_h3_audio_vae_fp32.safetensors'],
         widgets_named={'vae_name': 'minimax_h3_audio_vae_fp32.safetensors'},
         title='Audio VAE')
add_node(5, 'LoraLoaderModelOnly', [-820, 430], [420, 82],
         inputs=[inp('model', 'MODEL')],
         outputs=[out('MODEL', 'MODEL')],
         widgets=['minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors', 1],
         widgets_named={'lora_name': 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors', 'strength_model': 1},
         title='Ref2V Turbo LoRA (4step)')

# ---- 参考视频 ----
add_node(6, 'LoadVideo', [-820, 560], [360, 300],
         outputs=[out('VIDEO', 'VIDEO')],
         widgets=['s3_up_src.mp4'], widgets_named={'file': 's3_up_src.mp4'},
         title='参考视频（放 ComfyUI input/draw_ref/ 下）')
add_node(7, 'GetVideoComponents', [-420, 560], [270, 136],
         inputs=[inp('video', 'VIDEO')],
         outputs=[out('images', 'IMAGE'), out('audio', 'AUDIO'), out('fps', 'FLOAT'),
                  out('bit_depth', 'COMBO'), out('color_space', 'COMBO')])

# ---- 条件 / 采样 ----
add_node(8, 'MiniMaxH3ReferenceToVideo', [-60, -120], [460, 420],
         inputs=[inp('clip', 'CLIP'), inp('vae', 'VAE'), inp('audio_vae', 'VAE'),
                 inp('ref_images.ref_image_0', 'IMAGE', shape=7, label='ref_image_0'),
                 inp('ref_videos.ref_video_0', 'IMAGE', shape=7, label='ref_video_0'),
                 inp('ref_video_audios.ref_video_audio_0', 'AUDIO', shape=7, label='ref_video_audio_0'),
                 inp('ref_audios.ref_audio_0', 'AUDIO', shape=7, label='ref_audio_0')],
         outputs=[out('positive', 'CONDITIONING'), out('LATENT', 'LATENT')],
         widgets=[DEFAULT_PROMPT, 1344, 768, 124, 'match'],
         widgets_named={'prompt': DEFAULT_PROMPT, 'width': 1344, 'height': 768, 'length': 124,
                        'ref_image_size': 'match'})
add_node(9, 'BasicGuider', [460, 40], [300, 60],
         inputs=[inp('model', 'MODEL'), inp('conditioning', 'CONDITIONING')],
         outputs=[out('GUIDER', 'GUIDER')])
add_node(10, 'BasicScheduler', [460, 130], [300, 106],
         inputs=[inp('model', 'MODEL')],
         outputs=[out('SIGMAS', 'SIGMAS')],
         widgets=['simple', 8, 1], widgets_named={'scheduler': 'simple', 'steps': 8, 'denoise': 1},
         title='Scheduler（步数：LoRA 4step 建议 8）')
add_node(11, 'KSamplerSelect', [460, 270], [300, 58],
         outputs=[out('SAMPLER', 'SAMPLER')],
         widgets=['res_multistep'], widgets_named={'sampler_name': 'res_multistep'})
add_node(12, 'RandomNoise', [460, 360], [300, 82],
         outputs=[out('NOISE', 'NOISE')],
         widgets=[123456789, 'randomize'], widgets_named={'noise_seed': 123456789, 'control_after_generate': 'randomize'})
add_node(13, 'SamplerCustomAdvanced', [800, 120], [260, 150],
         inputs=[inp('noise', 'NOISE'), inp('guider', 'GUIDER'), inp('sampler', 'SAMPLER'),
                 inp('sigmas', 'SIGMAS'), inp('latent_image', 'LATENT')],
         outputs=[out('output', 'LATENT'), out('denoised_output', 'LATENT')])
add_node(14, 'VAEDecode', [1100, 40], [220, 46],
         inputs=[inp('samples', 'LATENT'), inp('vae', 'VAE')],
         outputs=[out('IMAGE', 'IMAGE')])
add_node(15, 'VAEDecodeAudio', [1100, 130], [220, 46],
         inputs=[inp('samples', 'LATENT'), inp('vae', 'VAE')],
         outputs=[out('AUDIO', 'AUDIO')])
add_node(16, 'CreateVideo', [1100, 220], [260, 106],
         inputs=[inp('images', 'IMAGE'), inp('audio', 'AUDIO', shape=7)],
         outputs=[out('VIDEO', 'VIDEO')],
         widgets=[24, 8], widgets_named={'fps': 24, 'bit_depth': 8})
add_node(17, 'SaveVideo', [1400, 220], [520, 300],
         inputs=[inp('video', 'VIDEO')],
         widgets=['video/draw/ref_draw', 'auto', 'auto'],
         widgets_named={'filename_prefix': 'video/draw/ref_draw', 'format': 'auto', 'codec': 'auto'})

add_node(18, 'MarkdownNote', [-1260, -160], [420, 520], widgets=[
    "## 参考视频抽卡 · MiniMax H3 Ref2VA\n\n"
    "**用法**\n"
    "1. 参考视频放 `ComfyUI/input/draw_ref/`（或网页/命令行自动处理：24fps、≤15s、去音轨）\n"
    "2. 节点 6 LoadVideo 选参考视频；节点 8 填提示词，用 `<Video 1>` 指参考视频\n"
    "3. 节点 8：宽×高 建议 1344×768 / 768×1344 / 1024×1024；length 124=5s，362=15s（17k+5 对齐）\n"
    "4. 抽卡：RandomNoise control_after_generate 设 randomize，改 Batch 或手动多次 Queue\n"
    "   自动批量 + 看板请用同目录网页：`<WORKSPACE>\\agentworkplace3\\video-draw\\`（http://127.0.0.1:8782）\n\n"
    "**模型**\n"
    "- UNET: minimax_h3_ref2va_pruned_w6a8.safetensors（ref2va 分支，参考视频/图专用）\n"
    "- LoRA: minimax_h3_ref2v_turbo_4step_v0.1（官方 4step，实测跑 8 步更清晰）\n"
    "- TE: qwen3vl_32b_minimax_h3_nvfp4_awq；VAE: video int8_convrot + audio fp32\n\n"
    "**质量要点**\n"
    "- 分辨率贴近原生（短边 768、≈1MP），别用 0.4MP 小图\n"
    "- 参考越贴 prompt，步数可加到 12–16（或 LoRA 强度降到 0.8）\n"
    "- 显存 16GB 顶满，勿与其它 GPU 任务并行"
])

# ---- 连线 ----
link(1, 1, 0, 5, 0, 'MODEL')
link(2, 5, 0, 9, 0, 'MODEL')
link(3, 5, 0, 10, 0, 'MODEL')
link(4, 2, 0, 8, 0, 'CLIP')
link(5, 3, 0, 8, 1, 'VAE')
link(6, 4, 0, 8, 2, 'VAE')
link(7, 3, 0, 14, 1, 'VAE')
link(8, 4, 0, 15, 1, 'VAE')
link(9, 6, 0, 7, 0, 'VIDEO')
link(10, 7, 0, 8, 4, 'IMAGE')     # ref_videos.ref_video_0 (slot index 4 in inputs list)
link(11, 8, 0, 9, 1, 'CONDITIONING')
link(12, 8, 1, 13, 4, 'LATENT')
link(13, 12, 0, 13, 0, 'NOISE')
link(14, 9, 0, 13, 1, 'GUIDER')
link(15, 11, 0, 13, 2, 'SAMPLER')
link(16, 10, 0, 13, 3, 'SIGMAS')
link(17, 13, 0, 14, 0, 'LATENT')
link(18, 13, 0, 15, 0, 'LATENT')
link(19, 14, 0, 16, 0, 'IMAGE')
link(20, 15, 0, 16, 1, 'AUDIO')
link(21, 16, 0, 17, 0, 'VIDEO')

wf = {
    'id': str(uuid.uuid4()),
    'revision': 0,
    'last_node_id': 18,
    'last_link_id': 21,
    'nodes': nodes,
    'links': links,
    'groups': [
        {'id': 1, 'title': '模型', 'bounding': [-860, -100, 460, 640], 'color': '#3f789e', 'flags': {}},
        {'id': 2, 'title': '参考视频输入', 'bounding': [-860, 500, 740, 380], 'color': '#3f789e', 'flags': {}},
        {'id': 3, 'title': '采样（抽卡）', 'bounding': [420, -40, 700, 540], 'color': '#3f789e', 'flags': {}},
        {'id': 4, 'title': '解码 / 输出', 'bounding': [1060, -40, 900, 420], 'color': '#3f789e', 'flags': {}},
        {'id': 5, 'title': '说明', 'bounding': [-1300, -200, 500, 600], 'color': '#3f789e', 'flags': {}},
    ],
    'config': {},
    'extra': {'ds': {'scale': 0.75, 'offset': [0, 0]}, 'frontendVersion': '1.61.21'},
    'version': 0.4,
}

for p in (OUT_LOCAL, OUT_COMFY):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(wf, f, ensure_ascii=False, indent=1)
    print('wrote', p)
