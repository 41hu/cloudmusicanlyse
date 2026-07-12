"""
网易云红心歌单 AI 锐评 —— 输入 UID 即可分析任意用户的听歌偏好

用法:
  python main.py <UID> [命令] [选项]

命令:
  all       一键全流程（默认）
  fetch     仅获取数据
  analyze   仅分析（含离群点检测）
  review    生成AI锐评 prompt
  report    生成完整报告
  server    管理 API 服务 (status/start/stop)

选项:
  --style <名称>  选择锐评风格（默认 auto 自动选择）

风格列表:
  auto         自动选择（推荐）—— 根据歌单特征智能匹配
  anime        二次元音乐向导 —— 用动漫梗点评，亲切有共鸣
  nostalgic    时光记录者 —— 温暖的音乐人生故事
  sarcastic    资深乐评人 —— 专业幽默，朋友般的吐槽
  cheerleader  音乐夸夸团 —— 发掘歌单闪光点

示例:
  python main.py 1494386567                        # 默认全流程
  python main.py 1494386567 all --wiki --style anime  # 百科+二次元风格
  python main.py 1494386567 fetch
  python main.py server status
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from ncm_fetcher import (
    start_api_server,
    stop_api_server,
    resolve_uid,
    fetch_user_data,
    save_raw_data,
    load_raw_data,
)
from analyzer import run_full_analysis
from ai_review import generate_review_prompt, format_ai_review, save_review
from outliers import find_outliers
from personas import list_personas

OUTPUT_DIR = Path("output")

def _dir(uid):
    d = OUTPUT_DIR / str(uid)
    d.mkdir(parents=True, exist_ok=True)
    return d


def parse_args():
    """解析命令行参数，返回 (uid, command, use_wiki, style)"""
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(1)

    uid = None
    cmd = "all"
    style = "auto"

    filtered = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--style" and i + 1 < len(args):
            style = args[i + 1]
            i += 1
        elif a == "--list-styles":
            print("可用锐评风格:")
            for p in list_personas():
                print(f"  {p['id']:12s} {p['name']} — {p['desc']}")
            sys.exit(0)
        else:
            filtered.append(a)
        i += 1

    try:
        uid = int(filtered[0])
        if len(filtered) > 1:
            cmd = filtered[1]
    except (ValueError, IndexError):
        # 第一个参数不是纯数字 → 可能是用户名
        if filtered:
            cmd = filtered[0] if filtered[0] in ("all", "fetch", "analyze", "review", "report", "server") else "all"
            # 把非命令参数存起来当作用户名
            if filtered[0] not in ("all", "fetch", "analyze", "review", "report", "server"):
                uid = filtered[0]  # 可能是用户名，稍后 resolve
        else:
            cmd = "all"

    return uid, cmd, style


def cmd_fetch(uid: int, hint_nickname: str = None):
    """获取数据"""
    data = fetch_user_data(uid, hint_nickname=hint_nickname)
    if data:
        save_raw_data(data, uid)
        n = len(data["liked_songs"])
        has_time = sum(1 for s in data["liked_songs"] if s.get("addTime"))
        print(f"\n获取完成！{n} 首红心歌曲，其中 {has_time} 首含收藏时间")
    else:
        print("获取数据失败——该用户可能没有公开的红心歌单")
        sys.exit(1)


def cmd_analyze(uid: int):
    """分析数据（含离群点检测）"""
    data = load_raw_data(uid)
    if not data:
        print(f"未找到 UID {uid} 的数据，请先运行 fetch")
        sys.exit(1)

    songs = data.get("liked_songs", [])
    if not songs:
        print("红心歌单为空")
        sys.exit(1)

    # 分析（智能分层：启发式 + 按需百科）
    from smart_classifier import smart_classify
    smart_result = smart_classify(songs)
    analysis = run_full_analysis(songs, smart_result=smart_result)
    analysis["user_info"] = data.get("user_info", {})
    analysis["playlist_info"] = data.get("playlist_info", {})
    analysis["fetch_time"] = data.get("fetch_time", "")

    # 离群点检测
    print("正在检测歌单黑历史...")
    found_outliers = find_outliers(songs)
    analysis["outliers"] = found_outliers
    print(f"发现 {len(found_outliers)} 条可疑歌曲")

    (_dir(uid) / "analysis.json").write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"分析结果已保存到 output/{uid}/analysis.json")

    # 打印摘要
    ui = data.get("user_info", {})
    print("\n" + "=" * 50)
    print(f"  {ui.get('nickname', f'UID:{uid}')} 的听歌画像")
    print("=" * 50)
    print(f"红心歌曲: {analysis['total_songs']} 首")
    print(f"涉及歌手: {analysis['artists']['total_unique_artists']} 位")

    lang = analysis["languages"]["distribution"]
    print(f"语言分布: {', '.join(f'{k}({v})' for k, v in list(lang.items())[:5])}")

    dur = analysis["duration"]
    print(f"平均时长: {dur.get('average_minutes', 'N/A')}")

    if analysis["artists"]["top_artists"]:
        top5 = analysis["artists"]["top_artists"][:5]
        top5_str = ", ".join(f"{a['name']}({a['count']})" for a in top5)
        print(f"TOP5歌手: {top5_str}")

    td = analysis.get("time_distribution", {})
    if td.get("has_timeline"):
        print(f"\n时间线: {td['total_with_time']} 首含收藏时间")
        pk = td.get("peak_month", {})
        print(f"活跃高峰: {pk.get('month', 'N/A')} ({pk.get('count', 0)}首)")
        print(f"最爱时段: {td.get('peak_slot', 'N/A')}")

    # 曲风
    genres = analysis.get("genres", {})
    if genres.get("distribution"):
        top_genre = list(genres["distribution"].items())[:5]
        genre_summary = ", ".join(f"{g}({c})" for g, c in top_genre)
        print(f"\n曲风: {genre_summary}")

    # 版本检测
    versions = analysis.get("versions", [])
    vs = analysis.get("version_summary", {})
    if versions:
        print(f"\n多版本歌曲: {vs.get('multi_version_count', 0)} 首被重复收藏")
        for v in versions[:5]:
            try:
                types = ", ".join(f"{t}×{c}" for t, c in v["versions"].items())
                print(f"  《{v['base_name']}》×{v['count']} [{types}]")
            except UnicodeEncodeError:
                print(f"  (多版本歌曲×{v['count']}，名含特殊字符)")

    if found_outliers:
        print(f"\n黑历史: {len(found_outliers)} 首离群歌曲")
        for o in found_outliers[:5]:
            s = o["song"]
            try:
                print(f"  [{o['score']}分] {s['name']} - {s['artist']}")
            except UnicodeEncodeError:
                print(f"  [{o['score']}分] (歌曲名含特殊字符)")


def cmd_review(uid: int, style: str = "sarcastic"):
    """生成AI锐评 prompt"""
    analysis_file = _dir(uid) / "analysis.json"
    if not analysis_file.exists():
        print(f"未找到分析结果 (output/{uid}/analysis.json)，请先运行 analyze")
        sys.exit(1)

    analysis = json.loads(analysis_file.read_text(encoding="utf-8"))
    ui = analysis.get("user_info", {})
    outliers = analysis.get("outliers", [])

    prompt = generate_review_prompt(analysis, style=style, outliers=outliers)

    persona = __import__("personas").get_persona(style, analysis)
    if style == "auto":
        print(f"自动选择风格: {persona['name']} ({persona['desc']})")
    print("=" * 50)
    print(f"  评委: {persona['name']}")
    print(f"  对象: {ui.get('nickname', f'UID:{uid}')}")
    print("=" * 50)
    print()
    try:
        print(prompt)
    except UnicodeEncodeError:
        print("(Prompt 含特殊 Unicode 字符，终端无法显示，已保存到文件)")
    print()

    (_dir(uid) / "review_prompt.md").write_text(prompt, encoding="utf-8")
    print(f"Prompt 已保存到 output/{uid}/review_prompt.md")
    print()
    print(f"将 AI 回复保存到 output/{uid}/ai_review_raw.md")
    print(f"再运行: python main.py {uid} report --style {style}")


def cmd_report(uid: int, style: str = "sarcastic"):
    """生成完整报告"""
    analysis_file = _dir(uid) / "analysis.json"
    review_file = _dir(uid) / "ai_review_raw.md"

    if not analysis_file.exists():
        print(f"未找到分析结果 (output/{uid}/analysis.json)")
        sys.exit(1)

    analysis = json.loads(analysis_file.read_text(encoding="utf-8"))

    if review_file.exists():
        review_text = review_file.read_text(encoding="utf-8")
        report = format_ai_review(review_text, analysis, style=style)
        save_review(report, uid=str(uid))
    else:
        print(f"未找到 AI 锐评原文 (output/{uid}/ai_review_raw.md)")
        print("请先将 AI 回复粘贴到该文件，再运行 report")


def cmd_server(action: str = "status"):
    """管理 API 服务"""
    if action == "start":
        start_api_server()
    elif action == "stop":
        stop_api_server()
    elif action == "status":
        try:
            import requests
            requests.get("http://localhost:3000/login/status", timeout=2)
            print("API 服务运行中 (localhost:3000)")
        except Exception:
            print("API 服务未运行")
    else:
        print("用法: python main.py server [start|stop|status]")


def main():
    uid, cmd, style = parse_args()

    # server 命令不需要 UID
    if cmd == "server":
        sub_cmd = sys.argv[2] if len(sys.argv) > 2 else "status"
        cmd_server(sub_cmd)
        return

    if uid is None:
        print("请指定网易云用户 UID 或昵称")
        print("示例: python main.py 1494386567")
        print("      python main.py 周杰伦")
        sys.exit(1)

    # 启动 API 服务（search 需要）
    if not start_api_server():
        print("无法启动 API 服务")
        sys.exit(1)

    # 如果 uid 不是纯数字，先搜索解析
    hint_nickname = None
    if isinstance(uid, str) and not uid.isdigit():
        resolved = resolve_uid(uid)
        if resolved is None:
            sys.exit(1)
        uid, hint_nickname = resolved

    if cmd == "fetch":
        cmd_fetch(uid, hint_nickname)
    elif cmd == "analyze":
        cmd_analyze(uid)
    elif cmd == "review":
        cmd_review(uid, style)
    elif cmd == "report":
        cmd_report(uid, style)
    elif cmd == "all":
        cmd_fetch(uid, hint_nickname)
        print()
        cmd_analyze(uid)
        print()
        cmd_review(uid, style)
    else:
        print(f"未知命令: {cmd}")
        print("可用: all, fetch, analyze, review, report, server")


if __name__ == "__main__":
    main()
