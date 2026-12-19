# WordCraft 接入与改造说明

- 日期：2026-12-19
- 分支：`test-office`
- 范围：在 qingshan（Octop）Dashboard 中接入开源 WordCraft Web 编辑器，打通工作区 `.docx` 的手动编辑与聊天 AI 修改，并按产品要求改造 WordCraft 界面。

---

## 1. 背景与方案选型

### 1.1 目标

1. 使用 qingshan 自身的 harness（智能体、工具、会话）驱动文档编辑，不引入 MROffice 项目的智能体。
2. 将 WordCraft 编辑器嵌入 qingshan Dashboard。
3. 支持从右侧工作区打开 `.docx` 进入编辑器手动编辑；在聊天中让 AI 修改当前打开的文档，编辑区自动刷新。

### 1.2 选型

- 评估过 MROffice：存在授权限制，智能体体系也与 qingshan 重复。
- 最终选择 [storytold/wordcraft](https://github.com/storytold/wordcraft) 的 Web 版本静态构建 `wordcraft-web-0.21.0.zip`：
  - Rust/WASM + egui，整块界面由 Canvas 绘制；
  - 支持 `?host=parent` 宿主桥接（iframe 同源页面托管打开/保存）；
  - 提供页面命令 API `window.wordcraft`（`execute` / `commands` / `docInspect` / `uiInspect` / `screenshot`）。
- 关键约束：WordCraft Web 的 UI 不是 DOM，而是 Canvas。因此界面裁剪/重排主要依靠：
  1. WordCraft 偏好配置（`localStorage["wordcraft/config.toml"]`）；
  2. 同源 iframe 内的 DOM 遮罩/覆盖层；
  3. 页面命令 API 执行 WordCraft 内部命令。

---

## 2. 总体架构

```text
qingshan Dashboard (React)
├─ 左导航「文档」 /office                     → 文档首页 Hub（Word/PPT/Excel/PDF 入口）
├─ /office/word                              → WordCraft 编辑器
│   ├─ WordCraftEditor
│   │   ├─ iframe /wordcraft/?host=parent&author=...
│   │   │     host 桥接：wordcraft:ready / open / save / dirty / failed
│   │   │     页面 API：window.wordcraft { execute, commands, docInspect, uiInspect }
│   │   ├─ wordcraftBootstrap.ts             预置偏好 + 中文字体
│   │   ├─ wordcraftUiTweaks.ts              隐藏/遮罩 WordCraft 硬编码界面
│   │   └─ wordcraftFileRibbon.ts            文件标签 → 自定义功能区
│   └─ FloatingChat
│       └─ iframe /chat/<agentId>?embed=1    复用原 ChatPage（专家选择、对话流、输入框）
├─ /office/deck | /office/grid | /office/pdf → 暂为空白页（DeckCraft/GridCraft/PdfCraft）
└─ 工作区入口（WorkspaceDrawer / FilePanelContent）
    └─ 「WordCraft 编辑」→ /office/word?agent=<id>&file=<path>

qingshan Backend (FastAPI)
├─ /wordcraft/*                              同源静态托管 WordCraft Web 构建
├─ GET  /agents/{id}/workspace/stat          文件 sha256 变更检测
├─ PUT  /agents/{id}/workspace/binary        二进制写回（支持 expected_sha256 409 冲突）
├─ office_read_docx / office_update_docx     harness 内置工具（python-docx）
├─ OfficeHintMiddleware                      每轮注入当前文档路径与选区
└─ 聊天链路：user_turn → ChatTurnBody → metadata → configurable.office_document / office_selection
```

**唯一事实源**：工作区 `.docx` 文件。

- 手动编辑：WordCraft 通过 `wordcraft:open` 接收文件字节；保存时通过 `wordcraft:save` 交由宿主 `PUT /workspace/binary` 写回，带 `expected_sha256` 防止覆盖 AI/其他窗口修改。
- AI 修改：智能体调用 `office_read_docx` / `office_update_docx` 直接改同一个工作区文件。
- 自动刷新：`WordCraftEditor` 每 1.5s 轮询 `/workspace/stat` 的 sha256；文档干净时自动发送 `wordcraft:open` 刷新，文档有未保存修改时展示冲突横幅等待用户处理。

---

## 3. 接入过程

### 3.1 静态资源准备与托管

- 新增 [scripts/fetch-wordcraft-web.sh](../scripts/fetch-wordcraft-web.sh)：
  - 下载 `wordcraft-web-<version>.zip` 并解压到 `vendor/wordcraft-web/`（`vendor/` 被 gitignore，约 127MB wasm）；
  - 额外下载开源的 **Noto Sans SC** 可变字体（SIL OFL 1.1）到 `vendor/wordcraft-web/fonts/NotoSansSC-VF.ttf` 及 `OFL.txt`。
- 新增 [src/octop/api/routers/office.py](../src/octop/api/routers/office.py)：
  - `/wordcraft` 307 跳转到 `/wordcraft/`；
  - 静态目录查找顺序：`OCTOP_WORDCRAFT_WEB_DIR` → `{OCTOP_HOME}/wordcraft-web` → 仓库 `vendor/wordcraft-web`；
  - 修正 MIME：`.wasm` → `application/wasm`，`.js/.mjs` → `text/javascript; charset=utf-8`；
  - 缓存策略：带哈希资源 `immutable`，`index.html` `no-cache`；阻止路径穿越。
- 在 `src/octop/api/app.py` 挂载 `office.router`。

### 3.2 前端入口与路由演变

1. 初版：左导航新增 pinned 的 `Office` 项（`sidebarNav.tsx` / `sidebarNavLayout.ts`），路由 `/office` 直接渲染 WordCraft。
2. 当前（文档首页）：
   - 左导航 `Office` 改名为 **文档**（`nav.office`：zh「文档」/ en「Documents」）；
   - `/office` 改为文档 Hub：复用自动化页面（`/tasks`）的 `PageShell` 布局：
     - 标题「文档」，副标题「AI驱动的文档生成与编辑」；
     - 保留专家选择栏（`AgentSelector variant="dropdown"`）；
     - 下方大卡片居中展示文档应用入口：Word / PPT / Excel / PDF；
   - 子路由：
     - `/office/word` → WordCraft 编辑器（空白文档或工作区文档）；
     - `/office/deck`、`/office/grid`、`/office/pdf` → 空白占位页；
     - `resolveSelectedKey` 与 `pathToKey` 将 `/office/*` 均映射到「文档」导航高亮；
     - `/office/word`、`/office/deck`、`/office/grid`、`/office/pdf` 加入 `FULLSCREEN_PATHS`，`/office` 本身移出全屏路径以正常套用 `PageShell`。
   - 兼容旧链接：`/office?agent=&file=` 自动跳转到 `/office/word?agent=&file=`；工作区「WordCraft 编辑」入口（`WorkspaceDrawer.tsx`、`FilePanelContent.tsx`）改为直接跳 `/office/word?...`。
3. WordCraft 启动偏好 `startScreen = false`，点击 Word 图标进入 `/office/word` 时直接显示空白文档页，不再停留在 WordCraft 启动/后台页。

### 3.3 WordCraftEditor 与工作区文件桥接

[dashboard/src/components/WordCraftEditor.tsx](../dashboard/src/components/WordCraftEditor.tsx) 负责：

- **打开**：通过 `GET /agents/{id}/workspace/download?path=...` 获取 `.docx` 字节，`window.postMessage({type:"wordcraft:open", name, bytes})` 给 iframe。
- **保存**：监听 `wordcraft:save {name, saveAs, bytes}`：
  - `PUT /agents/{id}/workspace/binary?path=...&expected_sha256=...`；
  - 409 表示文件被 AI/其他窗口修改，展示冲突提示；
  - 另存为（名称变化或 `saveAs`）写入同目录兄弟文件，更新 `currentRel` 与地址栏 `file` 参数（`history.replaceState`），使刷新后仍打开新文件。
- **自动刷新**：每 1.5s 轮询 `/workspace/stat`：
  - 文档干净且 sha256 变化 → 重新拉取文件并 `wordcraft:open`，提示「检测到文件更新（AI/外部修改），已自动刷新」；
  - 当前 WordCraft 文档有未保存修改 → 显示「文件已被 AI 或其他窗口修改…」横幅 +「重新加载」按钮（点击时二次确认）。
- **活动文档一致性校验**（关键修复，`d857a4cd`）：
  - 轮询 `uiInspect()` 的 `documents` 列表，比对激活文档的 `path` 与 `currentRel`；
  - 若激活的是 WordCraft 内部未保存文档（如 `Document1`）或其他文件：
    - 清除 `activeWordCraftDoc`，聊天不再把旧工作区文件发给 AI；
    - 显示蓝色横幅「当前编辑器显示的不是工作区文档「Document1」，悬浮聊天不会写入 /hint-test.docx」+「切回工作区文档」按钮；
    - 切回优先调用 `execute("view.switchWindows", { id })` 激活已打开的匹配文档，否则重新 `loadFile()`；
  - 在非绑定状态下不自动刷新工作区文件，避免刷新到错误文档。
- **主题跟随**：读取 qingshan `useTheme().isDark`，在 `wordcraft:ready`、iframe `onLoad`、主题变化时显式执行 `execute("ui.theme", { value: "light" | "dark" })`（WordCraft 的 `system` 自动模式在 Web 下不可靠）。
- **状态条移除**：去掉早期自建的顶部「WordCraft xxx.docx 就绪 [刷新]」条；仅保留条件式浮层提示（错误 / 外部变更 / 未绑定文档 / 已保存）。

### 3.4 后端工作区接口与 AI 文档工具

- [src/octop/api/routers/workspace.py](../src/octop/api/routers/workspace.py)：
  - `GET /agents/{agent_id}/workspace/stat`：返回 `exists / size / sha256`；
  - `PUT /agents/{agent_id}/workspace/binary`：原始二进制写入，可选 `expected_sha256` 乐观锁，冲突返回 409。
- [src/octop/infra/office/tools.py](../src/octop/infra/office/tools.py)：
  - `office_read_docx(path)`：读取工作区 `.docx`，通过 `DocxDocConverter.to_markdown` 返回 Markdown；
  - `office_update_docx(path, content, mode="replace" | "append")`：
    - `replace`：`DocxDocConverter.from_markdown(content)` 重建正文；
    - `append`：读取原文件后调用 `append_markdown_to_docx` 追加，保留原内容与格式；
    - 写回经 `workspace.aupload_bytes`，与编辑器写入同一工作区文件。
- 工具注册：
  - `src/octop/infra/utils/doc_edit.py` 新增 `append_markdown_to_docx`；
  - `src/octop/infra/agents/manager.py` 注册 `build_office_tools`，并挂载 `OfficeHintMiddleware`；
  - `src/octop/infra/agents/settings/tool_catalog.py` 登记 `office_read_docx` / `office_update_docx`；
  - `src/octop/infra/agents/threads/artifact.py` 将 `office_update_docx` 纳入 `ARTIFACT_TOOL_BASES`，用于消息里的文件产物展示。

### 3.5 文档与选区上下文注入

1. **前端采集**
   - [dashboard/src/utils/activeWordCraftDoc.ts](../dashboard/src/utils/activeWordCraftDoc.ts)：
     - 保存当前绑定文档 `{agentId, path, name}` 与选区读取器；
     - 通过 `window.__octopActiveWordCraftDoc` / `window.__octopActiveWordCraftSelectionReader` 暴露给同源聊天 iframe；
     - 聊天 iframe 内通过 `window.parent` 回退读取宿主状态。
   - `WordCraftEditor` 通过 `window.wordcraft.docInspect({}).selection` 提取 `{text, anchor, focus}`，折叠光标（anchor == focus）不算选区；读取带 1.5s 超时。
   - 发送前（`chatStore.ts`）在点击发送时读取当前文档与选区，随 WebSocket `user_turn` 发送 `office_document`、`office_selection`。
2. **后端透传**
   - `src/octop/api/routers/chat/models.py`：`ChatTurnBody` / `UserTurnWsFrame` 增加字段；`from_ws_payload` 解析；
   - `src/octop/api/routers/chat/turn.py`：写入 `metadata["office_document"]` / `metadata["office_selection"]`（选区文本上限 20,000 字符，保留 anchor/focus）；
   - `src/octop/infra/gateway/process/processor.py`：注入 `request["configurable"]`。
3. **模型提示**：[src/octop/infra/office/middleware.py](../src/octop/infra/office/middleware.py)
   - `OfficeHintMiddleware` 在每次模型调用前追加系统提示：当前打开的文档路径、必须调用 `office_update_docx` 写回而不是只在聊天回复、写入前先 `office_read_docx`；
   - 有选区时附加 `<selection>` 块，要求只改写选中文本并写回全文；
   - 为防止长历史冲淡提示，除追加 `system_message` 外，还在**最新一条用户消息之前插入一条 `SystemMessage`**（`_insert_hint_before_last_user`）。

### 3.6 悬浮聊天区（FloatingChat）

悬浮聊天经历了从「自建 WS 小聊天」到「复用原聊天页」的迭代：

1. 初版 `FloatingChat.tsx` 自行连接 dashboard WebSocket，简化消息渲染 + 输入框。
2. 需求明确为「复制原聊天区」后，改为嵌入真实的 ChatPage：
   - iframe `src = /chat/<agentId>?embed=1`；
   - `MainLayout` 检测 `window.self !== window.top` 或 `?embed=1`，只渲染路由内容，不渲染全局导航；
   - `ChatPage` 在 embed 模式隐藏标题栏、侧栏、移动工具栏、浮动操作按钮等，注入 CSS 控制折叠/展开；
   - 折叠态默认隐藏对话过程，只保留底部输入框；展开态显示完整消息列表；
   - 高度测量：读取 iframe 内 `.chatInput` 的 `getBoundingClientRect`，用 `ResizeObserver` 跟随附件/预览条导致的高度变化；
   - 为复制桌面端输入框，在 embed 样式里强制覆盖了窄宽度触发的移动端样式（输入框 padding、textarea 最小高度、actionsRow 不换行等）。
3. 当前布局（`c93e6ef9`）：
   - 顶部栏：专家下拉选择 + **返回工作区**按钮 + **折叠/展开对话过程**按钮（默认折叠）；
   - 中间：对话过程区（原 ChatPage 消息列表，可折叠）；
   - 底部：原聊天输入框（`inputWrapper`，含附件、上下文环、新会话、语音、发送等）；
   - 「返回工作区」解析进入 Office 前的路由状态 `location.state.from`（工作区入口 navigate 时写入），返回原聊天页并通过 `?openWorkspace=1` 自动打开右侧工作区面板；无来源时回退 `/chat/<agentId>?openWorkspace=1`。
   - 专家切换：改变 iframe 的 `src` 到 `/chat/<newAgentId>?embed=1`，加载对应专家会话。

### 3.7 WordCraft UI 改造

#### (1) 预置偏好（`wordcraftBootstrap.ts`）

在 iframe 启动前写入 `localStorage["wordcraft/config.toml"]`（标记 `octop.office.wc-prefs.v2`，只执行一次）：

- `showDiscord = false`：隐藏标题栏 Discord 按钮与 File 后台的 Discord 社区链接；
- `startScreen = false`：跳过 WordCraft 启动页，直接进入空白文档；
- `[ribbon]` 隐藏 `Developer`（开发工具）、`Citations`（引文）、`Help`（帮助）三个选项卡；
- 保留其余默认标签，后续用户通过 WordCraft 自定义功能区的改动不会被反复覆盖。

#### (2) 中文字体（`wordcraftBootstrap.ts`）

- 现象：WordCraft Web 的 WASM 构建没有系统字体 fallback，文档里的中文全部渲染为方框（出现 `1 font not installed`）。
- 方案：
  - 首次进入页面时 `fetch("/wordcraft/fonts/NotoSansSC-VF.ttf")`；
  - 写入 WordCraft 用户字库 IndexedDB：数据库 `wordcraft` v1，对象仓库 `fonts`，键 `NotoSansSC-VF.ttf`；
  - WordCraft 启动时 `font_store::load_all` 会自动载入该字体，中文即可正常渲染；
  - 字体为 SIL OFL 1.1，随 `fetch-wordcraft-web.sh` 下载并附带 `OFL.txt`。

#### (3) Canvas UI 遮罩（`wordcraftUiTweaks.ts`）

通过 `uiInspect` 每 400ms 获取当前 `ui.tab` 与 `ui.backstage`，在同源 iframe 内叠加与背景同色的 DOM 遮罩（不改变 Canvas 绘制）：

| 遮罩 key | 隐藏内容 | 位置/条件 | 颜色（light / dark） |
| --- | --- | --- | --- |
| `share` | 标题栏下的「共享」按钮 | 右上角功能区尾部，backstage 时隐藏 | `#f0f0f0` / `#1f1f1f` |
| `title-search` | 右上角「搜索命令和帮助」搜索框 | 标题栏右侧，backstage 时隐藏 | `#f0f0f0` / `#1f1f1f` |
| `title-user` | 右上角用户头像图标 | 标题栏最右，backstage 时隐藏 | `#f0f0f0` / `#1f1f1f` |
| `paragraph-tools` | 开始选项卡的 Paragraph Tools 组 | 仅 `tab === "Home"` 且非 backstage | `#f9f9f9` / `#2c2c2c` |
| `about` | 旧 File 后台的「关于」项 | 仅 backstage 时显示 | `#3b5bdb` |

#### (4) 「文件」标签改为自定义功能区（`wordcraftFileRibbon.ts`）

- 背景：WordCraft 的「文件」标签原生打开整页 Canvas 绘制的 Backstage 蓝色侧栏菜单；需求是改成与「开始」一致的横向功能区。
- 实现：
  - 在 iframe document 捕获阶段拦截 Canvas 上「文件」标签区域的点击（局部坐标约 `x: 7–52, y: 30–60`），阻止 WordCraft 进入 Backstage；
  - 在 `top: 30px` 位置渲染自定义 DOM 功能区（高度按 `uiInspect.canvasRect[1]` 对齐到 WordCraft 功能区下沿，通常 128px），配色与 WordCraft 一致（`#f0f0f0` / `#f9f9f9` / 深色主题对应色）；
  - 顶部选项卡栏包含「文件（激活）+ 开始/插入/绘图/设计/布局/引用/邮件/审阅/视图」等（从 `uiInspect.ui.ribbon.tabs` 动态读取，过滤隐藏项）；点击其他标签执行 `ui.tab` 并收起；
  - 点击文档区域、按 Esc、再次点击「文件」或切换到其他标签均关闭自定义功能区。
- 分组排版（功能区形式）：

| 分组 | 按钮 |
| --- | --- |
| 文件操作 | 新建（大按钮）；打开 / 保存 / 另存为（纵向小按钮） |
| 文档 | 信息（大按钮）；恢复 / 关闭（纵向小按钮） |
| 输出 | 打印 / 导出（大按钮） |
| 设置 | 选项（大按钮） |

- 按钮行为：

| 按钮 | 调用/行为 |
| --- | --- |
| 新建 | 校验未保存修改 → 文件名弹窗 → `file.new {template:"blank"}` + `file.saveAs {path}`，在工作区生成并绑定新 `.docx` |
| 打开 | 校验未保存修改 → 本地文件选择框 → 转 base64 → `file.open {path, data}`；未保存到工作区时显示未绑定提示 |
| 信息 | `file.info` 弹窗：文件名、页数、字数、段落、节、批注、作者、修改时间、是否加密 |
| 恢复 | `file.recover` 弹窗；Web 版返回 `enabled:false` 时提示「仅桌面版支持」 |
| 保存 | `file.save` → 宿主桥接写回工作区并关闭功能区 |
| 另存为 | 文件名弹窗 → `file.saveAs {path}`，成为当前工作区文件并更新地址栏 |
| 打印 | `file.print` |
| 导出 | 弹窗选择 `导出为 PDF`（`file.exportPdf`）或 `导出为 PNG`（`file.exportPng`），写入工作区同目录 |
| 关闭 | 校验未保存修改 → `file.close` |
| 选项 | 读取 `uiInspect` 显示常用项（用户名、缩写、拼写检查、键入时替换、显示段落标记）→ `file.options {设置项}` 保存（必须带设置参数，否则无参 `file.options` 会打开原生 File › Options） |

- 未保存修改确认：通过 `uiInspect().dirty` 判断，统一弹出确认弹窗「未保存的修改」。

#### (5) 右上角 UI 隐藏汇总

- Discord 按钮 / Discord 社区：偏好配置 `showDiscord = false`；
- 搜索命令和帮助框、用户头像：标题栏 DOM 遮罩（`title-search` / `title-user`）；
- 共享、Paragraph Tools、关于：DOM 遮罩（`share` / `paragraph-tools` / `about`）；
- 开发工具 / 引文 / 帮助标签页：偏好配置 `ribbon.tabs[].hidden = true`。

### 3.8 文档首页 Hub 与占位应用

- `/office` 页面使用 `PageShell`：
  - `title = 文档`
  - `subtitle = AI驱动的文档生成与编辑`
  - `agentScoped` + `agentBarContent=<AgentSelector variant="dropdown" showLabel={false} />`（与自动化页一致，保留专家选择列表）
  - 内容大卡片内居中展示应用入口网格（样式见 `dashboard/src/pages/Office/index.module.less`）：
    - Word（蓝色 W）→ `/office/word`（进入 WordCraft 空白文档）
    - PPT（橙色 P）→ `/office/deck`（空白页）
    - Excel（绿色 X）→ `/office/grid`（空白页）
    - PDF（红色 PDF）→ `/office/pdf`（空白页）
- 暂未实现 DeckCraft / GridCraft / PdfCraft，点击后进入 `OfficeBlankPage`（整块空白内容区，导航仍高亮「文档」）。

---

## 4. WordCraft 内部机制与本次修改要点

1. **偏好存储**：`localStorage["wordcraft/config.toml"]`，字段为 camelCase，例如 `startScreen`、`showDiscord`、`[ribbon]` 下 `[[ribbon.tabs]] name = "..." hidden = true`。`wordcraftBootstrap.ts` 在首个 iframe 启动前完成一次修补与写入。
2. **HostedFiles 保存语义**：`?host=parent` 模式下，`wordcraft:save` 消息格式为 `{name, saveAs, bytes}`。`saveAs: true`（另存为或未命名文档首次保存）会让宿主保存后将文档路径切换为新文件名；`saveAs: false` 表示覆盖当前文件或导出副本。
3. **打开与切文档**：
   - 宿主发送 `wordcraft:open {name, bytes}` 打开文档；
   - `file.new` 会在 WordCraft 内部创建未保存文档（如 `Document1`），必须紧接着 `file.saveAs` 才能成为工作区文件；
   - 多文档切换可用命令 `view.switchWindows {id}`（`id` 来自 `uiInspect().documents`）。
4. **字体**：中文依赖把字体写入 IndexedDB `wordcraft/fonts`；不存在系统字体自动回退。
5. **主题**：`execute("ui.theme", {value})` 使用显式 `light`/`dark`；颜色与 qingshan `ThemeContext.isDark` 同步。
6. **文件标签拦截坐标**：Canvas 上「文件」标签的有效点击区域为 iframe 局部坐标约 `x 7–52, y 30–60`（基于 0.21.0 界面布局）；升级 WordCraft 时需要重新校准。
7. **无参 `file.options` 的副作用**：`file.options {}` 会打开原生 File › Options（Backstage），因此保存选项时必须携带至少一个设置字段（如 `author`）。

---

## 5. 关键文件清单

### 后端

| 文件 | 作用 |
| --- | --- |
| `src/octop/api/routers/office.py` | 同源托管 `/wordcraft/*` 静态站点，MIME/缓存/路径穿越保护 |
| `src/octop/api/app.py` | 挂载 office 路由器 |
| `src/octop/api/routers/workspace.py` | 新增 `workspace/stat` 与 `workspace/binary` |
| `src/octop/infra/office/tools.py` | `office_read_docx` / `office_update_docx` 工具（支持 WordCraft 可打开的全部格式） |
| `src/octop/infra/office/formats.py` | 多格式 Markdown 往返转换（docx/odt/rtf/html/md/tex/txt，doc 只读；odt/rtf/doc 读用 anydoc） |
| `src/octop/infra/office/middleware.py` | `OfficeHintMiddleware`（当前文档路径 + 选区提示注入） |
| `src/octop/infra/utils/doc_edit.py` | `append_markdown_to_docx` 等 docx 转换辅助 |
| `src/octop/infra/agents/manager.py` | 工具注册、中间件挂载 |
| `src/octop/infra/agents/settings/tool_catalog.py` | 工具目录登记 |
| `src/octop/infra/agents/threads/artifact.py` | 将 `office_update_docx` 识别为文件产物工具 |
| `src/octop/api/routers/chat/models.py` | `office_document` / `office_selection` 字段解析 |
| `src/octop/api/routers/chat/turn.py` | 写入 metadata 并清洗选区（text 上限 20,000） |
| `src/octop/infra/gateway/process/processor.py` | 注入 `configurable.office_document` / `office_selection` |
| `scripts/fetch-wordcraft-web.sh` | 下载 WordCraft Web 构建 + Noto Sans SC 字体/OFL 许可 |

### 前端

| 文件 | 作用 |
| --- | --- |
| `dashboard/src/components/WordCraftEditor.tsx` | iframe 宿主桥接、保存/轮询刷新/冲突处理、活动文档绑定校验、主题同步 |
| `dashboard/src/utils/wordcraftBootstrap.ts` | 预置 `showDiscord/startScreen/ribbon` 偏好 + 写入中文字体到 IndexedDB |
| `dashboard/src/utils/wordcraftUiTweaks.ts` | Canvas 遮罩：共享、标题栏搜索/头像、Paragraph Tools、关于 |
| `dashboard/src/utils/wordcraftFileRibbon.ts` | 文件标签 → 自定义功能区 + 全部文件命令弹窗/交互 |
| `dashboard/src/utils/activeWordCraftDoc.ts` | 活动文档、选区读取器与跨 iframe 桥接 |
| `dashboard/src/utils/aiEditApp.ts` | 「AI辅助编辑」按文档类型分流：WordCraft/DeckCraft/GridCraft/PdfCraft |
| `dashboard/src/pages/Office/index.tsx` | 文档 Hub、WordOfficePage（WordCraft + 悬浮聊天）、空白占位页 |
| `dashboard/src/pages/Office/FloatingChat.tsx` | 悬浮聊天：顶部专家/返回/折叠，嵌入原 ChatPage |
| `dashboard/src/pages/Office/index.module.less` | 文档 Hub 应用入口样式 |
| `dashboard/src/pages/Chat/index.tsx` | `embed=1` 嵌入模式样式、`openWorkspace=1` 打开工作区 |
| `dashboard/src/layouts/MainLayout/index.tsx` | iframe 嵌套时跳过全局布局 |
| `dashboard/src/pages/Chat/hooks/chatStore.ts` | 发送时附带 `office_document` / `office_selection` |
| `dashboard/src/layouts/sidebarNav.tsx` / `sidebarNavLayout.ts` | 左侧「文档」入口与固定项 |
| `dashboard/src/routes/index.tsx` | `/office` Hub 与 `/office/word|deck|grid|pdf` 路由、全屏路径、导航高亮映射 |
| `dashboard/src/pages/Agent/Workspace/components/WorkspaceDrawer.tsx` | 工作区「WordCraft 编辑」入口 |
| `dashboard/src/pages/Chat/components/FilePanelContent.tsx` | 聊天文件面板「WordCraft 编辑」入口 |
| `dashboard/src/locales/zh.json` / `en.json` | `nav.office`（文档 / Documents）、`pageShell.office` 标题与副标题 |

### 运行时资源（gitignore）

- `vendor/wordcraft-web/`：WordCraft 0.21.0 Web 静态构建与字体（需执行 `scripts/fetch-wordcraft-web.sh`）；
- `vendor/wordcraft-web/fonts/NotoSansSC-VF.ttf` 与 `OFL.txt`。

---

## 6. 核心流程

### 6.1 手动编辑保存

1. 工作区点击「WordCraft 编辑」→ 路由 `/office/word?agent=main&file=/hint-test.docx`；
2. `WordCraftEditor` 拉取文件字节 → iframe 收到 `wordcraft:open`；
3. 用户编辑 → WordCraft 触发 `wordcraft:dirty`；
4. 用户保存（WordCraft 保存按钮或自定义功能区「保存」）→ `wordcraft:save`；
5. 宿主 `PUT /workspace/binary?expected_sha256=...` 写回，成功提示「已保存到工作区」；若文件已被 AI/其他窗口修改返回 409 → 提示冲突。

### 6.2 聊天 AI 修改文档

1. 用户点击发送 → `chatStore.ts` 读取 `getActiveWordCraftDoc()` 与当前选区；
2. WS 发送 `user_turn`（含 `office_document` / `office_selection`）；
3. 后端 `turn.py` 写入 metadata，`processor.py` 注入 `configurable`；
4. `OfficeHintMiddleware` 在系统提示和最新用户消息前注入「当前 WordCraft 文档路径 + 选区」提示；
5. 模型调用 `office_read_docx` 读取全文 → `office_update_docx` 写回工作区文件；
6. `WordCraftEditor` 轮询 `/workspace/stat` 发现 sha256 变化：
   - 文档干净 → 自动 `wordcraft:open` 刷新并提示；
   - 文档脏（用户有未保存修改）→ 显示冲突横幅等待点击「重新加载」（确认后丢弃本地修改并刷新）；
   - 活动文档非绑定文件 → 不自动刷新，提示未绑定并可切回工作区文档。

### 6.3 选区改写

1. 用户在 WordCraft 选中文本 → 点击发送；
2. `readActiveWordCraftSelection()` 调用 `window.wordcraft.docInspect({})` 读取 `selection`（排除折叠光标）；
3. 选区随 `office_selection` 进入提示词 `<selection>…</selection>`；
4. 模型只改写选区文本并 `office_update_docx` 写回全文；编辑器刷新后显示更新结果。

### 6.4 文档首页导航

1. 左导航「文档」→ `/office` Hub（标题/副标题/专家选择/应用图标）；
2. 点击 Word → `/office/word`（空白文档）；
3. 点击 PPT/Excel/PDF → `/office/deck|grid|pdf` 空白页；
4. 任意子路由下左导航仍高亮「文档」；再次点击「文档」回到 Hub。

---

## 7. 关键问题与修复记录

| 问题现象 | 根因 | 修复 |
| --- | --- | --- |
| 聊天只回复「写好了」但 WordCraft 未生成内容 | 模型不知道当前打开文档路径，也未强制写回文件 | 新增 `office_read_docx/office_update_docx` 工具 + `OfficeHintMiddleware` 注入路径与「必须写回」要求（`7b9c1cf8`） |
| 旧会话中选区提示被忽略 | 长历史对话冲淡 system prompt 中的选区提示 | 将提示 `SystemMessage` 插入到最新用户消息之前，并同时追加到 system_message（`8651d72d`） |
| WordCraft 中文显示为方框 | Web WASM 无系统字体 fallback，内置字库无中文字体 | 首次加载把 Noto Sans SC 写入 IndexedDB `wordcraft/fonts`，WordCraft 启动自动加载（`24690717`） |
| WordCraft 深浅色不跟随系统 | `ui.theme = "system"` 在 Web 环境下不生效 | 读取 qingshan `useTheme().isDark` 并显式 `execute("ui.theme", light/dark)`（`3fb499cb`） |
| 悬浮聊天侧栏占位导致高度为 0 / 收起输入框跑到顶部 / 内部跳转后丢失 embed | embed 布局顺序与 iframe 嵌套判断问题；隐藏消息区缺少弹性占位 | MainLayout 识别嵌套 iframe；embed 模式重排；`visibility:hidden` 保留占位；`ResizeObserver` 测量输入区高度；窄宽度强制桌面输入框样式（`3fb499cb` / `c93e6ef9`） |
| 「文件」仍显示蓝色全屏 Backstage 菜单 | 该 UI 为 WordCraft Canvas 硬编码，无法通过偏好移除 | 捕获 File 标签点击，改为 DOM 自定义功能区，按功能区分组重排 10 个命令并接原生命令（`04c5f1ed`） |
| 新建文档后让 AI 写文章，WordCraft 显示空白 `Document1`，文章却写到旧文件；出现「文件已被修改」横幅 | 「新建」创建了 WordCraft 内部未保存文档，宿主仍绑定旧工作区文件；编辑区因活动文档脏且外部变化拒绝刷新 | 新建改为「文件名弹窗 → `file.new` + `file.saveAs` 创建工作区文件」；`WordCraftEditor` 轮询 `uiInspect.documents` 校验活动文档，非绑定文档时清除聊天绑定并提示「切回工作区文档」；未绑定时不自动刷新工作区文件（`d857a4cd`） |
| 另存为后刷新又回到旧文件 | `currentRel` 更新了但地址栏 `file` 参数未更新 | 另存为成功后 `history.replaceState` 更新 `/office/word?agent=…&file=…`（`d857a4cd`） |
| 左导航仍显示 Office / 点击后直接进入 WordCraft | 入口与路由仍是旧版设计 | 导航改名「文档」；`/office` 改为 Hub（参考自动化布局，保留专家选择）；`/office/word` 进入 WordCraft；新增占位路由（`e83d520e`） |
| 打开 WordCraft 先停在启动页 | WordCraft 默认 `startScreen = true` | 偏好预置 `startScreen = false`（预置版本升至 v2）（`e83d520e`） |
| 右上角搜索框/用户头像/帮助入口干扰使用 | 标题栏为 Canvas 硬编码控件 | 标题栏 DOM 遮罩隐藏搜索框与用户头像；Discord 由偏好关闭；Developer/Citations/Help 标签由偏好隐藏（`24690717` / `e83d520e`） |
| 早期状态栏「WordCraft xxx.docx 就绪 [刷新]」多余 | 初版为调试/刷新自建的状态条 | 移除状态栏，只保留必要的条件提示浮层（`24690717`） |

---

## 8. 测试与验证

已在本地（`0.0.0.0:8088`，Dashboard 构建 `BUILD_FAST=1 npx vite build`）验证：

- 工作区 `.docx` 打开、手动编辑、保存回工作区；`expected_sha256` 409 冲突处理；
- 聊天指令写文档 → AI 调用工具写入 → 编辑器自动刷新显示新内容；
- 选中文字后发送改写指令 → 选区注入生效，只改写选区并写回；
- WordCraft 中文字体正常渲染；深浅色跟随 qingshan 主题；
- 隐藏/遮罩生效：Share、Paragraph Tools、About、标题栏搜索框与用户头像、Discord、Developer/Citations/Help 标签；
- 文件功能区：新建/打开/信息/恢复/保存/另存为/打印/导出（PDF）/关闭/选项；新建工作区文件并绑定；另存为更新地址栏；未保存修改确认；
- 活动文档非绑定提示 +「切回工作区文档」；
- 文档 Hub：标题/副标题/专家选择栏/四个应用图标；Word 进入空白文档；PPT/Excel/PDF 进入空白页；旧 `/office?agent=&file=` 链接自动跳转；
- 工作区入口「WordCraft 编辑」跳转 `/office/word?...` 并正常加载文档与悬浮聊天。

---

## 9. 已知限制与后续建议

1. **AI 文档工具支持 WordCraft 可打开的格式**：`office_read_docx` / `office_update_docx` 支持 `.docx`、`.odt`、`.rtf`、`.html/.htm`、`.md/.markdown`、`.tex`、`.txt`；legacy `.doc` 可读但不可写（WordCraft 本身也仅导入），更新时提示另存为 `.docx`。读写以 Markdown 为中间表示，复杂排版/图片/颜色在往返中会简化。
2. **WordCraft 0.21.0 UI 坐标耦合**：DOM 遮罩与 File 标签拦截坐标依赖当前版本的 Canvas 布局（0.21.0）；升级 WordCraft 版本后需重新校准像素位置与配色。
3. **自定义文件功能区为简化实现**：信息/恢复/选项为轻量弹窗（选项只覆盖常用设置项），不等同于原生完整 Backstage 页面；导出提供 PDF/PNG 两种。
4. **本机打开文件与工作区绑定**：通过功能区「打开」打开本地文件后不会自动导入工作区，界面会显示「当前编辑器显示的不是工作区文档…」提示；需另存为工作区文件后才能被 AI 修改。
5. **多文档场景**：WordCraft 内部多文档与宿主绑定通过活动文档校验 + 切回处理；建议保持一个 Office 页面对应一个工作区文档，减少内部分叉。
6. **冲突与撤销尚未增强**：目前外部/AI 修改与本地未保存修改冲突时只能「重新加载（丢弃本地修改）」，还没有差异对比、三选一合并或 AI 修改前快照撤销；建议后续实现：
   - 发送前自动保存本地修改；
   - AI 写入后自动刷新 + 定位变更；
   - 冲突弹窗（加载 AI 版本 / 保留本地覆盖 / 另存副本）；
   - 每次 AI 写入前快照，支持聊天消息上「撤销本次修改 / 查看差异」。
7. **DeckCraft / GridCraft / PdfCraft 未实现**：目前仅空白占位页。
8. **文档首页图标数量**：需求文字提到「5 个图标」，但列出的应用为 Word、PPT、Excel、PDF 共 4 个；当前按 4 个实现，如确认第 5 个应用再补充。
9. **部署依赖**：`vendor/wordcraft-web/` 不入库，部署时需执行 `scripts/fetch-wordcraft-web.sh` 或配置 `OCTOP_WORDCRAFT_WEB_DIR` / `{OCTOP_HOME}/wordcraft-web`；字体文件也需随静态目录提供。
10. **WPS 格式评估**：WordCraft 0.21.0 支持 `.docx/.odt/.rtf/.html/.md/.tex/.txt`（`.doc` 仅导入），不支持 WPS 专有二进制格式 `.wps/.wpt/.et/.ett/.dps/.dpt`。WordCraft 按内容嗅探打开文件：实测将 `.docx` 改名为 `.wps` 可正常打开（内容为 OOXML），无法识别的二进制会退化为文本导入，但真正的 WPS 二进制文档会出现乱码/丢失格式，不能视为可用。建议 WPS 用户另存为 `.docx`（Word）后再使用 WordCraft 与 AI 编辑；WPS 的 `.xlsx/.pptx` 分别对应 GridCraft/DeckCraft（暂未实现）。`AI辅助编辑` 入口目前不映射 `.wps/.et/.dps`。

---

## 10. 提交记录（`test-office` 分支）

| 提交 | 说明 |
| --- | --- |
| `257b781d` | 接入 WordCraft 编辑器（左导航 Office + 工作区 docx 手动编辑 + 聊天 AI 修改） |
| `7b9c1cf8` | 聊天轮次携带当前 WordCraft 文档，AI 短文写入打开的 docx 并自动刷新 |
| `8651d72d` | 聊天发送时读取 WordCraft 选区并注入提示词（`office_selection`） |
| `df51fc16` | WordCraft 编辑跳转 Office 页直开文件；右下角悬浮聊天；WordCraft 主题跟随系统 |
| `3fb499cb` | 悬浮聊天嵌入原聊天页并默认折叠输入区；WordCraft 主题显式跟随应用/系统深浅色 |
| `24690717` | 移除 WordCraft 状态栏；内置中文字体并默认隐藏 Discord/多余标签/共享/Paragraph Tools/关于 |
| `c93e6ef9` | 悬浮聊天改为顶部选专家 + 返回工作区 + 折叠按钮，底部复用原聊天输入框 |
| `04c5f1ed` | 文件标签改为功能区，按功能区重排新建/打开/信息/恢复/保存/另存为/打印/导出/关闭/选项 |
| `d857a4cd` | 聊天仅绑定当前显示的 WordCraft 文档；新建改为创建工作区文件；非绑定文档提示并可切回 |
| `e83d520e` | 导航 Office 改为文档；文档首页展示文档应用入口；Word 进入空白文档；隐藏 WordCraft 右上角搜索与头像 |
| `f9fdb32f` | 工作区入口改为 AI辅助编辑，按文档类型进入 WordCraft/DeckCraft/GridCraft/PdfCraft |
| `ae7c079e` | docs: 新增 WordCraft 接入与改造说明 |
| `f6b3a368` | AI 文档工具支持 WordCraft 可打开的全部格式（odt/rtf/html/md/tex/txt/doc 只读） |

---

## 11. 附录：本地运行与调试

- 获取 WordCraft 静态资源与字体：

```bash
scripts/fetch-wordcraft-web.sh
```

- 构建 Dashboard（前端改动后）：

```bash
cd dashboard
BUILD_FAST=1 npx vite build
```

- 本地运行（示例）：

```bash
OCTOP_HOME=E:/qingshan-1205/qingshan-1205-main/.octop-data \
  .venv/Scripts/octop.exe run --host 0.0.0.0 --port 8088
```

- 常用调试入口：
  - `/office`：文档 Hub；
  - `/office/word`：WordCraft 空白文档；
  - `/office/word?agent=main&file=%2Fhint-test.docx`：工作区文档编辑 + 悬浮聊天；
  - WordCraft 页面 API（在 iframe `contentWindow.wordcraft` 上）：
    - `execute("file.save", {})` / `execute("file.info", {})` / `execute("file.options", {...})`；
    - `uiInspect({})`：`ui`、`documents`、`dirty`、`canvasRect`；
    - `docInspect({})`：正文块与选区 `selection`。
