# 智摄本地预处理工具

这是一套面向智摄项目的本地预处理工具首批代码骨架。

当前这批实现优先解决 4 件事：

1. 用 `ffprobe` 稳定读取本地视频元信息
2. 根据任务类型、预设和上传档位生成处理计划
3. 用 `ffmpeg` 执行全局抽帧、镜头切分、片段代表帧择优和 Contact Sheet 生成
4. 在真正导出前预估分析包体积和处理风险，并生成标准分析包目录 / zip

当前仍然没有把 transcript 自动生成和更复杂的镜头理解全部接完。  
但本轮已经补上了：

1. 可选音频导出
2. `build_diagnostics.json` 处理诊断日志
3. 导出后本地契约自校验
4. 目标时长导向的短片段合并
5. 等间距 Contact Sheet 选帧
6. 片段代表帧 `thumbnail -> midpoint fallback` 双策略

这是刻意分批推进：先把最关键的执行层、标准分析包输出和可排错性做稳，再继续扩展更多可选模块。

## 目录

```text
preprocessor/
  app/
    main.py
    config.py
    pipeline.py
    services/
      manifest.py
      planner.py
      video_probe.py
  presets/
    default.json
    reference.json
    improve.json
```

## 运行方式

如果你是在 Windows 本机上直接用，最简单的入口是双击根目录里的：

```text
D:\apps\Photography\启动本地预处理工具.bat
```

它会自动打开交互式启动器，按提示输入视频路径、任务类型和输出目录即可。

在 `Photography` 根目录下执行：

```bash
python -m preprocessor.app.main inspect \
  --input "/path/to/video.mp4" \
  --task-type reference \
  --preset reference \
  --package-profile standard_upload
```

如果要把计划输出到文件：

```bash
python -m preprocessor.app.main inspect \
  --input "/path/to/video.mp4" \
  --task-type improve \
  --preset improve \
  --package-profile minimal_upload \
  --output-json "./output/demo_plan.json"
```

如果要真正生成标准分析包：

```bash
python -m preprocessor.app.main build \
  --input "/path/to/video.mp4" \
  --task-type reference \
  --preset reference \
  --package-profile standard_upload \
  --output-dir "./output/demo_task" \
  --zip
```

如果你已经有外部 transcript，也可以一并带入：

```bash
python -m preprocessor.app.main build \
  --input "/path/to/video.mp4" \
  --task-type improve \
  --preset improve \
  --package-profile minimal_upload \
  --transcript-file "/path/to/transcript.txt" \
  --zip
```

## 可选参数

- `--task-type`：`reference` / `improve`
- `--preset`：`default` / `reference` / `improve`
- `--package-profile`：`high_quality` / `standard_upload` / `minimal_upload`
- `--tool-version`：写入 manifest 预览的工具版本
- `--output-json`：把 dry-run 计划保存为 JSON
- `--output-dir`：指定分析包输出目录
- `--zip`：额外生成 `analysis_package.zip`
- `--transcript-file`：把外部 transcript 复制进分析包

## 一键启动器说明

根目录新增了：

```text
启动本地预处理工具.bat
```

它会调用：

```text
preprocessor/launcher.py
```

当前一键启动器提供两种模式：

- `inspect`
- `build`

默认会优先走 `build`，并让你交互填写：

- 本地视频路径
- `task_type`
- `preset`
- `package_profile`
- 输出目录
- 是否生成 ZIP
- 是否带入外部 transcript

## 依赖说明

- 代码本身只使用 Python 标准库
- 视频探测依赖本机可执行的 `ffprobe`
- 执行层依赖本机可执行的 `ffmpeg`

如果本机还没有 `ffprobe` 或 `ffmpeg`，CLI 会给出明确提示。  
如果当前 `preset + package_profile` 组合允许且视频本身有音轨，`build` 还会额外导出：

- `audio.m4a`

同时会生成：

- `build_diagnostics.json`
  - 记录每一步执行状态
  - 标记哪些步骤成功、降级或跳过
  - 给出本地契约自校验结果

后续批次会继续接入 transcript 自动生成和更细的镜头策略。

本轮的质量增强重点是：

- 片段代表帧不再固定只取中点
- 镜头切分会先尝试向目标片段时长合并
- Contact Sheet 不再只拿前几张全局帧，而是从全量关键帧里均匀采样

## 当前会输出什么

执行 `build` 后，输出目录里会看到：

```text
analysis_package/
  task_manifest.json
  metadata.json
  segments.json
  build_diagnostics.json
  contact_sheet.jpg
  frames/
  segment_keyframes/
  audio.m4a            # 如果当前计划启用了音频导出且导出成功
  transcript.txt        # 如果提供了 --transcript-file
analysis_package.zip    # 如果加了 --zip
```

## 本地自校验规则

`build` 完成后，本地工具会自动按云端当前约定做一轮自校验，重点检查：

- `task_manifest.json` 是否字段齐全
- `metadata.json` 是否包含稳定的 `duration_sec / fps / frame_count / segment_count`
- 是否提供 `contact_sheet.jpg` 或至少一张 `frames/*.jpg`
- `segments.json` 数量是否和 `metadata.segment_count` 对齐
- 每个 segment 的 `start_sec / end_sec / duration_sec / keyframe_path` 是否合理

如果出现阻断级错误，CLI 会直接返回失败；如果只是 `transcript` / `audio` 缺失，则写入诊断日志并按降级路径继续。

## build_diagnostics.json 现在会告诉你什么

当前诊断日志会重点写出：

- `segment_keyframes`
  - 每个片段用了哪种策略取代表帧
  - `candidate_frames`
  - `sample_fps`
- `scene_detection`
  - 原始切点数
  - 合并前片段数 / 合并后片段数
  - 是否回退到 duration fallback
  - 回退原因
- `contact_sheet`
  - 当前选帧策略
  - 实际选了哪些全局帧
  - 缩略图数量
- `transcript_status`
  - `success` / `skipped`
- `audio_status`
  - `success` / `warning` / `skipped`
