"""
Scenario Engine — 多路径情景推演引擎

基于历史模式和经济机制，生成 bull/base/bear 三条未来路径。
每条路径包含：概率、核心假设、路径链条、触发信号、失效信号。

禁止只输出一个"最可能故事"。
"""
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


class ScenarioEngine:
    """
    多路径情景推演引擎。

    工作流：
      1. 从 mechanisms 中提取主导机制
      2. 从 similar_cases 中提取历史路径模式
      3. 组合生成 bull/base/bear 三条路径
      4. 为每条路径标注触发信号和失效信号
      5. 基于证据强度分配初始概率
    """

    def generate(
        self,
        mechanisms: List[Dict[str, Any]],
        similar_cases: List[Dict[str, Any]],
        case_tags: Dict[str, Any],
        evidence_pack: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        生成至少三条情景路径。

        Returns:
            List[Scenario-like dicts]
        """
        # 提取关键信息
        dominant_mech = mechanisms[0] if mechanisms else {}
        secondary_mechs = mechanisms[1:3] if len(mechanisms) > 1 else []
        best_case = similar_cases[0] if similar_cases else {}

        style_tags = set(case_tags.get('style_tags', []))
        leverage = case_tags.get('leverage_state', '')
        cycle = case_tags.get('cycle_state', '')
        transformation = case_tags.get('transformation', False)
        soe = case_tags.get('soe', False)

        # 收集所有机制的信号
        all_trigger = []
        all_break = []
        all_key_vars = []
        for m in mechanisms:
            all_trigger.extend(m.get('scope_conditions', []))
            all_break.extend(m.get('failure_conditions', []))
            all_key_vars.extend(m.get('key_variables', []))

        # 从历史案例中提取信号
        hist_turn = best_case.get('key_turning_signals', [])
        hist_fail = best_case.get('failure_signals', [])

        # ── 生成三条路径 ──────────────────────────────────────

        scenarios = []

        # Bull case
        bull = self._build_bull(
            dominant_mech, secondary_mechs, case_tags,
            hist_turn, all_key_vars, evidence_pack,
        )
        scenarios.append(bull)

        # Base case
        base = self._build_base(
            dominant_mech, secondary_mechs, case_tags,
            hist_turn, hist_fail, all_key_vars, evidence_pack,
        )
        scenarios.append(base)

        # Bear case
        bear = self._build_bear(
            dominant_mech, secondary_mechs, case_tags,
            hist_fail, all_break, all_key_vars, evidence_pack,
        )
        scenarios.append(bear)

        # 调整概率使总和=1
        self._normalize_probabilities(scenarios, case_tags, evidence_pack)

        logger.info(
            f"[ScenarioEngine] Generated {len(scenarios)} scenarios: "
            + ', '.join(f"{s['name']}({s['probability']:.0%})" for s in scenarios)
        )
        return scenarios

    # ── Bull Case ──────────────────────────────────────────────

    def _build_bull(
        self, dom_mech, sec_mechs, case_tags,
        hist_turn, all_key_vars, evidence_pack,
    ) -> Dict[str, Any]:
        style_tags = set(case_tags.get('style_tags', []))
        leverage = case_tags.get('leverage_state', '')
        cycle = case_tags.get('cycle_state', '')
        soe = case_tags.get('soe', False)
        transformation = case_tags.get('transformation', False)

        # 构建核心假设
        assumptions = []
        if dom_mech:
            driver = dom_mech.get('driver', '主导变量')
            assumptions.append(f"{driver}持续有利")
        if '红利' in style_tags:
            assumptions.append('红利风格持续强势')
        if soe:
            assumptions.append('中特估政策持续催化')
        if cycle == 'recovery':
            assumptions.append('盈利修复超预期')
        core_assumption = '；'.join(assumptions[:3]) if assumptions else '主导变量持续有利'

        # 路径链
        path = []
        if dom_mech:
            chain = dom_mech.get('transmission_chain', [])
            if chain:
                path.extend(chain[:3])
        path.append('估值修复')
        if '红利' in style_tags:
            path.append('红利策略资金持续流入')
        path.append('中期配置价值兑现')
        if transformation:
            path.append('转型初步成果获市场认可')

        # 触发信号
        triggers = list(hist_turn[:2])
        if dom_mech:
            scope = dom_mech.get('scope_conditions', [])
            triggers.extend(scope[:2])
        if not triggers:
            triggers = ['主导变量持续有利', '估值未到历史均值']

        # 失效信号
        breaks = []
        if dom_mech:
            fail = dom_mech.get('failure_conditions', [])
            breaks.extend(fail[:2])
        if leverage == 'high':
            breaks.append('利息保障倍数低于1.5x')
        if not breaks:
            breaks = ['核心假设被证伪']

        # 支撑机制
        supporting = [dom_mech.get('name', '')] if dom_mech else []
        for sm in sec_mechs[:1]:
            supporting.append(sm.get('name', ''))

        return {
            'name': 'bull_case',
            'probability': 0.25,
            'core_assumption': core_assumption,
            'path': _dedup(path),
            'trigger_signals': _dedup(triggers)[:4],
            'break_signals': _dedup(breaks)[:4],
            'supporting_mechanisms': [s for s in supporting if s],
            'supporting_cases': [],
        }

    # ── Base Case ──────────────────────────────────────────────

    def _build_base(
        self, dom_mech, sec_mechs, case_tags,
        hist_turn, hist_fail, all_key_vars, evidence_pack,
    ) -> Dict[str, Any]:
        style_tags = set(case_tags.get('style_tags', []))
        leverage = case_tags.get('leverage_state', '')
        cycle = case_tags.get('cycle_state', '')

        # 核心假设 — 温和版
        assumptions = []
        if dom_mech:
            driver = dom_mech.get('driver', '主导变量')
            assumptions.append(f"{driver}短期有利但持续性不确定")
        if leverage == 'high':
            assumptions.append('高杠杆约束长期空间')
        if '红利' in style_tags:
            assumptions.append('红利风格维持但不加速')
        core_assumption = '；'.join(assumptions[:3]) if assumptions else '基本面温和改善但受约束'

        # 路径链
        path = []
        if dom_mech:
            chain = dom_mech.get('transmission_chain', [])
            if chain:
                path.extend(chain[:2])
                path.append('改善幅度有限')
        if leverage == 'high':
            path.append('资产负债表修复缓慢')
        path.append('中期有配置价值但空间受限')
        path.append('长期价值仍需等待结构性改善')

        # 触发信号（base 既需要部分 bull 触发也需要部分 bear 未触发）
        triggers = hist_turn[:1] + ['基本面数据符合预期']
        breaks = hist_fail[:1] + ['基本面数据显著偏离预期']

        supporting = [dom_mech.get('name', '')] if dom_mech else []

        return {
            'name': 'base_case',
            'probability': 0.50,
            'core_assumption': core_assumption,
            'path': _dedup(path),
            'trigger_signals': _dedup(triggers)[:4],
            'break_signals': _dedup(breaks)[:4],
            'supporting_mechanisms': [s for s in supporting if s],
            'supporting_cases': [],
        }

    # ── Bear Case ──────────────────────────────────────────────

    def _build_bear(
        self, dom_mech, sec_mechs, case_tags,
        hist_fail, all_break, all_key_vars, evidence_pack,
    ) -> Dict[str, Any]:
        style_tags = set(case_tags.get('style_tags', []))
        leverage = case_tags.get('leverage_state', '')
        transformation = case_tags.get('transformation', False)

        # 核心假设
        assumptions = []
        if dom_mech:
            fail_conds = dom_mech.get('failure_conditions', [])
            if fail_conds:
                assumptions.append(fail_conds[0])
        if leverage == 'high':
            assumptions.append('杠杆风险暴露，再融资困难')
        if '红利' in style_tags:
            assumptions.append('红利风格退潮，资金流出')
        if transformation:
            assumptions.append('转型失败，资产减值')
        core_assumption = '；'.join(assumptions[:3]) if assumptions else '核心假设被证伪'

        # 路径链
        path = []
        if dom_mech:
            fail = dom_mech.get('failure_conditions', [])
            if fail:
                path.append(fail[0])
        path.append('盈利改善中断或逆转')
        if leverage == 'high':
            path.append('利息负担侵蚀利润')
            path.append('偿债压力上升')
        if '红利' in style_tags:
            path.append('股息率吸引力下降')
            path.append('配置资金流出')
        path.append('估值回落')

        # 触发信号
        triggers = list(hist_fail[:2])
        triggers.extend(all_break[:2])
        if not triggers:
            triggers = ['核心变量恶化', '市场风格切换']

        # 失效信号（bear case 的失效 = bull 信号）
        breaks = ['主导变量持续改善', '政策超预期支持']

        supporting = []
        for sm in sec_mechs:
            if any(kw in sm.get('name', '') for kw in ['风险', '杠杆', '失效', '退潮']):
                supporting.append(sm.get('name', ''))

        return {
            'name': 'bear_case',
            'probability': 0.25,
            'core_assumption': core_assumption,
            'path': _dedup(path),
            'trigger_signals': _dedup(triggers)[:4],
            'break_signals': _dedup(breaks)[:4],
            'supporting_mechanisms': [s for s in supporting if s],
            'supporting_cases': [],
        }

    # ── 概率校准 ──────────────────────────────────────────────

    def _normalize_probabilities(
        self,
        scenarios: List[Dict[str, Any]],
        case_tags: Dict[str, Any],
        evidence_pack: Dict[str, Any],
    ):
        """
        根据案例特征和数据质量微调概率，确保三者总和=1。

        调整逻辑：
          - 高杠杆 → bear +0.05, bull -0.05
          - 盈利修复期 → bull +0.05, bear -0.05
          - 红利风格 + 央企 → bull +0.05
          - 转型初期 → 提高不确定性 → base -0.05, bull & bear 各 +0.025
          - 数据质量问题 → 增加不确定性 → base ↑, bull/bear ↓
        """
        leverage = case_tags.get('leverage_state', '')
        cycle = case_tags.get('cycle_state', '')
        style_tags = set(case_tags.get('style_tags', []))
        soe = case_tags.get('soe', False)
        transformation = case_tags.get('transformation', False)

        # 初始概率
        p = {'bull_case': 0.25, 'base_case': 0.50, 'bear_case': 0.25}

        if leverage == 'high':
            p['bear_case'] += 0.05
            p['bull_case'] -= 0.05

        if cycle == 'recovery':
            p['bull_case'] += 0.05
            p['bear_case'] -= 0.05

        if '红利' in style_tags and soe:
            p['bull_case'] += 0.05
            p['base_case'] -= 0.05

        if transformation:
            p['base_case'] -= 0.05
            p['bull_case'] += 0.025
            p['bear_case'] += 0.025

        # ── 数据质量调整 ──────────────────────────────────────
        # 如果数据质量有问题，降低极端路径概率，推向 base_case
        dq_adjustment = self._data_quality_adjustment(evidence_pack)
        if dq_adjustment != 0:
            # dq_adjustment > 0 表示数据不确定性高，应推向 base
            p['bull_case'] -= dq_adjustment
            p['bear_case'] -= dq_adjustment
            p['base_case'] += dq_adjustment * 2
            logger.info(
                f"[ScenarioEngine] Data quality adjustment: "
                f"bull/bear each -{dq_adjustment:.3f}, base +{dq_adjustment*2:.3f}"
            )

        # 归一化
        total = sum(p.values())
        for name in p:
            p[name] = max(0.05, p[name] / total)

        # 再次归一化
        total = sum(p.values())
        for name in p:
            p[name] = p[name] / total

        # 应用到 scenarios
        for s in scenarios:
            if s['name'] in p:
                s['probability'] = round(p[s['name']], 2)

        # 记录概率来源说明
        for s in scenarios:
            s['probability_note'] = (
                f"启发式校准: 基于案例标签+数据质量调整, "
                f"非精确计算 [HEURISTIC_SCENARIO]"
            )

    def _data_quality_adjustment(self, evidence_pack: Dict[str, Any]) -> float:
        """
        从 evidence_pack 的数据质量报告中计算概率调整量。

        逻辑：
          - 每个 suspended 字段 → +0.01 不确定性
          - 每个 critical alert → +0.005 不确定性
          - 上限 0.08（最多将 bull/bear 各压缩8pp）
          - 若关键变量（leverage/profitability/growth）被 suspend → 额外 +0.02

        Returns:
            调整量（0~0.08），>0 表示应增加 base_case 概率
        """
        suspended = evidence_pack.get('suspended_fields', set())
        dq_report = evidence_pack.get('data_quality_report', {})
        alerts = dq_report.get('alerts', [])

        if not suspended and not alerts:
            return 0.0

        adjustment = 0.0

        # 每个 suspended 字段增加不确定性
        adjustment += len(suspended) * 0.01

        # 每个 critical alert 增加不确定性
        critical_count = sum(1 for a in alerts if a.get('severity') == 'critical')
        adjustment += critical_count * 0.005

        # 核心指标被 suspend 时额外惩罚
        core_fields = {'leverage', 'roeAvg', 'netProfit', 'MBRevenue', 'YOYNI'}
        core_suspended = suspended & core_fields if isinstance(suspended, set) else set()
        if core_suspended:
            adjustment += 0.02
            logger.info(
                f"[ScenarioEngine] Core fields suspended: {core_suspended} → extra +0.02 uncertainty"
            )

        return min(adjustment, 0.08)


def _dedup(lst: List[str]) -> List[str]:
    """去重但保持顺序"""
    seen = set()
    result = []
    for item in lst:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result
