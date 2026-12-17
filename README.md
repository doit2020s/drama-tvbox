# 漫剧与短剧 · 影视仓订阅

[![每日检测](https://github.com/doit2020s/drama-tvbox/actions/workflows/update.yml/badge.svg)](https://github.com/doit2020s/drama-tvbox/actions/workflows/update.yml)

把下方单仓地址粘贴到影视仓的「设置 → 配置地址」，保存后切换站点。首次加载时若显示综合推荐，请点开相应分类。

```text
https://raw.githubusercontent.com/doit2020s/drama-tvbox/main/output/tvbox.json
```

<img src="subscription.png" alt="影视仓订阅链接二维码" width="180">

[打开订阅](output/tvbox.json) · [订阅检测记录](output/status.json) · [云端检测记录](output/cloud.json) · [运行日志](https://github.com/doit2020s/drama-tvbox/actions)

## 怎么选

| 想看 | 站点和筛选方式 |
| --- | --- |
| 漫剧 | 「动态漫」在量子国产动漫分类中按标题筛选，索尼的「漫剧」分类支持浏览 |
| AI 真人剧 | 在量子「AI漫剧」里按「AI真人」「真人AI」「仿真人」三个标题关键词分别浏览。可能重复或漏收，标签由上游提供 |
| AI 漫剧 | 名称包含「AI漫剧」的分类入口 |
| 短剧 | 「短剧」「短剧大全」及「ai短剧」分类。通用 AI 短剧可能包括动画 |

每个入口是 TVBox 的 JSON 采集站点，不要求下载额外插件。站点名称指示筛选规则，客户端是否保留查询参数会影响展示。部分版本的全局搜索可能超出选定分类。

## 如何更新

- GitHub Actions 每天计划在北京时间 08:17 运行，实际开始时间取决于排队情况。也可在 Actions 中选「每日检测与更新」手动运行。
- 逐个读取 [候选源](config/sources.json) 的实时分类，按名称匹配分类编号，拉取列表并按剧目 ID 请求详情。新增剧集由客户端直接读取上游接口。新增供应商需修改候选清单。
- 每个入口每天从第一页轮换抽查最多 3 部剧，每部取第一集首条播放线路。解析 HLS 主清单和媒体清单，截取约三分之一处的 TS 分段样本，用 FFmpeg 解码一帧。只检查 HTTPS 的未加密 MPEG-TS 线路。至少 2 部成功才计入通过。
- 当日通过的站点排在前面。单个入口失败后，沿用同一接口最近 72 小时内通过的记录并标为「待复检」。如果没有可用结果，保留上一次发布的文件。云端未覆盖四类、通过数少于最近 24 小时内的本机结果，或运行中已有其他发布时，只记录云端检测结果，保护已发布的完整订阅。另设本机定时复检，status.json 的 origin 字段区分 local 和 github。请结合检测日期和 preserved_previous 判断是否沿用旧版。
- 结果只反映抽查时所用网络。地区限制、上游变化和播放器兼容性都会影响实际播放。播放清单、视频分段和解码画面不提交到仓库。

## 维护

编辑 [config/sources.json](config/sources.json)，给站点设置唯一 key，填写 section、name、api、category。可选 keyword 用于固定检索词。运行环境需要 Python 3.11 以上、curl 和 FFmpeg，可通过 FFMPEG 环境变量指定可执行文件。

```sh
python3 -m unittest discover -s tests -v
python3 scripts/update.py
```

本项目仅发布配置与抽查状态，不托管影视作品。请仅访问有权使用的内容。
