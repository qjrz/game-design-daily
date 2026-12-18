# 每日游戏策划阅读

一个面向“准备入行游戏策划、每天想学一点策划方法”的静态阅读看板。

每天北京时间 07:00，GitHub Actions 运行 Python 脚本，从 **GameLook** 和 **GameRes 游资网策划栏目** 各挑最多 2 篇与游戏策划相关的文章，写入 JSON，再由原生 HTML/CSS/JS 页面展示。不调用付费 API，不调用大模型，推荐理由完全由规则生成，页面不直接抓取来源网站。

线上地址：<https://qjrz.github.io/game-design-daily/>

当前仓库里的 `data/` 是 2026-12-18 实际抓取并按“资深策划编辑”规则重新精选的数据，不是占位内容：

- GameLook：2 篇 — 主选《穿越火线：潜伏》主创研发问答（敌人设计、潜行机制、叙事与世界观）；补位《英雄联盟》《云顶之弈》定制版进驻 Roblox 的产品/平台适配分析（学习视角：定制、玩法、IP 衍生）。
- GameRes 游资网：2 篇 —《龙胤立志传》制作人分享 10 年 3 款作品开发经验；《游戏数值设计：资深数值策划的底层思考》。

## 页面预览

桌面浅色模式（1440px 视口）：

![桌面浅色模式预览](preview/desktop-light.png)

手机浅色模式（375px 视口，完整长图）：[preview/mobile-light.png](preview/mobile-light.png)

## 功能

- 今日推荐按来源分组，桌面 2 列、手机 1 列，每个来源最多 2 张卡片
- 卡片包含标题链接、来源、发布时间、摘要、规则生成的推荐理由、关键词标签、标记已读
- 筛选：全部 / GameLook / GameRes / 未读
- 搜索：标题和摘要，支持多关键词（空格分隔，需同时命中）
- 已读状态保存在浏览器 `localStorage`，刷新后保留；已读卡片降低视觉权重，可再点“标为未读”
- 历史推荐折叠区默认收起，展示最近 14 天历史（不含今日）
- 明确的加载中、加载失败、空结果、来源文章不足提示
- 纯原生 HTML/CSS/JS，无外部 CDN、字体、框架；系统字体；支持 `prefers-color-scheme` 深色模式
- 响应式布局，375px 宽度无横向滚动；可见键盘焦点、跳转链接、语义化标签和状态播报

## 项目结构

```text
.
├── index.html
├── styles.css
├── app.js
├── data/
│   ├── today.json          # 今日推荐（页面数据源）
│   ├── history.json        # 最近 30 个自然日历史，日期倒序
│   └── seen.json           # 已推荐文章 id → 最近推荐日期
├── scripts/
│   ├── fetch_articles.py   # 抓取、解析、筛选、评分、去重、写入
│   └── requirements.txt    # 仅 requests、lxml
├── tests/
│   └── test_fetch_articles.py  # 离线单元测试
├── .github/workflows/daily.yml
├── .gitignore
├── preview/                # 真实数据下的页面预览截图
└── README.md
```

## 来源探测与解析方式

以下结论基于 2026-12-18 对真实来源的探测，解析以当时页面为准。

### GameLook：官方 RSS 优先，HTTP 回退

- 首选 `https://www.gamelook.com.cn/feed`，失败后回退 `http://www.gamelook.com.cn/feed`。
- 探测时本机访问 443 被拒绝（`ECONNREFUSED` / WinError 10061），HTTP feed 返回 301 到 `/feed/` 后 200，是合法的 WordPress RSS 2.0。
- 用 `lxml.etree` 解析 `<channel>/<item>`，读取 `title`、`link`、`pubDate`、`description`、`category`。不读取 `content:encoded` 正文。
- `pubDate` 用 `email.utils.parsedate_to_datetime` 解析并转换为北京时间；解析失败时记为缺失、写日志并跳过该候选，不会崩溃（页面遇到缺失的 `published_at` 也会显示“发布时间未知”）。
- 摘要会去掉 HTML 标签和 `【GameLook专稿……】`、`GameLook报道/` 等固定前缀，再截断到 120 个字符以内（含省略号）。
- 函数：`parse_gamelook_rss()`、`fetch_gamelook_feed()`。

### GameRes 游资网：解析策划栏目列表

请求 `https://www.gameres.com/list/25`，用 `lxml.html` 解析服务端渲染的列表。稳定选择器（写在 `scripts/fetch_articles.py` 顶部常量中）来自对真实 DOM 的检查：

```text
article.feed-item                                         # 主列表项；不解析 article.hot-item 热点区
  a.feed-item-title-a                                     # 标题链接 href
    span.feed-item-title-text                             # 标题文本
  p.feed-item-summary                                     # 摘要
  time.feed-item-time                                     # 发布时间（近期为相对时间，较早为 MM-DD）
  div.article-tag span.typespan                           # 站点分类，如“职场”“产品分析”
```

- 原创文章所在的 `article.feed-item` 会额外带 `is-original` 类，解析时记录为原创标记，用于跨来源去重。
- `time.feed-item-time` 有两种实际写法：近期文章会用相对时间（实测出现过 `46分钟前`，解析器同时支持 `刚刚`、`N秒/分钟/小时/天/周前`、`今天/昨天/前天` 及可选 `HH:mm`）；较早文章只有月日（如 `12-16`）。相对时间按抓取时刻换算成北京时间；月日的年份按运行当天推断，若推断出的日期比今天晚超过 1 天则归到上一年（处理跨年）。只有日期、没有时间时，按北京时间 `00:00:00` 记录。
- `/wl?m=<hash>` 是 GameRes 的文章链接形式，`m` 是定位参数，URL 规范化时保留，只去掉 `utm_*`、`spm`、`from`、`share_*` 等追踪参数和 `#fragment`。
- 找不到 `article.feed-item` 或条目缺少标题/链接时，输出明确错误日志并抛 `SourceError`，退出码 1，**不写任何数据文件，也不生成假条目**。
- 函数：`parse_gameres_list()`、`fetch_gameres_list()`、`parse_gameres_datetime()`。

### 网络与低频访问

- 正常 User-Agent（`GameDesignDaily/1.0`），`Accept-Language: zh-CN`。
- 每次请求超时 15 秒；失败后重试 2 次（共 3 次尝试），退避 1 秒、2 秒。
- 每次运行每个来源只做一次逻辑抓取：不翻页、不抓正文、不遍历分类。重试和 GameLook 的 HTTPS→HTTP 回退属于同一次逻辑抓取。

## 推荐规则：资深策划编辑视角

目标读者是正在准备入行游戏策划的学习者。筛选标准不是“标题里有没有几个热词”，而是：**这篇文章能不能让一个新人学到游戏是怎么设计、怎么迭代、怎么踩坑、怎么复盘出来的。**

每天的目标是**每个来源 2 篇、共 4 篇**。每个来源先按学习价值“主选”；主选不足 2 篇时，从**同一来源**最近 30 天未推荐、未被标题硬排除的候选里按“产品/平台/用户/玩法/运营等可迁移视角 + 分析信号”补位。补位绝不跨来源借文章，也不会把招聘、融资、人事、销量榜单或争议新闻放进来；只有同源候选全部被硬排除或已在冷却期时，才展示实际篇数并提示“今日该来源新文章不足”。

所有逻辑仍在 `scripts/fetch_articles.py` 中，纯规则、可解释，不调用大模型；只使用标题和 120 字摘要，不抓正文。

### 1. 两类信号：设计主题 + 方法/经验

**设计主题词（`CORE_KEYWORDS`）**：标题命中 **+3 分/词**，摘要命中 **+1 分/词**（摘要为去掉 HTML、截断到 120 字以内的展示文本）。

- 岗位/角色：游戏策划、系统策划、数值策划、关卡策划、文案策划、剧情策划、主策划、策划、制作人、主创、游戏设计师
- 设计对象：游戏设计、游戏策划案、系统设计、数值设计、关卡设计、叙事设计、剧情设计、世界观、角色设定、经济系统、经济模型、战斗系统、战斗设计、玩法设计、核心玩法、玩法、机制设计、游戏机制、潜行机制、潜行、机制、关卡节奏、数值体系、数值体验、数值平衡、成长曲线、成长数值、平衡性、付费设计、商业模式、游戏体验、游戏体验设计、体验设计、玩家体验、情感体验、心流、正反馈、反馈循环、反馈、留存、商业化、设计文档、GDD、原型、迭代、独立游戏、配表、反拆、立项、叙事、AI 辅助设计

**方法/经验信号（`LEARNING_SIGNAL_KEYWORDS`）**：标题命中 **+2 分/词**，摘要命中 **+1 分/词**。

> 方法论、设计复盘、经验分享、避坑指南、问答实录、复盘、拆解、案例、实战、经验、教训、心得、底层思考、底层逻辑、入门、进阶、指南、原则、框架、逻辑、如何、为什么、怎么、怎样、从零开始、掌握、揭秘、分享、问答、访谈、对谈、开发者大会、GDC、CiGADC、设计思路、设计方法、设计逻辑、设计哲学、技巧、避坑、启示、实录、总结、梳理、解析、详解、解读、术语、定义、原理、讲解、建议、思路、感悟、开发经验、研发、设计过程、创作过程

匹配规则：

- 不区分大小写。
- **长词优先**：同一类信号里，命中“数值策划”就不会再重复计入“策划”；命中“游戏体验设计”就不再重复计入“游戏体验”“体验设计”。
- 主题词和方法词分别计分，所以“数值策划 + 底层思考”会比只有“数值策划”更有学习价值。

### 2. 学习价值门槛（先过滤，再排序）

通过标题硬排除后，还必须满足以下任一条件才进入候选：

1. **标题直接命中强主题词**（`STRONG_TITLE_CRAFT_KEYWORDS`）：如游戏策划、游戏策划案、系统设计、系统策划、数值策划、数值设计、关卡设计、叙事设计、剧情设计、世界观、经济系统、战斗设计、战斗系统、玩法设计、核心玩法、机制设计、关卡节奏、数值体系、数值体验、平衡性、付费设计、游戏体验设计、体验设计、玩家体验、心流、设计文档、GDD、配表、反拆、立项等。
2. **标题有主题或方法信号 + 全文摘要同时有主题词和方法词 + 主题/方法合计 ≥ 5 分 + 主题分 ≥ 3 分**（或摘要里出现强主题词）。

这条门槛的实际效果：

- 标题“数值策划挂在嘴边的 15 个词，到底在说什么？”：强主题词直接通过；
- 标题“把生化模式做成 3A 潜行？……主创揭秘……”+ 摘要提到潜行：标题有“主创/潜行/揭秘”，通过；
- 标题“《蔚蓝档案》制作人回应争议”：只有“制作人”，没有方法/经验信号，被拦截（且标题本身也被硬排除）；
- 标题“腾讯、莉莉丝入股前《梦幻西游》主策划创业公司”：标题被硬排除，不能因为“主策划”三个字混进来；
- 标题“某 AI 大模型如何玩转游戏开发”：只有“如何”，没有设计主题，被拦截；
- 只在摘要里偶然出现“机制”“迭代”的行业新闻：被拦截。

### 2.1 同源补位：保证每个来源 2 篇

主选只取通过上述门槛的文章。GameLook 这类行业资讯站经常只有 1 篇能过主选，因此脚本为每个来源准备了**独立的同源补位池**：

- **只从同一来源的候选里补**，绝不跨来源借文章，也不重复已推荐文章；
- 主选不足 2 篇时，把该来源最近 30 天内、未推荐、**未被标题硬排除**、但未过主选门槛的条目放入补位池；
- 补位池按另一套更宽的可迁移视角打分，再按 `补位分降序 → 发布时间降序 → 标题` 取用，直到凑满 2 篇：
  - 学习视角词（`RESERVE_TOPIC_KEYWORDS`）：标题 +3、摘要 +1。如 玩法、核心玩法、设计、策划、产品、平台、用户、玩家、IP衍生、IP改编、长线运营、运营、商业化、付费、留存、品类、独立游戏、小游戏、主机、Steam、Roblox、定制、改编、移植、重制、续作、内容、叙事、剧情、世界观、角色、关卡、数值、系统；
  - 分析信号词（`RESERVE_ANALYSIS_KEYWORDS`）：标题 +2、摘要 +1。如 如何、为什么、怎么、怎样、背后、逻辑、趋势、机会、分析、观察、拆解、案例、复盘、经验、分享、揭秘、访谈、启示、思考、方法、策略、影响、变化、演进、重塑、生产力、流程、生态、格局、未来、挑战、破局；
  - 同样计算新鲜度加分，并扣除负面词与资讯化表述分。
- 补位文章的 `reason` 会明确标注 **“编辑补位（同源次选）”**，不会伪装成主选；`tags` 取学习视角词，没有视角词时退回分析信号词或来源分类。
- 补位**不放宽**标题硬排除（招聘、广告、资本财务、舆论纠纷、榜单销量流量等）和 30 天冷却。只有连补位池都没有可用文章时，才展示实际篇数并提示“今日该来源新文章不足”。

以 2026-12-18 的 GameLook 为例：主选只有《穿越火线：潜伏》主创问答 1 篇；补位池中《英雄联盟》《云顶之弈》定制版进驻 Roblox 的产品/平台适配分析得分最高（学习视角：Roblox、定制、玩法、IP衍生；分析信号：机会、趋势），于是作为第 2 篇补位。AI 工具、美术生产、融资、人事、TGA、榜单等没有进入补位前列或被硬排除。

### 3. 新鲜度

按北京时间自然日计算发布天数（未来时间按 0 天处理）：

| 发布距今天数 | 加分 | 理由文案 |
| --- | --- | --- |
| 0–3 天 | +5 | 近 3 天发布 |
| 4–7 天 | +3 | 近 7 天发布 |
| 8–29 天 | +1 | 近 30 天发布 |
| ≥ 30 天 | 不进入候选 | — |

发布时间缺失或无法解析的条目不进入 30 天候选池，日志会记录原因。

### 4. 扣分与标题硬排除

**负面关键词（`NEGATIVE_KEYWORDS`）**：招聘、校招、开奖、礼包、下载、充值、广告、活动报名。每个不同的词出现在标题或摘要中扣 **2 分**。

**资讯化表述（`NEWS_NOISE_KEYWORDS`）**：入股、融资、财报、营收、收购、破产、裁员、停运、争议、回应、诉讼、侵权、畅销榜、收入榜、销量、爆卖、同时在线、大奖、TGA、预告、首曝、定档、联动、皮肤、分析师、大盘、同比、市场份额等。每个不同的词出现在标题或摘要中扣 **1 分**，并写入理由的“资讯化表述”。不直接一票否决，是因为一篇很好的研发访谈也可能提到“TGA”“预告”或“上线数据”，扣分后仍有学习价值就可以留下。

**标题硬排除（`HARD_EXCLUDE_TITLE_PATTERNS`，只匹配标题）**：

- 招聘/广告/活动：招聘、校招、诚聘、内推、招人、招募、开奖、礼包、兑换码、活动报名、广告合作、商务合作、扫码下载、首充等；
- 资本/财务/公司治理：入股、融资、领投、跟投、估值、财报、营收、净利、亏损、股价、市值、收购、并购、重组、退市、董事会、任免、组织架构、裁员、破产、停运、关服、工商变更、股东、减持、套现、募资、招股、税收抵免、补贴、版号等；
- 纠纷/舆论：回应……争议/质疑、卷入/陷入/引发……争议/风波、骂战、互撕、诉讼、侵权、抄袭、官司；
- 纯榜单/销量/流量/行业宏观：畅销榜、收入榜、下载榜、出海收入、销量榜、爆卖、销量/售出……万套/万份/亿、同时在线、狂揽/横扫……奖、颁奖礼、获奖名单、高管……预算/收入/营销、分析师、同比暴增/增长/下滑、市场份额等。

只看标题做硬排除，可以避免摘要里正常出现“上线”“销量”“商业化”等词的研发复盘被误杀。

### 5. 排序、去重与补位

- 主选分公式：`主题分 + 方法分 + 新鲜度分 - 负面词扣分 - 资讯化扣分`。
- 补位分公式：`学习视角分 + 分析信号分 + 新鲜度分 - 负面词扣分 - 资讯化扣分`。
- 每个来源内部按 **层级（主选优先于补位）→ 同层分数降序 → 发布时间降序 → 标题** 排序，**独立取前 2 篇**（`PICKS_PER_SOURCE = 2`），不跨来源混排。所以补位文章的分数即使高于主选，也只排在主选之后。
- 同标题或同 URL（规范化后）的候选会合并去重，包括同一来源内的重复和跨来源重复。保留优先级：
  1. 主选优先于补位
  2. 有明确原创标记的（GameRes 的 `article.is-original`）
  3. 链接域名属于该来源自身域名的
  4. GameLook 优先（来源顺序）
  5. 分数更高、发布更新的
- 候选池是“本次列表/RSS 中、最近 30 天内、未在冷却期、未被标题硬排除”的文章；先取主选，再取同源补位。补位池仍空时只展示实际数量，并在页面显示“今日该来源新文章不足”。**不会用已推荐文章硬凑，也不会编造文章。**
- 每个来源在 JSON 中最多 2 篇，跨来源也不会出现重复 URL。

### 6. 推荐理由

理由由规则拼出，直接写清楚为什么选它，例如：

```text
学习主题：数值策划、数值设计、数值体验、成长数值；方法/经验：底层思考、原则、逻辑、分享；近 3 天发布
```

```text
学习主题：潜行、主创；方法/经验：揭秘；近 7 天发布；资讯化表述：TGA、预告（-2 分）
```

```text
学习主题：游戏策划、留存、商业化、玩家体验；近 30 天发布；含负面词：下载、充值、广告（-6 分）
```

补位文章会写成：

```text
编辑补位（同源次选）；学习视角：Roblox、定制、玩法、IP衍生；分析信号：机会、趋势；近 7 天发布
```

`tags` 字段主选取命中的设计主题词，补位取学习视角词（去重后最多 6 个）；`reason` 写主选/补位身份、主题或视角、方法/分析信号、新鲜度以及实际扣分项。不写空泛评价，不调用大模型。

### 7. 30 天不重复、同日重跑与 `--force-today`

- `data/seen.json` 记录每个已推荐文章 id 和最近推荐日期。冷却期 30 天：`0 ≤ 今天 - 最近推荐日 < 30` 时排除；恰好满 30 天后重新可推荐。
- 文章 id 为 `来源key-规范化URL的SHA-1前16位`，例如 `gameres-1f9035279657b88c`。URL 去掉追踪参数、fragment 和默认端口，`/wl?m=...` 保留 `m`。
- 同一天重复手动触发时，如果 `today.json` 和 `history.json` 已有当天的完整记录，脚本仍会验证两个来源可访问，但会**保持当天已生成的结果不变**，避免定时任务与手动触发互相覆盖。
- 需要按最新规则重算今天这一期时，显式运行 `python scripts/fetch_articles.py --force-today`。它会忽略当天冻结，让今天早些时候已推荐的文章重新参与排序；同时这些旧文章继续保留在 `seen.json` 的当天冷却记录里，即使被替换掉，也不会在 30 天内立刻回炉。

## 数据文件

### `data/today.json`

```json
{
  "date": "YYYY-MM-DD",
  "generated_at": "ISO 时间（+08:00）",
  "sources": [
    {
      "key": "gamelook",
      "name": "GameLook",
      "category_url": "https://www.gamelook.com.cn/",
      "picks": []
    },
    {
      "key": "gameres",
      "name": "GameRes 游资网",
      "category_url": "https://www.gameres.com/list/25",
      "picks": []
    }
  ]
}
```

每篇 pick 的字段固定为：`id`、`title`、`url`、`source`、`published_at`、`summary`、`tags`、`score`、`reason`。`detail` 等内部字段不会写入 JSON。

### `data/history.json`

```json
{
  "items": [
    { "date": "YYYY-MM-DD", "sources": [] }
  ]
}
```

保留最近 30 个自然日（含今天），按日期倒序；同一天重跑会替换当天条目。页面只展示今日之前最近 14 天的历史。

### `data/seen.json`

```json
{
  "ids": {
    "文章id": "最近推荐日期 YYYY-MM-DD"
  }
}
```

超过 30 天冷却期的记录会在下一次成功运行时清理。

### 写入与失败语义

- 先抓取两个来源，只有两个来源都成功才进入筛选和写入。
- 每个 JSON 先写入同目录临时文件并 `fsync`，再通过 `os.replace` 原子替换；三个临时文件全部写好后才开始替换。目录中不会残留临时文件。
- **任一来源请求失败、返回空、选择器解析不到内容或抛异常：脚本退出码 1，不修改 `today.json`、`history.json`、`seen.json` 中的任何一个。** 上一次成功的今日推荐和最后更新时间保留，页面仍可正常显示。
- 页面读取失败时显示错误面板和“重新加载”，不会白屏；`history.json` 单独失败时，今日推荐仍正常显示，历史区单独提示并可重试。

## 本地运行

要求 Python 3.10+（GitHub Actions 使用 3.12；本项目在 Python 3.14 上验证）。依赖只有 `requests` 和 `lxml`。

```powershell
# 1. 安装依赖
python -m pip install -r scripts/requirements.txt

# 2. 抓取并生成 data/*.json
python scripts/fetch_articles.py

# 3. 启动本地静态服务器
python -m http.server 8000
```

浏览器打开 `http://localhost:8000/`。

> 不要直接双击 `index.html` 用 `file://` 打开：浏览器会拦截 `fetch('data/today.json')`，页面会停在加载失败提示。必须通过本地静态服务器或 GitHub Pages 的 HTTP(S) 访问。

可选：运行离线测试（不访问网络）。

```powershell
python -m unittest discover -s tests -v
```

### 本地修改后的重新生成

当前 `data/today.json` 已是当天的完整记录，同一天再运行 `python scripts/fetch_articles.py` 会保持既有结果不变。修改了编辑规则、想把今天这一期按新规则重选一次时，运行：

```powershell
python scripts/fetch_articles.py --force-today
```

当天早些时候推荐过的文章会继续留在 `seen.json` 中保留 30 天冷却，不会因为被替换就立刻回炉。GitHub 上的定时工作流不带这个参数，每天 07:00 只生成一次新一期。

## 手动触发 GitHub Actions

1. 把项目推送到 GitHub 仓库的默认分支（通常是 `main`）。
2. 按下一节启用 Pages。
3. 打开仓库的 **Actions** 页，选择 **Update daily picks and deploy Pages**，点击 **Run workflow**，选择默认分支后运行。
4. 运行结束后查看日志：会打印 GameLook 使用的 feed、GameRes 解析条数、各来源排除原因计数、推荐结果与最终文件天数。若 `data/` 有变化，会由 `github-actions[bot]` 生成提交 `chore: update daily picks`；没有变化则不提交，但仍会部署静态站点。

也可以用 GitHub CLI：

```bash
gh workflow run daily.yml
gh run list --workflow daily.yml
```

同一天重复手动运行会保持当天已生成的推荐不变（见上文“同日重跑”）。

## 启用与部署 GitHub Pages

1. 在 GitHub 新建仓库并推送本项目（包含 `data/` 初始数据）。默认分支设为 `main`。
2. 进入仓库 **Settings → Pages**，在 **Build and deployment** 下把 **Source** 选为 **GitHub Actions**。
3. 进入 **Settings → Actions → General → Workflow permissions**，确认允许工作流写仓库（选择 **Read and write permissions**）。工作流文件本身已声明：

   ```yaml
   permissions:
     contents: write
     pages: write
     id-token: write
   ```

4. 回到 **Actions**，手动运行一次 `Update daily picks and deploy Pages`。
5. 工作流成功后，Pages 地址形如 `https://<用户名>.github.io/<仓库名>/`。之后每天 UTC 23:00（北京时间 07:00）会自动运行。

工作流步骤依次为：

1. `actions/checkout@v7` 检出仓库
2. `actions/setup-python@v7` 安装 Python 3.12 并缓存 pip
3. 安装 `scripts/requirements.txt`
4. 运行 `scripts/fetch_articles.py`
5. 检查 `data/today.json`、`data/history.json`、`data/seen.json` 是否有变化
6. 仅有变化时暂存这三个文件并提交（`chore: update daily picks`）、推送
7. 将 `index.html`、`styles.css`、`app.js` 和三个 JSON 复制到 `_site/`
8. 用官方 `actions/configure-pages@v6`、`actions/upload-pages-artifact@v5`、`actions/deploy-pages@v5` 部署 Pages

说明：

- cron 表达式是 `0 23 * * *`（UTC），对应北京时间 07:00。GitHub 的定时任务可能有延迟，这是平台正常现象；脚本不检查触发时刻，页面按 `today.json` 里的日期展示，不会因为延迟而报错。
- 工作流没有配置 `push` 触发，避免机器人提交数据后再次触发自身造成循环。修改页面代码后，手动运行一次工作流即可部署新页面。
- 如果脚本因任一来源失败而退出 1，后续提交/部署步骤不会执行，仓库里上一次成功的 `today.json` 和已部署页面保持不变；页面顶部仍显示上一次成功更新的时间。修复后重新手动触发即可。
- Pages 产物只有静态文件，不依赖服务端，放在仓库子路径下也能正常读取相对路径的 `data/*.json`。

## 如何修改关键词和每天推荐数量

打开 `scripts/fetch_articles.py`，修改文件顶部的常量后提交：

| 要改什么 | 常量 / 位置 | 说明 |
| --- | --- | --- |
| 设计主题词 | `CORE_KEYWORDS` | 标题命中 +3、摘要命中 +1；长词命中时不再重复计入其包含的短词 |
| 直接通过的强主题词 | `STRONG_TITLE_CRAFT_KEYWORDS` | 标题命中任一强主题词即可通过学习价值门槛 |
| 方法/经验信号词 | `LEARNING_SIGNAL_KEYWORDS` | 标题命中 +2、摘要命中 +1，如“复盘、拆解、如何、底层思考、访谈、开发经验”等 |
| 负面关键词 | `NEGATIVE_KEYWORDS` | 每个不同的词扣分；同时影响理由里的“含负面词”文案 |
| 负面词扣分 | `NEGATIVE_PENALTY_PER_KEYWORD` | 默认 2 |
| 资讯化表述词 | `NEWS_NOISE_KEYWORDS` | 每个不同的词扣 1 分并写入理由；不直接一票否决 |
| 资讯词扣分 | `NOISE_PENALTY_PER_KEYWORD` | 默认 1 |
| 标题硬排除模式 | `HARD_EXCLUDE_TITLE_PATTERNS` | 正则表达式列表，仅匹配标题；覆盖招聘/广告、资本财务、舆论纠纷、纯榜单销量流量等 |
| 学习价值门槛 | `evaluate_item()` 中的 `passes_learning_gate` | 强主题词直通，或“标题信号 + 主题/方法词 + 分数条件”组合通过 |
| 补位学习视角词 | `RESERVE_TOPIC_KEYWORDS` | 主选不足时启用；标题 +3、摘要 +1，如玩法、产品、平台、用户、玩家、IP衍生、运营、定制等 |
| 补位分析信号词 | `RESERVE_ANALYSIS_KEYWORDS` | 主选不足时启用；标题 +2、摘要 +1，如如何、趋势、机会、分析、拆解、复盘等 |
| 补位门槛与排序 | `evaluate_reserve_item()`、`run()` 中 `primary_ranked + reserve_ranked` | 补位仍须未命中标题硬排除、未在 30 天冷却内；主选永远优先于补位，同层按分数/时间排序 |
| 每个来源推荐数量 | `PICKS_PER_SOURCE` | 默认 2。建议保持 2；若调大，需同步修改 `app.js` 顶部 `EXPECTED_PICKS_PER_SOURCE`，并把 `index.html` 里的“最多 2 篇”文案一起改掉，否则页面只显示前 2 篇且“不足”判断会不一致 |
| 冷却/历史窗口 | `SEEN_COOLDOWN_DAYS`、`RECENT_WINDOW_DAYS`、`HISTORY_DAYS` | 默认都是 30 天；页面历史固定最多展示 14 天（`app.js` 的 `HISTORY_LIMIT`） |
| 摘要长度 | `SUMMARY_LIMIT` | 默认 120（含省略号） |

如果新增关键词包含另一个关键词（如“玩法设计”和“玩法”），长词优先规则会自动避免重复计分。

## GameRes 页面结构变化时改哪里

改 `scripts/fetch_articles.py` 里的 **`parse_gameres_list()`** 及其上方选择器常量：

- `GAMERES_ARTICLE_XPATH`：主列表项 `article.feed-item`
- `GAMERES_TITLE_LINK_XPATH`：标题链接 `a.feed-item-title-a`
- `GAMERES_TITLE_TEXT_XPATH`：标题文字 `span.feed-item-title-text`
- `GAMERES_SUMMARY_XPATH`：摘要 `p.feed-item-summary`
- `GAMERES_TIME_XPATH`：时间 `time.feed-item-time`
- `GAMERES_TAG_XPATH`：分类 `div.article-tag span.typespan`

如果日期格式变了，改 `parse_gameres_datetime()`。如果 GameLook 的 RSS 字段/结构变了，改 `parse_gamelook_rss()`（端点列表在 `GAMELOOK_FEEDS`）。

建议改选择器前先把真实列表页保存到本地，对照 DOM 或用浏览器开发者工具确认；改完运行 `python -m unittest discover -s tests -v`，再用 `python scripts/fetch_articles.py` 实测。解析不到时脚本会输出“未找到 article.feed-item / 缺少标题或链接”的错误并退出 1，不会把旧数据写坏或生成假条目。

## 合规说明

- 只访问 GameLook 的官方 RSS feed 和 GameRes 游资网公开的策划栏目列表页。
- 只读取列表 / RSS 中的标题、链接、发布时间、摘要、分类；**不请求文章正文全文**，不绕过登录、付费墙或访问限制。
- 每次运行每个来源只做一次逻辑抓取，带明确 User-Agent、15 秒超时、最多 2 次重试与退避，低频访问。
- 不调用付费 API，不调用大模型生成或改写推荐理由。
- 页面只展示标题、摘要和原文链接，点击后新窗口打开来源网站原文；原文版权归原作者与来源网站所有。
- 若来源方明确要求停止抓取，请修改 `GAMELOOK_FEEDS` / `GAMERES_LIST_URL` 的抓取策略或移除对应来源；页面和 JSON 结构可以继续使用。
