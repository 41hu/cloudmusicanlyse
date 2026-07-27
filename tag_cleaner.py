"""
曲风标签清洗模块
所有缓存写入和展示读取都经过此模块，确保标签一致性
"""
import re

# ── 同义词归一化：任何变体 → 标准名 ──
NORMALIZE = {
    # 二次元
    "歌声合成": "Vocaloid", "VOCALOID": "Vocaloid", "Vocal Synth": "Vocaloid",
    "唱见": "唱见",
    "动漫主题曲": "Anime Song", "动漫原声": "Anime Song", "Anison": "Anime Song",
    "游戏音乐": "游戏OST", "游戏原声": "游戏OST",
    "游戏角色歌": "角色歌",
    "节奏游戏音乐": "节奏游戏音乐",
    "同人作品": "同人原创",
    "東方Project": "東方Project",
    "同人电子": "同人电子",
    "UTAU": "UTAU",

    # 电子
    "浩室舞曲": "House", "深浩室舞曲": "Deep House", "渐进浩室": "Progressive House",
    "科技浩室舞曲": "Tech House", "科技舞曲": "Techno",
    "鼓打贝斯": "Drum & Bass", "DnB": "Drum & Bass",
    "回响贝斯": "Dubstep",
    "硬核": "Hardcore",
    "迷幻出神": "Psy Trance", "Trance": "Trance",
    "未来贝斯": "Future Bass",
    "缓拍": "Downtempo", "缓拍&沙发": "Downtempo",
    "氛围电子": "Ambient", "人声迷幻舞曲": "Vocal Trance",
    "丛林舞曲": "Jungle",
    "Phonk": "Phonk", "Eurobeat": "Eurobeat",
    "Electronica": "Electronica",
    "UK Garage": "UK Garage", "色彩贝斯": "Future Bass",

    # 流行
    "日本流行": "J-Pop", "Japanese Pop": "J-Pop", "Japan Pop": "J-Pop",
    "KPop": "K-Pop", "Korean Pop": "K-Pop",
    "华语流行": "C-Pop", "Chinese Pop": "C-Pop", "Mandopop": "C-Pop",
    "粤语流行": "Cantopop",
    "欧美流行": "Western Pop",
    "流行舞曲": "Dance Pop", "合成器流行": "Synthpop",
    "闽南语流行": "Taiwanese Pop",

    # 摇滚
    "日系摇滚": "J-Rock",
    "流行摇滚": "Pop Rock", "另类摇滚": "Alternative Rock",
    "独立摇滚": "Indie Rock", "后摇": "Post-Rock",
    "器乐摇滚": "Instrumental Rock", "盯鞋摇滚": "Shoegaze",
    "梦幻流行": "Dream Pop",

    # 其他
    "当代R&B": "R&B", "灵魂乐": "Soul",
    "中文说唱": "Chinese Hip-Hop", "流行说唱": "Pop Rap",
    "华语民谣": "Chinese Folk",
    "轻音乐": "Light Music",
    "国风电子": "国风电子",
    "独立流行": "Indie Pop",
    "电影原声": "Film Score",
    "电视剧原声": "TV Score",
    "冥想音乐": "Meditation",
}

# ── 垃圾标签模式：匹配到任一模式则丢弃 ──
JUNK_PATTERNS = [
    # LLM 幻觉：艺人名 → 流派 格式
    re.compile(r".+ → .+"),
    # LLM 幻觉：含括号说明
    re.compile(r"[（(].*(?:非|若|子流派|归类|不明确|偏|典型|注意|参考|建议|可写).*[）)]"),
    # LLM 幻觉：含 ** 标记
    re.compile(r"\*\*"),
    # 纯英文短标签且不在白名单中（LLM产生的艺术家名等）
    re.compile(r"^[A-Z][a-z]+ [A-Z]"),
]

# ── 垃圾标签精确词表 ──
JUNK_WORDS = {
    # 情绪/感受
    "活力", "放松", "欢快", "治愈", "浪漫", "狂欢", "孤独", "思念",
    "自信", "温暖", "悲伤", "压抑", "甜蜜", "感动",
    "安静", "热血", "学习", "冥想", "运动", "平静", "舒缓",
    "轻松", "兴奋", "忧郁", "空旷", "苦情", "伤感", "怀旧",
    "激情", "清新", "唯美", "励志", "慵懒", "幸福", "抑郁", "寂寞",
    "惬意", "动感", "悠扬", "轻快", "跳跃", "沉醉", "陶醉", "沉浸",
    "热血励志", "热血青春", "追梦", "奋斗", "向上", "力量", "震撼",
    "复古感", "高级感", "未来感", "科技感",

    # 场景/活动
    "夜店", "KTV", "酒吧", "酒馆", "咖啡馆", "校园", "公路",
    "旅游", "旅行", "跑步", "开车", "瑜伽", "家务", "做饭", "洗澡", "失眠",
    "通勤", "睡前", "工作", "散步", "午休", "有氧",
    "失恋", "回忆", "毕业", "婚礼",

    # 时间/季节/天气
    "清晨", "午后", "深夜", "下午",
    "夏天", "冬天", "春天", "秋天",
    "雨天", "晴天", "雪天",

    # 节日
    "圣诞节", "新年", "情人节", "圣诞歌曲",

    # 非曲风
    "舞曲", "慢摇", "弹唱", "练歌", "喧闹", "现场", "器乐",
    "狂奔", "飞驰", "翱翔",
    "极限运动",
    "新世纪",  # 太宽泛，且经常和"冥想音乐"连用
}

# ── 父标签白名单：清理后允许保留的顶层标签（不能被更细的子标签替代的） ──
KEEP_PARENT = {
    "J-Pop", "K-Pop", "C-Pop", "Cantopop", "Western Pop", "Dance Pop",
    "J-Rock", "Pop Rock", "Alternative Rock", "Indie Rock", "Post-Rock",
    "House", "Trance", "Techno", "Dubstep", "Hardcore", "Drum & Bass",
    "Ambient", "Downtempo", "Electronica", "UK Garage", "Jungle",
    "Anime Song", "Vocaloid", "東方Project", "同人原创", "同人电子",
    "游戏OST", "节奏游戏音乐", "角色歌", "唱见", "UTAU",
    "R&B", "Soul", "Jazz", "Blues", "Funk",
    "Metal", "Punk", "Reggae", "Latin", "Country", "Folk",
    "Chinese Hip-Hop", "Pop Rap", "Chinese Folk", "C-Pop",
    "Film Score", "TV Score", "Light Music", "Meditation",
    "Classical", "World Music", "New Age",
    "国风电子", "Indie Pop", "Synthpop", "Shoegaze", "Dream Pop",
    "Instrumental Rock", "Chinese Folk",
    "Taiwanese Pop",
}

# ── 子标签后缀 → 父标签映射（去重用的） ──
CHILD_OF = {
    "House": "电子", "Deep House": "电子", "Progressive House": "电子", "Tech House": "电子",
    "Trance": "电子", "Psy Trance": "电子", "Vocal Trance": "电子",
    "Techno": "电子", "Dubstep": "电子", "Hardcore": "电子",
    "Drum & Bass": "电子", "Ambient": "电子", "Downtempo": "电子",
    "Electronica": "电子", "UK Garage": "电子", "Jungle": "电子",
    "Future Bass": "电子", "Phonk": "电子", "Eurobeat": "电子",
    "J-Rock": "摇滚", "Pop Rock": "摇滚", "Alternative Rock": "摇滚",
    "Indie Rock": "摇滚", "Post-Rock": "摇滚", "Shoegaze": "摇滚",
    "Instrumental Rock": "摇滚", "Dream Pop": "摇滚",
    "Anime Song": "二次元", "Vocaloid": "二次元", "東方Project": "二次元",
    "同人原创": "二次元", "同人电子": "二次元", "游戏OST": "二次元",
    "节奏游戏音乐": "二次元", "角色歌": "二次元", "唱见": "二次元", "UTAU": "二次元",
    "C-Pop": "流行", "K-Pop": "流行", "Western Pop": "流行",
    "Dance Pop": "流行", "Synthpop": "流行", "Indie Pop": "流行",
    "Cantopop": "流行", "Taiwanese Pop": "流行",
    "R&B": "R&B/灵魂", "Soul": "R&B/灵魂", "Funk": "R&B/灵魂",
    "Chinese Hip-Hop": "嘻哈说唱", "Pop Rap": "嘻哈说唱",
}


def clean_song_tags(tags: list) -> list:
    """清洗单首歌曲的标签列表，返回干净的标签"""
    if not tags:
        return []

    cleaned = []
    for tag in tags:
        tag = tag.strip()
        if not tag:
            continue

        # 1. 检查垃圾模式（LLM 幻觉）
        junk = False
        for pat in JUNK_PATTERNS:
            if pat.search(tag):
                junk = True
                break
        if junk:
            continue

        # 2. 检查垃圾词
        if tag in JUNK_WORDS:
            continue

        # 3. 归一化
        if "-" in tag:
            parts = tag.split("-", 1)
            raw_child = parts[1].strip()
            child = NORMALIZE.get(raw_child, raw_child)
            if child in JUNK_WORDS:
                continue
            cleaned.append(child)
        else:
            norm = NORMALIZE.get(tag, tag)
            if norm not in JUNK_WORDS:
                cleaned.append(norm)

    # 4. 去父标签（如果有子标签涵盖同一领域）
    cleaned = list(set(cleaned))  # 去重
    parents_to_remove = set()
    for tag in cleaned:
        if tag in CHILD_OF:
            parents_to_remove.add(CHILD_OF[tag])
    cleaned = [t for t in cleaned if t not in parents_to_remove]

    # 5. 最终白名单过滤
    cleaned = [t for t in cleaned if t in KEEP_PARENT]

    return cleaned


def clean_cache_file(cache_path: str = "output/song_wiki_cache.json"):
    """一次性清洗现有缓存文件"""
    import json
    from pathlib import Path

    p = Path(cache_path)
    if not p.exists():
        print(f"缓存文件 {cache_path} 不存在")
        return

    with open(p, encoding="utf-8") as f:
        cache = json.load(f)

    total = len(cache)
    cleaned_count = 0
    removed_songs = 0

    for sid in list(cache.keys()):
        old_tags = cache[sid]
        new_tags = clean_song_tags(old_tags)
        if new_tags != old_tags:
            cleaned_count += 1
            if not new_tags:
                del cache[sid]
                removed_songs += 1
            else:
                cache[sid] = new_tags

    # 备份原文件
    backup = Path(str(p) + ".bak")
    p.rename(backup)

    with open(p, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)

    print(f"清洗完成: {total} 首 → {len(cache)} 首")
    print(f"  标签有变化: {cleaned_count} 首")
    print(f"  全部清除(只剩噪音): {removed_songs} 首")
    print(f"  备份: {backup}")


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        clean_cache_file(sys.argv[1])
    else:
        clean_cache_file()
