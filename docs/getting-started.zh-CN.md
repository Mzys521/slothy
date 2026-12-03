# 快速开始

本指南带你从全新克隆走到可运行的桌面应用，再到打包安装包。

## 环境要求

| 组件 | 版本 | 说明 |
|---|---|---|
| Windows | 10 / 11 x64 | 主要支持平台（打包以 Windows 为先） |
| Python | 3.11+ | 后端与工具链 |
| Node.js | 20+（含 npm） | 桌面外壳与渲染层 |
| Git | 较新版本 | 克隆与更新 |

磁盘约需 2 GB（依赖与构建产物）。应用数据目录本身很小。

## 1. 克隆仓库

```powershell
git clone https://github.com/Mzys521/slothy.git
cd slothy
```

## 2. 配置 Python 后端

```powershell
cd core
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

可选：只有需要生成 Excel / PDF / PPTX 文档时才安装：

```powershell
python -m pip install -e ".[documents]"
```

从模板生成本地环境文件：

```powershell
Copy-Item .env.example ..\.env
```

也支持 `core/.env`（覆盖 `../.env`）。进程环境变量优先级最高。`.env` 已被 git 忽略，绝不能提交。

### 选择模型服务

有两种方式，任选其一：

1. **在应用内配置（推荐）**：首次启动且尚未配置服务商时，会出现居中的引导层。选择内置模板
   （DeepSeek、MiMo、OpenAI、Anthropic、Kimi、Qwen）或自定义 OpenAI/Anthropic 兼容连接，
   填入密钥并保存，应用会直接进入工作区。之后可在 **设置 → API** 中修改。密钥用 Windows DPAPI
   加密后保存在数据目录的 `providers.json`。可在此另存/测试/删除独立的 **DeepSeek Search
   API Key**；未配置时复用 DeepSeek 模型密钥，两者都没有时不暴露 `deepseek_search`。
   高风险工具调用会暂停并弹出审批，不会用普通聊天消息替代确认。
2. **在 `.env` 中配置**：适合后端 CLI 与示例：

```ini
# .env — 只使用所选服务组的变量
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_MODEL=deepseek-chat
# DEEPSEEK_API_URL=https://api.deepseek.com

# MiMo
# LLM_PROVIDER=mimo
# MIMO_API_KEY=...
# MIMO_MODEL=...

# 任意 OpenAI 兼容服务 / 代理
# LLM_PROVIDER=openai_compatible
# OPENAI_API_KEY=...
# OPENAI_API_BASE=https://api.openai.com/v1
# OPENAI_MODEL=...
```

`LLM_MODEL`、`LLM_API_KEY`、`LLM_BASE_URL` 是可选通用覆盖项。模型名必须显式提供，Slothy
不会自动切换模型。

可选决策模型：在 **设置 → API → 决策模型** 中选择已配置模型，密钥与地址复用所属 Provider。
未选择时由聊天模型自主决策；决策模型不可用、输出非法或超预算时，控制权交回聊天模型。
决策计划不会绕过工具审批，也不会进入提示词缓存文本。仅后端运行仍可使用 `DASHSCOPE__*` /
`DECISION_*` 环境变量。

## 3. 安装桌面端依赖

```powershell
cd ..\web
npm install
```

## 4. 开发运行

```powershell
npm run dev
```

运行过程：

1. Vite 在 `127.0.0.1:5173` 启动渲染层开发服务器。
2. Electron 以开发 URL 启动（主进程：`web/electron/main.cjs`）。
3. 主进程从 `core/.venv/Scripts/python.exe core/desktop/entry.py` 拉起后端，使用随机回环端口
   和每次启动生成的访问令牌。
4. 渲染层访问 `http://127.0.0.1:<port>/api/v1`，主进程为 `/api/v1/*` 请求注入令牌。

首次运行检查清单：

- **首次配置**：仅在尚未配置服务商时出现引导层。选择模板或自定义连接，填入 API Key 保存后，
  应用自动进入工作区，不整页刷新。
- **新建会话**：发一条消息，确认回复以流式返回。
- **工具审批**：请求生成文档或执行命令时，运行会暂停并展示完整调用参数，批准后继续。
- **记忆 V3**：陈述偏好、习惯、目标或事实后，后台模型会提炼语义概念与有证据的有向事实；
  身份问答直接使用可靠事实，上下文面板展示实际提供的证据。Slothy 0.1.6 会在启动时核验已有
  数据库。兼容的旧库需要迁移时，可在恢复提示中选择「继续使用原目录」，确认备份后再升级。

### 输入区命令与引用

在输入框输入 `/` 打开 20 个分组可搜索的命令（会话、模型、上下文、产物与帮助）；文件上传已并入
同一个加号菜单。输入 `@` 可引用工作区文件夹或文件、当前用户拥有的会话，或已启用的插件；服务端
会重新校验归属与作用域，再注入有界低信任 L3 数据。`/compact` 与 `/export` 需要确认，插件工具
调用仍遵循既有审批策略。也可以把文件直接拖入对话：TXT、Markdown、PDF、DOCX、JSON、CSV 等
文档会先校验（最多 8 个、单个 32 MiB）并进入待发送附件；PDF 文本在发送前本地提取。
大文件先完整接收，模型只读取有界预览，并可继续分页读取其余内容。

开发版聊天输入区支持通过加号菜单上传、拖入或从剪贴板粘贴静态 PNG、JPEG、WebP 和 GIF。
每张图片最多 5 MiB，每轮最多向模型发送 20 MiB 图片。所选模型具备图片输入能力时才会收到图片。
图片能力不可用或超出单轮上限时，聊天会继续处理文本，并显示提示。

### Tother 协作

在开发版中选择工作区，将会话模式切换为 **Tother**。打开「会话参与者 → 管理 Agent →
发现本机 Agent」，查找 OpenCode、DeepSeek Harness 或 Codex。发现功能使用应用进程可见的
命令路径。找不到命令时，可在启动 Slothy 的环境中检查命令，更新 `PATH` 后重启应用。
已发现的 Codex 可能需要确认安装 ACP 适配器。Claude Code 和 Gemini CLI 在被发现时会显示需要适配的提示。

要接入自己的 ACP 适配器，填写可执行文件或 Node 脚本的绝对路径，参数每行一个。
点击「测试并添加」，通过 ACP 握手后即可接入。也可以手动填写 A2A Agent Card 地址。

选择参与者并描述任务。「自动协作」生成完整分工，「按目标派发」提供较简短的审批步骤。
批准草稿后开始执行。画布中的开始、任务和结束卡片均可拖动，点选卡片即可看执行状态和结果。
若运行中断，在原工作区重新打开该次运行，按钮可用时点击「继续执行」。已完成的结果会保留，
符合条件的任务可继续。

每次运行最多可批准共享 12 个 UTF-8 文本文件，使用工作区相对路径。Tother 会暂存获准共享的文件副本。
要把建议的文件变更写入工作区，请先在任务详情预览，再明确应用。

## 5. 数据位置

| 模式 | 数据目录 |
|---|---|
| 安装版与 Electron 开发模式 | 默认是 `%APPDATA%\slothy\data\`。开发模式可用 `DESKTOP_USER_DATA` 指定父目录。 |
| 独立后端 | 默认是 `core/data/`，可通过 `CHECKPOINT_SQLITE_PATH` 指定位置 |

桌面数据目录包含 `checkpoints.sqlite`、`checkpoints.sessions.sqlite`、
`checkpoints.workspace.sqlite`、`providers.json` 与 `artifacts/`。复制数据目录前先退出 Slothy，
以同时保留 SQLite 数据库及其日志。出现恢复提示时，「继续使用原目录」会先验证备份，再升级符合条件
的旧库。「备份后重新开始」会在验证备份后初始化新库。详见 [0.1.6 发布说明](releases/0.1.6.md#简体中文)。

开发版 Tother 将会话和运行保存在 `checkpoints.tother.sqlite`，使用
`checkpoints.tother.adapters/` 存放本机适配器文件，并使用 `checkpoints.tother.staging/` 暂存待审文件。

## 6. 构建 Windows 安装包

先设置 Python 虚拟环境，再从仓库根目录运行以下命令。

```powershell
.\core\.venv\Scripts\python.exe -m pip install -e "./core[documents]" "pyinstaller>=6"
Set-Location .\web
npm ci
npm run build
npm run production:audit
```

构建分四步：渲染层构建（`vite build` + `vue-tsc`）、后端冻结（PyInstaller，
`core/desktop/service.spec`）、发布准备、NSIS 打包（`electron-builder`）。
从 0.1.6.1 源码构建的 Windows x64 安装包输出为
`web/release/slothy/0.1.6.1/slothy-0.1.6.1-x64-Setup.exe`。
同目录还包含差分映射和解包版应用。构建产物位于本机。

常用子命令：

```powershell
npm run build:web        # 仅渲染层
npm run build:backend    # 仅冻结后端运行时
npm run build:dir        # 解包目录，不生成安装包
```

## 7. 测试与检查

```powershell
# 后端
cd core
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check app tests

# 桌面端
cd ..\web
npm run typecheck
node --test tests/*.test.mjs electron/directory.test.mjs
npm run production:audit
```

说明：少数测试会启动真实子进程并创建命名管道，需要正常的 Windows 会话；在受限沙箱中会以
`WinError 5` 失败。

## 8. 常见问题

| 现象 | 可能原因 | 处理 |
|---|---|---|
| 窗口打开但所有请求失败 | 后端未启动或令牌不一致 | 查看终端后端输出；确认 `core/.venv` 与依赖已安装。 |
| `Cannot find module 'electron'` | 未在 `web/` 执行安装 | `cd web; npm install`。 |
| `MODEL_UNAVAILABLE` / 503 | 未配置服务或模型不在目录 | 在设置 → API 配置，或检查 `.env` 中选中的服务组。 |
| 聊天正常但工具不执行 | 调用被拒绝或等待审批 | 打开审批卡片或 `GET /threads/{id}/approval`。 |
| 编辑画像报 `VERSION_CONFLICT` | 画像已更新 | 重新加载画像页后重试。 |
| `build:backend` 失败 | venv 缺少 PyInstaller | `python -m pip install "pyinstaller>=6"`。 |
| 测试报 `WinError 5` | 沙箱终端禁止命名管道 | 在普通终端运行测试。 |

## 下一步

- [架构](architecture.zh-CN.md) — 各模块如何协作。
- [API 参考](api.zh-CN.md) — 路由与 SSE 事件。
- [品牌规范](brand.md#中文) — 颜色、字标使用与语调。
