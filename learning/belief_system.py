"""
Belief System — 结构化信念状态 + 规则化信念更新

核心数据结构：
  BeliefState:  每位专家的显式结构化信念
  BeliefUpdater: 根据新证据 + 规则自动更新信念

更新规则（来自 self_evolve.md）：
  Rule A: 关键前提被反证 → confidence -= 0.2, stance 至少降一级
  Rule B: 关键缺口未补 → confidence_cap = 0.6, 不允许高置信 BUY/REJECT
  Rule C: 价格与叙事冲突 → 注入挑战证据, 强制触发 forward valuation
  Rule D: 数据质量异常 → 相关指标降权, evidence_quality_score -= 0.15
"""
import logging
import copy
import json
from dataclasses import dataclass, field, asdict
from typing import Dict, Any, List, Optional, Set
from datetime import datetime

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════
# 1. BeliefState — 结构化信念
# ══════════════════════════════════════════════════════════════

@dataclass
class BeliefState:
    """
    一位专家在某一时刻的完整信念状态。

    与原始 opinion dict 的区别：
      - 字段固定、类型明确
      - 附带 evidence_quality_score
      - 记录更新历史
      - 可序列化 / 可比较
    """
    expert_id: str
    role: str = ''
    stance: str = 'WATCH'              # BUY / SETUP / WATCH / REJECT
    confidence: float = 0.5
    confidence_cap: float = 1.0        # 系统强制的置信度上限
    thesis: str = ''
    conviction_type: str = ''          # structural / cyclical / temporary / insufficient

    core_assumptions: List[str] = field(default_factory=list)
    strongest_counterargument: str = ''
    key_evidence_used: List[str] = field(default_factory=list)
    key_unknowns: List[str] = field(default_factory=list)
    vote_change_conditions: List[str] = field(default_factory=list)  # flip_conditions
    primary_failure_path: str = ''

    evidence_quality_score: float = 0.7
    evidence_boundary: str = ''

    # 更新追踪
    update_log: List[Dict[str, Any]] = field(default_factory=list)
    last_updated_at: str = ''
    version: int = 0

    def effective_confidence(self) -> float:
        """实际生效的置信度 = min(自评, 系统上限)"""
        return min(self.confidence, self.confidence_cap)

    def downgrade_stance(self) -> str:
        """将 stance 降一级，返回新 stance"""
        order = ['BUY', 'SETUP', 'WATCH', 'REJECT']
        idx = order.index(self.stance) if self.stance in order else 2
        new_idx = min(idx + 1, len(order) - 1)
        return order[new_idx]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_opinion(cls, expert_id: str, opinion: Dict[str, Any]) -> 'BeliefState':
        """从现有的 opinion dict 构造 BeliefState"""
        return cls(
            expert_id=expert_id,
            role=opinion.get('agent', expert_id),
            stance=opinion.get('decision', 'WATCH'),
            confidence=float(opinion.get('confidence', 0.5)),
            thesis=opinion.get('thesis', ''),
            conviction_type=opinion.get('conviction_type', ''),
            core_assumptions=opinion.get('key_assumptions', []) or [],
            strongest_counterargument='',
            key_evidence_used=(opinion.get('evidence_cited', [])
                               or opinion.get('evidence_for', []) or [])
                              + (opinion.get('evidence_against', []) or []),
            key_unknowns=opinion.get('unknowns', []) or [],
            vote_change_conditions=opinion.get('flip_conditions', []) or [],
            primary_failure_path=opinion.get('primary_failure_path', ''),
            evidence_quality_score=0.7,
            evidence_boundary=opinion.get('evidence_boundary', ''),
            last_updated_at=datetime.now().isoformat(),
            version=0,
        )

    def to_opinion_patch(self) -> Dict[str, Any]:
        """生成可以 merge 回 opinion dict 的补丁"""
        return {
            'decision': self.stance,
            'confidence': self.effective_confidence(),
            'thesis': self.thesis,
            'flip_conditions': self.vote_change_conditions,
            'primary_failure_path': self.primary_failure_path,
            '_belief_version': self.version,
            '_evidence_quality_score': self.evidence_quality_score,
            '_confidence_cap': self.confidence_cap,
        }


# ══════════════════════════════════════════════════════════════
# 2. BeliefUpdater — 规则化信念更新引擎
# ══════════════════════════════════════════════════════════════

class BeliefUpdater:
    """
    根据新证据和系统规则，自动更新专家信念。

    不替代 LLM 的判断，而是在 LLM 判断之上施加结构化约束：
      - 前提被反证 → 强制降级
      - 关键缺口未补 → 置信度封顶
      - 价格与叙事冲突 → 注入挑战
      - 数据质量异常 → 降权

    用法：
        updater = BeliefUpdater(evidence_pack)
        belief_states = updater.convert_opinions(opinions)
        updated, update_report = updater.apply_all_rules(belief_states)
    """

    def __init__(self, evidence_pack: Dict[str, Any]):
        self.evidence_pack = evidence_pack
        self._quality_report = evidence_pack.get('data_quality_report', {})
        self._suspended_fields = evidence_pack.get('suspended_fields', set())
        self._secretary_results = evidence_pack.get('secretary_results', {})
        self._gap_report = evidence_pack.get('gap_report', [])
        self._gap_text = evidence_pack.get('gap_report_text', '')

    # ── 批量转换 ──────────────────────────────────────────────

    def convert_opinions(self, opinions: Dict[str, Dict]) -> Dict[str, BeliefState]:
        """将原始 opinion dicts 转换为结构化 BeliefState"""
        return {
            eid: BeliefState.from_opinion(eid, op)
            for eid, op in opinions.items()
        }

    # ── 主入口 ────────────────────────────────────────────────

    def apply_all_rules(
        self,
        beliefs: Dict[str, BeliefState],
        new_evidence: Optional[List[Dict]] = None,
    ) -> tuple:
        """
        依次应用所有规则，返回 (updated_beliefs, update_report)。

        update_report 是一个列表，记录每条规则的触发情况。
        """
        report: List[Dict[str, Any]] = []

        # Rule A: 关键前提被反证
        r = self._rule_a_premise_refuted(beliefs, new_evidence or [])
        report.extend(r)

        # Rule B: 关键缺口未补
        r = self._rule_b_critical_gaps_open(beliefs)
        report.extend(r)

        # Rule C: 价格与叙事冲突
        r = self._rule_c_price_narrative_conflict(beliefs)
        report.extend(r)

        # Rule D: 数据质量异常
        r = self._rule_d_data_quality_anomaly(beliefs)
        report.extend(r)

        # Rule E: 情景路径概率重分配
        r = self._rule_e_scenario_probability_shift(beliefs)
        report.extend(r)

        # Rule F: 分叉变量被触发
        r = self._rule_f_branch_variable_triggered(beliefs)
        report.extend(r)

        # 最终：enforce confidence cap
        for bs in beliefs.values():
            if bs.confidence > bs.confidence_cap:
                old_conf = bs.confidence
                bs.confidence = bs.confidence_cap
                bs.update_log.append({
                    'rule': 'confidence_cap_enforcement',
                    'detail': f'confidence {old_conf:.2f} → {bs.confidence_cap:.2f} (capped)',
                    'timestamp': datetime.now().isoformat(),
                })

        # 更新版本号
        for bs in beliefs.values():
            bs.version += 1
            bs.last_updated_at = datetime.now().isoformat()

        logger.info(
            f"[BeliefUpdater] Applied rules: {len(report)} triggers across {len(beliefs)} experts"
        )
        return beliefs, report

    # ── Rule A: 关键前提被反证 ────────────────────────────────

    def _rule_a_premise_refuted(
        self,
        beliefs: Dict[str, BeliefState],
        new_evidence: List[Dict],
    ) -> List[Dict]:
        """
        如果 expert 的某条 core_assumption 被高可信证据反证：
          - confidence -= 0.2
          - stance 至少降一级或转中性

        检测方式：
          1. 从 secretary_results 中查找与 assumption 矛盾的计算结果
          2. 从 new_evidence 中查找 challenges 包含该 assumption 的证据
        """
        triggers = []
        market_data = self._secretary_results.get('market', {})
        data_results = self._secretary_results.get('data', {})

        for eid, bs in beliefs.items():
            for assumption in bs.core_assumptions:
                assumption_lower = assumption.lower() if assumption else ''
                refuted = False
                refute_evidence = ''

                # 检查1: 高增长假设 vs 实际增速为负
                if any(kw in assumption_lower for kw in ['高增长', '增长', '高增', 'cagr', '增速']):
                    growth = data_results.get('growth', {})
                    growth_summary = growth.get('summary', '')
                    if any(neg in growth_summary for neg in ['负增长', '下降', '减速', '同比-', '同比 -']):
                        refuted = True
                        refute_evidence = f"DataSecretary 增长分析: {growth_summary[:120]}"

                # 检查2: 低估值假设 vs 实际估值处于高分位
                if any(kw in assumption_lower for kw in ['低估', '安全边际', '便宜', '低pe']):
                    val = data_results.get('valuation', {})
                    pe_pctl = val.get('pe_percentile')
                    if pe_pctl is not None and pe_pctl > 0.7:
                        refuted = True
                        refute_evidence = f"PE 历史分位 {pe_pctl:.0%}（偏高，不支持低估假设）"

                # 检查3: 现金流健康假设 vs CFO 为负
                if any(kw in assumption_lower for kw in ['现金流健康', 'cfo', '经营现金']):
                    prof = data_results.get('profitability', {})
                    cfo_np = prof.get('cfo_to_net_profit')
                    if cfo_np is not None and cfo_np < 0:
                        refuted = True
                        refute_evidence = f"CFO/净利润 = {cfo_np:.2f}（负值，现金流假设被反证）"

                # 检查4: 从 new_evidence 中查找
                for ev in new_evidence:
                    challenges = ev.get('challenges', [])
                    for ch in challenges:
                        if any(kw in str(ch).lower() for kw in assumption_lower.split()[:3]):
                            refuted = True
                            refute_evidence = f"新证据 [{ev.get('title','')}] 挑战: {ch}"
                            break

                if refuted:
                    old_stance = bs.stance
                    old_conf = bs.confidence
                    bs.confidence = max(0.1, bs.confidence - 0.2)
                    # stance 降一级（但不从 REJECT 再降）
                    if bs.stance in ('BUY', 'SETUP'):
                        bs.stance = bs.downgrade_stance()

                    trigger = {
                        'rule': 'A_premise_refuted',
                        'expert': eid,
                        'assumption': assumption,
                        'refute_evidence': refute_evidence,
                        'old_stance': old_stance,
                        'new_stance': bs.stance,
                        'old_confidence': old_conf,
                        'new_confidence': bs.confidence,
                    }
                    triggers.append(trigger)
                    bs.update_log.append({
                        'rule': 'A', 'detail': refute_evidence,
                        'stance_change': f'{old_stance}→{bs.stance}',
                        'conf_change': f'{old_conf:.2f}→{bs.confidence:.2f}',
                        'timestamp': datetime.now().isoformat(),
                    })
                    logger.info(
                        f"[Rule A] {eid}: assumption '{assumption[:40]}' refuted → "
                        f"{old_stance}→{bs.stance}, conf {old_conf:.2f}→{bs.confidence:.2f}"
                    )
                    break  # 一个专家只触发一次 Rule A

        return triggers

    # ── Rule B: 关键缺口未补 ─────────────────────────────────

    def _rule_b_critical_gaps_open(
        self, beliefs: Dict[str, BeliefState],
    ) -> List[Dict]:
        """
        如果 critical gap 仍然 open：
          - 不允许输出高置信 BUY / REJECT
          - confidence_cap = 0.6

        检测方式：
          1. 从 gap_report 中找 severity=critical 且 status=open 的 gap
          2. 检查 expert 的 key_unknowns 是否与 critical gap 匹配
        """
        triggers = []

        # 收集所有 critical open gaps
        critical_gaps = []
        gap_report = self._gap_report if isinstance(self._gap_report, list) else []
        for g in gap_report:
            if isinstance(g, dict) and (
                g.get('severity') in ('critical', 'high')
                or g.get('priority') in ('critical', 'high')
            ):
                critical_gaps.append(g)

        # 也从 gap_text 中提取关键词
        gap_keywords = set()
        if self._gap_text:
            for kw in ['未验证', '缺口', '缺失', '未确认', '无法获取', '暂缺', '矛盾', '待验证', '无法回答', '数据不足']:
                if kw in self._gap_text:
                    gap_keywords.add(kw)

        # 检查每位专家的 unknowns
        has_critical_gaps = len(critical_gaps) > 0 or len(gap_keywords) >= 2

        if not has_critical_gaps:
            # 回退检测：如果多数专家都有 unknowns，视为有未补缺口
            experts_with_unknowns = sum(
                1 for bs in beliefs.values()
                if len(bs.key_unknowns) >= 2
            )
            has_critical_gaps = experts_with_unknowns >= len(beliefs) * 0.6

        if has_critical_gaps:
            for eid, bs in beliefs.items():
                if bs.stance in ('BUY', 'REJECT') and bs.confidence > 0.6:
                    old_cap = bs.confidence_cap
                    bs.confidence_cap = min(bs.confidence_cap, 0.6)
                    trigger = {
                        'rule': 'B_critical_gap_open',
                        'expert': eid,
                        'stance': bs.stance,
                        'old_confidence_cap': old_cap,
                        'new_confidence_cap': bs.confidence_cap,
                        'reason': f'{len(critical_gaps)} critical gaps open; '
                                  f'{len(bs.key_unknowns)} expert unknowns',
                    }
                    triggers.append(trigger)
                    bs.update_log.append({
                        'rule': 'B', 'detail': trigger['reason'],
                        'confidence_cap': f'{old_cap:.2f}→{bs.confidence_cap:.2f}',
                        'timestamp': datetime.now().isoformat(),
                    })
                    logger.info(
                        f"[Rule B] {eid}: {bs.stance} with critical gaps open → "
                        f"confidence_cap = {bs.confidence_cap:.2f}"
                    )

        return triggers

    # ── Rule C: 价格与叙事冲突 ───────────────────────────────

    def _rule_c_price_narrative_conflict(
        self, beliefs: Dict[str, BeliefState],
    ) -> List[Dict]:
        """
        如果 MarketSecretary 发现：
          - 价格大涨主要来自估值扩张
          - 但核心盈利改善未兑现
        则：
          - 对成长/看多相关 expert 注入挑战证据
          - 强制触发 forward valuation task
          - confidence -= 0.1 for BUY/SETUP experts
        """
        triggers = []
        market_results = self._secretary_results.get('market', {})

        # 检测估值扩张驱动
        expectation_gap = market_results.get('expectation_gap', {})
        price_return = expectation_gap.get('price_return_120d')
        pe_change = expectation_gap.get('pe_change_pct')
        earnings_growth = expectation_gap.get('earnings_growth')

        # 条件：价格涨>30%，PE扩张>50%，盈利增速<10%
        if (price_return is not None and pe_change is not None and earnings_growth is not None):
            valuation_driven = (
                price_return > 0.3
                and pe_change > 0.5
                and earnings_growth < 0.1
            )
        else:
            # 回退：从 secretary_brief_text 检测
            brief = self.evidence_pack.get('secretary_brief_text', '')
            valuation_driven = (
                '估值扩张' in brief
                and ('透支' in brief or '未兑现' in brief or '盈利增速' in brief)
            )

        if valuation_driven:
            challenge_text = (
                f"MarketSecretary 检测到价格-叙事冲突: "
                f"近期涨幅主要由估值扩张驱动"
                f"{'(PE变化+' + f'{pe_change:.0%})' if pe_change else ''}, "
                f"盈利改善未兑现"
                f"{'(增速' + f'{earnings_growth:.1%})' if earnings_growth is not None else ''}"
            )

            for eid, bs in beliefs.items():
                if bs.stance in ('BUY', 'SETUP'):
                    old_conf = bs.confidence
                    bs.confidence = max(0.1, bs.confidence - 0.1)
                    bs.key_unknowns.append('forward PE / pro forma earnings（系统建议验证）')

                    trigger = {
                        'rule': 'C_price_narrative_conflict',
                        'expert': eid,
                        'challenge': challenge_text,
                        'old_confidence': old_conf,
                        'new_confidence': bs.confidence,
                        'injected_unknown': 'forward PE / pro forma earnings',
                    }
                    triggers.append(trigger)
                    bs.update_log.append({
                        'rule': 'C', 'detail': challenge_text,
                        'conf_change': f'{old_conf:.2f}→{bs.confidence:.2f}',
                        'timestamp': datetime.now().isoformat(),
                    })
                    logger.info(
                        f"[Rule C] {eid}: price-narrative conflict → "
                        f"conf {old_conf:.2f}→{bs.confidence:.2f}, "
                        f"injected forward PE task"
                    )

        return triggers

    # ── Rule D: 数据质量异常 ─────────────────────────────────

    def _rule_d_data_quality_anomaly(
        self, beliefs: Dict[str, BeliefState],
    ) -> List[Dict]:
        """
        如果 DataQualityGatekeeper 标记异常：
          - 相关指标从证据集中降权
          - 所有引用该指标的 expert evidence_quality_score -= 0.15
        """
        triggers = []
        if not self._suspended_fields:
            return triggers

        # 字段 → 关键词映射
        field_keywords = {
            'roeAvg': ['roe', 'roe avg', '净资产收益率', '权益回报'],
            'leverage': ['杠杆', '负债率', '资产负债', 'leverage', '负债'],
            'gpMargin': ['毛利率', '毛利', 'gp margin', '毛利润率'],
            'npMargin': ['净利率', '净利润率', 'np margin'],
            'peTTM': ['pe', '市盈率', 'pe ttm', '估值'],
            'pbMRQ': ['pb', '市净率', 'pb mrq'],
            'YOYNI': ['增速', '同比增长', 'yoy', '增长率'],
        }

        for eid, bs in beliefs.items():
            # 检查专家引用的证据是否涉及暂停字段
            evidence_text = ' '.join(str(e) for e in bs.key_evidence_used).lower()
            assumption_text = ' '.join(str(a) for a in bs.core_assumptions).lower()
            flip_text = ' '.join(str(f) for f in bs.vote_change_conditions).lower()
            failure_text = bs.primary_failure_path.lower()
            all_text = ' '.join([evidence_text, assumption_text, bs.thesis.lower(),
                                  flip_text, failure_text, bs.evidence_boundary.lower()])

            affected_fields = []
            for suspended_field in self._suspended_fields:
                keywords = field_keywords.get(suspended_field, [suspended_field.lower()])
                for kw in keywords:
                    if kw.lower() in all_text:
                        affected_fields.append(suspended_field)
                        break

            if affected_fields:
                old_eq = bs.evidence_quality_score
                penalty = min(0.15 * len(affected_fields), 0.3)  # 每个字段-0.15，最多-0.3
                bs.evidence_quality_score = max(0.2, bs.evidence_quality_score - penalty)

                trigger = {
                    'rule': 'D_data_quality_anomaly',
                    'expert': eid,
                    'affected_fields': affected_fields,
                    'old_eq_score': old_eq,
                    'new_eq_score': bs.evidence_quality_score,
                }
                triggers.append(trigger)
                bs.update_log.append({
                    'rule': 'D',
                    'detail': f'引用了异常字段 {affected_fields}, eq_score {old_eq:.2f}→{bs.evidence_quality_score:.2f}',
                    'timestamp': datetime.now().isoformat(),
                })
                logger.info(
                    f"[Rule D] {eid}: uses suspended fields {affected_fields} → "
                    f"eq_score {old_eq:.2f}→{bs.evidence_quality_score:.2f}"
                )

        return triggers

    # ── Rule E: 情景路径概率重分配 ──────────────────────────────

    def _rule_e_scenario_probability_shift(
        self, beliefs: Dict[str, BeliefState],
    ) -> List[Dict]:
        """
        若专家的 scenario_review 表明路径概率需要调整：
          - 检查专家最认同的路径是否与其 stance 一致
          - 若 bull_case 认同者给 REJECT → 标注矛盾，降低 confidence
          - 记录 scenario belief 供下游聚合
        """
        triggers = []
        inference_pack = self.evidence_pack.get('inference_pack', {})
        scenarios = inference_pack.get('scenarios', [])
        if not scenarios:
            return triggers

        scenario_map = {s.get('name', ''): s for s in scenarios}

        for eid, bs in beliefs.items():
            # 从原始 opinion 中获取 scenario_review（如果有的话）
            # 这里通过 evidence_pack 中转传递
            opinion_data = self.evidence_pack.get('_all_opinions', {}).get(eid, {})
            review = opinion_data.get('scenario_review', {})
            if not review:
                continue

            agreed = review.get('most_agreed_scenario', '')
            disagreed = review.get('most_disagreed_scenario', '')

            # 检测矛盾：认同 bull_case 但给 REJECT
            if agreed == 'bull_case' and bs.stance == 'REJECT':
                old_conf = bs.confidence
                bs.confidence = max(0.2, bs.confidence - 0.1)
                trigger = {
                    'rule': 'E_scenario_probability_shift',
                    'expert': eid,
                    'detail': f'认同bull_case但stance=REJECT，存在矛盾',
                    'agreed_scenario': agreed,
                    'stance': bs.stance,
                    'old_confidence': old_conf,
                    'new_confidence': bs.confidence,
                }
                triggers.append(trigger)
                bs.update_log.append({
                    'rule': 'E',
                    'detail': f'scenario-stance矛盾: agrees with {agreed} but stance={bs.stance}',
                    'timestamp': datetime.now().isoformat(),
                })
                logger.info(
                    f"[Rule E] {eid}: agrees with {agreed} but stance={bs.stance} "
                    f"→ confidence {old_conf:.2f}→{bs.confidence:.2f}"
                )

            # 检测矛盾：认同 bear_case 但给 BUY
            elif agreed == 'bear_case' and bs.stance == 'BUY':
                old_conf = bs.confidence
                bs.confidence = max(0.2, bs.confidence - 0.1)
                trigger = {
                    'rule': 'E_scenario_probability_shift',
                    'expert': eid,
                    'detail': f'认同bear_case但stance=BUY，存在矛盾',
                    'agreed_scenario': agreed,
                    'stance': bs.stance,
                    'old_confidence': old_conf,
                    'new_confidence': bs.confidence,
                }
                triggers.append(trigger)
                bs.update_log.append({
                    'rule': 'E',
                    'detail': f'scenario-stance矛盾: agrees with {agreed} but stance={bs.stance}',
                    'timestamp': datetime.now().isoformat(),
                })
                logger.info(
                    f"[Rule E] {eid}: agrees with {agreed} but stance={bs.stance} "
                    f"→ confidence {old_conf:.2f}→{bs.confidence:.2f}"
                )

        return triggers

    # ── Rule F: 分叉变量被触发 ─────────────────────────────────

    def _rule_f_branch_variable_triggered(
        self, beliefs: Dict[str, BeliefState],
    ) -> List[Dict]:
        """
        若推演层的关键分叉变量在秘书团数据中有新信号：
          - 自动标注哪条路径概率应上调/下调
          - 不直接改变 stance，但调整 confidence

        检测逻辑：
          - 从 inference_pack.monitoring_signals 中提取监测变量
          - 对比 secretary_results 中是否有方向性信号
          - 若有 → 标注并微调 confidence
        """
        triggers = []
        inference_pack = self.evidence_pack.get('inference_pack', {})
        monitoring = inference_pack.get('monitoring_signals', [])
        scenarios = inference_pack.get('scenarios', [])

        if not monitoring or not scenarios:
            return triggers

        # 从秘书团结果中检测信号
        secretary_text = str(self.evidence_pack.get('secretary_brief_text', ''))
        ashare_text = str(self.evidence_pack.get('ashare_signal_text', ''))
        combined_text = secretary_text + ashare_text

        # 检查每个监测信号
        detected_signals = []
        for signal in monitoring:
            signal_keywords = [w for w in signal.split() if len(w) >= 2]
            if signal_keywords:
                hits = sum(1 for kw in signal_keywords if kw in combined_text)
                if hits >= len(signal_keywords) * 0.5:
                    detected_signals.append(signal)

        if not detected_signals:
            return triggers

        # 检查检测到的信号是 bull 还是 bear 路径的触发信号
        bull_scenario = next((s for s in scenarios if s.get('name') == 'bull_case'), {})
        bear_scenario = next((s for s in scenarios if s.get('name') == 'bear_case'), {})

        bull_triggers = set(bull_scenario.get('trigger_signals', []))
        bear_triggers = set(bear_scenario.get('trigger_signals', []))

        bull_signal_count = 0
        bear_signal_count = 0
        for sig in detected_signals:
            for bt in bull_triggers:
                if sig in bt or bt in sig:
                    bull_signal_count += 1
                    break
            for brt in bear_triggers:
                if sig in brt or brt in sig:
                    bear_signal_count += 1
                    break

        # 对所有专家统一微调
        if bull_signal_count > bear_signal_count:
            direction = 'bull'
            for eid, bs in beliefs.items():
                if bs.stance in ('BUY', 'SETUP'):
                    # 顺方向 → 微幅增加 confidence
                    old_conf = bs.confidence
                    bs.confidence = min(1.0, bs.confidence + 0.05)
                    if old_conf != bs.confidence:
                        trigger = {
                            'rule': 'F_branch_variable_triggered',
                            'expert': eid,
                            'direction': 'bull',
                            'detected_signals': detected_signals[:3],
                            'old_confidence': old_conf,
                            'new_confidence': bs.confidence,
                        }
                        triggers.append(trigger)
                        bs.update_log.append({
                            'rule': 'F',
                            'detail': f'bull信号检测到 {detected_signals[:2]}, confidence +0.05',
                            'timestamp': datetime.now().isoformat(),
                        })

        elif bear_signal_count > bull_signal_count:
            direction = 'bear'
            for eid, bs in beliefs.items():
                if bs.stance in ('REJECT', 'WATCH'):
                    old_conf = bs.confidence
                    bs.confidence = min(1.0, bs.confidence + 0.05)
                    if old_conf != bs.confidence:
                        trigger = {
                            'rule': 'F_branch_variable_triggered',
                            'expert': eid,
                            'direction': 'bear',
                            'detected_signals': detected_signals[:3],
                            'old_confidence': old_conf,
                            'new_confidence': bs.confidence,
                        }
                        triggers.append(trigger)
                        bs.update_log.append({
                            'rule': 'F',
                            'detail': f'bear信号检测到 {detected_signals[:2]}, confidence +0.05',
                            'timestamp': datetime.now().isoformat(),
                        })

        if triggers:
            logger.info(
                f"[Rule F] Detected {len(detected_signals)} monitoring signals → "
                f"{len(triggers)} confidence adjustments"
            )

        return triggers

    # ── 工具方法 ──────────────────────────────────────────────

    def merge_back_to_opinions(
        self,
        beliefs: Dict[str, BeliefState],
        opinions: Dict[str, Dict],
    ) -> Dict[str, Dict]:
        """将 BeliefState 的更新 merge 回原始 opinion dict"""
        updated = {}
        for eid, op in opinions.items():
            new_op = copy.deepcopy(op)
            bs = beliefs.get(eid)
            if bs:
                patch = bs.to_opinion_patch()
                new_op.update(patch)
                # 保留完整 belief state 供下游使用
                new_op['_belief_state'] = bs.to_dict()
            updated[eid] = new_op
        return updated

    def format_update_report(self, report: List[Dict]) -> str:
        """格式化更新报告为可读文本"""
        if not report:
            return '信念更新：无规则触发，所有专家信念保持不变。'

        lines = ['## 信念更新报告 (BeliefUpdater)\n']
        rule_names = {
            'A_premise_refuted': 'Rule A: 关键前提被反证',
            'B_critical_gap_open': 'Rule B: 关键缺口未补',
            'C_price_narrative_conflict': 'Rule C: 价格与叙事冲突',
            'D_data_quality_anomaly': 'Rule D: 数据质量异常',
            'E_scenario_probability_shift': 'Rule E: 情景路径概率矛盾',
            'F_branch_variable_triggered': 'Rule F: 分叉变量信号触发',
        }

        grouped: Dict[str, List[Dict]] = {}
        for t in report:
            rule = t.get('rule', 'unknown')
            grouped.setdefault(rule, []).append(t)

        for rule, items in grouped.items():
            lines.append(f"### {rule_names.get(rule, rule)}")
            for item in items:
                expert = item.get('expert', '?')
                if rule == 'A_premise_refuted':
                    lines.append(
                        f"- **{expert}**: 假设「{item.get('assumption', '')[:50]}」被反证\n"
                        f"  证据: {item.get('refute_evidence', '')[:100]}\n"
                        f"  立场: {item.get('old_stance')} → {item.get('new_stance')}, "
                        f"置信度: {item.get('old_confidence', 0):.0%} → {item.get('new_confidence', 0):.0%}"
                    )
                elif rule == 'B_critical_gap_open':
                    lines.append(
                        f"- **{expert}**: {item.get('stance')} 但有关键缺口未补\n"
                        f"  置信度上限: {item.get('new_confidence_cap', 1):.0%}\n"
                        f"  原因: {item.get('reason', '')}"
                    )
                elif rule == 'C_price_narrative_conflict':
                    lines.append(
                        f"- **{expert}**: 价格-叙事冲突\n"
                        f"  {item.get('challenge', '')[:120]}\n"
                        f"  置信度: {item.get('old_confidence', 0):.0%} → {item.get('new_confidence', 0):.0%}"
                    )
                elif rule == 'D_data_quality_anomaly':
                    lines.append(
                        f"- **{expert}**: 引用了异常字段 {item.get('affected_fields', [])}\n"
                        f"  证据质量: {item.get('old_eq_score', 0):.0%} → {item.get('new_eq_score', 0):.0%}"
                    )
                elif rule == 'E_scenario_probability_shift':
                    lines.append(
                        f"- **{expert}**: {item.get('detail', '')}\n"
                        f"  置信度: {item.get('old_confidence', 0):.0%} → {item.get('new_confidence', 0):.0%}"
                    )
                elif rule == 'F_branch_variable_triggered':
                    lines.append(
                        f"- **{expert}**: {item.get('direction', '?')}方向信号触发\n"
                        f"  检测到: {', '.join(item.get('detected_signals', [])[:3])}\n"
                        f"  置信度: {item.get('old_confidence', 0):.0%} → {item.get('new_confidence', 0):.0%}"
                    )
            lines.append('')

        return '\n'.join(lines)
