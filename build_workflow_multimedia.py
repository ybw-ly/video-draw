# -*- coding: utf-8 -*-
"""生成两个「多媒体可选」MiniMax H3 GUI 工作流并部署到 ComfyUI workflows 目录。

1) 视频-多媒体可选-MiniMaxH3-Ref2VA.json
   Ref2VA 分支：文本 + 可选 参考图×2 / 参考视频(含原声) / 参考音频
2) 视频-首尾帧可选-MiniMaxH3-FL2VA.json
   FL2VA 分支：文本 + 可选 首帧 / 尾帧

所有可选输入的上游加载节点默认 mode=2（静音/Never），图是合法可跑的；
要启用某一路输入，在 ComfyUI 里选中节点按 Ctrl+M 取消静音（视频那路要同时取消
LoadVideo 和 GetVideoComponents 两个节点）。

用法: C:\\py\\python.exe -I build_workflow_multimedia.py
"""
import json
import os
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_DIR = os.path.join(HERE, 'workflows')
COMFY_DIR = r'<WORKSPACE>\ml\ComfyUI\user\default\workflows'

UNET_REF = 'minimax_h3_ref2va_pruned_w6a8.safetensors'
UNET_FL = 'minimax_h3_fl2va_pruned_w6a8.safetensors'
CLIP = 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors'
VAE_V = 'minimax_h3_video_vae_int8_convrot.safetensors'
VAE_A = 'minimax_h3_audio_vae_fp32.safetensors'
LORA_REF = 'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors'
LORA_FL = 'minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors'

MUTED = 2  # Never


class Builder:
    def __init__(self):
        self.nodes = []
        self.links = []

    def add(self, nid, ntype, pos, size, inputs=None, outputs=None, widgets=None,
            title=None, mode=0, props=None):
        n = {
            'id': nid, 'type': ntype, 'pos': pos, 'size': size, 'flags': {}, 'order': nid,
            'mode': mode,
            'inputs': inputs or [], 'outputs': outputs or [],
            'properties': props or {'cnr_id': 'comfy-core', 'ver': '0.49.0', 'Node name for S&R': ntype},
        }
        if title:
            n['title'] = title
        if widgets is not None:
            n['widgets_values'] = widgets
        self.nodes.append(n)
        return n

    def inp(self, name, typ, widget=None, shape=None, label=None):
        d = {'name': name, 'type': typ, 'link': None}
        if widget:
            d['widget'] = {'name': widget}
        if shape is not None:
            d['shape'] = shape
        if label:
            d['label'] = label
        return d

    def out(self, name, typ):
        return {'name': name, 'type': typ, 'links': []}

    def link(self, lid, src, src_slot, dst, dst_slot, typ):
        self.links.append([lid, src, src_slot, dst, dst_slot, typ])
        for n in self.nodes:
            if n['id'] == src:
                n['outputs'][src_slot]['links'].append(lid)
            if n['id'] == dst:
                n['inputs'][dst_slot]['link'] = lid

    def build(self, last_node, last_link, groups):
        return {
            'id': str(uuid.uuid4()),
            'revision': 0,
            'last_node_id': last_node,
            'last_link_id': last_link,
            'nodes': self.nodes,
            'links': self.links,
            'groups': groups,
            'config': {},
            'extra': {'ds': {'scale': 0.75, 'offset': [0, 0]}, 'frontendVersion': '1.61.21'},
            'version': 0.4,
        }


def add_model_chain(b, unet, lora, lora_title):
    """节点 1-5：UNET / CLIP / 视频VAE / 音频VAE / LoRA。"""
    b.add(1, 'UNETLoader', [-860, -40], [360, 82],
          outputs=[b.out('MODEL', 'MODEL')],
          widgets=[unet, 'default'])
    b.add(2, 'CLIPLoader', [-860, 90], [360, 106],
          outputs=[b.out('CLIP', 'CLIP')],
          widgets=[CLIP, 'minimax', 'default'])
    b.add(3, 'VAELoader', [-860, 240], [360, 58],
          outputs=[b.out('VAE', 'VAE')],
          widgets=[VAE_V])
    b.add(4, 'VAELoader', [-860, 330], [360, 58],
          outputs=[b.out('VAE', 'VAE')],
          widgets=[VAE_A], title='Audio VAE')
    b.add(5, 'LoraLoaderModelOnly', [-860, 430], [420, 82],
          inputs=[b.inp('model', 'MODEL')],
          outputs=[b.out('MODEL', 'MODEL')],
          widgets=[lora, 1], title=lora_title)


def add_sampler_chain(b, prefix):
    """节点 9-17：BasicGuider / Scheduler / Sampler / Noise / SamplerCustomAdvanced / 解码 / 输出。"""
    b.add(9, 'BasicGuider', [520, 40], [300, 60],
          inputs=[b.inp('model', 'MODEL'), b.inp('conditioning', 'CONDITIONING')],
          outputs=[b.out('GUIDER', 'GUIDER')])
    b.add(10, 'BasicScheduler', [520, 130], [300, 106],
          inputs=[b.inp('model', 'MODEL')],
          outputs=[b.out('SIGMAS', 'SIGMAS')],
          widgets=['simple', 8, 1], title='Scheduler（LoRA 4step，实测跑 8 步更清晰）')
    b.add(11, 'KSamplerSelect', [520, 270], [300, 58],
          outputs=[b.out('SAMPLER', 'SAMPLER')],
          widgets=['res_multistep'])
    b.add(12, 'RandomNoise', [520, 360], [300, 82],
          outputs=[b.out('NOISE', 'NOISE')],
          widgets=[123456789, 'randomize'], title='种子（抽卡用 randomize）')
    b.add(13, 'SamplerCustomAdvanced', [860, 120], [260, 150],
          inputs=[b.inp('noise', 'NOISE'), b.inp('guider', 'GUIDER'), b.inp('sampler', 'SAMPLER'),
                  b.inp('sigmas', 'SIGMAS'), b.inp('latent_image', 'LATENT')],
          outputs=[b.out('output', 'LATENT'), b.out('denoised_output', 'LATENT')])
    b.add(14, 'VAEDecode', [1160, 40], [220, 46],
          inputs=[b.inp('samples', 'LATENT'), b.inp('vae', 'VAE')],
          outputs=[b.out('IMAGE', 'IMAGE')])
    b.add(15, 'VAEDecodeAudio', [1160, 130], [220, 46],
          inputs=[b.inp('samples', 'LATENT'), b.inp('vae', 'VAE')],
          outputs=[b.out('AUDIO', 'AUDIO')])
    b.add(16, 'CreateVideo', [1160, 220], [260, 106],
          inputs=[b.inp('images', 'IMAGE'), b.inp('audio', 'AUDIO', shape=7)],
          outputs=[b.out('VIDEO', 'VIDEO')],
          widgets=[24, 8])
    b.add(17, 'SaveVideo', [1460, 220], [520, 300],
          inputs=[b.inp('video', 'VIDEO')],
          widgets=[prefix, 'auto', 'auto'])


def build_ref2va():
    b = Builder()
    add_model_chain(b, UNET_REF, LORA_REF, 'Ref2V Turbo LoRA (4step)')

    # ---- 可选多媒体输入（默认全部静音） ----
    b.add(20, 'LoadImage', [-1300, 620], [340, 314],
          outputs=[b.out('IMAGE', 'IMAGE')],
          widgets=['example.png', 'image'],
          title='可选·参考图 1（<Picture 1>）— 静音中', mode=MUTED)
    b.add(21, 'LoadImage', [-1300, 960], [340, 314],
          outputs=[b.out('IMAGE', 'IMAGE')],
          widgets=['example.png', 'image'],
          title='可选·参考图 2（<Picture 2>）— 静音中', mode=MUTED)
    b.add(22, 'LoadVideo', [-1300, 1300], [340, 300],
          outputs=[b.out('VIDEO', 'VIDEO')],
          widgets=['draw_ref/20261219-065947-a04a_ref.mp4'],
          title='可选·参考视频（<Video 1>）— 静音中', mode=MUTED)
    b.add(23, 'GetVideoComponents', [-920, 1300], [270, 136],
          inputs=[b.inp('video', 'VIDEO')],
          outputs=[b.out('images', 'IMAGE'), b.out('audio', 'AUDIO'), b.out('fps', 'FLOAT'),
                   b.out('bit_depth', 'COMBO'), b.out('color_space', 'COMBO')],
          title='可选·拆参考视频（画面 + 原声）— 静音中', mode=MUTED)
    b.add(24, 'LoadAudio', [-920, 1480], [340, 106],
          outputs=[b.out('AUDIO', 'AUDIO')],
          widgets=[''],
          title='可选·参考音频（单独 <Audio>）— 静音中', mode=MUTED)

    prompt = ('描述目标视频：主体、动作、镜头运动、场景、光线、风格、声音。'
              '引用素材时用标签：<Picture 1> <Picture 2> <Video 1> <Audio 1>。')
    b.add(8, 'MiniMaxH3ReferenceToVideo', [-60, -120], [500, 420],
          inputs=[b.inp('clip', 'CLIP'), b.inp('vae', 'VAE'), b.inp('audio_vae', 'VAE'),
                  b.inp('ref_images.ref_image_0', 'IMAGE', shape=7, label='ref_image_0'),
                  b.inp('ref_images.ref_image_1', 'IMAGE', shape=7, label='ref_image_1'),
                  b.inp('ref_videos.ref_video_0', 'IMAGE', shape=7, label='ref_video_0'),
                  b.inp('ref_video_audios.ref_video_audio_0', 'AUDIO', shape=7, label='ref_video_audio_0'),
                  b.inp('ref_audios.ref_audio_0', 'AUDIO', shape=7, label='ref_audio_0')],
          outputs=[b.out('positive', 'CONDITIONING'), b.out('LATENT', 'LATENT')],
          widgets=[prompt, 1344, 768, 124, 'match'], title='条件（Prompt + 多媒体参考）')

    add_sampler_chain(b, 'video/multimodal/h3_mm')

    b.add(30, 'MarkdownNote', [-1760, -160], [440, 720], widgets=[
        "## 多媒体可选 · MiniMax H3 Ref2VA\n\n"
        "**默认只跑文本**（所有参考输入静音中，直接 Queue 即 T2VA）。\n\n"
        "### 启用某一路输入（Ctrl+M 取消静音）\n"
        "- 参考图：节点 20/21 取消静音 → 选图（放 `ComfyUI/input/`）\n"
        "- 参考视频：节点 22 **和** 23 一起取消静音 → 画面进 `ref_video_0`，原声自动进 `ref_video_audio_0`（成对）\n"
        "- 参考音频：节点 24 取消静音 → 选音频文件\n"
        "- 参考图最多 9 张 / 视频 3 段 / 音频 3 段；本图预留了 2 图 1 视频 1 音频，可在节点 8 上右键加端口\n\n"
        "### 标签\n"
        "- 参考图按顺序 = `<Picture 1>` `<Picture 2>`…\n"
        "- 参考视频 = `<Video 1>`；带原声时其音轨在它之前单独占一个 `<Audio j>`\n"
        "- 独立参考音频 = `<Audio j>`\n"
        "- 标签只写 prompt 里要引用的那几路即可\n\n"
        "### 参数\n"
        "- 尺寸：1344×768(横) / 768×1344(竖) / 1024×1024(方)，原生 768p≈1MP，别再降成 0.4MP\n"
        "- 时长：length 124≈5s，243≈10s，362=15s 上限（17k+5 对齐）\n"
        "- 步数：8（LoRA 4step 跑 8 步更清晰）；更贴参考可 10–12 或 LoRA 强度 0.8\n"
        "- ref_image_size：match（默认，快）；max（身份更像，慢数倍）\n"
        "- 抽卡：RandomNoise 保持 randomize，多次 Queue 或走 8782 网页批量\n\n"
        "### 注意\n"
        "- 16GB 显存顶满，别和其他 GPU 任务并行；单张 1344×768/124帧/8步 ≈330s"
    ])

    # ---- 连线 ----
    b.link(1, 1, 0, 5, 0, 'MODEL')
    b.link(2, 5, 0, 9, 0, 'MODEL')
    b.link(3, 5, 0, 10, 0, 'MODEL')
    b.link(4, 2, 0, 8, 0, 'CLIP')
    b.link(5, 3, 0, 8, 1, 'VAE')
    b.link(6, 4, 0, 8, 2, 'VAE')
    b.link(7, 3, 0, 14, 1, 'VAE')
    b.link(8, 4, 0, 15, 1, 'VAE')
    b.link(9, 20, 0, 8, 3, 'IMAGE')     # ref_image_0
    b.link(10, 21, 0, 8, 4, 'IMAGE')    # ref_image_1
    b.link(11, 22, 0, 23, 0, 'VIDEO')
    b.link(12, 23, 0, 8, 5, 'IMAGE')    # ref_video_0
    b.link(13, 23, 1, 8, 6, 'AUDIO')    # ref_video_audio_0
    b.link(14, 24, 0, 8, 7, 'AUDIO')    # ref_audio_0
    b.link(15, 8, 0, 9, 1, 'CONDITIONING')
    b.link(16, 8, 1, 13, 4, 'LATENT')
    b.link(17, 12, 0, 13, 0, 'NOISE')
    b.link(18, 9, 0, 13, 1, 'GUIDER')
    b.link(19, 11, 0, 13, 2, 'SAMPLER')
    b.link(20, 10, 0, 13, 3, 'SIGMAS')
    b.link(21, 13, 0, 14, 0, 'LATENT')
    b.link(22, 13, 0, 15, 0, 'LATENT')
    b.link(23, 14, 0, 16, 0, 'IMAGE')
    b.link(24, 15, 0, 16, 1, 'AUDIO')
    b.link(25, 16, 0, 17, 0, 'VIDEO')

    groups = [
        {'id': 1, 'title': '模型', 'bounding': [-900, -100, 460, 640], 'color': '#3f789e', 'flags': {}},
        {'id': 2, 'title': '可选多媒体输入（默认静音，Ctrl+M 开启）', 'bounding': [-1340, 560, 800, 1120], 'color': '#8A8F98', 'flags': {}},
        {'id': 3, 'title': '条件', 'bounding': [-100, -160, 580, 520], 'color': '#3f789e', 'flags': {}},
        {'id': 4, 'title': '采样 / 输出', 'bounding': [480, -40, 1560, 580], 'color': '#3f789e', 'flags': {}},
        {'id': 5, 'title': '说明', 'bounding': [-1800, -200, 520, 800], 'color': '#3f789e', 'flags': {}},
    ]
    return b.build(30, 25, groups)


def build_fl2va():
    b = Builder()
    add_model_chain(b, UNET_FL, LORA_FL, 'FL2V Turbo LoRA (4step 768p)')

    prompt = ('描述目标视频：主体、动作、镜头运动、场景、光线、风格、声音。\n'
              '用首帧时第一行加：For the target video, at 0.00 seconds into the target video, '
              '<Picture 1> is fully referenced.')
    b.add(8, 'MiniMaxH3ImageToVideo', [-60, -120], [500, 420],
          inputs=[b.inp('clip', 'CLIP'), b.inp('vae', 'VAE'),
                  b.inp('first_frame', 'IMAGE', shape=7, label='first_frame'),
                  b.inp('last_frame', 'IMAGE', shape=7, label='last_frame')],
          outputs=[b.out('positive', 'CONDITIONING'), b.out('LATENT', 'LATENT')],
          widgets=[prompt, 1344, 768, 124], title='条件（Prompt + 首帧/尾帧）')

    b.add(20, 'LoadImage', [-1300, 620], [340, 314],
          outputs=[b.out('IMAGE', 'IMAGE')],
          widgets=['example.png', 'image'],
          title='可选·首帧 — 静音中', mode=MUTED)
    b.add(21, 'LoadImage', [-1300, 960], [340, 314],
          outputs=[b.out('IMAGE', 'IMAGE')],
          widgets=['example.png', 'image'],
          title='可选·尾帧 — 静音中', mode=MUTED)

    add_sampler_chain(b, 'video/i2v/h3_i2v')

    b.add(30, 'MarkdownNote', [-1760, -160], [440, 720], widgets=[
        "## 首尾帧可选 · MiniMax H3 FL2VA\n\n"
        "**默认只跑文本**（首帧/尾帧都静音，等于 T2VA）；Ctrl+M 取消静音 20/21 即图生视频。\n\n"
        "### 三种用法\n"
        "- 文生视频：保持静音直接 Queue\n"
        "- 首帧生视频：只开节点 20（first_frame），prompt 第一行加\n"
        "  `For the target video, at 0.00 seconds into the target video, <Picture 1> is fully referenced.`\n"
        "- 首尾帧生视频：20 + 21 都开；prompt 写清「怎么从现在变到那里」，并写死不变项\n"
        "  （相机位置/构图/背景/光线/服装）\n"
        "- 只想首帧续接上一段：用 ffmpeg 取上一段末帧 → 存 input → 当首帧喂进来（← 续接套路）\n\n"
        "### 参数\n"
        "- 尺寸：1344×768(横) / 768×1344(竖) / 1024×1024；输入图宽高比尽量与输出一致\n"
        "- 时长：length 124≈5s，243≈10s，362=15s 上限\n"
        "- 步数：8；LoRA 4step（fl2v 版 768p）\n"
        "- 续接多段时每段首帧用上段真实末帧，段间一致性最好\n\n"
        "### 注意\n"
        "- 16GB 显存顶满，别和其他 GPU 任务并行"
    ])

    b.link(1, 1, 0, 5, 0, 'MODEL')
    b.link(2, 5, 0, 9, 0, 'MODEL')
    b.link(3, 5, 0, 10, 0, 'MODEL')
    b.link(4, 2, 0, 8, 0, 'CLIP')
    b.link(5, 3, 0, 8, 1, 'VAE')
    b.link(6, 20, 0, 8, 2, 'IMAGE')     # first_frame
    b.link(7, 21, 0, 8, 3, 'IMAGE')     # last_frame
    b.link(8, 3, 0, 14, 1, 'VAE')
    b.link(9, 4, 0, 15, 1, 'VAE')
    b.link(10, 8, 0, 9, 1, 'CONDITIONING')
    b.link(11, 8, 1, 13, 4, 'LATENT')
    b.link(12, 12, 0, 13, 0, 'NOISE')
    b.link(13, 9, 0, 13, 1, 'GUIDER')
    b.link(14, 11, 0, 13, 2, 'SAMPLER')
    b.link(15, 10, 0, 13, 3, 'SIGMAS')
    b.link(16, 13, 0, 14, 0, 'LATENT')
    b.link(17, 13, 0, 15, 0, 'LATENT')
    b.link(18, 14, 0, 16, 0, 'IMAGE')
    b.link(19, 15, 0, 16, 1, 'AUDIO')
    b.link(20, 16, 0, 17, 0, 'VIDEO')

    groups = [
        {'id': 1, 'title': '模型', 'bounding': [-900, -100, 460, 640], 'color': '#3f789e', 'flags': {}},
        {'id': 2, 'title': '可选图片输入（默认静音，Ctrl+M 开启）', 'bounding': [-1340, 560, 800, 780], 'color': '#8A8F98', 'flags': {}},
        {'id': 3, 'title': '条件', 'bounding': [-100, -160, 580, 520], 'color': '#3f789e', 'flags': {}},
        {'id': 4, 'title': '采样 / 输出', 'bounding': [480, -40, 1560, 580], 'color': '#3f789e', 'flags': {}},
        {'id': 5, 'title': '说明', 'bounding': [-1800, -180, 520, 800], 'color': '#3f789e', 'flags': {}},
    ]
    return b.build(30, 20, groups)


def main():
    jobs = [
        ('视频-多媒体可选-MiniMaxH3-Ref2VA.json', '视频-多媒体可选-MiniMaxH3-Ref2VA.json', build_ref2va()),
        ('视频-首尾帧可选-MiniMaxH3-FL2VA.json', '视频-首尾帧可选-MiniMaxH3-FL2VA.json', build_fl2va()),
    ]
    for local_name, comfy_name, wf in jobs:
        for path in (os.path.join(LOCAL_DIR, local_name), os.path.join(COMFY_DIR, comfy_name)):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(wf, f, ensure_ascii=False, indent=1)
            print('wrote', path)


if __name__ == '__main__':
    main()
