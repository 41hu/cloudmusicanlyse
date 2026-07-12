"""
网易云音乐数据获取模块
通过本地 NeteaseCloudMusicApi 服务获取红心歌单数据
"""

import base64
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import requests

API_BASE = "http://localhost:3000"
API_SERVER_PROCESS = None
NODE_EXE = os.environ.get("NODE_EXE", "node")
API_MAIN = os.environ.get("NCM_API_MAIN", "")  # NeteaseCloudMusicApi/app.js 的路径

_session = requests.Session()


def start_api_server() -> bool:
    global API_SERVER_PROCESS
    try:
        requests.get(f"{API_BASE}/login/status", timeout=2)
        return True
    except requests.ConnectionError:
        pass

    print("正在启动网易云 API 服务...")
    API_SERVER_PROCESS = subprocess.Popen(
        [NODE_EXE, API_MAIN],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        time.sleep(0.5)
        try:
            requests.get(f"{API_BASE}/login/status", timeout=2)
            return True
        except requests.ConnectionError:
            continue
    print("API 服务启动超时")
    return False


def stop_api_server():
    global API_SERVER_PROCESS
    if API_SERVER_PROCESS:
        API_SERVER_PROCESS.terminate()
        API_SERVER_PROCESS = None


def _api(method: str, path: str, params: dict = None) -> dict:
    url = f"{API_BASE}{path}"
    if params is None:
        params = {}
    params = {k: v for k, v in params.items() if v is not None}
    if method.upper() == "GET":
        resp = _session.get(url, params=params, timeout=30)
    else:
        resp = _session.post(url, data=params, timeout=30)
    try:
        return resp.json()
    except json.JSONDecodeError:
        return {"_error": resp.text}


def get_user_playlists(uid: int) -> list[dict]:
    result = _api("GET", "/user/playlist", {"uid": uid})
    return result.get("playlist", [])


def find_liked_playlist(uid: int) -> Optional[dict]:
    playlists = get_user_playlists(uid)
    for pl in playlists:
        if pl.get("specialType") == 5 or pl.get("name") == "我喜欢的音乐":
            return pl
    return None


def get_playlist_detail(playlist_id: int) -> dict:
    result = _api("GET", "/playlist/detail", {"id": playlist_id})
    return result.get("playlist", {})


def get_playlist_track_all(playlist_id: int, offset: int = 0, limit: int = 1000) -> dict:
    result = _api("GET", "/playlist/track/all",
                  {"id": playlist_id, "limit": limit, "offset": offset})
    return result


def search_users(keyword: str, limit: int = 10) -> list[dict]:
    result = _api("GET", "/search", {"keywords": keyword, "type": 1002, "limit": limit})
    users = result.get("result", {}).get("userprofiles", [])
    return [{
        "uid": u.get("userId"), "nickname": u.get("nickname", "未知"),
        "avatar": u.get("avatarUrl", ""), "signature": u.get("signature", ""),
        "gender": "男" if u.get("gender") == 1 else "女" if u.get("gender") == 2 else "",
    } for u in users]


def resolve_uid(input_str: str) -> Optional[tuple]:
    if input_str.isdigit():
        return int(input_str), None
    users = search_users(input_str)
    if not users:
        print(f"未找到昵称包含「{input_str}」的用户")
        return None
    if len(users) == 1:
        u = users[0]
        print(f"找到用户: {u['nickname']} (UID: {u['uid']})")
        return u["uid"], u["nickname"]
    print(f"\n找到 {len(users)} 个匹配「{input_str}」的用户：")
    for i, u in enumerate(users):
        extra = f" - {u['signature'][:30]}" if u.get("signature") else ""
        print(f"  [{i+1}] {u['nickname']} (UID: {u['uid']}){u.get('gender', '')}{extra}")
    while True:
        try:
            idx = int(input(f"\n请选择 (1-{len(users)}): ").strip()) - 1
            if 0 <= idx < len(users):
                u = users[idx]
                return u["uid"], u["nickname"]
        except (ValueError, EOFError, KeyboardInterrupt):
            return None
        print("输入无效，请重试")


def fetch_user_data(uid: int, hint_nickname: str = None) -> Optional[dict]:
    from datetime import datetime

    print(f"正在查询用户 {uid} 的歌单...")
    liked_pl = find_liked_playlist(uid)
    if not liked_pl:
        print("未找到该用户的「我喜欢的音乐」歌单")
        return None

    pl_id = liked_pl["id"]
    track_count = liked_pl.get("trackCount", 0)

    nickname = ""
    creator = liked_pl.get("creator", {})
    if isinstance(creator, dict):
        nickname = creator.get("nickname", "")
    if not nickname:
        nickname = liked_pl.get("nickname", "")
    if not nickname:
        detail_result = _api("GET", "/user/detail", {"uid": uid})
        nickname = (detail_result.get("profile") or {}).get("nickname", "")
    if not nickname and hint_nickname:
        nickname = hint_nickname

    display_name = nickname
    try:
        display_name.encode("gbk")
    except UnicodeEncodeError:
        display_name = f"{nickname[:2]}...(UID:{uid})"

    print(f"用户: {display_name}")
    print(f"红心歌单 ID: {pl_id}, 预载歌曲数: {track_count}")

    print("正在获取歌单元数据（含收藏时间）...")
    detail = get_playlist_detail(pl_id)
    track_ids = detail.get("trackIds", [])
    print(f"获取到 {len(track_ids)} 条 trackId 记录")

    all_songs = []
    offset = 0
    limit = 1000
    while True:
        print(f"\r正在获取歌曲详情... {offset}/{len(track_ids)}", end="", flush=True)
        result = get_playlist_track_all(pl_id, offset, limit)
        songs = result.get("songs", [])
        if not songs:
            break
        all_songs.extend(songs)
        offset += len(songs)
        if offset >= len(track_ids):
            break

    print(f"\r获取到 {len(all_songs)} 首歌曲详情        ")

    add_time_map = {}
    for t in track_ids:
        tid = t.get("id")
        at = t.get("at") or t.get("addTime")
        if tid and at:
            add_time_map[tid] = at

    has_time = 0
    for song in all_songs:
        sid = song.get("id")
        if sid in add_time_map:
            song["addTime"] = add_time_map[sid]
            has_time += 1

    print(f"其中 {has_time} 首含收藏时间戳")

    return {
        "liked_songs": all_songs,
        "playlist_info": {"id": pl_id, "name": liked_pl.get("name", ""),
                          "trackCount": liked_pl.get("trackCount", 0),
                          "playCount": liked_pl.get("playCount", 0)},
        "user_info": {"uid": uid, "nickname": nickname},
        "fetch_time": datetime.now().isoformat(),
    }


def _user_dir(uid: int) -> Path:
    p = Path("output") / str(uid)
    p.mkdir(parents=True, exist_ok=True)
    return p


def save_raw_data(data: dict, uid: int) -> Path:
    d = _user_dir(uid)
    filepath = d / "raw_data.json"
    filepath.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"原始数据已保存到 {filepath}")
    return filepath


def load_raw_data(uid: int) -> Optional[dict]:
    filepath = _user_dir(uid) / "raw_data.json"
    if not filepath.exists():
        return None
    return json.loads(filepath.read_text(encoding="utf-8"))
