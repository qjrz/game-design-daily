# 每日游戏策划阅读

一个面向“准备入行游戏策划、每天想学一点策划方法”的静态阅读看板。

每天北京时间 07:00，GitHub Actions 运行 Python 脚本，从 **GameLook** 和 **GameRes 游资网策划栏目** 各挑最多 2 篇与游戏策划相关的文章，写入 JSON，再由原生 HTML/CSS/JS 页面展示。不调用付费 API，不调用大模型，推荐理由完全由规则生成，页面不直接抓取来源网站。

当前仓库里的 `data/` 是 2026-12-18 实际抓取到的数据，不是占位内容：

- GameLook：1 篇（严格关键词过滤后，当日只有 1 篇合格候选，页面会显示“今日该来源新文章不足”）
- GameRes 游资网：2 篇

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

## 推荐规则

所有逻辑都在 `scripts/fetch_articles.py` 中，主要参数集中在文件顶部。

### 1. 关键词过滤与评分

核心关键词（`CORE_KEYWORDS`）：

> 游戏策划、策划、系统设计、数值策划、关卡设计、叙事设计、世界观、经济系统、战斗设计、玩法设计、制作人、设计文档、GDD、平衡性、留存、商业化、玩家体验、原型、迭代、机制、反馈、独立游戏、AI 辅助设计

- 命中标题：每个关键词 **+3 分**
- 命中摘要：每个关键词 **+1 分**（摘要指最终展示的、去掉 HTML 并截断到 120 字以内的文本）
- 英文关键词不区分大小写。
- 长词优先：例如命中“数值策划”时不会再把其中的“策划”重复计分；这是为了让理由与标签更准确（如“命中关键词：数值策划、平衡性”）。
- 相关度门槛：关键词分至少 3 分才进入候选（标题命中至少 1 个核心词，或摘要命中至少 3 个不同核心词）。这样可以挡住只在摘要里偶然出现一次“机制”“迭代”等泛词的无关新闻。

### 2. 新鲜度

按北京时间自然日计算发布天数（未来时间按 0 天处理）：

| 发布距今天数 | 加分 | 理由文案 |
| --- | --- | --- |
| 0–3 天 | +5 | 近 3 天发布 |
| 4–7 天 | +3 | 近 7 天发布 |
| 8–29 天 | +1 | 近 30 天发布 |
| ≥ 30 天 | 不进入候选 | — |

发布时间缺失或无法解析的条目不进入 30 天候选池，日志会记录原因。

### 3. 负面关键词与直接排除

负面关键词（`NEGATIVE_KEYWORDS`）：招聘、校招、开奖、礼包、下载、充值、广告、活动报名。

- 每个不同的负面词出现在标题或摘要中，扣 **2 分**（`NEGATIVE_PENALTY_PER_KEYWORD`），并在理由后追加“含负面词：……（-N 分）”。
- 标题命中明显招聘/广告模式时直接排除（`HARD_EXCLUDE_TITLE_PATTERNS`）：如 `招聘`、`校招`、`诚聘`、`内推`、`招人`、`招募令`、`开奖`、`礼包`、`兑换码`、`激活码`、`活动报名`、`报名通道`、`广告合作`、`商务合作`、`扫码下载`、`首充` 等。
- “下载量”“广告收入”“充值设计”这类正常讨论不会被直接排除，只按负面词扣分。

### 4. 排序、去重与补位

- 分数公式：`关键词分 + 新鲜度分 - 负面词扣分`。
- 每个来源内部按 `分数降序 → 发布时间降序 → 标题` 排序，**独立取前 2 篇**（`PICKS_PER_SOURCE = 2`），不跨来源混排。
- 同标题或同 URL（规范化后）的候选会合并去重，包括同一来源内的重复和跨来源重复。保留优先级：
  1. 有明确原创标记的（GameRes 的 `article.is-original`）
  2. 链接域名属于该来源自身域名的
  3. GameLook 优先（来源顺序）
  4. 分数更高、发布更新的
- 候选池是“本次列表/RSS 中、最近 30 天内、未在冷却期、通过过滤”的文章。今天不够 2 篇时，用同一候选池里较早日期的未推荐文章补位；仍不足就只展示实际数量，并在页面显示“今日该来源新文章不足”。**不会用已推荐文章硬凑，也不会编造文章。**
- 每个来源在 JSON 中最多 2 篇，跨来源也不会出现重复 URL。

### 5. 推荐理由

理由由规则拼出，例如：

```text
命中关键词：数值策划、平衡性；近 3 天发布
```

有负面词时：

```text
命中关键词：游戏策划、留存、商业化、玩家体验；近 30 天发布；含负面词：下载、充值、广告（-6 分）
```

理由只引用真实命中的关键词、实际新鲜度档位和实际负面词，不写空泛评价，不调用大模型。

### 6. 30 天不重复与同日重跑

- `data/seen.json` 记录每个已推荐文章 id 和最近推荐日期。冷却期 30 天：`0 ≤ 今天 - 最近推荐日 < 30` 时排除；恰好满 30 天后重新可推荐。
- 文章 id 为 `来源key-规范化URL的SHA-1前16位`，例如 `gameres-75785a280a0e53e1`。URL 去掉追踪参数、fragment 和默认端口，`/wl?m=...` 保留 `m`。
- 同一天重复手动触发时，如果 `today.json` 和 `history.json` 已有当天的完整记录，脚本仍会验证两个来源可访问，但会**保持当天已生成的结果不变**，避免把当天推荐替换掉或额外消耗候选。跨天后正常生成新一期。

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

当前 `data/today.json` 已是当天的完整记录，同一天再运行脚本会保持既有结果不变。如果你想在本地重新生成当天数据，可以先把 `data/` 下三个 JSON 移走或删除，再运行 `python scripts/fetch_articles.py`。这只影响本地，GitHub 上的自动任务不需要这样做。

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
| 核心关键词 | `CORE_KEYWORDS` | 标题命中 +3、摘要命中 +1；长词命中时不再重复计入其包含的短词 |
| 负面关键词 | `NEGATIVE_KEYWORDS` | 每个不同的词扣分；同时影响理由里的“含负面词”文案 |
| 负面词扣分 | `NEGATIVE_PENALTY_PER_KEYWORD` | 默认 2 |
| 直接排除的招聘/广告模式 | `HARD_EXCLUDE_TITLE_PATTERNS` | 正则表达式列表，仅匹配标题 |
| 候选最低关键词分 | `MIN_KEYWORD_POINTS` | 默认 3 |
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
