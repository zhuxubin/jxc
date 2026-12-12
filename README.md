# 进销存系统

## 项目简介

进销存系统的基础骨架：登录认证 + 基于角色的权限控制（RBAC）。已包含用户、角色、菜单三个系统管理模块，后续业务模块（采购、销售、库存等）按下文「新增业务模块接入」挂载即可。

## 技术栈

- 后端：Python 3.12、FastAPI、SQLAlchemy（async）、Alembic、MySQL 8（Docker）、uv
- 前端：Vite、React 18、TypeScript、antd 5、ProComponents、zustand、react-router 6
- 测试：pytest、vitest

## 目录结构

```
.
├── docker-compose.yml     # MySQL（自动创建 jxc 与 jxc_test 两个库）
├── .env.example           # 环境变量模板
├── backend/               # FastAPI 后端
│   ├── app/api/           # 路由（使用 require_perm 声明权限）
│   ├── app/core/deps.py   # get_current_user / require_perm
│   ├── app/scripts/seed.py            # 种子入口
│   ├── app/scripts/demo_data.py       # 一键清库 + 生成演示数据
│   ├── app/scripts/seeds/             # 各模块菜单/按钮种子
│   ├── alembic/           # 数据库迁移
│   └── tests/
└── frontend/              # Vite + React 前端
    └── src/
        ├── router/registry.tsx        # 页面组件注册表
        ├── components/Auth.tsx        # 按钮级权限组件
        └── hooks/usePermission.ts
```

## 快速开始

前置依赖：Docker、[uv](https://docs.astral.sh/uv/)、Node.js 20.19+ 或 22.12+（Vite 8 的最低要求）。

1. 准备环境变量：

   ```bash
   cp .env.example .env
   ```

   生成随机的 `JWT_SECRET` 并写入 `.env`（占位值或短于 32 字节时后端拒绝启动；以下命令在 macOS 与 Linux 均可用）：

   ```bash
   python3 - <<'PY'
   import pathlib, re, secrets
   p = pathlib.Path(".env")
   p.write_text(re.sub(r"(?m)^JWT_SECRET=.*$", "JWT_SECRET=" + secrets.token_urlsafe(48), p.read_text()))
   PY
   ```

2. 启动 MySQL 与 Langfuse（首次启动会初始化 `jxc` 与 `jxc_test` 两个库，并为 Langfuse 自动创建组织、项目和登录账号；Langfuse 依赖的镜像较多，首次拉起需要等待一段时间）：

   ```bash
   docker compose up -d
   ```

   等待容器状态变为 healthy（`docker compose ps` 查看）。

   Langfuse 控制台在 http://localhost:3000 ，默认账号 `admin@jxc.local` / `jxc-admin-123`（可用 `.env` 的 `LANGFUSE_INIT_USER_*` 修改）。智能助手每轮对话都会上报一条 trace，按会话（session）和登录用户（user）归属。把 `.env` 里的 `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` 清空，或设 `LANGFUSE_TRACING_ENABLED=false`，即可关闭追踪，其他功能不受影响。

3. 后端：安装依赖、迁移、写入种子数据、启动（监听 8000 端口）：

   ```bash
   cd backend
   uv sync
   uv run alembic upgrade head
   uv run python -m app.scripts.seed
   uv run uvicorn app.main:app --reload
   ```

4. 前端（新开一个终端，监听 5173 端口，`/api` 自动代理到后端）：

   ```bash
   cd frontend
   npm i
   npm run dev
   ```

5. 浏览器打开 http://localhost:5173 ，用默认账号登录。

## 线上部署（Docker Compose）

生产编排文件是 `docker-compose.prod.yml`：`mysql` + `backend`（uvicorn 镜像）+ `web`（nginx 托管前端静态文件并把 `/api` 反代到后端）。前端与接口同源，因此后端不需要 CORS 配置。

前置：服务器安装 Docker 与 Compose 插件，放行 80 端口。

1. 拉代码并准备环境变量（`.env` 不随仓库分发，必须在服务器上单独创建）：

   ```bash
   cp .env.example .env
   python3 -c "import secrets;print(secrets.token_urlsafe(48))"   # 生成 JWT_SECRET
   ```

   至少修改：`JWT_SECRET`（占位值或短于 32 字节后端会拒绝启动）、`MYSQL_ROOT_PASSWORD`、`MYSQL_PASSWORD`、`ARK_API_KEY`、`ARK_MODEL`（不填则 AI 助手不可用）。`MYSQL_HOST` 保持 `127.0.0.1` 即可，`backend` 容器内会被覆盖为 `mysql`。生产编排不包含 Langfuse，若不接追踪请把 `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` 留空。

2. 构建并启动（首次会初始化空库 `jxc`）：

   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   docker compose -f docker-compose.prod.yml ps      # 等 mysql healthy、backend healthy
   ```

3. 执行迁移并写入种子（菜单、admin 账号、默认仓库）：

   ```bash
   docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head
   docker compose -f docker-compose.prod.yml run --rm backend python -m app.scripts.seed
   ```

4. 访问 `http://<服务器IP>`，用 `admin` / `.env` 中 `ADMIN_INITIAL_PASSWORD` 登录，并立即修改密码。

### 国内服务器构建加速

初次构建卡在 `FROM python:3.12-slim`（拉取几十 MB 却长时间 0 字节）说明到 Docker Hub 不通，需要先配镜像加速器，配置文件 `/etc/docker/daemon.json`：

```json
{
  "registry-mirrors": ["https://<你的ID>.mirror.aliyuncs.com"]
}
```

加速地址在阿里云控制台「容器镜像服务 ACR → 镜像工具 → 镜像加速器」领取（仅同地域 ECS 可用），改完执行 `systemctl daemon-reload && systemctl restart docker`。

pip / npm 依赖同理，在 `.env` 中追加（compose 会作为构建参数传给 Dockerfile；留空则用官方源）：

```bash
PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
NPM_REGISTRY=https://registry.npmmirror.com
```

> 后端镜像不直接用 `uv sync` 装依赖，而是先用 `uv export` 从 `uv.lock` 导出锁定版本、再用 pip 从镜像源安装——uv 自身会固定按 lock 里记录的 pypi 地址下载，改不了源。

常用运维命令：

```bash
# 更新代码后重新发布（有表结构变更时再跑一次 alembic upgrade head）
git pull && docker compose -f docker-compose.prod.yml up -d --build

# 查看日志
docker compose -f docker-compose.prod.yml logs -f backend

# 备份 / 恢复数据库
docker compose -f docker-compose.prod.yml exec mysql sh -c 'exec mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction --databases "$MYSQL_DATABASE"' > backup.sql
docker compose -f docker-compose.prod.yml exec -T mysql sh -c 'exec mysql -uroot -p"$MYSQL_ROOT_PASSWORD"' < backup.sql
```

注意：

- MySQL 端口没有映射到宿主机，只能在 compose 网络内访问；如确需外部连接，请自行加 `ports` 并绑定 `127.0.0.1`。
- `docker/mysql/init` 里的 `01-test-db.sql` 会顺带创建空的 `jxc_test` 库（仅首次初始化生效），线上可忽略。
- 想换端口用 `HTTP_PORT`（如 `HTTP_PORT=8080`）；换成域名 + HTTPS 时，在 nginx 前加一层 443 配置或用 Caddy/云负载均衡终止 TLS，并把 `docker/nginx/default.conf` 的 `listen 80` 保留为内网入口即可。
- 聊天接口是 SSE 流式输出，`docker/nginx/default.conf` 里已设 `proxy_buffering off`，自建反代时不要漏掉。

## 默认账号

- 用户名：`admin`
- 密码：`admin123`（来自 `.env` 中的 `ADMIN_INITIAL_PASSWORD`，仅在 seed 首次创建 admin 时生效）

admin 是超级管理员，登录后请先修改密码。新建用户的用户名需 3-64 位（字母、数字、下划线），密码 6-64 位。

## 演示数据（重置数据库）

`backend/app/scripts/demo_data.py` 把当前数据库一键重置为「RBAC 种子 + 近一个月的进销存演示数据」，适合本地演示、联调和 UI 走查。

> ⚠️ 该脚本会 **TRUNCATE 所有数据表**（`alembic_version` 除外，不重建表结构），自增主键回到 1。执行前请确认 `.env` 指向的是本地库。

```bash
cd backend
uv run python -m app.scripts.demo_data --yes            # 清空并生成最近 30 天数据（含今天）
uv run python -m app.scripts.demo_data --yes --days 60  # 自定义覆盖天数
MYSQL_DATABASE=jxc_test uv run python -m app.scripts.demo_data --yes   # 在测试库上试跑
```

参数：

| 参数 | 说明 |
| --- | --- |
| `--yes` / `-y` | 跳过交互确认；非交互环境（CI、脚本嵌套）必须显式传入，否则直接退出 |
| `--days N` | 业务单据覆盖「今天往前 N 天」到「今天」，默认 30 |

执行过程（带进度条）：

1. `[1/3]` 清空全部表并重置自增；
2. `[2/3]` 复用 `app.scripts.seed` 写入菜单/按钮种子、admin 超级管理员与默认仓库；
3. `[3/3]` 进度条依次推进三个阶段——生成基础资料（约 22 分类 / 96 商品 / 249 规格 / 24 供应商 / 50 客户 / 2 仓库）、期初建账（覆盖全部规格）、逐日生成业务单据（采购 / 销售 / 采购退货 / 销售退货 / 周期盘点，含少量未审核草稿）；
4. 结束后打印各表行数与总耗时。

进度条在终端里原地刷新并显示百分比与当前明细（如「12-12 采购 3 / 销售 11 / 退货 2」）；输出被重定向到文件或在 CI 中运行时，改为按 10% 节流逐行打印，不会刷屏。

数据自洽性：所有库存变更都经 `services.stock.adjust_stock` 写入流水，因此 `biz_stock.qty` 等于该规格流水累计，进销存报表期末数量等于库存合计，退货数量不会超过原单可退量。脚本使用固定随机种子，重复执行得到同一批数据。登录账号仍为 `admin / admin123`（取 `.env` 的 `ADMIN_INITIAL_PASSWORD`）。

注意：脚本会先清空全库，**不要在多个终端同时对同一个库执行**（会互相清表导致数据错乱）；需要并行验证时请在 `jxc_test` 上跑。

## 运行测试

后端测试使用 `jxc_test` 库（需先 `docker compose up -d`）：

```bash
cd backend && uv run pytest
```

前端测试：

```bash
cd frontend && npx vitest run     # 等价于 npm test
```

## 权限模型说明

- **关系**：用户 → 角色 → 菜单/按钮。用户可拥有多个角色，角色勾选若干菜单（目录 D / 页面 M）和按钮（B），用户的权限为其所有角色权限的并集。
- **权限码格式**：`模块:资源:动作`，例如 `system:user:list`、`system:user:add`。页面（M）的权限码通常以 `:list` 结尾，按钮（B）为具体动作。
- **超级管理员**：`is_superuser` 为真的用户跳过所有权限检查（后端 `require_perm` 直接放行，前端拥有全部菜单和按钮）。
- **后端为准**：前端的菜单隐藏、按钮隐藏仅用于体验；真正的鉴权在后端 `require_perm`，未登录或 token 失效返回 401，无权限返回 403。停用用户或修改密码后，其已签发的 token 立即失效（下次请求返回 401）。
- **种子不覆盖管理员修改**：seed 可重复执行，只会新增缺失的节点；已存在的节点（名称、排序、图标等）即使被管理员在界面改过，也不会被 seed 覆盖。
- **内置节点受保护**：seed 创建的内置菜单/按钮不能删除，且其权限码与类型不能修改；内置目录/页面（D/M）的状态不能停用、页面的组件（component）不能修改，避免把自己锁在系统之外（名称、排序、图标、显示、路由路径等可以改）。
- **停用页面不会收回按钮权限**：停用一个页面只会让它从菜单和路由中隐藏，其下按钮的权限码仍然有效（接口照常放行）。要彻底收回，请在角色中取消勾选这些按钮，或把按钮节点也停用。
- **时间策略**：数据库按 UTC 存储（连接会话强制 `time_zone = '+00:00'`），接口以带偏移的 ISO 8601（如 `2026-12-11T08:00:00Z`）输出，前端按浏览器本地时区显示。

## 新增业务模块接入

以「采购单」为例，权限码为 `purchase:order:list`（页面）、`purchase:order:add`（新增）、`purchase:order:audit`（审核）。

1. **声明种子**：新建 `backend/app/scripts/seeds/purchase.py`，并加入 `ALL_SEEDS`。

   ```python
   # backend/app/scripts/seeds/purchase.py
   from app.scripts.seeds.base import SeedNode

   MENUS: list[SeedNode] = [
       SeedNode(
           "purchase", "D", "采购管理", path="/purchase", icon="ShoppingCartOutlined", sort=10,
           children=[
               SeedNode(
                   "purchase.order", "M", "采购单", perm="purchase:order:list",
                   path="/purchase/order", component="purchase/order", icon="FileTextOutlined", sort=1,
                   children=[
                       SeedNode("purchase.order.add", "B", "新增", perm="purchase:order:add", sort=1),
                       SeedNode("purchase.order.audit", "B", "审核", perm="purchase:order:audit", sort=2),
                   ],
               ),
           ],
       ),
   ]
   ```

   ```python
   # backend/app/scripts/seeds/__init__.py
   from app.scripts.seeds import purchase, system
   ALL_SEEDS: list[list[SeedNode]] = [system.MENUS, purchase.MENUS]
   ```

2. **接口使用 `require_perm`**（`from app.core.deps import require_perm`）：

   ```python
   @router.get("", dependencies=[Depends(require_perm("purchase:order:list"))])
   async def list_orders(...): ...

   @router.post("/{order_id}/audit", dependencies=[Depends(require_perm("purchase:order:audit"))])
   async def audit_order(...): ...
   ```

   别忘了在 `app/main.py` 中注册新的 router。

   如果新增了 ORM 模型：先在 `backend/app/models/__init__.py` 中导入，再生成并执行迁移：

   ```bash
   cd backend
   uv run alembic revision --autogenerate -m "add purchase order"
   uv run alembic upgrade head
   ```

3. **前端注册页面组件**：`component` 字段（`purchase/order`）作为 key，在 `frontend/src/router/registry.tsx` 中登记：

   ```tsx
   'purchase/order': lazy(() => import('../pages/purchase/order/index')),
   ```

   约定：页面的 `path` 必须等于 `"/" + component`（如 `/purchase/order` 对应 `purchase/order`），这样直接访问无权限的页面会显示 403 而不是 404。

   图标（`icon` 字段）必须在 `frontend/src/components/IconByName.tsx` 的白名单中，新增图标时在该文件导入并加入 `icons`：

   ```tsx
   import { ShopOutlined } from '@ant-design/icons'
   const icons: Record<string, ComponentType> = { /* ... */ ShopOutlined }
   ```

4. **页面按钮用 `<Auth>` 包裹**：

   ```tsx
   import Auth from '../../../components/Auth'

   <Auth code="purchase:order:add"><Button type="primary">新增</Button></Auth>
   <Auth code="purchase:order:audit"><a>审核</a></Auth>
   ```

   需要在代码里判断时用 `usePermission().hasPerm('purchase:order:audit')`。

5. **运行 seed**：`cd backend && uv run python -m app.scripts.seed`，然后用 admin 在「角色管理 → 分配权限」中把新菜单/按钮授予角色，用户重新登录或刷新页面即可看到。

## 常见问题

- **后端报 `Public key retrieval is not allowed`**：MySQL 8 默认的 caching_sha2_password 在非 TLS 的首次登录时需要公钥交换。本项目为本地 docker 开发，已在引擎连接参数中开启 `allow_public_key_retrieval`（`backend/app/core/db.py` 的 `ENGINE_CONNECT_ARGS`，依赖 `cryptography`）。如果数据库经不可信网络访问，请改用 TLS 连接，而不是依赖该选项。
- **3306 端口被占用**：本机已有 MySQL 时，在 `.env` 中把 `MYSQL_PORT` 改成其他值（如 `3307`），再执行 `docker compose up -d`；后端会读取同一个 `.env`。
- **`jxc_test` 库不存在**：初始化脚本只在数据卷为空时执行。已有旧数据卷时，执行 `docker compose down -v`（会清空本项目数据库）后重新启动。
- **后端启动报 `JWT_SECRET 未设置或仍是占位值` / `长度不足`**：按快速开始生成随机密钥写入 `.env`。生产环境同样必须使用至少 32 字节的随机字符串，并修改 `ADMIN_INITIAL_PASSWORD`。
- **忘记 admin 密码**：在 `backend` 目录执行 `uv run python -m app.scripts.reset_admin_password [用户名]`（默认 `admin`），按提示输入两次新密码（脚本可用 `--password` 传入）。仅限超级管理员账号，重置后旧登录态立即失效。
- **seed 报「权限码已被其他菜单占用」**：有人在菜单管理中手工建了与种子相同的权限码。请改掉或删除那条手工记录后重新运行 seed。
- **改了 `ADMIN_INITIAL_PASSWORD` 但 admin 密码没变**：该变量只在首次创建 admin 时使用，之后请在界面中重置密码。
- **前端接口 404/连接失败**：确认后端已在 8000 端口运行，前端开发服务器通过 `/api` 代理访问它。
