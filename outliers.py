"""
离群点检测模块
多维判定：不只是"唯一歌手"=离群，综合考虑多样性背景、曲风关联、时间上下文

核心思路：
- 用户收藏 707 位歌手只收 776 首歌 → "唯一歌手"是常态，不应惩罚
- 真正离群 = 多重异常信号叠加
- 曲风匹配可降低离群分
"""

from collections import Counter
from datetime import datetime
from typing import Any


def find_outliers(songs: list[dict], wiki_langs: dict[int, str] = None) -> list[dict]:
    """
    找出歌单中真正"不协调"的歌曲。
    """
    if not songs:
        return []

    if wiki_langs is None:
        wiki_langs = {}

    total = len(songs)

    # ====== 基础统计 ======

    artist_count = Counter()
    for s in songs:
        for a in s.get("ar", s.get("artists", [])):
            artist_count[a.get("name", "")] += 1

    # 歌手多样性比率：平均每位歌手被收几首
    diversity_ratio = total / max(len(artist_count), 1)

    durations = []
    for s in songs:
        dt = s.get("dt", 0)
        if dt > 1000:
            dt = dt / 1000
        if dt > 0:
            durations.append(dt)

    avg_dur = sum(durations) / len(durations) if durations else 0
    std_dur = (
        sum((d - avg_dur) ** 2 for d in durations) / len(durations)
    ) ** 0.5 if durations else 0

    # 语言分布
    lang_count = Counter()
    for s in songs:
        sid = s.get("id")
        wiki_lang = wiki_langs.get(sid, "")
        lang = _classify_song_lang(s, wiki_lang)
        lang_count[lang] += 1

    # 深夜活跃度：如果用户本来就有很多深夜收藏，那深夜就不是异常
    night_count = 0
    hour_count = Counter()
    for s in songs:
        at = s.get("addTime", 0)
        if at:
            if at > 1e12:
                at = at / 1000
            try:
                h = datetime.fromtimestamp(at).hour
                hour_count[h] += 1
                if 2 <= h <= 5:
                    night_count += 1
            except (ValueError, OSError):
                pass

    night_ratio = night_count / max(total, 1)
    is_night_owl = night_ratio > 0.05  # 超过 5% 深夜收藏 → 夜猫子常态

    # ====== 逐首评分 ======

    scored = []
    for s in songs:
        score = 0
        reasons = []
        sid = s.get("id")
        artists = s.get("ar", s.get("artists", []))

        # -- 稀有语言 --
        wiki_lang = wiki_langs.get(sid, "")
        lang = _classify_song_lang(s, wiki_lang)
        lang_pct = lang_count.get(lang, 0) / total
        if lang_pct < 0.01:
            score += 30
            reasons.append(f"极稀有语种 ({lang}仅占{lang_pct:.1%})")
        elif lang_pct < 0.03:
            score += 15
            reasons.append(f"稀有语种 ({lang}占{lang_pct:.1%})")

        # -- 时长异常 --
        dt = s.get("dt", 0)
        if dt > 1000:
            dt = dt / 1000
        if dt > 0 and std_dur > 0:
            if dt > avg_dur + 2.5 * std_dur:
                score += 10
                reasons.append(f"时长异常长 ({int(dt//60)}分钟)")
            elif dt < avg_dur - 2.5 * std_dur and dt < 60:
                score += 15
                reasons.append(f"时长异常短 ({int(dt)}秒)")

        # -- 深夜收藏（仅对非夜猫子用户有效）--
        at = s.get("addTime", 0)
        if at and not is_night_owl:
            if at > 1e12:
                at = at / 1000
            try:
                hour = datetime.fromtimestamp(at).hour
                if 2 <= hour <= 5:
                    score += 10
                    reasons.append(f"凌晨{hour}点收藏——深夜冲动红心")
            except (ValueError, OSError):
                pass

        if score > 0:
            scored.append({
                "song": {
                    "name": s.get("name", "未知"),
                    "artist": " / ".join(a.get("name", "未知") for a in artists) if artists else "未知",
                    "album": (s.get("al") or {}).get("name", "") if isinstance(s.get("al"), dict) else "",
                    "duration_sec": int(dt) if dt else 0,
                    "addTime": s.get("addTime"),
                },
                "score": score,
                "reasons": reasons,
            })

    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:15]


def _classify_song_lang(song: dict, wiki_lang: str = "") -> str:
    """分类歌曲语言"""
    if wiki_lang:
        if "日语" in wiki_lang:
            return "日语"
        if "英语" in wiki_lang:
            return "英语"
        if "华语" in wiki_lang or "国语" in wiki_lang or "粤语" in wiki_lang:
            return "华语"
        return wiki_lang.split("、")[0]

    name = song.get("name", "")
    artist_names = " ".join(
        a.get("name", "") for a in song.get("ar", song.get("artists", []))
    )
    combined = name + " " + artist_names

    if any(0x3040 <= ord(c) <= 0x30FF for c in combined):
        return "日语"
    if any(0x4E00 <= ord(c) <= 0x9FFF for c in combined):
        return "华语"
    if any(c.isascii() and c.isalpha() for c in combined):
        return "英语"
    return "其他"
