"""调用 DeepSeek API 生成数据驱动的音乐风格分析"""
import json, os, requests

API_URL = "https://api.deepseek.com/chat/completions"
API_KEY = os.environ["DEEPSEEK_API_KEY"]


def _compute_insights(analysis: dict) -> list[str]:
    """从原始数据计算统计结论"""
    insights = []
    total = analysis.get("total_songs", 1)
    langs = analysis.get("languages", {}).get("distribution", {})
    artists = analysis.get("artists", {})
    ac = artists.get("total_unique_artists", 1)
    genres = analysis.get("genres", {}).get("distribution", {})
    td = analysis.get("time_distribution", {})
    vs = analysis.get("version_summary", {})

    for lang, cnt in langs.items():
        pct = cnt / total * 100
        if lang == "日语" and pct > 40:
            insights.append(f"日语占比{pct:.0f}%，以日系音乐为主")
        elif lang == "英语" and pct > 50:
            insights.append(f"英语占比{pct:.0f}%，国际曲库为主")
        elif lang == "华语" and pct > 70:
            insights.append(f"华语占比{pct:.0f}%，华语核心听众")

    ratio = total / max(ac, 1)
    if ratio < 1.3:
        insights.append(f"平均每位艺人{ratio:.1f}首，收藏分散，探索型")
    elif ratio > 4:
        insights.append(f"平均每位艺人{ratio:.1f}首，收藏集中，高忠诚度")

    if genres:
        top_genre = max(genres, key=genres.get)
        top_pct = genres[top_genre] / total * 100
        if top_pct > 30:
            insights.append(f"曲风集中于「{top_genre}」（{top_pct:.0f}%），深度垂直")
        elif top_pct < 12:
            insights.append(f"曲风分散，首位「{top_genre}」仅{top_pct:.0f}%，广度优先")

    slots = td.get("time_slots", {})
    night = slots.get("深夜(0-6点)", 0)
    evening = slots.get("晚上(18-24点)", 0)
    if night > 30:
        insights.append(f"凌晨时段{night}首，深夜活跃")
    if evening + night > total * 0.6:
        insights.append(f"晚间时段占比{(evening+night)/total*100:.0f}%，日间收藏量低")

    yearly = td.get("yearly", {})
    if yearly:
        sorted_years = sorted((int(y), c) for y, c in yearly.items() if y.isdigit() and c > 10)
        if len(sorted_years) >= 2:
            max_year, max_cnt = max(sorted_years, key=lambda x: x[1])
            prev_years = [(y, c) for y, c in sorted_years if y < max_year]
            if prev_years:
                prev_avg = sum(c for _, c in prev_years) / len(prev_years)
                if max_cnt > prev_avg * 2:
                    insights.append(f"{max_year}年{max_cnt}首，为往年均值的{max_cnt/prev_avg:.1f}倍，收藏量激增")
            first_year = sorted_years[0][0]
            last_year = sorted_years[-1][0]
            if last_year - first_year >= 4:
                insights.append(f"时间跨度{last_year-first_year}年")

    mv = vs.get("multi_version_count", 0)
    if mv >= 5:
        insights.append(f"{mv}首存在多个版本（Remix/Live/Cover），版本收集倾向")

    avg_min = analysis.get("duration", {}).get("average_seconds", 0) / 60
    if avg_min > 5:
        insights.append(f"平均{avg_min:.1f}分钟，偏好长曲")
    elif avg_min < 3.5:
        insights.append(f"平均{avg_min:.1f}分钟，偏好短曲")

    return insights


def generate_review(analysis: dict, persona: dict = None, pl_name: str = "",
                    unclassified_count: int = 0, unclassified_samples: list = None) -> str:
    """生成纯数据驱动的音乐风格分析。persona 参数保留兼容，已不再使用。"""

    total = analysis.get("total_songs", 0)
    artists = analysis.get("artists", {})
    langs = analysis.get("languages", {}).get("distribution", {})
    domains = analysis.get("domains", {})
    styles = analysis.get("styles", {})
    dur = analysis.get("duration", {})
    td = analysis.get("time_distribution", {})
    outliers = analysis.get("outliers", [])
    vs = analysis.get("version_summary", {})

    insights = _compute_insights(analysis)
    insights_str = "\n".join(f"- {ins}" for ins in insights) if insights else "无"

    top = artists.get("top_artists", [])[:10]
    top_str = "、".join(f"{a['name']}({a['count']})" for a in top)
    lang_str = "、".join(f"{k}:{v}" for k, v in list(langs.items())[:5])
    domain_str = "、".join(f"{k}:{v}" for k, v in list(domains.items())[:10]) if domains else "无"
    style_str = "、".join(f"{k}:{v}" for k, v in list(styles.items())[:10]) if styles else "无"
    ac = artists.get("total_unique_artists", 0)

    slots = td.get("time_slots", {})
    peak_slot = max(slots, key=slots.get) if slots else "-"
    peak_month = td.get("peak_month", {})
    peak_year = td.get("peak_year", {})

    yearly = td.get("yearly", {})
    year_lines = [f"{y}年:{c}首" for y, c in sorted(yearly.items()) if y.isdigit()]
    year_str = " | ".join(year_lines) if year_lines else "无"

    monthly = td.get("monthly", {})
    top3_months = sorted(monthly.items(), key=lambda x: x[1], reverse=True)[:3]
    month_str = "、".join(f"{m}({c})" for m, c in top3_months) if top3_months else "无"

    tl = td.get("timeline", [])
    first_song = f"《{tl[0].get('name','?')}》-{tl[0].get('artist','?')}" if tl else "-"

    outlier_str = ""
    if outliers:
        real = [o for o in outliers if o.get("score", 0) >= 30][:3]
        if real:
            outlier_str = "；".join(f"《{o['song']['name']}》({o['song']['artist']})" for o in real)

    ver_str = f"{vs['multi_version_count']}首存在多个版本" if vs.get("multi_version_count") else ""

    data_block = f"""总曲目: {total} | 艺人总数: {ac} | 平均时长: {dur.get('average_minutes', '-')}
TOP10艺人: {top_str}
语言分布: {lang_str}
听歌领域: {domain_str}
音乐风格: {style_str}
年度分布: {year_str}
收藏高峰月: {month_str}
主要时段: {peak_slot} | 时段分布: {slots}
{peak_year.get('year','-')}年收藏最多({peak_year.get('count',0)}首) | 最早收藏: {first_song}"""
    if outlier_str:
        data_block += f"\n离群歌曲: {outlier_str}"
    if ver_str:
        data_block += f"\n版本数据: {ver_str}"

    game_hints = analysis.get("game_hints", "")
    if game_hints:
        data_block += f"\n游戏关联: {game_hints}"

    # 曲目样例
    genre_examples = analysis.get("genre_examples", {})
    examples_str = ""
    if genre_examples:
        lines = []
        for g, songs in genre_examples.items():
            if songs:
                s = "、".join(f"《{s['name']}》({s['artist']})" for s in songs[:2])
                lines.append(f"{g}: {s}")
        if lines:
            examples_str = "\n曲目样例:\n" + "\n".join(lines)

    unknown_block = ""
    if unclassified_count and unclassified_count > 0:
        unknown_block = f"\n未归类: {unclassified_count}首 ({unclassified_count/max(total,1)*100:.1f}%)"
        if unclassified_samples:
            samples_str = "；".join(f"《{s.get('name','?')}》-{s.get('artist','?')}" for s in unclassified_samples[:5])
            unknown_block += f"\n未归类示例: {samples_str}"

    prompt = f"""分析以下音乐收藏数据。你不是在写报告，是在帮人回溯一段听歌轨迹。

要求:
- 自然地按时间线推进，哪个时期集中收听了什么类型，风格如何演变。不需要开场白，从第一个有意义的发现直接开始写
- 在介绍每种主要曲风时，描述其配器、节奏、结构特征和通常的情绪氛围。引用该收藏中属于该风格的曲目作为例子。不要把曲风介绍写成带编号的条目，让风格描述自然融入时间线叙述中
- 在相关处给出1-2首推荐曲目（歌名+艺人+推荐理由，与该收藏已有曲风或艺人关联）
- 能从艺人/厂牌识别出具体游戏或圈子时，直接指出
- 收藏量突发增长的月份、与整体风格差异显著的歌曲——指出它们的特点即可
- 不推测职业、年龄、情感等私人信息
- 不使用第二人称。用"该收藏""歌单数据显示""收藏者"替代
- 不用任何序号标题（一、二、或##标题）。段落之间用自然过渡
- 禁止: 鸡汤词汇、拟人、比喻、调侃、感叹、报告式开场白
- 700-1000字

{insights_str}

{data_block}{examples_str}{unknown_block}"""

    try:
        resp = requests.post(
            API_URL,
            headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
            json={"model": "deepseek-chat", "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.6, "max_tokens": 1800},
            timeout=60,
        )
        if resp.status_code == 200:
            data = resp.json()
            choices = data.get("choices", [])
            if choices:
                return choices[0]["message"]["content"]
        print(f"[AI] API error: {resp.status_code} {resp.text[:200]}")
    except Exception as e:
        print(f"[AI] 调用失败: {e}")

    return ""
