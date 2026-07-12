"""
听歌偏好分析模块
从红心歌单数据中提取多维度偏好画像
"""

# 分析格式版本号，升级管线后递增，旧缓存自动失效
ANALYSIS_VERSION = 2  # v2: 艺人缓存 + LLM分类 + 子流派精炼 + 归一化合并

from collections import Counter
from datetime import datetime
from typing import Any


# 厂牌→游戏识别（区分具体游戏，不混用"音游"标签）
_GAME_LABELS = {
    "HOYO-MiX": "米哈游玩家(HOYO-MiX)",
    "塞壬唱片-MSR": "明日方舟玩家",
    "塞壬唱片": "明日方舟玩家",
    "鸣潮先约电台": "鸣潮玩家",
}

# 真实音游（区别于抽卡养成类游戏）
_RHYTHM_GAME_LABELS = {
    "Cytus": "Cytus",
    "Arcaea": "Arcaea",
    "Deemo": "Deemo",
    "Phigros": "Phigros",
    "Muse Dash": "Muse Dash",
    "maimai": "maimai",
    "CHUNITHM": "CHUNITHM",
    "SDVX": "SDVX",
    "osu!": "osu!",
    "BanG Dream": "BanG Dream",
    "プロセカ": "Project Sekai",
    "Project Sekai": "Project Sekai",
    "Arcade": "街机音游",
}


def detect_game_hints(songs: list[dict], top_artists: list[dict]) -> str:
    """从TOP歌手+歌曲数据推断可能玩的游戏"""
    hints = []
    artist_names = " ".join(a["name"] for a in top_artists[:20])

    # 游戏厂牌（出现就检测，不加"音游"前缀）
    for label, hint in _GAME_LABELS.items():
        if label in artist_names:
            hints.append(hint)
            break  # 一个厂牌一类游戏，不重复

    # 真实音游厂牌
    rhythm_found = []
    for label, name in _RHYTHM_GAME_LABELS.items():
        if label in artist_names or any(label.lower() in a["name"].lower() for a in top_artists[:20]):
            rhythm_found.append(name)
    if len(rhythm_found) >= 2:
        hints.append(f"音游玩家({', '.join(rhythm_found[:3])})")
    elif rhythm_found:
        hints.append(rhythm_found[0])

    return "、".join(hints[:3]) if hints else ""


def analyze_artists(songs: list[dict]) -> dict:
    """分析歌手偏好"""
    artist_counter = Counter()
    artist_song_count = Counter()
    for song in songs:
        artists = song.get("ar", song.get("artists", []))
        if isinstance(artists, list):
            for a in artists:
                name = a.get("name", "未知")
                artist_counter[name] += 1
                artist_song_count[name] = artist_song_count.get(name, 0) + 1

    top_artists = artist_counter.most_common(30)
    return {
        "total_unique_artists": len(artist_counter),
        "top_artists": [{"name": name, "count": count} for name, count in top_artists],
    }


def analyze_albums(songs: list[dict]) -> dict:
    """分析专辑偏好"""
    album_counter = Counter()
    for song in songs:
        album = song.get("al", song.get("album", {}))
        album_name = album.get("name", "未知专辑") if isinstance(album, dict) else str(album)
        album_counter[album_name] += 1

    top_albums = album_counter.most_common(20)
    return {
        "total_unique_albums": len(album_counter),
        "top_albums": [{"name": name, "count": count} for name, count in top_albums],
    }


def analyze_time_distribution(songs: list[dict]) -> dict:
    """
    分析时间分布（如果能获取到 addTime）
    网易云 addTime 通常是 Unix 毫秒时间戳
    """
    if not songs:
        return {"has_timeline": False, "reason": "无歌曲数据"}

    # 检查是否有时间数据
    has_time = any(
        s.get("addTime") or s.get("createTime") or s.get("trackTime")
        for s in songs
    )

    if not has_time:
        return {"has_timeline": False, "reason": "红心歌单数据中未包含收藏时间字段"}

    yearly = Counter()
    monthly = Counter()
    hourly = Counter()
    timeline = []

    for song in songs:
        ts = song.get("addTime") or song.get("createTime") or song.get("trackTime")
        if not ts:
            continue
        # 网易云时间戳通常是毫秒
        if ts > 1e12:
            ts = ts / 1000
        try:
            dt = datetime.fromtimestamp(ts)
        except (ValueError, OSError):
            continue

        yearly[str(dt.year)] += 1
        monthly[dt.strftime("%Y-%m")] += 1
        hourly[dt.hour] += 1
        timeline.append({
            "name": song.get("name", "未知"),
            "artist": _get_artist_str(song),
            "time": dt.isoformat(),
        })

    # 按时间排序
    timeline.sort(key=lambda x: x["time"])

    # 识别高峰期
    peak_month = monthly.most_common(1)[0] if monthly else ("N/A", 0)
    peak_year = yearly.most_common(1)[0] if yearly else ("N/A", 0)

    # 统计哪个时段最爱点红心（0-23时）
    time_slots = {
        "深夜(0-6点)": sum(hourly[h] for h in range(0, 6)),
        "早晨(6-9点)": sum(hourly[h] for h in range(6, 9)),
        "上午(9-12点)": sum(hourly[h] for h in range(9, 12)),
        "下午(12-18点)": sum(hourly[h] for h in range(12, 18)),
        "晚上(18-24点)": sum(hourly[h] for h in range(18, 24)),
    }
    peak_slot = max(time_slots, key=time_slots.get)

    return {
        "has_timeline": True,
        "total_with_time": len(timeline),
        "yearly": dict(yearly.most_common()),
        "monthly": dict(monthly.most_common()),
        "peak_month": {"month": peak_month[0], "count": peak_month[1]},
        "peak_year": {"year": peak_year[0], "count": peak_year[1]},
        "time_slots": time_slots,
        "peak_slot": peak_slot,
        "timeline": timeline,
    }


def _load_lang_cache() -> dict[int, str]:
    """加载歌曲级语种缓存"""
    import json as _json
    from pathlib import Path as _Path
    cp = _Path("output/song_lang_cache.json")
    if cp.exists():
        try:
            raw = _json.loads(cp.read_text(encoding="utf-8"))
            return {int(k): v for k, v in raw.items()}
        except: pass
    return {}


def analyze_languages(songs: list[dict], wiki_langs: dict[int, str] = None) -> dict:
    """
    推断歌曲语言分布。
    优先级：百科语种缓存 > 假名检测 > 歌手关联 > 字符启发式。
    """
    import re

    if wiki_langs is None:
        wiki_langs = {}

    # 加载缓存的百科语种（来自 smart_classifier 的 wiki 查询）
    lang_cache = _load_lang_cache()

    def _has_kana(text: str) -> bool:
        return any(0x3040 <= ord(c) <= 0x30FF for c in text)

    def _has_cjk(text: str) -> bool:
        return any(0x4E00 <= ord(c) <= 0x9FFF for c in text)

    def _map_lang_tag(raw: str) -> str:
        """从百科语种字符串提取分类"""
        if "日语" in raw: return "日语"
        if "英语" in raw: return "英语"
        if "韩语" in raw: return "韩语"
        if "华语" in raw or "国语" in raw or "粤语" in raw: return "华语"
        return raw.split("、")[0] if raw else "其他"

    def classify_wiki_lang(raw: str) -> str:
        """将百科语种映射到我们的分类"""
        if "日语" in raw:
            return "日语"
        if "韩语" in raw:
            return "韩语"
        if "英语" in raw:
            # 如果同时有日语，仍判为日语
            return "英语"
        if "国语" in raw or "粤语" in raw or "华语" in raw:
            return "华语"
        return raw  # 返回原始值，如"纯音乐"等

    # 建立歌手关联索引：假名关联 + 百科语种继承
    artist_appears_in_kana_song = {}
    artist_wiki_lang = {}  # 艺人→百科语种（从已缓存歌曲继承）
    for song in songs:
        artists = song.get("ar", song.get("artists", []))
        if not isinstance(artists, list):
            continue
        name = song.get("name", "")
        al = song.get("al", {})
        al_name = al.get("name", "") if isinstance(al, dict) else ""
        combined = name + " " + al_name
        if _has_kana(combined):
            for a in artists:
                artist_appears_in_kana_song[a.get("name", "")] = True
        # 艺人的百科语种（从 song_lang_cache 继承）
        sid = song.get("id")
        cl = lang_cache.get(sid, "")
        if cl:
            mapped = _map_lang_tag(cl)
            for a in artists:
                an = a.get("name", "")
                if an and an not in artist_wiki_lang:
                    artist_wiki_lang[an] = mapped

    lang_counter = Counter()
    wiki_hits = 0

    for song in songs:
        sid = song.get("id")
        # 优先：百科语种缓存（来自 song_lang_cache.json）
        cached_lang = lang_cache.get(sid, "")
        if cached_lang:
            lang = _map_lang_tag(cached_lang)
            lang_counter[lang] += 1
            wiki_hits += 1
            continue

        wiki_lang = wiki_langs.get(sid, "")
        if wiki_lang:
            lang = classify_wiki_lang(wiki_lang)
            lang_counter[lang] += 1
            wiki_hits += 1
            continue

        # Fallback: 字符检测
        name = song.get("name", "")
        artists = song.get("ar", song.get("artists", []))
        if not isinstance(artists, list):
            artists = []
        artist_names = " ".join(a.get("name", "") for a in artists)
        al = song.get("al", {})
        al_name = al.get("name", "") if isinstance(al, dict) else ""
        combined = name + " " + artist_names + " " + al_name

        any_kana_artist = any(
            artist_appears_in_kana_song.get(a.get("name", ""))
            for a in artists
        )

        if _has_kana(combined):
            lang_counter["日语"] += 1
        elif _has_korean(combined):
            lang_counter["韩语"] += 1
        elif any(artist_wiki_lang.get(a.get("name", "")) for a in artists):
            # 艺人百科语种继承（同一艺人的其他歌已被 wiki 确认为某语种）
            for a in artists:
                al = artist_wiki_lang.get(a.get("name", ""))
                if al:
                    lang_counter[al] += 1
                    wiki_hits += 1
                    break
        elif any_kana_artist:
            lang_counter["日语"] += 1
        elif _has_cjk(combined):
            lang_counter["华语"] += 1
        elif _has_english(combined):
            lang_counter["英语"] += 1
        else:
            if re.search(r"[a-zA-Z]{3,}", combined):
                lang_counter["其他"] += 1
            else:
                lang_counter["其他"] += 1

    # 全局纠偏：日语主导的用户，纯汉字歌大概率是日文而非华语
    total_lang = sum(lang_counter.values())
    jp_pct = lang_counter.get("日语", 0) / max(total_lang, 1)
    cn_pct = lang_counter.get("华语", 0) / max(total_lang, 1)
    if jp_pct > 0.5 and cn_pct > 0.1:
        # 日语占一半以上但华语也有不少 → 把华语的一半转移到日语
        transfer = int(lang_counter.get("华语", 0) * 0.5)
        lang_counter["华语"] -= transfer
        lang_counter["日语"] += transfer

    return {
        "distribution": dict(lang_counter.most_common()),
        "total_analyzed": sum(lang_counter.values()),
        "wiki_hits": wiki_hits,
    }


def analyze_duration_stats(songs: list[dict]) -> dict:
    """分析歌曲时长分布"""
    durations = []
    for song in songs:
        dt = song.get("dt", song.get("duration", 0))
        if dt:
            # 网易云 duration 通常是毫秒
            if dt > 1000:
                dt = dt / 1000
            durations.append(dt)

    if not durations:
        return {"count": 0}

    durations.sort()
    avg = sum(durations) / len(durations)
    return {
        "count": len(durations),
        "average_seconds": round(avg, 1),
        "average_minutes": f"{int(avg // 60)}:{int(avg % 60):02d}",
        "shortest": round(durations[0], 1),
        "longest": round(durations[-1], 1),
        "median": round(durations[len(durations) // 2], 1),
    }


def _get_artist_str(song: dict) -> str:
    """获取歌曲的歌手名字符串"""
    artists = song.get("ar", song.get("artists", []))
    if isinstance(artists, list):
        return " / ".join(a.get("name", "未知") for a in artists)
    return "未知"


def _has_chinese(text: str) -> bool:
    """检测是否包含中文"""
    import re
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def _has_japanese(text: str) -> bool:
    """检测是否包含日文"""
    import re
    return bool(re.search(r"[\u3040-\u309f\u30a0-\u30ff]", text))


def _has_korean(text: str) -> bool:
    """检测是否包含韩文"""
    import re
    return bool(re.search(r"[\uac00-\ud7af]", text))


def _has_english(text: str) -> bool:
    """检测是否主要是英文"""
    import re
    english_chars = len(re.findall(r"[a-zA-Z]", text))
    return english_chars > len(text) * 0.3


# 标签分类：听歌领域 vs 音乐风格
_DOMAIN_TAGS = {
    "東方Project", "游戏OST", "游戏原声", "Anime Song", "原声带", "节奏游戏音乐", "角色歌",
    "同人电子", "同人原创",
    "maimai", "Arcaea", "Cytus", "Deemo", "Phigros", "SDVX", "CHUNITHM",
    "osu!", "BanG Dream", "Project Sekai", "Muse Dash", "VOEZ", "Lanota",
    "Dynamix", "Rotaeno", "Orzmic", "Tone Sphere", "D4DJ", "偶像大师",
    "LoveLive", "WACCA", "GROOVE COASTER", "jubeat", "pop'n music",
    "DanceRush", "beatmania", "太鼓达人", "オンゲキ",
}

_STYLE_TAGS = {
    "Trance", "Psy Trance", "House", "Techno", "Drum & Bass", "DnB",
    "Dubstep", "Ambient", "Breakcore", "Hardcore", "Eurobeat",
    "Synthwave", "Vaporwave", "Chiptune", "Future Bass", "UK Garage",
    "Phonk", "Glitch", "IDM",
    "J-Pop", "J-Rock", "C-Pop", "K-Pop",
    "Jazz", "Funk", "Metal", "Punk", "Folk", "Classical", "Reggae",
    "R&B", "Hip-Hop", "Lo-Fi", "Bossa Nova", "City Pop",
    "Shoegaze", "Math Rock", "Post-Rock",
    "Dance Pop", "国风电子",
}


def _load_game_tags(songs: list[dict]) -> dict[str, int]:
    """从 song_game_tag.json 加载音游来源标签，统计分布"""
    import json as _json
    from pathlib import Path as _Path
    from collections import Counter as _Counter

    gp = _Path("output/song_game_tag.json")
    if not gp.exists():
        return {}
    try:
        raw = _json.loads(gp.read_text(encoding="utf-8"))
    except Exception:
        return {}

    game_counter = _Counter()
    for song in songs:
        sid = str(song.get("id"))
        tags = raw.get(sid, [])
        for t in tags:
            game_counter[t] += 1
    return dict(game_counter)


def _split_domains_styles(genres: dict, game_tags: dict = None) -> tuple:
    """将曲风分布拆分为 (听歌领域, 音乐风格)"""
    from collections import Counter as _Counter

    # 归一化：wiki 标签和音游标签的用字差异
    _tag_norm = {"东方Project": "東方Project"}

    domains = _Counter()
    styles = _Counter()

    all_tags = _Counter()
    for tag, count in genres.items():
        all_tags[_tag_norm.get(tag, tag)] += count
    if game_tags:
        for tag, count in game_tags.items():
            all_tags[_tag_norm.get(tag, tag)] += count

    for tag, count in all_tags.items():
        is_domain = tag in _DOMAIN_TAGS
        is_style = tag in _STYLE_TAGS
        if is_domain and is_style:
            domains[tag] += count
            styles[tag] += count
        elif is_domain:
            domains[tag] += count
        elif is_style:
            styles[tag] += count
        else:
            # 未分类标签同时出现在两边（如 Vocaloid、同人电子、Remix）
            domains[tag] += count
            styles[tag] += count

    return (
        dict(domains.most_common(20)),
        dict(styles.most_common(20)),
    )


def run_full_analysis(songs: list[dict], wiki_langs: dict[int, str] = None,
                      smart_result: dict = None) -> dict:
    """运行全部分析"""
    print(f"\n正在分析 {len(songs)} 首红心歌曲...")

    # 如果有智能分类结果，用它的语种和曲风
    if smart_result:
        lang_data = {"distribution": smart_result.get("languages", {}),
                     "total_analyzed": len(songs),
                     "wiki_hits": smart_result.get("classified", 0)}
        genre_data = {"distribution": smart_result.get("genres", {}),
                      "total_tagged": len(songs) - smart_result.get("unclassified", 0)}
    else:
        lang_data = analyze_languages(songs, wiki_langs)
        genre_data = {"distribution": {}, "total_tagged": 0}

    result = {
        "_version": ANALYSIS_VERSION,
        "total_songs": len(songs),
        "artists": analyze_artists(songs),
        "albums": analyze_albums(songs),
        "game_hints": detect_game_hints(songs, analyze_artists(songs).get("top_artists", [])),
        "languages": lang_data,
        "genres": genre_data,
        "versions": smart_result.get("versions", []) if smart_result else [],
        "version_summary": smart_result.get("version_summary", {}) if smart_result else {},
        "duration": analyze_duration_stats(songs),
        "time_distribution": analyze_time_distribution(songs),
        "unclassified_count": smart_result.get("unclassified", 0) if smart_result else 0,
        "unclassified_samples": smart_result.get("unclassified_samples", []) if smart_result else [],
    }

    # 清洗曲风标签
    if result["genres"]["distribution"]:
        result["genres"]["distribution"] = _clean_genres(result["genres"]["distribution"])

    # 加载音游标签，合并到领域分布
    game_tags = _load_game_tags(songs)

    # 拆分为听歌领域和音乐风格
    domains, styles = _split_domains_styles(result["genres"]["distribution"], game_tags)
    result["domains"] = domains
    result["styles"] = styles

    print("分析完成！")
    return result


def _clean_genres(dist: dict) -> dict:
    """清洗曲风标签：拆分父-子标签、去情绪词、归一化同义标签、合并重复分类。"""
    cleaned = {}

    # 子标签归一化：wiki返回的原始名 → 统一的标准名
    _normalize = {
        "迷幻出神": "Psy Trance",
        "浩室舞曲": "House",
        "科技舞曲": "Techno",
        "色彩贝斯": "Future Bass",
        "歌声合成": "Vocaloid",
        "日本流行": "J-Pop",
        "流行舞曲": "Dance Pop",
        "国风电子": "国风电子",
        "同人原创": "同人原创",
        "同人作品": "同人原创",
        "同人电子": "同人电子",
        "日系摇滚": "J-Rock",
        "动漫主题曲": "Anime Song",
        "动漫原声": "Anime Song",
        "游戏音乐": "游戏OST",
        "游戏原声": "游戏OST",
        "游戏角色歌": "角色歌",
    }

    for tag, count in dist.items():
        if "-" in tag:
            parts = tag.split("-", 1)
            child = parts[1].strip()
            key = _normalize.get(child, child)
            cleaned[key] = cleaned.get(key, 0) + count
        else:
            key = _normalize.get(tag, tag)
            cleaned[key] = cleaned.get(key, 0) + count

    # 合并已知同义词（在归一化之后仍有不同标签指向同一概念的情况）
    _synonyms = {
        "Vocal Synth": "Vocaloid",
        "Anison": "Anime Song",
        "Japanese Pop": "J-Pop",
        "Japan Pop": "J-Pop",
        "K-Pop": "K-Pop",
        "Korean Pop": "K-Pop",
        "C-Pop": "C-Pop",
        "Chinese Pop": "C-Pop",
        "Mandopop": "C-Pop",
    }
    for src, dst in _synonyms.items():
        if src in cleaned and src != dst:
            cleaned[dst] = cleaned.get(dst, 0) + cleaned.pop(src)

    return _finish_clean(cleaned, sum(dist.values()))


def _finish_clean(cleaned: dict, total_tag_instances: int = 0) -> dict:
    """清洗收尾：去泛化父标签、去情绪/场景词、父标签去重"""
    _generic = {"电子", "流行", "摇滚", "爵士", "古典", "二次元", "另类/独立"}
    for gt in _generic:
        if gt in cleaned and len(cleaned) > 3:
            del cleaned[gt]

    # 情绪/场景/时间/地点标签——基于全量缓存数据扫描结果
    _non_genre = {
        "活力", "放松", "欢快", "治愈", "浪漫", "狂欢", "孤独", "思念",
        "自信", "温暖", "悲伤", "压抑", "甜蜜", "旅游", "休闲", "感动",
        "安静", "热血", "夜店", "学习", "冥想", "运动", "家务", "有氧",
        "通勤", "睡前", "工作", "开车", "散步", "午休", "平静", "舒缓",
        "轻松", "兴奋", "忧郁", "空旷", "苦情", "KTV", "伤感", "怀旧",
        "激情", "清新", "唯美", "励志", "慵懒", "幸福", "抑郁", "寂寞",
        "清晨", "午后", "深夜", "下午", "夏天", "冬天", "春天", "秋天",
        "雨天", "晴天", "雪天", "校园", "咖啡馆", "酒吧", "酒馆", "公路",
        "旅行", "跑步", "开车", "瑜伽", "家务", "做饭", "洗澡", "失眠",
        "失恋", "思念", "回忆", "毕业", "婚礼", "圣诞节", "新年", "情人节",
        "舞曲", "慢摇", "弹唱", "练歌", "喧闹", "惬意", "动感", "悠扬",
        "轻快", "跳跃", "狂奔", "飞驰", "翱翔", "沉醉", "陶醉", "沉浸",
        "热血励志", "热血青春", "追梦", "奋斗", "向上", "力量", "震撼",
    }
    for mt in _non_genre:
        cleaned.pop(mt, None)

    # 父标签去重：J-Pop 等宽泛标签在子流派覆盖度高时降权
    _jp_children = {"Vocaloid", "同人电子", "同人原创", "J-Rock", "Anime Song",
                    "Trance", "House", "Techno", "Dubstep", "Drum & Bass",
                    "Hardcore", "Eurobeat", "Ambient", "Breakcore", "Future Bass",
                    "Chiptune", "UK Garage", "Psy Trance", "DnB", "Phonk",
                    "Synthwave", "Vaporwave", "東方Project", "节奏游戏音乐"}
    jp_child_sum = sum(cleaned.get(g, 0) for g in _jp_children)
    if "J-Pop" in cleaned:
        if jp_child_sum > 0 and total_tag_instances > 0:
            jp_coverage = jp_child_sum / total_tag_instances
            if jp_coverage > 0.3:
                # 日系子流派覆盖了大部分标签实例 → J-Pop 冗余
                cleaned["J-Pop"] = max(cleaned["J-Pop"] // 3, 1)
        # 与 Anime Song 的语义重叠
        anime_ct = cleaned.get("Anime Song", 0)
        if anime_ct > cleaned.get("J-Pop", 0) * 0.4:
            cleaned["J-Pop"] = max(cleaned["J-Pop"] - anime_ct // 2, cleaned["J-Pop"] // 3)

    return {k: v for k, v in sorted(cleaned.items(), key=lambda x: x[1], reverse=True) if v > 0}

