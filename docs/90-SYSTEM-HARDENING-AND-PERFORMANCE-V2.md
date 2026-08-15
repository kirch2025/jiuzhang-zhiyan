# 系统加固、性能与交付门禁 V2

> 日期：2026-08-14  
> 状态：已实施并完成本机运行验收  
> 范围：安全基线、依赖治理、驾驶舱读模型、批量维护、迁移检查、日志、CI、浏览器验收与渐进拆分  
> 2026-08-15补充：后续指令已要求并完成一次PostgreSQL全库逻辑备份；持续备份制度、归档、PITR、异机副本和恢复演练仍未纳入V2基线。

## 1. 结论

本轮不改变市场、因子、回测、账户或交易业务口径，不修改模型排序，不开放自动交易。实施重点是把已确认的高风险与高耗时问题收敛为可验证的工程契约：

- 生产模式启动时安全配置不完整即失败关闭；本地模式继续兼容现有受信环境；
- API 与 Web 统一下发 CSP、`nosniff`、点击劫持、来源与权限策略头，HSTS 只在生产 HTTPS 响应启用；
- 前端生产依赖漏洞为 0，Python 当前环境漏洞为 0；
- 数据治理概览、市场技术广度、回测就绪改为有时效的 PostgreSQL 可重建读模型；
- 人工账户聚合增加 30 秒进程内副本缓存，所有账户写操作完成后立即失效；
- 批量数据任务完成后只对受控表执行 `ANALYZE`，不接受任意表名；
- 迁移文件清单与进程内已验证状态缓存，文件变化时自动重新校验；
- 服务启动前对已关闭且超阈值日志执行有界轮转，默认 20 MiB、保留 5 份；
- CI 新增依赖审计、PostgreSQL 18 隔离集成测试和 Playwright 浏览器回归；
- 三个高成本接口从 `main.py` 迁入独立读模型路由，继续采用小步拆分，不做巨型文件一次性重写。

## 2. 生产安全模式

`JIUZHANG_DEPLOYMENT_MODE` 支持 `local`、`test`、`production`。生产模式必须同时满足：

1. 身份认证未禁用；
2. Cookie 使用安全属性；
3. HSTS 已启用；
4. 操作员 Token 已配置；
5. 回环地址写操作同样要求操作员 Token。

任一条件不满足时 API 在生命周期启动阶段失败关闭。`/ready` 新增 `security_policy` 检查，`/api/v1/system/access-policy` 返回当前模式、生产就绪状态和违规项，但不回传 Token 或密钥。

本地 HTTP 不发送 HSTS，避免开发客户端把 `http://localhost` 错误升级为 HTTPS。Vinext 0.0.50 的 CLI 参数已按新版改为 `--hostname 127.0.0.1`，受管 Web 服务在 IPv4 回环地址真实可达。

## 3. 读模型与性能

迁移 `0112_operational_read_model_snapshots.sql` 新增 `operational_read_model_snapshot`。该表只保存可重建 JSON 响应、数据截止日、来源指纹、刷新时间和耗时；业务源表继续是唯一权威数据。

| 读模型 | 最大时效 | 刷新时机 |
| --- | ---: | --- |
| 数据治理概览 | 15 分钟 | 明确预热、基础/日线/资料/分红/日流程成功后 |
| 市场技术广度 | 6 小时 | 明确预热、上述批量任务成功后 |
| 回测就绪 | 10 分钟 | 明确预热、上述批量任务成功后 |

本机真实预热耗时分别约 2.63 秒、17.46 秒和 8.25 秒；预热后直接读取分别约 1.70 毫秒、1.18 毫秒和 2.24 毫秒。缓存过期或不存在时接口仍从权威表重建，不使用模拟数据或跨期外推。

统一预热命令：

```powershell
powershell -ExecutionPolicy Bypass -File tools/harness.ps1 refresh-read-models
```

## 4. 依赖与上游例外

- `npm audit --omit=dev`：0 个漏洞；
- `pip-audit --skip-editable`：未发现已知漏洞；
- 完整 `npm audit`：仍报告 Vinext 0.0.50 固定依赖 `image-size` 2.0.2 的 2 个高危开发期拒绝服务公告。

该 Vinext 问题不进入 Web 生产依赖树，npm 当前只提供强制降级到 Vinext 0.0.45 的破坏性建议。禁止使用 `--force` 静默降级；继续跟踪 Vinext 上游修复，升级后重新执行构建与浏览器门禁。

## 5. CI 与运行验收

CI 必须覆盖：

- Python `ruff`、`mypy`、单元测试与 `pip-audit`；
- 前端 lint、类型检查、Node 契约测试、生产构建与生产依赖审计；
- PostgreSQL 18 临时服务、动态密钥与加密配置、迁移、最小权限角色和隔离集成测试；
- Chromium 登录页及公司地域省市联动回归。

本机验收结果：后端完整单元测试通过，PostgreSQL 集成测试 4 项通过，前端 35 项契约测试通过，Playwright 3 项通过，生产构建通过；API、Worker、Web、Web Watchdog 均处于健康状态，`/health`、`/ready` 与首页返回 200。

## 6. 仍需保留的边界

- 数据库备份、WAL 归档和 PITR 未实施，继续按本轮明确排除项处理；
- 集中式指标、SLO 与外部告警路由尚未接入，当前仍是单进程运行指标；
- 日志轮转发生在受管服务启动前，不替代生产日志采集器的持续切分与集中归档；
- `main.py` 与 `globals.css` 仍然偏大，后续只能按路由或页面域渐进拆分，每次拆分必须保持可见导航、视觉契约和完整门禁；
- 当前验收是本机运行基线，不等同于已完成生产部署或灾备验收。

## 7. 2026-08-14全链复核增量

- 修正`0117_terminal_security_successor_evidence`的空库外键问题：只有证券主数据已存在时才写入后续证券研究映射；已部署旧SQL只接受一个精确旧校验和，不放宽其他迁移校验。
- PostgreSQL隔离Schema全量迁移测试不再写死末尾版本，始终读取本地有序迁移清单；当前末尾为`0119_research_statistics_maintenance_privileges`。
- 基础同步完成后同时分析`daily_bar`和`daily_basic_metric`；`database-analyze-core`在执行前逐表验证`MAINTAIN`权限，避免PostgreSQL只发警告、命令却误报成功。
- 性能快照新增`last_analyze`、变更计数和`statistics_attention`。本机12张核心研究表已受控执行`ANALYZE`，关注项从10项降至0；`daily_bar`与`daily_basic_metric`规划行数恢复到约1218万和1209万。
- 该维护只更新优化器统计信息，不修改业务记录、不重建索引、不改变研究结论。
