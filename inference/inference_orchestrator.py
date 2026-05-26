"""
Inference Orchestrator — 推演层总调度器

编排完整推演流程：
  1. 提取当前案例结构标签
  2. 检索历史相似案例
  3. 拆解经济传导机制
  4. 生成 bull/base/bear 多路径情景
  5. 输出 inference_pack
  6. 案例结束后写回 pattern_memory + mechanism_library

插入位置：Phase 0.9（秘书团基础分析之后，专家独立分析之前）
"""
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


class InferenceOrchestrator:
    """
    推演层总调度器。

    用法：
        orch = InferenceOrchestrator(case_memory, pattern_memory, mechanism_library)
        inference_pack = orch.run(evidence_pack)
        # inference_pack 注入 evidence_pack 后供专家消费

        # 案例结束后：
        orch.writeback(case_id, inference_pack, final_opinions, meta_eval_result)
    """

    def __init__(
        self,
        case_memory=None,
        pattern_memory=None,
        mechanism_library=None,
    ):
        self.case_memory = case_memory
        self.pattern_memory = pattern_memory
        self.mechanism_library = mechanism_library

    def run(self, evidence_pack: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行完整推演流程，返回 inference_pack。

        Returns:
            {
                'dominant_variables': [...],
                'similar_cases': [...],
                'mechanisms': [...],
                'scenarios': [...],
                'key_counter_questions': [...],
                'monitoring_signals': [...],
                'case_tags': {...},
            }
        """
        from inference.historical_analogy_retriever import (
            HistoricalAnalogyRetriever, extract_case_tags,
        )
        from inference.mechanism_decomposer import MechanismDecomposer
        from inference.scenario_engine import ScenarioEngine

        # ── Step 1: 提取结构标签 ──────────────────────────────
        case_tags = extract_case_tags(evidence_pack)
        logger.info(
            f"[Inference] Case tags: industry={case_tags.get('industry','?')}, "
            f"style={case_tags.get('style_tags',[])}, "
            f"leverage={case_tags.get('leverage_state','?')}, "
            f"cycle={case_tags.get('cycle_state','?')}, "
            f"soe={case_tags.get('soe',False)}, "
            f"transform={case_tags.get('transformation',False)}"
        )

        # ── Step 2: 历史相似案例检索 ──────────────────────────
        retriever = HistoricalAnalogyRetriever(
            case_memory=self.case_memory,
            pattern_memory=self.pattern_memory,
        )
        # 从 evidence_pack 推导当前案例ID，用于排除自引用
        _code = evidence_pack.get('code', '')
        _asof = evidence_pack.get('asof_date', '')
        _current_case_id = f"{_code.replace('.', '_')}_{_asof}" if _code and _asof else ''
        similar_cases = retriever.retrieve(case_tags, top_k=3, current_case_id=_current_case_id)
        logger.info(
            f"[Inference] Retrieved {len(similar_cases)} similar cases: "
            + ', '.join(f"{c.get('case_id','')}({c.get('similarity_score',0):.0%})"
                        for c in similar_cases)
        )

        # ── Step 3: 机制拆解 ─────────────────────────────────
        decomposer = MechanismDecomposer(mechanism_library=self.mechanism_library)
        mechanisms = decomposer.decompose(evidence_pack, case_tags)

        # ── Step 4: 多路径情景推演 ────────────────────────────
        engine = ScenarioEngine()
        scenarios = engine.generate(mechanisms, similar_cases, case_tags, evidence_pack)

        # ── Step 5: 提取主导变量 ──────────────────────────────
        dominant_variables = self._extract_dominant_variables(mechanisms, case_tags)

        # ── Step 6: 生成关键反驳问题 ──────────────────────────
        counter_questions = self._generate_counter_questions(
            mechanisms, scenarios, case_tags,
        )

        # ── Step 7: 提取监测信号 ──────────────────────────────
        monitoring = self._extract_monitoring_signals(scenarios, mechanisms)

        inference_pack = {
            'dominant_variables': dominant_variables,
            'similar_cases': similar_cases,
            'mechanisms': mechanisms,
            'scenarios': scenarios,
            'key_counter_questions': counter_questions,
            'monitoring_signals': monitoring,
            'case_tags': case_tags,
        }

        # 缓存供 writeback 使用
        self._last_decomposer = decomposer
        self._last_inference_pack = inference_pack

        logger.info(
            f"[Inference] Pack complete: {len(dominant_variables)} vars, "
            f"{len(similar_cases)} cases, {len(mechanisms)} mechs, "
            f"{len(scenarios)} scenarios, {len(counter_questions)} questions"
        )
        return inference_pack

    def format_for_experts(self, inference_pack: Dict[str, Any]) -> str:
        """将 inference_pack 格式化为专家可消费的文本"""
        from inference.schemas import InferencePack, SimilarCase, Mechanism, Scenario

        # 构造 InferencePack dataclass
        pack = InferencePack(
            dominant_variables=inference_pack.get('dominant_variables', []),
            similar_cases=[
                SimilarCase(**{k: v for k, v in c.items()
                              if k in SimilarCase.__dataclass_fields__})
                for c in inference_pack.get('similar_cases', [])
            ],
            mechanisms=[
                Mechanism(**{k: v for k, v in m.items()
                            if k in Mechanism.__dataclass_fields__})
                for m in inference_pack.get('mechanisms', [])
            ],
            scenarios=[
                Scenario(**{k: v for k, v in s.items()
                           if k in Scenario.__dataclass_fields__})
                for s in inference_pack.get('scenarios', [])
            ],
            key_counter_questions=inference_pack.get('key_counter_questions', []),
            monitoring_signals=inference_pack.get('monitoring_signals', []),
        )
        return pack.format_for_experts()

    # ── 案例结束后的记忆写回 ──────────────────────────────────

    def writeback(
        self,
        case_id: str,
        inference_pack: Dict[str, Any],
        final_opinions: Dict[str, Dict],
        meta_eval_result: Optional[Dict] = None,
    ):
        """
        案例结束后写回 pattern_memory + mechanism_library。

        写回内容：
          1. 当前案例匹配到的 pattern → 追加 case_id
          2. 新发现的机制候选 → 写入 mechanism_library
          3. 案例结构标签 → 生成/更新 pattern
          4. 关联 mechanism ↔ case / pattern
        """
        case_tags = inference_pack.get('case_tags', {})
        mechanisms = inference_pack.get('mechanisms', [])
        scenarios = inference_pack.get('scenarios', [])

        # 1. 写回 pattern_memory
        if self.pattern_memory:
            self._writeback_patterns(case_id, case_tags, mechanisms, scenarios, final_opinions)

        # 2. 写回 mechanism_library（新机制候选）
        if self.mechanism_library and hasattr(self, '_last_decomposer'):
            new_mechs = self._last_decomposer.get_new_mechanism_candidates(mechanisms)
            for nm in new_mechs:
                entry = {
                    'mechanism_id': nm.get('name', '').replace(' ', '_')[:40],
                    'title': nm.get('name', ''),
                    'domain': self._last_decomposer._industry_to_domain(
                        case_tags.get('industry', '')
                    ),
                    'description': nm.get('name', ''),
                    'key_variables': nm.get('key_variables', []),
                    'transmission_chain': nm.get('transmission_chain', []),
                    'scope_conditions': nm.get('scope_conditions', []),
                    'failure_conditions': nm.get('failure_conditions', []),
                    'example_cases': [case_id],
                }
                self.mechanism_library.add_or_update(entry)

        # 3. 关联已有 mechanism ↔ case
        if self.mechanism_library:
            for m in mechanisms:
                mid = m.get('_mechanism_id', '')
                if mid:
                    self.mechanism_library.link_case(mid, case_id)

        logger.info(f"[Inference] Writeback complete for {case_id}")

    def _writeback_patterns(
        self,
        case_id: str,
        case_tags: Dict[str, Any],
        mechanisms: List[Dict],
        scenarios: List[Dict],
        final_opinions: Dict[str, Dict],
    ):
        """抽取并写回推演模式"""
        # 从 case_tags 构造 pattern_id
        style_tags = case_tags.get('style_tags', [])
        leverage = case_tags.get('leverage_state', '')
        soe = case_tags.get('soe', False)
        cycle = case_tags.get('cycle_state', '')

        # 构造 pattern_id
        id_parts = []
        if soe:
            id_parts.append('soe')
        for st in style_tags[:2]:
            id_parts.append(st)
        if leverage:
            id_parts.append(leverage)
        if cycle:
            id_parts.append(cycle)
        pattern_id = '_'.join(id_parts) if id_parts else 'general'

        # 收集信号
        common_signals = list(style_tags)
        if soe:
            common_signals.append('央企属性')
        if leverage == 'high':
            common_signals.append('高杠杆')
        if cycle:
            common_signals.append(f'周期:{cycle}')

        # 收集分叉变量
        branch_vars = case_tags.get('key_variables', [])[:5]

        # 收集机制ID
        mech_ids = [m.get('_mechanism_id', '') for m in mechanisms if m.get('_mechanism_id')]

        # 收集结局
        outcomes = []
        # 从 final_opinions 推断主路径
        decisions = [op.get('decision', 'WATCH') for op in final_opinions.values()]
        reject_count = sum(1 for d in decisions if d == 'REJECT')
        buy_count = sum(1 for d in decisions if d in ('BUY', 'SETUP'))
        if reject_count > buy_count:
            outcomes.append('多数专家偏空')
        elif buy_count > reject_count:
            outcomes.append('多数专家偏多')
        else:
            outcomes.append('专家意见分歧')

        # 构造 summary
        base_scenario = next((s for s in scenarios if s.get('name') == 'base_case'), {})
        summary = base_scenario.get('core_assumption', pattern_id)

        self.pattern_memory.write_pattern(
            pattern_id=pattern_id,
            case_id=case_id,
            pattern_summary=summary,
            common_signals=common_signals,
            key_branch_variables=branch_vars,
            dominant_mechanism_ids=mech_ids,
            historical_outcomes=outcomes,
        )

    # ── 辅助方法 ──────────────────────────────────────────────

    def _extract_dominant_variables(
        self,
        mechanisms: List[Dict],
        case_tags: Dict[str, Any],
    ) -> List[str]:
        """从机制中提取主导变量"""
        vars_score: Dict[str, float] = {}
        for m in mechanisms:
            conf = m.get('confidence', 0.5)
            driver = m.get('driver', '')
            if driver:
                vars_score[driver] = vars_score.get(driver, 0) + conf * 3
            for v in m.get('key_variables', []):
                vars_score[v] = vars_score.get(v, 0) + conf

        # 加入 case_tags 中的关键变量
        for v in case_tags.get('key_variables', []):
            vars_score[v] = vars_score.get(v, 0) + 0.5

        sorted_vars = sorted(vars_score.items(), key=lambda x: x[1], reverse=True)
        return [v for v, _ in sorted_vars[:6]]

    def _generate_counter_questions(
        self,
        mechanisms: List[Dict],
        scenarios: List[Dict],
        case_tags: Dict[str, Any],
    ) -> List[str]:
        """生成关键反驳问题"""
        questions = []

        # 基于机制的反驳
        for m in mechanisms[:2]:
            fail_conds = m.get('failure_conditions', [])
            if fail_conds:
                questions.append(
                    f"如果{fail_conds[0]}，{m.get('name','')}是否会失效？"
                )

        # 基于 bull/bear 路径的反驳
        bull = next((s for s in scenarios if s['name'] == 'bull_case'), None)
        bear = next((s for s in scenarios if s['name'] == 'bear_case'), None)

        if bull and bull.get('break_signals'):
            questions.append(
                f"bull case 的关键失效信号「{bull['break_signals'][0]}」是否已有迹象？"
            )
        if bear and bear.get('trigger_signals'):
            questions.append(
                f"bear case 的触发条件「{bear['trigger_signals'][0]}」的当前概率有多大？"
            )

        # 基于 case_tags 的结构性反驳
        if case_tags.get('leverage_state') == 'high':
            questions.append('盈利修复是否足以覆盖杠杆风险？')
        if '红利' in case_tags.get('style_tags', []):
            questions.append('红利风格结束后估值能否维持？')
        if case_tags.get('transformation'):
            questions.append('新能源/转型投资是否真正创造回报？')

        # 去重
        seen = set()
        unique = []
        for q in questions:
            if q not in seen:
                seen.add(q)
                unique.append(q)

        return unique[:5]

    def _extract_monitoring_signals(
        self,
        scenarios: List[Dict],
        mechanisms: List[Dict],
    ) -> List[str]:
        """提取后续监测信号"""
        signals = set()

        for s in scenarios:
            for sig in s.get('trigger_signals', []):
                signals.add(sig)
            for sig in s.get('break_signals', []):
                signals.add(sig)

        for m in mechanisms[:3]:
            for v in m.get('key_variables', [])[:2]:
                signals.add(v)

        return list(signals)[:8]
