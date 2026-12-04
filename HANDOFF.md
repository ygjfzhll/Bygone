# 交接：从哪里继续

最后更新：2026-12-04。上一段工作在另一个会话里做完，这里是它停下的位置。
更完整的项目规则见 [AGENT.md](AGENT.md)，这份只讲"现在到哪了、下一步做什么"。

## 已经上线并验证过的

| 提交 | 内容 |
| --- | --- |
| `239bfd3` | 界面重做：统一玻璃面、控件、页头胶囊、弹窗重排；`style.css` 带 `?v=mtime` 防缓存 |
| `410be51` | 一句话多件事：`period`→阶段、`event`→星，本地规则同步支持 |
| `66e0691` | 模型设置面板（管理员）：服务商/地址/模型/密钥/超时/温度 + 测试连接 |

三个提交都已推到 GitHub。线上 `127.0.0.1:8000` 已经在跑最新前端（`index-Dky6aJXg.js`）。

## 实测结论（可直接引用）

- 一句话两件事：`2001 年我上了小学，2007 年全家搬到了杭州` → 两张「一件事」卡 → 落库两条 `life_events`。
- 一段时间：`2010年9月1日到2014年6月30日，我在南京大学读书` → 一张「一段时期」卡 → 落库一条 `milestones`（`2010-09-01` → `2014-06-30`）。
- 测试：`tests/test_ai_parse.py` 15 项、`tests/test_ai_settings.py` 18 项全过；权限 15 项、备份往返全过。
- 当前模型是 `grok-4.7`（`http://47.91.2.252:8317/v1`），实测往返 1.6–5 秒，探测提示词是 `ping`。

## 明确没做的（按可能性排序）

1. **窄屏没适配**：`< 1100px` 时抽屉和星空会挤，页头按钮也不折叠。这是目前最影响观感的一项。
2. **抽屉信息顺序**：`EditorDrawer.vue` 现在依次是 分享 → 个人信息 → 记下一段人生 → 阶段 → 亲友 → 媒体，
   主操作「记下一段人生」排在第三位。要么把待办式主操作提到第一，要么拆成两个 tab。
3. **分享页**：`/share/:token` 只有基础卡片，没有做和主站一致的视觉。
4. **旧客户端**：`static/app.js` + `static/index.html` 还挂在 `/legacy`，确认不要了可以删。

## 怎么本地验证

```bash
# 1) 起一个干净 schema（不要动正式库）
wsl -e bash -lc "cd /mnt/d/Bygone && ./bin/python /mnt/c/Users/jiuzhou/AppData/Local/Temp/preview_boot.py"
```
# 2) 预览服务（8011）带上 search_path
export BYGONE_DSN='postgresql://bygone:Bygone%23123%23@172.16.33.147:5432/bygone?options=-csearch_path%3Dpreview_demo%2Cpublic'
./bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8011
```

CDP 截图脚本放在 `C:\Users\jiuzhou\AppData\Local\Temp\bygone-shot\`（不算仓库内容）：
`shoot_ai_header.mjs` 看 AI 弹窗、`shoot_pages.mjs` 看登录/传记、`shoot_ai_settings.mjs` 看模型设置。
脚本里用 `fetch('/api/login')` 拿 cookie 再刷新，因为登录是 **cookie 会话**，不是 bearer token。

## 三条容易踩的

- 含中文的文件**只用编辑工具改**，别用 PowerShell `-replace` + `Set-Content`：会按 ANSI 读、
  按 UTF-8 写，把 `detail="用户不存在"` 变成 `detail="鐢ㄦ埛涓嶅瓨鍦?` 并把整个文件改成 CRLF。
- 前端改完必须 `cd frontend && node node_modules/vite/bin/vite.js build`，`static/dist/` 是 gitignore 的。
- 后台起服务用 `setsid ... & disown`；`pkill -f` 在这个环境里常报 Permission denied。
