# 江湖绘卷 · 本地 AI 武侠评书连环画工作坊

一个跑在本机的单文件 Web 应用：用本地 Ollama 模型创作原创武侠短篇并改编成传统连环画分镜，用本地声音克隆工具配音，按小人书版式逐页阅读或自动连播。

可复用的完整制作流程见 [classical-multimedia-novel skill](skills/classical-multimedia-novel/SKILL.md)。

## 运行

```bash
# 方式一：双击启动（自动打开浏览器）
./江湖绘卷.command

# 方式二：命令行
python3 app.py
```

默认监听 `http://127.0.0.1:8787/`，若端口被占用会自动顺延尝试后 20 个端口（可用环境变量 `PORT` 指定起始端口）。仅需要 Python 3 标准库，无额外 pip 依赖。

## 依赖

| 组件 | 说明 |
|---|---|
| Ollama | 默认 `http://127.0.0.1:11434`；故事模型 `jinyong:latest`，改编模型 `qwen3.5:latest`，可用 `STORY_MODEL` / `ADAPT_MODEL` 覆盖 |
| qvoice | `~/my-voice/qwen3-clone-voices/qvoice`，声音 `yuan-zh`（本地 Qwen3-TTS，Apple Metal） |
| 火山方舟 Seedream | 可选，默认关闭。需在 `.env` 设置 `VOLCENGINE_API_KEY` 或 `ARK_API_KEY`，并设置 `ENABLE_SEEDREAM=1` 后重启，会消耗云端额度 |

`.env` 由启动时的 `load_env()` 加载。生图按 `VOLCENGINE_API_KEY`、`ARK_API_KEY` 的顺序尝试认证，支持 `ENABLE_SEEDREAM`、`SEEDREAM_MODEL`、`STORY_MODEL`、`ADAPT_MODEL`、`PORT`。Agent Plan 图片接口使用专属 Base URL `https://ark.cn-beijing.volces.com/api/plan/v3/images/generations`。

## 功能

- **随机创作新书**：从引子随机取题，金庸模型生成短篇 → 改编为自然长度的 8–20 页分镜 JSON，失败重试一次。
- **书架与阅读器**：侧边书架显示封面、页数、配音进度，并优先占用侧栏空间；每页按图片、解说词、原生音频播放器连续呈现，支持上一页/下一页、键盘方向键、空格播放/暂停、自动连播。
- **附属信息**：声音模型、火山引擎工具和参考 Demos 位于书架下方的低优先级区域，默认收起，点击“附属信息”后展开详情。
- **修改本页**：编辑解说词和画面描述，保存到 `book.json` 与 `story.txt`。
- **配音**：单页生成/重新配音、整本补齐配音、整本强制重配；逐页写入 WAV。
- **插图（未授权默认关闭）**：调用火山方舟 Seedream 生成 2560x1440 黑白旧书风格插图，写入 `<页号>.jpg` 和提示词记录；人物模板会从 `characters.json` 注入每页 prompt；支持整本补齐和当前页“重新绘图”。重绘单页前会确认云端费用。
- **古典版式**：页号使用中文数字加顿号并继承解说正文颜色，不使用红色；解说区不显示“解说”标题。
- **异步任务**：耗时操作以后台任务运行，前端轮询 `/api/jobs/<id>` 显示进度。

## 数据存储

书籍数据在 `books/<书号>/`（已被 `.gitignore` 忽略，不提交）：

```
books/001/
  raw.txt       # 原始短篇小说
  book.json     # {"title", "pages":[{"text","scene"}], "created"}
  story.txt     # 每行 "text|scene"
  characters.json # 跨页面复用的人物造型模板
  0.wav ...     # 逐页配音
  0.jpg ...     # 插图（若已生成）
  0.prompt.txt  # 插图提示词（若已生成）
```

当前本地示例：`books/001`《雨夜三声》，16 页，16/16 已配音，16/16 已生成插图。

## HTTP API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 单页前端应用 |
| GET | `/api/books` | 书架列表与 `seedream_enabled` |
| GET | `/api/books/<id>` | 书籍详情（逐页文本、场景、音频/图片 URL） |
| GET | `/api/books/<id>/audio/<i>` | 第 i 页 WAV |
| GET | `/api/books/<id>/image/<i>` | 第 i 页插图 |
| GET | `/api/jobs/<id>` | 任务状态（`running` / `done` / `failed`） |
| POST | `/api/books/create` | 新建一本书（后台任务） |
| POST | `/api/books/<id>/tts/<i>` | 单页配音（后台任务） |
| POST | `/api/books/<id>/tts-all` | 整本配音，body `{"force": true}` 可强制重配 |
| POST | `/api/books/<id>/edit/<i>` | 修改单页 `text` / `scene` |
| POST | `/api/books/<id>/illustrate/<i>` | 单页插图（需 Seedream 已启用） |
| POST | `/api/books/<id>/illustrate-all` | 整本补齐插图（需 Seedream 已启用） |
