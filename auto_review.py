"""自动锐评——保留原版风格的品味诊断+TOP5点评+社交形象+改进建议，叠加深度时间线"""

from datetime import datetime


def generate(analysis: dict) -> str:
    total = analysis.get("total_songs", 0)
    artists = analysis.get("artists", {})
    langs = analysis.get("languages", {}).get("distribution", {})
    genres = analysis.get("genres", {}).get("distribution", {})
    dur = analysis.get("duration", {})
    td = analysis.get("time_distribution", {})
    outliers = analysis.get("outliers", [])
    vs = analysis.get("version_summary", {})
    versions = analysis.get("versions", [])

    top = artists.get("top_artists", [])
    artist_count = artists.get("total_unique_artists", 0)
    avg_per = total / max(artist_count, 1)

    top_lang = max(langs, key=langs.get) if langs else "?"
    slots = td.get("time_slots", {})
    peak_slot = max(slots, key=slots.get) if slots else "?"
    night_ratio = slots.get("深夜(0-6点)", 0) / max(td.get("total_with_time", 1), 1)
    afternoon_ratio = slots.get("下午(12-18点)", 0) / max(td.get("total_with_time", 1), 1)
    evening_ratio = slots.get("晚上(18-24点)", 0) / max(td.get("total_with_time", 1), 1)

    sections = []

    # === 1. 品味诊断 ===
    sections.append("## 1. 品味诊断\n")
    label = _build_label(top, langs, genres, total, avg_per, night_ratio, artist_count)
    sections.append(f"**标签：{label}**\n")
    sections.append(_diagnosis_body(total, artist_count, avg_per, top, langs, genres, dur))

    # === 2. TOP5 逐一点评 ===
    sections.append("---\n\n## 2. TOP5 歌手逐一点评\n")
    sections.append(_top5_commentary(top[:5], total, langs, night_ratio, peak_slot))

    # === 3. 性格推断 ===
    sections.append("---\n\n## 3. 性格推断\n")
    sections.append(_personality(total, artist_count, avg_per, top_lang, peak_slot, night_ratio, afternoon_ratio, evening_ratio, td))

    # === 4. 社交形象 ===
    sections.append("---\n\n## 4. 社交形象分析\n")
    sections.append(_social_impression(top, langs, genres, total))

    # === 5. 改进建议 ===
    sections.append("---\n\n## 5. 改进建议\n")
    sections.append(_suggestions(top, langs, genres, total))

    # === 6. 时间线（核心扩展） ===
    sections.append("---\n\n## 6. 时间线\n")
    sections.append(_timeline(td, total, night_ratio, afternoon_ratio, evening_ratio, peak_slot))

    # === 7. 猜测 ===
    sections.append("---\n\n## 7. 猜猜你是谁\n")
    sections.append(_guess(top, langs, genres, total))

    # === 8. 试试这些 ===
    sections.append("---\n\n## 8. 试试这些\n")
    sections.append(_recommend(top, langs, genres))

    # 多版本
    if vs.get("multi_version_count"):
        vtxt = "\n---\n\n## 9. 多版本收藏\n\n"
        vtxt += f"你收了 {vs['multi_version_count']} 首歌的多个版本，比想象中更专一。\n"
        if versions:
            top_v = versions[0]
            vtxt += f"\n**最执着**：《{top_v['base_name']}》收了 {top_v['count']} 个版本：\n"
            for s in top_v.get("songs", [])[:5]:
                vtxt += f"- {s['name']} — {s['artist']}\n"
        sections.append(vtxt)

    # 总结
    summary = _summary(top, langs, total, artist_count)
    sections.append(f"\n---\n\n**{summary}**\n")

    return "\n".join(sections)


# === 标签 ===
def _build_label(top, langs, genres, total, avg_per, night_ratio, artist_count):
    tags = []
    top_names = " ".join(a["name"] for a in top[:5])
    if "初音" in top_names or "ミク" in top_names:
        tags.append("V家教徒" if top[0]["count"] >= 30 else "Vocaloid爱好者")
    if "Polyphia" in top_names or "ichika" in top_names:
        tags.append("技术流乐器党")
    if langs.get("日语", 0) > total * 0.5:
        tags.append("精神东京人")
    elif langs.get("英语", 0) > total * 0.5:
        tags.append("国际派")
    if avg_per < 1.2:
        tags.append("广度探索型")
    elif avg_per > 3:
        tags.append("死忠追星族")
    if night_ratio > 0.1:
        tags.append("深夜居民")
    if genres.get("原声带", 0) > 20:
        tags.append("OST收藏家")
    if not tags:
        tags.append("杂食型")
    return " + ".join(tags[:3])


# === 品味诊断正文 ===
def _diagnosis_body(total, ac, avg_per, top, langs, genres, dur):
    top_names = [a["name"] for a in top[:3]]
    lang_str = " > ".join(f"{k}({v})" for k, v in list(langs.items())[:4])
    genre_str = " > ".join(f"{k}({v})" for k, v in list(genres.items())[:5]) if genres else ""

    lines = [f"{total} 首红心、{ac} 位歌手，平均每位 {avg_per:.1f} 首。"]

    if avg_per < 1.2:
        lines.append(f"你不是在追歌手，你是在追某首歌击中你的那个瞬间。{ac} 位歌手只收了 {total} 首——你的音乐忠诚度约等于零，但你的音乐好奇心是满格的。")
    elif avg_per < 2:
        lines.append("广度与深度兼顾——不会死磕一个人，但遇到对味的也会多收几首。")
    else:
        lines.append("你是深度追随者——认准的歌手会认真听完 TA 的全部作品。")

    if top and top[0]["count"] >= 20:
        lines.append(f"{top[0]['name']} 以 {top[0]['count']} 首断层领先，是你的绝对核心。")

    if genre_str:
        lines.append(f"\n曲风倾向：{genre_str}。")

    if dur:
        avg_m = dur.get("average_minutes", "?")
        longest = dur.get("longest", 0)
        lines.append(f"时长：平均 {avg_m}，最长 {int(longest/60)} 分钟。")
    return "\n".join(lines) + "\n"


# === TOP5 点评 ===
_ARTIST_KNOWLEDGE = {
    "初音ミク": "给虚拟歌姬点了这么多红心，现实中你可能连微信消息都不回。Miku 不会背叛你，但她也永远不会真实存在",
    "miku": "给虚拟歌姬点了这么多红心，现实中你可能连微信消息都不回",
    "Mili": "从诡异摇篮曲到钢琴叙事诗，品味在文艺和精神污染之间反复横跳。Mili 粉丝的共同点：觉得自己很有品味——而且确实如此",
    "HIMEHINA": "Vtuber 组合，V圈属性坐实。你大概同时推着五六个 V，每个月的会员费够吃好几顿好的",
    "椎名林檎": "在一众虚拟歌姬中突然出现真实的日本天后，这是歌单里唯一可能在星巴克被认出来的名字。听椎名林檎的人都觉得自己比听流行的高级——他们确实是对的",
    "YOASOBI": "令和时代的 J-pop 顶流，把小说变成歌的魔法师。你对他们上瘾说明你不仅听旋律，还在意歌词背后的故事",
    "ずっと真夜中でいいのに。": "[真夜中]就是你的主题曲。白天苟活，晚上复活",
    "DECO": "V家御用P主，你的歌单里有 DECO*27 说明你对 Vocaloid 文化的理解已经深入编曲层面",
    "ヨルシカ": "夏天、吉他、少年感。你的歌单里有ヨルシカ，说明你内心那个穿着校服的自己还没完全长大",
    "Polyphia": "前卫器乐摇滚的天花板。在中文平台给一个美国 math rock 乐队点这么多红心，你不是在听歌，你是在练吉他——或者至少想练",
    "ichika": "吉他鬼才。你大概率在 YouTube 上关注了他，并且尝试过模仿他的 tapping——然后失败了",
    "塞壬唱片": "方舟的 OST 厂牌。你不只是在打明日方舟，你是真的在认真听它的音乐",
    "HOYO-MiX": "原神音乐团队。你大概每个国家的战斗曲都按过红心",
    "C418": "Minecraft 的配乐大师。你不仅在方块世界里盖房子，还在那个空旷的世界里找到了自己的平静",
    "Minecraft": "你在 Minecraft 的像素世界里找到了真实世界没有的宁静",
    "Ado": "从うっせぇわ到唱到全世界，你的歌单有 Ado 说明你喜欢的是那种把情绪吼出来的痛快",
    "Snail's House": "kawaii future bass 的代表，你的歌单里有这个说明你内心有柔软到可以捏出水的角落",
    "牛尾憲輔": "《声の形》《映像研》的配乐大师，你的品味在技术流和情感流之间找到了平衡",
    "春野": "日系 lo-fi 制作人。在 ichika 和 Polyphia 的高速 riff 之外，你还需要春野来降速",
}


def _top5_commentary(top5, total, langs, night_ratio, peak_slot):
    lines = []
    for i, a in enumerate(top5):
        name = a["name"]
        cnt = a["count"]
        # 查知识库
        desc = ""
        for kw, text in _ARTIST_KNOWLEDGE.items():
            if kw.lower() in name.lower():
                desc = text
                break
        if not desc:
            if cnt >= 20:
                desc = f"断层第一，{cnt} 首说明 TA 在你歌单里无可替代"
            elif cnt >= 10:
                desc = f"你愿意花时间深入了解 TA 的作品"
            elif cnt >= 5:
                desc = f"稳定出没于你的播放列表"
            else:
                desc = f"虽然数量不多但每次都精准踩中你的点"
        lines.append(f"- **{name} ({cnt}首)**：{desc}。")
    return "\n".join(lines) + "\n"


# === 性格推断 ===
def _personality(total, ac, avg_per, top_lang, peak_slot, night, afternoon, evening, td):
    parts = []

    if avg_per < 1.2:
        parts.append(f"广度探索型——{ac} 位歌手 {total} 首歌，你更在乎某首歌在某个时刻击中了你，而不是这个歌手是不是大佬")
    elif avg_per > 3:
        parts.append("深度追星型——认准一个歌手就会认真听完")

    if night > 0.1:
        parts.append("深夜占比不低——[再听一首就睡]是你的经典谎言，凌晨的歌单才是真实的你")
    if afternoon > 0.3:
        parts.append("午后是认真聆听的黄金时间，不是背景音乐")
    elif evening > 0.4:
        parts.append("傍晚到深夜才是属于你的时间")

    peak_month = td.get("peak_month", {})
    peak_year = td.get("peak_year", {})
    if peak_year:
        parts.append(f"{peak_year.get('year', '?')} 年是你的爆发之年（{peak_year.get('count', 0)} 首），那一年音乐在你生活里的分量特别重")

    monthly = td.get("monthly", {})
    if monthly:
        night_months = 0
        for m, c in monthly.items():
            mn = int(m.split("-")[1]) if "-" in m and m.split("-")[1].isdigit() else 0
            if mn in (6, 7, 8) and c > 30:
                night_months += 1
        if night_months >= 2:
            parts.append("暑假是你的音乐高产期——放假 = 自由 = 大量听歌")

    return "\n".join(parts) + "\n"


# === 社交形象 ===
def _social_impression(top, langs, genres, total):
    steps = []
    # 按发现顺序构建
    if top:
        steps.append(f"前 5 秒：{top[0]['name']}，哦")
        if len(top) > 1:
            steps.append(f"30 秒后：{top[1]['name']}、{top[2]['name'] if len(top) > 2 else ''}……等等好像不只是随便听听")

    jp_ratio = langs.get("日语", 0) / max(total, 1)
    en_ratio = langs.get("英语", 0) / max(total, 1)
    inst_ratio = genres.get("纯音乐", 0) / max(total, 1) if "纯音乐" in genres else langs.get("纯音乐", 0) / max(total, 1)

    clues = []
    if jp_ratio > 0.5:
        clues.append("日语歌占比过半")
    if en_ratio > 0.3 and jp_ratio > 0.2:
        clues.append("双语切换自如")
    if inst_ratio > 0.1:
        clues.append("纯音乐占比不低——是那种会认真听 OST 的人")
    if len(set(a["name"] for a in top[:3] if "初音" in a["name"] or "ミク" in a["name"] or "DECO" in a["name"])):
        clues.append("Vocaloid 文化深度用户")

    if clues:
        steps.append("1 分钟后：" + "，".join(clues) + "……品味比第一眼看到的复杂得多")

    steps.append("结论：**看起来普普通通，歌单一翻发现这人比想象中有趣得多。**")

    return "如果有人翻你的歌单：\n\n" + "\n\n".join(steps) + "\n"


# === 改进建议 ===
def _suggestions(top, langs, genres, total):
    items = []
    cn_ratio = langs.get("华语", 0) / max(total, 1)
    jp_ratio = langs.get("日语", 0) / max(total, 1)
    en_ratio = langs.get("英语", 0) / max(total, 1)

    if cn_ratio < 0.1 and jp_ratio > 0.5:
        items.append("你的华语歌不到一成——你在中国生活但耳机里是东京。偶尔听听华语独立音乐，比如裘德、吕彦良")
    if en_ratio < 0.1 and jp_ratio > 0.5:
        items.append("英语歌占比很低——跨出日语舒适区，试试 RADWIMPS 的英文专或者 FKJ")
    top_names = " ".join(a["name"] for a in top[:5])
    if "初音" in top_names or "ミク" in top_names:
        items.append(f"你已经有 Miku 了，但 GUMI 和 IA 的经典曲还没收够——V 家不止一种声库可以上头")

    if genres.get("原声带", 0) > 20:
        items.append("你收了不少 OST，试试往纯器乐方向深挖——坂本龙一、菅野洋子、久石让的全集值得一听")

    if not items:
        items.append("你的歌单已经相当平衡，继续保持探索的势头就好")

    return "\n".join(f"{i+1}. {item}" for i, item in enumerate(items[:4])) + "\n"


# === 时间线（核心扩展） ===
def _timeline(td, total, night_ratio, afternoon_ratio, evening_ratio, peak_slot):
    lines = []

    # 时段节奏
    slots = td.get("time_slots", {})
    lines.append(f"**听歌节奏**：最爱在 {peak_slot} 点红心")
    if night_ratio > 0.1:
        lines.append(f"，深夜（0-6点）占 {night_ratio*100:.0f}%——凌晨的歌单最诚实")
    if afternoon_ratio > 0.3:
        lines.append(f"，午后是认真聆听的时间")
    elif evening_ratio > 0.4:
        lines.append(f"，傍晚到深夜是属于自己的时间")
    lines.append("。\n")

    # 年度
    yearly = td.get("yearly", {})
    if yearly:
        years_int = sorted([(int(y), c) for y, c in yearly.items() if y.isdigit()])
        if years_int:
            max_year, max_count = max(years_int, key=lambda x: x[1])
            first_year = years_int[0][0]
            last_year = years_int[-1][0]
            lines.append(f"**编年史**：{first_year}-{last_year}，{last_year - first_year} 年时光。")

            for yr, cnt in years_int:
                mark = ""
                if cnt == max_count and max_count > years_int[-2][1] * 1.3 if len(years_int) > 1 else True:
                    mark = f" —— 爆发之年，这一年音乐在你生活里的分量特别重"
                lines.append(f"\n- **{yr}**：{cnt} 首{mark}")

    # 月度
    monthly = td.get("monthly", {})
    if monthly:
        top_months = sorted(monthly.items(), key=lambda x: x[1], reverse=True)[:3]
        vacation = {1, 2, 6, 7, 8}
        real = [(m, c) for m, c in top_months if int(m.split("-")[1]) not in vacation]
        vac = [(m, c) for m, c in top_months if int(m.split("-")[1]) in vacation]
        if vac:
            lines.append("\n**假期模式**：")
            _vphrases = ["暑假的正确打开方式", "假期=大把时间=疯狂听歌",
                         "寒暑假的经典操作", "放假就该这样过"]
            for i, (m, c) in enumerate(vac):
                lines.append(f"\n- {m}：{c} 首——{_vphrases[i % len(_vphrases)]}")
        if real:
            lines.append("\n**非假期高峰**：")
            _rphrases = ["收藏量不寻常", "音乐浓度特别高", "耳朵特别忙的一个月",
                         "可能有特别的发现", "大概遇到了什么好专辑"]
            for i, (m, c) in enumerate(real):
                lines.append(f"\n- {m}：{c} 首——{_rphrases[i % len(_rphrases)]}")

    # 第一首
    tl = td.get("timeline", [])
    if tl:
        first = tl[0]
        try:
            ts = datetime.fromisoformat(first["time"])
            fd = ts.strftime("%Y年%m月%d日")
        except (ValueError, KeyError):
            fd = first.get("time", "某一天")
        lines.append(f"\n\n**一切的起点**：{fd}，你点了第一首红心《{first.get('name', '?')}》（{first.get('artist', '?')}）。回头看这一刻，你当时可能只是随手一点，但就是这一下，开启了后来 {total} 首歌的收藏之旅。")

    return "\n".join(lines) + "\n"


# === 总结 ===
# === 猜测 ===
_GUESS_RULES = [
    (["塞壬唱片", "MSR", "明日方舟"], "你玩明日方舟——而且不是随便玩玩，是真的在认真听 OST 那种。大概已经全图鉴了吧"),
    (["HOYO-MiX", "原神", "米哈游"], "你玩原神/星穹铁道——并且属于那种每次版本更新先听 OST 再打剧情的类型"),
    (["Minecraft", "C418"], "你在 Minecraft 的方块世界里找到了真实世界没有的宁静。大概有个精心建造了半年的存档"),
    (["Polyphia", "ichika", "Covet"], "你弹吉他——或者至少买过一把。大概率在 YouTube 上关注了 Tim Henson，并且放弃过至少一次练习《GOAT》"),
    (["osu", "maimai", "Cytus", "Arcaea", "Deemo", "Phigros"], "你是音游玩家——手机屏幕上的划痕可以作证。大概有过深夜肝 ranking 的经历"),
    (["BanG Dream", "Ave Mujica", "プロセカ", "Project Sekai"], "你玩 BanG Dream 或 Project Sekai——手指肌肉记忆已经练到不需要看屏幕了"),
    (["VOCALOID", "初音", "ミク", "DECO", "重音テト"], "你混 V 家圈——P 主名字如数家珍，调教好坏一听便知。大概在某个 V 家论坛或群里潜水多年"),
    (["Mili", "魔法少女", "まどか"], "你喜欢 Mili 的诡异美学——大概也看过《魔法少女小圆》并且至今无法释怀"),
    (["椎名林檎", "東京事変"], "你的音乐品味有深度——不是随便听流行的人。大概有人说过你的歌单[有品位]"),
    (["AURORA", "Billie Eilish", "Lana Del Rey"], "你的英语歌选择倾向于氛围感和叙事性——大概有个精心布置的卧室播放列表"),
]


def _guess(top, langs, genres, total):
    top_names = " ".join(a["name"] for a in top[:10])
    matches = []
    for keywords, text in _GUESS_RULES:
        if any(kw.lower() in top_names.lower() for kw in keywords):
            matches.append(text)
    if matches:
        return matches[0] + "\n"
    return "从歌单来看，你应该是个对音乐有自己独特品味的人——不随大流，不听榜单，只听真正打动自己的声音。\n"


def _recommend(top, langs, genres):
    jp = langs.get("日语", 0); en = langs.get("英语", 0); cn = langs.get("华语", 0)
    total = max(jp + en + cn, 1)
    items = []
    if jp / total > 0.6:
        items.append("听起来你的日语歌占据了绝对主导——偶尔跨出舒适区，试试 FKJ、Tom Misch 的器乐，或者一些华语独立音乐人如裘德")
    if en / total > 0.6:
        items.append("英语歌是你的主力——回头探索一下日系独立音乐或者华语民谣，可能会有意外的碰撞")
    if cn / total > 0.6:
        items.append("华语歌是你的根据地——偶尔切换语境，试试 YOASOBI 或 RADWIMPS 的叙事型 J-pop")
    if not items:
        items.append("你的歌单语言分布很均衡，继续保持探索的好奇心就是最好的品味")
    return "\n".join(f"- {item}" for item in items[:2]) + "\n"


def _summary(top, langs, total, ac):
    top_names = [a["name"] for a in top[:3]]
    jp = langs.get("日语", 0) / max(total, 1)
    en = langs.get("英语", 0) / max(total, 1)

    if jp > 0.5:
        return f"总结：你的歌单是一份{top_names[0] if top_names else '音乐'}主导的私人编年史。继续探索，继续点红心。"
    elif en > 0.5:
        return f"总结：你的歌单没有国界。{ac} 位歌手 {total} 首歌，每一首都代表一个探索的足迹。"
    else:
        return f"总结：{total} 首歌，{ac} 位歌手，你的歌单就是你的故事。继续保持好奇心。"
