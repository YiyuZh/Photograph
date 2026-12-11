# 智摄云端轻服务（`zhishe-server`）

FastAPI + Jinja2 + SQLAlchemy 2 + Alembic + SQLite（含 FTS5 trigram 全文检索）的单用户视频拆解与优化工作台，无前端构建步骤，适配 2 核 2 GB 轻量云服务器。

## 本地开发运行

在仓库根目录安装工作区依赖并启动：

```powershell
uv sync --all-packages --all-groups
uv run --package zhishe-server uvicorn --factory app.main:create_app --host 127.0.0.1 --port 18120 --reload
```

- 页面入口：`http://127.0.0.1:18120/login`
- 健康检查：`http://127.0.0.1:18120/healthz`（返回 `{"status": "ok"}`）
- 开发模式（`APP_ENV=development`）默认账号 `admin` / `admin`，数据写入 `server/data/`。

## 环境变量

从 `server/.env.example` 复制为 `server/.env`：

| 变量 | 说明 | 生产环境要求 |
| --- | --- | --- |
| `APP_ENV` | `development` 或 `production`（`docker-compose.yml` 强制设为 `production`） | `production` |
| `SECRET_KEY` | Session 签名密钥 | 必填，至少 32 位随机字符 |
| `ADMIN_USERNAME` | 初始管理员用户名（兼容旧名 `DEFAULT_USERNAME`） | 默认 `admin` |
| `ADMIN_PASSWORD` | 初始管理员密码（兼容旧名 `DEFAULT_PASSWORD`），仅首次建账号生效 | 必填，至少 10 位且非弱密码 |
| `MAX_UPLOAD_MB` | 单个分析包 ZIP 大小上限，单位 MB（兼容 `MAX_PACKAGE_UPLOAD_MB`） | 默认 `100` |
| `TIME_ZONE` | 展示时区 | 默认 `Asia/Shanghai` |
| `SHARED_CADDY_NETWORK` | 供 Docker Compose 接入共享网关的网络名 | 默认 `shared_gateway` |

## Docker 运行

构建上下文为仓库根目录（因为需要同时打包 `contract/` 与 `server/`）：

```bash
cd server
cp .env.example .env   # 填入强 SECRET_KEY 与 ADMIN_PASSWORD
docker compose up -d --build
curl -fsS http://127.0.0.1:18120/healthz
```

容器特性：
- 非 root 用户 `zhishe`（UID 默认 `1000`，可通过 `APP_UID` 覆盖）
- 数据卷：`./data:/app/server/data`（包含 `zhishe.db` 与 `tasks/`）
- 资源限制：`mem_limit: 384m`、`cpus: 1.0`
- 日志：`json-file` 轮转（10 MB × 3）

完整部署、网关接入、备份与回滚步骤见 [`本地预览与云服务器部署手册_智摄.md`](../本地预览与云服务器部署手册_智摄.md)。

## 目录说明

- `app/main.py`：应用工厂 `create_app()`、中间件（同源校验、Session、请求体大小限制）、异常处理
- `app/models.py`、`migrations/`：SQLAlchemy 2 数据模型与 Alembic 迁移（启动时自动升级）
- `app/routes/`：`auth`、`tasks`、`library`（知识库与 Prompt 模板）、`admin`（设置、令牌、备份）、`api`（`/healthz`、`/api/me`、`/api/packages`）
- `app/services/`：分析包流式导入校验、沙箱 Jinja Prompt 渲染、JSON + 标题双轨报告解析、FTS5 搜索、SQLite 在线快照备份
- `app/templates/` & `app/static/`：Jinja2 页面、“看片台印样”样式系统、手绘 SVG 标记与图标雪碧图
- `knowledge/`：内置知识库 Markdown（启动时同步进数据库，说明见 `knowledge/README.md`）
- `prompts/`：内置默认 Prompt 模板（`reference_default.md`、`improve_default.md`）

## 测试

```powershell
uv run pytest server/tests -q
```
