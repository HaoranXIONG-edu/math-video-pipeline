# math-video-pipeline

面向初中数学（及竞赛/压轴题）的**纸面动态书写与矢量几何联动讲题视频生成 Pipeline**，基于 **波利亚解题四步法**（`understand → plan → execute → review`）与 Apple Silicon MLX 本地语音链构建。

## 核心特性

- **2560×1440 @ 25 fps 高清纸面排版**：统一白纸面左右分区（左侧分步推导 + 右侧 2× 超采样抗锯齿矢量几何图），原生支持中文宋体、Times New Roman 斜体变量、STIXGeneral 数学符号、叠置分式与带顶线根式。
- **一源声明式矢量几何与图形脉冲引导**：通过 `.geom.json` 描述点、基线、虚线辅助线、直角标与数字角标（`∠1～∠4`），支持随旁白节奏同步触发：
  - `stem_highlights`：顶部题干按词动态划线；
  - `geom_layers`：虚线辅助线、角弧渐绘；
  - `pulse_elements`：线段、角弧、直角标变色加粗脉冲闪烁 + **图形引导蓝点**，将学生视线牵引至几何要素；
  - `segment_labels`：动态代数长度标注（自动推至线段外侧避让点字母）。
- **本人声线克隆与字级声画对齐**：
  - 使用 `Qwen3-TTS-12Hz-0.6B-Base-bf16` 按短句合成语音，带尾音留白防吞字；
  - 使用 `Qwen3-ForcedAligner-0.6B-4bit` 生成字级时间戳驱动书写擦除与几何动画；
  - 支持 `Qwen3-ASR-0.6B-bf16` 逐段转写核对合成语音与讲稿一致性。
- **合规 H.264 播放输出**：恒定 25 fps、2 秒关键帧、无 B 帧、BT.709、`faststart`，可直接用于网页端播放或转码 HLS 分片。

## 环境要求

- **硬件与系统**：Apple Silicon macOS（MLX 语音合成与对齐依赖 Apple Silicon）
- **工具**：`uv`、`Python 3.12`、`ffmpeg`
- **字体**：系统须具备 `Songti.ttc`、`Times New Roman.ttf`、`Times New Roman Italic.ttf`、`STIXGeneral.otf`（可通过环境变量 `DAILY_VIDEO_FONTS` 指定字体目录）

## 快速开始

1. **准备私有声线配置**（不会提交到 Git）：

   ```sh
   cp local.example.json local.json
   # 编辑 local.json，填入你本人授权的参考录音（.wav）及对应逐字稿（.txt）路径
   ```

2. **运行内置四问综合题示例（《新定义：k倍四边形》）**：

   ```sh
   uv run --no-project --python 3.12 \
     --with-requirements requirements.txt \
     python paper_renderer.py examples/k_quad_demo/storyboard.json --config local.json
   ```

   渲染完成后，成片与中间产物将生成在 `examples/k_quad_demo/output/`（`lesson.mp4`、`chapters.json`、`audio.json`、`alignment.json`、`timeline.json`）。

3. **编写自己的题目分镜**：
   - 参考 [examples/k_quad_demo/storyboard.json](examples/k_quad_demo/storyboard.json)（多问综合题）或 [examples/polya/lesson.json](examples/polya/lesson.json)（早期单问示例）；
   - 教学逻辑、防剧透规则、数字角标与口播禁忌见 [初中课内题讲解规范.md](初中课内题讲解规范.md)。

## 目录说明

- `paper_renderer.py`：新版纸面动态书写与多小问 `.geom.json` 渲染主入口
- `tools/geometry_engine.py`：统一矢量几何渲染引擎（支持静态 600 DPI 与视频 2× 超采样动态图层）
- `typography.py` / `formula_layout.py`：中西文混排、多字符下标 `_{...}`、叠置分式与带顶线根式引擎
- `pipeline.py` / `verify*.py`：早期分镜管线与清晰度/教学/语音核验工具
- `examples/`：公开脱敏分镜与几何样例
- `初中课内题讲解规范.md`：波利亚四步法讲题与 v5 纸面分镜制作规范

## 开源协议

[MIT License](LICENSE)
