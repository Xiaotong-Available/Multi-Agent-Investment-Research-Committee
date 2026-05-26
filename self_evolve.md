一、目标定义

你要做的，不是一个“多专家投票器”，而是一个 会研究、会补证据、会更新信念、会从案例中学习流程本身 的系统。

系统目标

系统对每个标的/案例，不只输出结论，还要完成 4 件事：

形成初始判断
显化分歧与证据缺口
驱动研究支持层补证据
根据新证据更新专家信念，并把本次经验沉淀到记忆中
自进化的最低判据

一个版本只有满足以下条件，才算进入“自进化”：

专家的 belief state 是显式结构化的
新证据进入后，会触发 规则化 belief update
每次案例结束后，会有 meta-evaluation
meta-evaluation 的结果会写入 case memory
后续案例会根据 memory 调整：
研究顺序
角色权重
缺口优先级
是否启用委员会/单专家模式
二、总架构

建议采用 事件驱动 + 状态机 + 多角色协作 的架构。

角色层
1. Decision Layer

负责判断，不直接查资料。

LeadAnalyst：默认单专家主分析师
FrameworkExperts：可选的一组框架专家
QualityExpert
GrowthExpert
RiskExpert
CycleExpert
MarketBehaviorExpert
2. Research Support Layer

负责找资料、算指标、找缺口。

Researcher：整理公司画像与研究摘要
DataSecretary：读本地数据文件，算财务与估值指标
MarketSecretary：分析价格行为、事件窗口、预期 vs 兑现
FilingAnalyst：读公告、年报、问询函、电话会纪要
GapHunter：识别关键证据缺口与未验证前提
3. Control Layer

负责调度、收敛、评价、学习。

Moderator：提炼核心争议，组织轮次
BeliefUpdater：根据信息与规则更新专家信念
MetaEvaluator：评价本次研究过程与输出质量
CaseMemoryManager：写入/检索案例经验
PolicyRouter：决定本案采用单专家/双专家/完整委员会模式
三、核心数据结构

这是实现成败的关键。
不要让角色只输出长文本，必须有结构化状态。

1. Case Context
{
  "case_id": "sz_000973_2025-04-15",
  "ticker": "sz.000973",
  "date": "2025-04-15",
  "task_type": "equity_research",
  "market": "A_share",
  "mode": "committee",
  "status": "running"
}
2. Company Fact Sheet

这是共享事实底座。

{
  "company_profile": {
    "name": "佛塑科技",
    "business_summary": "",
    "segments": [],
    "key_products": [],
    "customers": [],
    "downstream_industries": []
  },
  "business_model": {
    "revenue_model": "",
    "capital_intensity": "",
    "working_capital_pattern": "",
    "pricing_power": "",
    "cost_structure": ""
  },
  "competition": {
    "major_competitors": [],
    "market_position": "",
    "advantages": [],
    "risks": []
  },
  "governance": {
    "controller": "",
    "ownership": "",
    "management": [],
    "capital_allocation_signals": [],
    "governance_risks": []
  },
  "strategy": {
    "current_strategy": "",
    "transformation": "",
    "growth_drivers": [],
    "execution_risks": []
  },
  "source_log": [
    {
      "claim": "",
      "source_type": "annual_report|filing|news|research|database",
      "source_ref": "",
      "confidence": "high|medium|low"
    }
  ]
}
3. Expert Belief State

这是最关键的数据结构。

{
  "expert_id": "risk_expert",
  "role": "RiskExpert",
  "stance": "WATCH",
  "confidence": 0.62,
  "thesis": "当前主要问题不在估值，而在并购后资产负债表与盈利质量尚未被验证。",
  "core_assumptions": [
    "并购后杠杆显著上升",
    "当前利润提升包含较多一次性因素",
    "市场已前置定价乐观预期"
  ],
  "strongest_counterargument": "如果并购后协同兑现且forward估值快速回落，当前高估值可能并非不可接受。",
  "key_evidence_used": [
    "PE 52.6x",
    "120日涨幅+61.5%",
    "同期PE扩张+195.7%",
    "最新内生增长-0.4%"
  ],
  "key_unknowns": [
    "并购后商誉占比",
    "pro forma forward PE",
    "扣非后核心利润趋势"
  ],
  "vote_change_conditions": [
    "forward PE < 35",
    "连续2季扣非利润同比>30%",
    "CFO/净利润连续2季>1"
  ],
  "evidence_quality_score": 0.68,
  "last_updated_at": "2026-04-16T13:45:32"
}
4. Research Task

所有研究支持层都围绕任务工作。

{
  "task_id": "task_001",
  "requested_by": "growth_expert",
  "task_type": "compute_forward_pe",
  "priority": "high",
  "question": "基于2026Q1预告中值年化估算forward PE，并与TTM PE比较。",
  "required_inputs": [
    "price_series",
    "market_cap",
    "earnings_guidance"
  ],
  "status": "pending",
  "assigned_to": "DataSecretary",
  "result_ref": null
}
5. Evidence Object

所有证据统一封装。

{
  "evidence_id": "ev_123",
  "source_agent": "DataSecretary",
  "evidence_type": "computed_metric",
  "title": "Forward PE estimate",
  "content": {
    "forward_pe": 31.4,
    "ttm_pe": 52.6,
    "assumption": "Q1预告中值年化",
    "warning": "存在季节性与一次性损益扰动"
  },
  "confidence": 0.74,
  "supports": ["growth_case", "valuation_reset"],
  "challenges": ["overvaluation_case"],
  "quality_flags": []
}
6. Gap Object
{
  "gap_id": "gap_01",
  "title": "并购后利润口径失真",
  "severity": "critical",
  "why_it_matters": "如果Q1利润主要来自负商誉/营业外收入，则静态PE和增长判断均会失真。",
  "related_experts": ["growth_expert", "risk_expert", "cycle_expert"],
  "recommended_tasks": [
    "decompose_q1_profit",
    "compute_pro_forma_earnings",
    "estimate_forward_pe"
  ],
  "status": "open"
}
7. Meta Evaluation Record
{
  "case_id": "sz_000973_2025-04-15",
  "process_score": 0.71,
  "outcome_score": null,
  "major_failures": [
    "多个研究任务未真正回答问题",
    "数据异常未触发强制校验",
    "虽然有研究支持层，但未触发belief update"
  ],
  "major_successes": [
    "价格行为分析成功识别估值扩张主导",
    "研究员建立了共享事实底座"
  ],
  "lessons": [
    "并购案例优先做口径还原",
    "高估值案例必须优先计算forward/pro forma valuation",
    "若关键任务未闭环，不应允许高置信结论"
  ],
  "policy_updates": [
    "未来并购案例自动提高DataSecretary优先级",
    "未完成关键任务时结论置信度上限设为0.6"
  ]
}
四、系统状态机

整个 case 应该运行在明确状态机上，而不是自由聊天。

Case State Machine
INIT
  -> FACT_BUILDING
  -> INITIAL_ANALYSIS
  -> DISPUTE_EXTRACTION
  -> TASK_PLANNING
  -> RESEARCH_EXECUTION
  -> BELIEF_UPDATE
  -> DECISION_SYNTHESIS
  -> META_EVALUATION
  -> MEMORY_WRITEBACK
  -> DONE
各状态说明
INIT

创建 case，上下文初始化，选择运行模式。

FACT_BUILDING

Researcher、FilingAnalyst 生成 company fact sheet。

INITIAL_ANALYSIS

LeadAnalyst / FrameworkExperts 生成初始 belief state。

DISPUTE_EXTRACTION

Moderator 从 belief states 提炼：

共识点
核心争议
关键未知
TASK_PLANNING

GapHunter + Moderator 把未知转为 research tasks。

RESEARCH_EXECUTION

Research Support Layer 执行任务并返回 evidence objects。

BELIEF_UPDATE

BeliefUpdater 根据信息和规则更新各专家状态。

DECISION_SYNTHESIS

Moderator 汇总最终状态，生成条件化结论。

META_EVALUATION

MetaEvaluator 评价本次过程质量和潜在失败。

MEMORY_WRITEBACK

CaseMemoryManager 写入 lessons、policy updates、pattern tags。

五、运行模式设计

不要永远跑完整委员会。
用 PolicyRouter 根据案例复杂度自动选择模式。

模式 1：Single Reflective Analyst

适用于：

信息稀薄
初筛
简单标的

流程：

LeadAnalyst
GapHunter
DataSecretary（按需）
Belief update 一轮
输出
模式 2：Dual Debate

适用于：

高争议
正反逻辑明显

角色：

BullFramework
BearFramework
Moderator
Research support
模式 3：Full Committee

适用于：

高价值标的
并购/重组/转型期
重大分歧案例

角色：

4~5 个 FrameworkExperts
全研究支持层
Moderator + MetaEvaluator
六、关键机制 1：belief update

这是“自进化专家团”的核心。

更新输入
当前 belief states
新的 evidence objects
open gaps
data quality flags
更新输出
新 belief states
更新日志
是否进入下一轮 research
是否允许高置信结论
示例规则
Rule A：关键前提被反证

如果 expert 的某条 core_assumption 被高可信证据反证：

confidence -= 0.2
stance 至少降一级或转中性
Rule B：关键缺口未补

如果 critical gap 仍 open：

不允许输出高置信 BUY/REJECT
confidence_cap = 0.6
Rule C：价格与叙事冲突

如果 MarketSecretary 发现：

价格大涨主要来自估值扩张
但核心盈利改善未兑现

则：

对成长与赔率相关 expert 自动注入挑战证据
强制触发 forward valuation task
Rule D：数据质量异常

如果 DataQualityGuard 标记异常：

相关指标从证据集中降权或剔除
所有引用该指标的 expert evidence_quality_score -= 0.15
七、关键机制 2：自进化 memory

memory 不是存聊天记录，而是存“以后怎么研究更好”。

1. Case Memory

按案例存储：

case tags：并购、周期、金融、高估值、重组
关键争议
最终 lessons
哪类证据最有用
哪类错误最常见
2. Pattern Memory

跨案例抽象出模式：

{
  "pattern_id": "merger_case_valuation_distortion",
  "trigger_conditions": [
    "重大并购",
    "利润预增显著",
    "可能存在负商誉/一次性损益"
  ],
  "recommended_actions": [
    "优先做pro forma earnings",
    "优先算forward PE",
    "不要直接用TTM PE下结论"
  ],
  "confidence": 0.83
}
3. Policy Memory

存系统级调度规则：

{
  "policy_id": "p_001",
  "if_case_tags": ["merger", "high_valuation"],
  "then": {
    "raise_priority_of": ["DataSecretary", "GapHunter"],
    "required_tasks": ["compute_forward_pe", "decompose_nonrecurring_profit"],
    "confidence_cap_if_unfinished": 0.55
  }
}
八、关键机制 3：MetaEvaluator

MetaEvaluator 不判断股票，只判断“这次研究做得怎么样”。

它要回答的问题
本次结论是否建立在高质量证据上？
哪些任务没有真正回答问题？
哪些模块最有价值？
哪些模块在制造噪声？
哪些专家是重复表达，没有增量？
如果要重跑，最应该改什么？
输出
process score
major failures
lessons
policy updates

这一步是系统真正开始“学会改自己”的入口。

九、数据质量守门员（强烈建议单独实现）

你现在的系统里很容易出现：

ROE 明显口径异常
leverage 变成 0
累计值和单季值混用
并表断点污染趋势

所以必须加一个 DataQualityGuard。

它的职责
检查单位和口径
识别累计值/单季值混用
检测异常跳变
标注并表/剥离断点
检查字段缺失和无效输出
输出示例
{
  "field": "leverage_series",
  "issue_type": "sudden_zero_anomaly",
  "severity": "critical",
  "action": "exclude_from_evidence_pool"
}

没有这一层，DataSecretary 越强，算错的东西越危险。

十、模块接口设计建议

建议统一成任务制接口。

1. Research Task API
class ResearchTask(BaseModel):
    task_id: str
    task_type: str
    requested_by: str
    question: str
    params: dict
    priority: str
    status: str
2. Evidence API
class Evidence(BaseModel):
    evidence_id: str
    source_agent: str
    evidence_type: str
    title: str
    content: dict
    confidence: float
    quality_flags: list[str]
3. Belief State API
class BeliefState(BaseModel):
    expert_id: str
    stance: str
    confidence: float
    thesis: str
    core_assumptions: list[str]
    strongest_counterargument: str
    key_unknowns: list[str]
    vote_change_conditions: list[str]
4. Memory API
class MemoryWriteback(BaseModel):
    case_id: str
    tags: list[str]
    lessons: list[str]
    policy_updates: list[dict]
    patterns_extracted: list[dict]
十一、工程实现建议
技术栈建议
Python
FastAPI：服务层
Pydantic：数据结构
LangGraph / 自己写状态机都可以
SQLite / Postgres：case records, memory
向量库可选：仅用于文档检索，不要把 memory 全丢向量库
Pandas / Polars：数据计算
NetworkX 可选：如果后面做群体关系图或市场网络