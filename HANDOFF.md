# 交接：从哪里继续

最后更新：2026-12-04（第二轮）。这一轮做的是「能不能给陌生人用」的两件硬骨头：
**② 闸门与配额**、**① 分片照片导入**。两件都做完了，并且有一条命令能全部自测。
第二轮补的是**"照片到底去哪儿了"这件事不许撒谎**：上传接口现在会说清楚文件有没有真的
排上云端，启动日志会点破 `provider: "oss"` 却没配密钥的状态，配置写接口不再回吐密钥。
更完整的项目规则见 [AGENT.md](AGENT.md)，这份只讲"现在到哪了、下一步做什么"。

## 这一轮上线的东西

| 层 | 文件 | 干什么 |
| --- | --- | --- |
| 后端 | [backend/limits.py](backend/limits.py) | 只有数字。`limits` 段的上限，`0` 一律表示"关掉计量"而不是"禁止"。每次调用重读盘 ⇒ 改配置不用重启 |
| 后端 | [backend/ratelimit.py](backend/ratelimit.py) | 滑动窗口计数 + 登录锁定（连败 8 次锁 15 分钟） |
| 后端 | [backend/quota.py](backend/quota.py) | 持久化配额：AI 每天几次（`ai_usage` 表，固定 +08:00 日界）、磁盘还剩多少（`SUM(assets.size_bytes)`） |
| 后端 | [backend/invites.py](backend/invites.py) | 邀请码闸门。`SELECT ... FOR UPDATE` 行锁，与建号同一事务 ⇒ 注册失败不会白烧邀请码 |
| 后端 | [backend/uploads.py](backend/uploads.py) | 分片上传：会话、乱序分片、`os.replace` 原子落盘、内容摘要去重、后台串行推 OSS |
| 前端 | [frontend/src/lib/uploader.ts](frontend/src/lib/uploader.ts) | 分片客户端：文件级并发 2 × 片内并发 3、重试退避、`localStorage` 跨刷新续传 |
| 前端 | [frontend/src/components/UploadPanel.vue](frontend/src/components/UploadPanel.vue) | 拖进来就能传的底部面板，进度按字节加权 |
| 前端 | [frontend/src/components/AccountGate.vue](frontend/src/components/AccountGate.vue) | 注册时的邀请码输入框 + "验证"按钮，要不要这个框由服务端的 `registration_open` 说了算 |
| 前端 | [frontend/src/components/AdminPanel.vue](frontend/src/components/AdminPanel.vue) | 「用户管理 → 邀请码」：批量生成、可设次数与有效期、可复制、可作废 |

数据层新增 `invites` / `invite_uses` / `upload_sessions` / `ai_usage` 四张表，`assets` 加
`content_hash` / `size_bytes` / `origin` 三列。[postgresql/init.sql](postgresql/init.sql) 与
`backend/database.py:init_db()` **两处都改了**：preview 靠前者、生产靠后者，只改一处会在另一边悄悄漏表。

新增接口：`GET /api/limits`（匿名可读的公开上限）、`GET /api/ai/quota`、
`GET|POST /api/invites`、`POST /api/invites/check`、`DELETE /api/invites/{id}`、
`POST /api/uploads`、`GET /api/uploads/{id}`、`PUT /api/uploads/{id}/parts/{n}`、
`POST /api/uploads/{id}/complete`、`DELETE /api/uploads/{id}`。

## 顺手修掉的 9 个真 bug

每一个都是先复现、再改、再测过的，不是猜的：

1. **`ensure_column` 硬编码 `table_schema='public'`**（[backend/database.py](backend/database.py)）
   ⇒ 在 `search_path=preview_demo,public` 下它看见 public 有这列就跳过，preview 库永远加不上新列，
   自测根本无从下手。改成查 `pg_attribute` + `to_regclass(%s)`，检查的表就是要 ALTER 的那张。
2. **EXIF 时间读错 IFD**（[backend/scanner.py](backend/scanner.py) `extract_exif_data`）
   原来只遍历 `img.getexif().items()`（IFD0），而真实相机把 `DateTimeOriginal`(36867) 放在
   Exif 子 IFD(0x8769) 里 ⇒ 拍摄时间一直静默退回 mtime 并标 `inferred`。现在合并两个 IFD，
   且 `DateTimeOriginal` 优先于 `DateTime`（快门时间不该输给"文件最后一次被改写"）。
3. **`cursor` 名遮蔽，服务起不来**（[backend/accounts.py](backend/accounts.py) `seed_access`/`ensure_admin`）
   签名带默认 `None` 的 `cursor` 参数，函数体却直接 `cursor.fetchone()` ⇒
   `TypeError: 'NoneType' object is not callable`，被 lifespan 的 `except Exception: pass` 吞掉，
   表现是 uvicorn 反复打 `Failed to complete server startup.` 且**没有 traceback**、`curl` 永远
   Connection refused。现在两函数自己建 cursor，lifespan 也把异常打出来而不是静默。
4. **首个账号也要邀请码**（同上 `register_user`）⇒ 空库建不出第一个账号，`ensure_admin()` 直接失败，
   产品无法自举。改成 `first = COUNT(*) FROM users == 0`，首个账号豁免。
5. **`_mark` 名遮蔽**（[backend/uploads.py](backend/uploads.py) `complete_upload`）局部字符串覆盖了同名
   内部辅助函数 ⇒ `TypeError: 'str' object is not callable`。改名 `_update_session(...)`。
6. **分片号越界能写盘**（同上 `begin_part`）算最后一片的 ceiling 用 `min(part_number, parts_expected)`，
   传 `parts/2` 会得到 ceiling=0 然后写成功。现在显式拒绝 `<1` 和 `> parts_expected`。
7. **AI 配额降级分支 KeyError**（[backend/ai.py](backend/ai.py) `draft_event`）`local["notes"].append(...)`
   在 `parse_local` 某些返回路径下没有 `notes` 键。改成 `setdefault`。
8. **节点挂图一个文件都收不进来**（[backend/main.py](backend/main.py) `api_node_media`）
   路由是 `async def`，里面定义的 `chunks()` 也是 async generator，而
   `uploads.save_small_upload()` 内部是 `for chunk in chunks:` ⇒
   `'async_generator' object is not iterable`，被 `except Exception` 吞进 `errors`，`saved: 0`。
   改成同步 `def` + `def chunks(handle=upload.file)`：Starlette 早就解析完 multipart 并把上传 spool 好了
   （小的在内存、大的落盘），`upload.file` 是普通阻塞文件对象，FastAPI 会把同步 handler 丢进线程池。
9. **注册限流排在邀请码闸门后面**（同上 `api_register`）⇒ 无码暴破永远走那条便宜的 403，
   计数器根本不动，攻击者可以线速猜邀请码。guard 移到最前面。

还有一处不是 bug 但是骗人：`POST /api/upload-oss` 在本地存储下原来会回 `queued 412`，
而每一个都会被后台静默拒掉。现在直接 400 说清"当前存储是本地的"。
另外两个小口子也补了：`_public()` 里 `parts_received` 一会儿是整数一会儿是列表（续传客户端要知道
**缺哪几片**，不只是缺几片），四个去重出口漏了 `asset_path`（`find_duplicate` SELECT 的列名是 `path`，
前端读 `init?.asset_path` 会拿到空路径）。

## 照片到底存在哪儿（这一轮补的"不许撒谎"）

**默认就是本地磁盘，没有云端副本。** 落点是 `<服务器进程的 cwd>/storage/<user_id>/<内容摘要前16位>-<原文件名>`，
`assets.path` 存的是**这个相对形态**（不是绝对路径），全仓库统一按 cwd 解析：`thumbs.py` 的
`THUMB_DIR`、`main.py` 的 `BACKUP_DIR`、`FileResponse(row["path"])` 都是。所以**服务器的 cwd 决定照片落在哪**，
换目录启动就等于换了一个 storage。

`config/config.json` 的 `storage.provider` 决定要不要再推一份到 OSS：

- `local`（默认）⇒ `queue_oss_upload()` 直接返回 `False`，后台上传线程根本不启动。
- `oss` 但 `BYGONE_OSS_ACCESS_KEY_ID` / `BYGONE_OSS_ACCESS_KEY_SECRET` 没设 ⇒ **同样是 `False`**。
  这是最容易踩的坑：配置写着 `oss`，看着像开了云备份，实际一个字节都推不出去，
  `assets.object_key` 永远是 `NULL`。

第二轮之前这里是**静默失败**的：worker 每个文件抛一次异常，日志里淹掉，接口照样回"上传成功"。
现在三处都会说真话：

| 位置 | 说什么 |
| --- | --- |
| 启动日志 | `provider` 是 `oss` 但缺凭证 ⇒ `warning: ... files will stay local only, with no cloud copy`；凭证齐 ⇒ `cloud copies on: bucket=... endpoint=...`；`local` ⇒ `storage is local only; uploads are not copied to any cloud bucket` |
| 上传接口回执 | `complete_upload` / `save_small_upload` / `POST /api/nodes/media` 都带 `oss_queued`（这一个文件有没有排上云端）和 `oss_configured`（这台机器到底配没配云端）。两个字段分开，因为"没上云"有两种完全不同的原因：没配（正常）、配了但被拒（要查） |
| 前端 | `UploadPanel` 收尾文案：没配云端就说「文件保存在这台机器上，没有云端副本。」，配了就说「其中 N 个已排队上传云端。」 |

`POST /api/upload-oss`（管理员整库补推）在本地存储下**直接 400** 说明原因，而不是回一个
`queued: 412` 然后每一个都被后台拒掉。

同一轮还堵了个密钥泄漏：`POST|PUT|DELETE /api/config` 原来会把**整个存活配置连真密钥一起**回吐，
其中 DELETE 那次正好是没人盯着屏幕的时刻。现在三个写接口都过 `_masked()`，形状和 `public_config()`
一致；`_merge_masked()` 让表单回传的空字符串表示"别动它"而不是"清掉它"——否则一次普通的设置保存
就会把 OSS 密钥和 AI key 抹成空，静默关掉云备份。**清密钥是去服务器上改 config.json 的 deliberate 动作**，
不从 UI 走。

## 怎么验证（一条命令）

```bash
./scripts/selftest.sh
```

它会：生成两份一次性配置 → 编译并 import 全部后端模块 → 起一个**只连 scratch schema** 的服务器 →
跑权限/AI 解析/AI 设置/备份往返 → 跑 `tests/test_gates_uploads.py` 的 17 组 → 收尾杀服务器。
当前是 **130 项 HTTP 检查 + 15 权限 + 15 AI 解析 + 18 AI 设置 + 9 备份，全过**
（`FAILURES: 0`，9 个后端模块编译并 import 通过）。前端那两步在 WSL 里会 skip（见下面第一条坑），
要在 Windows 侧单独跑。

单独跑某一组：

```bash
./scripts/rebuild-preview.sh        # 重建 preview_demo（会 DROP，只碰这个 schema）
./scripts/dev-server.sh             # 起服务器并等到它真的应答，起不来就把日志末 40 行打出来
BYGONE_TEST_URL=http://127.0.0.1:8010 \
BYGONE_TEST_CONFIG=/tmp/bygone-test/config.unit.json \
./bin/python tests/test_gates_uploads.py
```

`test_gates_uploads.py` **运行中会改写配置文件的 `limits` 段**（这是故意的：它要证明改配置不用重启，
每次改完还会回读 `/api/limits` 确认服务器真的看见了新值）。所以 `BYGONE_TEST_CONFIG`
**永远指向临时文件**，绝不指向 [config/config.json](config/config.json)。

## 四条容易踩的

- **前端必须在 Windows 侧构建。** `frontend/node_modules` 是 pnpm 装的，rollup 的原生二进制跟平台绑定，
  从 WSL 里跑会报 `Cannot find module @rollup/rollup-linux-x64-gnu`（npm optional deps 那个老毛病）。
  selftest 检测到跨平台缺失会 skip 并提示，不算失败。PowerShell 里：
  ```powershell
  $node = "C:\Users\jiuzhou\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"
  cd D:\Bygone\frontend
  & $node "node_modules\.pnpm\vue-tsc@2.2.12_typescript@5.9.3\node_modules\vue-tsc\bin\vue-tsc.js" --noEmit
  & $node "node_modules\.pnpm\vite@6.4.6\node_modules\vite\bin\vite.js" build
  ```
  `node_modules/vue-tsc/bin/...` 这种顶层路径**不存在**，必须走 `.pnpm` 真身；`static/dist/` 是 gitignore 的。
- **`public` schema 是真实数据（5 个用户），测试只能碰 `preview_demo` 和 `bygone_boot`。**
  曾经有一个上一轮会话遗留的 uvicorn 还挂在 8000 端口、连着 `public`，
  `test_permissions.py` 的默认 BASE 正好是 8000，于是它把注册请求打到了真实档案上（被邀请码闸门挡了 403，
  侥幸没写进去）。现在所有测试都显式传 `BYGONE_TEST_URL`，`dev-server.sh` 也会**先确认端口是静的**再启动，
  并检查自己起的 PID 还活着 —— 否则"应答的那个进程"可能根本不是刚启动的那个。
- 含中文的文件**只用编辑工具改**，别用 PowerShell `-replace` + `Set-Content`：会按 ANSI 读、按 UTF-8 写，
  把 `detail="用户不存在"` 变成 `detail="鐢ㄦ埛涓嶅瓨鍦?` 并把整个文件改成 CRLF。
- 后台起服务用 `setsid ... & disown`；`pkill -f` 在这个环境里常报 Permission denied，改用 `pgrep -f` + `kill`。

CDP 截图脚本放在 `C:\Users\jiuzhou\AppData\Local\Temp\bygone-shot\`（不算仓库内容）：
`shoot_ai_header.mjs` 看 AI 弹窗、`shoot_pages.mjs` 看登录/传记、`shoot_ai_settings.mjs` 看模型设置。
脚本里用 `fetch('/api/login')` 拿 cookie 再刷新，因为登录是 **cookie 会话**，不是 bearer token。

## 明确没做的（按可能性排序）

1. **全链路 HTTP 明文。** 上公网前要：备案域名 + TLS + 反向代理，并给 cookie 补 `secure`
   （`backend/accounts.py` 的 `set_session_cookie` 现在只有 `httponly` + `samesite="lax"`）。
   反代之后还要把 `limits.trust_proxy_headers` 打开，否则所有匿名请求共用一个限流桶。
2. **没有内容安全审核。** 照片落地那一刻是唯一能做审核的时机 —— 这也是**现在走服务端中转、
   不做浏览器直传 OSS** 的原因：直传会绕过这个时机。真要上公开注册，这一项得先补。
3. **用户还不能自助注销。** `DELETE /api/users/{id}` 是 `require_admin()` 的管理员操作，
   个保法 47 条和工信部通报的高频项都指这个。
4. **窄屏没适配**：`< 1100px` 时抽屉和星空会挤，页头按钮也不折叠。新加的 `UploadPanel` 做了 `<640px`
   的降级，但整站还没有。
5. **抽屉信息顺序**：`EditorDrawer.vue` 现在依次是 分享 → 个人信息 → 记下一段人生 → 阶段 → 亲友 → 媒体，
   主操作「记下一段人生」排在第三位。
6. **分享页** `/share/:token` 只有基础卡片；**旧客户端** `static/app.js` + `static/index.html` 还挂在 `/legacy`。

## 设计上的几个取舍（改之前先读）

- **配额耗尽不是错误。** AI 次数用完，`draft_event` 返回 `engine="local-quota"` + 本地规则解析的草稿
  + 一句说明。用户打了一句话，就该拿回一句话，而不是一个 429。
- **登录锁定期内正确密码也被拒。** 否则攻击者可以故意把账号主人锁在门外，变成一种骚扰；
  现在对双方行为一致。
- **`uploadOne` 从不 throw。** 重试耗尽只把 `phase` 置 `failed` 并把原因写进 `message`，
  这样一个坏文件不会拖垮整批。
- **分片走裸 `application/octet-stream`，不套 multipart。** 分片本身就是我们要的字节，
  套一层表单编码只多一次拷贝；服务端 `async for chunk in request.stream()` 边收边写盘并硬顶 ceiling，
  谎报大小的客户端撑不爆堆。
- **进度按字节加权，不按文件数。** 否则"1 个 2GB 视频 + 40 张缩略图"的队列在缩略图落地后会显示 97%。
- **超过 256MB 浏览器不算摘要**（`HASH_LIMIT_MB`）。SubtleCrypto 没有增量 API，算摘要要把整份读进内存；
  服务端从不信客户端摘要来认文件，只用它快速失败和发现截断，所以传空串是安全的，合并时服务端自己算。
- **`register_rate` 默认从 5 抬到 20。** 一户人家在一个 NAT 地址下开四个账号是正常的下午，不是攻击；
  真正约束"谁能注册"的是邀请码，这个计数器只需要让猜码慢到不值得开始（8 字符 × 32 符号 ≈ 40 bit，
  每天几千次尝试也是噪音）。
- **限流阈值不写死在代码里，也不对外公开。** `GET /api/limits` 只暴露用户需要知道的那几个上限
  （要不要邀请码、单文件多大、一片多大、配额多少），`*_rate` 一个都不给 —— 告诉了攻击者就等于
  告诉他每秒试几次刚好不被发现。测试里专门有一条检查守着这一点。
- **AI 配额这条路径原来结构性不可达。** `ai_record()` 只在模型真的回答了之后才记账，而测试配置里
  `provider` 是 `local` ⇒ `ai_ready()` 为假 ⇒ `draft_event` 在配额检查之前就返回本地解析。
  所以"用完配额会怎样"这件事**从来没有被测过**。现在 `test_gates_uploads.py` 自己起一个
  OpenAI 形状的桩网关（`_StubAIHandler`，数着被调用了几次），把 `ai` 段临时指过去，
  才第一次真的走到 `engine="local-quota"`，并且顺带验证了"回退那次没有偷偷调用模型"。
