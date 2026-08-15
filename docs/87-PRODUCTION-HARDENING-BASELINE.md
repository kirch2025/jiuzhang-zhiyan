# 生产加固基线与运行边界

> 状态：2026-08-13 已实施并通过本机真实运行验收  
> 适用范围：`apps/api`、`apps/web`、PostgreSQL 运行角色、HARNESS 及本地服务管理  
> 2026-08-15补充：已按后续明确指令完成一次PostgreSQL全库自定义格式逻辑备份并通过`pg_restore --list`校验；归档日志、PITR、异机副本和完整恢复演练仍不在既有加固基线范围内。不得把配置密文回滚副本表述为数据库备份。

## 1. 实施结论

本轮加固保持既有业务口径、页面路径、数据库权威数据、量化参数与自动交易关闭边界不变，完成以下生产前基础治理：

1. 建立可回滚 Git 基线并保留原有工作；
2. 将日常运行、迁移治理角色分离，日常 API 角色不得建表、修改迁移账本或变更生产发布指针；
3. 生产模型引用固定到精确 `model_run_id + algorithm_code + artifact_checksum`，未发布制品不得进入生产排名；
4. 增加真实 PostgreSQL 隔离 Schema 集成测试、运行角色权限测试、风险模块覆盖率门禁与 Playwright 登录流程；
5. 将系统设置路由与 Schema、任务仓储、登录页样式从巨型聚合文件拆到独立边界；
6. 将原先在 FastAPI `BackgroundTasks` 中执行的 14 类长计算迁入 PostgreSQL 耐久队列，由独立 `sync-worker` 领取；
7. 将逐请求新建 PostgreSQL 连接改为进程内有界连接池，并增加请求 ID、结构化请求日志、Worker 任务事件和只读运行指标。

## 2. 代码边界

| 边界 | 责任 |
| --- | --- |
| `system_settings_router.py` | 就绪、系统配置、连接测试、运行指标等系统控制面 API |
| `system_settings_schemas.py` | 系统控制面输入输出契约；`schemas.py` 暂保留兼容导出 |
| `sync_job_repository.py` | `sync_job` 队列状态的创建、领取结果与终态持久化 |
| `durable_task_queue.py` | 受支持领域长任务、队列参数与领域运行终态映射 |
| `domain_job_dispatcher.py` | Worker 内的参数重建与领域服务调用；不接受任意模块或函数名 |
| `database.py` | 加密配置读取、有界连接池、连接健康检查、指标与关闭 |
| `observability.py` | `X-Request-ID`、低基数 HTTP 指标和脱敏结构化完成事件 |
| `operational_read_model_router.py` | 高成本驾驶舱读模型接口、缓存命中与失败关闭 |
| `read_model_service.py` | PostgreSQL 可重建读模型、时效、指纹和刷新 |
| `security_policy.py` | 本地、测试、生产模式及生产启动失败关闭契约 |
| `security_headers.py` | API 浏览器安全响应头 |
| `login.css` | 登录页 V3 样式；加载顺序位于全局样式之后，保持原视觉覆盖语义 |

系统设置、路由方法、响应模型和前端视觉定义均保持兼容；拆分不构成业务重做。

## 3. 耐久任务契约

以下任务必须先保存领域运行记录，再将 `run_id` 和受控参数写入 `sync_job`：基础因子、因子研究、线性模型、换手控制、评分稳定性、可执行组合、终端持仓、组合净值、券商执行仿真、研究推进、前瞻推进、前瞻稳定性、风险监控和可交易性。

- Worker 仅领取代码白名单中的任务类型，并使用 `FOR UPDATE SKIP LOCKED` 防止同一任务被并发领取；
- 每个任务在隔离子进程中执行，受硬超时约束；API 进程重启不删除已排队任务；
- 领域服务完成后，Worker 必须读取对应领域运行表的真实 `status`，再回写队列终态，禁止以“子进程正常退出”冒充业务成功；
- 参数由固定 dataclass/Pydantic 契约重建，不允许数据库参数指定任意 Python 模块、函数、SQL 或命令；
- 中断任务保持失败关闭并要求人工核对，不自动重放可能产生重复业务结果的长计算。

## 4. PostgreSQL 连接池

每个 API 或 Worker 进程按加密配置指纹维护连接池。指纹包含凭据摘要但不输出密码；数据库配置更新后立即关闭旧池，应用生命周期结束时关闭全部池。

默认参数：

| 环境变量 | 默认值 | 边界 |
| --- | ---: | ---: |
| `JIUZHANG_DB_POOL_MIN_SIZE` | 1 | 0–8 |
| `JIUZHANG_DB_POOL_MAX_SIZE` | 8 | 1–32 |

获取连接最长等待 8 秒，空闲连接 300 秒回收，连接最长生命周期 1800 秒。连接获取失败转换为 `DatabaseUnavailableError`；业务 SQL 错误保留原始 psycopg 类型，不得被误报为网络故障。

## 5. 可观测性

所有 HTTP 响应返回 `X-Request-ID`。客户端请求 ID 仅接受 8–128 位字母、数字、点、下划线或连字符，其他输入替换为随机 32 位标识，避免把任意文本写入日志或响应头。

`GET /api/v1/system/metrics` 返回：

- 当前 API 进程请求数、服务端错误数、平均与最大耗时；
- 连接池数量、大小、可用连接、等待请求和连接错误；
- PostgreSQL 耐久队列的排队数、运行数和近 24 小时失败数；
- 数据库指标读取是否可用。

指标不包含用户名、证券持仓、请求正文、查询串、Token、密码或完整连接串。当前指标为进程内基线；多实例生产部署仍需接入 Prometheus/OpenTelemetry 或等价集中系统，并建立 SLO 与外部告警路由。

## 6. 验收门禁

交付前至少执行：

```powershell
powershell -ExecutionPolicy Bypass -File tools/harness.ps1 check
powershell -ExecutionPolicy Bypass -File tools/harness.ps1 test
powershell -ExecutionPolicy Bypass -File tools/harness.ps1 test-integration
powershell -ExecutionPolicy Bypass -File tools/harness.ps1 test-risk-coverage
powershell -ExecutionPolicy Bypass -File tools/harness.ps1 test-browser
powershell -ExecutionPolicy Bypass -File tools/harness.ps1 build
```

运行验收还必须检查首页、`/health`、`/ready`、`/api/v1/system/metrics`、Worker 心跳与服务日志。数据库备份/PITR 未纳入本轮，不得在验收报告中标记为已完成。

## 7. 2026-08-14 增量基线

第二轮加固加入生产安全模式、API/Web 安全头、Python 与前端依赖审计、PostgreSQL 驾驶舱读模型、批量任务后的受控 `ANALYZE`、人工账户短时缓存、迁移校验缓存、启动前日志轮转、PostgreSQL 18 CI 与地域联动浏览器测试。完整实施、性能数字、Vinext 上游例外和剩余边界见 [90-SYSTEM-HARDENING-AND-PERFORMANCE-V2.md](90-SYSTEM-HARDENING-AND-PERFORMANCE-V2.md)。
