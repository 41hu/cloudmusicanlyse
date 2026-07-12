"""缓存预热脚本——批量爬取小众歌单的曲风/语种数据"""
import json, os, sys, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

sys.path.insert(0, str(Path(__file__).parent))

CACHE = Path("output/song_wiki_cache.json")
LANG = Path("output/song_lang_cache.json")
TAG = Path("output/song_game_tag.json")  # 歌曲→来源音游标签
ARTIST_CACHE = Path("output/artist_genre_cache.json")
API = "http://localhost:3000"

# 歌单名→音游标签的映射规则
_PLAYLIST_TAG_RULES = [
    (["maimai", "舞萌"], "maimai"),
    (["CHUNITHM", "中二节奏", "チュウニズム"], "CHUNITHM"),
    (["SDVX", "SOUND VOLTEX", "ボルテ"], "SDVX"),
    (["beatmania", "IIDX", "ビートマニア"], "beatmania"),
    (["太鼓", "太鼓の達人", "Taiko"], "太鼓达人"),
    (["Arcaea", "アーケア"], "Arcaea"),
    (["Cytus"], "Cytus"),
    (["Deemo"], "Deemo"),
    (["Phigros", "扉格若斯"], "Phigros"),
    (["Muse Dash", "喵斯快跑"], "Muse Dash"),
    (["プロセカ", "Project Sekai", "世界计划"], "Project Sekai"),
    (["BanG Dream", "バンドリ"], "BanG Dream"),
    (["オンゲキ", "音撃"], "オンゲキ"),
    (["jubeat"], "jubeat"),
    (["popn", "ポップン"], "pop'n music"),
    (["DanceRush", "ダンスラ"], "DanceRush"),
    (["WACCA"], "WACCA"),
    (["GROOVE COASTER"], "GROOVE COASTER"),
    (["VOEZ"], "VOEZ"),
    (["Lanota"], "Lanota"),
    (["Dynamix"], "Dynamix"),
    (["Rotaeno"], "Rotaeno"),
    (["Orzmic"], "Orzmic"),
    (["Tone Sphere"], "Tone Sphere"),
    (["osu!"], "osu!"),
    (["D4DJ"], "D4DJ"),
    (["アイマス", "偶像大师", "THE IDOLM"], "偶像大师"),
    (["ラブライブ", "LoveLive", "lovelive"], "LoveLive"),
    (["東方", "touhou"], "东方Project"),
]

# 小众歌单搜索关键词
SEARCH_KEYWORDS = [
    "小众独立", "冷门好歌", "地下电子", "同人音乐",
    "独立摇滚", "氛围音乐", "实验电子", "后摇",
    "数摇", "自赏", "噪音", "ambient", "breakcore",
    "IDM", "glitch", "drone", "shoegaze", "math rock",
    "vocaloid冷门", "东方同人", "音游小众",
    # 日系音游
    "太鼓达人 收录", "太鼓の達人", "CHUNITHM 收录", "中二节奏",
    "maimai 收录", "SDVX 收录", "オンゲキ", "オンゲキ收录",
    "jubeat 收录", "REFLEC BEAT", "beatmania IIDX",
    "SOUND VOLTEX", "popn music", "DanceRush",
    "Arcaea 收录", "Cytus 收录", "Deemo 收录",
    "Phigros 收录", "Muse Dash 收录", "osu 收录",
    "VOEZ 收录", "Lanota 收录", "Dynamix 收录",
    "Rotaeno 收录", "Orzmic 收录", "范式起源",
    # 音游IP/联动
    "BanG Dream 收录", "プロセカ 收录", "Project Sekai 收录",
    "初音 音游 收录", "Vocaloid 音游", "東方 音游",
    "WACCA", "GROOVE COASTER", "Tone Sphere",
    # 手游音游
    "偶像大师 收录", "ラブライブ 收录", "LoveLive 收录",
    "D4DJ 收录", "世界计划 收录", "HoneyWorks 收录",
]


def load_json(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except: pass
    return {}


def save_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def search_playlists(keyword: str, limit: int = 5) -> list:
    try:
        r = requests.get(f"{API}/search", params={"keywords": keyword, "type": 1000, "limit": limit}, timeout=15)
        return r.json().get("result", {}).get("playlists", [])
    except: return []


def get_playlist_tracks(pid: int) -> tuple:
    """返回 (trackIds列表, {song_id: [artist_names]} 映射)"""
    try:
        r = requests.get(f"{API}/playlist/detail", params={"id": pid}, timeout=15)
        pl = r.json().get("playlist", {})
        tids = pl.get("trackIds", [])
        tracks = pl.get("tracks", [])
        song_artists = {}
        for t in tracks:
            sid = str(t.get("id"))
            if sid:
                ar_names = [a.get("name", "") for a in t.get("ar", []) if a.get("name")]
                if ar_names:
                    song_artists[sid] = ar_names
        return tids, song_artists
    except:
        return [], {}


def fetch_wiki(sid: int) -> tuple:
    try:
        r = requests.get(f"{API}/song/wiki/summary", params={"id": sid}, timeout=10)
        wiki = r.json()
        if wiki.get("code") != 200: return sid, [], ""
        genres, lang = [], ""
        for block in (wiki.get("data") or {}).get("blocks", []) or []:
            for cr in (block.get("creatives") or []):
                ui = cr.get("uiElement") or {}
                mt = (ui.get("mainTitle") or {}).get("title", "")
                if mt in ("曲风", "推荐标签"):
                    for res in (cr.get("resources") or []):
                        t = (res.get("uiElement") or {}).get("mainTitle", {}).get("title", "")
                        if t: genres.append(t)
                if mt == "语种":
                    links = ui.get("textLinks", [])
                    if links: lang = links[0].get("text", "")
        return sid, genres, lang
    except: return sid, [], ""


def _match_playlist_tag(name: str) -> str:
    """根据歌单名匹配音游标签"""
    for keywords, tag in _PLAYLIST_TAG_RULES:
        for kw in keywords:
            if kw.lower() in name.lower():
                return tag
    return ""


def main():
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    genre_cache = load_json(CACHE)
    lang_cache = load_json(LANG)
    game_tag = load_json(TAG)  # song_id -> [tag1, tag2, ...]
    artist_cache = load_json(ARTIST_CACHE)
    all_song_artists = {}  # song_id -> [artist_names] 用于后续构建艺人缓存

    # 收集所有歌单中的歌曲 ID + 音游标签
    all_song_ids = set()
    seen_playlists = set()

    print("=== 搜索歌单 + 标注音游来源 ===")
    for kw in SEARCH_KEYWORDS:
        pls = search_playlists(kw)
        for pl in pls:
            pid = pl["id"]
            if pid in seen_playlists: continue
            seen_playlists.add(pid)
            pl_name = pl.get("name", "")
            game_label = _match_playlist_tag(pl_name)
            tids, song_artists = get_playlist_tracks(pid)

            # 收集艺人信息
            for sid, ar_names in song_artists.items():
                if sid not in all_song_artists:
                    all_song_artists[sid] = ar_names

            # 如果歌单名匹配音游 → 给所有歌曲打标签
            if game_label:
                tagged = 0
                for t in tids:
                    sid = str(t["id"])
                    if sid not in game_tag:
                        game_tag[sid] = [game_label]
                    elif game_label not in game_tag[sid]:
                        game_tag[sid].append(game_label)
                    tagged += 1
                print(f"  [{game_label:15s}] {pl_name[:35]:35s} {len(tids)}首 → 全部打上[{game_label}]标签")
            else:
                new = [t["id"] for t in tids if str(t["id"]) not in genre_cache]
                all_song_ids.update(new)
                print(f"  {'[百科缓存]':15s} {pl_name[:35]:35s} {len(tids)}首, 需缓存{len(new)}首")
            time.sleep(0.3)

    # 过滤已缓存
    uncached = [sid for sid in all_song_ids if str(sid) not in genre_cache or str(sid) not in lang_cache]
    print(f"\n=== 开始缓存 {len(uncached)} 首 ===")

    done = hits = 0
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(fetch_wiki, sid): sid for sid in uncached}
        for future in as_completed(futures):
            sid, genres, lang = future.result()
            if genres or lang:
                if genres: genre_cache[str(sid)] = genres
                if lang: lang_cache[str(sid)] = lang
                hits += 1
            done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(uncached)} (命中{hits})")
                save_json(CACHE, genre_cache)
                save_json(LANG, lang_cache)
            time.sleep(0.15)

    save_json(CACHE, genre_cache)
    save_json(LANG, lang_cache)
    save_json(TAG, game_tag)

    # 构建艺人曲风缓存：利用已有的歌曲缓存 + 歌单艺人信息
    _NON_GENRE = {
        "活力", "放松", "欢快", "治愈", "浪漫", "狂欢", "孤独", "思念",
        "自信", "温暖", "悲伤", "压抑", "甜蜜", "旅游", "休闲", "感动",
        "安静", "热血", "夜店", "学习", "冥想", "运动", "家务", "有氧",
        "通勤", "睡前", "工作", "开车", "散步", "午休", "平静", "舒缓",
        "轻松", "兴奋", "忧郁", "空旷", "苦情", "KTV", "伤感", "怀旧",
        "激情", "清新", "唯美", "励志", "慵懒", "幸福", "抑郁", "寂寞",
        "清晨", "午后", "深夜", "下午", "夏天", "冬天", "春天", "秋天",
        "雨天", "晴天", "雪天", "校园", "咖啡馆", "酒吧", "酒馆", "公路",
        "旅行", "跑步", "瑜伽", "做饭", "洗澡", "失眠",
        "失恋", "回忆", "毕业", "婚礼", "圣诞节", "新年", "情人节",
        "舞曲", "慢摇", "弹唱", "练歌", "喧闹", "惬意", "动感", "悠扬",
        "轻快", "跳跃", "狂奔", "飞驰", "翱翔", "沉醉", "陶醉", "沉浸",
        "热血励志", "热血青春", "追梦", "奋斗", "向上", "力量", "震撼",
    }
    from collections import defaultdict, Counter as _Counter
    ar_genre_raw = defaultdict(_Counter)
    for sid_str, genres in genre_cache.items():
        if not genres:
            continue
        ar_names = all_song_artists.get(sid_str, all_song_artists.get(int(sid_str), []))
        if not ar_names:
            continue
        for a_name in ar_names:
            for g in genres:
                if g not in _NON_GENRE:
                    ar_genre_raw[a_name][g] += 1

    ar_new = 0
    for a_name, g_counter in ar_genre_raw.items():
        confident = [g for g, c in g_counter.items() if c >= 2]
        if not confident:
            continue
        existing = artist_cache.get(a_name, {})
        existing_genres = existing.get("genres", [])
        merged = list(dict.fromkeys(existing_genres + confident))
        artist_cache[a_name] = {"genres": merged, "song_count": sum(g_counter.values())}
        ar_new += 1

    save_json(ARTIST_CACHE, artist_cache)
    print(f"艺人缓存: 新增/更新 {ar_new} 位艺人")

    tagged_count = sum(1 for v in game_tag.values() if v)
    print(f"\n完成！新增 {hits} 首，总计曲风{len(genre_cache)}首 语种{len(lang_cache)}首 音游标签{tagged_count}首")


if __name__ == "__main__":
    main()
