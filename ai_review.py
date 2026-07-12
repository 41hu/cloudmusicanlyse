"""
AI锐评生成模块
支持多Persona切换、离群点检测
"""

import json
from typing import Optional

from personas import get_persona, list_personas


def generate_review_prompt(analysis: dict, style: str = "sarcastic",
                           outliers: list[dict] = None) -> str:
    """生成锐评prompt"""
    persona = get_persona(style, analysis)
    total = analysis.get("total_songs", 0)
    artists = analysis.get("artists", {})
    languages = analysis.get("languages", {})
    duration = analysis.get("duration", {})
    time_dist = analysis.get("time_distribution", {})

    top_artists = artists.get("top_artists", [])[:15]
    top_artists_str = "\n".join(
        f"  {i+1}. {a['name']} — {a['count']} 首"
        for i, a in enumerate(top_artists)
    )

    lang_str = "\n".join(
        f"  {lang}: {count} 首"
        for lang, count in languages.get("distribution", {}).items()
    )

    duration_str = (
        f"平均时长: {duration.get('average_minutes', 'N/A')}\n"
        f"最短/最长: {duration.get('shortest', 'N/A')}s / {duration.get('longest', 'N/A')}s"
    )

    # 时间线
    timeline_str = ""
    if time_dist.get("has_timeline"):
        peak_year = time_dist.get("peak_year", {})
        peak_month = time_dist.get("peak_month", {})
        peak_slot = time_dist.get("peak_slot", "N/A")
        time_slots = time_dist.get("time_slots", {})
        slots_str = "\n".join(f"  {k}: {v}首" for k, v in time_slots.items())
        timeline_str = f"""
## 收藏时间分析
- 收录高峰期: {peak_year.get('year', 'N/A')}年 ({peak_year.get('count', 0)}首)
- 最活跃月份: {peak_month.get('month', 'N/A')} ({peak_month.get('count', 0)}首)
- 最爱点红心的时段: {peak_slot}
- 时段分布:
{slots_str}
"""

    # 离群点（黑历史）
    outlier_str = ""
    if outliers:
        items = []
        for i, o in enumerate(outliers[:10]):
            s = o["song"]
            items.append(
                f"  {i+1}. 《{s['name']}》- {s['artist']} "
                f"(离群分: {o['score']})\n"
                f"     原因: {'; '.join(o['reasons'])}"
            )
        outlier_str = "\n## 歌单中的[黑历史]（离群点检测）\n" + "\n".join(items) + "\n"

    # 曲风分布
    genres = analysis.get("genres", {})
    genre_str = ""
    if genres.get("distribution"):
        top_genres = list(genres.get("distribution", {}).items())[:15]
        genre_str = "\n## 曲风分布\n" + "\n".join(
            f"  {s}: {c} 首" for s, c in top_genres
        ) + "\n"

    # 版本信息
    versions = analysis.get("versions", [])
    version_str = ""
    if versions:
        summary = analysis.get("version_summary", {})
        version_str = f"\n## 重复收歌分析\n- 基础歌曲数: {summary.get('total_base_songs', '?')}\n- 收了多个版本的歌: {summary.get('multi_version_count', 0)} 首\n"
        for v in versions[:8]:
            types = ", ".join(f"{t}({c})" for t, c in v["versions"].items())
            version_str += f"- 《{v['base_name']}》×{v['count']}: {types}\n"
        version_str += "\n"

    prompt = f"""{persona['system_prompt']}

请基于以下网易云音乐红心歌单数据，以「{persona['name']}」的角色写一份个性化分析报告。

## 数据概览
- 红心歌曲总数: {total} 首
- 涉及歌手数: {artists.get('total_unique_artists', 'N/A')} 位
- 涉及专辑数: {analysis.get('albums', {}).get('total_unique_albums', 'N/A')} 张

## 歌手偏好 TOP15
{top_artists_str}

## 语言分布
{lang_str}
{genre_str}

## 歌曲时长
{duration_str}
{timeline_str}
{outlier_str}
{version_str}
## 要求

请根据以上数据自由撰写一份个性化分析报告。**不要按固定模板填**——根据数据中最突出的特征来决定你要重点写什么。

核心原则：
- **独立分析**：每一份报告都是独立的，绝对不要提及或对比其他用户的数据
- 数据本身会告诉你什么最值得写：如果语言分布极端集中，那就深挖这个；如果时间线有戏剧性波动，那就重点讲故事；如果离群点特别有趣，那就围绕它们展开
- 篇幅分配要与数据显著性成正比：没什么好说的部分可以一笔带过甚至省略
- 保持你的角色风格，但结构应该是**自然流动的叙事**，不是填空题
- 如果某些常规角度对这位用户来说毫无亮点，直接跳过

参考角度（不必全写，选最相关的）：
- 品味定位、代表性歌手、性格推断、社交观感、建议、时间线、离群点

请用Markdown格式输出。总字数800-1200字。"""

    return prompt


def format_ai_review(review_text: str, analysis: dict, style: str = "sarcastic") -> str:
    """格式化AI锐评为完整报告"""
    persona = get_persona(style, analysis)
    total = analysis.get("total_songs", 0)
    top_artists = analysis.get("artists", {}).get("top_artists", [])[:5]
    lang_dist = analysis.get("languages", {}).get("distribution", {})

    top_artists_str = "、".join(a["name"] for a in top_artists)
    lang_summary = " > ".join(
        f"{lang}({count}首)" for lang, count in list(lang_dist.items())[:5]
    )

    header = f"""# 🎵 网易云红心歌单 AI 锐评报告

> 🎭 评委: {persona['name']}
> 数据来源: 网易云音乐「我喜欢的音乐」
> 分析曲目: {total} 首
> 口味速览: {top_artists_str}
> 语言构成: {lang_summary}

---

"""

    return header + review_text


def save_review(review_md: str, uid: str = ""):
    """保存锐评报告"""
    from pathlib import Path
    out = Path("output") / uid if uid else Path("output")
    out.mkdir(parents=True, exist_ok=True)
    filepath = out / "ai_review.md"
    filepath.write_text(review_md, encoding="utf-8")
    print(f"\n锐评报告已保存到 {filepath}")
    return filepath
