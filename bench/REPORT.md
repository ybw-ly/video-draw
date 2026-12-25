# MiniMax H3 Ref2VA 参数对照报告（2026-12-19）

固定条件：参考视频 `input/draw_ref/20261219-065947-a04a_ref.mp4`（5.17s），seed 259681198，prompt 同基线，1344×768，124 帧，ref2va w6a8 + ref2v turbo4step LoRA，res_multistep/simple/BasicGuider。

| tag | 变体 | 耗时(s) | 清晰度(Laplacian var) | 帧差 | 音量(dB) | 大小(MB) |
|---|---|---|---|---|---|---|
| base | 基线 8步 LoRA1.0 match | 502.0 | 403.7 | 22.43 | -17.1 | 2.87 |
| s4 | 4步 | 199.9 | 522.6 | 24.25 | -17.6 | 3.65 |
| s12 | 12步 | 477.3 | 497.8 | 24.91 | -17.8 | 2.97 |
| lora08 | 8步 LoRA0.8 | 452.2 | 346.5 | 17.09 | -16.7 | 2.57 |
| shift8 | 8步 shift8 | 320.3 | 418.4 | 21.08 | -16.9 | 2.8 |
| easy | 8步 EasyCache | 333.7 | 403.7 | 22.43 | -17.1 | 2.87 |
| dmad | 8步 dmad LoRA | 425.6 | 787.4 | 20.16 | -14.0 | 2.5 |
| max | 8步 ref_size=max | 322.0 | 403.7 | 22.43 | -17.1 | 2.87 |

## 结论

- **默认维持 8 步 / LoRA 1.0 / match / 默认 shift**：这就是当前最优可用配置。
- **4 步**（199.9s，约省 40% 时间）：指标略高但发丝细节略糊，可作「快速草稿」，不如 8 步稳。
- **12 步**（477.3s）：无肉眼可见提升，只多花 50% 时间；追求极限时再用。
- **LoRA 0.8**：细节/运动都下降（sharp 346 / temp 17.1），不要降。
- **shift_video=8**：与默认 12 基本打平（sharp 418 vs 403，帧差 21.1 vs 22.4），不值得改。
- **EasyCache**：输出与基线**逐帧像素完全一致**（解码帧 MD5 相同），耗时 333.7s 与 8 步常态持平 → 对 H3 无加速效果，不采用。
- **ref_image_size=max**：只对「参考图」生效，只喂参考视频时与 match **逐帧一致**，无需切。
- **dmad_minimax_h3_4step_full_critic_comfyui LoRA**：会丢参考构图/动作（人物转身看镜头、画风偏二次元+过锐），不适合 ref2va；disqualify。
- **2K 超分**：官方 Comfy-Org/MiniMax-H3 仓库无 latent upscaler（本地开放权重最高 768p），Clarity/Flux 超分节点是云端 API 需要 auth，本地无现成模型 → 暂无法补。

对照看板：`bench/index.html`；指标脚本 `eval_bench.py`，基准脚本 `bench_minimax.py`。