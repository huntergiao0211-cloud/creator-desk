# 网页版：TikTok 接口与 CSV 数据台

Python 3.11+、FastAPI 项目，提供 TikTok 授权、账号与视频数据读取、视频号和小红书 CSV 导入，以及用户角色和审计日志。它与 Windows 桌面版相互独立，数据不互通。

**先创建管理员再开放访问。** 数据库中还没有用户时，查看、导入和 TikTok 授权接口不要求登录。首次启动只在本机访问，并立即完成管理员初始化。

当前没有定时同步，需手动刷新 TikTok 数据。使用者操作见[运营指南](user_guide.md)，管理员操作见[管理员指南](admin_guide.md)。

## 快速开始

服务器单机部署与故障排查见 [单机部署与运维手册](runbook.md)。
配置受限的 `.env` 后运行 `docker compose up -d --build`。
本版 SQLite 仅支持单实例、单 worker，不使用 Redis；数据库和备份使用独立持久卷。
健康检查为 `/health`（异常 HTTP 503 / degraded），管理员运行
`python scripts/health_check.py` 和 `sh scripts/backup_db.sh`。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# 编辑 .env，填入 TikTok 应用的真实值
uvicorn app.main:app --reload
```

打开 `http://localhost:8000/` 可使用最小数据看板。页面会读取账号资料和视频列表，点击“刷新数据”同步最新视频指标。

## 登录、角色与审计

首次启动时通过 `POST /auth/bootstrap`（表单或 JSON：`username`、`password`）创建唯一管理员。之后访问首页登录；登录状态只保存在服务端会话中，浏览器只收到 `HttpOnly`、`SameSite=Lax` 的随机 session cookie。`viewer` 只能查看，`operator` 可以上传 CSV 和刷新当前账号，`admin` 还可以管理用户、查看 `/admin/audit-logs` 并触发密钥轮换。

导入、手动刷新、用户管理和密钥轮换都会追加写入 `audit_logs`，日志没有删除接口，也不会记录完整 token、CSV 内容或密钥。需要轮换某个账号时，把新 Fernet key 放在服务端环境变量 `TIKTOK_TOKEN_ENCRYPTION_NEXT_KEY`，由 admin 调用 `POST /admin/security/rotate-key` 并提交 `{"open_id":"..."}`；接口不会返回密钥。确认所有账号完成迁移后，再将新 key 提升为 `TIKTOK_TOKEN_ENCRYPTION_KEY`。

## 沙箱与端到端检查

在 TikTok 开发者后台进入 **Sandbox → 添加 target user**，把用于测试的 TikTok 账号加入沙箱。应用审核通过前，TikTok Display API 只能在沙箱环境使用。授权完成后设置 `E2E_OPEN_ID`，运行 `python scripts/e2e_check.py`；脚本会逐步打印 PASS/FAIL，并区分 scope 未审核、限流、token 失效和 fields 格式错误。

`TIKTOK_TOKEN_ENCRYPTION_KEY` 必须使用 `Fernet.generate_key()` 生成并只放在环境变量中。数据库中的 token 字段以密文保存；多账号调用必须显式传 `open_id`。

启动时会校验以下必填变量；缺失或格式不正确时进程会以配置错误退出：

- `TIKTOK_CLIENT_KEY`
- `TIKTOK_CLIENT_SECRET`
- `TIKTOK_REDIRECT_URI`
- `TIKTOK_SANDBOX`（沙箱设为 `true`）

可选的 `DATABASE_PATH` 默认是 `tiktok_tokens.db`，`AUTH_STATE_TTL_SECONDS` 默认是 600 秒。SQLite 表会在 FastAPI 启动时自动创建。

## OAuth 流程

1. 打开 `GET /auth/tiktok`，接口生成一次性 `state` 并返回 `authorization_url`。
2. 在浏览器完成 TikTok 授权。回调地址必须和 TikTok 应用配置的 Redirect URI 完全一致。
3. TikTok 调用 `GET /auth/tiktok/callback?code=...&state=...`。服务端验证 `state` 后，将授权码提交给 `https://open.tiktokapis.com/v2/oauth/token/`。
4. access token 和 refresh token 只写入 SQLite；HTTP 响应仅返回 token 的脱敏前缀和两个过期时间，不会返回完整 token。
5. 业务代码调用 `refresh_token_if_needed(open_id)`。access token 距离过期少于 10 分钟时才刷新；刷新响应中的新 refresh token 会原子替换旧值，并通过数据库标记避免并发刷新。

授权 URL 的参数使用 TikTok 要求的 `client_key`、逗号分隔的 `scope=user.info.basic,video.list`、`response_type=code` 和 `redirect_uri`。

## 测试

```powershell
python -m pytest -q
```

测试使用 HTTP mock，不会请求真实 TikTok 服务，并覆盖成功刷新、失败处理和并发刷新。

## 账号资料与视频列表

- `GET /tiktok/profile?open_id=...` 从 SQLite 读取并自动刷新 access token，然后调用 TikTok `GET /v2/user/info/`。统计字段缺少权限时返回 `null` 和 `notice`，昵称与头像仍可展示。
- `POST /tiktok/videos/sync?open_id=...` 调用 TikTok `POST /v2/video/list/`，字段放在 JSON 数组中，每次只同步一页。视频元数据写入 `videos`，每次指标写入 `video_metrics_snapshots`。
- `GET /tiktok/videos?open_id=...` 返回视频元数据及每条视频最新的指标快照。视频列表遇到 429 会按 1 秒、2 秒退避重试两次，仍受限时返回 `rate_limited`。

## CSV 导入、预校验与撤销

视频号和小红书导入页提供标准模板下载：`/import/templates/video_channels.csv` 和 `/import/templates/xiaohongshu.csv`。上传只接受不超过 10MB 的 `.csv`，自动识别 UTF-8、UTF-8-SIG 和 GBK。系统会先检查标题、发布时间、播放量／阅读量列，以及每行的时间和数值；有错误时默认返回行号、列名和原因，不写入数据库，并可下载错误行报告。只有显式勾选“跳过错误行继续导入”才会写入有效行。

每次成功导入都会生成 `import_batch_id`，并在导入历史中显示导入人、成功数、跳过数、错误数和撤销按钮。批次只能由 admin 或该批次导入者本人撤销；若记录已经被后续批次覆盖，系统会拒绝撤销并保留原数据。撤销操作同样追加到 `audit_logs`。

## 安全约定

不要把 `.env` 或 SQLite 数据库提交到版本库。`.env.example` 只包含占位符；真实密钥应通过环境变量或本地未跟踪的 `.env` 提供。日志和 API 响应都不会打印完整 token。
