---
name: classical-multimedia-novel
description: Create a short original Chinese wuxia or classical novel and turn it into a complete illustrated, narrated traditional Chinese comic. Use this skill whenever the user asks for a 金庸风格短篇、三国演义小人书式解说、古典连环画分镜、Seedream illustrations, or 袁阔成-style narration. The workflow uses local Ollama jinyong:latest, ChatGPT/Codex for editorial adaptation, Volcengine Seedream 5.0 for page art, and local Qwen3-TTS yuan-zh or GPT-SoVITS when a working runtime exists.
---

# 古典小说多媒体连环画

将一篇原创短篇小说制作成不超过 20 页的古典连环画作品。页数根据故事自然长度决定，不固定为 16 页或 10 页。每页包含解说词、插图和音频，最终可以在本地阅读器中翻页播放。

## 资源与默认选择

- 小说模型使用本机 Ollama 的 `jinyong:latest`。
- 故事改编和编辑使用 Codex/ChatGPT。要求将原稿整理为传统《三国演义》小人书式的评书旁白和分镜。
- 插图使用火山方舟 Agent Plan 的 Seedream 5.0。默认优先 `doubao-seedream-5.0-flash` 控制费用，需要更高质量时再选择 `doubao-seedream-5.0-pro`。
- Agent Plan 页面是 `https://ark.volcengine.com/region:cn-beijing/subscription/agent-plan`。
- 图片接口使用 Agent Plan 专属 Base URL。不要把普通 `/api/v3` endpoint 与 Agent Plan Key 混用。
- 配音优先使用本机 Qwen3-TTS `yuan-zh`。GPT-SoVITS 权重目录是 `/Users/william.jiang/my-tests/poc-wuxia/yuan_kuocheng-5/`。只有本机存在可运行的 GPT-SoVITS 推理环境时才使用该权重，否则直接跳过 GPT-SoVITS 并使用 `yuan-zh`。
- 传统连环画画风参考《三国演义》。默认使用黑白白描、钢笔细线、旧纸纹理、传统人物绣像、古典山水和横幅构图，禁止无理由加入彩色。重点参考《雨夜三声》第一页的效果，保留旧书纸张、墨线深浅、印刷磨损和泛黄痕迹。
- 黑白是硬性约束：Seedream prompt 必须写明严格黑白、不加彩色、禁止彩色光照和上色。若出现彩色，该页必须重绘。

## 成本与确认

Seedream 是付费云端服务。开始任何图片生成前，检查 `.env` 中的 `ENABLE_SEEDREAM=1` 和 API Key，并在用户没有明确授权本次云端调用时先询问。默认使用 Flash，先生成一张样图确认画风，再批量生成。不要因为重启、编辑文字或重新打开页面而重绘已有图片。

配音和图片都应复用已有文件。只有页面缺少资源或用户明确要求重生成时才调用对应模型。

## 标准工作流

### 1. 生成短篇小说

调用本机 Ollama：

```text
model: jinyong:latest
```

生成一篇原创古代武侠或古典小说。故事要有清晰冲突、可视化场景、伏笔和完整结局。情节需要有变化和递进，至少包含一次有因果作用的打斗、追逐、斗智或险境，避免只围绕单一地点和单一对话推进。保存原稿，便于回溯。

### 2. 改编为小人书解说和分镜

让 Codex/ChatGPT 输出结构化分页内容。每页包含：

```json
{"text":"50到100字的中文评书解说词","scene":"画面分镜描述"}
```

总页数不得超过 20 页，按情节自然分成 8–20 页，不要为了凑固定页数拆分或重复情节。旁白使用通顺的第三人称评书语气，像传统《三国演义》连环画的页下注文。前后页要承接人物动机、线索和动作，不能出现突然改变的身份、地点或结果。分镜写清时间、地点、动作、景别和环境，不在图片中生成文字。页下注页号使用“一、”“二、”等中文数字加顿号，颜色继承正文，不使用红色强调。

### 3. 建立人物造型模板

人物一致性是连环画质量的核心要求。必须先根据完整故事定义人物形象，再设计任何一页图画。读者应当能够在正面、侧面、背影、远景、战斗和不同情绪的画面中认出同一个人物。例如楚南天在每一页都要保持可辨识的脸型、发式、服装、武器和年龄感。

在生图前从全文提取所有人物，为每个人建立固定模板：

- 姓名
- 年龄和脸型
- 发式或冠帽
- 固定服装颜色和材质
- 武器或随身物件
- 一项容易辨识的特征

把人物模板保存为 `characters.json`。每一页的 Seedream prompt 必须把当前 scene 中出现人物的完整模板拼接进去。人物在正面、侧面、远景和动作场面中都保持相同服装、发式、年龄感和辨识特征。不要让模型根据单页 scene 临时重新设计人物。

生图前逐页检查人物名单。若某页出现未定义的人物，先补充人物模板再调用 Seedream。生图后抽查连续页面，发现脸型、发式、服装颜色、武器或年龄感明显漂移时，只重绘相关页面并继续使用同一模板。

### 4. 生成连环画插图

使用统一的全局画风前缀：

```text
中国传统经典连环画《三国演义》风格，黑白白描，不加彩色，钢笔细线勾勒，传统人物绣像与衣纹，古典建筑山水细节丰富，横幅构图，泛黄旧书纸张，墨线深浅和轻微印刷磨损，像《雨夜三声》第一页。
```

每页 prompt 由三部分组成：全局画风、人物固定造型、当前页面 scene。人物模板必须真正传入 API。要求严格黑白，不要彩色上色、彩色光照、标题、对白、现代物品或水印。图片中的篆印只在叙事需要时出现，页面文字和页下注由阅读器排版。图片尺寸使用横幅 `2560x1440`。将结果按页保存，例如 `0.jpg`、`1.jpg`，并保存对应的 `.prompt.txt`。

先生成第 1 页进行视觉检查。用户认可后再生成其余页面。已有图片只复用，不自动重绘。阅读器必须为每页提供“重新绘图”按钮。用户确认费用后，只调用该页 Seedream 并覆盖该页图片和 prompt，不影响其他页。

### 5. 生成评书音频

优先尝试 GPT-SoVITS，前提是本机存在 `GPT_SoVITS` 推理代码、依赖环境或运行中的服务，并且能加载：

```text
/Users/william.jiang/my-tests/poc-wuxia/yuan_kuocheng-5/autoDL/袁阔成三国演义-e15.ckpt
/Users/william.jiang/my-tests/poc-wuxia/yuan_kuocheng-5/autoDL/袁阔成三国演义_e8_s464.pth
```

如果只有权重文件而没有推理运行时，不要假装使用了 GPT-SoVITS。直接调用本机 Qwen3-TTS 工具：

```bash
~/my-voice/qwen3-clone-voices/qvoice say yuan-zh --file page.txt --out page.wav
```

每页解说词生成一个 WAV，按页面索引保存。已有音频只复用，不自动重新配音。

### 6. 完整性检查

完成前检查：

- 页数在 1–20 页之间
- 每页同时存在 `text`、`scene`、插图和音频
- 主要人物在 `characters.json` 中有唯一模板
- 同一人物跨页面保持可辨识的脸型、发式、服装、武器和年龄感
- 图片保持黑白古典连环画风格
- 页号与解说文字使用同一正文色，不使用红色页号
- 页面顺序是图片、解说文字、音频播放器
- 页下注文字字号适中、留白充足，不显示多余的“解说”标签，可使用低调的篆印或页码装饰与古典画面匹配
- 不输出 API Key，不把 `.env`、模型权重或个人参考录音放进公开产物

## 推荐输出结构

```text
books/<book-id>/
  raw.txt
  book.json
  story.txt
  characters.json
  0.jpg ... 19.jpg
  0.prompt.txt ... 19.prompt.txt
  0.wav ... 19.wav
```

`book.json` 至少包含 `title`、`created`、`characters` 和 `pages`。`pages` 中每项包含 `text` 和 `scene`。完成后在本地阅读器中展示图片、解说词和音频播放器。

## 失败处理

- Ollama 不可用时，保留错误信息和已有原稿，不删除书稿目录。
- ChatGPT 输出分页 JSON 不完整时重试并校验页数，不进入生图阶段。
- Seedream 认证失败时检查 Agent Plan Key、Base URL 和 `ENABLE_SEEDREAM`，不要重复盲目调用。
- GPT-SoVITS 缺少推理环境时跳过并使用 Qwen3-TTS `yuan-zh`。
- 任一页资源生成失败时只重试该页，保留其他已经完成的页面。
