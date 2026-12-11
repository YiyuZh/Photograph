# 智摄本地预处理工具（`zhishe-preprocessor`）

把本地视频整理成符合 `zhishe-package/2` 契约的分析包（镜头切分、清晰度择优关键帧、CIELAB 色彩/曝光指标、联系表、可选字幕/转写），并支持通过 API 令牌直接上传到智摄服务端。

底层使用 `PyAV`（自带 FFmpeg，无需额外安装系统 `ffmpeg`/`ffprobe`）、`PySceneDetect`、`OpenCV`、`Pillow` 与 `Typer + Rich`。

## 安装

在仓库根目录执行：

```powershell
uv sync --all-packages --all-groups
```

### 可选：本地语音转写（`faster-whisper`）

如需启用 `--transcribe` 对口播视频做本地转写，安装可选依赖组 `asr`：

```powershell
uv sync --package zhishe-preprocessor --extra asr
```

首次转写会自动下载对应 `whisper` 模型权重（默认 `small`，可选 `tiny` / `base` / `small` / `medium` / `large-v3`）。不安装 `asr` 不影响其他功能，也随时可以通过 `--transcript` 导入外部 `.txt` / `.srt` / `.vtt` 字幕文件。

## 使用方式

### 1. 拖拽 / 交互启动（Windows 推荐）

直接把视频文件拖到仓库根目录的 `启动本地预处理工具.bat` 上，或双击按提示操作。对应命令：

```powershell
uv run --package zhishe-preprocessor zhishe start [视频路径]
```

### 2. 一行命令打包（`zhishe build`）

```powershell
uv run --package zhishe-preprocessor zhishe build path/to/video.mp4 --type reference
```

常用参数：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--type`, `-t` | `reference` | 任务类型：`reference`（拆解参考视频）或 `improve`（优化我的视频） |
| `--title` | 视频文件名 | 任务标题 |
| `--out` | `<视频旁>/<文件名>_分析包` | 输出目录；同时生成同名 `.zip` |
| `--sensitivity` | `standard` | 镜头切分敏感度：`low` / `standard` / `high` |
| `--transcript` | 无 | 导入已有字幕文件（`.txt` / `.srt` / `.vtt`） |
| `--transcribe` | 关 | 使用 `faster-whisper` 本地转写口播 |
| `--whisper-model` | `small` | 转写模型：`tiny` / `base` / `small` / `medium` / `large-v3` |
| `--upload` / `--no-upload` | 已登录则上传 | 生成后是否直接上传到服务端 |
| `--task` | 新建任务 | 上传并覆盖到指定任务编号（整数 ID） |
| `--open` / `--no-open` | `--open` | 上传成功后是否在浏览器打开任务页 |

### 3. 只查看视频元信息（`zhishe probe`）

```powershell
uv run --package zhishe-preprocessor zhishe probe path/to/video.mp4
```

## 连接服务端并自动上传

1. 在智摄网页进入 **设置 -> 本地工具连接**，生成一个访问令牌（前缀 `zs_`，只显示一次）。
2. 在本机执行登录命令保存服务器地址和令牌：

```powershell
uv run --package zhishe-preprocessor zhishe login https://photo.zenithy.art --token <你的令牌>
```

配置保存在用户目录：
- Windows：`%APPDATA%\zhishe\config.json`
- Linux / macOS：`$XDG_CONFIG_HOME/zhishe/config.json`（默认 `~/.config/zhishe/config.json`）

也可通过环境变量临时指定（不写入配置文件）：`ZHISHE_SERVER` 与 `ZHISHE_TOKEN`。

退出并删除本机令牌：

```powershell
uv run --package zhishe-preprocessor zhishe logout
```

## 产物结构

处理完成后会在输出目录及同名 ZIP 中生成：

```text
<视频名>_分析包/
  package.json          # zhishe-package/2 完整元信息、镜头、色彩与节奏指标
  contact_sheet.jpg     # 带编号与时间码的联系表
  summary.md            # 可读摘要
  transcript.txt        # 可选，导入或转写的字幕文本
  keyframes/
    shot_001_1.jpg      # 每个镜头的代表帧（清晰度择优、避开淡入淡出和极暗/过曝）
    ...
```

详细字段规范见仓库根目录的 [`分析包契约说明_智摄.md`](../分析包契约说明_智摄.md)。
