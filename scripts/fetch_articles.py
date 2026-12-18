#!/usr/bin/env python3
"""抓取 GameLook RSS 与 GameRes 策划栏目，生成每日推荐 JSON。

设计约束：
- 每个来源每次运行只做一次逻辑抓取（重试与 GameLook HTTPS→HTTP 回退属于同一次抓取）。
- 只读取 RSS / 列表页公开信息，不请求文章正文。
- 任一来源失败时不修改 data/ 下任何文件，退出码为 1。
- 不调用付费 API，不调用大模型；推荐理由完全由规则生成。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import logging
import os
import re
import sys
import tempfile
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests
from lxml import etree, html as lxml_html


# ---------------------------------------------------------------------------
# 路径与可调参数
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"

BEIJING_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")

# 每个来源今日最多推荐几篇。
PICKS_PER_SOURCE = 2

# 候选与去重窗口（均按北京时间自然日计算）。
RECENT_WINDOW_DAYS = 30       # 只从最近 30 天内发布的候选里选（0 <= 天数 < 30）
SEEN_COOLDOWN_DAYS = 30       # 推荐后 30 天内不重复（0 <= 天数 < 30 视为冷却中）
HISTORY_DAYS = 30             # history.json 保留最近 30 个自然日

# 网络设置。
REQUEST_TIMEOUT_SECONDS = 15
MAX_RETRIES = 2               # 首次失败后再重试 2 次，共 3 次尝试
RETRY_BACKOFF_SECONDS = 1.0   # 指数退避：1s、2s
USER_AGENT = (
    "Mozilla/5.0 (compatible; GameDesignDaily/1.0; "
    "+https://github.com/qjrz/game-design-daily)"
)

# 摘要与展示。
SUMMARY_LIMIT = 120           # 含省略号在内不超过 120 个字符
TAG_LIMIT = 6

# 推荐规则（编辑视角：学习价值优先；规则可解释，不调用大模型）。
#
# 1) CORE_KEYWORDS：游戏策划/设计主题词，标题命中 +3、摘要命中 +1。
# 2) LEARNING_SIGNAL_KEYWORDS：方法、经验、复盘、案例等“学习信号”，标题 +2、摘要 +1。
# 3) STRONG_TITLE_CRAFT_KEYWORDS：标题只要出现这些强主题词，就直接通过学习价值门槛。
CORE_KEYWORDS = (
    "游戏策划案",
    "游戏体验设计",
    "AI 辅助设计",
    "AI辅助设计",
    "游戏设计",
    "游戏策划",
    "系统策划",
    "数值策划",
    "关卡策划",
    "文案策划",
    "剧情策划",
    "主策划",
    "策划",
    "系统设计",
    "数值设计",
    "关卡设计",
    "叙事设计",
    "剧情设计",
    "世界观",
    "角色设定",
    "经济系统",
    "经济模型",
    "战斗系统",
    "战斗设计",
    "玩法设计",
    "核心玩法",
    "玩法",
    "机制设计",
    "游戏机制",
    "潜行机制",
    "潜行",
    "机制",
    "关卡节奏",
    "数值体系",
    "数值体验",
    "数值平衡",
    "成长曲线",
    "成长数值",
    "平衡性",
    "付费设计",
    "商业模式",
    "游戏体验",
    "体验设计",
    "玩家体验",
    "情感体验",
    "心流",
    "正反馈",
    "反馈循环",
    "反馈",
    "留存",
    "商业化",
    "设计文档",
    "GDD",
    "原型",
    "迭代",
    "独立游戏",
    "制作人",
    "主创",
    "游戏设计师",
    "配表",
    "反拆",
    "立项",
    "叙事",
)

STRONG_TITLE_CRAFT_KEYWORDS = frozenset(
    {
        "游戏策划案",
        "游戏体验设计",
        "游戏设计",
        "游戏策划",
        "系统策划",
        "数值策划",
        "关卡策划",
        "文案策划",
        "剧情策划",
        "系统设计",
        "数值设计",
        "关卡设计",
        "叙事设计",
        "剧情设计",
        "世界观",
        "角色设定",
        "经济系统",
        "经济模型",
        "战斗系统",
        "战斗设计",
        "玩法设计",
        "核心玩法",
        "机制设计",
        "游戏机制",
        "潜行机制",
        "关卡节奏",
        "数值体系",
        "数值体验",
        "数值平衡",
        "成长曲线",
        "成长数值",
        "平衡性",
        "付费设计",
        "游戏体验",
        "体验设计",
        "玩家体验",
        "情感体验",
        "心流",
        "正反馈",
        "反馈循环",
        "设计文档",
        "GDD",
        "配表",
        "反拆",
        "立项",
    }
)

LEARNING_SIGNAL_KEYWORDS = (
    "方法论",
    "设计复盘",
    "经验分享",
    "避坑指南",
    "问答实录",
    "复盘",
    "拆解",
    "案例",
    "实战",
    "经验",
    "教训",
    "心得",
    "底层思考",
    "底层逻辑",
    "入门",
    "进阶",
    "指南",
    "原则",
    "框架",
    "逻辑",
    "如何",
    "为什么",
    "怎么",
    "怎样",
    "从零开始",
    "掌握",
    "揭秘",
    "分享",
    "问答",
    "访谈",
    "对谈",
    "开发者大会",
    "GDC",
    "CiGADC",
    "设计思路",
    "设计方法",
    "设计逻辑",
    "设计哲学",
    "技巧",
    "避坑",
    "启示",
    "实录",
    "总结",
    "梳理",
    "解析",
    "详解",
    "解读",
    "术语",
    "定义",
    "原理",
    "讲解",
    "建议",
    "思路",
    "感悟",
    "开发经验",
    "研发",
    "设计过程",
    "创作过程",
)

NEGATIVE_KEYWORDS = (
    "招聘",
    "校招",
    "开奖",
    "礼包",
    "下载",
    "充值",
    "广告",
    "活动报名",
)

NEGATIVE_PENALTY_PER_KEYWORD = 2

# 行业资讯/资本/流量/舆论类表述：只扣分并写入理由，不直接排除。
# 例如带“预告”“TGA”的研发访谈仍可能很有学习价值，因此不因单个资讯词一票否决。
NEWS_NOISE_KEYWORDS = (
    "入股",
    "融资",
    "领投",
    "跟投",
    "估值",
    "财报",
    "营收",
    "净利",
    "亏损",
    "股价",
    "市值",
    "收购",
    "并购",
    "重组",
    "上市",
    "退市",
    "董事会",
    "董事",
    "任免",
    "组织架构",
    "裁员",
    "破产",
    "停运",
    "关服",
    "诉讼",
    "侵权",
    "抄袭",
    "争议",
    "风波",
    "回应",
    "畅销榜",
    "收入榜",
    "下载榜",
    "出海收入",
    "销量",
    "爆卖",
    "同时在线",
    "大奖",
    "颁奖",
    "TGA",
    "发布会",
    "首曝",
    "预告",
    "定档",
    "开测",
    "公测",
    "联动",
    "皮肤",
    "版本更新",
    "税收",
    "补贴",
    "版号",
    "政策",
    "分析师",
    "大盘",
    "同比",
    "市场份额",
    "日活",
    "月活",
)

NOISE_PENALTY_PER_KEYWORD = 1

# 同源补位池（主选不足 2 篇时启用）：
# 放宽到“产品/平台/用户/玩法/运营等可迁移视角 + 分析信号”，保证每个来源仍能选出 2 篇；
# 仍然先经过标题硬排除、30 天窗口与 30 天冷却，所以不会拿招聘、融资、销量或争议新闻凑数。
RESERVE_TOPIC_KEYWORDS = (
    "核心玩法",
    "玩法设计",
    "玩法",
    "关卡设计",
    "关卡",
    "数值设计",
    "数值",
    "系统设计",
    "系统",
    "叙事",
    "剧情",
    "世界观",
    "角色",
    "体验",
    "设计",
    "策划",
    "产品",
    "平台",
    "用户",
    "玩家",
    "IP衍生",
    "IP改编",
    "长线运营",
    "运营",
    "商业化",
    "付费",
    "留存",
    "品类",
    "独立游戏",
    "小游戏",
    "主机",
    "Steam",
    "Roblox",
    "定制",
    "改编",
    "移植",
    "重制",
    "续作",
    "内容",
)

RESERVE_ANALYSIS_KEYWORDS = (
    "如何",
    "为什么",
    "怎么",
    "怎样",
    "背后",
    "逻辑",
    "趋势",
    "机会",
    "分析",
    "观察",
    "拆解",
    "案例",
    "复盘",
    "经验",
    "分享",
    "揭秘",
    "访谈",
    "对谈",
    "启示",
    "思考",
    "方法",
    "策略",
    "影响",
    "变化",
    "演进",
    "重塑",
    "生产力",
    "流程",
    "生态",
    "格局",
    "未来",
    "挑战",
    "破局",
)

# 标题命中以下任一模式，视为明显招聘/广告/资本财务/舆论/榜单流量内容并直接排除。
# 只看标题，避免把摘要里正常提到“上线”“销量”等词的研发复盘误杀。
HARD_EXCLUDE_TITLE_PATTERNS = (
    # 招聘 / 广告 / 活动
    r"招聘",
    r"校招",
    r"诚聘",
    r"内推",
    r"招人",
    r"招募令",
    r"玩家招募",
    r"测试招募",
    r"开奖",
    r"礼包",
    r"兑换码",
    r"激活码",
    r"免费领",
    r"活动报名",
    r"报名通道",
    r"报名开启",
    r"广告合作",
    r"商务合作",
    r"招商加盟",
    r"(?:扫码|立即|点击|免费)下载",
    r"(?:首充|充值返利|充值送)",
    # 资本 / 财务 / 公司治理
    r"入股",
    r"融资",
    r"领投",
    r"跟投",
    r"估值",
    r"财报",
    r"营收",
    r"净利",
    r"亏损",
    r"股价",
    r"市值",
    r"收购",
    r"并购",
    r"重组",
    r"退市",
    r"董事会",
    r"任免",
    r"组织架构",
    r"裁员",
    r"破产",
    r"停运",
    r"关服",
    r"工商变更",
    r"股东",
    r"减持",
    r"套现",
    r"募资",
    r"招股",
    r"税收抵免",
    r"补贴",
    r"版号",
    # 纠纷 / 舆论
    r"回应.{0,20}(?:争议|质疑)",
    r"(?:卷入|陷入|引发).{0,10}(?:争议|风波)",
    r"骂战",
    r"互撕",
    r"诉讼",
    r"侵权",
    r"抄袭",
    r"官司",
    # 纯榜单 / 销量 / 在线数据 / 行业宏观
    r"畅销榜",
    r"收入榜",
    r"下载榜",
    r"出海收入",
    r"销量榜",
    r"爆卖",
    r"(?:销量|售出|卖出).{0,6}(?:万套|万份|万|亿)",
    r"同时在线",
    r"狂揽.{0,6}奖",
    r"横扫.{0,6}奖",
    r"颁奖礼",
    r"获奖名单",
    r"高管.{0,8}(?:预算|收入|营销)",
    r"分析师",
    r"同比(?:暴增|增长|下滑|下降)",
    r"市场份额",
)

TRACKING_QUERY_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "utm_id",
        "gclid",
        "fbclid",
        "yclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "spm",
        "scm",
        "from",
        "source",
        "ref",
        "referrer",
        "share",
        "share_token",
        "share_source",
        "ivk_sa",
        "vd_source",
        "wfr",
        "tt_from",
    }
)

# ---------------------------------------------------------------------------
# 来源与端点
# ---------------------------------------------------------------------------

SOURCES: tuple[dict[str, Any], ...] = (
    {
        "key": "gamelook",
        "name": "GameLook",
        "category_url": "https://www.gamelook.com.cn/",
        "home_host": "gamelook.com.cn",
    },
    {
        "key": "gameres",
        "name": "GameRes 游资网",
        "category_url": "https://www.gameres.com/list/25",
        "home_host": "gameres.com",
    },
)
SOURCE_BY_KEY = {source["key"]: source for source in SOURCES}
SOURCE_INDEX = {source["key"]: index for index, source in enumerate(SOURCES)}

GAMELOOK_FEEDS = (
    "https://www.gamelook.com.cn/feed",
    "http://www.gamelook.com.cn/feed",
)
GAMERES_LIST_URL = "https://www.gameres.com/list/25"

logger = logging.getLogger("daily-picks")


class SourceError(RuntimeError):
    """来源抓取或解析失败。"""


# ---------------------------------------------------------------------------
# 文本与链接工具
# ---------------------------------------------------------------------------


def normalize_space(value: str | None) -> str:
    """折叠空白并清理零宽字符。"""
    if not value:
        return ""
    cleaned = str(value).replace("\u200b", "").replace("\ufeff", "")
    return re.sub(r"\s+", " ", cleaned).strip()


def strip_html_to_text(raw: str | None) -> str:
    """去掉 HTML 标签与实体，保留纯文本。"""
    if not raw:
        return ""
    value = str(raw)
    if "<" in value or "&" in value:
        try:
            wrapper = lxml_html.fragment_fromstring(value, create_parent="div")
            value = wrapper.text_content()
        except (etree.ParserError, ValueError):
            value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    return normalize_space(value)


def truncate_summary(text: str, limit: int = SUMMARY_LIMIT) -> str:
    """截断到 limit 个字符以内（含省略号）。"""
    cleaned = normalize_space(text)
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[: max(limit - 1, 0)].rstrip(" ，,。.;；:：、")
    return (cut + "…") if cut else "…"


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered in TRACKING_QUERY_PARAMS or lowered.startswith("utm_")


def _clean_query(query: str) -> str:
    pairs = [
        (key, value)
        for key, value in parse_qsl(query, keep_blank_values=True)
        if not _is_tracking_param(key)
    ]
    pairs.sort(key=lambda item: (item[0].lower(), item[1]))
    return urlencode(pairs, doseq=True)


def normalize_url(url: str | None, base_url: str | None = None) -> str:
    """规范化可点击链接：去掉追踪参数、fragment、默认端口并排序 query。

    GameRes 的 /wl?m=<hash> 使用 query 定位文章，因此 m 会保留；
    只有 utm_*、spm、from 等追踪参数会被移除。
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    if base_url:
        raw = urljoin(base_url, raw)
    try:
        parts = urlsplit(raw)
    except ValueError:
        return ""
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return ""
    host = (parts.hostname or "").lower()
    if not host:
        return ""
    try:
        port = parts.port
    except ValueError:
        return ""
    default_port = 80 if scheme == "http" else 443
    netloc = host if port in (None, default_port) else f"{host}:{port}"
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    return urlunsplit((scheme, netloc, path, _clean_query(parts.query), ""))


def canonical_url_key(url: str) -> str:
    """用于去重与生成 id：忽略 http/https、www.、末尾斜杠与追踪参数。"""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if len(path) > 1:
        path = path.rstrip("/")
    return urlunsplit(("https", host, path, _clean_query(parts.query), ""))


def canonical_title_key(title: str) -> str:
    """用于判断“同标题”：忽略大小写、空白、标点与全半角差异。"""
    normalized = unicodedata.normalize("NFKC", title or "").casefold()
    return re.sub(r"[\W_]+", "", normalized, flags=re.UNICODE)


def make_article_id(source_key: str, normalized_url: str, title: str) -> str:
    """source + 规范化 URL 哈希；无 URL 时退回标题哈希。"""
    basis = canonical_url_key(normalized_url) or canonical_title_key(title)
    digest = hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]
    return f"{source_key}-{digest}"


def _unique_in_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


# ---------------------------------------------------------------------------
# 网络请求
# ---------------------------------------------------------------------------


def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
            "Accept-Encoding": "gzip, deflate",
        }
    )
    return session


def request_with_retries(
    session: requests.Session, url: str, accept: str
) -> requests.Response:
    """GET 一个 URL，超时 15 秒，失败后重试 2 次并做指数退避。"""
    last_error: Exception | None = None
    total_attempts = MAX_RETRIES + 1
    for attempt in range(total_attempts):
        try:
            logger.info("GET %s（第 %d/%d 次尝试）", url, attempt + 1, total_attempts)
            response = session.get(
                url,
                timeout=REQUEST_TIMEOUT_SECONDS,
                headers={"Accept": accept},
                allow_redirects=True,
            )
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            last_error = exc
            if attempt < MAX_RETRIES:
                delay = RETRY_BACKOFF_SECONDS * (2**attempt)
                logger.warning(
                    "请求失败：%s；%.1f 秒后重试（%d/%d）",
                    exc,
                    delay,
                    attempt + 1,
                    MAX_RETRIES,
                )
                time.sleep(delay)
    raise SourceError(f"请求失败（已重试 {MAX_RETRIES} 次）：{url}：{last_error}")


# ---------------------------------------------------------------------------
# GameLook RSS 解析
# ---------------------------------------------------------------------------

GAMELOOK_BOILERPLATE_RE = re.compile(
    r"^\s*(?:【\s*GameLook专稿[^】]*】\s*)?"
    r"(?:GameLook\s*(?:报道)?\s*[/／]\s*)?",
    re.IGNORECASE,
)


def parse_rss_datetime(value: str | None) -> datetime | None:
    """解析 RSS pubDate；失败返回 None，不抛异常。"""
    text = normalize_space(value)
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(BEIJING_TZ)


def _rss_child(item: etree._Element, local_name: str) -> etree._Element | None:
    matches = item.xpath(f"./*[local-name()='{local_name}']")
    return matches[0] if matches else None


def _rss_child_text(item: etree._Element, local_name: str) -> str:
    child = _rss_child(item, local_name)
    if child is None:
        return ""
    return "".join(child.itertext()).strip()


def parse_gamelook_rss(
    xml_bytes: bytes, feed_url: str = GAMELOOK_FEEDS[0]
) -> list[dict[str, Any]]:
    """解析 WordPress RSS 的 channel/item，只取列表字段，不读取正文。"""
    if not xml_bytes or not xml_bytes.strip():
        raise SourceError("GameLook RSS 响应为空")
    parser = etree.XMLParser(
        recover=True,
        resolve_entities=False,
        no_network=True,
        huge_tree=True,
    )
    try:
        root = etree.fromstring(xml_bytes, parser=parser)
    except (etree.XMLSyntaxError, ValueError) as exc:
        raise SourceError(f"GameLook RSS XML 无法解析：{exc}") from exc
    if root is None:
        raise SourceError("GameLook RSS XML 解析结果为空")

    items = root.xpath(
        "/*[local-name()='rss']/*[local-name()='channel']/*[local-name()='item']"
    )
    if not items:
        raise SourceError("GameLook RSS 中未找到 <channel>/<item>，feed 结构可能已变化")

    raw_items: list[dict[str, Any]] = []
    skipped = 0
    for item in items:
        title = strip_html_to_text(_rss_child_text(item, "title"))
        link = normalize_space(_rss_child_text(item, "link"))
        if not title or not link:
            skipped += 1
            logger.warning("GameLook RSS 条目缺少 title 或 link，已跳过")
            continue
        categories = [
            normalize_space("".join(node.itertext()))
            for node in item.xpath("./*[local-name()='category']")
        ]
        categories = [value for value in _unique_in_order(categories) if value]
        pub_date_text = _rss_child_text(item, "pubDate")
        published_dt = parse_rss_datetime(pub_date_text)
        if pub_date_text and published_dt is None:
            logger.warning("GameLook 发布时间解析失败，published_at 将为空：%s", title)
        summary_text = strip_html_to_text(_rss_child_text(item, "description"))
        summary_text = GAMELOOK_BOILERPLATE_RE.sub("", summary_text, count=1).strip()
        raw_items.append(
            {
                "source_key": "gamelook",
                "title": title,
                "url": urljoin(feed_url, link),
                "published_dt": published_dt,
                "summary": summary_text,
                "categories": categories,
                "is_original": False,  # RSS 中没有原创标记
            }
        )
    if not raw_items:
        raise SourceError(
            f"GameLook RSS 共 {len(items)} 条，但没有一条同时具备标题与链接（跳过 {skipped} 条）"
        )
    logger.info(
        "GameLook RSS 解析完成：共 %d 条，可用 %d 条，跳过 %d 条",
        len(items),
        len(raw_items),
        skipped,
    )
    return raw_items


def fetch_gamelook_feed(session: requests.Session) -> list[dict[str, Any]]:
    """官方 HTTPS feed 优先；失败后回退 HTTP feed。"""
    failures: list[str] = []
    for index, url in enumerate(GAMELOOK_FEEDS):
        label = "官方 HTTPS feed" if index == 0 else "HTTP 回退 feed"
        try:
            response = request_with_retries(
                session,
                url,
                accept="application/rss+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.5",
            )
            raw_items = parse_gamelook_rss(response.content, response.url or url)
            logger.info("GameLook 使用 %s（%s）", label, response.url or url)
            return raw_items
        except SourceError as exc:
            failures.append(f"{url} -> {exc}")
            logger.warning("GameLook %s 不可用：%s", label, exc)
    raise SourceError("GameLook RSS 所有端点均失败：" + "；".join(failures))


# ---------------------------------------------------------------------------
# GameRes 列表解析（选择器基于 2026-12-18 实际探测到的 DOM）
# ---------------------------------------------------------------------------

# 实际结构（https://www.gameres.com/list/25）：
#   article.feed-item
#     ├─ a.feed-item-title-a（href 为文章链接；内部 span.feed-item-title-text 为标题）
#     ├─ p.feed-item-summary
#     ├─ time.feed-item-time（当前只给出 MM-DD，无年份）
#     └─ div.article-tag a span.typespan（站点分类，如“职场”“产品分析”）
# 原创文章额外带 is-original 类；热点推荐区（article.hot-item）不是列表，不解析。
GAMERES_ARTICLE_XPATH = (
    '//article[contains(concat(" ", normalize-space(@class), " "), " feed-item ")]'
)
GAMERES_TITLE_LINK_XPATH = (
    './/a[contains(concat(" ", normalize-space(@class), " "), " feed-item-title-a ")]'
)
GAMERES_TITLE_TEXT_XPATH = (
    './/span[contains(concat(" ", normalize-space(@class), " "), " feed-item-title-text ")]'
)
GAMERES_SUMMARY_XPATH = (
    './/p[contains(concat(" ", normalize-space(@class), " "), " feed-item-summary ")]'
)
GAMERES_TIME_XPATH = (
    './/time[contains(concat(" ", normalize-space(@class), " "), " feed-item-time ")]'
)
GAMERES_TAG_XPATH = (
    './/div[contains(concat(" ", normalize-space(@class), " "), " article-tag ")]'
    '//span[contains(concat(" ", normalize-space(@class), " "), " typespan ")]'
)


def _coerce_reference_datetime(reference: datetime | date | None) -> datetime:
    """把 date / datetime / None 统一成北京时间 datetime。"""
    if reference is None:
        return datetime.now(BEIJING_TZ)
    if isinstance(reference, datetime):
        if reference.tzinfo is None:
            return reference.replace(tzinfo=BEIJING_TZ)
        return reference.astimezone(BEIJING_TZ)
    return datetime(reference.year, reference.month, reference.day, tzinfo=BEIJING_TZ)


def _safe_beijing_datetime(
    year: int,
    month: int,
    day: int,
    hour: int = 0,
    minute: int = 0,
    second: int = 0,
) -> datetime | None:
    try:
        return datetime(year, month, day, hour, minute, second, tzinfo=BEIJING_TZ)
    except ValueError:
        return None


def parse_gameres_datetime(
    value: str | None, reference: datetime | date | None = None
) -> datetime | None:
    """解析 GameRes 的发布时间文本，失败返回 None。

    实测页面会出现三种写法：
    - 近期文章：相对时间，如“刚刚”“46分钟前”“2小时前”“1天前”“昨天 21:30”；
    - 较早文章：MM-DD，如“12-16”（无年份）；
    - 更完整的日期：YYYY-MM-DD、YYYY年M月D日，可能带 HH:mm。

    相对时间以 reference（默认当前北京时间）为基准换算；MM-DD 的年份按
    reference 所在年份推断，若比 reference 日期晚超过 1 天则归到上一年。
    仅提供日期、没有时间时按北京时间 00:00:00 记录。
    """
    raw = normalize_space(value)
    if not raw:
        return None

    now = _coerce_reference_datetime(reference)
    today = now.date()

    if raw in ("刚刚", "刚才"):
        return now.replace(microsecond=0)

    relative_match = re.match(r"^(\d+)\s*(秒|分钟|小时|天|周)前$", raw)
    if relative_match:
        amount = int(relative_match.group(1))
        unit = relative_match.group(2)
        unit_delta = {
            "秒": timedelta(seconds=1),
            "分钟": timedelta(minutes=1),
            "小时": timedelta(hours=1),
            "天": timedelta(days=1),
            "周": timedelta(weeks=1),
        }[unit]
        return (now - unit_delta * amount).replace(microsecond=0)

    day_word_match = re.match(
        r"^(今天|今日|昨天|昨日|前天)(?:\s*(\d{1,2}):(\d{2}))?$", raw
    )
    if day_word_match:
        day_word = day_word_match.group(1)
        days_back = 0 if day_word in ("今天", "今日") else 1 if day_word in ("昨天", "昨日") else 2
        target_day = today - timedelta(days=days_back)
        hour = int(day_word_match.group(2) or 0)
        minute = int(day_word_match.group(3) or 0)
        return _safe_beijing_datetime(
            target_day.year, target_day.month, target_day.day, hour, minute
        )

    full_match = re.match(
        r"^(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?"
        r"(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$",
        raw,
    )
    if full_match:
        year, month, day = (int(full_match.group(index)) for index in (1, 2, 3))
        hour = int(full_match.group(4) or 0)
        minute = int(full_match.group(5) or 0)
        second = int(full_match.group(6) or 0)
        return _safe_beijing_datetime(year, month, day, hour, minute, second)

    short_match = re.match(
        r"^(\d{1,2})[-/.月](\d{1,2})日?"
        r"(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?$",
        raw,
    )
    if short_match:
        month = int(short_match.group(1))
        day = int(short_match.group(2))
        hour = int(short_match.group(3) or 0)
        minute = int(short_match.group(4) or 0)
        second = int(short_match.group(5) or 0)
        year = today.year
        candidate = _safe_beijing_datetime(year, month, day, hour, minute, second)
        if candidate is None:
            return None
        if candidate.date() > today + timedelta(days=1):
            candidate = _safe_beijing_datetime(
                year - 1, month, day, hour, minute, second
            )
        return candidate

    return None


def parse_gameres_list(
    page_bytes: bytes,
    reference: datetime | date | None = None,
    page_url: str = GAMERES_LIST_URL,
) -> list[dict[str, Any]]:
    """解析 GameRes 策划栏目列表页。选择器失效时抛 SourceError，不编造条目。"""
    reference_now = _coerce_reference_datetime(reference)
    if not page_bytes or not page_bytes.strip():
        raise SourceError("GameRes 列表响应为空")
    try:
        document = lxml_html.fromstring(page_bytes)
    except (etree.ParserError, etree.XMLSyntaxError, ValueError) as exc:
        raise SourceError(f"GameRes 列表 HTML 无法解析：{exc}") from exc

    articles = document.xpath(GAMERES_ARTICLE_XPATH)
    if not articles:
        logger.error(
            "GameRes 列表解析失败：未找到 article.feed-item。"
            "页面结构可能已改版；请检查 parse_gameres_list() 中的选择器。"
        )
        raise SourceError("GameRes 列表页未匹配到 article.feed-item，选择器可能已失效")

    raw_items: list[dict[str, Any]] = []
    skipped = 0
    for article in articles:
        links = article.xpath(GAMERES_TITLE_LINK_XPATH)
        if not links:
            skipped += 1
            continue
        anchor = links[0]
        href = normalize_space(anchor.get("href"))
        title_nodes = anchor.xpath(GAMERES_TITLE_TEXT_XPATH)
        title = normalize_space(
            (title_nodes[0] if title_nodes else anchor).text_content()
        )
        if not href or not title:
            skipped += 1
            continue

        summary_nodes = article.xpath(GAMERES_SUMMARY_XPATH)
        summary = (
            strip_html_to_text(summary_nodes[0].text_content())
            if summary_nodes
            else ""
        )
        time_nodes = article.xpath(GAMERES_TIME_XPATH)
        time_text = (
            normalize_space(time_nodes[0].text_content()) if time_nodes else ""
        )
        published_dt = parse_gameres_datetime(time_text, reference_now)
        if time_text and published_dt is None:
            logger.warning("GameRes 发布时间解析失败，published_at 将为空：%s", title)

        categories = [
            normalize_space(node.text_content())
            for node in article.xpath(GAMERES_TAG_XPATH)
        ]
        categories = [value for value in _unique_in_order(categories) if value]
        classes = (article.get("class") or "").split()
        raw_items.append(
            {
                "source_key": "gameres",
                "title": title,
                "url": normalize_url(urljoin(page_url, href)),
                "published_dt": published_dt,
                "summary": summary,
                "categories": categories,
                "is_original": "is-original" in classes,
            }
        )

    if not raw_items:
        logger.error(
            "GameRes 列表共 %d 个 article.feed-item，但都缺少标题或链接；"
            "请检查 feed-item-title-a 选择器。",
            len(articles),
        )
        raise SourceError("GameRes 列表条目缺少标题或链接，选择器可能已失效")
    logger.info(
        "GameRes 列表解析完成：共 %d 个 article.feed-item，可用 %d 条，跳过 %d 条",
        len(articles),
        len(raw_items),
        skipped,
    )
    return raw_items


def fetch_gameres_list(
    session: requests.Session, reference: datetime | date | None = None
) -> list[dict[str, Any]]:
    response = request_with_retries(
        session,
        GAMERES_LIST_URL,
        accept="text/html, application/xhtml+xml;q=0.9, */*;q=0.5",
    )
    return parse_gameres_list(
        response.content,
        reference if reference is not None else datetime.now(BEIJING_TZ),
        response.url or GAMERES_LIST_URL,
    )


# ---------------------------------------------------------------------------
# 筛选、评分、推荐理由
# ---------------------------------------------------------------------------


def hard_exclude_match(title: str) -> str | None:
    folded = unicodedata.normalize("NFKC", title or "").casefold()
    for pattern in HARD_EXCLUDE_TITLE_PATTERNS:
        match = re.search(pattern, folded, flags=re.IGNORECASE)
        if match:
            return match.group(0)
    return None


def find_keyword_hits(text: str, keywords: Iterable[str]) -> list[str]:
    """返回命中的关键词；长词优先，避免“数值策划”又重复计入“策划”。"""
    folded = (text or "").casefold()
    keyword_list = list(keywords)
    matched: list[str] = []
    for keyword in sorted(keyword_list, key=len, reverse=True):
        token = keyword.casefold()
        if token not in folded:
            continue
        if any(token in longer.casefold() for longer in matched):
            continue
        matched.append(keyword)
    # 按配置中的原始顺序返回，保证 tags / reason 稳定。
    return [keyword for keyword in keyword_list if keyword in matched]


def freshness_tier(age_days: int) -> tuple[int, str]:
    if age_days <= 3:
        return 5, "近 3 天发布"
    if age_days <= 7:
        return 3, "近 7 天发布"
    return 1, "近 30 天发布"


def _preview_hits(hits: list[str], limit: int) -> str:
    shown = "、".join(hits[:limit])
    return shown + ("等" if len(hits) > limit else "")


def build_reason(
    craft_hits: list[str],
    method_hits: list[str],
    freshness_label: str,
    negative_hits: list[str],
    noise_hits: list[str],
) -> str:
    """把规则判断翻译成具体、可核对的推荐理由。"""
    parts = ["学习主题：" + _preview_hits(craft_hits, TAG_LIMIT)]
    if method_hits:
        parts.append("方法/经验：" + _preview_hits(method_hits, 5))
    parts.append(freshness_label)
    if noise_hits:
        penalty = NOISE_PENALTY_PER_KEYWORD * len(noise_hits)
        parts.append(
            f"资讯化表述：{_preview_hits(noise_hits, 4)}（-{penalty} 分）"
        )
    if negative_hits:
        penalty = NEGATIVE_PENALTY_PER_KEYWORD * len(negative_hits)
        parts.append(
            f"含负面词：{_preview_hits(negative_hits, 4)}（-{penalty} 分）"
        )
    return "；".join(parts)


def _source_owns_url(source: dict[str, Any], url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    if host.startswith("www."):
        host = host[4:]
    home = source["home_host"].lower()
    return host == home or host.endswith("." + home)


def evaluate_item(
    raw: dict[str, Any],
    source: dict[str, Any],
    today: date,
    active_seen_ids: set[str],
) -> tuple[dict[str, Any] | None, str | None, dict[str, Any]]:
    """把原始条目转为候选，或返回排除原因。

    返回 (candidate, exclusion_code, detail)。
    """
    title = normalize_space(strip_html_to_text(raw.get("title", "")))
    url = normalize_url(raw.get("url", ""))
    if not title:
        return None, "missing_title", {}
    if not url:
        return None, "missing_url", {"title": title}

    excluded_match = hard_exclude_match(title)
    if excluded_match:
        return None, "hard_excluded", {"title": title, "match": excluded_match}

    published_dt = raw.get("published_dt")
    if published_dt is None:
        return None, "missing_published_at", {"title": title}
    if not isinstance(published_dt, datetime):
        return None, "missing_published_at", {"title": title}
    if published_dt.tzinfo is None:
        published_dt = published_dt.replace(tzinfo=BEIJING_TZ)
    published_bj = published_dt.astimezone(BEIJING_TZ)

    age_days = (today - published_bj.date()).days
    if age_days < 0:
        age_days = 0
    if age_days >= RECENT_WINDOW_DAYS:
        return None, "out_of_window", {"title": title, "age_days": age_days}

    summary = truncate_summary(strip_html_to_text(raw.get("summary") or ""))

    # 编辑视角：同时看“设计主题”和“方法/经验信号”，不把纯资讯当成学习材料。
    title_craft_hits = find_keyword_hits(title, CORE_KEYWORDS)
    summary_craft_hits = find_keyword_hits(summary, CORE_KEYWORDS)
    title_method_hits = find_keyword_hits(title, LEARNING_SIGNAL_KEYWORDS)
    summary_method_hits = find_keyword_hits(summary, LEARNING_SIGNAL_KEYWORDS)

    craft_points = 3 * len(title_craft_hits) + len(summary_craft_hits)
    method_points = 2 * len(title_method_hits) + len(summary_method_hits)
    keyword_points = craft_points + method_points
    all_craft_hits = _unique_in_order([*title_craft_hits, *summary_craft_hits])
    all_method_hits = _unique_in_order([*title_method_hits, *summary_method_hits])

    has_strong_title_craft = any(
        hit in STRONG_TITLE_CRAFT_KEYWORDS for hit in title_craft_hits
    )
    has_strong_summary_craft = any(
        hit in STRONG_TITLE_CRAFT_KEYWORDS for hit in summary_craft_hits
    )
    has_title_signal = bool(title_craft_hits or title_method_hits)
    passes_learning_gate = has_strong_title_craft or (
        has_title_signal
        and bool(all_craft_hits)
        and bool(all_method_hits)
        and keyword_points >= 5
        and (craft_points >= 3 or has_strong_summary_craft)
    )
    if not passes_learning_gate:
        return None, "below_learning_value", {
            "title": title,
            "keyword_points": keyword_points,
            "craft_hits": all_craft_hits,
            "method_hits": all_method_hits,
        }

    # 负面词（广告/招聘）与资讯化表述按“不同词”扣分；硬广、资本、舆论等已在标题层直接排除。
    combined_text = f"{title} {summary}"
    negative_hits = find_keyword_hits(combined_text, NEGATIVE_KEYWORDS)
    noise_hits = find_keyword_hits(combined_text, NEWS_NOISE_KEYWORDS)
    freshness_bonus, freshness_label = freshness_tier(age_days)
    score = (
        keyword_points
        + freshness_bonus
        - NEGATIVE_PENALTY_PER_KEYWORD * len(negative_hits)
        - NOISE_PENALTY_PER_KEYWORD * len(noise_hits)
    )

    article_id = make_article_id(source["key"], url, title)
    if article_id in active_seen_ids:
        return None, "seen_recently", {"title": title, "id": article_id}

    reason = build_reason(
        all_craft_hits,
        all_method_hits,
        freshness_label,
        negative_hits,
        noise_hits,
    )
    candidate: dict[str, Any] = {
        "id": article_id,
        "title": title,
        "url": url,
        "source": source["name"],
        "published_at": published_bj.isoformat(timespec="seconds"),
        "summary": summary,
        "tags": all_craft_hits[:TAG_LIMIT],
        "score": score,
        "reason": reason,
        # 以下为内部字段，写入 JSON 前会移除。
        "_tier": "primary",
        "_source_key": source["key"],
        "_source_index": SOURCE_INDEX[source["key"]],
        "_explicit_original": bool(raw.get("is_original")),
        "_owns_url": _source_owns_url(source, url),
        "_url_key": canonical_url_key(url),
        "_title_key": canonical_title_key(title),
        "_published_ts": published_bj.timestamp(),
        "_age_days": age_days,
        "_keyword_points": keyword_points,
        "_craft_points": craft_points,
        "_method_points": method_points,
        "_freshness_bonus": freshness_bonus,
        "_negative_hits": negative_hits,
        "_noise_hits": noise_hits,
    }
    return candidate, None, {}


def build_reserve_reason(
    topic_hits: list[str],
    analysis_hits: list[str],
    freshness_label: str,
    negative_hits: list[str],
    noise_hits: list[str],
) -> str:
    """同源补位候选的理由：明确标注是补位，并写清可迁移的学习视角/分析信号。"""
    parts = ["编辑补位（同源次选）"]
    if topic_hits:
        parts.append("学习视角：" + _preview_hits(topic_hits, TAG_LIMIT))
    if analysis_hits:
        parts.append("分析信号：" + _preview_hits(analysis_hits, 5))
    parts.append(freshness_label)
    if noise_hits:
        penalty = NOISE_PENALTY_PER_KEYWORD * len(noise_hits)
        parts.append(
            f"资讯化表述：{_preview_hits(noise_hits, 4)}（-{penalty} 分）"
        )
    if negative_hits:
        penalty = NEGATIVE_PENALTY_PER_KEYWORD * len(negative_hits)
        parts.append(
            f"含负面词：{_preview_hits(negative_hits, 4)}（-{penalty} 分）"
        )
    return "；".join(parts)


def evaluate_reserve_item(
    raw: dict[str, Any],
    source: dict[str, Any],
    today: date,
    active_seen_ids: set[str],
) -> tuple[dict[str, Any] | None, str | None, dict[str, Any]]:
    """把未通过主选门槛、但未被硬排除的条目转为同源补位候选。

    补位只放宽“学习价值门槛”，不放宽标题硬排除、30 天窗口或 30 天冷却。
    返回 (candidate, exclusion_code, detail)。
    """
    title = normalize_space(strip_html_to_text(raw.get("title", "")))
    url = normalize_url(raw.get("url", ""))
    if not title:
        return None, "missing_title", {}
    if not url:
        return None, "missing_url", {"title": title}

    excluded_match = hard_exclude_match(title)
    if excluded_match:
        return None, "hard_excluded", {"title": title, "match": excluded_match}

    published_dt = raw.get("published_dt")
    if not isinstance(published_dt, datetime):
        return None, "missing_published_at", {"title": title}
    if published_dt.tzinfo is None:
        published_dt = published_dt.replace(tzinfo=BEIJING_TZ)
    published_bj = published_dt.astimezone(BEIJING_TZ)

    age_days = (today - published_bj.date()).days
    if age_days < 0:
        age_days = 0
    if age_days >= RECENT_WINDOW_DAYS:
        return None, "out_of_window", {"title": title, "age_days": age_days}

    summary = truncate_summary(strip_html_to_text(raw.get("summary") or ""))
    title_topic_hits = find_keyword_hits(title, RESERVE_TOPIC_KEYWORDS)
    summary_topic_hits = find_keyword_hits(summary, RESERVE_TOPIC_KEYWORDS)
    title_analysis_hits = find_keyword_hits(title, RESERVE_ANALYSIS_KEYWORDS)
    summary_analysis_hits = find_keyword_hits(summary, RESERVE_ANALYSIS_KEYWORDS)

    topic_points = 3 * len(title_topic_hits) + len(summary_topic_hits)
    analysis_points = 2 * len(title_analysis_hits) + len(summary_analysis_hits)
    keyword_points = topic_points + analysis_points
    all_topic_hits = _unique_in_order([*title_topic_hits, *summary_topic_hits])
    all_analysis_hits = _unique_in_order(
        [*title_analysis_hits, *summary_analysis_hits]
    )

    combined_text = f"{title} {summary}"
    negative_hits = find_keyword_hits(combined_text, NEGATIVE_KEYWORDS)
    noise_hits = find_keyword_hits(combined_text, NEWS_NOISE_KEYWORDS)
    freshness_bonus, freshness_label = freshness_tier(age_days)
    score = (
        keyword_points
        + freshness_bonus
        - NEGATIVE_PENALTY_PER_KEYWORD * len(negative_hits)
        - NOISE_PENALTY_PER_KEYWORD * len(noise_hits)
    )

    article_id = make_article_id(source["key"], url, title)
    if article_id in active_seen_ids:
        return None, "seen_recently", {"title": title, "id": article_id}

    tags = list(all_topic_hits[:TAG_LIMIT])
    if not tags:
        tags = list(all_analysis_hits[:TAG_LIMIT])
    if not tags:
        categories = [
            normalize_space(str(category))
            for category in raw.get("categories", [])
            if normalize_space(str(category))
        ]
        tags = _unique_in_order(categories)[:3] or ["行业观察"]

    reason = build_reserve_reason(
        all_topic_hits,
        all_analysis_hits,
        freshness_label,
        negative_hits,
        noise_hits,
    )
    candidate: dict[str, Any] = {
        "id": article_id,
        "title": title,
        "url": url,
        "source": source["name"],
        "published_at": published_bj.isoformat(timespec="seconds"),
        "summary": summary,
        "tags": tags,
        "score": score,
        "reason": reason,
        # 以下为内部字段，写入 JSON 前会移除。
        "_tier": "reserve",
        "_source_key": source["key"],
        "_source_index": SOURCE_INDEX[source["key"]],
        "_explicit_original": bool(raw.get("is_original")),
        "_owns_url": _source_owns_url(source, url),
        "_url_key": canonical_url_key(url),
        "_title_key": canonical_title_key(title),
        "_published_ts": published_bj.timestamp(),
        "_age_days": age_days,
        "_keyword_points": keyword_points,
        "_topic_points": topic_points,
        "_analysis_points": analysis_points,
        "_freshness_bonus": freshness_bonus,
        "_negative_hits": negative_hits,
        "_noise_hits": noise_hits,
    }
    return candidate, None, {}


def public_pick(candidate: dict[str, Any]) -> dict[str, Any]:
    """只保留 today.json / history.json 约定的公开字段。"""
    return {
        "id": candidate["id"],
        "title": candidate["title"],
        "url": candidate["url"],
        "source": candidate["source"],
        "published_at": candidate["published_at"],
        "summary": candidate["summary"],
        "tags": list(candidate["tags"]),
        "score": candidate["score"],
        "reason": candidate["reason"],
    }


def _origin_priority(candidate: dict[str, Any]) -> tuple[Any, ...]:
    """跨来源去重时决定保留谁：明确原创 > 链接属于本来源域名 > 来源顺序 > 分数/时间。"""
    return (
        0 if candidate.get("_tier") == "primary" else 1,
        0 if candidate["_explicit_original"] else 1,
        0 if candidate["_owns_url"] else 1,
        candidate["_source_index"],
        -candidate["score"],
        -candidate["_published_ts"],
        candidate["title"],
    )


def _pick_rank(candidate: dict[str, Any]) -> tuple[Any, ...]:
    return (
        -candidate["score"],
        -candidate["_published_ts"],
        candidate["title"],
    )


def dedupe_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同 URL 或同标题的候选合并，每组只留一个代表（并查集处理传递重复）。"""
    if not candidates:
        return []
    parent = list(range(len(candidates)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    by_url: dict[str, int] = {}
    by_title: dict[str, int] = {}
    for index, candidate in enumerate(candidates):
        url_key = candidate["_url_key"]
        title_key = candidate["_title_key"]
        if url_key:
            if url_key in by_url:
                union(index, by_url[url_key])
            else:
                by_url[url_key] = index
        if title_key:
            if title_key in by_title:
                union(index, by_title[title_key])
            else:
                by_title[title_key] = index

    groups: dict[int, list[dict[str, Any]]] = {}
    for index, candidate in enumerate(candidates):
        groups.setdefault(find(index), []).append(candidate)

    winners: list[dict[str, Any]] = []
    for group in groups.values():
        group.sort(key=_origin_priority)
        winner = group[0]
        if len(group) > 1:
            dropped = "；".join(
                f"{item['_source_key']}《{item['title']}》" for item in group[1:]
            )
            logger.info(
                "去重：保留 %s《%s》，合并重复候选：%s",
                winner["_source_key"],
                winner["title"],
                dropped,
            )
        winners.append(winner)
    return winners


# ---------------------------------------------------------------------------
# 读取已有状态、历史与已读冷却
# ---------------------------------------------------------------------------


def _load_json_lenient(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("读取 %s 失败（%s），按空数据继续", path, exc)
        return default


def load_seen(path: Path) -> dict[str, str]:
    payload = _load_json_lenient(path, {"ids": {}})
    if not isinstance(payload, dict) or not isinstance(payload.get("ids"), dict):
        logger.warning("%s 格式不符合预期，按空记录继续", path)
        return {}
    result: dict[str, str] = {}
    for article_id, seen_date in payload["ids"].items():
        if isinstance(article_id, str) and isinstance(seen_date, str):
            result[article_id] = seen_date.strip()
    return result


def prune_seen(seen: dict[str, str], today: date) -> dict[str, str]:
    """保留仍在 30 天冷却期内的记录；恰好满 30 天的文章重新可推荐。"""
    active: dict[str, str] = {}
    dropped = 0
    for article_id, seen_date in seen.items():
        try:
            seen_day = date.fromisoformat(seen_date)
        except ValueError:
            dropped += 1
            continue
        if (today - seen_day).days < SEEN_COOLDOWN_DAYS:
            active[article_id] = seen_day.isoformat()
        else:
            dropped += 1
    if dropped:
        logger.info("seen.json：清理 %d 条已过 30 天冷却期或无效的记录", dropped)
    return active


def load_history(path: Path) -> list[dict[str, Any]]:
    payload = _load_json_lenient(path, {"items": []})
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        logger.warning("%s 格式不符合预期，按空历史继续", path)
        return []
    return [item for item in payload["items"] if isinstance(item, dict)]


def is_complete_edition(payload: Any, today_text: str) -> bool:
    """判断 today.json 是否已经是今天的一份完整数据结构。"""
    if not isinstance(payload, dict) or payload.get("date") != today_text:
        return False
    sources = payload.get("sources")
    if not isinstance(sources, list) or len(sources) != len(SOURCES):
        return False
    seen_keys: set[str] = set()
    for source in sources:
        if not isinstance(source, dict):
            return False
        key = source.get("key")
        if key not in SOURCE_BY_KEY or key in seen_keys:
            return False
        if not isinstance(source.get("picks"), list):
            return False
        seen_keys.add(key)
    return seen_keys == set(SOURCE_BY_KEY)


def update_history(
    existing_items: list[dict[str, Any]],
    today: date,
    today_sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """写入今天的推荐并保留最近 30 个自然日，按日期倒序。"""
    today_text = today.isoformat()
    kept: list[dict[str, Any]] = []
    for entry in existing_items:
        day_text = entry.get("date")
        if not isinstance(day_text, str) or day_text == today_text:
            continue
        try:
            entry_day = date.fromisoformat(day_text)
        except ValueError:
            continue
        age_days = (today - entry_day).days
        if 0 <= age_days < HISTORY_DAYS:
            sources = entry.get("sources")
            kept.append(
                {
                    "date": day_text,
                    "sources": copy.deepcopy(sources) if isinstance(sources, list) else [],
                }
            )
    kept.sort(key=lambda entry: entry["date"], reverse=True)
    items = [
        {"date": today_text, "sources": copy.deepcopy(today_sources)},
        *kept,
    ]
    return {"items": items[:HISTORY_DAYS]}


# ---------------------------------------------------------------------------
# 原子写入
# ---------------------------------------------------------------------------


def atomic_write_json_files(outputs: dict[Path, Any]) -> None:
    """先把所有 JSON 写入同目录临时文件并 fsync，全部成功后再逐个 os.replace。"""
    staged: list[tuple[Path, Path]] = []
    try:
        for path, payload in outputs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            file_descriptor, temp_name = tempfile.mkstemp(
                prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
            )
            temp_path = Path(temp_name)
            try:
                with os.fdopen(
                    file_descriptor, "w", encoding="utf-8", newline="\n"
                ) as handle:
                    json.dump(payload, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception:
                temp_path.unlink(missing_ok=True)
                raise
            staged.append((temp_path, path))
        for temp_path, path in staged:
            os.replace(temp_path, path)
    finally:
        for temp_path, _ in staged:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def _log_exclusion_summary(
    source_name: str,
    raw_count: int,
    exclusions: dict[str, int],
    candidates: list[dict[str, Any]],
) -> None:
    labels = {
        "hard_excluded": "标题硬排除（招聘/广告/资本/舆论/榜单流量）",
        "missing_title": "缺标题",
        "missing_url": "缺链接",
        "missing_published_at": "发布时间缺失或无法解析",
        "out_of_window": "超出最近 30 天",
        "below_learning_value": "主题/方法信号不足",
        "seen_recently": "30 天内已推荐",
    }
    detail = "，".join(
        f"{labels.get(code, code)} {count}"
        for code, count in exclusions.items()
        if count
    )
    logger.info(
        "%s 筛选：抓取 %d 条，进入候选 %d 条%s",
        source_name,
        raw_count,
        len(candidates),
        f"；排除：{detail}" if detail else "",
    )


def run(
    data_dir: Path = DATA_DIR,
    *,
    now: datetime | None = None,
    session: requests.Session | None = None,
    fetchers: dict[str, Callable[[], list[dict[str, Any]]]] | None = None,
    force_today: bool = False,
) -> int:
    """执行一次完整更新。返回 0 表示成功，1 表示失败且未覆盖旧数据。

    force_today=True 时忽略“当天已生成则保持不变”的保护，按当前规则重算今天这一期；
    当天早些时候推荐过的文章仍保留在 seen 冷却记录中。
    """
    if now is None:
        now = datetime.now(BEIJING_TZ)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=BEIJING_TZ)
    else:
        now = now.astimezone(BEIJING_TZ)
    today = now.date()
    data_dir = Path(data_dir)

    if fetchers is None:
        http_session = session or build_session()
        fetchers = {
            "gamelook": lambda: fetch_gamelook_feed(http_session),
            "gameres": lambda: fetch_gameres_list(http_session, now),
        }

    logger.info("开始抓取，日期=%s（北京时间），目标目录=%s", today.isoformat(), data_dir)
    raw_by_source: dict[str, list[dict[str, Any]]] = {}
    failures: list[str] = []
    for source in SOURCES:
        key = source["key"]
        try:
            fetch = fetchers[key]
            raw_items = fetch()
            if not isinstance(raw_items, list) or not raw_items:
                raise SourceError("未返回任何原始条目")
            raw_by_source[key] = raw_items
        except SourceError as exc:
            failures.append(f"{source['name']}: {exc}")
            logger.error("来源 %s 抓取/解析失败：%s", source["name"], exc)
        except Exception as exc:  # noqa: BLE001 - 任何来源异常都必须阻止覆盖旧数据
            failures.append(f"{source['name']}: {type(exc).__name__}: {exc}")
            logger.exception("来源 %s 出现未预期异常", source["name"])

    if failures:
        logger.error(
            "本次运行失败，未写入任何 data 文件，保留上一次成功的 today.json。失败详情：%s",
            " | ".join(failures),
        )
        return 1

    seen_path = data_dir / "seen.json"
    history_path = data_dir / "history.json"
    today_path = data_dir / "today.json"

    existing_today = _load_json_lenient(today_path, None)
    existing_history = load_history(history_path)
    history_has_today = any(
        entry.get("date") == today.isoformat() for entry in existing_history
    )
    if (
        not force_today
        and is_complete_edition(existing_today, today.isoformat())
        and history_has_today
    ):
        logger.info(
            "今日（%s）的推荐已经生成，保持当天结果不变；两个来源均已验证可访问。",
            today.isoformat(),
        )
        return 0

    if force_today:
        logger.info(
            "force_today 已启用：忽略当天已有结果，按当前编辑规则重算 %s 的推荐。",
            today.isoformat(),
        )

    pruned_seen = prune_seen(load_seen(seen_path), today)
    earlier_today_seen: dict[str, str] = {}
    if force_today:
        earlier_today_seen = {
            article_id: seen_day
            for article_id, seen_day in pruned_seen.items()
            if seen_day == today.isoformat()
        }
        active_seen = {
            article_id: seen_day
            for article_id, seen_day in pruned_seen.items()
            if seen_day != today.isoformat()
        }
    else:
        active_seen = pruned_seen
    active_seen_ids = set(active_seen)

    evaluated_by_source: dict[str, list[dict[str, Any]]] = {}
    for source in SOURCES:
        key = source["key"]
        exclusions: dict[str, int] = {}
        primary_candidates: list[dict[str, Any]] = []
        reserve_candidates: list[dict[str, Any]] = []
        below_primary_gate = 0
        for raw in raw_by_source[key]:
            candidate, exclusion, _detail = evaluate_item(
                raw, source, today, active_seen_ids
            )
            if candidate is not None:
                primary_candidates.append(candidate)
            elif exclusion == "below_learning_value":
                below_primary_gate += 1
                reserve, reserve_exclusion, _reserve_detail = evaluate_reserve_item(
                    raw, source, today, active_seen_ids
                )
                if reserve is not None:
                    reserve_candidates.append(reserve)
                elif reserve_exclusion:
                    exclusions[reserve_exclusion] = (
                        exclusions.get(reserve_exclusion, 0) + 1
                    )
            elif exclusion:
                exclusions[exclusion] = exclusions.get(exclusion, 0) + 1
        evaluated_by_source[key] = [*primary_candidates, *reserve_candidates]
        _log_exclusion_summary(
            source["name"], len(raw_by_source[key]), exclusions, primary_candidates
        )
        if below_primary_gate:
            logger.info(
                "%s 主选门槛未过 %d 条，其中 %d 条进入同源补位池。",
                source["name"],
                below_primary_gate,
                len(reserve_candidates),
            )

    all_candidates = [
        candidate
        for source in SOURCES
        for candidate in evaluated_by_source[source["key"]]
    ]
    deduped = dedupe_candidates(all_candidates)
    deduped_by_source: dict[str, list[dict[str, Any]]] = {
        source["key"]: [] for source in SOURCES
    }
    for candidate in deduped:
        deduped_by_source[candidate["_source_key"]].append(candidate)

    sources_payload: list[dict[str, Any]] = []
    updated_seen = dict(active_seen)
    # 重算当天这一期时，早些时候推荐过的文章仍保留冷却，避免被替换后又立刻回炉。
    if force_today:
        for article_id, seen_day in earlier_today_seen.items():
            updated_seen.setdefault(article_id, seen_day)
    for source in SOURCES:
        key = source["key"]
        pool = deduped_by_source[key]
        primary_ranked = sorted(
            [candidate for candidate in pool if candidate["_tier"] == "primary"],
            key=_pick_rank,
        )
        reserve_ranked = sorted(
            [candidate for candidate in pool if candidate["_tier"] == "reserve"],
            key=_pick_rank,
        )
        chosen = (primary_ranked + reserve_ranked)[:PICKS_PER_SOURCE]
        primary_chosen = [c for c in chosen if c["_tier"] == "primary"]
        reserve_chosen = [c for c in chosen if c["_tier"] == "reserve"]
        if reserve_chosen:
            logger.info(
                "%s 主选 %d 篇，启用同源补位 %d 篇（同一来源最近 30 天内、未推荐且未被硬排除）。",
                source["name"],
                len(primary_chosen),
                len(reserve_chosen),
            )
        for candidate in chosen:
            updated_seen[candidate["id"]] = today.isoformat()
            tier_label = "补位" if candidate["_tier"] == "reserve" else "主选"
            logger.info(
                "%s 推荐[%s]：%s | 分数=%d | 理由=%s | %s",
                source["name"],
                tier_label,
                candidate["title"],
                candidate["score"],
                candidate["reason"],
                candidate["url"],
            )
        if len(chosen) < PICKS_PER_SOURCE:
            logger.warning(
                "%s 今日符合条件且未推荐的文章不足：%d/%d；不补造内容。",
                source["name"],
                len(chosen),
                PICKS_PER_SOURCE,
            )
        sources_payload.append(
            {
                "key": source["key"],
                "name": source["name"],
                "category_url": source["category_url"],
                "picks": [public_pick(candidate) for candidate in chosen],
            }
        )

    today_payload = {
        "date": today.isoformat(),
        "generated_at": now.isoformat(timespec="seconds"),
        "sources": sources_payload,
    }
    history_payload = update_history(existing_history, today, sources_payload)
    seen_payload = {"ids": dict(sorted(updated_seen.items()))}

    atomic_write_json_files(
        {
            today_path: today_payload,
            history_path: history_payload,
            seen_path: seen_payload,
        }
    )

    total_picks = sum(len(source["picks"]) for source in sources_payload)
    logger.info(
        "写入完成：today.json / history.json（%d 天）/ seen.json（%d 条有效记录），今日共 %d 篇。",
        len(history_payload["items"]),
        len(updated_seen),
        total_picks,
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="抓取 GameLook RSS 与 GameRes 策划栏目，生成每日游戏策划阅读推荐。"
    )
    parser.add_argument(
        "--force-today",
        action="store_true",
        help=(
            "忽略当天已有推荐，按当前规则重算今天这一期；"
            "当天已推荐过的文章仍保留 30 天冷却记录。"
        ),
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    try:
        return run(force_today=args.force_today)
    except Exception:  # noqa: BLE001 - 顶层兜底，确保 CI 得到非零退出码
        logger.exception("脚本异常终止")
        return 1


if __name__ == "__main__":
    sys.exit(main())
