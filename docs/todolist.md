## Initial

```
结合本机的资源和已经创建的一些尝试的 apps，我想进一步开发出如下 app:

1. 用ollama list 的 jinyong:latest 来创建短篇古典小说。
2. 用 Codex 的 ChatGPT 来帮我把这小说做成合理的解说词。类似于《三国演义》《小人书》那样的。
3. 火山引擎 seedream-5.0绘图
- [https://ark.volcengine.com/region:cn-beijing/subscription/agent-plan](https://ark.volcengine.com/region:cn-beijing/subscription/agent-plan)
- seedream-5.0-pro or seedream-5.0-flash 用来绘制中国经典连环画《三国演义》传统连环画风格的images, 为这些解说词配置图片。
4. 用qwen3-tts 袁阔成评书风格, 用这些解说词进行解说。或者用我训练的GPT-SoVITS: /Users/william.jiang/my-tests/poc-wuxia/yuan_kuocheng-5/
5. 《雨夜三声》的绘图效果比《断剑寒江》要好。《三国演义》古典连环画的风格是黑白的，尽量和《三国演义》古典连环画的风格保持一致。

总结:

就是用金庸 jinyong:latest 模型先随机生成一段小说。然后用GPT把它变成《三国演义》小人书风格那样的多页解说。
然后根据每一页上的解说词，用seedream绘制对应的图片，然后用袁阔成的声音来解说每一页的解说词。
```

## 《雨夜三声》

- [x] 《雨夜三声》16 页解说词与 `yuan-zh` 配音已完成
- [x] 16 页 Seedream 插图已完成，统一为 2560×1440 横幅画幅
- [x] 阅读器已按图片、解说词、音频播放器顺序呈现
- [x] Seedream 认证支持 `VOLCENGINE_API_KEY` 优先、`ARK_API_KEY` 回退
- [x] Seedream 默认强制黑白白描、旧书纸张质感，禁止彩色上色与彩色光照
- [x] 每页支持确认费用后单独“重新绘图”，只覆盖当前页图片和 prompt
- [x] 页号使用中文数字加顿号，并继承解说正文颜色



## 《断剑寒江》

### 配音 (选用GPT-SoVITS)
- 袁阔成评书声音的训练在: /Users/william.jiang/my-tests/poc-wuxia/yuan_kuocheng-5/ (GPT-SoVITS)
- Qwen3‑TTS yuan-zh 配音

### 人物一致性

在设计每一页图画之前，你要故事里找到不同人物。给每一个人物先设计一个形象模板/人物造型. 以后每页都要参考作画。这样可以保持人物的一致性，每页同一人物应该能够辨识出来。


## 附录

- [x] 生图时自动读取 `characters.json`，将人物造型模板注入当前页 Seedream prompt

- 当前中国传统的古典连环画, 《三国演义》风格的连环画效果很好，保持这种效果。
- 人物一致性: 你要先根据故事内容定义人物的形象。在每页保持人物形象的一致性。比如人物楚南天，在每一页，不管是从任何角度或者故事内容, 都能认出这个人是楚南天。
- 所以，在设计每一页图画之前，你要故事里找到所有的人物，然后根据故事内容，给每一个人物先设计一个形象模板. 以后每页都要参考这个形象模板作画。这样可以保持人物的一致性，每页同一人物保持一致性。

