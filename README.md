# 🎞️ Auto-Edit OpenFilm — 确定性自动粗剪与多轨道包装执行引擎

[![CI](https://github.com/Liooo0/auto-edit-openfilm/actions/workflows/ci.yml/badge.svg)](https://github.com/Liooo0/auto-edit-openfilm/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

面向「决策层（AI Agent）与执行层（确定性 Python + FFmpeg 脚本）分离」架构的视频自动剪辑工具链——消费结构化 `plan.json` / BGM 节拍特征，完成 **节拍能量踩点规划 → OpenFilm 帧制时间线导出 → Pillow 花字/字幕/章节卡渲染 → 程序化 CC0 音效合成 → FFmpeg 闪避混音与响度质检**。

> 与 [`beatsync-openfilm`](https://github.com/Liooo0/beatsync-openfilm) 组成开源剪辑工具双子星：前者聚焦最小二乘拍点精化与非整数帧率契约，本仓库聚焦真人 Vlog / 口播粗剪、花字字幕渲染、CC0 音效合成与成片 QC 执行层。

---

## 模块一览

| 脚本 | 职责 |
|---|---|
| `scripts/beatsync_timeline.py` | BGM 能量分段 + 节拍吸附规划 + 横竖屏严格隔离 + 导出 `timeline.json` & `openfilm_timeline.json`（含 5 条不变量硬校验） |
| `scripts/bgm_analysis.py` | 轻量独立音频分析层（`numpy` + 标准库 `wave` / `ffmpeg` 兜底），提供 BPM 自相关检测、节拍帧网格与 RMS 能量曲线 |
| `scripts/render_vlog.py` | 确定性 Vlog 组装器：消费 `plan.json` → 逐段渲染（裁切、字幕/花字叠加、微调色）→ 无损拼接 → 音乐 sidechain 闪避 + 音效混音 + EBU R128 响度标准化 |
| `scripts/overlay.py` | Pillow 1920×1080 透明贴片渲染器（防标点行首换行字幕条、综艺描边花字、毛玻璃章节卡），不依赖 FFmpeg `drawtext` 滤镜 |
| `scripts/cover.py` | 视频关键帧 1080p 封面渲染 CLI（锐化 + 底部渐隐遮罩 + 标题排版） |
| `scripts/make_sfx.py` | 7 种程序化 CC0 音效生成器（`whoosh` / `ding` / `pop` / `click` / `boing` / `sparkle` / `buzzer`）+ 自动写入 `manifest.json` |
| `scripts/qc.py` | 成片自动化质检：时长偏差、编码参数、黑场检测（`blackdetect`）、长静音检测（`silencedetect`）、响度测量（`loudnorm`） |
| `scripts/deliverables.py` | 依据 `plan.json` 与实测片段时长自动生成 B 站/YouTube 章节时间戳 `chapters.txt` 并调用 `qc.py` |
| `scripts/asr_remote.py` | 可选 `faster-whisper` 批量词级时间戳转写脚本（自动 CUDA → CPU 降级） |
| `scripts/detect_faces.py` | macOS Vision 框架人脸框检测（辅助花字避脸排布） |

---

## 快速体验（零实拍素材，完全离线）

```bash
git clone https://github.com/Liooo0/auto-edit-openfilm.git
cd auto-edit-openfilm

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 1. 运行全部 12 项离线测试（合成 120 BPM WAV + 节拍规划 + OpenFilm 导出 + 花字/封面 + 7 种 CC0 音效）
.venv/bin/pytest -v

# 2. 生成全套 CC0 程序化音效包到 assets/sfx/
.venv/bin/python scripts/make_sfx.py --out assets/sfx
```

---

## 许可

[MIT](LICENSE) — 仅包含自研执行层代码与程序化合成逻辑，不含任何第三方实拍素材或受版权保护的字体/音乐。
