# math-video-pipeline

面向初中数学（及竞赛/压轴题）的**纸面动态书写与矢量几何联动讲题视频生成 Pipeline**，基于 **波利亚解题四步法**（`understand → plan → execute → review`）与 Apple Silicon MLX 本地语音链构建。

## 核心特性

- **2560×1440 @ 25 fps 高清纸面排版**：统一白纸面左右分区（左侧分步推导 + 右侧 2× 超采样抗锯齿矢量几何图），原生支持中文宋体、Times New Roman 斜体变量、STIXGeneral 数学符号、叠置分式与带顶线根式。
- **一源声明式矢量几何与图形脉冲引导**：通过 `.geom.json` 描述点、基线、虚线辅助线、直角标与数字角标（`∠1～∠4`），支持随旁白节奏同步触发 `stem_highlights`（题干动态划线）、`geom_layers`（辅助线/角弧渐绘）、`pulse_elements`（要素脉冲闪烁与引导蓝点）及 `segment_labels`（动态长度标注与避让）。
- **本人声线克隆与字级声画对齐**：全流程在 Apple Silicon 本地运行（无云端 TTS/ASR 依赖），短句合成 + 尾音能量检测防吞字 + 字级强制对齐驱动逐字书写与几何动画。
- **合规 H.264 播放输出**：恒定 25 fps、2 秒关键帧（`-g 50`）、无 B 帧（`-bf 0`）、BT.709、`yuv420p`、`+faststart`，可直接用于网页播放或转码 HLS 分片。

---

## 全流程架构（7 阶段总览）

```mermaid
flowchart LR
    subgraph AUDIO["语音链（Apple Silicon MLX）"]
        A1["1. 分镜与声线<br/>storyboard.json + local.json"]
        A2["2. 本人声线 TTS<br/>Qwen3-TTS + cn2an"]
        A3["3. 字级强制对齐<br/>Qwen3-ForcedAligner"]
        A4["4. 音轨与时间轴<br/>numpy + wave + ffmpeg"]
        A1 --> A2 --> A3 --> A4
    end

    subgraph VIDEO["视觉链（2560×1440）"]
        V1["1. 一源几何<br/>*.geom.json"]
        V2["5. 纸面排版与几何<br/>Pillow + geometry_engine"]
        V1 --> V2
    end

    subgraph MERGE["合成与验收"]
        M1["6. H.264 编码自检<br/>ffmpeg libx264 + aac"]
        M2["7. 成品与验收<br/>lesson.mp4 / ASR / verify"]
        M1 --> M2
    end

    A4 --> M1
    V2 --> M1
```

### 各阶段工具链速查表

| 阶段 | 核心任务 | 使用工具 / 模型 / 库 | 关键脚本与函数入口 | 主要输入 → 输出产物 |
| :--- | :--- | :--- | :--- | :--- |
| **1. 教学设计与声明式建模** | 拆解波利亚四步法分镜与一源几何数据 | 人工 / AI Agent 参照 [初中课内题讲解规范.md](初中课内题讲解规范.md) | 编写 `storyboard.json` 与 `*.geom.json` | 原题/题图 → `storyboard.json`、`*.geom.json` |
| **2. 本人声线语音合成（TTS）** | 短句克隆本人声线、数字转中文读音、尾音防吞字 | `mlx-audio==0.6.1`、`mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16`、`soundfile`、`numpy`、`cn2an` | [paper_renderer.py](paper_renderer.py) (`split_tts_chunks`, `_tail_db`, `synthesize_beats`) | `storyboard.json` + `local.json` → `output/build/beat_*.wav`、`output/audio.json` |
| **3. 字级强制对齐** | 生成字级时间戳，把 `start_phrase` / `end_phrase` 映射为帧区间 | `mlx-audio`、`mlx-community/Qwen3-ForcedAligner-0.6B-4bit` | [paper_renderer.py](paper_renderer.py) (`align_beats`, `resolve_phrase_window`) | `beat_*.wav` + 文本 → `output/alignment.json` |
| **4. 音轨拼接与时间轴生成** | 插入句间停顿、拼接干声、生成帧级时间轴与章节 | `numpy`、Python `wave`、`ffmpeg` | [paper_renderer.py](paper_renderer.py) (`build_narration`) | `audio.json` + `alignment.json` → `output/build/narration.wav`、`output/timeline.json`、`output/chapters.json` |
| **5. 纸面排版与几何逐帧合成** | 渲染中西文公式、2× 超采样矢量几何图层与 2560×1440 帧流 | `Pillow==12.3.0`、[typography.py](typography.py)、[formula_layout.py](formula_layout.py)、[tools/geometry_engine.py](tools/geometry_engine.py)（静态印刷图另用 `PyMuPDF==1.28.2`） | [paper_renderer.py](paper_renderer.py) (`HybridPaperV4Compositor`, `run_multipart`) | `timeline.json` + `*.geom.json` + 系统字体 → 2560×1440 RGB24 帧流、`output/check_frames/*.png` |
| **6. 视频编码与解码自检** | 编码合规 H.264/AAC MP4 并做全流解码校验 | `ffmpeg`（`libx264`、`aac`、`-xerror`） | [paper_renderer.py](paper_renderer.py) (`main`, `run_multipart`) | RGB24 帧流 + `narration.wav` → `output/lesson.mp4` |
| **7. 语音核对与回归验收** | 检查关键帧排版、转写核对口播、跑教学与分辨率单测 | `output/check_frames/`、`mlx-community/Qwen3-ASR-0.6B-bf16`、`unittest` | [run.sh](run.sh) (`doctor` / `asr`)、[verify_pedagogy.py](verify_pedagogy.py)、[verify_high_resolution.py](verify_high_resolution.py)、[verify.py](verify.py) | `lesson.mp4` / `lesson.json` → 检查帧 PNG、ASR 转写报告、测试结果 |

---

## 分阶段详细说明

### 阶段 1：教学设计与声明式建模
- **工具与规范**：人工或 AI Agent 依据 [初中课内题讲解规范.md](初中课内题讲解规范.md) 编写声明式分镜 `storyboard.json` 与矢量几何描述 `*.geom.json`。
- **核心约束**：按 `understand → plan → execute → review` 组织 `beats`，严禁提前剧透辅助线或结论；几何要素（点、线段、圆、直角标、`angle_arcs` 数字角标）统一维护在 `.geom.json` 中，通过 `start_phrase` / `end_phrase` 声明何时触发划线、渐绘与脉冲。
- **示例参考**：多问综合题见 [examples/k_quad_demo/storyboard.json](examples/k_quad_demo/storyboard.json)，早期单问示例见 [examples/polya/lesson.json](examples/polya/lesson.json)。

### 阶段 2：本人声线语音合成（TTS）
- **工具与模型**：`mlx-audio==0.6.1` + `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16`，配合 `soundfile==0.14.0`、`numpy==2.5.4` 与 `cn2an==0.5.24`。
- **实现机制**：[paper_renderer.py](paper_renderer.py) 中的 `synthesize_beats()` 读取 `local.json` 里配置的 `reference_audio`（参考录音 `.wav`）与 `reference_text`（对应逐字稿 `.txt`）；通过 `split_tts_chunks()` 将长句拆分为短句合成，并由 `_tail_db()` 检测尾音能量与留白，避免句末吞字。
- **产出**：`output/build/beat_*.wav`（各 beat 干声）与 `output/audio.json`（音频清单与时长）。

### 阶段 3：字级强制对齐（Forced Alignment）
- **工具与模型**：`mlx-audio` + `mlx-community/Qwen3-ForcedAligner-0.6B-4bit`。
- **实现机制**：[paper_renderer.py](paper_renderer.py) 的 `align_beats()` 对每段合成音频生成字级起止时间戳；`resolve_phrase_window()` 把分镜中口语化的 `start_phrase` 和 `end_phrase` 自动匹配为精确的播放时间窗与帧区间，驱动后续的逐字擦除书写与几何动画。
- **产出**：`output/alignment.json`。

### 阶段 4：音轨拼接与时间轴生成
- **工具**：`numpy`、Python 标准库 `wave`、`ffmpeg`。
- **实现机制**：[paper_renderer.py](paper_renderer.py) 的 `build_narration()` 依据每个 beat 的 `pause_before` / `pause_after` 插入静音间隙，拼接成完整旁白音轨，并换算为 25 fps 帧级时间轴与章节索引（`parts` 模式下按小问生成章节）。
- **产出**：`output/build/narration.wav`、`output/timeline.json`、`output/chapters.json`。

### 阶段 5：纸面数学排版与矢量几何逐帧合成
- **数学排版工具**：[typography.py](typography.py) + [formula_layout.py](formula_layout.py) + `Pillow==12.3.0`，调用系统字体 `Songti.ttc`、`Times New Roman.ttf`、`Times New Roman Italic.ttf`、`STIXGeneral.otf`（可通过 `DAILY_VIDEO_FONTS` 指定目录）。支持中西文零空格混排、斜体变量、多字符下标 `_{...}`、叠置分式与带顶线根式。
- **一源矢量几何引擎**：[tools/geometry_engine.py](tools/geometry_engine.py)
  - 视频帧渲染使用 `render_video_frame()`（`Pillow` 2× 超采样抗锯齿），内置 `smart_label_point()` 最大空白扇区标签避让与 `video_only` 图层过滤；
  - 静态 600 DPI 印刷配图使用 `render_static()`（基于 `PyMuPDF==1.28.2` 真矢量输出）。
- **帧合成**：[paper_renderer.py](paper_renderer.py) 的 `HybridPaperV4Compositor`（单问）与 `run_multipart()`（多问）逐帧合成 2560×1440 RGB24 图像流送入编码管道，同时自动导出关键帧到 `output/check_frames/*.png` 供视觉检查。

### 阶段 6：H.264 视频编码与解码自检
- **工具**：`ffmpeg`（路径可在 `local.json` 的 `ffmpeg` 字段或环境变量 `DAILY_VIDEO_FFMPEG` 中指定）。
- **编码参数**：`libx264`（`-preset fast -crf 16`）、恒定 25 fps、`-g 50 -keyint_min 25 -sc_threshold 0`（2 秒关键帧间隔）、`-bf 0`（无 B 帧，兼容移动端硬解与精确拖动）、`-colorspace bt709 -color_primaries bt709 -color_trc bt709 -color_range tv`、`yuv420p`、`aac 128k`、`-movflags +faststart`。
- **自检与原子落盘**：编码先写入 `output/build/render.tmp.mp4`，再执行 `ffmpeg -v error -xerror -i render.tmp.mp4 -f null -` 全流无错解码验证，通过后才替换生成最终的 `output/lesson.mp4`。

### 阶段 7：语音核对、视觉抽帧与回归验收
- **视觉抽帧目检**：直接查看 `output/check_frames/*.png`，核对公式折行、分式字号、几何角标避让与辅线渐绘状态。
- **ASR 语音一致性核对**：使用 `mlx-community/Qwen3-ASR-0.6B-bf16` 对音频做转写比对（旧管线入口 `sh run.sh asr <lesson.json>`）。
- **环境与单元测试**：
  - `sh run.sh doctor`：检查 `uv`、Python、字体、`ffmpeg` 与本机模型缓存；
  - `verify_pedagogy.py`：波利亚教学结构校验；
  - `verify_high_resolution.py`：高分辨率文字/公式排版校验；
  - `verify.py`：综合端到端校验。

---

## 工具、依赖与本地模型清单

### 系统与运行环境
- **硬件与系统**：Apple Silicon macOS（MLX 推理依赖 Apple Silicon 统一内存）
- **运行时与 CLI**：`uv`、`Python 3.12`、`ffmpeg`
- **系统字体**：`Songti.ttc`、`Times New Roman.ttf`、`Times New Roman Italic.ttf`、`STIXGeneral.otf`（默认读取系统字体目录，或通过 `DAILY_VIDEO_FONTS` 指定）

### Python 依赖（见 [requirements.txt](requirements.txt)）
- `mlx-audio==0.6.1`：本地 TTS 合成、强制对齐与 ASR 推理框架
- `soundfile==0.14.0`：WAV 音频读写
- `numpy==2.5.4`：音频波形拼接、静音填充与尾音能量计算
- `Pillow==12.3.0`：2560×1440 纸面排版、公式渲染与 2× 超采样几何绘图
- `PyMuPDF==1.28.2`：`tools/geometry_engine.py` 静态 600 DPI 真矢量导出
- `cn2an==0.5.24`：阿拉伯数字转中文口语读音预处理

### 本地 MLX 模型（HuggingFace）
- **语音合成**：`mlx-community/Qwen3-TTS-12Hz-0.6B-Base-bf16`
- **字级对齐**：`mlx-community/Qwen3-ForcedAligner-0.6B-4bit`
- **语音核对**：`mlx-community/Qwen3-ASR-0.6B-bf16`

---

## 两条管线说明（新旧入口区别）

| 入口 | 定位 | 适用场景 | 核心能力差异 |
| :--- | :--- | :--- | :--- |
| [paper_renderer.py](paper_renderer.py) | **主力新版渲染器（推荐）** | 初中课内/压轴单问与多问联动讲解 | 统一白纸面左右分区、逐字书写擦除、字级强制对齐、`*.geom.json` 一源矢量图层、图形脉冲蓝点引导 |
| [pipeline.py](pipeline.py) / [run.sh](run.sh) | **早期兼容管线** | 旧版 `lesson.json` 维护与环境诊断 | 提供 `doctor`、`preview`、`voice`、`render`、`asr`、`publish` 子命令 |

---

## 快速开始

### 1. 准备私有声线与环境配置
`local.json` 已被 `.gitignore` 忽略，不会提交到仓库：

```sh
cp local.example.json local.json
# 编辑 local.json，填入已授权的参考录音（.wav）、对应逐字稿（.txt）及 ffmpeg 路径
```

### 2. 运行内置四问综合题示例（《新定义：k倍四边形》）

```sh
uv run --no-project --python 3.12 \
  --with-requirements requirements.txt \
  python paper_renderer.py examples/k_quad_demo/storyboard.json --config local.json
```

若本机已缓存依赖与模型，可加离线环境变量跳过联网检查：

```sh
HF_HUB_OFFLINE=1 UV_OFFLINE=true uv run --no-project --python 3.12 \
  --with-requirements requirements.txt \
  python paper_renderer.py examples/k_quad_demo/storyboard.json --config local.json
```

渲染完成后，成片与中间产物生成在 `examples/k_quad_demo/output/`：
- `lesson.mp4`：最终可播放成片
- `chapters.json` / `timeline.json`：章节与帧级时间轴
- `audio.json` / `alignment.json`：TTS 清单与字级对齐结果
- `check_frames/*.png`：关键节点抽帧检查图

### 3. 使用旧版管线诊断环境或运行历史示例

```sh
sh run.sh doctor
sh run.sh preview examples/polya/lesson.json
```

> 注：`run.sh` 默认设置 `HF_HUB_OFFLINE=1` 与 `UV_OFFLINE=true`。新机器首次下载依赖或模型时，请显式设置 `HF_HUB_OFFLINE=0 UV_OFFLINE=false`。

---

## 目录说明

- [paper_renderer.py](paper_renderer.py)：新版纸面动态书写与多小问 `.geom.json` 渲染主入口
- [tools/geometry_engine.py](tools/geometry_engine.py)：统一矢量几何渲染引擎（视频 2× 超采样动态图层 + 静态 600 DPI 真矢量）
- [typography.py](typography.py) / [formula_layout.py](formula_layout.py)：中西文混排、多字符下标 `_{...}`、叠置分式与带顶线根式引擎
- [pipeline.py](pipeline.py) / [run.sh](run.sh)：早期分镜管线与诊断/ASR 工具入口
- [verify.py](verify.py) / [verify_pedagogy.py](verify_pedagogy.py) / [verify_high_resolution.py](verify_high_resolution.py)：教学逻辑、清晰度与端到端校验脚本
- [high_resolution.py](high_resolution.py)：高密度题面渲染辅助模块
- [examples/](examples/)：公开脱敏分镜与几何样例（`k_quad_demo/`、`polya/`、`lesson.json`）
- [初中课内题讲解规范.md](初中课内题讲解规范.md)：波利亚四步法讲题与 v5 纸面分镜制作规范
- [PROVENANCE.json](PROVENANCE.json)：仓库来源与脱敏说明

## 开源协议

[MIT License](LICENSE)
