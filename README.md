# 智摄（Zhishe / Photography）

个人视频拆解与优化工作台：本地把视频整理成轻量分析包，网页生成结构化 Prompt 并随附关键帧交给大模型，再把回答回填整理成可执行报告、沉淀进知识库。

- **定位**：不在云端重处理原视频，也不托管大模型 API；重活在本地，深度理解交给用户自己选的大模型，云端轻服务只负责组织流程、生成 Prompt、结构化回填与知识归档。
- **架构**：`uv` monorepo，包含 3 个包：
  - [`contract/`](contract/)（`zhishe-contract`）：本地与云端共用的分析包 Pydantic 契约（`zhishe-package/2`）
  - [`preprocessor/`](preprocessor/)（`zhishe-preprocessor`）：本地视频预处理 CLI（PyAV + PySceneDetect + OpenCV + Pillow + Typer/Rich + 可选 `faster-whisper`）
  - [`server/`](server/)（`zhishe-server`）：云端轻服务（FastAPI + Jinja2 + SQLAlchemy 2 + Alembic + SQLite FTS5 trigram）

## 快速开始

### 环境准备

需要 Python 3.12+ 与 [uv](https://docs.astral.sh/uv/)（无需额外安装系统 `ffmpeg`/`ffprobe`，PyAV 自带 FFmpeg）：

```powershell
uv sync --all-packages --all-groups
```

### 启动本地开发服务

```powershell
uv run --package zhishe-server uvicorn --factory app.main:create_app --host 127.0.0.1 --port 18120 --reload
```

访问 `http://127.0.0.1:18120/login`（开发模式默认账号 `admin` / `admin`；生产模式会拒绝默认密钥和弱密码）。

### 使用本地预处理工具

- **最简单**：把视频拖到根目录的 [`启动本地预处理工具.bat`](启动本地预处理工具.bat) 上，按提示选择任务类型即可生成 `<视频名>_分析包.zip`。
- **命令行**：

```powershell
# 登录服务器（先在网页“设置 -> 本地工具连接”生成令牌）
uv run --package zhishe-preprocessor zhishe login https://photo.zenithy.art --token <你的令牌>

# 生成分析包（已登录时默认自动上传并打开任务页）
uv run --package zhishe-preprocessor zhishe build path/to/video.mp4 --type reference
```

更多参数与本地转写安装见 [`preprocessor/README.md`](preprocessor/README.md)。

### 运行测试

```powershell
uv run pytest -q
```

## 文档导航

| 文档 | 说明 |
| --- | --- |
| [`本地预览与云服务器部署手册_智摄.md`](本地预览与云服务器部署手册_智摄.md) | 本地开发、Docker 预览、云服务器部署、Caddy 网关接入、备份与回滚 |
| [`分析包契约说明_智摄.md`](分析包契约说明_智摄.md) | `zhishe-package/2` 目录结构、字段定义与校验规则 |
| [`preprocessor/README.md`](preprocessor/README.md) | 本地预处理工具命令、参数、可选转写与上传配置 |
| [`server/README.md`](server/README.md) | 云端轻服务目录、环境变量与运行说明 |
| [`PRODUCT.md`](PRODUCT.md) | 产品上下文、使用场景与原则 |
| [`DESIGN.md`](DESIGN.md) | Web 端视觉设计系统（看片台印样） |
| [`任务记忆文档.md`](任务记忆文档.md) | 项目当前基线与协作入口 |
| [`项目文件索引.md`](项目文件索引.md) | 代码与文档结构索引 |
