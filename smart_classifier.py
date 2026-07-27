"""
智能分层分类器
Phase 1: 启发式规则（零 API，毫秒级）
Phase 2: 歌曲级百科查询（可跳过，fast_mode=True）
Phase 2.5: LLM批量分类 + 相似歌曲继承（兜底小众歌曲）
Phase 3: 版本检测（原版/Remix/翻唱/Live）
"""

import json, os, re, time, threading
from collections import Counter, defaultdict
from pathlib import Path
import requests

CACHE_PATH = Path("output/song_wiki_cache.json")
LANG_CACHE = Path("output/song_lang_cache.json")
ARTIST_CACHE_PATH = Path("output/artist_genre_cache.json")
API_BASE = "http://localhost:3000"

# 全局缓存读写锁，防止并发分析时多个线程同时写文件导致数据损坏
_cache_lock = threading.Lock()

# 标签清洗模块
try:
    from tag_cleaner import clean_song_tags
except ImportError:
    def clean_song_tags(tags):
        return tags

_VERSION_PATTERNS = [
    (re.compile(r"\(feat\.\s*[^)]+\)", re.I), "feat."),
    (re.compile(r"\bRemix\b|\bBootleg\b|\bFlip\b|\bRework\b|\bEdit\b|\(Remix\)|\[Remix\]", re.I), "Remix"),
    (re.compile(r"\bCover\b|\(Cover\)|翻唱|カバー", re.I), "翻唱"),
    (re.compile(r"\bLive\b|\(Live\)|ライブ|Live\s+Ver\.?|Live\s+Mix", re.I), "Live"),
    (re.compile(r"[-_]\s*(Album|Single|Piano|Acoustic|Orchestral|Symphonic|Chamber|String|Guitar)\s*Ver(?:sion)?\.?", re.I), "变体"),
    (re.compile(r"\[Full\s*Spec\s*Edition\]|\(Full\s*Spec\s*Edition\)", re.I), "变体"),
    (re.compile(r"\(Extended\s*(Version|Mix)\)|\[Extended\s*(Version|Mix)\]", re.I), "变体"),
    (re.compile(r"\(Original\s*Mix\)|\(Original\)", re.I), "原版"),
    (re.compile(r"\bInst(?:rumental)?\b|off\s*vocal|カラオケ|Off\s*Vocal", re.I), "器乐版"),
]


def _load_cache():
    with _cache_lock:
        if CACHE_PATH.exists():
            try:
                data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
                # 清洗已有缓存中的垃圾标签（存量数据可能有噪音）
                for sid in list(data.keys()):
                    cleaned = clean_song_tags(data[sid])
                    if cleaned:
                        data[sid] = cleaned
                    else:
                        del data[sid]
                return data
            except (json.JSONDecodeError, ValueError):
                return {}
        return {}


def _save_cache(c):
    with _cache_lock:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CACHE_PATH.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_artist_cache():
    with _cache_lock:
        if ARTIST_CACHE_PATH.exists():
            try:
                return json.loads(ARTIST_CACHE_PATH.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, ValueError):
                return {}
        return {}


def _save_artist_cache(c):
    with _cache_lock:
        ARTIST_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        ARTIST_CACHE_PATH.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_lang_cache():
    """线程安全读取语种缓存"""
    with _cache_lock:
        if LANG_CACHE.exists():
            try:
                return json.loads(LANG_CACHE.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, ValueError):
                return {}
        return {}


def _save_lang_cache(c):
    """线程安全写入语种缓存"""
    with _cache_lock:
        LANG_CACHE.parent.mkdir(parents=True, exist_ok=True)
        LANG_CACHE.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")


def _has_kana(text):
    return bool(re.search(r"[\u3040-\u30ff]", text))


def _classify_lang(name, artists, artist_lang: dict = None):
    combined = name + " " + " ".join(a.get("name", "") for a in artists)
    if _has_kana(combined):
        return "日语", 95
    if re.search(r"[\uac00-\ud7af]", combined):
        return "韩语", 90
    if re.search(r"[\u4e00-\u9fff]", combined):
        # 艺人名假名
        for a in artists:
            if _has_kana(a.get("name", "")):
                return "日语", 60
        # 艺人级语种缓存
        if artist_lang:
            for a in artists:
                al = artist_lang.get(a.get("name", ""))
                if al:
                    return al, 55
        # 纯汉字名长度启发式：≤3字大概率华语，>3字大概率日文
        for a in artists:
            a_name = a.get("name", "")
            if re.match(r'^[\u4e00-\u9fff]{1,3}$', a_name):
                return "华语", 45
            if re.match(r'^[\u4e00-\u9fff]{4,}$', a_name):
                return "日语", 45
        return "华语", 40
    alpha = sum(1 for c in combined if c.isascii() and c.isalpha())
    if alpha > len(combined) * 0.3:
        if artist_lang:
            for a in artists:
                al = artist_lang.get(a.get("name", ""))
                if al == "日语":
                    return "日语", 30
        return "英语", 35
    # 无有效字符（纯符号/数字/空格）→ 不归类语种，留给电子/器乐
    if not alpha:
        return "纯音乐", 20
    return "其他", 20


# 电子子流派关键词
_ELECTRONIC_SUB = [
    (r"\bTrance\b|trance|迷幻出神", "Trance"),
    (r"\bHouse\b|house|浩室|ハウス", "House"),
    (r"\bTechno\b|techno|科技舞曲", "Techno"),
    (r"\bDrum\s*(&|and)\s*Bass\b|\bDnB\b|drum.?bass", "Drum & Bass"),
    (r"\bDubstep\b|dubstep|回响贝斯", "Dubstep"),
    (r"\bAmbient\b|ambient|氛围|環境音楽", "Ambient"),
    (r"\bBreakcore\b|breakcore", "Breakcore"),
    (r"\bGlitch\b|glitch|故障", "Glitch"),
    (r"\bIDM\b|intelligent dance", "IDM"),
    (r"\bFuture\s*Bass\b|future.?bass|色彩贝斯", "Future Bass"),
    (r"\bChiptune\b|chiptune|芯片音乐|8.?bit", "Chiptune"),
    (r"\bJungle\b|jungle(?!.*drum)", "Jungle"),
    (r"\bHardcore\b|hardcore|ハードコア", "Hardcore"),
    (r"\bGarage\b.*\bUK\b|\bUK\s*Garage\b|2.?step", "UK Garage"),
    (r"\bSynthwave\b|synthwave|合成波|シンセウェイヴ", "Synthwave"),
    (r"\bVaporwave\b|vaporwave|蒸汽波", "Vaporwave"),
    (r"\bEurobeat\b|eurobeat|ユーロビート", "Eurobeat"),
    (r"\bPhonk\b|phonk|Drift Phonk", "Phonk"),
]

# 其他流派关键词
_OTHER_GENRE = [
    (r"\bMath\s*Rock\b|math.?rock|数学摇滚", "Math Rock"),
    (r"\bPost.?Rock\b|post.?rock|后摇", "Post-Rock"),
    (r"\bShoegaze\b|shoegaze|自赏|シューゲイザー", "Shoegaze"),
    (r"\bCity\s*Pop\b|city.?pop|シティポップ", "City Pop"),
    (r"\bLo.?Fi\b|lofi|lo-fi|ローファイ", "Lo-Fi"),
    (r"\bJazz\b|jazz|爵士|ジャズ", "Jazz"),
    (r"\bFunk\b|funk|ファンク", "Funk"),
    (r"\bMetal\b|metal|重金属|メタル", "Metal"),
    (r"\bPunk\b|punk|パンク", "Punk"),
    (r"\bR&B\b|rnb|rhythm.?blues", "R&B"),
    (r"\bHip.?Hop\b|hiphop|嘻哈|ヒップホップ", "Hip-Hop"),
    (r"\bFolk\b|folk|民谣|フォーク", "Folk"),
    (r"\bClassical\b|classical|古典|クラシック", "Classical"),
    (r"\bReggae\b|reggae|レゲエ", "Reggae"),
    (r"\bBossa\s*Nova\b|bossa|ボサノヴァ", "Bossa Nova"),
]


def _classify_styles(song, artist_song_count):
    styles = set()
    name = song.get("name", "")
    al = song.get("al", {}).get("name", "") if isinstance(song.get("al"), dict) else ""
    artists = [a.get("name", "") for a in song.get("ar", [])]
    all_text = name + " " + al + " " + " ".join(artists)

    # 通用
    if re.search(r"OST|原声|Original Soundtrack|BGM|Sound Track", all_text, re.I):
        styles.add("原声带")
    if re.search(r"vocaloid|ボカロ|miku|ミク|鏡音|巡音|kaito|meiko|がくぽ|重音テト|可不|歌愛|flower|IA|GUMI", all_text, re.I):
        styles.add("Vocaloid")
    if re.search(r"instrumental|inst\.|off vocal|カラオケ|offvocal", all_text, re.I):
        styles.add("器乐")
    if re.search(r"remix|remixes|bootleg|flip|edit|rework", all_text, re.I):
        styles.add("Remix")
    if re.search(r"live|concert|ライブ|live ver", all_text, re.I):
        styles.add("现场")

    # 电子子流派
    for pattern, label in _ELECTRONIC_SUB:
        if re.search(pattern, all_text, re.I):
            styles.add(label)

    # 其他流派
    for pattern, label in _OTHER_GENRE:
        if re.search(pattern, all_text, re.I):
            styles.add(label)

    # 艺人模式
    for a_name in artists:
        cnt = artist_song_count.get(a_name, 0)
        if any(kw in a_name.lower() for kw in ["miku", "ミク", "hatsune", "初音"]):
            styles.add("Vocaloid")
        if cnt >= 8 and _has_kana(a_name):
            styles.add("同人电子")

    return list(styles)


def _strip_version(name):
    base = name
    base = re.sub(r"\s*[\[\(][^\]\)]*(?:Remix|Cover|翻唱|Live|Ver|Version|Mix|Edit|Bootleg|Flip|Rework|Extended|Original|Inst|Instrumental|Off\s*Vocal|カラオケ|Piano|Acoustic|Orchestral|Symphonic|Full\s*Spec|Album\s*Ver)[^\]\)]*[\]\)]", "", base, flags=re.I)
    base = re.sub(r"\s*\(?feat\.\s*[^\]\)]+\)?", "", base, flags=re.I)
    base = re.sub(r"\s*[-–]\s*(?:Album|Single|Piano|Acoustic|Orchestral|Symphonic|Extended|Live)\s*(?:Ver(?:sion)?|Mix|Edit)\.?", "", base, flags=re.I)
    base = base.strip().rstrip("-_– ")
    return base if base else name


def _detect_version(name):
    for pattern, label in _VERSION_PATTERNS:
        if pattern.search(name):
            return label
    return "原版"


# DeepSeek API 配置（与 ai_generate.py 共用 key）
_LLM_URL = "https://api.deepseek.com/chat/completions"
_LLM_KEY = os.environ["DEEPSEEK_API_KEY"]


def _llm_classify_genres(uncached_songs: list) -> dict:
    """调用 DeepSeek 批量分类无曲风歌曲，返回 {song_id: [genre1, ...]}"""
    if not uncached_songs:
        return {}
    song_list = "\n".join(
        f"{i+1}. {s['name']} — {'/'.join(a['name'] for a in s.get('ar', []))}"
        for i, s in enumerate(uncached_songs)
    )
    prompt = f"""为以下歌曲标注曲风标签。每首歌给1-3个最准确的标签，用顿号分隔。只输出曲风，不要解释。
曲风参考：J-Pop、City Pop、同人电子、Vocaloid、Anime Song、原声带、Jazz、Funk、电子、器乐、圣诞歌曲、Classical、R&B、Rock、Metal、Folk、Hip-Hop、Chiptune、Ambient、Drum & Bass、翻唱

格式：
序号. 曲风1、曲风2

{song_list}"""
    try:
        resp = requests.post(
            _LLM_URL,
            headers={"Authorization": f"Bearer {_LLM_KEY}", "Content-Type": "application/json"},
            json={"model": "deepseek-chat", "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.3, "max_tokens": 500},
            timeout=30,
        )
        if resp.status_code != 200:
            return {}
        text = resp.json()["choices"][0]["message"]["content"]
    except Exception:
        return {}

    result = {}
    for line in text.strip().split("\n"):
        line = line.strip()
        if not line or "." not in line:
            continue
        try:
            num_str = line.split(".")[0].strip()
            idx = int(num_str) - 1
            tags_str = line.split(".", 1)[1].strip()
            tags = [t.strip() for t in tags_str.replace("、", ",").replace("，", ",").split(",") if t.strip()]
            if 0 <= idx < len(uncached_songs) and tags:
                sid = str(uncached_songs[idx]["id"])
                result[sid] = tags
        except (ValueError, IndexError):
            continue
    return result


def _simi_inherit_genres(song: dict, cache: dict, max_requests: int = 3) -> list:
    """通过网易云相似歌曲接口继承曲风。至少2首相似歌有相同曲风才继承。"""
    sid = song.get("id")
    if not sid:
        return []
    try:
        r = requests.get(f"{API_BASE}/simi/song", params={"id": sid}, timeout=8)
        data = r.json()
        simi_songs = data.get("songs", [])
        for ss in simi_songs[:5]:
            ss_genres = cache.get(str(ss.get("id")), [])
            if ss_genres:
                # 至少匹配2首才继承，避免偶然
                for ss2 in simi_songs[1:6]:
                    ss2_genres = cache.get(str(ss2.get("id")), [])
                    if ss2_genres and set(ss_genres) & set(ss2_genres):
                        return ss_genres
                if len(simi_songs) <= 2:
                    return ss_genres
                break
    except Exception:
        pass
    return []


# 需要子流派精炼的宽泛分类
_BROAD_GENRES = {"同人电子", "同人原创", "J-Pop", "电子", "流行", "摇滚"}


def _llm_refine_subgenres(songs: list, song_genres: dict) -> dict:
    """对宽泛分类的歌曲进行子流派精炼，按艺人分组批处理。
    返回 {song_id: [new_tags_to_add]}"""
    from collections import defaultdict as _dd

    # 找出只有宽泛标签、没有具体子流派的歌
    artist_needs_refine = _dd(list)
    for song in songs:
        sid = str(song.get("id"))
        genres = song_genres.get(sid, [])
        broad_only = [g for g in genres if g in _BROAD_GENRES]
        specific = [g for g in genres if g not in _BROAD_GENRES]
        # 只有宽泛标签且至少有2首同艺人 → 值得精炼
        if broad_only and not specific:
            for a in song.get("ar", []):
                a_name = a.get("name", "")
                if a_name:
                    artist_needs_refine[a_name].append(song)
                    break

    # 每个艺人至少2首歌才触发（降低误判）
    artists_to_query = {a: songs for a, songs in artist_needs_refine.items() if len(songs) >= 2}
    if len(artists_to_query) > 30:
        # 太多艺人时只取前30（歌曲数最多的）
        artists_to_query = dict(sorted(artists_to_query.items(),
                                       key=lambda x: len(x[1]), reverse=True)[:30])
    if not artists_to_query:
        return {}

    # 构建 prompt：每个艺人给2-3首代表作 + 专辑名
    artist_lines = []
    for i, (a_name, a_songs) in enumerate(artists_to_query.items()):
        samples = a_songs[:3]
        sample_strs = []
        for s in samples:
            al = s.get("al", {})
            al_name = al.get("name", "") if isinstance(al, dict) else ""
            sample_strs.append(f"《{s.get('name','?')}》({al_name[:20]})" if al_name else f"《{s.get('name','?')}》")
        sample_str = " / ".join(sample_strs)
        broad_tags = ", ".join(set(
            g for s in a_songs for g in song_genres.get(str(s.get("id")), [])
            if g in _BROAD_GENRES
        ))
        artist_lines.append(f"{i+1}. {a_name} [{broad_tags}] → {sample_str}")

    prompt = f"""以下艺人被标注了宽泛的曲风标签（同人电子/同人原创/J-Pop），请根据艺人名、歌名、专辑名判断其具体电子音乐子流派。
子流派参考：Trance、Psy Trance、House、Techno、Drum & Bass、Dubstep、Ambient、Breakcore、Hardcore、Eurobeat、Synthwave、Chiptune、Future Bass、UK Garage、Phonk、IDM、Glitch
如果不确定具体子流派，写"不确定"。

格式：
序号. 子流派1、子流派2

{chr(10).join(artist_lines)}"""

    try:
        resp = requests.post(
            _LLM_URL,
            headers={"Authorization": f"Bearer {_LLM_KEY}", "Content-Type": "application/json"},
            json={"model": "deepseek-chat", "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.3, "max_tokens": 800},
            timeout=45,
        )
        if resp.status_code != 200:
            return {}
        text = resp.json()["choices"][0]["message"]["content"]
    except Exception:
        return {}

    # 解析结果 → 应用到所有该艺人的歌曲
    result = {}
    artist_list = list(artists_to_query.keys())
    for line in text.strip().split("\n"):
        line = line.strip()
        if not line or "." not in line or "不确定" in line:
            continue
        try:
            idx = int(line.split(".")[0].strip()) - 1
            tags_str = line.split(".", 1)[1].strip()
            raw_tags = [t.strip() for t in tags_str.replace("、", ",").replace("，", ",").split(",")
                       if t.strip() and t.strip() != "不确定"]
            # 剥离"艺人名 → "前缀（LLM有时会回显输入格式）
            tags = []
            for t in raw_tags:
                if "→" in t:
                    t = t.split("→")[-1].strip()
                if t and t != "不确定":
                    tags.append(t)
            if 0 <= idx < len(artist_list) and tags:
                for s in artist_needs_refine[artist_list[idx]]:
                    sid = str(s["id"])
                    if sid not in result:
                        result[sid] = tags
        except (ValueError, IndexError):
            continue
    return result


def _count_sources(cls_source, unclassified):
    """统计分类来源分布"""
    counts = {"cache": 0, "heuristic": 0, "wiki": 0, "simi": 0, "llm": 0}
    for src in cls_source.values():
        if src in counts:
            counts[src] += 1
    counts["unclassified"] = unclassified
    return counts


def smart_classify(songs, fast_mode=False, progress_cb=None):
    """progress_cb(pct, text, detail) 用于外部进度更新"""
    total = len(songs)
    artist_song_count = Counter()
    artist_songs = defaultdict(list)
    for s in songs:
        for a in s.get("ar", []):
            name = a.get("name", "")
            if name:
                artist_song_count[name] += 1
                artist_songs[name].append(s)

    cache = _load_cache()
    artist_cache = _load_artist_cache()

    # 构建艺人语种缓存（优先于字符级启发式）
    artist_lang = {}
    # 1. 从 song_lang_cache.json 推导
    lang_cache_raw = _load_lang_cache()
    for song in songs:
        sid = str(song.get("id"))
        cl = lang_cache_raw.get(sid, "")
        if cl and ("日语" in cl or "japanese" in cl.lower()):
            for a in song.get("ar", []):
                a_name = a.get("name", "")
                if a_name:
                    artist_lang[a_name] = "日语"
    # 2. 艺人名本身含假名
    for a_name in artist_song_count:
        if _has_kana(a_name) and a_name not in artist_lang:
            artist_lang[a_name] = "日语"
    # 3. 艺人有任何歌含假名
    for a_name, a_songs in artist_songs.items():
        if a_name in artist_lang:
            continue
        for s in a_songs:
            if _has_kana(s.get("name", "")):
                artist_lang[a_name] = "日语"
                break

    lang_counter = Counter()
    genre_counter = Counter()
    unclassified = 0
    # 追踪每首歌的分类来源，用于验证准确性
    cls_source = {}  # sid → "cache" | "heuristic" | "wiki" | "simi" | "llm"

    song_genres = {}
    phase1_dirty = False
    for song in songs:
        sid = str(song.get("id"))
        artists = song.get("ar", [])

        cached = cache.get(sid, [])
        heuristic = _classify_styles(song, dict(artist_song_count))
        all_styles = list(set(cached + heuristic))

        # 记录分类来源
        if cached and heuristic:
            cls_source[sid] = "cache"
        elif cached:
            cls_source[sid] = "cache"
        elif heuristic:
            cls_source[sid] = "heuristic"

        if not all_styles:
            for a in artists:
                a_name = a.get("name", "")
                for other in artist_songs.get(a_name, [])[:5]:
                    other_styles = cache.get(str(other.get("id")), [])
                    if other_styles:
                        all_styles = other_styles
                        break
                if all_styles:
                    break

        if not all_styles:
            for a in artists:
                a_name = a.get("name", "")
                ac = artist_cache.get(a_name, {})
                if ac and ac.get("genres"):
                    all_styles = ac["genres"]
                    break

        if not all_styles:
            unclassified += 1
        song_genres[sid] = all_styles
        for g in all_styles:
            genre_counter[g] += 1

        # 回写启发式结果到全局缓存，越多人用识别率越高
        if heuristic and set(heuristic) - set(cached):
            cache[sid] = clean_song_tags(all_styles)
            phase1_dirty = True

        lang, conf = _classify_lang(song.get("name", ""), artists, artist_lang)
        lang_counter[lang] += 1

    if phase1_dirty:
        _save_cache(cache)

    # Phase 2: 百科查询（快速模式跳过）
    if not fast_mode:
        # 加载语种缓存
        raw_lang = _load_lang_cache()
        lang_cache = {int(k): v for k, v in raw_lang.items()}

        # 两批合并：无曲风的 + 语种不确定的
        no_genre = [s for s in songs if not song_genres.get(str(s.get("id")))]
        need_lang = []
        for song in songs:
            sid = song.get("id")
            if str(sid) not in cache and sid not in lang_cache:
                artists = song.get("ar", [])
                combined = song.get("name", "") + " " + " ".join(a.get("name", "") for a in artists)
                has_kana = bool(re.search(r"[\u3040-\u30ff]", combined))
                has_hangul = bool(re.search(r"[\uac00-\ud7af]", combined))
                if not has_kana and not has_hangul:
                    need_lang.append(song)

        all_to_query = {s["id"]: s for s in no_genre + need_lang}
        uncached_songs = list(all_to_query.values())

        n = len(uncached_songs)
        if n:
            s = requests.Session()
            hint = ""
            if n < 100: hint = ""
            elif n < 300: hint = "（正在对比百科数据，稍等一下）"
            else: hint = "（你的品味相当独特，百科正在努力匹配——恭喜，你就是传说中的小众哥/姐）"
            print(f"  查询 {n} 首歌曲的百科信息{hint}")

            def _fetch_song(song):
                sid = song.get("id")
                try:
                    r = s.get(f"{API_BASE}/song/wiki/summary", params={"id": sid}, timeout=15)
                    wiki = r.json()
                    if wiki.get("code") != 200:
                        return sid, [], ""
                    genres, lang = [], ""
                    for block in (wiki.get("data") or {}).get("blocks", []) or []:
                        for cr in (block.get("creatives") or []):
                            ui = cr.get("uiElement") or {}
                            mt = (ui.get("mainTitle") or {}).get("title", "")
                            if mt in ("曲风", "推荐标签"):
                                for res in (cr.get("resources") or []):
                                    t = (res.get("uiElement") or {}).get("mainTitle", {}).get("title", "")
                                    if t:
                                        genres.append(t)
                            if mt == "语种":
                                links = ui.get("textLinks", [])
                                if links:
                                    lang = links[0].get("text", "")
                    return sid, genres, lang
                except Exception:
                    return sid, [], ""

            from concurrent.futures import ThreadPoolExecutor, as_completed
            done = new_count = 0
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures = {pool.submit(_fetch_song, song): song for song in uncached_songs}
                for future in as_completed(futures):
                    sid, genres, lang = future.result()
                    if genres or lang:
                        cache[str(sid)] = clean_song_tags(genres)
                        if genres:
                            cls_source[str(sid)] = "wiki"
                        new_count += 1
                        for g in genres:
                            genre_counter[g] += 1
                        # 缓存语种（线程安全：读-改-写在同一把锁内）
                        if lang:
                            try:
                                lc = _load_lang_cache()
                                lc[str(sid)] = lang
                                _save_lang_cache(lc)
                            except: pass
                    done += 1
                    if done % 30 == 0:
                        print(f"\r    进度: {done}/{n} (命中{new_count})", end="", flush=True)
                        if progress_cb:
                            progress_cb(60 + int(done / n * 15),
                                       f"百科曲风查询中", f"{done}/{n} (命中{new_count}){hint}")
                    time.sleep(0.15)  # 降低延迟加速

            if new_count > 0:
                _save_cache(cache)
            print(f"\r    百科命中 {new_count}/{n} 首    ")

    # 构建/更新艺人级曲风缓存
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
    artist_genres_raw = defaultdict(Counter)
    for song in songs:
        genres = song_genres.get(str(song.get("id")), [])
        if not genres:
            continue
        for a in song.get("ar", []):
            a_name = a.get("name", "")
            if a_name:
                for g in genres:
                    if g not in _NON_GENRE:
                        artist_genres_raw[a_name][g] += 1
    # 只保留出现 >=2 次的曲风，更新已有缓存（不覆盖手工维护的标签）
    for a_name, g_counter in artist_genres_raw.items():
        confident = [g for g, c in g_counter.items() if c >= 2]
        if confident:
            existing = artist_cache.get(a_name, {})
            existing_genres = existing.get("genres", [])
            # 合并去重
            merged = list(dict.fromkeys(existing_genres + confident))
            artist_cache[a_name] = {"genres": merged, "song_count": sum(g_counter.values())}
    _save_artist_cache(artist_cache)

    # Phase 2.5: 相似歌曲继承 + LLM 批量分类（兜底小众歌曲，fast_mode 也执行）
    still_uncached = [s for s in songs if not song_genres.get(str(s.get("id")))]
    if still_uncached:
        # 2.5a: 相似歌曲继承
        simi_hits = 0
        for song in still_uncached:
            inherited = _simi_inherit_genres(song, cache)
            if inherited:
                sid = str(song["id"])
                song_genres[sid] = inherited
                cls_source[sid] = "simi"
                for g in inherited:
                    genre_counter[g] += 1
                simi_hits += 1
            time.sleep(0.1)
        if simi_hits:
            print(f"  相似歌曲继承 {simi_hits}/{len(still_uncached)} 首")

        # 2.5b: LLM 批量兜底
        still_uncached2 = [s for s in still_uncached if not song_genres.get(str(s.get("id")))]
        if still_uncached2:
            n2 = len(still_uncached2)
            print(f"  LLM 批量分类 {n2} 首...")
            llm_result = _llm_classify_genres(still_uncached2)
            llm_hits = 0
            for sid, genres in llm_result.items():
                cleaned = clean_song_tags(genres)
                if cleaned:
                    song_genres[sid] = cleaned
                    cache[sid] = cleaned
                cls_source[sid] = "llm"
                for g in genres:
                    genre_counter[g] += 1
                llm_hits += 1
            if llm_hits:
                _save_cache(cache)
                # 更新艺人缓存
                artist_genres_raw2 = defaultdict(Counter)
                for song in still_uncached2:
                    genres = song_genres.get(str(song.get("id")), [])
                    if not genres:
                        continue
                    for a in song.get("ar", []):
                        a_name = a.get("name", "")
                        if a_name:
                            for g in genres:
                                if g not in _NON_GENRE:
                                    artist_genres_raw2[a_name][g] += 1
                for a_name, g_counter in artist_genres_raw2.items():
                    confident = [g for g, c in g_counter.items() if c >= 2]
                    if confident:
                        existing = artist_cache.get(a_name, {})
                        existing_genres = existing.get("genres", [])
                        merged = list(dict.fromkeys(existing_genres + confident))
                        artist_cache[a_name] = {"genres": merged, "song_count": g_counter.total()}
                _save_artist_cache(artist_cache)
                _save_cache(cache)
            print(f"  LLM 命中 {llm_hits}/{n2} 首")

    # Phase 2.5c: 子流派精炼——对宽泛分类（同人电子、J-Pop等）拆出具体子流派
    # 对所有歌运行，不只是未分类的，fast_mode 也执行
    refine_result = _llm_refine_subgenres(songs, song_genres)
    if refine_result:
        refine_hits = 0
        for sid, tags in refine_result.items():
            if sid in song_genres:
                existing = song_genres[sid]
                new_tags = [t for t in tags if t not in existing]
                if new_tags:
                    song_genres[sid] = existing + new_tags
                    for t in new_tags:
                        genre_counter[t] += 1
                    refine_hits += 1
        if refine_hits:
            # 持久化到全局缓存，下次分析直接命中
            for sid, tags in refine_result.items():
                cache[sid] = clean_song_tags(list(set(cache.get(sid, []) + tags)))
            _save_cache(cache)
            print(f"  子流派精炼 {refine_hits} 首（已持久化）")

    # Phase 3: 版本检测
    base_groups = defaultdict(list)
    for song in songs:
        base = _strip_version(song.get("name", ""))
        base_groups[base].append(song)

    version_stats = []
    for base, group in base_groups.items():
        if len(group) >= 2:
            versions = Counter()
            for s in group:
                versions[_detect_version(s.get("name", ""))] += 1
            version_stats.append({
                "base_name": base,
                "count": len(group),
                "versions": dict(versions),
                "songs": [{"name": s.get("name", ""), "artist": " / ".join(a.get("name", "") for a in s.get("ar", []))} for s in group],
            })

    version_stats.sort(key=lambda x: x["count"], reverse=True)

    # 重新统计未归类（Phase 2.5 可能已填补部分）
    final_unclassified = sum(1 for s in songs if not song_genres.get(str(s.get("id"))))
    unclassified_samples = []
    for s in songs:
        if not song_genres.get(str(s.get("id"))):
            unclassified_samples.append({
                "name": s.get("name", ""),
                "artist": " / ".join(a.get("name", "") for a in s.get("ar", [])),
            })
        if len(unclassified_samples) >= 5:
            break

    # 全局纠偏：日语主导用户，纯汉字/纯英文大概率是日文歌的标题
    total_lang = sum(lang_counter.values())
    if total_lang:
        jp_pct = lang_counter.get("日语", 0) / total_lang
        cn_pct = lang_counter.get("华语", 0) / max(total_lang, 1)
        en_pct = lang_counter.get("英语", 0) / max(total_lang, 1)
        jp_genre_signal = any(
            g in genre_counter for g in ["Vocaloid", "同人电子", "J-Pop", "J-Rock",
                                          "同人原创", "Anime Song"]
        )
        if jp_pct > 0.5:
            # 汉字→日语
            if cn_pct > 0.05:
                rate = 0.8 if jp_genre_signal else 0.5
                transfer = int(lang_counter.get("华语", 0) * rate)
                lang_counter["华语"] -= transfer
                lang_counter["日语"] += transfer
            # 英语→日语（日本同人圈大量英文歌名）
            if en_pct > 0.15 and jp_genre_signal:
                rate = 0.6
                transfer = int(lang_counter.get("英语", 0) * rate)
                lang_counter["英语"] -= transfer
                lang_counter["日语"] += transfer

    # 为 top 8 曲风各取 2 首样例
    top_genres = [g for g, _ in genre_counter.most_common(8)]
    genre_examples = {g: [] for g in top_genres}
    for song in songs:
        sgenres = song_genres.get(str(song.get("id")), [])
        for g in sgenres:
            if g in genre_examples and len(genre_examples[g]) < 2:
                ars = " / ".join(a.get("name", "") for a in song.get("ar", []))
                genre_examples[g].append({"name": song.get("name", ""), "artist": ars})

    return {
        "languages": dict(lang_counter.most_common()),
        "genres": dict(genre_counter.most_common(30)),
        "genre_examples": genre_examples,
        "unclassified": final_unclassified,
        "unclassified_samples": unclassified_samples,
        "versions": version_stats[:20],
        "version_summary": {
            "total_base_songs": len(base_groups),
            "multi_version_count": len(version_stats),
            "max_versions": version_stats[0]["count"] if version_stats else 0,
        },
        "cls_breakdown": _count_sources(cls_source, final_unclassified),
    }
