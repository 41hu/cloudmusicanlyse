"""调用 DeepSeek API 生成真正的 AI 锐评，彻底告别模板"""

import json, os, requests


API_URL = "https://api.deepseek.com/chat/completions"
API_KEY = os.environ["DEEPSEEK_API_KEY"]  # 必须设置环境变量


def _compute_insights(analysis: dict) -> list[str]:
    """从原始数据计算对比性洞察，给模型提供写作角度而非让其脑补"""
    insights = []
    total = analysis.get("total_songs", 1)
    langs = analysis.get("languages", {}).get("distribution", {})
    artists = analysis.get("artists", {})
    ac = artists.get("total_unique_artists", 1)
    genres = analysis.get("genres", {}).get("distribution", {})
    td = analysis.get("time_distribution", {})
    vs = analysis.get("version_summary", {})

    # 语言集中度
    for lang, cnt in langs.items():
        pct = cnt / total * 100
        if lang == "日语" and pct > 40:
            insights.append(f"日语占比{pct:.0f}%，远超华语用户平均水平，日系听众无疑")
        elif lang == "英语" and pct > 50:
            insights.append(f"英语占比过半（{pct:.0f}%），远超一般的国际听歌习惯")
        elif lang == "华语" and pct > 70:
            insights.append(f"华语占了七成以上，是典型的华语核心听众")

    # 艺人忠诚度
    ratio = total / max(ac, 1)
    if ratio < 1.3:
        insights.append(f"平均每位艺人只收藏{ratio:.1f}首——重度探索型，广撒网不深追")
    elif ratio > 4:
        insights.append(f"平均每位艺人收藏{ratio:.1f}首——对喜欢的艺人高度忠诚，反复听不腻")

    # 曲风集中度
    if genres:
        top_genre = max(genres, key=genres.get)
        top_pct = genres[top_genre] / total * 100
        if top_pct > 30:
            insights.append(f"曲风高度集中于「{top_genre}」（{top_pct:.0f}%），属于深度垂直型听众")
        elif top_pct < 12:
            insights.append(f"曲风极其分散，首位「{top_genre}」仅{top_pct:.0f}%，典型的杂食动物")

    # 时间特征
    slots = td.get("time_slots", {})
    night = slots.get("深夜(0-6点)", 0)
    evening = slots.get("晚上(18-24点)", 0)
    if night > 30:
        insights.append(f"凌晨收藏{night}首，深夜听歌是你的常态，夜猫子属性拉满")
    if evening + night > total * 0.6:
        insights.append(f"六成以上在晚上/深夜收藏，工作时间几乎不听歌——可能是学生或自由职业者")

    # 爆发年
    yearly = td.get("yearly", {})
    if yearly:
        sorted_years = sorted((int(y), c) for y, c in yearly.items() if y.isdigit() and c > 10)
        if len(sorted_years) >= 2:
            max_year, max_cnt = max(sorted_years, key=lambda x: x[1])
            prev_years = [(y, c) for y, c in sorted_years if y < max_year]
            if prev_years:
                prev_avg = sum(c for _, c in prev_years) / len(prev_years)
                if max_cnt > prev_avg * 2:
                    insights.append(f"{max_year}年收藏{max_cnt}首，是往年平均的{max_cnt/prev_avg:.1f}倍——这一年发生了什么")
            if len(sorted_years) > 1 and sorted_years[-1][0] == max_year:
                pass  # 最新年份爆发是常见的
            first_year, first_cnt = sorted_years[0]
            last_year, _ = sorted_years[-1]
            if last_year - first_year >= 4:
                insights.append(f"跨度{last_year-first_year}年，是老听众了")

    # 多版本
    mv = vs.get("multi_version_count", 0)
    if mv >= 5:
        insights.append(f"{mv}首歌收藏了多个版本（Remix/Live/Cover等），不是随便听听的人")

    # 平均时长
    avg_min = analysis.get("duration", {}).get("average_seconds", 0) / 60
    if avg_min > 5:
        insights.append(f"平均时长{avg_min:.1f}分钟，偏好长曲，不吃快餐神曲")
    elif avg_min < 3.5:
        insights.append(f"平均仅{avg_min:.1f}分钟，短小精悍型听众，不拖泥带水")

    return insights


def generate_review(analysis: dict, persona: dict, pl_name: str = "",
                    unclassified_count: int = 0, unclassified_samples: list = None) -> str:
    """调用 DeepSeek 生成个性化锐评，失败时返回空字符串。"""

    total = analysis.get("total_songs", 0)
    artists = analysis.get("artists", {})
    langs = analysis.get("languages", {}).get("distribution", {})
    genres = analysis.get("genres", {}).get("distribution", {})
    dur = analysis.get("duration", {})
    td = analysis.get("time_distribution", {})
    outliers = analysis.get("outliers", [])
    vs = analysis.get("version_summary", {})

    # 数据洞察（先算好，不让模型脑补）
    insights = _compute_insights(analysis)
    insights_str = "\n".join(f"· {ins}" for ins in insights) if insights else "无特殊洞察"

    # 原始数据
    pl_hint = ''
    if pl_name:
        pl_hint = f'歌单: {pl_name}'
        if '喜欢的音乐' in pl_name:
            pl_hint += '（这是用户的红心歌单，不要逐字解读歌单名）'
        pl_hint += '\n'
    top = artists.get("top_artists", [])[:10]
    top_str = "、".join(f"{a['name']}({a['count']}首)" for a in top)
    lang_str = "、".join(f"{k}:{v}" for k, v in list(langs.items())[:5])
    domains = analysis.get("domains", {})
    styles = analysis.get("styles", {})
    domain_str = "、".join(f"{k}:{v}" for k, v in list(domains.items())[:10]) if domains else "无"
    style_str = "、".join(f"{k}:{v}" for k, v in list(styles.items())[:10]) if styles else "无"
    ac = artists.get("total_unique_artists", 0)

    slots = td.get("time_slots", {})
    peak_slot = max(slots, key=slots.get) if slots else "?"
    peak_month = td.get("peak_month", {})
    peak_year = td.get("peak_year", {})

    yearly = td.get("yearly", {})
    year_lines = []
    for y, c in sorted(yearly.items()):
        if y.isdigit():
            year_lines.append(f"{y}年:{c}首")
    year_str = " | ".join(year_lines) if year_lines else "无"

    monthly = td.get("monthly", {})
    top3_months = sorted(monthly.items(), key=lambda x: x[1], reverse=True)[:3]
    month_str = "、".join(f"{m}({c}首)" for m, c in top3_months) if top3_months else "无"

    tl = td.get("timeline", [])
    first_song = ""
    if tl:
        f = tl[0]
        first_song = f"《{f.get('name', '?')}》- {f.get('artist', '?')}"

    outlier_str = ""
    if outliers:
        real = [o for o in outliers if o.get("score", 0) >= 30][:3]
        if real:
            outlier_str = "；".join(f"《{o['song']['name']}》({o['song']['artist']})" for o in real)

    ver_str = ""
    if vs.get("multi_version_count"):
        ver_str = f"{vs['multi_version_count']} 首歌有多个版本"

    data_block = f"""{pl_hint}共{total}首 | {ac}位歌手 | 平均{dur.get('average_minutes', '?')} | TOP10: {top_str}
语言: {lang_str}
听歌领域: {domain_str}
音乐风格: {style_str}
年度: {year_str}
高峰月: {month_str}
最爱时段: {peak_slot} | 时段分布: {slots}
{peak_year.get('year', '?')}年是爆发之年({peak_year.get('count', 0)}首) | 第一首: {first_song}"""
    if outlier_str:
        data_block += f"\n歌单异类: {outlier_str}"
    if ver_str:
        data_block += f"\n{ver_str}"

    game_hints = analysis.get("game_hints", "")
    if game_hints:
        data_block += f"\n游戏推测: {game_hints}"

    unknown_block = ""
    if unclassified_count and unclassified_count > 0:
        unknown_block = f"\n未归类歌曲: {unclassified_count}首（占比{unclassified_count/max(total,1)*100:.1f}%）"
        if unclassified_samples:
            samples_str = "；".join(
                f"《{s.get('name','?')}》-{s.get('artist','?')}"
                for s in unclassified_samples[:5]
            )
            unknown_block += f"\n未归类样例: {samples_str}"

    prompt = f"""{persona['system_prompt']}

以下是一份听歌数据分析。注意：「数据洞察」是系统根据数据计算的事实结论，请直接引用。严禁编造数据中不存在的因果关系（如"你换了工作""你失恋了"）。

【数据洞察】
{insights_str}

【原始数据】
{data_block}{unknown_block}

【写作要求】
1. 叙事结构由你的角色风格决定，不要套用固定格式。每次的开场方式可以不同
2. 只引用「数据洞察」和「原始数据」中的数字/名字
3. [推断身份]：这是报告的亮点。大胆地从数据推断用户的身份和习惯——厂牌→游戏玩家，凌晨听歌→夜猫子，艺人极端分散→探索型人格，多版本收藏→收集癖。但要基于数据里有迹可循的线索，不要编造"失恋""换工作""考试压力大"等私人事件
4. 推荐2-3首歌，必须是歌单里没有的，理由关联歌单里已有的歌手/曲风
5. 600-900字，Markdown，不要用表格。禁止"首先/其次/最后/第一/第二"等序号化表达
6. 如果存在未归类歌曲，正面提及：这是品味独特的信号，不是数据缺失"""

    try:
        resp = requests.post(
            API_URL,
            headers={
                "Authorization": f"Bearer {API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": "deepseek-chat",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.8,
                "max_tokens": 2048,
            },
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
