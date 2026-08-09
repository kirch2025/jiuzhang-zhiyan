# 九章智研工程指令

## 项目边界

- `apps/web`：React + TypeScript + Vite/Vinext前端。
- `apps/api`：FastAPI业务接口与PostgreSQL引导配置。
- `docs`：业务、架构、数据、MiMo、量化与工程规范。
- `tools`：跨模块HARNESS入口。
- `var`：本地运行时配置和测试产物，不得提交。

## 标准验证

- 前端检查：`npm.cmd run lint`、`npm.cmd run typecheck`、`npm.cmd test`。
- 前端构建：`npm.cmd run build`。
- 后端检查：`ruff check`、`mypy`。
- 后端测试：`pytest`。
- 统一入口：`powershell -ExecutionPolicy Bypass -File tools/harness.ps1 <任务>`。

## 强制规则

- 不提交API Key、Token、数据库密码、完整连接串或真实用户数据。
- PostgreSQL密码只能以加密密文落盘，界面和API不得回传明文。
- 金额、价格、费用和成交规则不得使用未经约束的二进制浮点结算。
- 因子、标签、回测和财务数据必须遵守历史时点，禁止未来数据泄露。
- MiMo只能调用受控工具，不得直接访问数据库或执行交易。
- 修改业务范围、架构或验收标准时同步更新 `docs`。
- 不删除或弱化测试来规避HARNESS门禁。

