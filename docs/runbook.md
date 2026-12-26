# 单机部署与运维手册

## 部署边界与权限

本版采用 **SQLite 单机、本地磁盘、一个 app 容器、一个 Uvicorn worker**。Redis 未使用，
/health 的 redis.status 固定为 not_used，不代表 Redis 故障。不要增加副本、共享网络盘或启动多 worker：
session、调度状态和限流桶仍在进程内，重启会使登录失效。SQLite 没有可单独停止的数据库服务。

日常用户只需要网页 operator 账号；viewer 只读。服务器、Docker socket、.env、备份目录和 cron
由运维管理员管理，不向学生提供 root、SSH 或 Docker 组权限。
Compose 用 UID/GID 10001 运行容器，数据库在 app_data 卷，备份在独立 app_backups 卷，
备份不在 static、templates 或任何 Web 目录中。卷仍在同一主机，不能抵御整机丢失；
管理员应另行将备份安全复制到异机，密钥通过独立的受限渠道备份。

**现有调度限制**：仓库有 SyncScheduler，但启动生命周期尚未注册自动遍历账号的后台循环。
部署这套运维文件不会凭空启用定时同步，当前同步时间主要由手动刷新和已保存指标产生。
需要最新数据时请手动刷新。

## 首次启动（Linux，Docker Compose v2）

在受限服务器目录（例如 /srv/erp）由管理员执行：

```sh
cp .env.example .env
chmod 600 .env
# 编辑 .env，填入已申请的 TikTok 参数和有效 Fernet key；不要把值粘贴到工单、聊天或日志。
docker compose up -d --build
docker compose ps
curl -sS http://127.0.0.1:8000/health
```

新密钥由管理员生成并保存到受限 .env，不写在命令参数或源码里。
Compose 的 env_file 将 .env 注入进程，.env 不进入镜像；DATABASE_PATH/TIKTOK_DB_PATH
统一固定到 /data/tiktok_tokens.db。主机端口可用 APP_PORT 设置，默认只监听 127.0.0.1:8000。
远程访问应由管理员配置 HTTPS 反向代理。不要直接对公网暴露未初始化的实例：
先在本机调用一次 /auth/bootstrap 创建唯一 admin，关闭首次初始化入口，再创建 operator。
目前接口通过 users 非空拒绝再次 bootstrap，admin 密码没有默认值。

可用本机 Python 交互创建管理员，不把密码写进命令历史：

```sh
python3 - <<'PY'
import getpass, json, urllib.request
payload = json.dumps({"username": input("Admin username: "), "password": getpass.getpass("Password: ")}).encode()
req = urllib.request.Request("http://127.0.0.1:8000/auth/bootstrap", data=payload, headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req) as r:
    print("Bootstrap HTTP", r.status)
PY
```

运维验收：

```sh
docker compose exec -T app python scripts/health_check.py
docker compose exec -T app sh scripts/backup_db.sh
docker compose exec -T app sh -c 'ls -l /backups/erp-*.sqlite3'
```

新数据库无 token/导入记录时计数为 0，时间为 null，不虚构成功时间。
已有本地数据库要停旧服务后由管理员将一致备份恢复进数据卷；不能仅复制正在写入的 .db 主文件。
不要运行 docker compose down -v，它会删除命名卷。

## /health 与监控

/health 正常为 HTTP 200 / status=ok，数据库缺失、锁定、只读、损坏或结构不完整为
HTTP 503 / status=degraded，database.detail 给出分类原因。返回 app、database、redis、
last_tiktok_sync_at、last_import_at；不返回密码、token、密钥和数据库路径。

健康检查对**已有数据库**执行事务写探针并回滚，不创建丢失的数据库。
最近 TikTok 同步时间取指标快照、标准表或成功手动刷新审计的最新时间（包括成功拉取 0 条）。
最近导入时间取成功提交过的批次，包括后来撤销的批次，表示导入事件时间而不是数据仍存在。
导入失败从 failed 批次和 import_csv 失败审计检查；预校验失败本来不生成批次，
因此两项分别报告，可能重叠，不能相加当成唯一批次数。

scripts/health_check.py 检查 HTTP、数据库可写、数据库盘空闲、过期 access/refresh token、
最近 24 小时失败批次/失败审计；只读 token 的过期时间，不解密或打印 token。
没有过期账号返回 PASS；access 过期提示刷新，refresh 过期需要管理员重新授权。
检查不主动刷新 token。磁盘默认要求至少 1024MB 且 10%，可调整 MIN_FREE_MB/MIN_FREE_PERCENT。
退出码 0 为全部正常，1 为异常，2 为参数错误。HTTP 不通也继续检查本地数据库。
错误日志只有安全分类，不记录完整 CSV 或外部平台原始响应。

管理员用户 crontab 示例（服务器时区，使用绝对路径；先建立私人日志目录）：

```sh
mkdir -p /srv/erp-ops-logs
chmod 700 /srv/erp-ops-logs
crontab -e
```

```cron
*/5 * * * * cd /srv/erp && umask 077 && /usr/bin/docker compose exec -T app python scripts/health_check.py >> /srv/erp-ops-logs/health.log 2>&1
15 2 * * * cd /srv/erp && umask 077 && /usr/bin/docker compose exec -T app sh scripts/backup_db.sh >> /srv/erp-ops-logs/backup.log 2>&1
```

确认 docker 的实际路径；日志定期轮转。脚本打印异常、返回非零，不会自动发送通知。
容器 healthcheck 标为 unhealthy 不等于 Docker 会自动重启，管理员仍需检查。
如容器彻底停机，cron 的 docker exec 会失败并记录在日志中。

## 每日备份与恢复

backup_db.sh 调用 Python SQLite backup API 生成一致快照（包含 WAL 中已提交数据），
先写随机 .partial 文件、完整性校验、权限 600，再原子更名。
默认 /backups，可传 --backup-dir；保留 7 天，只有成功完成新备份后才清理本脚本命名的旧备份，
不删除无关文件。目录 700、文件 600，备份仍含账号数据与加密 token，应按敏感数据保管。
单机原生部署可以执行 sh scripts/backup_db.sh --database /srv/erp-data/tiktok_tokens.db --backup-dir /srv/erp-backups。
Windows/NTFS 不具备 POSIX 600 语义，权限验收必须在 Linux 容器/主机进行。

恢复前先停应用和对应 cron，确认选中的备份日期及与之匹配的 token 加密密钥。
旧备份中的 refresh_token 可能已经被 TikTok 轮换作废，数据库恢复不能使它重新有效；
如恢复后全部或部分 401，需要重新授权，不能不断重试旧 refresh_token。

1. 停服务；保留原库和 WAL 文件便于回退。下面代码在一次性容器里运行，不需要 root。
2. 将 BACKUP_NAME 换成 /backups 中已经核实的文件名，再运行。不要使用未经核实的下载文件。

```sh
docker compose stop app
docker compose run --rm --no-deps -T -e BACKUP_NAME=erp-YYYYMMDDTHHMMSSZ-xxxxxxxxxxxx.sqlite3 app python - <<'PY'
import os, sqlite3
from contextlib import closing
from pathlib import Path
from datetime import datetime, timezone
name = os.environ["BACKUP_NAME"]
assert Path(name).name == name
source = Path("/backups") / name
assert source.is_file()
os.umask(0o077)
target = Path("/data/tiktok_tokens.db")
staged = Path("/data/restore-staged.sqlite3")
assert not staged.exists(), "Inspect/remove a previous staged restore first"
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
    assert src.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with closing(sqlite3.connect(staged)) as dest:
        src.backup(dest)
        assert dest.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
archive = Path("/data") / ("before-restore-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
archive.mkdir(mode=0o700)
for suffix in ("", "-wal", "-shm", "-journal"):
    old = Path(str(target) + suffix)
    if old.exists():
        old.rename(archive / old.name)
staged.chmod(0o600)
staged.replace(target)
print("Restore completed; old database retained privately")
PY
docker compose up -d
docker compose exec -T app python scripts/health_check.py
```

3. 检查 /health、登录、导入历史与视频数据，再由管理员验证账号授权。检查通过后恢复 cron。
不要将 .env 或密钥混在备份文件里；密钥丢失时无法解密 token。

## 服务器密钥轮换

scripts/rotate_key.py 是按账号迁移的最小服务器工具，默认 dry run。
管理员在受限 .env 中准备 TIKTOK_TOKEN_ENCRYPTION_NEXT_KEY，
重新创建容器使进程获得新旧两把密钥；浏览器不接收密钥。
网页 operator/viewer 不可调用密钥管理；学生无需登录服务器。
先备份，再执行：

```sh
docker compose up -d --force-recreate
docker compose exec app python scripts/rotate_key.py --open-id ACCOUNT_ID --admin-user ADMIN_NAME
docker compose exec app python scripts/rotate_key.py --open-id ACCOUNT_ID --admin-user ADMIN_NAME --apply
```

脚本交互读取 admin 密码，验证 active admin；operator 被拒绝。
--apply 在一个事务中改写两段密文并追加审计；锁定刷新中的账号不迁移。
账户标识可由管理员在原有授权页面确认，不导出 token。
将所有已授权账号完成迁移、验证可用后，管理员在 .env 将 NEXT 提升为主密钥并移除 NEXT，
再次重建容器。**未完成全部账号迁移前不能删除旧密钥**。
旧备份需要旧密钥，按备份保留期独立保存。脚本不自动修改 .env，也不打印任何密钥或 token。

## 五类故障排查

### 服务起不来
- 管理员查看 docker compose ps、docker compose logs --tail=100 app，禁止把完整配置/密钥输出复制到工单。
- 检查 .env 必填项、Fernet key 格式、镜像构建网络、端口占用、数据卷是否可写。
- docker compose config --quiet 可验证配置，避免直接打印展开后的环境变量。
- 确保卷归 UID/GID 10001；不要用 chmod 777 或改成 root 运行作为长期解决方式。
- 当前 /health 只在启动成功后可用；缺必填配置导致启动失败时直接查进程日志。

### 数据库连不上
- SQLite 无独立 db 容器；检查 /data/tiktok_tokens.db 是否存在，卷是否挂载，目录和文件权限。
- /health 的 locked 表示有长事务；确认只运行一个实例，停止异常脚本后重试。
- 不要删除 WAL/SHM 来“解锁”，不要在库丢失时反复重启并误建新库掩盖问题。
- read-only 检查目录及文件写权限；corrupt 从完整性验证过的备份恢复。
- 故障演练只在隔离测试库进行：获取 BEGIN EXCLUSIVE 锁后请求 /health 应为 503/degraded，
  释放锁后恢复 200；也可指向不存在的隔离数据库，确认探针不创建新库。
  验收测试 tests/test_operations.py 已包含这两种故障；不要为了演练删除生产库。

### TikTok 全部 401
- 先区分工作台 session 失效和平台 token 失效；服务重启后用户需重新登录。
- 运行监控查看过期计数，核对服务器时间、密钥是否与库一致、近期是否恢复旧备份/轮换密钥。
- 当前业务路由把部分刷新异常统一返回 401，所以 401 也可能是上游网络/限流，
  不能据此立即认定所有授权都失效。检查管理员审计与安全日志，避免持续重试导致限流。
- 检查 TikTok 沙箱 target user、应用配置与 scope；refresh token 已失效时由管理员重新授权。
- 不要求 operator 查看或复制 App Secret/token。

### CSV 导入全失败
- 先下载模板检查标题、发布时间、播放量/阅读量必填列及时间格式；文件须 .csv、<=10MB，
  UTF-8/UTF-8-SIG/GBK。下载错误行报告修正，不能把完整 CSV 发到公共日志。
- 权限 401/403 先重新登录或确认 operator 角色；422 看行号与列名；503 检查数据库与磁盘。
- 近24小时监控包括未生成批次的 validation_failed 审计；与前端预校验区分，
  单纯点击预校验尚未提交不会作为失败导入批次。
- 显式勾选跳过错误行才允许部分导入；不要用跳过掩盖全部列名错误。

### 磁盘满
- 检查 df -h、df -i、docker system df 和监控中的剩余空间，区分数据卷和宿主机磁盘。
- 暂停导入/刷新，清理确认可删的旧日志、构建缓存，保留至少一份验证过的备份。
- 不运行无选择的 volume prune，不删除数据库、WAL 或未完成迁移所需密钥。
- 先释放空间再备份；备份失败不会执行旧备份清理。恢复可写后验证 /health 和监控。
- 本版本备份保留7天不限制数据库增长，定期检查磁盘容量。

## 设计依据

- [Docker Compose 服务配置](https://docs.docker.com/reference/compose-file/services/)：env_file、healthcheck、卷与非 root 运行。
- [Python SQLite backup API](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup)：使用数据库快照备份，避免简单复制热库。

