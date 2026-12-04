# Bygone

一份把照片、人和事件放进同一片星空的个人档案。本地优先：文件留在你自己的机器上，
数据库里只存索引。

## 跑起来

需要 Python 3.12+、一个 PostgreSQL，以及 `frontend/` 下装好的 node_modules。

```bash
./bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

第一次启动会建表，并按 `config/config.json` 里的 `admin_username` /
`admin_password` 建出第一个管理员。**第一个账号不需要邀请码**——否则产品没法自举。

前端改动要重新构建才会生效（`node_modules` 是 pnpm 布局，bin 在 `.pnpm/` 下面）：

```bash
cd frontend && pnpm build      # 或 npx vite build
```

## 配置

`config/config.json`（不入库）：

| 键 | 说明 |
| --- | --- |
| `database_dsn` | PostgreSQL 连接串。也可以用环境变量 `BYGONE_DSN`，优先级更高 |
| `admin_username` / `admin_password` | 只在还没有任何用户时用到 |
| `storage.provider` | `local`（默认）或 `oss` |
| `ai.provider` / `base_url` / `model` | 生成草稿用的模型。`local` 表示只用内置规则解析 |
| `limits` | 见下 |

`config/config.test.json` 是一份**不含任何密码**的样例，测试脚本从它派生配置。
DSN 走 `BYGONE_DSN` 环境变量，不要写进任何会提交的文件。

### limits

所有闸门都是配置项，改完**不用重启**——每个请求都重读配置文件。

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `require_invite` | `true` | 注册是否需要邀请码。库里没人时自动放行 |
| `login_rate` | `10` | 每分钟同一来源的登录尝试数 |
| `register_rate` | `5` | 每 5 分钟同一 IP 的注册尝试数 |
| `write_rate` | `120` | 每分钟每个账号的写请求数 |
| `ai_rate` | `30` | 每分钟每个账号的 AI 草稿请求数 |
| `upload_rate` | `600` | 每分钟每个账号的分片请求数（一个 200MB 视频约 50 片） |
| `trust_proxy_headers` | `false` | 是否相信 `X-Forwarded-For`。**只有在反向代理之后才打开** |
| `ai_daily_quota` | `20` | 每人每天的 AI 草稿次数。`0` = 不限 |
| `storage_quota_mb` | `2048` | 每人可占用的空间。`0` = 不限 |
| `max_upload_mb` | `512` | 单个文件上限 |
| `upload_part_mb` | `4` | 分片大小 |

`0` 一律表示"关闭计量"，不是"禁止"。

## 注册与邀请码

注册默认是邀请制的。管理员在「用户管理 → 邀请码」里生成码，发给家人。
码可以设定使用次数和有效期，可以作废，作废不影响已经注册的人。

登录连续失败 8 次会锁 15 分钟——**锁定期内连正确密码也会被拒**，
这是有意的：否则攻击者只要一直试，就能把账号的主人锁在外面变成一种骚扰，
而现在的行为对双方一致。

AI 次数用完不会报错，草稿**回退到本地规则解析**并说明原因。用户打了一句话，
就该拿回一句话。

## 上传

两条路，用途不同：

- **扫描本地文件夹**（`POST /api/scan`）：照片已经在跑档案的这台机器上时用。快，
  但只能看见服务器自己能打开的路径。
- **分片上传**（`POST /api/uploads` → `PUT .../parts/N` → `POST .../complete`）：
  手机、或者任何不共享服务器文件系统的机器用这条。

分片上传的行为：

- 客户端可以带 `sha256`。服务端在合并时会自己算一遍，**不一致就拒绝入库**；
  一致且库里已有同一份内容，直接返回 `status: "instant"`，不占第二份空间。
  超过 64MB 的文件浏览器不再算摘要（要整份读进内存），改由服务端在合并时算。
- 分片可以**乱序**传，断了重连后 `GET /api/uploads/{id}` 会告诉你哪些片已经到了。
- 落盘用 `os.replace`，同名文件靠内容摘要前缀 + 递增后缀区分，**不会覆盖**。
- 拍摄时间从 EXIF 读（`DateTimeOriginal` 优先于 `DateTime`），读不到才退回文件时间，
  并把 `time_confidence` 标成 `inferred`。
- 放弃的会话在 24 小时后由启动时的清理回收。

分片走裸 `application/octet-stream`，不套 multipart：分片本身就是我们要的字节，
套一层表单编码只多一次拷贝。

## 测试

```bash
./scripts/selftest.sh
```

它会依次跑：模块编译与导入 → schema/权限测试 → 起一个临时服务器跑 HTTP 集成测试
→ 前端类型检查与构建。第一组失败就停，因为代码连导入都过不了的话，后面都是噪音。

只想跑某一组：

```bash
PYTHONPATH=. ./bin/python tests/check_imports.py
PYTHONPATH=. ./bin/python tests/test_permissions.py

./scripts/dev-server.sh          # 起一个 127.0.0.1:8010 的临时服务器
BYGONE_TEST_URL=http://127.0.0.1:8010 \
BYGONE_TEST_CONFIG=/tmp/bygone-test/config.http.json \
PYTHONPATH=. ./bin/python tests/test_gates_uploads.py
```

`tests/test_gates_uploads.py` 会在运行中改写配置文件的 `limits` 段——这既是测试手段
（证明改配置即时生效），也意味着跑完之后配置里的值可能不是初始值。**永远指向一份
临时配置**，不要指向真的 `config/config.json`。

`scripts/rebuild-preview.sh` 会把 `preview_demo` schema 整个删掉重建。测试数据都在那里，
真实档案在别的 schema。

## 已知的边界

- 全链路还是 HTTP 明文。上公网前需要：备案域名、TLS、反向代理，并把 cookie 加上
  `secure`（`backend/accounts.py` 的 `set_session_cookie`）。
- 在反向代理之后要把 `trust_proxy_headers` 打开，否则所有匿名请求会共用一个限流桶。
- 没有内容安全审核。照片落地那一刻是唯一能做审核的时机，所以现在走服务端中转
  而不是浏览器直传 OSS——直传会绕过这个时机。
- 用户还不能自助注销账号（`DELETE /api/users/{id}` 是管理员操作）。
- 窄屏（<1100px）布局仍然挤。
