# 参考视频抽卡 · MiniMax H3 Ref2VA（2026-12-19）

喂一段参考视频 + 写提示词 → 一次出 N 条（抽卡），每条 5–15s、带原生音轨，附抽卡看板挑片。

## 怎么用

**网页（推荐）**：`http://127.0.0.1:8782/`
- 顶部模式切换：**参考式 Ref2VA**（参考视频 / 参考图×n / 参考音频×n，可勾选把参考视频原声一起喂）/ **首尾帧 FL2VA**（首帧、尾帧可选，全空=纯文生视频）
- 填提示词、选张数/时长/分辨率/步数 →「开始抽卡」
- 生成完在右侧直接看，点「打开看板」可全屏对照（就是任务目录里的 `index.html`）
- 启动：`C:\py\pythonw.exe server.py`（在 `<WORKSPACE>\agentworkplace3\video-draw` 下；或双击 `start.vbs`）

**命令行**：
```
C:\py\python.exe -I draw.py --ref <WORKSPACE>\path\ref.mp4 --prompt "保持 <Video 1> 的动作，……" --cards 4
C:\py\python.exe -I draw.py --ref <WORKSPACE>\path\ref.mp4 --prompt-file prompt.txt --cards 4 --size 768x1344 --seconds 8 --steps 8
# 多媒体（2026-12-19 新增）：可同时加参考图 / 参考音频 / 参考视频原声
C:\py\python.exe -I draw.py --ref <WORKSPACE>\ref.mp4 --ref-image <WORKSPACE>\a.png --ref-image <WORKSPACE>\b.png --ref-audio <WORKSPACE>\a.mp3 --ref-video-audio --prompt "..."
# 首尾帧 FL2VA（图生视频 / 纯文本）
C:\py\python.exe -I draw.py --mode fl2va --first-frame <WORKSPACE>\first.png --last-frame <WORKSPACE>\last.png --prompt "..."
C:\py\python.exe -I draw.py --mode fl2va --prompt "纯文生视频..."
```
- `--size`：`1344x768`（横 16:9，默认）| `768x1344`（竖）| `1024x1024`（方）| `1152x768`（3:2）| `WxH`
- `--cards` 张数；`--seconds` 5/8/10/15（帧数会自动对齐 17k+5）；`--steps` 默认 8
- `--seed-base N` 固定种子序列（复现/微调同一张时用）；不给就是每张独立随机种子
- `--no-lora` / `--lora-strength` 调 LoRA；`--job-name` 给任务起名

**ComfyUI 界面**：工作流已存到
- `<WORKSPACE>\ml\ComfyUI\user\default\workflows\视频-参考视频抽卡-MiniMaxH3-Ref2VA.json`
- 副本：`<WORKSPACE>\agentworkplace3\video-draw\workflows\参考视频抽卡-MiniMaxH3-Ref2VA.json`
- `视频-多媒体可选-MiniMaxH3-Ref2VA.json`（2026-12-19）：文本 + 可选 参考图×2 / 参考视频(带原声成对) / 参考音频；可选输入默认静音（Ctrl+M 开启），构建脚本 `build_workflow_multimedia.py`
- `视频-首尾帧可选-MiniMaxH3-FL2VA.json`（2026-12-19）：FL2VA 分支，文本 + 可选首帧/尾帧（默认静音），可直接当续接用
- 打开 ComfyUI → 左侧工作流里找「视频-参考视频抽卡-MiniMaxH3-Ref2VA」；LoadVideo 选参考视频、节点 8 填提示词、RandomNoise 设 randomize 手动抽卡

## 2026-12-21 优化实测（可选加速）

本机实测（RTX 5070 Ti 16GB，1344×768 / 5s / 124f / seed 424242，同输入）：

- **pi-H3 1.5 DWD（仅 FL2VA）**：需 ComfyUI-piFlow 与 `pi_h3_1_5_2step/4step_dwd_adapter_int8_convrot.safetensors`；2 步约 **48–54s/张**（首次冷启约 93s），4 步约 **75s/张**；现有 FL2VA 6 步基线约 124.4s、8 步约 176.7s。
  - `draw.py --mode fl2va --pih3-steps 2 --first-frame ... --prompt ...`
  - `draw.py --mode fl2va --pih3-steps 4 --first-frame ... --prompt ...`
  - 只用真实首帧/场景图作 `--first-frame`；角色三视图/设定图会被当作字面首帧，前 0.5 秒出现三视图过渡。
- **原生 BlockSparseAttention（Ref2VA/FL2VA 可选）**：内置节点无需额外插件；同输入 Ref2VA 6 步基线 132.4s：
  - `--sparse-attn sol-attn --sparse-tau 1.0`：约 100s（单次实测，需复验）
  - `--sparse-attn spark-attn --sparse-keep 20`：约 108–112s（重跑 2 次）
  - 默认不启用，保持原输出；做新批次前先小样对比画质。

## 提示词写法

- 用 **`<Video 1>`** 指参考视频（Ref2VA 的固定标签；只有一个视频参考）
- 参考视频决定动作/镜头/构图/风格，prompt 负责「换成什么 / 保持什么」
- 示例：`保持 <Video 1> 的动作节奏、镜头运动和构图，把主体换成一位穿黑色礼服的红发女性，霓虹雨夜街道，电影感实拍，浅景深，细节清晰。`
- 参考视频会自动处理：转 24fps、截到 ≤15s、去音轨（音频参考未接）、长边压到 ≤1344；原文件不动
- 想要参考视频原声当音轨：目前不支持（`GetVideoComponents.audio` 没接），输出音频由模型生成

## 参数与质量（来自 2026-12-18 循证 + 官方文档）

- **模型**：`minimax_h3_ref2va_pruned_w6a8.safetensors`（ref2va 分支，15.98GB，和 fl2va w6a8 同规格）+ `qwen3vl_32b_minimax_h3_nvfp4_awq` 文本编码器 + video VAE `int8_convrot` + audio VAE
- **加速 LoRA**：`minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors`（官方 4step 版）。按 fl2va 同款 4step LoRA 实测：**4step LoRA 跑 8 步比 4 步更清晰**（默认 8 步；要更贴参考可 10–12 步或 LoRA 强度降到 0.8）
- **分辨率**：原生 768p 区间 = 短边 768、≈1MP（1344×768 / 768×1344 / 1024×1024），别用 864×480 这种 0.4MP 小图
- **时长**：5s=124 帧、15s=362 帧（上限，更长要续接）
- **显存**：H3 会顶满 16GB 显存 + 吃 RAM；不要和 SDXL/其他视频任务同时跑（ComfyUI 队列自动串行，但内存紧张时有蓝屏史）
- 参考视频本身越长/越大，参考 token 越多、越慢（`ref_image_size=match` 已按生成尺寸缩放）
- **实测（2026-12-19，ref2va w6a8 + ref2v turbo4 LoRA，1 条参考视频 5.2s）**：1344×768 / 124 帧 / 8 步 ≈ **329s/张**（GPU 全程打满 15.4/16.3GB）；864×480 / 4 步 ≈ 75s/张。抽卡耗时 = 张数 × 单张时间（队里还有别的任务时再加排队时间）

## 文件

| 文件 | 作用 |
|---|---|
| `draw.py` | 引擎：预处理参考视频 → 组 API 图 → 批量提交（N 个种子一次入队，模型不反复装卸）→ 取回产物 → 写 `meta.json` + 抽卡看板 `index.html` |
| `server.py` | 网页界面（8782）：上传/填路径、提示词、张数、尺寸、时长、步数；`/api/run`、`/api/job/<id>`、`/j/<id>/<file>` |
| `build_workflow.py` | 重新生成 GUI 工作流 JSON（改节点后重跑） |
| `workflows/参考视频抽卡-MiniMaxH3-Ref2VA.json` | GUI 工作流（与 API 图一一对应） |
| `build_workflow_multimedia.py` | 生成「多媒体可选 Ref2VA」与「首尾帧可选 FL2VA」两个 GUI 工作流 |
| `chain.py` | FL2VA 末帧续接（多段 + 拼接 + 断点续跑） |
| `bench_minimax.py` / `eval_bench.py` / `bench/` | 参数对照基准与产物、报告 |
| `output/<job_id>/` | 每次抽卡：`card_XX_seed_<seed>.mp4` + `meta.json` + `index.html`（看板） |
| `refs/` | 网页上传的参考视频原文件（预处理副本在 `<WORKSPACE>\ml\ComfyUI\input\draw_ref\`） |

## 末帧续接（FL2VA 链）

`chain.py` 把“取上段末帧 → FL2VA 首帧 → 生成下一段 → 拼接”做成一键流程（替代一次性脚本）：
```
C:\py\python.exe -I chain.py --src <WORKSPACE>\path\src.mp4 --prompts-file prompts.txt --job-name 名字
```
- `prompts.txt` 一行一段提示词（`#` 开头忽略），每行接一段 5s；产出在 `output\<名字>_<时间>\chain_final.mp4`，中间段和 manifest 也存同目录，中间段每段是一次完整 FL2VA 抽卡（卡在看板/历史里）
- 断点续跑：已完成的段复用；参数：`--seconds --size --steps --lora-strength --seed-base`

## 参数对照基准（2026-12-19）

固定参考视频/种子/提示词跑了 8 个变体（`bench/REPORT.md`、`bench/index.html`，脚本 `bench_minimax.py` + `eval_bench.py`）：
- 默认 8 步 / LoRA 1.0 / match / 默认 shift 就是最稳的；4 步可当快速草稿（约 200s）；12 步无肉眼提升（477s）
- LoRA 0.8 会降细节和运动；shift_video=8 与默认 12 打平
- EasyCache 对 H3 **逐帧无效果**（输出与基线逐帧一致），不启用
- `ref_image_size=max` 只对参考图生效（参考视频不受影响）
- `dmad_minimax_h3_4step_full_critic_comfyui` LoRA 会丢参考构图/动作，**不要用于 ref2va**
- 本地尚无法补 2K（官方仓无 latent upscaler）

## 备注

- 成片不留在 `<WORKSPACE>\ml\ComfyUI\output`（跑完即 move 到本目录 `output\<job>\`），所以不会进 8780 视频索引的「ComfyUI 生成视频」分类，也不会重复出现
- `meta.json` 里存了每张的 seed 和全部参数；看中某张后想微调：`--seed-base <seed> --cards 1` 同种子再跑，或换 prompt 重抽
- 种子是 `secrets.randbelow(2^31-1)`；`seed_base` 给了就 `seed_base+i`
- 端口 8782 仅 127.0.0.1 监听
