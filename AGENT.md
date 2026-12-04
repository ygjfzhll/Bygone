# Bygone（昔我）— 给编码代理的现状说明

本地优先的个人生命传记与记忆检索应用。中文名「昔我」，共同经历功能叫 Along（同昔）。
当前定位：**温柔的个人回忆录**，不是效率工具。界面气质以"夜色 + 星河 + 暖金轨迹"为基调。

这份文件取代了 2026-12-02 删除的 `GEMINI.md`。旧文件里的部分条目（不上云、不做账号）已与实现冲突，
这里只记录**当前真实状态**和**仍然成立**的规则。

---

## 怎么跑

Python 环境是 WSL 里建的 venv（`pyvenv.cfg` 写着 `command = /usr/bin/python3 -m venv /mnt/d/Bygone`），
**Windows 的 python 用不了**（系统里那个是 Microsoft Store 占位程序）。

```bash
# 后端（必须在仓库根目录启动，config/config.json 是相对路径）
wsl -e bash -lc "cd /mnt/d/Bygone && ./bin/python run.py"     # http://127.0.0.1:8000
```

OSS 凭证**只**从环境变量读取（config.json 里的同名键会被忽略并在启动时告警）：

```bash
export BYGONE_OSS_ACCESS_KEY_ID=...
export BYGONE_OSS_ACCESS_KEY_SECRET=...
# 可选覆盖：BYGONE_OSS_ENDPOINT / BYGONE_OSS_BUCKET / BYGONE_DSN
```

没有设置时，"上传到 OSS" 会明确报错，其余功能不受影响。

**AI 草稿（默认关闭，已预填 DeepSeek）**

入口在页头右上角「智能轨迹生成」（`我` 左边），不放在编辑抽屉里：写一句话 → 生成草稿 →
核对字段 → 放到星空上。它和「编辑」里的表单写同一张 `life_events` 表。

它有一层兜底：模型不可用（没配密钥、超时、报错）时自动退回**本地规则**（日期/类别/心情/地点/人物），
弹窗会写「AI 不可用，已改用本地解析」。只有同时满足
① `config/config.json` 里 `ai.provider` 不是 `off`、`ai.base_url`、`ai.model` 有值，
② `ai.api_key` 填了密钥，才会把这句话发给该 OpenAI 兼容端点。

**一句话可以有多件事**：模型返回 `{kind, items[]}`，`period`（两个时间点描述同一段时期）建成
`milestones` 的一个阶段（开始/结束跨年），`event` 建成 `life_events` 的星，多个 `items` 就是多颗星。
本地规则用同一套语义切分句子和逗号（"到/至/一直"这类连接词算同一段时期，否则按新日期另起一件事）。

**模型在界面里改**：弹窗右上角「模型设置」（仅管理员，`config.manage`），可选服务商预设、接口地址、
模型名、密钥、超时、温度，并带「测试连接」；也可以直接改 `config/config.json` 的 `ai` 段。
现在指向的是 `grok-4.7`（`http://47.91.2.252:8317/v1`，自建网关）。`temperature` 留空 = 0.2，
写 `off` = 不发送该字段（o1/o3/gpt-5 这类推理模型不接受）。`provider` 只是标签。

密钥放在 `config/config.json` 里（该文件已被 gitignore）。`GET /api/config` 会把它抹成空串，
日志里也不会出现。仍然**只发用户写的那句话**，不发照片、坐标或任何档案内容；AI 只产出草稿，
用户确认后才入库。

```powershell
# 前端构建（产物直接落到 static/dist，不需要单独服务）
$env:PATH = 'C:\Users\jiuzhou\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin;' + $env:PATH
cd D:\Bygone\frontend
node node_modules\vite\bin\vite.js build      # 另需 vue-tsc --noEmit 做类型检查
```

入口：

| 地址 | 内容 |
| --- | --- |
| `/` | 新版 Vue 客户端（FastAPI 返回 `static/dist/index.html`，带 `Cache-Control: no-store`） |
| `/legacy` | 旧版单文件客户端（`static/index.html` + `static/app.js`），仅作对照，验收后可删 |

---

## 代码地图

| 路径 | 作用 |
| --- | --- |
| `backend/` | FastAPI + psycopg，`main.py` 是路由与业务，`scanner.py` 读 EXIF，`vectors.py` 是哈希向量检索 |
| `postgresql/init.sql` | 唯一的 schema 定义，手工执行，没有迁移版本号 |
| `static/` | 唯一的前端样式 `style.css`；`static/dist/` 是 Vue 构建产物（已 gitignore） |
| `frontend/` | Vue 3 + TS + Vite 源码，`src/lib/starfield.ts` 是星空画布的纯 TS 实现 |
| `tests/` | 两个 unittest 用例（需要 `BYGONE_DSN`，会 TRUNCATE，只能指向测试库），外加两个 HTTP 集成脚本（见下） |
| `config/config.json` | 运行时配置，**含明文数据库密码和 OSS 密钥**，已 gitignore，永远不要提交 |

---

## 当前技术决定（含历史包袱）

- **数据在远端 PostgreSQL 19**（`config/config.json` → `172.16.33.147`），不是本机。这与"本地优先"有张力，尚未定论。
- **账号、好友、分享、OSS 上传都已实现**，即旧 `GEMINI.md` 里"Along 未开始前不要写账号和上传"已经事实上被推翻。
  Along 的授权/求交机制没有做，只有"好友 + 分享链接"的雏形。
- **星空是四层叠出来的**，不是一张渐变：大气层（地平线 + 以月亮为光源的方向性衰减）、银河层（极缓漂移，4px/10 分钟）、星点层（随鼠标 6px 视差）、近景浮尘（30px 视差）+ 静态胶片颗粒。
  加 `?meteor=1` 可以把流星间隔从 3–9 分钟缩短到 3.5–8 秒，方便验证。
- **星空是唯一的主导航**。时间轴（`showAxis`，默认开）的刻度不是独立时间尺，而是**钉在每个节点被绘制的 x 上**，
  所以拖动星星时刻度跟着走。历史遗留的 `star_positions` 会把星星钉在拖拽位置，清空后才会按时间重新铺开。
- **媒体有缩略图了**：`GET /api/media/thumb?path=&w=480`（宽取 240/480/960），缓存写进 `storage/thumbs/`，
  按「路径 + mtime + 宽度」命名，原图变了会自动失效。Pillow 读不了的格式返回 415，前端回退到原图。
- **扫描是后台任务**：`POST /api/scan` 立即返回 `job_id`，`GET /api/scan/{id}` 查进度，`POST /api/scan/{id}/cancel` 取消。
  553 个文件实测约 10 秒，进度每 100 个文件提交一次，任务只存在内存里（重启丢状态，已写入的行不丢）。
- **媒体原图仍直出**：`/api/media/file` 返回原文件，大图请走缩略图端点。
- **检索是关键词级别**：`search_archive` 走子串匹配，`vectors.py` 是字符哈希伪向量，不理解同义词。
- 页面不再显示构建时间戳；要判断加载的是不是最新前端，看浏览器控制台的 `__BYGONE_BUILD__`。

---

## 仍然成立的规则

1. **原文件只读**。数据库只存路径和元数据，不复制、不改写照片和视频。
2. **未知时间不能显示成事实**。`time_confidence`（`exif` / `inferred` / `unknown`）必须露出在界面上。
3. **不生成假照片**，不修复、不美化、不编造没有原文件的回忆。
4. **分享不含原图和精确坐标**，只给日期区间与粗略内容。
5. **先读现有代码再改**；每次改动后程序必须还能启动。
6. 标识符和注释用英文，界面文案用中文。
7. **不擅自加依赖或引入云服务**；需要时先问。
8. 破坏性操作（删除数据、改 schema、动别人的库）先确认目标路径和影响范围。

---

## 已知缺口（按优先级）

**P0 — 状态**
- ✅ 缩略图：`/api/media/thumb`，553 张实测体积降到原图的 7%–15%。
- ✅ 扫描异步化：后台任务 + 进度 + 取消，553 个文件约 10 秒。
- ✅ 媒体归属：`assets` 主键是 `(user_id, path)`，两个人可以导入同一个目录；
  老库用 `postgresql/migrate_assets_user_pk.sql` 迁移（已在真实库执行过）。
- ✅ 备份：`GET /api/backup` 返回 JSON（原先误绑到 zip 路由），导入前自动把当前档案
  存到 `storage/backups/pre-import-*.zip`，导错可回滚。
- ⏳ 密钥轮换：代码已改为只读环境变量；**阿里云控制台里作废旧 AK/SK 仍需人工完成**。
- ⏳ 隐私定位：已决定「继续云端多用户」，Along 的授权 / 求交机制尚未实现。

**测试**
```bash
BYGONE_TEST_URL=http://127.0.0.1:8011 ./bin/python tests/test_permissions.py      # 15 项权限矩阵
BYGONE_TEST_URL=http://127.0.0.1:8011 ./bin/python tests/test_backup_roundtrip.py # 导出→破坏→导入
```
两个脚本直接打 HTTP，不依赖 pytest/httpx；**只能指向测试库**。

**P1 — 体验闭环**
- 检索质量（本地小模型或明确降级为关键词）
- 可读导出（Markdown / 长图 / PDF，现在只有给机器看的 zip 备份）
- 列表 / 阅读视图（星空适合逛，不适合读）
- 人物页（点一个人看他出现的所有事件与照片）
- 软删除与回收站（现在删了就没了）

**P2 — 工程**
- 前端零测试；迁移机制缺失；桌面壳（目前只能跑在 WSL）
- 离线地图（瓦片走 `tile.openstreetmap.org`，断网全灰）
- 旧客户端 `static/app.js` 与 `index.html` 待删除

---

## 坑

- **必须在 `D:\Bygone` 根目录启动**，否则 `config_store` 会生成一份默认配置连到 `127.0.0.1`。
- `BYGONE_DSN` 环境变量优先于配置文件；`tests/` 会 TRUNCATE，绝不可指向正式库。
- `/api/me` 未登录时返回 **200 + `null`**，不是 401。
- `static/style.css` 是唯一样式来源，Vue 组件不要再引第二份。
- 端口 8000 常被占用，重启前先 `pkill -f uvicorn`。
- 修改前端后记得 `vite build`，否则 `/` 加载的还是旧产物。
