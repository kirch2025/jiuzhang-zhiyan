import Link from "next/link";
import { AppShell, type WorkspaceLabel } from "./AppShell";
import { ResearchPageHeader } from "./ResearchPageHeader";

export type WorkspaceId =
  | "market"
  | "screener"
  | "factors"
  | "strategies"
  | "backtests"
  | "portfolio"
  | "ai";

type WorkspaceSpec = {
  active: WorkspaceLabel;
  code: string;
  title: string;
  subtitle: string;
  primaryLabel: string;
  resultTitle: string;
  emptyTitle: string;
  emptyDescription: string;
  columns: string[];
  stages: Array<[string, string]>;
  methods: Array<[string, string]>;
  requirements: string[];
  tools: Array<[string, string]>;
};

const workspaceSpecs: Record<WorkspaceId, WorkspaceSpec> = {
  market: {
    active: "行情中心",
    code: "MARKET & INDUSTRY",
    title: "行情中心",
    subtitle: "统一证券主数据、日线与分钟行情、行业分类、资金和市场宽度的可信查询入口",
    primaryLabel: "配置数据同步",
    resultTitle: "可信行情工作台",
    emptyTitle: "暂无通过质量校验的行情快照",
    emptyDescription: "完成数据源优先级配置、同步任务和质量检查后，系统才会展示价格、涨跌幅和资金数据。",
    columns: ["证券代码", "证券名称", "市场", "交易日期", "收盘价", "涨跌幅", "数据来源", "质量状态"],
    stages: [
      ["证券主数据", "等待同步"],
      ["交易日历", "等待同步"],
      ["行情落库", "未运行"],
      ["质量校验", "未运行"],
    ],
    methods: [
      ["市场范围", "沪深A股、ETF与主要指数"],
      ["行业口径", "申万行业分类，版本必须留痕"],
      ["复权口径", "前复权、后复权与不复权明确区分"],
      ["来源策略", "按数据类别执行可配置优先级与降级"],
    ],
    requirements: ["交易日期与交易日历一致", "来源、批次和抓取时间可追溯", "停牌、缺失和异常值单独标记", "跨源差异必须生成质量记录"],
    tools: [
      ["行情查询", "按代码、市场、日期和来源筛选"],
      ["行业监测", "行业成分与分类版本联动"],
      ["数据质量", "查看缺失、冲突、延迟和降级"],
    ],
  },
  screener: {
    active: "智能选股",
    code: "INTELLIGENT SCREENING",
    title: "智能选股",
    subtitle: "以可解释条件、可追溯因子版本和明确股票池构建候选清单",
    primaryLabel: "新建筛选方案",
    resultTitle: "候选证券结果",
    emptyTitle: "尚未生成可信候选清单",
    emptyDescription: "先选择有效股票池、数据截止日期和已完成计算的因子，再执行筛选；系统不会自动填充候选证券。",
    columns: ["证券代码", "证券名称", "入选原因", "因子版本", "数据截止", "可交易性", "风险标记", "审核状态"],
    stages: [
      ["股票池", "未选择"],
      ["筛选条件", "未配置"],
      ["数据截止", "未确认"],
      ["结果审核", "未运行"],
    ],
    methods: [
      ["基础过滤", "上市状态、ST、停牌与流动性约束"],
      ["因子筛选", "估值、质量、成长、动量、低波与流动性"],
      ["组合约束", "行业、风格、数量和集中度边界"],
      ["解释要求", "每只候选必须保留入选条件与数据版本"],
    ],
    requirements: ["禁止使用未来数据", "财务数据按实际披露时间生效", "筛选结果不等同于投资建议", "所有条件与阈值保存为版本"],
    tools: [
      ["规则构建器", "组合基础条件、因子和风险约束"],
      ["候选对比", "对比因子暴露、行业与流动性"],
      ["方案版本", "保存、复制、审批与复现筛选方案"],
    ],
  },
  factors: {
    active: "因子研究",
    code: "FACTOR RESEARCH",
    title: "因子研究",
    subtitle: "管理因子定义、计算口径、覆盖质量、有效性检验和版本发布",
    primaryLabel: "新建因子定义",
    resultTitle: "因子研究结果",
    emptyTitle: "尚无已完成计算的因子结果",
    emptyDescription: "因子公式、样本范围、中性化方法和数据版本全部确认后，才能展示覆盖率、IC和分组收益。",
    columns: ["因子名称", "分类", "版本", "计算口径", "覆盖区间", "有效性检验", "发布状态", "责任人"],
    stages: [
      ["定义检查", "未提交"],
      ["因子计算", "未运行"],
      ["质量诊断", "未运行"],
      ["研究发布", "未审核"],
    ],
    methods: [
      ["预处理", "去极值、缺失处理与标准化"],
      ["中性化", "行业、市值与其他指定风险暴露"],
      ["有效性", "RankIC、分组收益、换手和稳定性"],
      ["防泄漏", "点时数据、披露时间和样本外验证"],
    ],
    requirements: ["公式、字段和单位必须完整记录", "原始值与处理后值可追溯", "检验区间按时间滚动切分", "失效因子不得进入生产评分"],
    tools: [
      ["因子库", "定义、依赖、版本和发布状态"],
      ["诊断工作台", "覆盖、分布、相关性与稳定性"],
      ["研究对比", "对比不同口径和样本外表现"],
    ],
  },
  strategies: {
    active: "策略实验室",
    code: "STRATEGY LAB",
    title: "策略实验室",
    subtitle: "从研究假设、信号生成、组合构建到版本冻结的受控策略研发空间",
    primaryLabel: "创建策略草案",
    resultTitle: "策略版本与实验记录",
    emptyTitle: "尚未创建策略实验",
    emptyDescription: "策略必须先声明研究假设、数据依赖、交易规则和风险约束，之后才能提交回测。",
    columns: ["策略名称", "版本", "研究假设", "数据依赖", "调仓规则", "风险约束", "验证状态", "发布状态"],
    stages: [
      ["研究假设", "未创建"],
      ["信号设计", "未配置"],
      ["组合构建", "未配置"],
      ["版本冻结", "未提交"],
    ],
    methods: [
      ["基线模型", "线性多因子与明确的经济含义"],
      ["排序模型", "LightGBM横截面排序，严格时间切分"],
      ["市场状态", "趋势、波动与流动性状态控制"],
      ["组合优化", "行业、风格、换手与集中度约束"],
    ],
    requirements: ["策略代码与参数同时版本化", "训练、验证和测试区间隔离", "随机种子与依赖版本留痕", "未通过评审不得进入模拟交易"],
    tools: [
      ["策略画布", "连接股票池、因子、模型与组合规则"],
      ["实验记录", "保存参数、产物、日志和对比结论"],
      ["版本治理", "草稿、评审、冻结与归档"],
    ],
  },
  backtests: {
    active: "回测中心",
    code: "BACKTEST CONTROL",
    title: "回测中心",
    subtitle: "以中国市场交易规则、点时数据和成本模型执行可复现的策略验证",
    primaryLabel: "创建回测任务",
    resultTitle: "回测任务与产物",
    emptyTitle: "尚无已完成并通过校验的回测",
    emptyDescription: "选择已冻结策略版本、数据快照和交易规则版本后提交任务；结果完成一致性检查前不会展示绩效。",
    columns: ["任务编号", "策略版本", "数据快照", "样本区间", "交易规则", "成本模型", "校验状态", "产物"],
    stages: [
      ["输入冻结", "未选择"],
      ["任务执行", "未运行"],
      ["结果校验", "未运行"],
      ["产物归档", "未生成"],
    ],
    methods: [
      ["交易制度", "T+1、停牌、涨跌停和交易日历"],
      ["价格处理", "复权、除权除息与可成交价格"],
      ["成本模型", "佣金、印花税、过户费与滑点"],
      ["结果体系", "收益、回撤、换手、容量和风险暴露"],
    ],
    requirements: ["禁止幸存者偏差与未来函数", "历史成分与退市证券必须保留", "每笔成交可解释并可追溯", "样本外和成本后结果优先展示"],
    tools: [
      ["任务编排", "固定策略、数据、规则与成本版本"],
      ["绩效分析", "收益、风险、归因与基准对比"],
      ["成交审计", "逐笔解释未成交、限价与费用"],
    ],
  },
  portfolio: {
    active: "组合与风险",
    code: "PORTFOLIO & RISK",
    title: "组合与风险",
    subtitle: "统一组合持仓、风险暴露、约束检查、压力测试和调仓审批",
    primaryLabel: "新建模拟组合",
    resultTitle: "组合与风险视图",
    emptyTitle: "尚无可计算风险的组合快照",
    emptyDescription: "导入或创建组合并完成价格、持仓和风险模型校验后，系统才会计算净值、暴露和风险指标。",
    columns: ["组合名称", "快照时间", "持仓来源", "估值状态", "风险模型", "约束检查", "调仓状态", "审核状态"],
    stages: [
      ["持仓快照", "未接入"],
      ["组合估值", "未运行"],
      ["风险计算", "未运行"],
      ["约束审核", "未运行"],
    ],
    methods: [
      ["暴露分析", "行业、风格、个股与流动性"],
      ["风险指标", "波动、回撤、Beta与跟踪误差"],
      ["压力测试", "历史情景、因子冲击与流动性冲击"],
      ["调仓治理", "目标权重、交易约束与人工确认"],
    ],
    requirements: ["持仓、价格和汇率使用同一截止时点", "风险模型版本必须明确", "风险上限来自已审批配置", "模拟与真实账户严格隔离"],
    tools: [
      ["组合总览", "净值、持仓、现金与基准"],
      ["风险雷达", "暴露、限额、情景与预警"],
      ["调仓工作台", "差异、订单草稿与人工审批"],
    ],
  },
  ai: {
    active: "九章AI",
    code: "JIUZHANG AI · CONTROLLED MODEL",
    title: "九章AI",
    subtitle: "由当前AI模型驱动、受权限与量化工具约束的研究助手和报告协作空间",
    primaryLabel: "进入模型设置",
    resultTitle: "研究会话与引用",
    emptyTitle: "尚无可验证的AI研究会话",
    emptyDescription: "配置并验证AI模型、授权可信数据工具后才能开始研究；模型不得脱离工具生成行情、财务指标或绩效数字。",
    columns: ["会话标题", "模型版本", "数据截止", "工具调用", "引用完整性", "事实校验", "审核状态", "归档"],
    stages: [
      ["模型配置", "待校验"],
      ["工具授权", "未配置"],
      ["数据上下文", "未选择"],
      ["研究会话", "未开始"],
    ],
    methods: [
      ["模型定位", "当前AI模型负责理解、推理、编排和撰写"],
      ["数值边界", "行情、因子、回测和风险数值仅来自工具"],
      ["引用要求", "结论附数据截止时间、来源和版本"],
      ["人工审核", "关键报告与组合建议默认需要审核"],
    ],
    requirements: ["提示词不得包含未授权敏感信息", "工具调用遵循用户与数据权限", "不确定结论必须显式说明", "AI输出不得构成收益承诺"],
    tools: [
      ["研究问答", "基于授权数据进行检索与解释"],
      ["策略助手", "解释规则、参数和实验差异"],
      ["报告协作", "生成带引用的日周月季年报草稿"],
    ],
  },
};

function StatusStrip({ spec }: { spec: WorkspaceSpec }) {
  return (
    <section className="workspace-status-strip" aria-label="模块运行状态">
      {spec.stages.map(([label, status], index) => (
        <div className="workspace-status-cell" key={label}>
          <div>
            <span>0{index + 1}</span>
            <strong>{label}</strong>
          </div>
          <em>{status}</em>
        </div>
      ))}
    </section>
  );
}

function EmptyResult({ spec }: { spec: WorkspaceSpec }) {
  return (
    <div className="trusted-empty">
      <div className="empty-grid" aria-hidden="true">
        <i />
        <i />
        <i />
        <i />
      </div>
      <span className="empty-seal">VERIFIED DATA ONLY</span>
      <h3>{spec.emptyTitle}</h3>
      <p>{spec.emptyDescription}</p>
      <div className="empty-state-meta">
        <span>结果值：—</span>
        <span>数据截止：—</span>
        <span>来源版本：—</span>
      </div>
    </div>
  );
}

export function ResearchWorkspace({ workspace }: { workspace: WorkspaceId }) {
  const spec = workspaceSpecs[workspace];
  const actionHref = workspace === "ai" ? "/settings" : workspace === "market" ? "/settings" : "#module-workbench";

  return (
    <AppShell active={spec.active}>
      <main className="content module-workspace market-research-terminal">
        <ResearchPageHeader
          code={spec.code}
          title={spec.title}
          description={spec.subtitle}
          status="可信数据模式"
          detail="业务接口尚未接入；未通过校验不展示数值"
          action={
            <Link className="header-inline-refresh" href={actionHref}>
              {spec.primaryLabel}
            </Link>
          }
        />

        <div className="data-boundary-notice" role="status">
          <strong>数据真实性门禁</strong>
          <span>
            当前页面未接入业务数据接口，所有结果区域保持空状态。只有具备来源、截止时间、版本和质量状态的数据才能进入展示层。
          </span>
        </div>

        <StatusStrip spec={spec} />

        <section className="module-layout" id="module-workbench">
          <article className="terminal-panel module-result-panel">
            <div className="module-panel-header">
              <div>
                <span>RESEARCH OUTPUT</span>
                <h2>{spec.resultTitle}</h2>
              </div>
              <div className="panel-meta">数据截止 — · 版本 —</div>
            </div>

            <div className="module-filter-bar" aria-label="查询条件">
              <label>
                <span>查询范围</span>
                <select defaultValue="">
                  <option value="" disabled>
                    等待可用数据集
                  </option>
                </select>
              </label>
              <label>
                <span>数据截止</span>
                <input type="text" value="—" readOnly aria-label="数据截止时间" />
              </label>
              <label className="module-search-field">
                <span>检索</span>
                <input type="search" placeholder="输入名称、代码或版本" />
              </label>
              <button type="button" disabled>
                数据未就绪
              </button>
            </div>

            <div className="module-table-wrap">
              <table className="module-table">
                <thead>
                  <tr>
                    {spec.columns.map((column) => (
                      <th key={column}>{column}</th>
                    ))}
                  </tr>
                </thead>
              </table>
              <EmptyResult spec={spec} />
            </div>
          </article>

          <aside className="module-side-stack">
            <section className="terminal-panel discipline-panel">
              <div className="module-panel-header compact">
                <div>
                  <span>METHOD</span>
                  <h2>研究口径</h2>
                </div>
              </div>
              <div className="method-list">
                {spec.methods.map(([label, description]) => (
                  <div key={label}>
                    <strong>{label}</strong>
                    <p>{description}</p>
                  </div>
                ))}
              </div>
            </section>

            <section className="terminal-panel governance-panel">
              <div className="module-panel-header compact">
                <div>
                  <span>DATA GOVERNANCE</span>
                  <h2>进入结果层前必须满足</h2>
                </div>
              </div>
              <ul className="requirement-list">
                {spec.requirements.map((requirement) => (
                  <li key={requirement}>
                    <span aria-hidden="true">✓</span>
                    {requirement}
                  </li>
                ))}
              </ul>
            </section>
          </aside>

          <article className="terminal-panel capability-panel">
            <div className="module-panel-header">
              <div>
                <span>WORKBENCH</span>
                <h2>业务工作台</h2>
              </div>
              <div className="panel-meta">界面基线已建立 · 服务待接入</div>
            </div>
            <div className="capability-grid">
              {spec.tools.map(([title, description], index) => (
                <div className="capability-card" key={title}>
                  <span>0{index + 1}</span>
                  <div>
                    <strong>{title}</strong>
                    <p>{description}</p>
                  </div>
                  <em>待接入</em>
                </div>
              ))}
            </div>
          </article>

          <article className="terminal-panel lineage-panel">
            <div className="module-panel-header">
              <div>
                <span>LINEAGE</span>
                <h2>结果血缘</h2>
              </div>
              <div className="panel-meta">完整记录后方可归档</div>
            </div>
            <div className="lineage-flow">
              {["数据源", "落库批次", "质量报告", "计算版本", "研究结果"].map((item, index) => (
                <div key={item}>
                  <span>{item}</span>
                  <strong>—</strong>
                  {index < 4 && <i aria-hidden="true">→</i>}
                </div>
              ))}
            </div>
          </article>
        </section>
      </main>
    </AppShell>
  );
}
