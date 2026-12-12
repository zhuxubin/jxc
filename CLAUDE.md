# jxc · 进销存系统

公司内部使用的进销存系统。已实现 RBAC（权限细到按钮）、基础资料、采购、销售、库存盘点与报表，以及基于 LangGraph 的智能助手（自然语言查询与业务操作，写操作需人工确认）。

- 启动、测试命令、目录结构、新模块接入的完整示例：`README.md`
- 设计意图、范围与非目标：`docs/superpowers/specs/2026-12-11-rbac-foundation-design.md`
- 智能助手设计：`docs/superpowers/specs/2026-12-11-chatbot-agent-design.md`、`docs/superpowers/specs/2026-12-12-chatbot-inventory-tools-design.md`

## 架构

前后端分离。MySQL 8.0 用根目录的 `docker-compose.yml` 启动；后端、前端都在本机运行，不进容器。

- **后端** `backend/`：FastAPI，Python 3.12（用 uv 管理，不要用本机的 3.14），异步 SQLAlchemy 2.0 + asyncmy，Alembic 管迁移。分层如下：
  - `api/`：只做参数解析、权限依赖，然后调用 service。
  - `services/`：业务逻辑和事务都在这一层。
  - `schemas/`：Pydantic 模型。
  - `models/`：ORM 模型。
- **前端** `frontend/`：Vite + React 18 + TypeScript，antd **5**，ProComponents 2。antd 6 与 ProComponents 不兼容，不要升级。路由用 react-router 6，请求用 axios，状态用 zustand。
- **数据库**：业务库 `jxc`；测试用同一实例里的 `jxc_test`，由 `docker/mysql/init/` 下的脚本创建。

## 权限模型

用户 → 角色 → 菜单节点。菜单和按钮存在同一张表 `sys_menu` 里，`type` 取值：`D` 目录 / `M` 页面 / `B` 按钮。权限码格式为 `模块:资源:动作`，例如 `purchase:order:audit`。

- **以后端为准**。每个改数据的接口都要挂 `Depends(require_perm("…"))`（`app/core/deps.py`），传多个码时满足任意一个即可。前端的 `<Auth code>` 和 `usePermission().hasPerm` 只负责界面显示。
- 权限每次请求都实时查库（`services/permission.py`），不做缓存，所以改完角色立即生效。只统计**启用**的角色和**启用**的菜单。
- `is_superuser` 跳过所有权限码检查，只能由 seed 创建，任何接口都设置不了。
- 下拉选项类接口（如 `/roles/options`）只要求登录。
- 授权不设上限：有“分配权限”的人可以授予任意权限，这是用户明确的决定。
- 页面停用后，它会从侧边栏和路由里消失，但它下面的按钮权限码**仍然有效**。要彻底收回，在角色里取消勾选按钮。

**菜单树**：`build_tree` 会丢掉父节点不在结果集里的节点，并且会逐层传递。因此一个页面要在侧边栏出现，它的所有上级目录也必须在角色权限里。前端 `permTree.ts` 的 `withAncestors` 在保存时会自动补上上级；某个父节点下一个按钮都没勾时，用 `preservedParents` 保住它。改这两个函数之前，先看 `permTree.test.ts`。

**内置节点**（`is_builtin`，由 seed 创建）：不可删除；`perm`、`type`、`component` 不可修改；目录和页面不可停用。设这些限制是为了防止有人把“系统管理”关掉，把包括 admin 在内的所有人锁在外面。名称、排序、图标、路径、`visible` 仍可修改。

## 智能助手（chatbot agent）

- 编排在 `backend/app/agent/`：`graph.py`（LangGraph：agent → action_gate → execute_action，写操作 `interrupt()` 等人工确认）、`tools/`（65 个工具：RBAC 4、基础资料 25、采购 13、销售 13、库存/盘点 8、报表 2）、`checkpointer.py`（自实现 MySQL checkpointer，`chat_checkpoint*` 表）、`persistence.py`。同一 AIMessage 里模型并发发起的多个**只读**工具按顺序执行、各回一条 ToolMessage；批次里只要含写工具就整批退回，让模型逐个提出、逐个人工确认。
- 工具用 `@tool_def(name, kind="read"|"write", required_perm=…)` 注册；需要当前操作人的工具加 `needs_actor=True`（`created_by`/`audited_by` 只能由服务端注入，args schema 里禁止出现）；二选一权限用 `any_of_perms`；写工具配 `summarizer` 生成中文确认摘要。新工具模块必须在 `app/agent/tools/__init__.py` 导入才会注册。
- 写操作只有 `approve` 才执行，创建与审核是两次独立确认；库存变化只能经现有采购/销售/退货/盘点审核 service，不要在工具里直接改 `Stock`/`StockLog`，也不要重算金额或盘点差异。
- HTTP 在 `app/api/chat.py`：前缀 `/api/chat`，会话按登录用户隔离。SSE 接口 `POST /sessions/{sid}/messages/stream`、`/resume/stream` 推送 `progress`/`token`/`done`/`error`，非流式接口保留；进度事件不落库。
- 模型配置：`ARK_API_KEY` / `ARK_BASE_URL` / `ARK_MODEL`。未配置 key 时服务可启动，chat 接口返回 503，其它接口不受影响。图和 LLM 都是懒构建，不要在模块导入时构造 `ChatOpenAI`（空 key 会在构造时报错）。
- 追踪：`app/agent/tracing.py` 为每轮对话挂 Langfuse `CallbackHandler`（配置 `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY`，未配置时不生效），trace 的 session 是会话 id、user 是登录用户 id。只在 `graph.py` 的 invoke/astream 入口用 `agent_config()` 生成配置，不要在节点里重复构造。
- 前端：`pages/chat`（整页）与 `components/ChatWidget`（右下角悬浮框，仅 `chat:chat:list` 显示，`/chat` 页隐藏）共用 `components/ChatConversation`；助手消息用 `components/Markdown`（react-markdown + remark-gfm）渲染，用户消息保持纯文本。
- 测试：`backend/tests/test_agent_*.py`、`test_chat_api.py`；前端 `ChatWidget.test.tsx`、`Markdown.test.tsx`、`pages/chat/index.test.tsx`。

## 新增业务模块

完整步骤见 README「新增业务模块接入」，这里只列容易漏的点：

1. 新的 ORM 模型要在 `app/models/__init__.py` 里导入，否则 `alembic revision --autogenerate` 会生成空迁移。
2. 菜单写成种子：在 `app/scripts/seeds/<module>.py` 里声明 `SeedNode` 树（`SeedNode` 定义在 `seeds/base.py`），再加进 `seeds/__init__.py` 的 `ALL_SEEDS`。seed 按 `seed_key` 匹配，**只插入缺失的节点，已存在的一律不覆盖**，这样管理员在页面上做的修改会保留。所以想改已上线菜单的名称或排序，改种子文件不会生效。
3. 页面 `path` 必须等于 `"/" + component`，例如 `/purchase/order` 对应 `purchase/order`。组件要注册到 `frontend/src/router/registry.tsx`。不守这个约定时，无权限访问会显示 404 而不是 403。
4. 图标必须在 `frontend/src/components/IconByName.tsx` 的白名单里，否则不显示。不要用 `import * as Icons`。
5. 新增的按钮不会自动授予任何角色，需要管理员在角色管理里勾选。

## 后端约定

- 错误一律 `raise BizError("中文提示", status)`（`app/core/errors.py`），响应体是 `{"detail": "字符串"}`，422 也一样。资源不存在返回 404「xx不存在」。
- 唯一性在插入前先查一遍，返回 400 和中文提示，不要靠捕获 `IntegrityError`。
- 请求体 schema 一律 `extra="forbid"`。
- 分页参数用 `Pagination` 依赖，返回 `Page[T]`，即 `{items, total}`。
- 查询里的状态参数写成 `Query(ge=0, le=1)`。
- 关联关系在异步代码里用 `selectinload` 或显式 join，不要依赖懒加载。
- 新建记录 commit 之后，执行 `db.refresh(obj, ["id", "created_at"])` 再序列化，否则会报 MissingGreenlet。
- 关联表的删除交给数据库外键 `ondelete=CASCADE`，relationship 上设 `passive_deletes=True`。
- 会被哈希的密码字段一律用 `PasswordStr`（`schemas/auth.py`）：6–64 个字符，且不超过 72 字节（bcrypt 的上限）。
- **时间**：数据库存 UTC。每个连接都会执行 `SET time_zone = '+00:00'`，由 `core/db.py` 的 `ENGINE_CONNECT_ARGS` 提供。接口输出的时间字段用 `UTCDateTime`（`schemas/common.py`），带时区，由浏览器按本地时间显示。
- 新建异步引擎时一律传 `connect_args=ENGINE_CONNECT_ARGS`。它还包含 `allow_public_key_retrieval`，MySQL 8 的默认认证方式需要这一项。
- **Token**：JWT HS256，有效期 8 小时，载荷 `{sub, ver}`。修改或重置密码时 `token_version += 1`，旧 token 立即失效。用户停用或删除后，下一次请求返回 401。
- 超级管理员的保护规则（在 `services/user.py`）：不能删除或停用自己，不能删除或停用超级管理员；非超级管理员不能改超级管理员的密码和角色。

## 前端约定

- 共享类型放在 `src/types.ts`。后端的 0/1 字段类型写成 `0 | 1`，比较时用 `=== 1`。
- `src/api/client.ts` 的拦截器负责两件事：
  - 遇到 401 时清掉登录态，跳转 `/login?redirect=…`。
  - 其他错误用 toast 显示后端的 `detail`。
  页面里 catch 到请求错误时**不要再弹一次提示**。
- 列表页的写法：`PageContainer` + `ProTable`，`request` 参数映射为 `current→page`、`pageSize→page_size`；每次增删改之后调用 `actionRef.reload()`。
- 多页面标签：`components/PageTabs` + `stores/tabs`，标签由当前 URL 驱动，标题取菜单名，首页固定不可关；标签存 `sessionStorage`，登出时清空。切换标签会重新挂载页面，筛选条件不保留。
- 编辑提交时**显式构造请求体**，只带接口接受的字段，否则会被后端 `extra="forbid"` 拒绝，返回 422。
- 组件里的提示用 `App.useApp().message`；弹窗用 `destroyOnHidden`。
- 修改菜单后要调用 store 的 `fetchMe()`，侧边栏才会立即刷新（参考 `pages/system/menu/index.tsx`）。

## 测试与验证

- 后端：在 `backend/` 下运行 `uv run pytest -q -W error`，输出必须没有警告。测试跑在 `jxc_test` 库上，每个测试结束后清空所有表。造数据用 `tests/factories.py` 里的函数，其中 `make_user_with_perms(db, username, perms)` 可以快速造出一个只有指定权限的用户。
- 本地 `.env` 配了真实 `ARK_API_KEY` 时，`test_chat_models.py::test_ark_settings_defaults` 会失败（该用例断言默认空值）；这是环境差异，用 `ARK_API_KEY= ARK_MODEL= uv run pytest -q -W error` 复跑即可。
- 测试里的 `db` fixture 和应用使用不同的会话。接口改了数据之后，测试里要先 `db.expire_all()` 或者重新查询，才能读到新值。
- 前端：在 `frontend/` 下运行 `npm test && npx tsc -b --noEmit && npm run build`。纯逻辑（例如权限树、路由工具）都要配单元测试。
- 页面改动要在浏览器里实际点一遍：登录、看侧边栏、按钮是否显示、403/404。只过类型检查不算完成。

## 环境注意

- 后端启动时会校验 `JWT_SECRET`：为空、等于 `.env.example` 里的占位值、或不足 32 字节时直接拒绝启动。生成密钥的方法见 README 快速开始。`.env` 不入库。
- admin 忘记密码时，运行 `uv run python -m app.scripts.reset_admin_password`。
- `npm` 碰到 `~/.npm` 权限报错时，加上 `npm_config_cache=/tmp/npmcache`。
- 暂未实现：注册、找回密码、第三方登录、**数据权限**（用户表预留了 `dept_id`，暂无部门表）、审计日志、多租户、国际化。界面只做中文。
