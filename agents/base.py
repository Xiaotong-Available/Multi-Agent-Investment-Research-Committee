"""
投资大师 Agent 基类
定义统一接口和抽象方法
"""
from abc import ABC, abstractmethod
from typing import Dict, Any
import logging

logger = logging.getLogger(__name__)


class BaseInvestorAgent(ABC):
    """投资大师 Agent 抽象基类"""
    
    def __init__(self, name: str, style_id: str, system_prompt: str):
        """
        初始化 Agent
        
        Args:
            name: 大师名称（展示用）
            style_id: 风格唯一标识
            system_prompt: 系统提示词模板
        """
        self.name = name
        self.style_id = style_id
        self.system_prompt = system_prompt
    
    @abstractmethod
    def build_prompt(self, evidence_pack: Dict[str, Any]) -> str:
        """
        构建分析提示词
        
        Args:
            evidence_pack: 证据包（包含股票信息、信号、指标）
        
        Returns:
            完整的 prompt 字符串
        """
        pass
    
    @abstractmethod
    def analyze(self, evidence_pack: Dict[str, Any], llm_client: Any = None) -> Dict[str, Any]:
        """
        分析股票并输出决策
        
        Args:
            evidence_pack: 证据包
            llm_client: LLM 客户端（可选，用于真实调用）
        
        Returns:
            {
                "agent": style_id,
                "decision": "BUY/HOLD/REJECT",
                "confidence": 0-1,
                "thesis": "投资逻辑",
                "evidence_cited": ["关键指标"],
                "trap_diagnosis": {...},
                "trade_plan": {...},
                "rank_score": 0-100
            }
        """
        pass
    
    def __repr__(self):
        return f"<{self.__class__.__name__}(name={self.name}, style={self.style_id})>"


class ConcreteInvestorAgent(BaseInvestorAgent):
    """具体的投资大师 Agent 实现"""
    
    def build_prompt(self, evidence_pack: Dict[str, Any]) -> str:
        """构建完整 prompt"""
        stock = evidence_pack.get('code', 'Unknown')
        asof = evidence_pack.get('asof_date', 'Unknown')
        key_metrics = evidence_pack.get('key_metrics', {})
        signals = evidence_pack.get('signals', {})
        risk_score = evidence_pack.get('overall_risk_score', 0.0)
        
        # 格式化指标
        metrics_str = "\n".join([f"  - {k}: {v}" for k, v in key_metrics.items()])
        
        # 公司画像（共享事实底座）
        company_profile_text = evidence_pack.get('company_profile_text', '')

        # 获取公司商业信息（旧版，画像补充）
        company_info_text = evidence_pack.get('company_info_text', '')
        
        # 获取历史趋势特征
        trend_features_text = evidence_pack.get('trend_features_text', '')

        # P0: 行业对比数据
        industry_context_text = evidence_pack.get('industry_context_text', '暂无行业对比数据')

        # P1: 宏观经济指标
        macro_context_text = evidence_pack.get('macro_context_text', '暂无宏观数据')

        # 研究员共享研究简报（Phase 0.5 产出）
        research_brief_text = evidence_pack.get('research_brief_text', '')
        # 研究员补充调研（Phase 1.5 产出）
        research_supplement_text = evidence_pack.get('research_supplement_text', '')

        # 数据质量警报（Phase 0.7 产出）
        data_quality_text = evidence_pack.get('data_quality_text', '')
        suspended_fields = evidence_pack.get('suspended_fields', set())
        # 秘书团结构化数据分析（Phase 0.8 产出）
        secretary_brief_text = evidence_pack.get('secretary_brief_text', '')
        gap_report_text = evidence_pack.get('gap_report_text', '')

        # 个性化搜索结果（联网新闻、行业动态、竞品分析等）
        personalized_context = evidence_pack.get('personalized_context', '')
        personalized_section = (
            f"\n===== 联网搜索补充信息（新闻/行业动态/竞品） =====\n{personalized_context}"
            if personalized_context and personalized_context.strip() else ''
        )

        # 研究简报段落
        research_brief_section = ''
        if research_brief_text and research_brief_text.strip():
            research_brief_section = (
                f"\n===== 研究员调研简报（共享事实底座 — 多源检索+结构化整理） =====\n"
                f"以下由独立研究员从一手披露(L1)、财经媒体(L2)、通用搜索(L3)三层信息源采集并整理。\n"
                f"专家在分析中应优先引用研究简报中的事实，而非自行推测。\n\n"
                f"{research_brief_text}"
            )
        research_supplement_section = ''
        if research_supplement_text and research_supplement_text.strip():
            research_supplement_section = (
                f"\n===== 研究员补充调研（针对初始分析中的证据缺口） =====\n"
                f"{research_supplement_text}"
            )

        # 深度结构化数据（Phase 0.1 AKShare/Tushare/CNINFO PDF）
        deep_profile_text = evidence_pack.get('deep_profile_text', '')
        deep_profile_section = ''
        if deep_profile_text and deep_profile_text.strip():
            deep_profile_section = (
                f"\n===== 深度结构化数据（F10/年报结构化提取，高可信度） =====\n"
                f"以下数据来自东方财富F10、Tushare Pro等结构化数据源，非搜索引擎摘要。\n"
                f"收入结构、股东信息等为一手披露数据，可直接引用。\n\n"
                f"{deep_profile_text}"
            )

        # 年报结构化财务数据段落
        pdf_financial_text = evidence_pack.get('pdf_financial_text', '')
        pdf_financial_section = ''
        if pdf_financial_text and pdf_financial_text.strip():
            pdf_financial_section = (
                f"\n===== 年报结构化财务数据（PDF直接提取，高可信度） =====\n"
                f"以下数据从最新年报PDF中用正则直接提取，优先级高于秘书团推算值。\n"
                f"如与秘书团数据冲突，以此处为准。\n\n"
                f"{pdf_financial_text}"
            )

        # 数据质量警报段落（必须在秘书数据之前展示）
        quality_alert_section = ''
        if data_quality_text and data_quality_text.strip():
            suspended_warning = ''
            if suspended_fields:
                suspended_warning = (
                    f"\n🚫 以下指标因数据质量问题已被暂停使用: {', '.join(sorted(suspended_fields))}\n"
                    f"如果你的分析引用了这些指标，你必须在 evidence_against 中标注该不确定性。\n"
                )
            quality_alert_section = (
                f"\n===== ⚠️ 数据质量守门员警报（必读） =====\n"
                f"在引用任何数据指标之前，你必须先查看以下质量检查结果：\n"
                f"{suspended_warning}\n"
                f"{data_quality_text}"
            )

        # 秘书团数据分析段落
        secretary_section = ''
        if secretary_brief_text and secretary_brief_text.strip():
            secretary_section = (
                f"\n===== 数据秘书团分析（本地数据计算，可验证） =====\n"
                f"以下由 Data Secretary / Market Secretary 从本地价格+财务数据计算得出，非联网信息。\n"
                f"专家必须引用这些数据来支撑判断，不能只凭叙事。\n"
                f"如有数据质量警报，必须在分析中说明该指标是否可信。\n\n"
                f"{secretary_brief_text}"
            )
        gap_section = ''
        if gap_report_text and gap_report_text.strip():
            gap_section = (
                f"\n===== 证据缺口报告（Gap Hunter） =====\n"
                f"{gap_report_text}"
            )

        # A股信号层（Phase 0.85 产出）
        ashare_signal_text = evidence_pack.get('ashare_signal_text', '')
        ashare_signal_section = ''
        if ashare_signal_text and ashare_signal_text.strip():
            ashare_signal_section = (
                f"\n===== A股信号层（独立证据增量 — 股息率/风格/资金/催化/行业机制） =====\n"
                f"以下为A股市场结构特征的定量信号，ashare/industry专家应重点引用作为独立证据。\n\n"
                f"{ashare_signal_text}"
            )

        # 推演层分析（Phase 0.9 产出）
        inference_text = evidence_pack.get('inference_text', '')
        inference_section = ''
        if inference_text and inference_text.strip():
            # 从 inference_pack 提取具体问题和信号，注入为强制应答项
            inf_pack = evidence_pack.get('inference_pack', {})
            counter_qs = inf_pack.get('counter_questions', [])
            monitoring = inf_pack.get('monitoring_signals', [])
            scenarios = inf_pack.get('scenarios', [])

            # 构建情景名称+概率摘要
            scenario_brief = ''
            for sc in scenarios:
                name = sc.get('name', '?')
                prob = sc.get('probability', 0)
                scenario_brief += f"  - {name}: {prob:.0%}\n"

            # 构建具体反驳问题列表
            cq_text = ''
            if counter_qs:
                cq_items = []
                for i, q in enumerate(counter_qs[:3], 1):
                    q_str = str(q.get('question', q) if isinstance(q, dict) else q)[:100]
                    cq_items.append(f"  Q{i}. {q_str}")
                cq_text = (
                    f"\n📋 **推演层提出的反驳问题（你必须在 thesis 或 evidence_against 中回应）**：\n"
                    + '\n'.join(cq_items) + '\n'
                )

            # 构建监测信号
            ms_text = ''
            if monitoring:
                ms_items = []
                for sig in monitoring[:3]:
                    s = str(sig.get('signal', sig) if isinstance(sig, dict) else sig)[:80]
                    ms_items.append(f"  - {s}")
                ms_text = (
                    f"\n📡 **推演层监测信号（你的 change_conditions 应引用其中至少1条）**：\n"
                    + '\n'.join(ms_items) + '\n'
                )

            inference_section = (
                f"\n===== 推演层分析（历史模式 + 经济机制 + 多路径情景） =====\n"
                f"以下由推演层基于历史相似案例、经济传导机制和当前证据生成。\n\n"
                f"📊 **情景路径概率**：\n{scenario_brief}\n"
                f"⚠️ **强制审议要求** — 你的 scenario_review 字段是必填项，输出中必须包含以下内容（否则你的分析将被判为不完整并要求重做）：\n"
                f"  1. most_agreed_scenario: 你最认同 bull_case / base_case / bear_case 中的哪条？填写路径名称。\n"
                f"  2. agree_reason: 为什么认同？用一句话引用具体数据。\n"
                f"  3. most_disagreed_scenario: 你最不认同哪条路径？填写路径名称。\n"
                f"  4. disagree_reason: 为什么不认同？用一句话引用具体数据。\n"
                f"  5. key_branch_variable: 你认为最关键的分叉变量是什么？（如：煤价、利率、政策）\n"
                f"  6. probability_adjust_trigger: 什么新证据出现会让你调整路径概率？\n\n"
                f"你的 decision 应当与你认同的路径逻辑一致。如果你认同 bear_case 但给了 BUY，你必须解释这个矛盾。\n"
                f"{cq_text}"
                f"{ms_text}\n"
                f"⚠️ **change_conditions 强制要求**：你的 change_conditions 不得为空。至少列出2条：\n"
                f"  - 1条来自推演层监测信号或情景触发条件\n"
                f"  - 1条来自你自己的分析框架\n"
                f"  空的 change_conditions 将被视为不完整输出。\n\n"
                f"{inference_text}"
            )

        # 数据来源等级提醒
        source_tags_text = evidence_pack.get('source_tags_text', '')
        source_tag_section = ''
        if source_tags_text and source_tags_text.strip():
            source_tag_section = (
                f"\n===== 数据来源等级（Source Level Tags） =====\n"
                f"以下标注了本案例中各数值的来源等级。引用数据时请注意区分：\n"
                f"  - FACT_PDF / FACT_STRUCTURED = 高可信度，可直接引用\n"
                f"  - PROXY_CALCULATED = 中等可信度，引用时须标注'代理值'\n"
                f"  - HEURISTIC_SCENARIO / SEED_ANALOGY = 低可信度，仅供参考\n\n"
                f"{source_tags_text[:2000]}"
            )

        # 历史案例记忆（Self-Evolve 产出）
        memory_context_text = evidence_pack.get('memory_context_text', '')
        memory_section = ''
        if memory_context_text and memory_context_text.strip():
            memory_section = (
                f"\n===== 历史案例经验（来自类似标的的研究教训） =====\n"
                f"以下经验来自系统对类似案例的复盘，供你参考但不要盲从：\n"
                f"{memory_context_text}"
            )

        # 完整性重试提醒（Integrity Gate retry）
        integrity_retry_section = ''
        if evidence_pack.get('_integrity_retry'):
            failures = evidence_pack.get('_integrity_failures', [])
            fail_text = '\n'.join(f'  - {f}' for f in failures)
            integrity_retry_section = (
                f"\n===== ⚠️ 完整性校验未通过 — 请补全以下缺失字段 =====\n"
                f"你上一次的输出被 Integrity Gate 拦截，以下字段缺失：\n"
                f"{fail_text}\n"
                f"请在本次输出中务必填写这些字段，不要留空。\n"
            )

        # 组合 prompt
        prompt = f"""{self.system_prompt}
{integrity_retry_section}
===== 投研任务 =====
股票代码: {stock}
分析日期: {asof}

===== ⚠️ A股市场特性提醒（所有专家必读） =====
本标的在A股上市。A股有以下结构性特征，你的分析必须考虑：
1. **不能做空**：高估值可以持续很长时间，不会被空头纠偏。"估值高"不等于"应该跌"。
2. **涨跌停制度**：10%/20%涨跌停限制单日波动，但会放大趋势（连板效应/跌停踩踏）。
3. **资金驱动定价**：A股定价常由政策预期+资金偏好+事件催化共同决定，而非仅由基本面决定。
4. **央企/国企估值重估**：中特估推动央国企估值修复，低估值央企可能是"价值发现中"而非"没人要"。
5. **红利风格**：市场震荡期，高股息低波动股票成为避风港，红利策略核心是确定性现金回报。
6. **题材轮动**：A股资金在板块间快速轮动（2-8周），公募排名制度导致抱团行为。
7. **双层判断**：请区分"长期投资价值"和"中短期交易/配置价值"，二者结论可以不同。
   - 一只公司可以"投资上一般，但交易上能做"（如政策催化/红利配置/央企重估）。
   - 不要仅因为"不是完美好公司"就判REJECT，要考虑A股定价机制下的阶段性机会。

===== 公司画像（共享事实底座 — 所有专家共享同一份公司理解） =====
{company_profile_text if company_profile_text else '（画像不可用）'}
{research_brief_section}
{research_supplement_section}
{deep_profile_section}
{pdf_financial_section}
{quality_alert_section}
{secretary_section}
{gap_section}
{ashare_signal_section}
{inference_section}
{source_tag_section}
{memory_section}

===== 公司商业信息（补充） =====
{company_info_text}{personalized_section}

===== 关键指标（价格/估值/交易快照，仅当前时点） =====
{metrics_str}
⚠️ 财务质量指标（ROE/CFO/利润率/应收/存货/杠杆）请查看下方【历史趋势分析】中的季度序列，禁止仅依据单点值下结论。

===== 行业对比数据（P0）=====
{industry_context_text}

===== 宏观经济背景（P1）=====
{macro_context_text}

===== 历史趋势分析（3-5年） =====
{trend_features_text if trend_features_text else '暂无历史趋势数据'}

【证据使用硬规则 — 违反则输出无效】

规则1: **禁止单指标结构性定性**
  不可从单一时点的 ROE / CFO / 增速直接推断"坏生意""根本性恶化""价值陷阱"。
  结构性判断至少需要：(a) 连续4季以上趋势中枢下移 + (b) 商业逻辑支撑 + (c) 排除周期或一次性因素。
  若证据不足，请使用"当前承压""暂时恶化""待确认"等表述，并降低 confidence。

规则2: **结论必须标注置信来源**
  - 你的结论基于"短期财务波动"还是"长期商业模式缺陷"？→ 填 conviction_type
  - 驱动结论的核心因素是什么？
  - 哪个因素一旦反转，你会改票？→ 填 flip_conditions

规则3: **允许并鼓励弱结论**
  - 证据不足时，应降低 confidence 而非强行给出强判断
  - "不确定"本身就是有价值的输出，用 WATCH + conviction_type="insufficient" 表达
  - 不要为了体现投资哲学而拔高判断确定性

【三层推理要求】
你的分析必须经过三层，禁止跳层：
  第一层（观察）：我观察到什么？ → 用具体数字描述，不加判断
  第二层（解释）：这可能意味着什么？ → 列出多种可能解释，区分周期性/结构性/一次性
  第三层（条件结论）：在什么条件下我才下结论？ → 写明需要什么额外证据

===== 输出格式（必须严格遵守） =====
只输出 JSON，不要任何其他文字。

decision 四个状态：
  "BUY"    → 全条件满足，直接路由交易层
  "SETUP"  → 逻辑成立，等待具体触发条件（必须在 watch_conditions 里写触发器）
  "WATCH"  → 逻辑可能成立，当前证据不足，进入观察池
  "REJECT" → 逻辑不成立，不跟踪

重要：evidence_for / evidence_against / key_assumptions / veto_conditions / unknowns
是辩论层进行"冲突提纯"的原材料，必须用具体数字填写，禁止写空数组。

{{
  "agent": "{self.style_id}",
  "decision": "BUY/SETUP/WATCH/REJECT",
  "confidence": 0.0-1.0,
  "conviction_type": "structural/cyclical/temporary/insufficient",
  "thesis": "核心逻辑（3句以内，必须引用具体数字）",
  "evidence_boundary": "当前证据能支撑什么结论、不能支撑什么结论（一句话）",
  "core_assumptions": [
    "我的判断成立所依赖的核心前提1（必须具体、可证伪，如'火电盈利修复至少中期仍成立'）",
    "核心前提2（如'当前低估值已反映大部分下行风险'）",
    "核心前提3（如'财务风险虽高但短期不会触发流动性事件'）"
  ],
  "change_conditions": [
    "若前提X被推翻，我将从当前决策改为Y（必须写明具体迁移路径，如'若ICR<1.5则从SETUP降为REJECT'）",
    "若前提Z的证据被证无效，我将降为WATCH"
  ],
  "evidence_for": ["支持当前决策的关键证据（带数字）", "..."],
  "evidence_against": ["反对当前决策的证据或担忧（带数字）", "..."],
  "key_assumptions": ["决策成立所依赖的核心假设1", "假设2"],
  "veto_conditions": ["即使其他条件满足也绝不执行的否决条件", "..."],
  "unknowns": ["当前缺失的关键信息1", "缺失信息2"],
  "verification_needs": ["为验证当前判断，需要什么数据计算或事实核查（具体到指标+口径）"],
  "data_requests": [
    {{"task_type": "leverage/growth/valuation/profitability/price_position/custom", "question": "希望数据秘书验证的问题", "params": {{}}}}
  ],
  "flip_conditions": ["哪个因素反转会让我改票（必填，即使REJECT也要写，须量化条件如ROE>8%连续2季）"],
  "primary_failure_path": "最大失败风险（一句话，即使BUY也必须写）",
  "severity": "low/medium/high",
  "watch_conditions": ["SETUP/WATCH时：触发进阶的具体条件，如ROE连续2季>8%"],
  "exit_conditions": ["持仓/跟踪失效条件"],
  "scenario_review": {{
    "most_agreed_scenario": "bull_case/base_case/bear_case — 你最认同的路径名称",
    "agree_reason": "为什么认同（一句话）",
    "most_disagreed_scenario": "你最不认同的路径名称",
    "disagree_reason": "为什么不认同（一句话）",
    "key_branch_variable": "你认为最关键的分叉变量",
    "probability_adjust_trigger": "什么新证据会让你调整路径概率"
  }},
  "rank_score": 0-100
}}
"""
        return prompt
    
    def analyze(self, evidence_pack: Dict[str, Any], llm_client: Any = None) -> Dict[str, Any]:
        """执行分析（支持 LLM 或规则）"""
        prompt = self.build_prompt(evidence_pack)
        
        if llm_client is not None:
            # 检查是否需要切换模型
            recommended_model = evidence_pack.get('recommended_model')
            if recommended_model and hasattr(llm_client, 'model_name'):
                original_model = llm_client.model_name
                if recommended_model != original_model:
                    logger.info(f"Agent {self.style_id}: Switching model from {original_model} to {recommended_model}")
                    llm_client.model_name = recommended_model
                    model_switched = True
                else:
                    model_switched = False
            else:
                model_switched = False
            
            # 调用真实 LLM
            try:
                response = llm_client.call(prompt)
                result = llm_client.parse_json(response)
                
                # 归一化 thesis：各专家 prompt 用了不同的结论字段名，统一映射到 thesis
                if not result.get('thesis'):
                    for alt_key in [
                        'buffett_style_conclusion', 'munger_conclusion',
                        'marks_conclusion', 'graham_conclusion',
                        'lynch_conclusion', 'soros_conclusion',
                        'druckenmiller_conclusion', 'simons_conclusion',
                        'behavioral_conclusion', 'hetty_conclusion',
                        'owner_view',
                    ]:
                        val = result.get(alt_key)
                        if val:
                            result['thesis'] = val
                            break
                
                logger.info(f"Agent {self.style_id} analyzed via LLM (model={getattr(llm_client, 'model_name', 'dummy')})")
                
                # 恢复原始模型
                if model_switched:
                    llm_client.model_name = original_model
                
                return result
            except Exception as e:
                logger.error(f"LLM call failed for {self.style_id}: {e}")
                # 恢复原始模型
                if model_switched:
                    llm_client.model_name = original_model
                # 降级到规则
                return self._rule_based_analyze(evidence_pack)
        else:
            # 规则化分析（demo 模式）
            return self._rule_based_analyze(evidence_pack)
    
    def _rule_based_analyze(self, evidence_pack: Dict[str, Any]) -> Dict[str, Any]:
        """
        规则化分析（fallback）
        根据不同投资风格给出不同的决策倾向
        """
        key_metrics = evidence_pack.get('key_metrics', {})
        signals = evidence_pack.get('signals', {})
        risk_score = evidence_pack.get('overall_risk_score', 0.0)
        
        # 默认输出
        result = {
            "agent": self.style_id,
            "decision": "HOLD",
            "confidence": 0.5,
            "thesis": f"基于{self.name}投资哲学的分析",
            "evidence_cited": [],
            "trap_diagnosis": {
                "narrative_bubble": signals.get('narrative_bubble', {}).get('triggered', False),
                "financial_illusion": signals.get('financial_illusion', {}).get('triggered', False),
                "valuation_consensus": signals.get('valuation_consensus', {}).get('triggered', False),
                "cycle_peak": signals.get('cycle_peak', {}).get('triggered', False),
                "crowded_trade": signals.get('crowded_trade', {}).get('triggered', False),
                "bad_incentives": False,  # 默认添加，避免 Munger 字段缺失
            },
            "trade_plan": {
                "entry_conditions": ["等待确认"],
                "exit_conditions": ["达到目标或止损"],
                "position_sizing": "中",
                "stop_loss_pct": 0.15,
                "take_profit_pct": 0.30,
                "holding_horizon_days": 60,
            },
            "rank_score": 50,
        }
        
        # 根据风格调整决策
        if self.style_id == "buffett":
            # 巴菲特：重视护城河和安全边际
            if risk_score > 0.6:
                result["decision"] = "REJECT"
                result["confidence"] = 0.8
                result["thesis"] = "风险过高，不符合安全边际原则"
            else:
                result["decision"] = "BUY"
                result["confidence"] = 0.7
                result["rank_score"] = 70
        
        elif self.style_id == "munger":
            # 芒格：多学科思考，避免愚蠢
            if signals.get('financial_illusion', {}).get('triggered', False):
                result["decision"] = "REJECT"
                result["confidence"] = 0.85
                result["thesis"] = "财务质量存疑，违背常识"
            else:
                result["decision"] = "HOLD"
                result["confidence"] = 0.6
        
        elif self.style_id == "howard_marks":
            # 霍华德·马克斯：周期和风险意识
            if signals.get('cycle_peak', {}).get('triggered', False):
                result["decision"] = "REJECT"
                result["confidence"] = 0.8
                result["thesis"] = "处于周期顶部，风险溢价不足"
        
        elif self.style_id == "soros":
            # 索罗斯：反身性和拐点
            if signals.get('narrative_bubble', {}).get('triggered', False):
                result["decision"] = "REJECT"
                result["confidence"] = 0.75
                result["thesis"] = "叙事泡沫，反身性即将逆转"
        
        elif self.style_id == "behavior_finance":
            # 行为金融：捕捉错杀和拥挤
            if signals.get('crowded_trade', {}).get('triggered', False):
                result["decision"] = "REJECT"
                result["confidence"] = 0.8
                result["thesis"] = "交易拥挤，羊群效应明显"
        
        return result
