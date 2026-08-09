# PostgreSQL性能与时序数据治理标准

> 文档版本：V1.1  
> 更新日期：2026-08-03  
> 状态：第一阶段已确认，禁止以引入新数据库替代现有性能证据

## 1. 架构结论

PostgreSQL继续作为九章智研的权威业务数据库，承载证券主数据、日线、因子、
标签、模型、组合、风险、门禁、审计与配置。当前不引入TimescaleDB、ClickHouse
或其他时序引擎。

引入新引擎必须以真实分钟数据PoC、查询P95、写入吞吐、存储增长和运维恢复
证据为前置条件，不能因为数据带有时间字段就直接迁移。

## 2. 2026-08-01调优前基线

- PostgreSQL：18.4，数据校验和开启；
- 数据库：约61.53 GiB；
- 主机：约63.49 GiB内存，检查时约42.8 GiB可用；
- 存储：健康NVMe，数据库所在C盘剩余约396.36 GiB；
- 个股240日查询：约0.56 ms，240行；
- 最新日线横截面：约2.29 ms，5,534行；
- 因子单日横截面冷读：约226.52 ms，5,186行；
- 累计缓存命中率：约89.4%；
- 累计临时文件：126,230个、约204.7 GiB；
- 死锁：0。

单次 `EXPLAIN ANALYZE` 不是并发P95或容量承诺；累计统计也不是固定时间窗口。

## 3. 第一阶段参数基线

在64 GiB开发研究主机上采用保守起点：

| 参数 | 目标值 | 目的 |
|---|---:|---|
| `shared_buffers` | 8GB | 提高PostgreSQL共享缓存，避免128MB默认值 |
| `effective_cache_size` | 32GB | 向优化器声明可用系统缓存规模 |
| `work_mem` | 16MB | 降低分析排序与哈希落盘；仍控制并发放大风险 |
| `maintenance_work_mem` | 1GB | 改善索引维护与VACUUM效率 |
| `random_page_cost` | 1.25 | 适配健康NVMe随机读取 |
| `effective_io_concurrency` | 200 | 适配NVMe并发预读 |
| `track_io_timing` | on | 保留I/O诊断证据 |
| `log_temp_files` | 64MB | 只记录显著临时文件，避免日志噪声 |

`max_connections` 暂时保持100，后续建立连接池与并发基准后再评估降低。

## 4. 查询观测

启用 `pg_stat_statements`，追踪所有SQL类型并保留最多10,000条标准化语句。
查询文本不得被发送给MiMo或外部服务，性能快照不得包含数据库密码、连接串或
真实用户输入。

统一只读快照命令：

```powershell
.\tools\harness.ps1 database-performance
```

每次执行同时更新 `var/performance/postgresql-latest.json` 并生成带 UTC 时间戳的历史
快照，以支持至少7天的同口径趋势复核。历史快照在保留策略定稿前不自动删除。

输出写入 `var/performance/postgresql-latest.json`，该目录属于本地运行产物，不得提交。

快照至少包含：数据库累计统计、关键参数、扩展、最大关系、零扫描大索引复核
候选、三个标准查询执行计划，以及不含SQL正文的 `pg_stat_statements` 指标。
零扫描索引只代表“需要复核”，不授权删除；查询正文不写入快照。

## 5. RAW层治理边界

`raw_data_record` 调优前约4,986万行、24.7 GiB，占数据库约40%。第一阶段不删除
RAW数据、不删除索引、不修改主键。下一阶段必须先确认：

1. 法规、供应商与研究复现要求对应的保留期限；
2. 按数据集与月份分区后的迁移、校验和回滚方案；
3. Parquet冷归档的内容指纹、批次血缘和恢复演练；
4. 至少7天 `pg_stat_statements` 与索引扫描证据。

## 6. 时序数据库复核门槛

满足任一条件才进入PoC，而不是直接切换生产存储：

- 分钟行情达到1亿行；
- 分钟证据总存储达到100 GiB；
- 调优后分钟横截面查询P95仍超过1秒；
- 批量写入持续影响前台研究接口；
- 需要成熟的自动压缩、保留策略或连续聚合。

PoC候选：TimescaleDB用于PostgreSQL生态内的时序分块与压缩；ClickHouse用于大规模
横截面聚合；Parquet与DuckDB/Polars用于低并发离线研究。PostgreSQL始终保留权威
主数据、治理和审计控制面。

当前仅通过迁移 `0043_intraday_timeseries_foundation.sql` 建立最多500只证券的原生分区分钟证据契约。采集、Tick和自动保留策略均未启用；只读接口 `/api/v1/market/intraday/readiness` 报告行数、空间、分区、最近运行和PoC建议。TimescaleDB PoC必须复制到新表或隔离库评测，禁止对现有原生分区表做原地转换。完整范围与验收边界见 [51-INTRADAY-TIMESERIES-EVOLUTION.md](./51-INTRADAY-TIMESERIES-EVOLUTION.md)。

## 7. 验收与回滚

- 调优前后使用相同HARNESS命令保存快照；
- PostgreSQL重启后必须通过数据库就绪、API、Web和核心数据接口验证；
- 参数异常时恢复调优前 `postgresql.auto.conf` 并重启服务；
- 不以一次热缓存结果宣称长期性能提升；至少累计7天后评审P95、临时文件和慢SQL。

## 8. 2026-08-01第一阶段实施结果

- 调优前自动配置已备份到受保护的 `var/config-backups`；
- PostgreSQL重启成功，11项参数均为 `pending_restart=false`；
- `pg_stat_statements 1.12` 已安装，配置文件错误为0；
- 九章API与Web恢复健康；
- 同口径单次基准中，个股240日由约6.23 ms降至2.82 ms，日线横截面由
  约14.83 ms降至4.06 ms，因子横截面由约4.56 ms降至4.29 ms；
- 以上只证明重启后的功能与基准未退化，不把单次结果表述为长期性能收益；
- 7天观测期内不删除索引、不迁移RAW、不引入时序数据库。
