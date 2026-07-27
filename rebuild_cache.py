"""批量精炼全局缓存——电子子流派拆分 + 音游来源反向匹配"""
import json, os, sys, time
from collections import defaultdict, Counter
from pathlib import Path
import requests

sys.path.insert(0, str(Path(__file__).parent))

CACHE = Path("output/song_wiki_cache.json")
GAME_TAG = Path("output/song_game_tag.json")
API = "http://localhost:3000"
LLM_URL = "https://api.deepseek.com/chat/completions"
LLM_KEY = os.environ["DEEPSEEK_API_KEY"]

_BROAD_GENRES = {"同人电子", "同人原创", "J-Pop", "电子", "流行", "摇滚"}
_ELECTRONIC_SUBS = {
    "Trance", "Psy Trance", "House", "Techno", "Drum & Bass", "DnB",
    "Dubstep", "Ambient", "Breakcore", "Hardcore", "Eurobeat",
    "Synthwave", "Vaporwave", "Chiptune", "Future Bass", "UK Garage",
    "Phonk", "Glitch", "IDM",
}


def load_json(path: Path):
    if path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def main():
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    # 1. 加载缓存，找出需要精炼的歌
    wiki = load_json(CACHE)
    print(f"加载歌曲缓存: {len(wiki)} 首")

    needs_refine = {}  # sid → [broad tags]
    for sid_str, genres in wiki.items():
        broad = [g for g in genres if g in _BROAD_GENRES]
        specific = [g for g in genres if g not in _BROAD_GENRES and g not in _ELECTRONIC_SUBS]
        has_electronic_sub = any(g in _ELECTRONIC_SUBS for g in genres)
        if broad and not has_electronic_sub:
            needs_refine[sid_str] = broad

    print(f"需要精炼的歌: {len(needs_refine)} 首")

    # 2. 收集艺人信息：从 raw_data.json + API
    song_artist = {}  # sid_str → [artist_names]
    out_dir = Path("output")
    for uid_dir in out_dir.iterdir():
        if not uid_dir.is_dir():
            continue
        rp = uid_dir / "raw_data.json"
        if not rp.exists():
            continue
        try:
            with open(rp, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            continue
        for song in raw.get("liked_songs", []):
            sid = str(song.get("id"))
            if sid in needs_refine and sid not in song_artist:
                ars = [a.get("name", "") for a in song.get("ar", []) if a.get("name")]
                if ars:
                    song_artist[sid] = ars

    print(f"从本地数据匹配艺人: {len(song_artist)} 首")

    missing = len(needs_refine) - len(song_artist)
    if missing:
        print(f"无本地艺人信息: {missing} 首（跳过，后续分析中逐步覆盖）")

    print(f"总艺人匹配: {len(song_artist)} 首")

    # 4. 按艺人分组（每个艺人至少 2 首才精炼）
    artist_songs = defaultdict(list)
    for sid_str, _ in needs_refine.items():
        ars = song_artist.get(sid_str, [])
        if not ars:
            continue
        # 取第一个艺人（合作歌曲只归给主艺人）
        artist_songs[ars[0]].append(sid_str)

    qualified = {a: sids for a, sids in artist_songs.items() if len(sids) >= 2}
    print(f"符合条件的艺人: {len(qualified)} 位，共 {sum(len(v) for v in qualified.values())} 首")

    if not qualified:
        print("没有需要精炼的艺人，退出")
        return

    # 5. 分批调用 LLM（每批 30 艺人）
    artist_list = sorted(qualified.keys(), key=lambda a: len(qualified[a]), reverse=True)
    total_refined = 0

    for batch_start in range(0, len(artist_list), 30):
        batch = artist_list[batch_start:batch_start + 30]
        # 构建 prompt
        lines = []
        for i, a_name in enumerate(batch):
            sids = artist_songs[a_name]
            sample_sids = sids[:3]
            # 用 song/detail 获取歌名（如果本地没有）
            sample_names = []
            for sid in sample_sids:
                # 从 needs_refine 的 key 就是 sid_str
                sample_names.append(f"ID:{sid}")
            lines.append(f"{i + 1}. {a_name} [{len(sids)}首] → {', '.join(sample_names)}")

        prompt = f"""以下艺人被标注了宽泛的曲风标签（同人电子/同人原创/J-Pop等），请根据艺人名判断其具体电子音乐子流派。
子流派参考：Trance、Psy Trance、House、Techno、Drum & Bass、Dubstep、Ambient、Breakcore、Hardcore、Eurobeat、Synthwave、Chiptune、Future Bass、UK Garage、Phonk、IDM、Glitch
如果不确定具体子流派，写"不确定"。

格式：
序号. 子流派1、子流派2

{chr(10).join(lines)}"""

        try:
            resp = requests.post(
                LLM_URL,
                headers={"Authorization": f"Bearer {LLM_KEY}", "Content-Type": "application/json"},
                json={"model": "deepseek-chat", "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.3, "max_tokens": 800},
                timeout=45,
            )
            if resp.status_code != 200:
                print(f"  LLM 批次 {batch_start // 30 + 1} 失败: {resp.status_code}")
                continue
            text = resp.json()["choices"][0]["message"]["content"]
        except Exception as e:
            print(f"  LLM 批次错误: {e}")
            continue

        # 解析结果
        batch_hits = 0
        for line in text.strip().split("\n"):
            line = line.strip()
            if not line or "." not in line or "不确定" in line:
                continue
            try:
                idx = int(line.split(".")[0].strip()) - 1
                tags_str = line.split(".", 1)[1].strip()
                raw_tags = [t.strip() for t in tags_str.replace("、", ",").replace("，", ",").split(",")
                           if t.strip() and t.strip() != "不确定"]
                tags = []
                for t in raw_tags:
                    if "→" in t: t = t.split("→")[-1].strip()
                    if t and t != "不确定": tags.append(t)
                if 0 <= idx < len(batch) and tags:
                    for sid_str in artist_songs[batch[idx]]:
                        existing = wiki.get(sid_str, [])
                        new_tags = [t for t in tags if t not in existing]
                        if new_tags:
                            wiki[sid_str] = existing + new_tags
                            batch_hits += 1
            except (ValueError, IndexError):
                continue

        total_refined += batch_hits
        batch_num = batch_start // 30 + 1
        total_batches = (len(artist_list) + 29) // 30
        print(f"  批次 {batch_num}/{total_batches}: {batch_hits} 首精炼")
        save_json(CACHE, wiki)
        time.sleep(1)

    print(f"\n完成！共精炼 {total_refined} 首，缓存总计 {len(wiki)} 首")


def reverse_match_game_tags():
    """反向匹配音游来源：利用已知音游标签，通过相似歌曲推演未知歌的游戏来源"""
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

    wiki = load_json(CACHE)
    game_tags = load_json(GAME_TAG)

    # 找出"节奏游戏音乐"标签但无具体游戏来源的歌
    rhythm_only = {}
    for sid_str, genres in wiki.items():
        has_rhythm = any("节奏游戏" in g or "音游" in g or "Rhythm Game" in g for g in genres)
        has_game_source = sid_str in game_tags and len(game_tags[sid_str]) > 0
        if has_rhythm and not has_game_source:
            rhythm_only[sid_str] = genres

    print(f"'节奏游戏'标签的歌: {len(rhythm_only)} 首（无具体游戏来源）")

    if not rhythm_only:
        print("无需匹配")
        return

    # 收集本地有艺人信息的歌（从 raw_data.json）
    song_artist = {}
    for uid_dir in Path("output").iterdir():
        if not uid_dir.is_dir(): continue
        rp = uid_dir / "raw_data.json"
        if not rp.exists(): continue
        try:
            with open(rp, encoding="utf-8") as f:
                raw = json.load(f)
            for s in raw.get("liked_songs", []):
                sid = str(s.get("id"))
                if sid in rhythm_only and sid not in song_artist:
                    ars = [a.get("name", "") for a in s.get("ar", []) if a.get("name")]
                    if ars: song_artist[sid] = ars
        except: pass

    print(f"本地有艺人信息: {len(song_artist)} 首")

    # 对每首调用 simi/song，继承已知音游标签
    matched = 0
    for i, (sid_str, genres) in enumerate(rhythm_only.items()):
        try:
            r = requests.get(f"{API}/simi/song", params={"id": int(sid_str)}, timeout=8)
            simi_songs = r.json().get("songs", [])
        except Exception:
            continue

        # 统计相似歌曲的音游来源
        game_votes = Counter()
        for ss in simi_songs[:10]:
            ssid = str(ss.get("id"))
            ss_tags = game_tags.get(ssid, [])
            for t in ss_tags:
                game_votes[t] += 1

        if game_votes:
            # 至少 2 首相似歌来自同一游戏才继承
            best_game, best_count = game_votes.most_common(1)[0]
            if best_count >= 2:
                game_tags[sid_str] = list(set(game_tags.get(sid_str, []) + [best_game]))
                matched += 1

        if (i + 1) % 20 == 0:
            print(f"  进度: {i + 1}/{len(rhythm_only)} (匹配 {matched})")
            save_json(GAME_TAG, game_tags)

        time.sleep(0.15)

    save_json(GAME_TAG, game_tags)
    new_total = sum(1 for v in game_tags.values() if v)
    print(f"反向匹配: {matched}/{len(rhythm_only)} 首，全局音游标签总计 {new_total} 首")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--genre", action="store_true", help="电子子流派精炼")
    ap.add_argument("--game", action="store_true", help="音游来源反向匹配")
    ap.add_argument("--all", action="store_true", help="全部")
    args = ap.parse_args()

    if args.genre or args.all:
        main()
    if args.game or args.all:
        reverse_match_game_tags()
