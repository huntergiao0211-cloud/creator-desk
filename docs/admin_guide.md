# 内容数据台 · 管理员指南

## 开通账号与分配角色

首次部署由服务器管理员在本机完成 `POST /auth/bootstrap`，创建唯一管理员后再开放访问。已有用户的实例会返回 409。初始化命令和私密配置见[单机运维手册](runbook.md)。

管理已有实例时，先在看板以 admin 登录，再在**同一浏览器、同一站点**打开 `/docs`。展开对应接口，点 **Try it out → Execute**。请求沿用工作台会话。401 时重新登录，403 时核对当前角色。

| 目的 | 操作 |
| --- | --- |
| 查人 | `GET /admin/users`。核对用户 ID、用户名、角色和启用状态。 |
| 开通账号 | `POST /admin/users`。填写 `username`、新用户自己的初始 `password` 和 `role`。只需查看用 `viewer`，需要导入、撤销本人批次或刷新当前账号用 `operator`。通过私密渠道交付凭据。 |
| 调岗或离岗 | `PATCH /admin/users/{user_id}`。按需提交 `{"role":"viewer"}` 或 `{"is_active":false}`。再查询列表核对结果。保留一名可登录的 admin，不停用或降级唯一管理员。 |
| 提供账号看板 | 和账号持有人完成 TikTok 授权，提供回调后的 `/?open_id=…` 看板链接。提供链接时核对昵称，避免把另一账号的页面交给运营。 |

## 查一次操作

在同一会话执行 `GET /admin/audit-logs`，查看最近至多 200 条。按出事时间、用户 ID、操作和目标定位记录；用户 ID 可用用户列表对照。CSV 导入查看 `import_csv`，撤销查看 `import_rollback`，手动刷新查看 `manual_refresh`，密钥轮换查看 `key_rotate`。阅读 `result` 区分成功、失败和仅发起请求。导入批次还可以在看板“导入历史”按文件名、导入人和时间交叉核对。审计日志仅追加。

## 健康检查、备份与密钥

以下命令供有服务器权限的管理员在项目目录执行。日常运营只需工作台账号。

| 事项 | 执行与核验 |
| --- | --- |
| 巡检 | 查看 `/health`，核对数据库状态及最近同步、导入时间。SQLite 故障返回 503 和 `degraded`；本版 Redis 为 `not_used`。执行 `docker compose exec -T app python scripts/health_check.py` 查看逐项结果；非零退出时按失败项处理。 |
| 备份 | 执行 `docker compose exec -T app sh scripts/backup_db.sh`，确认完整性校验成功。在容器内用 `ls -l /backups` 核对新文件仅所有者可读写。Linux 备份文件权限 600，成功备份后清理超过 7 天的本工具备份。每日 cron 示例见运维手册。 |
| 恢复 | 先确认备份日期和匹配的解密密钥，暂停 cron 并停 app。按手册“每日备份与恢复”在临时文件恢复和校验，保留原库，再替换并启动。检查健康、登录、视频、导入历史和授权后再恢复 cron。恢复旧库后个别账号可能需要重新授权。 |
| 轮换 | 先备份。仅在服务器准备新旧环境变量，按手册重建容器。执行下列命令逐账号试运行；结果通过后在同一命令末尾追加 `--apply`。验证账号仍可读取以及轮换审计，再处理下一账号。全部迁移后提升新主密钥并重建容器；为旧备份单独保留对应密钥。 |

```sh
docker compose exec app python scripts/rotate_key.py --open-id ACCOUNT_ID --admin-user ADMIN_NAME
```

替换账号标识及管理员名，密码由交互提示读取。App Secret 和 Fernet 密钥留在服务器端受限环境中。以上操作的完整恢复命令、cron 配置和五类故障处理见[部署与运维手册](runbook.md)。
