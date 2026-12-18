"""scripts/fetch_articles.py 的离线回归测试。

运行：python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import fetch_articles as fa  # noqa: E402

TODAY = date(2026, 12, 18)
NOW = datetime(2026, 12, 18, 7, 5, tzinfo=fa.BEIJING_TZ)


def make_raw(
    source_key: str,
    title: str,
    summary: str = "",
    published: datetime | None = None,
    url: str | None = None,
    *,
    is_original: bool = False,
) -> dict:
    if published is None:
        published = datetime(2026, 12, 17, 10, 0, tzinfo=fa.BEIJING_TZ)
    if url is None:
        digest = abs(hash(title)) % 10_000_000
        if source_key == "gamelook":
            url = f"http://www.gamelook.com.cn/2026/12/{digest}/"
        else:
            url = f"https://www.gameres.com/{digest}.html"
    return {
        "source_key": source_key,
        "title": title,
        "url": url,
        "published_dt": published,
        "summary": summary,
        "categories": [],
        "is_original": is_original,
    }


def evaluate(raw: dict, seen: set[str] | None = None):
    return fa.evaluate_item(
        raw, fa.SOURCE_BY_KEY[raw["source_key"]], TODAY, seen or set()
    )


RSS_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <title>游戏大观 | GameLook.com.cn</title>
  <item>
    <title>数值策划如何做平衡性：系统设计复盘</title>
    <link>http://www.gamelook.com.cn/2026/12/600001/?utm_source=rss&amp;utm_medium=feed#comments</link>
    <pubDate>Thu, 17 Dec 2026 02:32:25 +0000</pubDate>
    <category><![CDATA[深度话题]]></category>
    <category><![CDATA[数值策划]]></category>
    <category><![CDATA[深度话题]]></category>
    <description><![CDATA[<p>【GameLook专稿，禁止转载！】 GameLook报道/从系统设计、关卡设计到玩家体验，拆解可复用的方法。</p><p>第二段 &amp; 更多。</p>]]></description>
    <content:encoded><![CDATA[<p>正文全文不应被读取</p>]]></content:encoded>
  </item>
  <item>
    <title>发布时间解析失败的条目：游戏策划</title>
    <link>http://www.gamelook.com.cn/2026/12/600002/</link>
    <pubDate>not-a-date</pubDate>
    <description><![CDATA[摘要]]></description>
  </item>
</channel>
</rss>
"""


GAMERES_LIST_SAMPLE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>策划 - GameRes游资网</title></head>
<body>
  <article class="hot-item"><h3 class="caption"><a href="/999.html">热点推荐不应被解析</a></h3></article>
  <article class="feed-item">
    <div class="feed-item-panel">
      <div class="feed-item-thumb"><a href="/901203906.html?utm_source=feed#top" class="feed-item-thumb__link"><img src="x.jpg" alt=""></a></div>
      <div class="feed-item-right">
        <h3 class="feed-item-title"><a href="/901203906.html?utm_source=feed#top" class="feed-item-title-a"><span class="feed-item-title-text">《龙胤立志传》制作人分享10年3款作品开发经验</span></a></h3>
        <p class="feed-item-summary">TPP STUDIO制作人分享独立游戏开发的方法论 &amp; 经验。</p>
        <div class="mark-info"><div class="feed-item-meta">
          <time class="feed-item-time">12-16</time>
          <div class="article-tag"><a href="/list/38"><span class="typespan">职场</span></a></div>
        </div></div>
      </div>
    </div>
  </article>
  <article class="feed-item is-original">
    <h3 class="feed-item-title"><a href="/wl?m=abc123&amp;utm_medium=social&amp;spm=1" class="feed-item-title-a"><span class="feed-item-title-text">从捉迷藏到伤害公式：数值策划怎么把“好玩”设计出来？</span></a></h3>
    <p class="feed-item-summary">数值策划负责平衡调整。</p>
    <time class="feed-item-time">12-14</time>
  </article>
</body></html>
"""


class GamelookParsingTests(unittest.TestCase):
    def test_rss_fields_summary_cleanup_and_tolerant_date(self):
        raw_items = fa.parse_gamelook_rss(RSS_SAMPLE.encode("utf-8"))
        self.assertEqual(len(raw_items), 2)

        first = raw_items[0]
        self.assertEqual(first["title"], "数值策划如何做平衡性：系统设计复盘")
        self.assertEqual(
            first["url"],
            "http://www.gamelook.com.cn/2026/12/600001/?utm_source=rss&utm_medium=feed#comments",
        )
        self.assertIn("从系统设计、关卡设计到玩家体验", first["summary"])
        self.assertNotIn("GameLook专稿", first["summary"])
        self.assertNotIn("<p>", first["summary"])
        self.assertNotIn("正文全文不应被读取", first["summary"])
        self.assertEqual(first["categories"], ["深度话题", "数值策划"])
        self.assertEqual(
            first["published_dt"],
            datetime(2026, 12, 17, 10, 32, 25, tzinfo=fa.BEIJING_TZ),
        )

        second = raw_items[1]
        self.assertIsNone(second["published_dt"])  # 不因日期解析失败而崩溃

        candidate, exclusion, _ = evaluate(first)
        self.assertIsNone(exclusion)
        self.assertEqual(
            candidate["url"], "http://www.gamelook.com.cn/2026/12/600001/"
        )
        self.assertEqual(
            candidate["tags"],
            ["数值策划", "系统设计", "平衡性", "关卡设计", "玩家体验"],
        )
        # 主题分：标题 3 词 = 9，摘要 3 词 = 3；方法分：标题 2 词 = 4，摘要 1 词 = 1；近 3 天 = 5
        self.assertEqual(candidate["_craft_points"], 12)
        self.assertEqual(candidate["_method_points"], 5)
        self.assertEqual(candidate["score"], 22)
        self.assertEqual(
            candidate["reason"],
            "学习主题：数值策划、系统设计、平衡性、关卡设计、玩家体验；方法/经验：设计复盘、如何、拆解；近 3 天发布",
        )

        undated, exclusion, _ = evaluate(second)
        self.assertIsNone(undated)
        self.assertEqual(exclusion, "missing_published_at")

    def test_gamelook_falls_back_from_https_to_http(self):
        requested: list[str] = []

        def fake_request(_session, url, **kwargs):
            requested.append(url)
            if url.startswith("https://"):
                raise fa.SourceError("HTTPS connection refused")
            return SimpleNamespace(
                content=RSS_SAMPLE.encode("utf-8"),
                url="http://www.gamelook.com.cn/feed/",
            )

        with mock.patch.object(fa, "request_with_retries", side_effect=fake_request):
            raw_items = fa.fetch_gamelook_feed(object())

        self.assertEqual(
            requested,
            [
                "https://www.gamelook.com.cn/feed",
                "http://www.gamelook.com.cn/feed",
            ],
        )
        self.assertEqual(len(raw_items), 2)


class GameresParsingTests(unittest.TestCase):
    def test_actual_dom_selectors_original_flag_and_url_cleanup(self):
        raw_items = fa.parse_gameres_list(
            GAMERES_LIST_SAMPLE.encode("utf-8"), TODAY
        )
        self.assertEqual(len(raw_items), 2)  # article.hot-item 被忽略

        first, second = raw_items
        self.assertEqual(first["title"], "《龙胤立志传》制作人分享10年3款作品开发经验")
        self.assertEqual(first["url"], "https://www.gameres.com/901203906.html")
        self.assertIn("TPP STUDIO制作人", first["summary"])
        self.assertEqual(first["categories"], ["职场"])
        self.assertFalse(first["is_original"])
        self.assertEqual(
            first["published_dt"],
            datetime(2026, 12, 16, 0, 0, tzinfo=fa.BEIJING_TZ),
        )

        self.assertEqual(
            second["title"], "从捉迷藏到伤害公式：数值策划怎么把“好玩”设计出来？"
        )
        # /wl 的 m 是文章定位参数，必须保留；utm_medium、spm 被移除。
        self.assertEqual(second["url"], "https://www.gameres.com/wl?m=abc123")
        self.assertTrue(second["is_original"])
        self.assertEqual(second["published_dt"].date(), date(2026, 12, 14))

    def test_year_inference_across_new_year(self):
        parsed = fa.parse_gameres_datetime("12-30", date(2027, 1, 2))
        self.assertEqual(parsed.date(), date(2026, 12, 30))
        self.assertEqual(parsed.tzinfo, fa.BEIJING_TZ)

        parsed = fa.parse_gameres_datetime("12-16", date(2026, 12, 18))
        self.assertEqual(parsed.date(), date(2026, 12, 16))
        self.assertIsNone(fa.parse_gameres_datetime("昨天上午", TODAY))
        self.assertIsNone(fa.parse_gameres_datetime("02-30", TODAY))

    def test_relative_and_named_times(self):
        now = datetime(2026, 12, 18, 9, 40, 17, tzinfo=fa.BEIJING_TZ)
        cases = {
            "刚刚": datetime(2026, 12, 18, 9, 40, 17, tzinfo=fa.BEIJING_TZ),
            "46分钟前": datetime(2026, 12, 18, 8, 54, 17, tzinfo=fa.BEIJING_TZ),
            "2小时前": datetime(2026, 12, 18, 7, 40, 17, tzinfo=fa.BEIJING_TZ),
            "3天前": datetime(2026, 12, 15, 9, 40, 17, tzinfo=fa.BEIJING_TZ),
            "1周前": datetime(2026, 12, 11, 9, 40, 17, tzinfo=fa.BEIJING_TZ),
            "今天": datetime(2026, 12, 18, 0, 0, tzinfo=fa.BEIJING_TZ),
            "今日 08:05": datetime(2026, 12, 18, 8, 5, tzinfo=fa.BEIJING_TZ),
            "昨天": datetime(2026, 12, 17, 0, 0, tzinfo=fa.BEIJING_TZ),
            "昨天 21:30": datetime(2026, 12, 17, 21, 30, tzinfo=fa.BEIJING_TZ),
            "前天": datetime(2026, 12, 16, 0, 0, tzinfo=fa.BEIJING_TZ),
            "12-16 10:30": datetime(2026, 12, 16, 10, 30, tzinfo=fa.BEIJING_TZ),
            "2026-12-16 10:30:45": datetime(
                2026, 12, 16, 10, 30, 45, tzinfo=fa.BEIJING_TZ
            ),
        }
        for text, expected in cases.items():
            self.assertEqual(fa.parse_gameres_datetime(text, now), expected, text)

        # 相对时间跨过午夜时，日期应回到前一天。
        just_after_midnight = datetime(2026, 12, 18, 0, 20, tzinfo=fa.BEIJING_TZ)
        self.assertEqual(
            fa.parse_gameres_datetime("46分钟前", just_after_midnight),
            datetime(2026, 12, 17, 23, 34, tzinfo=fa.BEIJING_TZ),
        )
        self.assertEqual(
            fa.parse_gameres_datetime("2小时前", just_after_midnight),
            datetime(2026, 12, 17, 22, 20, tzinfo=fa.BEIJING_TZ),
        )
        self.assertIsNone(fa.parse_gameres_datetime("今天 25:00", now))
        self.assertIsNone(fa.parse_gameres_datetime("昨天上午", now))

    def test_relative_time_item_is_parsed_and_ranked_as_fresh(self):
        now = datetime(2026, 12, 18, 9, 40, 17, tzinfo=fa.BEIJING_TZ)
        html = """<!doctype html><html><head><meta charset="utf-8"></head><body><article class="feed-item">
          <h3 class="feed-item-title"><a href="/901203938.html" class="feed-item-title-a">
            <span class="feed-item-title-text">游戏数值设计：资深数值策划的底层思考</span>
          </a></h3>
          <p class="feed-item-summary">分享资深数值策划的底层思考，涵盖数值体验核心逻辑与 MMO 成长数值架构。</p>
          <time class="feed-item-time">46分钟前</time>
        </article></body></html>""".encode("utf-8")
        raw_items = fa.parse_gameres_list(html, now)
        self.assertEqual(len(raw_items), 1)
        self.assertEqual(
            raw_items[0]["published_dt"],
            datetime(2026, 12, 18, 8, 54, 17, tzinfo=fa.BEIJING_TZ),
        )
        candidate, exclusion, _ = evaluate(raw_items[0])
        self.assertIsNone(exclusion)
        self.assertEqual(candidate["published_at"], "2026-12-18T08:54:17+08:00")
        self.assertEqual(
            candidate["tags"], ["数值策划", "数值设计", "数值体验", "成长数值"]
        )
        self.assertEqual(candidate["score"], 19)
        self.assertEqual(
            candidate["reason"],
            "学习主题：数值策划、数值设计、数值体验、成长数值；方法/经验：底层思考、逻辑、分享；近 3 天发布",
        )

    def test_selector_failure_raises_clear_error_instead_of_fake_data(self):
        html = b"<html><body><article class='hot-item'>x</article></body></html>"
        with self.assertRaises(fa.SourceError) as ctx:
            fa.parse_gameres_list(html, TODAY)
        self.assertIn("article.feed-item", str(ctx.exception))


class ScoringAndFilterTests(unittest.TestCase):
    def test_nested_keywords_are_not_double_counted(self):
        self.assertEqual(
            fa.find_keyword_hits("数值策划挂在嘴边", fa.CORE_KEYWORDS),
            ["数值策划"],
        )
        self.assertEqual(
            fa.find_keyword_hits("游戏策划与独立游戏", fa.CORE_KEYWORDS),
            ["游戏策划", "独立游戏"],
        )
        self.assertEqual(
            fa.find_keyword_hits("数值策划与策划案", fa.CORE_KEYWORDS),
            ["数值策划"],
        )

    def test_editorial_gate_blocks_generic_news_and_summary_only_keyword_salad(self):
        weak = make_raw(
            "gamelook",
            "行业观察：本周值得关注的几件事",
            "聊聊底层加密机制与资本周期迭代。",
        )
        candidate, exclusion, detail = evaluate(weak)
        self.assertIsNone(candidate)
        self.assertEqual(exclusion, "below_learning_value")
        self.assertEqual(detail["keyword_points"], 2)

        # 只是摘要罗列几个核心词、标题没有任何主题/方法信号，不再自动通过。
        summary_salad = make_raw(
            "gamelook",
            "行业观察：本周值得关注的几件事",
            "数值策划、关卡设计与平衡性一次讲清。",
        )
        candidate, exclusion, _ = evaluate(summary_salad)
        self.assertIsNone(candidate)
        self.assertEqual(exclusion, "below_learning_value")

        # 标题有“方法/解析”信号，摘要集中出现强设计主题时可以通过。
        positive = make_raw(
            "gamelook",
            "深度解析：爆款游戏的设计方法",
            "数值策划、关卡设计与平衡性一次讲清。",
        )
        candidate, exclusion, _ = evaluate(positive)
        self.assertIsNone(exclusion)
        self.assertEqual(
            candidate["tags"], ["数值策划", "关卡设计", "平衡性"]
        )
        self.assertEqual(candidate["score"], 12)
        self.assertEqual(
            candidate["reason"],
            "学习主题：数值策划、关卡设计、平衡性；方法/经验：设计方法、解析；近 3 天发布",
        )

        # 只有“AI 如何提升开发效率”的泛开发资讯，不应仅凭“游戏开发+如何”进入推荐。
        ai_tool_talk = make_raw(
            "gamelook",
            "某AI大模型如何玩转游戏开发，让生产力飞升？",
            "分享AI Coding Agent在研发流程中的提效实践。",
        )
        candidate, exclusion, _ = evaluate(ai_tool_talk)
        self.assertIsNone(candidate)
        self.assertEqual(exclusion, "below_learning_value")

    def test_editorial_gate_accepts_design_interview_with_news_noise_penalty(self):
        raw = make_raw(
            "gamelook",
            "把生化模式做成3A潜行？《穿越火线：潜伏》主创揭秘“异种Xeno”与CF起源故事",
            "今天上午，官方在TGA舞台上带来了全新预告，展示了游戏内的敌人与实机画面。",
            datetime(2026, 12, 14, 11, 25, tzinfo=fa.BEIJING_TZ),
        )
        candidate, exclusion, _ = evaluate(raw)
        self.assertIsNone(exclusion)
        self.assertEqual(candidate["tags"], ["潜行", "主创"])
        # 主题 2 词 = 6；方法“揭秘”= 2；近 7 天 +3；资讯词 TGA、预告 -2
        self.assertEqual(candidate["score"], 9)
        self.assertEqual(
            candidate["reason"],
            "学习主题：潜行、主创；方法/经验：揭秘；近 7 天发布；资讯化表述：TGA、预告（-2 分）",
        )

    def test_senior_editorial_hard_excludes_capital_controversy_and_sales_noise(self):
        cases = {
            "腾讯、莉莉丝相继入股前《梦幻西游》主策划戴彦祺创业公司": "入股",
            "《蔚蓝档案》制作人金用河回应Dynamis One争议：“深感失望和被背叛”": "争议",
            "《酒鬼女神的酒诡》一周Steam爆卖200万套！主题曲播放量3000万次": "爆卖",
            "某大厂主策划分享：如何靠一款手游同时在线破百万": "同时在线",
            "某工作室拿到新一轮融资，主策划分享立项方法论": "融资",
        }
        for title, expected_match in cases.items():
            raw = make_raw(
                "gamelook",
                title,
                "分享游戏设计方法论、系统设计与玩家体验的复盘。",
            )
            candidate, exclusion, detail = evaluate(raw)
            self.assertIsNone(candidate, title)
            self.assertEqual(exclusion, "hard_excluded", title)
            self.assertIn(expected_match, detail["match"], title)

    def test_reserve_fallback_prefers_product_platform_analysis_over_ai_tool_talk(self):
        lol_roblox = make_raw(
            "gamelook",
            "《英雄联盟》《云顶之弈》定制版进驻Roblox：拳头自降身价、还是大机会？",
            "《云顶之弈》作为IP衍生的内置玩法，积累了大量用户，成为新趋势。",
            datetime(2026, 12, 14, 11, 27, tzinfo=fa.BEIJING_TZ),
        )
        ai_talk = make_raw(
            "gamelook",
            "某AI大模型如何玩转游戏开发，让生产力飞升？",
            "分享AI Coding Agent在研发流程中的提效实践。",
            datetime(2026, 12, 18, 10, 0, tzinfo=fa.BEIJING_TZ),
        )
        product_case, ex1, _ = fa.evaluate_reserve_item(
            lol_roblox, fa.SOURCE_BY_KEY["gamelook"], TODAY, set()
        )
        tool_talk, ex2, _ = fa.evaluate_reserve_item(
            ai_talk, fa.SOURCE_BY_KEY["gamelook"], TODAY, set()
        )
        self.assertIsNone(ex1)
        self.assertIsNone(ex2)
        self.assertEqual(product_case["_tier"], "reserve")
        self.assertEqual(
            product_case["tags"], ["Roblox", "定制", "玩法", "用户", "IP衍生"]
        )
        self.assertTrue(product_case["reason"].startswith("编辑补位（同源次选）"))
        self.assertIn(
            "学习视角：Roblox、定制、玩法、用户、IP衍生", product_case["reason"]
        )
        self.assertIn("分析信号：机会、趋势", product_case["reason"])
        self.assertGreater(product_case["score"], tool_talk["score"])

        # 补位池仍然遵守标题硬排除：资本/招聘文章不能借补位混进来。
        finance = make_raw(
            "gamelook",
            "腾讯入股前《梦幻西游》主策划创业公司",
            "分享游戏设计方法论。",
        )
        blocked, exclusion, _ = fa.evaluate_reserve_item(
            finance, fa.SOURCE_BY_KEY["gamelook"], TODAY, set()
        )
        self.assertIsNone(blocked)
        self.assertEqual(exclusion, "hard_excluded")

    def test_hard_exclusion_of_obvious_ads_and_recruitment(self):
        for title in (
            "米哈游广州开启招聘，UE5 新项目招人",
            "校招专场：游戏策划岗位等你来",
            "留言开奖：抽十份游戏礼包",
            "活动报名通道开启",
            "扫码下载立得福利",
        ):
            raw = make_raw("gamelook", title, "游戏策划 数值策划")
            candidate, exclusion, detail = evaluate(raw)
            self.assertIsNone(candidate, title)
            self.assertEqual(exclusion, "hard_excluded", title)
            self.assertTrue(detail["match"])

        # 仅在摘要里出现负面词的文章不直接排除，只扣分。
        raw = make_raw(
            "gamelook",
            "游戏策划的系统设计方法",
            "讨论玩家体验、广告变现与下载转化。",
        )
        candidate, exclusion, _ = evaluate(raw)
        self.assertIsNone(exclusion)
        self.assertIn("含负面词", candidate["reason"])

    def test_scoring_freshness_negative_penalty_and_reason(self):
        raw = make_raw(
            "gamelook",
            "游戏策划的商业化与留存设计",
            "聊聊玩家体验，以及下载、广告与充值变现。",
            datetime(2026, 12, 8, 9, 0, tzinfo=fa.BEIJING_TZ),  # 10 天前
        )
        candidate, exclusion, _ = evaluate(raw)
        self.assertIsNone(exclusion)
        # 标题 3 词 = 9；摘要 1 个核心词 = 1；新鲜度 +1；3 个负面词 = -6
        self.assertEqual(candidate["score"], 5)
        self.assertEqual(
            candidate["reason"],
            "学习主题：游戏策划、留存、商业化、玩家体验；近 30 天发布；含负面词：下载、充值、广告（-6 分）",
        )
        self.assertEqual(
            candidate["tags"], ["游戏策划", "留存", "商业化", "玩家体验"]
        )

    def test_freshness_boundaries_and_window(self):
        expected = {0: (5, "近 3 天发布"), 3: (5, "近 3 天发布"), 4: (3, "近 7 天发布"),
                    7: (3, "近 7 天发布"), 8: (1, "近 30 天发布"), 29: (1, "近 30 天发布")}
        for age, (bonus, label) in expected.items():
            raw = make_raw(
                "gamelook",
                "游戏策划",
                "",
                datetime(2026, 12, 18, 9, 0, tzinfo=fa.BEIJING_TZ) - timedelta(days=age),
            )
            candidate, exclusion, _ = evaluate(raw)
            self.assertIsNone(exclusion, age)
            self.assertEqual(candidate["score"], 3 + bonus, age)
            self.assertTrue(candidate["reason"].endswith(label), age)

        too_old = make_raw(
            "gamelook",
            "游戏策划",
            "",
            datetime(2026, 11, 18, 9, 0, tzinfo=fa.BEIJING_TZ),  # 恰好 30 天
        )
        candidate, exclusion, _ = evaluate(too_old)
        self.assertIsNone(candidate)
        self.assertEqual(exclusion, "out_of_window")

        item_without_date = make_raw("gamelook", "游戏策划")
        item_without_date["published_dt"] = None
        candidate, exclusion, _ = evaluate(item_without_date)
        self.assertIsNone(candidate)
        self.assertEqual(exclusion, "missing_published_at")

    def test_summary_is_trimmed_to_120_chars(self):
        raw = make_raw(
            "gameres",
            "游戏策划的长摘要测试",
            "<p>" + ("策划方法" * 80) + "</p>",
            datetime(2026, 12, 18, 0, 0, tzinfo=fa.BEIJING_TZ),
        )
        candidate, exclusion, _ = evaluate(raw)
        self.assertIsNone(exclusion)
        self.assertLessEqual(len(candidate["summary"]), 120)
        self.assertTrue(candidate["summary"].endswith("…"))

    def test_url_normalization_and_stable_id(self):
        self.assertEqual(
            fa.normalize_url(
                "https://www.gameres.com/9012.html?utm_source=x&b=2&a=1#top"
            ),
            "https://www.gameres.com/9012.html?a=1&b=2",
        )
        self.assertEqual(
            fa.normalize_url("https://www.gameres.com/wl?m=abc&utm_source=x&spm=1"),
            "https://www.gameres.com/wl?m=abc",
        )
        self.assertEqual(
            fa.normalize_url("http://example.com/post?from=rss&utm_campaign=c"),
            "http://example.com/post",
        )
        first = fa.make_article_id(
            "gameres", "https://www.gameres.com/9012.html?a=1", "标题"
        )
        second = fa.make_article_id(
            "gameres", "https://www.gameres.com/9012.html?a=1&utm_source=x", "标题"
        )
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("gameres-"))


class CooldownAndDedupeTests(unittest.TestCase):
    def _candidate(self, title: str) -> dict:
        candidate, exclusion, _ = evaluate(
            make_raw(
                "gameres",
                title,
                "",
                datetime(2026, 12, 17, 0, 0, tzinfo=fa.BEIJING_TZ),
            )
        )
        self.assertIsNone(exclusion)
        return candidate

    def test_30_day_cooldown_boundary(self):
        candidate = self._candidate("数值策划入门")

        blocked, exclusion, _ = evaluate(
            make_raw(
                "gameres",
                "数值策划入门",
                "",
                datetime(2026, 12, 17, 0, 0, tzinfo=fa.BEIJING_TZ),
                candidate["url"],
            ),
            {candidate["id"]},
        )
        self.assertIsNone(blocked)
        self.assertEqual(exclusion, "seen_recently")

        pruned_29 = fa.prune_seen({candidate["id"]: "2026-11-19"}, TODAY)
        self.assertIn(candidate["id"], pruned_29)
        self.assertEqual((TODAY - date(2026, 11, 19)).days, 29)

        pruned_30 = fa.prune_seen({candidate["id"]: "2026-11-18"}, TODAY)
        self.assertEqual(pruned_30, {})
        self.assertEqual((TODAY - date(2026, 11, 18)).days, 30)

        pruned_invalid = fa.prune_seen({"x": "not-a-date"}, TODAY)
        self.assertEqual(pruned_invalid, {})

    def test_cross_source_dedupe_prefers_original_flag(self):
        title = "从捉迷藏到伤害公式：数值策划怎么把“好玩”设计出来？"
        gamelook, ex1, _ = evaluate(
            make_raw(
                "gamelook",
                title,
                "数值策划与平衡性。",
                datetime(2026, 12, 17, 10, 0, tzinfo=fa.BEIJING_TZ),
                "http://www.gamelook.com.cn/2026/12/700001/",
            )
        )
        gameres, ex2, _ = evaluate(
            make_raw(
                "gameres",
                title,
                "数值策划与平衡性。",
                datetime(2026, 12, 16, 0, 0, tzinfo=fa.BEIJING_TZ),
                "https://www.gameres.com/wl?m=originalhash",
                is_original=True,
            )
        )
        self.assertIsNone(ex1)
        self.assertIsNone(ex2)
        winners = fa.dedupe_candidates([gamelook, gameres])
        self.assertEqual(len(winners), 1)
        self.assertEqual(winners[0]["_source_key"], "gameres")
        self.assertTrue(winners[0]["_explicit_original"])

    def test_cross_source_same_url_prefers_url_owner(self):
        title = "游戏策划的系统设计方法"
        gamelook, ex1, _ = evaluate(
            make_raw(
                "gamelook",
                title,
                "",
                datetime(2026, 12, 17, 10, 0, tzinfo=fa.BEIJING_TZ),
                "http://www.gamelook.com.cn/2026/12/700002/?utm_source=rss",
            )
        )
        gameres_linking_out, ex2, _ = evaluate(
            make_raw(
                "gameres",
                title,
                "",
                datetime(2026, 12, 16, 0, 0, tzinfo=fa.BEIJING_TZ),
                "https://www.gamelook.com.cn/2026/12/700002",
                is_original=False,
            )
        )
        self.assertIsNone(ex1)
        self.assertIsNone(ex2)
        winners = fa.dedupe_candidates([gameres_linking_out, gamelook])
        self.assertEqual(len(winners), 1)
        self.assertEqual(winners[0]["_source_key"], "gamelook")
        self.assertTrue(winners[0]["_owns_url"])

    def test_same_source_duplicates_by_tracking_url_are_merged(self):
        first_gamelook, _, _ = evaluate(
            make_raw(
                "gamelook",
                "游戏策划的方法论",
                "",
                datetime(2026, 12, 17, 10, 0, tzinfo=fa.BEIJING_TZ),
                "http://www.gamelook.com.cn/2026/12/700003/?utm_source=a",
            )
        )
        second_gamelook, _, _ = evaluate(
            make_raw(
                "gamelook",
                "游戏策划的另一篇方法论",
                "",
                datetime(2026, 12, 17, 10, 0, tzinfo=fa.BEIJING_TZ),
                "http://www.gamelook.com.cn/2026/12/700003/?utm_source=b",
            )
        )
        winners = fa.dedupe_candidates([first_gamelook, second_gamelook])
        self.assertEqual(len(winners), 1)


class NetworkResilienceTests(unittest.TestCase):
    def test_retries_twice_with_exponential_backoff_and_15s_timeout(self):
        session = mock.Mock()
        ok_response = mock.Mock()
        ok_response.raise_for_status.return_value = None
        session.get.side_effect = [
            requests.Timeout("first"),
            requests.ConnectionError("second"),
            ok_response,
        ]
        with mock.patch.object(fa.time, "sleep") as sleep:
            response = fa.request_with_retries(
                session, "https://example.test/feed", "*/*"
            )
        self.assertIs(response, ok_response)
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1.0, 2.0])
        for call in session.get.call_args_list:
            self.assertEqual(call.kwargs["timeout"], 15)

    def test_raises_source_error_after_three_failed_attempts(self):
        session = mock.Mock()
        session.get.side_effect = requests.ConnectionError("down")
        with mock.patch.object(fa.time, "sleep") as sleep:
            with self.assertRaises(fa.SourceError):
                fa.request_with_retries(session, "https://example.test/feed", "*/*")
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [1.0, 2.0])


class PipelineTests(unittest.TestCase):
    def _fetchers(self, gamelook_items=None, gameres_items=None):
        gl = (
            gamelook_items
            if gamelook_items is not None
            else [
                make_raw(
                    "gamelook",
                    "游戏策划的系统设计方法",
                    "聊聊系统设计与玩家体验。",
                    url="http://www.gamelook.com.cn/2026/12/800001/",
                ),
                make_raw(
                    "gamelook",
                    "游戏策划校招专场",
                    "数值策划 关卡设计",
                    url="http://www.gamelook.com.cn/2026/12/800002/",
                ),
                make_raw(
                    "gamelook",
                    "本周值得关注的市场观察",
                    "只提到一次底层机制。",
                    url="http://www.gamelook.com.cn/2026/12/800003/",
                ),
            ]
        )
        gr = (
            gameres_items
            if gameres_items is not None
            else [
                make_raw(
                    "gameres",
                    "数值策划与平衡性入门",
                    "讲清数值策划的日常工作与平衡性。",
                    datetime(2026, 12, 16, 0, 0, tzinfo=fa.BEIJING_TZ),
                    "https://www.gameres.com/810001.html",
                    is_original=True,
                ),
                make_raw(
                    "gameres",
                    "关卡设计与玩家体验",
                    "",
                    datetime(2026, 12, 13, 0, 0, tzinfo=fa.BEIJING_TZ),
                    "https://www.gameres.com/810002.html",
                ),
                # 同一 URL 带不同追踪参数，应在候选阶段合并。
                make_raw(
                    "gameres",
                    "数值策划与平衡性入门（重复）",
                    "",
                    datetime(2026, 12, 16, 0, 0, tzinfo=fa.BEIJING_TZ),
                    "https://www.gameres.com/810001.html?utm_source=feed",
                ),
            ]
        )
        return {
            "gamelook": lambda: gl,
            "gameres": lambda: gr,
        }

    def _read(self, data_dir: Path, name: str) -> dict:
        return json.loads((data_dir / name).read_text(encoding="utf-8"))

    def test_success_writes_schema_cooldown_history_and_is_idempotent_same_day(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            code = fa.run(
                data_dir, now=NOW, fetchers=self._fetchers()
            )
            self.assertEqual(code, 0)

            today = self._read(data_dir, "today.json")
            history = self._read(data_dir, "history.json")
            seen = self._read(data_dir, "seen.json")

            self.assertEqual(set(today.keys()), {"date", "generated_at", "sources"})
            self.assertEqual(today["date"], "2026-12-18")
            self.assertEqual(today["generated_at"], "2026-12-18T07:05:00+08:00")
            self.assertEqual(
                [source["key"] for source in today["sources"]],
                ["gamelook", "gameres"],
            )
            gamelook, gameres = today["sources"]
            # 主选 1 篇 + 同源补位 1 篇，保证每个来源 2 篇。
            self.assertEqual(len(gamelook["picks"]), 2)
            self.assertEqual(len(gameres["picks"]), 2)
            self.assertEqual(
                [pick["title"] for pick in gamelook["picks"]],
                ["游戏策划的系统设计方法", "本周值得关注的市场观察"],
            )
            self.assertTrue(
                gamelook["picks"][0]["reason"].startswith("学习主题：")
            )
            self.assertTrue(
                gamelook["picks"][1]["reason"].startswith("编辑补位（同源次选）")
            )
            self.assertEqual(gamelook["picks"][1]["tags"], ["观察"])
            self.assertEqual(
                gameres["picks"][0]["title"], "数值策划与平衡性入门"
            )
            self.assertEqual(
                gameres["picks"][1]["title"], "关卡设计与玩家体验"
            )

            pick_keys = {
                "id",
                "title",
                "url",
                "source",
                "published_at",
                "summary",
                "tags",
                "score",
                "reason",
            }
            all_picks = [pick for source in today["sources"] for pick in source["picks"]]
            self.assertEqual(len(all_picks), 4)
            self.assertEqual(len({pick["id"] for pick in all_picks}), 4)
            self.assertEqual(len({pick["url"] for pick in all_picks}), 4)
            for pick in all_picks:
                self.assertEqual(set(pick.keys()), pick_keys)
                self.assertLessEqual(len(pick["summary"]), 120)
                self.assertTrue(
                    pick["reason"].startswith("学习主题：")
                    or pick["reason"].startswith("编辑补位（同源次选）")
                )
                self.assertTrue(pick["tags"])
                self.assertNotIn("_source_key", pick)
                self.assertNotIn("_tier", pick)

            self.assertEqual(len(history["items"]), 1)
            self.assertEqual(history["items"][0]["date"], "2026-12-18")
            self.assertEqual(history["items"][0]["sources"], today["sources"])
            self.assertEqual(set(seen.keys()), {"ids"})
            self.assertEqual(seen["ids"], {pick["id"]: "2026-12-18" for pick in all_picks})

            # 临时文件不应残留。
            leftovers = list(data_dir.glob(".*.tmp"))
            self.assertEqual(leftovers, [])

            before = {
                name: (data_dir / name).read_bytes()
                for name in ("today.json", "history.json", "seen.json")
            }
            code_again = fa.run(
                data_dir,
                now=datetime(2026, 12, 18, 9, 0, tzinfo=fa.BEIJING_TZ),
                fetchers=self._fetchers(),
            )
            self.assertEqual(code_again, 0)
            for name in ("today.json", "history.json", "seen.json"):
                self.assertEqual((data_dir / name).read_bytes(), before[name])

    def test_next_day_does_not_repeat_and_does_not_fabricate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            self.assertEqual(fa.run(data_dir, now=NOW, fetchers=self._fetchers()), 0)
            first_today = self._read(data_dir, "today.json")

            next_day = datetime(2026, 12, 19, 7, 0, tzinfo=fa.BEIJING_TZ)
            self.assertEqual(
                fa.run(data_dir, now=next_day, fetchers=self._fetchers()), 0
            )
            today = self._read(data_dir, "today.json")
            history = self._read(data_dir, "history.json")
            seen = self._read(data_dir, "seen.json")

            self.assertEqual(today["date"], "2026-12-19")
            self.assertEqual(
                [len(source["picks"]) for source in today["sources"]], [0, 0]
            )
            self.assertEqual([item["date"] for item in history["items"]], ["2026-12-19", "2026-12-18"])
            self.assertEqual(history["items"][1]["sources"], first_today["sources"])
            self.assertEqual(len(seen["ids"]), 4)
            self.assertTrue(all(day == "2026-12-18" for day in seen["ids"].values()))

    def test_shortage_still_shown_when_only_hard_excluded_items_remain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            gamelook_items = [
                make_raw(
                    "gamelook",
                    "游戏策划的系统设计方法",
                    "聊聊系统设计与玩家体验。",
                    url="http://www.gamelook.com.cn/2026/12/800001/",
                ),
                make_raw(
                    "gamelook",
                    "游戏策划校招专场",
                    "数值策划 关卡设计",
                    url="http://www.gamelook.com.cn/2026/12/800002/",
                ),
                make_raw(
                    "gamelook",
                    "腾讯入股前《梦幻西游》主策划创业公司",
                    "分享游戏设计方法论与系统设计。",
                    url="http://www.gamelook.com.cn/2026/12/800003/",
                ),
            ]
            fetchers = self._fetchers(gamelook_items=gamelook_items)
            self.assertEqual(fa.run(data_dir, now=NOW, fetchers=fetchers), 0)
            today = self._read(data_dir, "today.json")
            # 只有 1 篇主选，另外两篇被硬排除，补位池为空：仍如实展示 1 篇。
            self.assertEqual(len(today["sources"][0]["picks"]), 1)
            self.assertEqual(len(today["sources"][1]["picks"]), 2)

    def test_force_today_re_curates_edition_and_keeps_previous_cooldowns(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            self.assertEqual(fa.run(data_dir, now=NOW, fetchers=self._fetchers()), 0)
            first = self._read(data_dir, "today.json")
            old_gamelook_id = first["sources"][0]["picks"][0]["id"]
            old_gamelook_reserve_id = first["sources"][0]["picks"][1]["id"]
            old_gameres_first_id = first["sources"][1]["picks"][0]["id"]
            old_gameres_second_id = first["sources"][1]["picks"][1]["id"]

            base_fetchers = self._fetchers()
            gl_new = [
                *base_fetchers["gamelook"](),
                make_raw(
                    "gamelook",
                    "游戏体验设计如何做复盘",
                    "",
                    datetime(2026, 12, 18, 9, 0, tzinfo=fa.BEIJING_TZ),
                    "http://www.gamelook.com.cn/2026/12/800010/",
                ),
            ]
            gr_new = [
                *base_fetchers["gameres"](),
                make_raw(
                    "gameres",
                    "游戏数值设计：资深数值策划的底层思考",
                    "分享资深数值策划的底层思考与成长数值架构。",
                    datetime(2026, 12, 18, 9, 0, tzinfo=fa.BEIJING_TZ),
                    "https://www.gameres.com/810010.html",
                ),
            ]
            new_fetchers = {"gamelook": lambda: gl_new, "gameres": lambda: gr_new}
            later = datetime(2026, 12, 18, 10, 0, tzinfo=fa.BEIJING_TZ)
            before = {
                name: (data_dir / name).read_bytes()
                for name in ("today.json", "history.json", "seen.json")
            }

            # 普通同日重跑：仍然冻结，保持旧一期。
            self.assertEqual(fa.run(data_dir, now=later, fetchers=new_fetchers), 0)
            for name in before:
                self.assertEqual((data_dir / name).read_bytes(), before[name])

            # 显式 force_today：按新规则重算，并允许当天已推荐文章参与竞争。
            self.assertEqual(
                fa.run(data_dir, now=later, fetchers=new_fetchers, force_today=True),
                0,
            )
            today = self._read(data_dir, "today.json")
            history = self._read(data_dir, "history.json")
            seen = self._read(data_dir, "seen.json")

            gl_titles = [pick["title"] for pick in today["sources"][0]["picks"]]
            gr_titles = [pick["title"] for pick in today["sources"][1]["picks"]]
            self.assertEqual(
                gl_titles, ["游戏策划的系统设计方法", "游戏体验设计如何做复盘"]
            )
            self.assertEqual(
                gr_titles,
                ["游戏数值设计：资深数值策划的底层思考", "数值策划与平衡性入门"],
            )

            new_ids = {
                pick["id"] for source in today["sources"] for pick in source["picks"]
            }
            # 被替换掉的旧文章不会立刻回炉：仍保留今天的冷却记录。
            self.assertNotIn(old_gameres_second_id, new_ids)
            self.assertNotIn(old_gamelook_reserve_id, new_ids)
            self.assertEqual(seen["ids"][old_gameres_second_id], "2026-12-18")
            self.assertEqual(seen["ids"][old_gamelook_reserve_id], "2026-12-18")
            self.assertTrue({old_gamelook_id, old_gameres_first_id} <= new_ids)
            self.assertEqual(
                set(seen["ids"]),
                new_ids | {old_gameres_second_id, old_gamelook_reserve_id},
            )
            self.assertEqual([item["date"] for item in history["items"]], ["2026-12-18"])
            self.assertEqual(history["items"][0]["sources"], today["sources"])

    def test_any_source_failure_exits_nonzero_without_touching_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            data_dir.mkdir(parents=True, exist_ok=True)
            sentinel = {
                "today.json": b'{"date": "2026-12-17", "sentinel": true}\n',
                "history.json": b'{"items": [], "sentinel": true}\n',
                "seen.json": b'{"ids": {}, "sentinel": true}\n',
            }
            for name, content in sentinel.items():
                (data_dir / name).write_bytes(content)

            def failing_gamelook():
                raise fa.SourceError("HTTPS 与 HTTP feed 都不可用")

            fetchers = self._fetchers()
            fetchers["gamelook"] = failing_gamelook
            code = fa.run(data_dir, now=NOW, fetchers=fetchers)
            self.assertEqual(code, 1)
            for name, content in sentinel.items():
                self.assertEqual((data_dir / name).read_bytes(), content)
            self.assertEqual(list(data_dir.glob(".*.tmp")), [])

            empty_result = {"gamelook": lambda: [], "gameres": fetchers["gameres"]}
            code = fa.run(data_dir, now=NOW, fetchers=empty_result)
            self.assertEqual(code, 1)
            for name, content in sentinel.items():
                self.assertEqual((data_dir / name).read_bytes(), content)

    def test_history_keeps_30_calendar_days_descending(self):
        existing = [
            {
                "date": (TODAY - timedelta(days=age)).isoformat(),
                "sources": [{"key": "gamelook", "picks": []}],
            }
            for age in range(0, 41)
        ]
        new_sources = [{"key": "gamelook", "name": "GameLook", "picks": []}]
        updated = fa.update_history(existing, TODAY, new_sources)
        dates = [item["date"] for item in updated["items"]]
        self.assertEqual(len(dates), 30)
        self.assertEqual(dates[0], TODAY.isoformat())
        self.assertEqual(dates[-1], (TODAY - timedelta(days=29)).isoformat())
        self.assertEqual(dates, sorted(dates, reverse=True))
        self.assertEqual(updated["items"][0]["sources"], new_sources)

    def test_atomic_write_replaces_all_files_and_cleans_temp_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            paths = {
                data_dir / "today.json": {"date": "2026-12-18"},
                data_dir / "history.json": {"items": []},
                data_dir / "seen.json": {"ids": {}},
            }
            fa.atomic_write_json_files(paths)
            for path, payload in paths.items():
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), payload)
            self.assertEqual(list(data_dir.glob(".*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
