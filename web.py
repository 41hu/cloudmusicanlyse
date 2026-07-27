"""网易云红心歌单分析 Web 应用"""
import asyncio, json, os, sys, threading, time as _time, socket
from datetime import datetime as _dt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

# 加载 .env 环境变量
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass

import requests
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn

from ncm_fetcher import start_api_server
from smart_classifier import smart_classify
from analyzer import run_full_analysis
from outliers import find_outliers

app = FastAPI(title="网易云红心歌单AI锐评")
_rate_limits: dict[str, list] = {}
_tasks: dict[str, dict] = {}


def _check_rate(ip: str, max_req: int = 30, window: int = 60) -> bool:
    now = _dt.now().timestamp()
    if ip not in _rate_limits:
        _rate_limits[ip] = []
    _rate_limits[ip] = [t for t in _rate_limits[ip] if now - t < window]
    if len(_rate_limits[ip]) >= max_req:
        return False
    _rate_limits[ip].append(now)
    return True


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    # 简单限流，不做鉴权（部署到服务器后由 nginx/防火墙处理安全）
    path = request.url.path
    if path in ("/", "/favicon.ico") or path.startswith("/api/result") or path.startswith("/api/login") or path == "/api/health":
        return await call_next(request)
    ip = request.client.host if request.client else "unknown"
    if not _check_rate(ip):
        return JSONResponse({"error": "请求太频繁，请稍后再试"}, status_code=429)
    return await call_next(request)


def _progress(task_id, pct, text, detail=None, result=None, done=False):
    if task_id in _tasks:
        _tasks[task_id].update({"pct": pct, "text": text, "detail": detail or "", "result": result, "done": done})


@app.get("/", response_class=HTMLResponse)
def index():
    p = Path(__file__).parent / "static" / "index.html"
    return HTMLResponse(p.read_text(encoding="utf-8")) if p.exists() else "static/index.html not found"


@app.get("/login", response_class=HTMLResponse)
def login_page():
    p = Path(__file__).parent / "static" / "login.html"
    if not p.exists():
        return HTMLResponse("<h1>login.html not found</h1>")
    return HTMLResponse(p.read_text(encoding="utf-8"))


@app.get("/api/login/qr")
def api_login_qr():
    """代理：获取网易云登录二维码"""
    import requests as _r
    try:
        key_resp = _r.get("http://localhost:3000/login/qr/key", timeout=10)
        key_data = key_resp.json()
        unikey = key_data.get("data", {}).get("unikey", "")
    except Exception:
        return {"error": "无法连接网易云API，请确认 Node 服务在 3000 端口运行"}
    try:
        qr_resp = _r.get(f"http://localhost:3000/login/qr/create?key={unikey}&qrimg=true", timeout=10)
        qr_data = qr_resp.json()
        return {
            "key": unikey,
            "qrimg": qr_data.get("data", {}).get("qrimg", ""),
            "qrurl": qr_data.get("data", {}).get("qrurl", ""),
        }
    except Exception:
        return {"error": "获取二维码失败"}


@app.get("/api/login/check")
def api_login_check(key: str = Query(...)):
    """代理：检查二维码扫码状态"""
    import requests as _r
    try:
        r = _r.get(f"http://localhost:3000/login/qr/check?key={key}", timeout=10)
        return r.json()
    except Exception:
        return {"error": "检查状态失败"}


@app.get("/api/health")
def api_health():
    """检查 API 状态，供监控脚本和前端使用"""
    import requests as _r
    result = {"server": "ok"}
    # 检测网易API：用已知热门搜索词测试
    try:
        r = _r.get("http://localhost:3000/search", params={"keywords": "周杰伦", "type": 1002, "limit": 1}, timeout=10)
        data = r.json()
        users = data.get("result", {}).get("userprofiles", [])
        if users:
            result["ncm"] = "ok"
        else:
            # 没结果可能是未登录
            # 再试一下 login/status
            r2 = _r.get("http://localhost:3000/login/status", timeout=5)
            status = r2.json()
            profile = status.get("data", {}).get("profile")
            if profile:
                result["ncm"] = "ok"
                result["ncm_user"] = profile.get("nickname", "")
            else:
                result["ncm"] = "need_login"
    except Exception:
        result["ncm"] = "down"
    return result


@app.get("/api/clear-cache")
def api_clear_cache(uid: int = Query(...), suffix: str = Query("")):
    p = Path(f"output/{uid}/analysis{suffix}.json")
    if p.exists(): p.unlink()
    rp = Path(f"output/{uid}/ai_review{suffix}.md")
    if rp.exists(): rp.unlink()
    return {"ok": True}


@app.get("/api/refresh-cache")
def api_refresh_cache(uid: int = Query(...)):
    """清除指定用户所有歌曲的全局缓存标签，下次分析将重新判定曲风和语种"""
    rp = Path(f"output/{uid}/raw_data.json")
    if not rp.exists():
        return {"error": "该用户无 raw_data.json，请先分析一次"}
    with open(rp, encoding="utf-8") as f:
        raw = json.load(f)
    songs = raw.get("liked_songs", [])
    sids = {str(s["id"]) for s in songs if s.get("id")}

    # 清除歌曲级缓存
    for cache_file, name in [
        (Path("output/song_wiki_cache.json"), "曲风"),
        (Path("output/song_lang_cache.json"), "语种"),
        (Path("output/song_game_tag.json"), "音游"),
    ]:
        if cache_file.exists():
            with open(cache_file, encoding="utf-8") as f:
                c = json.load(f)
            removed = 0
            for sid in sids:
                if sid in c:
                    del c[sid]
                    removed += 1
            cache_file.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[refresh] {name}: 清除 {removed} 首")

    # 清除艺人缓存（重建代价低，直接删）
    ac = Path("output/artist_genre_cache.json")
    if ac.exists():
        ac.unlink()

    # 清除分析缓存
    for f in Path(f"output/{uid}").glob("analysis*.json"):
        f.unlink()
    for f in Path(f"output/{uid}").glob("ai_review*.md"):
        f.unlink()

    return {"ok": True, "cleared_songs": len(sids)}


@app.post("/api/feedback")
async def api_feedback(request: Request):
    """接收用户评分和建议"""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "无效的请求数据"}, status_code=400)
    rating = body.get("rating")  # 1-5 星
    comment = body.get("comment", "").strip()
    uid = body.get("uid", "unknown")
    nickname = body.get("nickname", "")

    if rating is None:
        return JSONResponse({"error": "缺少评分"}, status_code=400)

    entry = {
        "time": _dt.now().isoformat(),
        "uid": str(uid),
        "nickname": nickname,
        "rating": int(rating),
        "comment": comment,
    }
    fp = Path("output/feedback.jsonl")
    fp.parent.mkdir(parents=True, exist_ok=True)
    with open(fp, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"ok": True}


@app.get("/api/search")
def api_search(q: str = Query(...)):
    ncm = __import__("ncm_fetcher")
    users = ncm.search_users(q, limit=8)
    return [{"uid": str(u["uid"]), "nickname": u["nickname"], "avatar": u.get("avatar", "")} for u in users]

@app.get("/api/playlists")
def api_playlists(uid: int = Query(...)):
    ncm = __import__("ncm_fetcher")
    pls = ncm.get_user_playlists(uid)
    return [{"id": p["id"], "name": p["name"], "trackCount": p.get("trackCount", 0), "specialType": p.get("specialType", 0)} for p in pls]

_analysis_semaphore = threading.Semaphore(3)  # 最多3个并发分析

@app.get("/api/analyze")
def api_analyze(uid: str = Query(...), pid: int = 0):
    if not _analysis_semaphore.acquire(blocking=False):
        return {"error": "服务器繁忙，请稍后再试（当前排队人数较多）"}
    playlist_id = pid or 0
    import uuid, threading
    task_id = uuid.uuid4().hex[:12]
    _tasks[task_id] = {"pct": 0, "text": "准备中", "detail": "", "result": None, "done": False}
    Path(f"output/task_{task_id}.json").write_text(json.dumps({"created": _dt.now().isoformat(), "uid": uid, "done": False}))

    def run():
        p = [playlist_id]
        try:
            _progress(task_id, 3, "正在连接...")
            uid_clean = uid.strip()
            ncm = __import__("ncm_fetcher")
            avatar_url = ""; hint_nickname = ""
            if uid_clean.isdigit():
                uid_int = int(uid_clean)
                _progress(task_id, 5, "正在查询用户...")
            else:
                _progress(task_id, 5, "正在搜索昵称...")
                try:
                    users = ncm.search_users(uid_clean)
                except Exception:
                    _progress(task_id, 0, "搜索超时", done=True, result={"error": "搜索超时，请检查昵称是否正确或稍后重试"})
                    try: Path(f"output/task_{task_id}.json").unlink()
                    except: pass
                    return
                if not users:
                    _progress(task_id, 0, "未找到用户", done=True, result={"error": f"未找到用户「{uid}」"})
                    try: Path(f"output/task_{task_id}.json").unlink()
                    except: pass
                    return
                if len(users) > 1:
                    _progress(task_id, 0, "找到多个用户", done=True, result={"error": f"找到 {len(users)} 个", "choices": [{"uid": str(u["uid"]), "nickname": u["nickname"], "avatar": u.get("avatar", "")} for u in users[:10]]})
                    try: Path(f"output/task_{task_id}.json").unlink()
                    except: pass
                    return
                uid_int = users[0]["uid"]; hint_nickname = users[0]["nickname"]; avatar_url = users[0].get("avatar", "")
                _progress(task_id, 7, "已找到用户")

            # 头像/昵称
            if not avatar_url or not hint_nickname:
                try:
                    r = requests.get("http://localhost:3000/user/detail", params={"uid": uid_int}, timeout=10)
                    prof = (r.json().get("profile") or {})
                    if not hint_nickname: hint_nickname = prof.get("nickname", "")
                    if not avatar_url: avatar_url = prof.get("avatarUrl", "")
                except: pass

            # 确保 ncm 已导入
            ncm = __import__("ncm_fetcher")

            # 先算缓存后缀，再确定歌单信息
            suffix = f"_{p[0]}" if p[0] else ""
            pl_name = ""; pl_track_count = 0
            if not p[0]:
                _progress(task_id, 8, "正在获取歌单列表...")
                liked_pl = ncm.find_liked_playlist(uid_int)
                if liked_pl:
                    p[0] = liked_pl["id"]; pl_name = liked_pl.get("name", "我喜欢的音乐"); pl_track_count = liked_pl.get("trackCount", 0)

            # 缓存检查
            _progress(task_id, 9, "正在检查缓存...")
            from analyzer import ANALYSIS_VERSION
            cache_path = Path(f"output/{uid_int}/analysis{suffix}.json")
            if cache_path.exists():
                with open(cache_path, encoding="utf-8") as f:
                    cached = json.load(f)
                if cached.get("_version", 0) < ANALYSIS_VERSION:
                    cache_path.unlink()  # 旧版本缓存，删除后走重新分析
                else:
                    _progress(task_id, 80, "已有缓存，加载中...")
                    review_text = ""
                    rp = Path(f"output/{uid_int}/ai_review{suffix}.md")
                    if rp.exists(): review_text = rp.read_text(encoding="utf-8")
                    if not review_text or len(review_text) < 200:
                        try:
                            from ai_generate import generate_review
                            ai_r = generate_review(cached, pl_name=pl_name,
                                                   unclassified_count=cached.get("unclassified_count", 0),
                                                   unclassified_samples=cached.get("unclassified_samples"))
                            if ai_r and len(ai_r) > 100:
                                review_text = ai_r
                                rp.parent.mkdir(parents=True, exist_ok=True)
                                rp.write_text(review_text, encoding="utf-8")
                        except: pass
                    if not review_text:
                        from auto_review import generate
                        review_text = generate(cached)
                    result = _build_result(cached, uid_int, hint_nickname or "", avatar_url, review_text, pl_name, suffix)
                    _progress(task_id, 100, "完成", done=True, result=result)
                    try: Path(f"output/task_{task_id}.json").unlink()
                    except: pass
                    return

            # 重新分析：一次 API 调用获取歌单信息和歌曲列表
            _progress(task_id, 10, "正在获取歌单...")
            if p[0]:
                detail = ncm.get_playlist_detail(p[0])
                pl_name = detail.get("name", f"歌单{p[0]}")
                pl_track_count = detail.get("trackCount", 0)
                track_ids = detail.get("trackIds", [])
            else:
                liked_pl = ncm.find_liked_playlist(uid_int)
                if not liked_pl:
                    _progress(task_id, 0, "无红心歌单", done=True, result={"error": "该用户没有公开的红心歌单"})
                    return
                p[0] = liked_pl["id"]
                pl_name = liked_pl.get("name", "我喜欢的音乐")
                pl_track_count = liked_pl.get("trackCount", 0)
                detail = ncm.get_playlist_detail(p[0])
                track_ids = detail.get("trackIds", [])
            _progress(task_id, 15, f"歌单: {pl_name} ({pl_track_count} 首)")

            _progress(task_id, 20, "正在获取歌曲...")
            all_songs = []
            offset = 0
            while offset < len(track_ids):
                pct = 20 + int((offset / max(len(track_ids), 1)) * 20)
                _progress(task_id, pct, "正在获取歌曲...", f"{offset}/{len(track_ids)}")
                r = ncm.get_playlist_track_all(p[0], offset, 1000)
                songs = r.get("songs", [])
                if not songs: break
                all_songs.extend(songs)
                offset += len(songs)
            atm = {t["id"]: t.get("at") or t.get("addTime") for t in track_ids if t.get("id") and (t.get("at") or t.get("addTime"))}
            for song in all_songs:
                if song.get("id") in atm: song["addTime"] = atm[song["id"]]
            _progress(task_id, 55, f"获取完成: {len(all_songs)} 首")

            # 分类
            _progress(task_id, 60, "正在分析曲风...")
            def prog_cb(pct, text, detail): _progress(task_id, pct, text, detail)
            smart = smart_classify(all_songs, progress_cb=prog_cb)
            _progress(task_id, 78, f"曲风完成 ({len(smart.get('genres',{}))} 种)")

            # 深度分析
            _progress(task_id, 82, "正在生成听歌画像...")
            analysis = run_full_analysis(all_songs, smart_result=smart)
            analysis["outliers"] = find_outliers(all_songs)
            analysis["user_info"] = {"uid": uid_int, "nickname": hint_nickname or ""}

            # 保存
            ud = ncm._user_dir(uid_int)
            with open(ud / f"analysis{suffix}.json", "w", encoding="utf-8") as f:
                json.dump(analysis, f, ensure_ascii=False, indent=2)

            # 听歌排行（仅红心歌单时获取，全局数据不适用于特定歌单）
            if not p[0]:
                try:
                    r = requests.get("http://localhost:3000/user/record", params={"uid": uid_int, "type": 0}, timeout=10)
                    if r.json().get("code") == 200:
                        analysis["top_played"] = r.json().get("allData", [])[:10]
                except: pass

            _progress(task_id, 92, "正在生成 AI 锐评...")
            review_text = ""
            try:
                from ai_generate import generate_review
                review_text = generate_review(analysis, pl_name=pl_name,
                                                unclassified_count=analysis.get("unclassified_count", 0),
                                                unclassified_samples=analysis.get("unclassified_samples"))
                if review_text and len(review_text) > 100:
                    rp = Path(f"output/{uid_int}/ai_review{suffix}.md")
                    rp.parent.mkdir(parents=True, exist_ok=True)
                    rp.write_text(review_text, encoding="utf-8")
            except: pass
            if not review_text:
                from auto_review import generate
                review_text = generate(analysis)

            _progress(task_id, 100, "完成", done=True, result=_build_result(analysis, uid_int, hint_nickname or "", avatar_url, review_text, pl_name, suffix))
            try: Path(f"output/task_{task_id}.json").unlink()
            except: pass
        except Exception as e:
            _progress(task_id, 0, "出错", done=True, result={"error": str(e)})
            try: Path(f"output/task_{task_id}.json").unlink()
            except: pass
        finally:
            _analysis_semaphore.release()

    threading.Thread(target=run, daemon=True).start()
    return {"task_id": task_id}


def _build_result(analysis, uid_int=0, nickname="", avatar="", review_text="", pl_name="", suffix=""):
    dur = analysis.get("duration", {})
    artists = analysis.get("artists", {})
    td = analysis.get("time_distribution", {})
    langs = analysis.get("languages", {}).get("distribution", {})
    genres = analysis.get("genres", {}).get("distribution", {})
    vs = analysis.get("version_summary", {})

    if not review_text:
        rp = Path(f"output/{uid_int}/ai_review{suffix}.md")
        if rp.exists(): review_text = rp.read_text(encoding="utf-8")
    if not review_text:
        from auto_review import generate
        review_text = generate(analysis)

    top_played = analysis.get("top_played", [])
    tp_list = [{"name": s.get("song", s).get("name", "?"), "artist": s.get("song", s).get("ar", [{}])[0].get("name", "?"), "count": s.get("playCount", s.get("score", 0))} for s in top_played[:10]]

    return {"total_songs": analysis["total_songs"], "artists": artists.get("total_unique_artists", 0), "avg_duration": dur.get("average_minutes", "N/A"), "top_artist": artists["top_artists"][0]["name"] if artists.get("top_artists") else "N/A", "languages": langs, "genres": genres, "domains": analysis.get("domains", {}), "styles": analysis.get("styles", {}), "timeline": td.get("monthly", {}), "versions": vs, "review": review_text, "nickname": nickname, "avatar": avatar, "top_played": tp_list, "playlist_name": pl_name, "cls_breakdown": analysis.get("cls_breakdown", {})}


@app.get("/api/result/{task_id}")
def api_result(task_id: str):
    task = _tasks.get(task_id)
    if not task:
        tf = Path(f"output/task_{task_id}.json")
        if tf.exists(): return {"pct": 0, "text": "任务正在后台运行", "done": False}
        return JSONResponse({"error": "任务已过期，请重新搜索"}, status_code=404)
    if not task["done"]: return {"pct": task["pct"], "text": task["text"], "detail": task.get("detail", ""), "done": False}
    try: Path(f"output/task_{task_id}.json").unlink()
    except: pass
    return task["result"]


if __name__ == "__main__":
    start_api_server()
    def _keep_alive():
        while True:
            _time.sleep(30)
            try: requests.get("http://localhost:3000/login/status", timeout=3)
            except:
                print("[web] API 服务断开，重连中...")
                start_api_server()
    threading.Thread(target=_keep_alive, daemon=True).start()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("8.8.8.8", 80)); lan = s.getsockname()[0]; s.close()
        print(f"\n  本地: http://localhost:8000\n  局域网: http://{lan}:8000\n")
    except: pass
    uvicorn.run(app, host="0.0.0.0", port=8000)
