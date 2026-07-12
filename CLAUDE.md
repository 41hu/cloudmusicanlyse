# 网易云红心歌单 AI 锐评

## 项目概述

输入网易云 UID 或昵称，获取用户歌单，分析听歌偏好，DeepSeek API 生成个性化 AI 锐评。Web 界面 + CLI 双模式。

## 启动

```bash
# 确保 Node API 在运行
node NeteaseCloudMusicApi/app.js &

# 启动 Web
cd 项目目录
python web.py

# 浏览器打开 http://localhost:8000

# CLI 模式
python main.py <UID或昵称> all
```

## 核心文件

| 文件 | 用途 |
|------|------|
| `web.py` | FastAPI 后端，端口 8000，路由 `/api/analyze` `/api/result` `/api/search` `/api/playlists` `/api/clear-cache` |
| `static/index.html` | 前端单页应用（纯 HTML/CSS/JS，每次请求重新读取文件，改完即生效）|
| `ncm_fetcher.py` | 数据获取：调用 localhost:3000 的 NeteaseCloudMusicApi，获取歌单/歌曲/用户信息 |
| `smart_classifier.py` | 智能分类：Phase1 启发式 + Phase2 百科查询（`fast_mode=False` 时启用）|
| `analyzer.py` | 多维度分析：语种、曲风、艺人、时长、时间线、离群点、版本检测 |
| `ai_generate.py` | 调 DeepSeek API（deepseek-chat）生成 AI 锐评，API key 硬编码在文件里 |
| `auto_review.py` | AI 失败时的模板备用 |
| `personas.py` | 锐评风格定义（自动选择，基于数据特征）|
| `outliers.py` | 离群点检测 |
| `warm_cache.py` | 缓存预热：搜索歌单→批量查百科→填充缓存 |
| `main.py` | CLI 入口（fetch/analyze/review/report 命令）|

## 全局缓存（output/ 根目录）

- `song_wiki_cache.json` — 45,054 首歌的曲风标签，跨用户共享
- `song_lang_cache.json` — 38,519 首歌的语种，跨用户共享
- `song_game_tag.json` — 16,728 首歌的音游来源标签，跨用户共享

## 用户数据（output/{uid}/）

- `raw_data.json` — 原始歌曲数据
- `analysis.json` — 红心歌单分析结果（无后缀=红心）
- `analysis_{pid}.json` — 指定歌单分析结果
- `ai_review{suffix}.md` — AI 锐评文本

## 关键设计决策

1. **语种检测三层**：百科缓存 > 假名/韩文直接判定 > 艺人继承 > 字符启发式
2. **曲风清洗**：`_clean_genres()` 白名单过滤，去除情绪/场景标签（活力/放松/治愈等），子标签替代父标签（电子-Trance→Trance）
3. **缓存后缀**：红心歌单用 `""`，其他歌单用 `_{pid}`
4. **艺人继承**：曲风已有（smart_classifier），语种刚加上（analyzer.py）
5. **DeepSeek AI**：prompt 禁止"喝咖啡""成长""治愈"等套话，禁止猜游戏除非厂牌确认
6. **不要用 html2canvas**——换成 `dom-to-image` 了，CSS 变量兼容性好
7. **HTML 从 static/index.html 读取**，改完即生效不用重启

## 已知问题

1. **doujin/Vocaloid 曲百科覆盖率低**（~25%）：网易百科没收录这些歌，外部 API 全试过了都没用
2. **导出图片偏暗**：dom-to-image 对深色主题渲染偏暗，换成浅色主题可解决
3. **同名用户下拉偶尔不显示**：事件委托和 onclick 冲突，偶尔需要点两次
4. **缓存预热脚本偶尔被限流**：网易 API 会 405，需手动重跑

## 未完成/可改进

- [ ] 歌单选择后的 UI 还可以优化（当前用 review 区展示歌单卡片）
- [ ] 非红心歌单的缓存文件名跟红心分开已实现，但 `newAnalysis()` 按钮清缓存后重新分析的逻辑需验证
- [ ] 音游标签数据没有展示在前端——可在用户卡片下方加一行"推测："展示游戏身份
- [ ] `song_game_tag.json` 可继续扩充搜索词（现在只覆盖了 24 个游戏）
- [ ] `web.py` 里的 `api_analyze` 函数太长了，可拆分
- [ ] 长句子的 cache suffix 逻辑分散在多个地方，可统一成一个函数
- [ ] DeepSeek API key 硬编码在 `ai_generate.py`，应考虑环境变量

## 后端 API 依赖

NeteaseCloudMusicApi v4.32.0，位于 `NeteaseCloudMusicApi/app.js`，端口 3000。路由规则：下划线转斜杠（`playlist_detail.js` → `/playlist/detail`）。
