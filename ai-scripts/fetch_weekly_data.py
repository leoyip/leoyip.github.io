#!/usr/bin/env python3
"""
AI 周报深评数据获取器 — 拉取本周 AIHOT 数据，生成 Hexo 深评博文章节。

用法:
    python3 fetch_weekly_data.py              # 拉取本周数据，输出 JSON
    python3 fetch_weekly_data.py --markdown   # 生成 Hexo 博文（自动分析版本）
    python3 fetch_weekly_data.py --json-only  # 仅输出 JSON 到 stdout
"""

import json
import urllib.request
import urllib.parse
import gzip
import sys
import os
import argparse
import re
from datetime import datetime, timedelta, timezone
from collections import Counter, defaultdict

# ── 配置 ──────────────────────────────────────────────
# 注：AIHOT 已迁移到新域名 aihot.news，API 路径由 /api/public/* 改为 /api/v1/*
API_BASE = "https://aihot.news"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
BLOG_POST_DIR = os.path.expanduser("~/MyCode/博客/source/_posts")

# AIHOT 日报 section 标签 → 周报内部 category（与 generate_daily.py 保持一致）
SECTION_CATEGORY_MAP = {
    "模型发布/更新": "ai-models",
    "产品发布/更新": "ai-products",
    "行业动态": "industry",
    "论文研究": "paper",
    "技巧与观点": "tip",
}

# 高权重信源（评分加成）
HIGH_WEIGHT_SOURCES = [
    "OpenAI", "Anthropic", "Google DeepMind", "Google",
    "Meta", "Meta AI", "Microsoft", "NVIDIA",
    "X：Sam Altman", "X：Karpathy",
    "TechCrunch", "The Verge", "Wired", "Ars Technica",
    "MIT Technology Review", "Nature", "Science",
    "X：Logan Kilpatrick", "X：Yann LeCun", "X：Jim Fan",
    "X：Andrew Ng", "Stability AI", "Runway",
]

# 聚类关键词（用于将相似条目归入同一话题）
CLUSTER_TOPICS = {
    "Claude/GPT 旗舰模型竞速": [
        "claude mythos", "claude fable", "gpt-5", "gpt-6",
        "anthropic", "openai", "sota", "旗舰",
    ],
    "视频生成/Sora/可灵": [
        "sora", "kling", "可灵", "gen-3", "gen-4", "runway",
        "video generation", "vidu", "视频生成",
    ],
    "AI Agent/Codex/Cursor": [
        "agent", "codex", "cursor", "智能体", "mcp",
        "function calling", "tool use", "ai coding", "ai编程",
        "devin", "copilot", "windsurf",
    ],
    "多模态/视觉语言模型": [
        "多模态", "multimodal", "vision", "视觉", "vl-",
        "gemini omni", "gpt-4o", "image understanding",
    ],
    "开源模型生态": [
        "llama", "mistral", "qwen", "deepseek", "开源",
        "open source", "huggingface", "yi-",
    ],
    "AI 搜索/Deep Research": [
        "搜索", "search", "perplexity", "deep research",
        "ai search",
    ],
    "文生图/Midjourney/Flux": [
        "midjourney", "flux", "dall-e", "stable diffusion",
        "ideogram", "文生图", "image generation",
    ],
    "机器人/具身智能": [
        "robot", "机器人", "figure", "embodied", "具身",
        "optimus", "physical intelligence",
    ],
    "AI 安全/监管/对齐": [
        "安全", "safety", "对齐", "alignment", "监管",
        "regulation", "policy", "jailbreak", "越狱",
    ],
    "推理/思考模型": [
        "推理", "reasoning", "cot", "thinking", "o1", "o3",
        "deep research", "test-time compute",
    ],
    "语音/Audio AI": [
        "语音", "speech", "tts", "voice", "audio", "suno",
        "elevenlabs", "whisper",
    ],
    "芯片/算力/基础设施": [
        "gpu", "芯片", "h100", "h200", "b200", "nvidia",
        "cuda", "算力", "compute", "tpu", "asic",
    ],
    "AI 医疗/科学": [
        "医疗", "health", "medicine", "protein", "基因",
        "药物", "科学", "alphafold",
    ],
    "长文本/RAG/上下文": [
        "长文本", "context", "rag", "retrieval", "检索增强",
        "1m", "2m", "context window",
    ],
}


def fetch_daily_items(date_str: str) -> list[dict]:
    """从 AIHOT 官方日报端点拉取指定日期的条目（历史区间回补用）

    AIHOT 的 /api/v1/items 只接受 window=24h|7d，不支持自定义历史区间；
    但 /api/v1/dailies/{YYYY-MM-DD} 可按日回溯，故历史周报走这条路径。
    """
    req = urllib.request.Request(f"{API_BASE}/api/v1/dailies/{date_str}", headers={
        "User-Agent": UA,
        "Accept-Encoding": "gzip",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding", "").lower() == "gzip":
            raw = gzip.decompress(raw)
        data = json.loads(raw.decode("utf-8"))

    report = data.get("report") or {}
    items = []
    for section in report.get("sections", []):
        cat = SECTION_CATEGORY_MAP.get(section.get("label"), "industry")
        for it in section.get("items", []):
            items.append({
                "title": it.get("title", "") or "",
                "source": (it.get("source") or {}).get("name", ""),
                "url": (it.get("links") or {}).get("original", ""),
                "summary": it.get("summary", "") or "",
                "category": cat,
                "publishedAt": report.get("date", "") + "T00:00:00Z",
            })
    for fl in report.get("flashes", []):
        items.append({
            "title": fl.get("title", "") or "",
            "source": (fl.get("source") or {}).get("name", ""),
            "url": (fl.get("links") or {}).get("original", ""),
            "summary": fl.get("summary", "") or "",
            "category": "industry",
            "publishedAt": report.get("date", "") + "T00:00:00Z",
        })
    return items


def fetch_range_items(start_date: str, end_date: str) -> list[dict]:
    """按日遍历 dailies 端点，聚合 [start_date, end_date] 区间的全部条目"""
    start = datetime.strptime(start_date, "%Y-%m-%d").date()
    end = datetime.strptime(end_date, "%Y-%m-%d").date()

    all_items = []
    cur = start
    while cur <= end:
        d = cur.strftime("%Y-%m-%d")
        try:
            items = fetch_daily_items(d)
        except Exception as e:
            print(f"   ⚠️ {d} 拉取失败: {e}", file=sys.stderr)
            items = []
        print(f"   {d}: {len(items)} 条", file=sys.stderr)
        all_items.extend(items)
        cur += timedelta(days=1)

    # 去重（同一 id 只保留一条）
    seen = set()
    unique = []
    for it in all_items:
        key = (it.get("title") or "", it.get("url") or "")
        if key in seen:
            continue
        seen.add(key)
        unique.append(it)
    return unique


def fetch_weekly_items(days: int = 7,
                       start_date: str | None = None,
                       end_date: str | None = None) -> list[dict]:
    """拉取条目。

    - 指定 start_date/end_date：走 dailies 端点按日回溯（历史区间）
    - 否则：走 items 端点拉最近 N 天精选（v1 接口，游标分页）
    """
    if start_date and end_date:
        return fetch_range_items(start_date, end_date)

    since = datetime.now(timezone.utc) - timedelta(days=days)
    since_iso = since.strftime("%Y-%m-%dT%H:%M:%SZ")

    all_items = []
    cursor = None
    page = 0

    while True:
        page += 1
        window = f"{days}d"
        url = f"{API_BASE}/api/v1/items?mode=selected&window={window}&limit=100"
        if cursor:
            url += f"&cursor={urllib.parse.quote(cursor)}"

        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            # AIHOT 接口只发压缩内容，必须显式声明 Accept-Encoding（否则返回 406）
            "Accept-Encoding": "gzip",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            data = json.loads(raw.decode("utf-8"))

        batch = data.get("items", [])
        # v1 字段映射
        mapped = []
        for it in batch:
            mapped.append({
                "title": it.get("title", "") or it.get("originalTitle", ""),
                "source": (it.get("source") or {}).get("name", ""),
                "url": (it.get("links") or {}).get("original", ""),
                "summary": it.get("summary", "") or "",
                "category": it.get("category", "industry"),
                "publishedAt": it.get("publishedAt", ""),
                "score": it.get("score", 0),
            })
        all_items.extend(mapped)
        print(f"   第{page}页: {len(mapped)}条 (累计{len(all_items)}条)", file=sys.stderr)

        # 已翻到窗口下界之外（按 publishedAt 倒序），无需继续
        if batch and (batch[-1].get("publishedAt") or "") < since_iso:
            break

        page_info = data.get("page") or {}
        if not page_info.get("hasMore"):
            break
        cursor = page_info.get("nextCursor")
        if not cursor:
            break

    # 时间窗口收窄
    return [it for it in all_items
            if not it.get("publishedAt") or it["publishedAt"] >= since_iso]


def score_item(item: dict) -> int:
    """对条目进行重要性打分"""
    score = 0
    title = (item.get("title") or "").lower()
    source = item.get("source") or ""

    # 信源权重
    for hs in HIGH_WEIGHT_SOURCES:
        if hs.lower() in source.lower():
            score += 3
            break

    # 关键词加分
    important_keywords = [
        "发布", "推出", "开源", "sota", "突破", "首次",
        "announce", "release", "launch", "open source",
        "gpt-5", "gpt-6", "claude", "gemini",
    ]
    for kw in important_keywords:
        if kw in title:
            score += 2

    # 论文加分
    if item.get("category") == "paper":
        score += 1

    return score


def cluster_items(items: list[dict]) -> dict[str, list[dict]]:
    """将条目归入话题聚类"""
    clusters: dict[str, list[dict]] = {topic: [] for topic in CLUSTER_TOPICS}
    unmatched = []

    for item in items:
        title = (item.get("title") or "").lower()
        summary = (item.get("summary") or "").lower()
        text = title + " " + summary

        matched = False
        for topic, keywords in CLUSTER_TOPICS.items():
            if any(kw in text for kw in keywords):
                clusters[topic].append(item)
                matched = True
                break

        if not matched:
            unmatched.append(item)

    # 未匹配的保留为"其他重要动态"
    if unmatched:
        clusters["其他重要动态"] = unmatched

    return clusters


def select_top_topics(
    clusters: dict[str, list[dict]], top_n: int = 5
) -> list[tuple[str, list[dict], int]]:
    """选出最重要的 N 个话题"""
    scored = []
    for topic, items in clusters.items():
        if topic == "其他重要动态":
            continue
        # 综合得分 = 条目数量 × 2 + 总分
        total_score = sum(score_item(it) for it in items)
        composite = len(items) * 2 + total_score
        scored.append((topic, items, composite))

    scored.sort(key=lambda x: -x[2])
    return scored[:top_n]


def format_weekly_md(
    top_topics: list[tuple[str, list[dict], int]],
    all_items: list[dict],
    week_start: str,
    week_end: str,
) -> str:
    """生成周报深评 Markdown"""
    bj = timezone(timedelta(hours=8))
    now = datetime.now(bj)

    # 计算第几周
    start_dt = datetime.strptime(week_start, "%Y-%m-%d")
    week_num = start_dt.isocalendar()[1]
    # 月份以「结束日」为准，保证标题与文件名一致
    end_dt = datetime.strptime(week_end, "%Y-%m-%d")
    # 历史回补时，date 用区间结束日而非今天；否则用当前时间
    is_backfill = (now.strftime("%Y-%m-%d") != week_end)
    stamp = end_dt.strftime("%Y-%m-%d 10:00:00") if is_backfill else now.strftime("%Y-%m-%d %H:%M:%S")
    month = end_dt.month
    year = end_dt.year

    lines = []
    lines.append("---")
    lines.append(f"title: AI 周报深度点评 · {year}年{month}月第{week_num}周")
    lines.append(f"date: {stamp}")
    lines.append("categories: AI周报")
    lines.append("tags:")
    lines.append("  - AI")
    lines.append("  - 人工智能")
    lines.append("  - 周报")
    lines.append("  - 深度分析")
    lines.append("---")
    lines.append("")
    lines.append(f"> 📊 本周（{week_start} - {week_end}）AI 行业深度点评。"
                 f"从 {len(all_items)} 条精选资讯中提炼 {len(top_topics)} 个核心话题，逐一分析。")
    lines.append("")
    lines.append("")

    # ── 本周综述 ──
    lines.append("## 📋 本周综述")
    lines.append("")
    lines.append("> 💬 以下为本周 AI 圈最值得关注的动态概述。AI 将基于话题聚类数据，"
                 "以叙事方式串联本周关键事件，讲清楚来龙去脉和行业影响。")
    lines.append("")
    lines.append("<!-- AI_WRITE: 本周综述（300-500字） -->")
    lines.append("")

    # 简列所有话题
    lines.append("### 本周话题一览")
    lines.append("")
    for i, (topic, items, score) in enumerate(top_topics, 1):
        lines.append(f"{i}. **{topic}** — {len(items)} 条相关资讯")
    lines.append("")
    lines.append("")

    # ── 深度分析 ──
    lines.append("## 🔬 深度分析")
    lines.append("")
    lines.append(f"以下对本周 {len(top_topics)} 个核心话题做逐一深度解析。")
    lines.append("")

    for i, (topic, items, score) in enumerate(top_topics, 1):
        lines.append(f"### {i}. {topic}")
        lines.append("")

        # 相关资讯链接
        lines.append("**相关动态：**")
        lines.append("")
        for item in items[:8]:  # 最多列 8 条
            title = item.get("title", "")
            url = item.get("url", "")
            source = item.get("source", "")
            lines.append(f"- [{title}]({url}) — {source}")
        if len(items) > 8:
            lines.append(f"- *...及其他 {len(items) - 8} 条相关资讯*")
        lines.append("")

        # 深度分析占位
        lines.append("**深度分析：**")
        lines.append("")
        lines.append(f"<!-- AI_WRITE: {topic} 深度分析（500-800字），覆盖："
                     "事件背景 → 技术/商业意义 → 行业影响 → 值得关注的原因 -->")
        lines.append("")
        lines.append("")

    # ── 本周值得关注的其他动态 ──
    lines.append("## 📌 本周值得关注的其他动态")
    lines.append("")

    other_items = []
    covered_titles = set()
    for _, items, _ in top_topics:
        for it in items:
            covered_titles.add(it.get("title", ""))

    for item in all_items:
        if item.get("title", "") not in covered_titles:
            other_items.append(item)

    # 取未覆盖中得分最高的 15 条
    other_items.sort(key=score_item, reverse=True)
    for item in other_items[:15]:
        title = item.get("title", "")
        url = item.get("url", "")
        source = item.get("source", "")
        summary = (item.get("summary") or "").strip()
        if len(summary) > 100:
            summary = summary[:97] + "..."

        lines.append(f"- **{title}** — {source}")
        if summary:
            lines.append(f"  {summary}")
        lines.append(f"  [阅读原文]({url})")
        lines.append("")

    lines.append("")
    lines.append("---")
    lines.append(f"*📡 数据来源：AI HOT (aihot.news) · "
                 f"覆盖时间：{week_start} - {week_end} · "
                 f"生成时间：{stamp} 北京时间*")
    lines.append("")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="AI 周报深评数据获取器")
    parser.add_argument("--days", type=int, default=7, help="覆盖天数，默认 7 天")
    parser.add_argument("--topics", type=int, default=5, help="深度分析话题数，默认 5")
    parser.add_argument("--markdown", action="store_true", help="生成 Hexo 博文（含 AI 占位符）")
    parser.add_argument("--json-only", action="store_true", help="仅输出 JSON 到 stdout")
    parser.add_argument("--start", type=str, default=None,
                        help="历史回补：起始日 YYYY-MM-DD（与 --end 同时使用）")
    parser.add_argument("--end", type=str, default=None,
                        help="历史回补：结束日 YYYY-MM-DD（与 --start 同时使用）")
    parser.add_argument("--out", type=str, default=None,
                        help="输出文件路径（默认写到 source/_posts/）")
    args = parser.parse_args()

    # 计算时间窗口
    now = datetime.now(timezone(timedelta(hours=8)))
    if args.start and args.end:
        week_start = args.start
        week_end = args.end
    else:
        week_start = (now - timedelta(days=args.days)).strftime("%Y-%m-%d")
        week_end = now.strftime("%Y-%m-%d")

    print(f"📡 拉取 {week_start} - {week_end} AI 精选数据...", file=sys.stderr)
    items = fetch_weekly_items(args.days, start_date=args.start, end_date=args.end)
    print(f"   总计: {len(items)} 条精选条目", file=sys.stderr)

    # 聚类
    clusters = cluster_items(items)
    top = select_top_topics(clusters, args.topics)

    # 输出
    if args.json_only:
        result = {
            "week_start": week_start,
            "week_end": week_end,
            "total_items": len(items),
            "top_topics": [
                {
                    "topic": topic,
                    "count": len(topic_items),
                    "score": score,
                    "items": [
                        {
                            "title": it.get("title"),
                            "url": it.get("url"),
                            "source": it.get("source"),
                            "summary": it.get("summary"),
                            "publishedAt": it.get("publishedAt"),
                            "category": it.get("category"),
                        }
                        for it in topic_items[:10]
                    ],
                }
                for topic, topic_items, score in top
            ],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.markdown:
        md = format_weekly_md(top, items, week_start, week_end)

        week_num = datetime.strptime(week_start, "%Y-%m-%d").isocalendar()[1]
        end_dt = datetime.strptime(week_end, "%Y-%m-%d")
        # 历史回补用区间结束日定年月，保证文件名与标题指向该周
        filename = f"AI-周报深评-{end_dt.year}-{end_dt.month:02d}-第{week_num}周.md"
        filepath = args.out or os.path.join(BLOG_POST_DIR, filename)

        os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(md)

        print(f"\n✅ 周报深评草稿已生成: {filepath}", file=sys.stderr)
        print(f"   包含 {len(top)} 个深度分析话题 + 综述框架", file=sys.stderr)
        print(f"   请编辑文件中的 <!-- AI_WRITE: ... --> 占位符完成分析", file=sys.stderr)
    else:
        # 默认输出摘要
        print(f"\n📊 周报数据摘要 ({week_start} - {week_end})", file=sys.stderr)
        print(f"   总条目: {len(items)}", file=sys.stderr)
        print(f"\n   TOP {args.topics} 话题:", file=sys.stderr)
        for i, (topic, topic_items, score) in enumerate(top, 1):
            print(f"   {i}. {topic} ({len(topic_items)}条, 得分{score})", file=sys.stderr)
            for it in topic_items[:3]:
                print(f"      - {it.get('title', '')[:50]}...", file=sys.stderr)


if __name__ == "__main__":
    main()
