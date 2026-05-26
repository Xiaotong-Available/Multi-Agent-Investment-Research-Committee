"""
MetaEvaluator — 研究过程质量评价器

不判断股票，只判断"这次研究做得怎么样"。

它要回答的问题：
  1. 本次结论是否建立在高质量证据上？
  2. 哪些任务没有真正回答问题？
  3. 哪些模块最有价值？
  4. 哪些模块在制造噪声？
  5. 哪些专家是重复表达，没有增量？
  6. 如果要重跑，最应该改什么？

输出：
  process_score, major_failures, major_successes, lessons, policy_updates
"""
import logging
from typing import Dict, Any, List, Optional, Set
from datetime import datetime

logger = logging.getLogger(__name__)


class MetaEvaluator:
    """
    研究过程元评价器。

    用法：
        evaluator = MetaEvaluator(case_id, evidence_pack)
        result = evaluator.evaluate(
            initial_opinions=...,
            final_opinions=...,
            belief_update_report=...,
            debate_summary=...,
        )
    """

    def __init__(self, case_id: str, evidence_pack: Dict[str, Any]):
        self.case_id = case_id
        self.evidence_pack = evidence_pack

    def evaluate(
        self,
        initial_opinions: Dict[str, Dict],
        final_opinions: Dict[str, Dict],
        belief_update_report: Optional[List[Dict]] = None,
        debate_summary: Optional[Dict] = None,
        position_changes: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """
        执行全面元评价，返回结构化评价结果。
        """
        scores = {}
        failures = []
        successes = []
        lessons = []
        policy_updates = []

        # ── 维度1：证据质量 ──────────────────────────────────
        eq = self._eval_evidence_quality(initial_opinions, final_opinions)
        scores['evidence_quality'] = eq['score']
        failures.extend(eq['failures'])
        successes.extend(eq['successes'])

        # ── 维度2：研究任务闭环率 ────────────────────────────
        tc = self._eval_task_closure()
        scores['task_closure'] = tc['score']
        failures.extend(tc['failures'])
        successes.extend(tc['successes'])

        # ── 维度3：辩论有效性 ────────────────────────────────
        de = self._eval_debate_effectiveness(
            initial_opinions, final_opinions,
            debate_summary, position_changes,
        )
        scores['debate_effectiveness'] = de['score']
        failures.extend(de['failures'])
        successes.extend(de['successes'])

        # ── 维度4：信念更新纪律 ──────────────────────────────
        bu = self._eval_belief_update_discipline(
            belief_update_report or [], final_opinions,
        )
        scores['belief_discipline'] = bu['score']
        failures.extend(bu['failures'])

        # ── 维度5：专家增量性 ────────────────────────────────
        ei = self._eval_expert_incrementality(final_opinions)
        scores['expert_incrementality'] = ei['score']
        failures.extend(ei['failures'])
        successes.extend(ei['successes'])

        # ── 维度6：数据质量守门 ──────────────────────────────
        dq = self._eval_data_quality_handling()
        scores['data_quality_handling'] = dq['score']
        failures.extend(dq['failures'])
        successes.extend(dq['successes'])

        # ── 维度7-10：推演层质量（若有 inference_pack）──────
        inference_pack = self.evidence_pack.get('inference_pack', {})
        if inference_pack and inference_pack.get('scenarios'):
            hr = self._eval_historical_reasoning_quality(inference_pack, final_opinions)
            scores['historical_reasoning'] = hr['score']
            failures.extend(hr['failures'])
            successes.extend(hr['successes'])

            me = self._eval_mechanism_explanation_quality(inference_pack)
            scores['mechanism_explanation'] = me['score']
            failures.extend(me['failures'])
            successes.extend(me['successes'])

            sd = self._eval_scenario_diversity_quality(inference_pack)
            scores['scenario_diversity'] = sd['score']
            failures.extend(sd['failures'])
            successes.extend(sd['successes'])

            tc = self._eval_trigger_condition_quality(inference_pack)
            scores['trigger_condition'] = tc['score']
            failures.extend(tc['failures'])
            successes.extend(tc['successes'])

        # ── 综合得分 ─────────────────────────────────────────
        # 动态权重：若有推演层则10个维度，否则6个
        if inference_pack and inference_pack.get('scenarios'):
            weights = {
                'evidence_quality': 0.18,
                'task_closure': 0.14,
                'debate_effectiveness': 0.14,
                'belief_discipline': 0.10,
                'expert_incrementality': 0.08,
                'data_quality_handling': 0.08,
                'historical_reasoning': 0.07,
                'mechanism_explanation': 0.07,
                'scenario_diversity': 0.07,
                'trigger_condition': 0.07,
            }
        else:
            weights = {
                'evidence_quality': 0.25,
                'task_closure': 0.20,
                'debate_effectiveness': 0.20,
                'belief_discipline': 0.15,
                'expert_incrementality': 0.10,
                'data_quality_handling': 0.10,
            }
        process_score = sum(
            scores.get(dim, 0.5) * w for dim, w in weights.items()
        )

        # ── 生成 lessons 和 policy_updates ─────────────────
        lessons = self._derive_lessons(failures, successes)
        policy_updates = self._derive_policy_updates(failures, scores)

        # ── 核心未解决问题（面向研究结论而非模块状态）────
        key_open_questions = self._derive_key_open_questions(
            final_opinions, failures
        )

        result = {
            'case_id': self.case_id,
            'timestamp': datetime.now().isoformat(),
            'process_score': round(process_score, 3),
            'dimension_scores': {k: round(v, 3) for k, v in scores.items()},
            'major_failures': failures[:8],
            'major_successes': successes[:5],
            'lessons': lessons[:6],
            'policy_updates': policy_updates[:4],
            'key_open_questions': key_open_questions[:5],
        }

        logger.info(
            f"[MetaEval] {self.case_id}: process_score={process_score:.2f}, "
            f"{len(failures)} failures, {len(successes)} successes"
        )
        return result

    # ══════════════════════════════════════════════════════════
    # 评价维度实现
    # ══════════════════════════════════════════════════════════

    def _eval_evidence_quality(
        self, initial: Dict[str, Dict], final: Dict[str, Dict],
    ) -> Dict[str, Any]:
        """评价结论是否建立在高质量证据上"""
        failures = []
        successes = []
        scores_list = []

        for eid, op in final.items():
            # 检查 evidence_cited 是否有具体数字
            evidence = op.get('evidence_cited', []) or op.get('evidence_for', [])
            if not evidence or len(evidence) < 2:
                failures.append(f'{eid}: 引用证据不足（{len(evidence)}条）')
                scores_list.append(0.3)
                continue

            # 检查是否有量化证据（包含数字）
            has_numbers = sum(1 for e in evidence if any(c.isdigit() for c in str(e)))
            ratio = has_numbers / max(len(evidence), 1)
            scores_list.append(0.4 + 0.6 * ratio)

            if ratio >= 0.6:
                successes.append(f'{eid}: {ratio:.0%}证据含量化数据')
            elif ratio < 0.3:
                failures.append(f'{eid}: 仅{ratio:.0%}证据有量化支撑，多为叙事性判断')

        # 检查 thesis 是否引用了具体数字
        for eid, op in final.items():
            thesis = op.get('thesis', '')
            if thesis and not any(c.isdigit() for c in thesis):
                failures.append(f'{eid}: thesis 无具体数字引用')
                scores_list.append(max(0, scores_list[-1] - 0.1) if scores_list else 0.3)

        score = sum(scores_list) / max(len(scores_list), 1)
        return {'score': score, 'failures': failures, 'successes': successes}

    # 识别"假回答"的关键词 — 标了✅但实际没算出来
    _PARTIAL_ANSWER_SIGNALS = [
        '缺少', '无法', '不可', '未能', '没有找到', '数据不足',
        '无法从原始数据', '超出', '建议以年报', '建议将此问题转交',
        '无法精确回答', '字段缺失', '不具备', '无此字段',
    ]

    def _classify_task_status(self, result: Dict) -> str:
        """
        将秘书任务结果分为四级：
          answered              — 真正回答了问题，有实质性数据或结论
          partially_answered    — 有回复但承认数据不足或结果不完整
          failed_missing_data   — 因缺少源数据明确失败
          rerouted              — 问题被转交给研究员/其他渠道
        """
        if not result:
            return 'failed_missing_data'

        if result.get('error'):
            return 'failed_missing_data'

        answered_flag = result.get('answered', False)
        summaries = result.get('summary', [])
        summary_text = ' '.join(str(s) for s in summaries).lower() if summaries else ''
        unanswered_reason = str(result.get('unanswered_reason', '')).lower()

        # 明确标记为未回答
        if not answered_flag:
            if '转交' in unanswered_reason or 'reroute' in unanswered_reason:
                return 'rerouted'
            return 'failed_missing_data'

        # 标记为已回答，但检查是否是"假回答"
        partial_hits = sum(
            1 for signal in self._PARTIAL_ANSWER_SIGNALS
            if signal in summary_text
        )
        if partial_hits >= 2:
            return 'partially_answered'
        if partial_hits == 1 and len(summaries) <= 2:
            return 'partially_answered'

        # 检查 caveats 中是否有强信号
        caveats = result.get('caveats', [])
        caveat_text = ' '.join(str(c) for c in caveats).lower()
        if any(s in caveat_text for s in ['无法', '缺少', '数据不足']):
            return 'partially_answered'

        return 'answered'

    def _eval_task_closure(self) -> Dict[str, Any]:
        """
        评价研究任务是否真正回答了问题。

        使用四级分类：
          answered / partially_answered / failed_missing_data / rerouted
        关键改进：不再把"有回复"等同于"已解决"。
        """
        failures = []
        successes = []

        # ── 基础秘书任务 ─────────────────────────────────────────
        secretary_results = self.evidence_pack.get('secretary_results', {})
        data_results = secretary_results.get('data', {})
        market_results = secretary_results.get('market', {})

        status_counts = {'answered': 0, 'partially_answered': 0, 'failed_missing_data': 0, 'rerouted': 0}

        for task_name, result in data_results.items():
            st = self._classify_task_status(result if isinstance(result, dict) else {})
            status_counts[st] += 1
            if st == 'failed_missing_data':
                failures.append(f'DataSecretary 任务 {task_name}: 数据缺失未解决')
            elif st == 'partially_answered':
                failures.append(f'DataSecretary 任务 {task_name}: 部分回答（承认数据不足）')

        for task_name, result in market_results.items():
            st = self._classify_task_status(result if isinstance(result, dict) else {})
            status_counts[st] += 1
            if st == 'failed_missing_data':
                failures.append(f'MarketSecretary 任务 {task_name}: 数据缺失')

        # ── 专家数据请求 ─────────────────────────────────────────
        expert_tasks = secretary_results.get('expert_tasks', [])
        if not expert_tasks:
            expert_tasks = self.evidence_pack.get('expert_task_results', [])

        critical_answered = 0
        critical_partial = 0
        critical_failed = 0
        critical_total = 0

        for r in expert_tasks:
            if not isinstance(r, dict):
                continue
            st = self._classify_task_status(r)
            status_counts[st] += 1
            critical_total += 1

            if st == 'answered':
                critical_answered += 1
            elif st == 'partially_answered':
                critical_partial += 1
                expert = r.get('requested_by', '?')
                q = str(r.get('original_question', ''))[:60]
                failures.append(f'专家任务({expert}): 部分回答 — {q}')
            elif st == 'failed_missing_data':
                critical_failed += 1
                expert = r.get('requested_by', '?')
                q = str(r.get('original_question', ''))[:60]
                failures.append(f'专家任务({expert}): 失败 — {q}')

        # ── 研究简报覆盖率 ───────────────────────────────────────
        brief = self.evidence_pack.get('research_brief', {})
        if isinstance(brief, dict):
            sections = brief.get('sections', {})
            empty_sections = [
                k for k, v in sections.items()
                if isinstance(v, dict) and not v.get('content')
            ]
            if empty_sections:
                failures.append(f'研究简报缺失章节: {", ".join(empty_sections[:3])}')

        # ── 评分 ─────────────────────────────────────────────────
        total = sum(status_counts.values())
        if total > 0:
            # answered=1.0, partial=0.4, failed=0, rerouted=0.2
            weighted = (
                status_counts['answered'] * 1.0 +
                status_counts['partially_answered'] * 0.4 +
                status_counts['rerouted'] * 0.2
            )
            score = weighted / total
            successes.append(
                f'任务解决率: {status_counts["answered"]}/{total} 完全解决, '
                f'{status_counts["partially_answered"]} 部分解决, '
                f'{status_counts["failed_missing_data"]} 失败, '
                f'{status_counts["rerouted"]} 转交'
            )
        else:
            score = 0.5

        if critical_total > 0:
            real_rate = critical_answered / critical_total
            successes.append(
                f'关键问题解决率: {critical_answered}/{critical_total} ({real_rate:.0%})'
            )
            if real_rate < 0.5:
                failures.append(
                    f'关键问题解决率仅 {real_rate:.0%} ({critical_answered}/{critical_total})，'
                    f'系统高估了自身能力'
                )

        score = max(0.1, min(1.0, score))
        return {'score': score, 'failures': failures, 'successes': successes}

    def _eval_debate_effectiveness(
        self,
        initial: Dict[str, Dict],
        final: Dict[str, Dict],
        debate_summary: Optional[Dict],
        position_changes: Optional[List[Dict]],
    ) -> Dict[str, Any]:
        """评价辩论是否产生了有价值的认知更新"""
        failures = []
        successes = []
        score = 0.5

        n_experts = len(final)
        changes = position_changes or []

        # 维度1：是否有人改票
        if changes:
            successes.append(f'{len(changes)} 位专家在辩论中改变立场')
            score += 0.15
        else:
            # 全员没改票不一定是失败 —— 如果过了认知更新轮
            if debate_summary and debate_summary.get('cognitive_update_round'):
                successes.append('虽无改票，但完成认知更新轮')
                score += 0.05
            else:
                failures.append('辩论未导致任何立场变化，可能是空转')
                score -= 0.1

        # 维度2：初始 vs 最终的 confidence 变化
        conf_changes = []
        for eid in final:
            init_conf = initial.get(eid, {}).get('confidence', 0.5)
            final_conf = final[eid].get('confidence', 0.5)
            conf_changes.append(abs(final_conf - init_conf))
        avg_conf_change = sum(conf_changes) / max(len(conf_changes), 1)
        if avg_conf_change > 0.05:
            successes.append(f'平均置信度变化 {avg_conf_change:.0%}')
            score += 0.1
        elif avg_conf_change < 0.01:
            failures.append('辩论后置信度几乎无变化，辩论可能无实质影响')

        # 维度3：最终是否全票一致（可能是群体极化）
        final_stances = set(op.get('decision', 'WATCH') for op in final.values())
        if len(final_stances) == 1 and n_experts >= 3:
            the_stance = final_stances.pop()
            # 全票一致 + 高置信 = 可能是群体极化
            avg_conf = sum(op.get('confidence', 0.5) for op in final.values()) / n_experts
            if avg_conf > 0.75:
                failures.append(
                    f'最终全票{the_stance}且平均置信度{avg_conf:.0%}，'
                    f'可能存在群体极化风险'
                )
                score -= 0.1

        # 维度4：thesis 是否在辩论中进化
        thesis_changed = sum(
            1 for eid in final
            if initial.get(eid, {}).get('thesis', '') != final[eid].get('thesis', '')
        )
        if thesis_changed > 0:
            successes.append(f'{thesis_changed} 位专家的 thesis 在辩论中更新')
            score += 0.05

        score = max(0.1, min(1.0, score))
        return {'score': score, 'failures': failures, 'successes': successes}

    def _eval_belief_update_discipline(
        self,
        update_report: List[Dict],
        final_opinions: Dict[str, Dict],
    ) -> Dict[str, Any]:
        """评价信念更新规则是否被正确执行"""
        failures = []
        score = 0.6  # 基准分

        if not update_report:
            failures.append('未执行 BeliefUpdater 规则化更新')
            return {'score': 0.3, 'failures': failures}

        # 检查触发了几条规则
        rules_triggered = set(t.get('rule', '') for t in update_report)
        score += 0.1 * len(rules_triggered)

        # 检查最终 opinions 是否携带了 _belief_version
        has_belief = sum(1 for op in final_opinions.values() if '_belief_version' in op)
        if has_belief == 0:
            failures.append('最终意见中未嵌入 belief state（BeliefUpdater 可能未集成）')
            score -= 0.2
        elif has_belief < len(final_opinions):
            failures.append(f'仅 {has_belief}/{len(final_opinions)} 专家有 belief state')

        # 检查 confidence_cap 是否被遵守
        for eid, op in final_opinions.items():
            cap = op.get('_confidence_cap', 1.0)
            conf = op.get('confidence', 0.5)
            if conf > cap + 0.01:
                failures.append(
                    f'{eid}: confidence {conf:.2f} 超过 cap {cap:.2f}（信念纪律违规）'
                )
                score -= 0.15

        score = max(0.1, min(1.0, score))
        return {'score': score, 'failures': failures}

    def _eval_expert_incrementality(
        self, final_opinions: Dict[str, Dict],
    ) -> Dict[str, Any]:
        """评价专家是否提供了增量而非重复表达"""
        failures = []
        successes = []

        theses = {}
        for eid, op in final_opinions.items():
            theses[eid] = op.get('thesis', '')

        # 检查 thesis 重复度
        seen_keywords = {}
        redundant_pairs = []
        for eid, thesis in theses.items():
            # 提取关键词（简单分词）
            kw_set = set(thesis.replace('，', ' ').replace('。', ' ').split())
            for other_eid, other_kw in seen_keywords.items():
                overlap = len(kw_set & other_kw)
                union = len(kw_set | other_kw)
                if union > 0 and overlap / union > 0.6:
                    redundant_pairs.append((eid, other_eid))
            seen_keywords[eid] = kw_set

        if redundant_pairs:
            for a, b in redundant_pairs[:3]:
                failures.append(f'{a} 与 {b} 的 thesis 高度重复（可能无增量）')

        # 检查 flip_conditions 多样性
        all_flips = []
        for eid, op in final_opinions.items():
            flips = op.get('flip_conditions', [])
            all_flips.extend(str(f) for f in flips)

        unique_flips = len(set(all_flips))
        total_flips = len(all_flips)
        if total_flips > 0:
            diversity = unique_flips / total_flips
            if diversity > 0.7:
                successes.append(f'flip_conditions 多样性 {diversity:.0%}')
            elif diversity < 0.4:
                failures.append(f'flip_conditions 高度重复（多样性仅 {diversity:.0%}）')

        n_experts = len(final_opinions)
        n_redundant = len(redundant_pairs)
        score = max(0.3, 1.0 - (n_redundant / max(n_experts, 1)) * 0.5)
        return {'score': score, 'failures': failures, 'successes': successes}

    def _eval_data_quality_handling(self) -> Dict[str, Any]:
        """评价数据质量问题是否被正确处理"""
        failures = []
        successes = []
        score = 0.7

        quality_report = self.evidence_pack.get('data_quality_report', {})
        alerts = quality_report.get('alerts', [])
        suspended = quality_report.get('suspended_fields', set())

        if alerts:
            critical = sum(1 for a in alerts if a.get('severity') == 'critical')
            if critical > 0:
                successes.append(f'数据质量守门员检测到 {critical} 个严重问题')
                score += 0.1
            if suspended:
                successes.append(f'已暂停 {len(suspended)} 个字段: {", ".join(sorted(suspended))}')
                score += 0.05
        else:
            # 没有质量报告可能是因为没跑
            if not quality_report:
                failures.append('未运行数据质量检查')
                score -= 0.3

        return {'score': min(1.0, score), 'failures': failures, 'successes': successes}

    # ══════════════════════════════════════════════════════════
    # 维度 7-10：推演层质量评估
    # ══════════════════════════════════════════════════════════

    def _eval_historical_reasoning_quality(
        self, inference_pack: Dict[str, Any], final_opinions: Dict[str, Dict],
    ) -> Dict[str, Any]:
        """
        维度7：历史推理质量 — 检查历史类比是否被专家有效利用。

        评分维度：
          - 是否检索到≥2条相似案例（+0.2）
          - 相似度≥50%的案例数量（+0.15/条）
          - 专家 scenario_review 中是否引用了历史案例信号（+0.2）
        """
        failures = []
        successes = []
        score = 0.3  # 基础分

        similar_cases = inference_pack.get('similar_cases', [])

        # 检查检索到的案例数
        if len(similar_cases) >= 2:
            score += 0.2
            successes.append(f'推演层检索到 {len(similar_cases)} 条历史相似案例')
        elif len(similar_cases) == 1:
            score += 0.1
        else:
            failures.append('推演层未检索到任何历史相似案例')

        # 高质量匹配
        high_sim = [c for c in similar_cases if c.get('similarity_score', 0) >= 0.5]
        if high_sim:
            score += min(0.3, len(high_sim) * 0.15)
            successes.append(f'{len(high_sim)} 条案例相似度≥50%')

        # 检查专家是否审议了情景
        reviewed = 0
        for eid, op in final_opinions.items():
            review = op.get('scenario_review', {})
            if review and review.get('most_agreed_scenario'):
                reviewed += 1
        if reviewed > 0:
            score += 0.2
            successes.append(f'{reviewed}/{len(final_opinions)} 位专家完成了情景审议')
        else:
            failures.append('无专家完成情景审议（scenario_review为空）')

        return {'score': min(1.0, score), 'failures': failures, 'successes': successes}

    def _eval_mechanism_explanation_quality(
        self, inference_pack: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        维度8：机制解释质量 — 检查传导机制链的完整性。

        评分维度：
          - 是否拆解≥2条机制（+0.2）
          - 每条机制是否有完整的传导链（≥3步）（+0.15）
          - 机制是否有置信度差异（非全0.5）（+0.1）
          - 是否有失效条件（+0.1）
        """
        failures = []
        successes = []
        score = 0.3

        mechanisms = inference_pack.get('mechanisms', [])

        if len(mechanisms) >= 2:
            score += 0.2
            successes.append(f'推演层拆解 {len(mechanisms)} 条传导机制')
        elif len(mechanisms) == 1:
            score += 0.1
        else:
            failures.append('推演层未拆解出任何传导机制')
            return {'score': 0.2, 'failures': failures, 'successes': successes}

        # 传导链完整性
        complete = sum(1 for m in mechanisms if len(m.get('transmission_chain', [])) >= 3)
        if complete >= 2:
            score += 0.15
            successes.append(f'{complete} 条机制有完整传导链(≥3步)')

        # 置信度多样性
        confs = [m.get('confidence', 0.5) for m in mechanisms]
        if len(set(round(c, 2) for c in confs)) > 1:
            score += 0.1
        else:
            failures.append('所有机制置信度相同，缺少差异化校准')

        # 失效条件
        has_failure = sum(1 for m in mechanisms if m.get('failure_conditions'))
        if has_failure >= 2:
            score += 0.1
            successes.append(f'{has_failure} 条机制标注了失效条件')
        elif has_failure == 0:
            failures.append('机制缺少失效条件标注')

        return {'score': min(1.0, score), 'failures': failures, 'successes': successes}

    def _eval_scenario_diversity_quality(
        self, inference_pack: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        维度9：情景多样性质量 — 检查路径是否真正多元。

        评分维度：
          - 是否有≥3条路径（+0.2）
          - 概率分布非极端（非某条>80%）（+0.15）
          - 每条路径有独立的核心假设（+0.15）
          - bull 和 bear 的触发信号不完全重叠（+0.1）
        """
        failures = []
        successes = []
        score = 0.3

        scenarios = inference_pack.get('scenarios', [])

        if len(scenarios) >= 3:
            score += 0.2
            successes.append(f'生成 {len(scenarios)} 条情景路径')
        elif len(scenarios) == 2:
            score += 0.1
            failures.append('仅生成2条路径，缺少完整的bull/base/bear')
        else:
            failures.append('情景路径数量不足')
            return {'score': 0.2, 'failures': failures, 'successes': successes}

        # 概率分布检查
        probs = [s.get('probability', 0) for s in scenarios]
        max_prob = max(probs) if probs else 0
        if max_prob <= 0.65:
            score += 0.15
            successes.append(f'概率分布合理(最大{max_prob:.0%})')
        elif max_prob > 0.80:
            failures.append(f'单一路径概率过高({max_prob:.0%})，缺乏多路径分析')

        # 核心假设独立性
        assumptions = [s.get('core_assumption', '') for s in scenarios]
        unique_assumptions = set(a[:20] for a in assumptions if a)
        if len(unique_assumptions) >= 3:
            score += 0.15
        elif len(unique_assumptions) < len(scenarios):
            failures.append('部分路径的核心假设重复')

        # 触发信号差异
        bull_triggers = set()
        bear_triggers = set()
        for s in scenarios:
            if s.get('name') == 'bull_case':
                bull_triggers = set(s.get('trigger_signals', []))
            elif s.get('name') == 'bear_case':
                bear_triggers = set(s.get('trigger_signals', []))
        if bull_triggers and bear_triggers and bull_triggers != bear_triggers:
            score += 0.1

        return {'score': min(1.0, score), 'failures': failures, 'successes': successes}

    def _eval_trigger_condition_quality(
        self, inference_pack: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        维度10：触发条件与监测质量 — 检查推演是否产出可监测的信号。

        评分维度：
          - 是否有关键反驳问题（+0.15）
          - 是否有监测信号（+0.15）
          - 每条路径是否有触发信号和失效信号（+0.2）
          - 监测信号数量合理（3-8条）（+0.1）
        """
        failures = []
        successes = []
        score = 0.3

        scenarios = inference_pack.get('scenarios', [])
        counter_qs = inference_pack.get('key_counter_questions', [])
        monitoring = inference_pack.get('monitoring_signals', [])

        # 反驳问题
        if len(counter_qs) >= 2:
            score += 0.15
            successes.append(f'推演层提出 {len(counter_qs)} 个关键反驳问题')
        elif not counter_qs:
            failures.append('推演层未生成关键反驳问题')

        # 监测信号
        if len(monitoring) >= 3:
            score += 0.15
            successes.append(f'监测信号清单 {len(monitoring)} 项')
        elif not monitoring:
            failures.append('推演层未生成后续监测信号')

        # 路径信号完整性
        paths_with_triggers = sum(
            1 for s in scenarios
            if s.get('trigger_signals') and s.get('break_signals')
        )
        if paths_with_triggers >= 3:
            score += 0.2
            successes.append(f'{paths_with_triggers} 条路径同时有触发+失效信号')
        elif paths_with_triggers >= 2:
            score += 0.1
        else:
            failures.append('路径缺少触发或失效信号')

        # 监测信号数量合理性
        if 3 <= len(monitoring) <= 8:
            score += 0.1
        elif len(monitoring) > 8:
            failures.append(f'监测信号过多({len(monitoring)})，难以聚焦')

        return {'score': min(1.0, score), 'failures': failures, 'successes': successes}

    # ══════════════════════════════════════════════════════════
    # Lessons 和 Policy 推导
    # ══════════════════════════════════════════════════════════

    def _derive_key_open_questions(
        self,
        final_opinions: Dict[str, Dict],
        failures: List[str],
    ) -> List[Dict[str, str]]:
        """
        从研究结果中提炼“真正影响结论的未解决问题”。

        不是“哪个模块没做完”，而是“这次研究还卡在哪几个真正影响结论的问题上”。
        """
        questions = []
        seen_themes = set()

        # 从专家 evidence_gaps 和 unknowns 中提取
        gap_to_verdict_map = {
            'IRR': '新能源转型是否创造价值',
            'ROIC': '资本配置效率',
            '利息保障': '财务安全边际',
            '自由现金流': '财务安全边际',
            '流动负债': '短期偿债压力',
            '股息率': '中期配置价值',
            '资金流': '短期交易价值',
            '拥挤度': '短期交易价值',
            'PEG': '成长性判断',
            '营收结构': '业务质量',
            '度电毛利': '火电盈利可持续性',
            '比率': '财务安全边际',
            '担保': '表外风险',
            '资产抵押': '表外风险',
        }

        for eid, op in final_opinions.items():
            gaps = op.get('evidence_gaps', []) or op.get('unknowns', [])
            for gap in gaps:
                gap_str = str(gap)
                for keyword, verdict_impact in gap_to_verdict_map.items():
                    if keyword in gap_str and verdict_impact not in seen_themes:
                        seen_themes.add(verdict_impact)
                        questions.append({
                            'question': gap_str[:120],
                            'affects': verdict_impact,
                            'raised_by': eid,
                        })
                        break

        # 从 failures 中提取关键模块失败对应的研究问题
        failure_text = ' '.join(failures).lower()
        if '杠杆' in failure_text or 'leverage' in failure_text:
            if '财务安全边际' not in seen_themes:
                questions.append({
                    'question': '财务杠杆真实水平仍未完全验证（流动负债拆解、利息覆盖等）',
                    'affects': '长期结论最依赖的杠杆验证',
                    'raised_by': 'system',
                })
        if '能源' in failure_text or 'irr' in failure_text:
            if '新能源转型是否创造价值' not in seen_themes:
                questions.append({
                    'question': '新能源项目的IRR/ROIC仍缺失，无法判断转型是否创造价值',
                    'affects': '长期结论',
                    'raised_by': 'system',
                })

        return questions

    def _derive_lessons(
        self, failures: List[str], successes: List[str],
    ) -> List[str]:
        """从失败和成功中提炼教训"""
        lessons = []

        # 从失败中提炼
        failure_text = ' '.join(failures).lower()
        if '未回答' in failure_text or '返回空' in failure_text:
            lessons.append('部分研究任务未闭环，结论可能建立在不完整证据上')
        if '群体极化' in failure_text:
            lessons.append('全票一致+高置信可能是群体极化，应强制压力测试')
        if '重复' in failure_text:
            lessons.append('部分专家提供的是重复观点而非增量分析，可考虑减少专家数量')
        if '空转' in failure_text or '无变化' in failure_text:
            lessons.append('辩论未产生实质影响，可能需要更强的证据注入或更尖锐的争议设定')
        if '异常字段' in failure_text or '质量' in failure_text:
            lessons.append('数据口径问题影响了分析质量，未来应优先做数据校准')

        # 场景特定教训
        brief_text = self.evidence_pack.get('secretary_brief_text', '')
        if '并购' in brief_text or '重组' in brief_text:
            lessons.append('并购案例应优先做口径还原和 pro forma 估值')
        if '估值扩张' in brief_text:
            lessons.append('高估值扩张案例必须优先计算 forward / pro forma PE')

        return lessons

    def _derive_policy_updates(
        self, failures: List[str], scores: Dict[str, float],
    ) -> List[Dict]:
        """从评价结果推导系统策略更新"""
        updates = []

        if scores.get('task_closure', 1) < 0.6:
            updates.append({
                'policy': 'raise_secretary_priority',
                'trigger': 'task_closure < 0.6',
                'action': '提高 DataSecretary 和 SecretarySolver 优先级',
            })

        if scores.get('debate_effectiveness', 1) < 0.4:
            updates.append({
                'policy': 'enhance_debate',
                'trigger': 'debate_effectiveness < 0.4',
                'action': '增加辩论轮次或引入更尖锐的核心争议',
            })

        if scores.get('expert_incrementality', 1) < 0.5:
            updates.append({
                'policy': 'reduce_expert_count',
                'trigger': 'expert_incrementality < 0.5',
                'action': '减少专家数量至3人，或切换到双辩模式',
            })

        if scores.get('belief_discipline', 1) < 0.4:
            updates.append({
                'policy': 'enforce_belief_update',
                'trigger': 'belief_discipline < 0.4',
                'action': '强制在辩论后运行 BeliefUpdater，关键缺口未补时 confidence_cap=0.55',
            })

        # 若关键任务未闭环但高置信度结论
        failure_text = ' '.join(failures).lower()
        if '未闭环' in failure_text or '未回答' in failure_text:
            updates.append({
                'policy': 'cap_confidence_on_incomplete',
                'trigger': '关键任务未闭环',
                'action': '未完成关键任务时结论置信度上限设为 0.6',
            })

        return updates

    # ══════════════════════════════════════════════════════════
    # 格式化
    # ══════════════════════════════════════════════════════════

    def format_report(self, result: Dict[str, Any]) -> str:
        """格式化元评价报告为可读文本"""
        lines = [
            f"## 元评价报告 (MetaEvaluator)",
            f"案例: {result['case_id']}",
            f"**过程得分: {result['process_score']:.0%}**\n",
        ]

        # 维度得分
        lines.append("### 维度得分")
        dim_names = {
            'evidence_quality': '证据质量',
            'task_closure': '任务闭环率',
            'debate_effectiveness': '辩论有效性',
            'belief_discipline': '信念更新纪律',
            'expert_incrementality': '专家增量性',
            'data_quality_handling': '数据质量守门',
        }
        for dim, score in result.get('dimension_scores', {}).items():
            bar = '█' * int(score * 10) + '░' * (10 - int(score * 10))
            lines.append(f"- {dim_names.get(dim, dim)}: {bar} {score:.0%}")

        # 主要问题
        if result.get('major_failures'):
            lines.append("\n### 主要问题")
            for f in result['major_failures']:
                lines.append(f"- ⚠️ {f}")

        # 主要成功
        if result.get('major_successes'):
            lines.append("\n### 主要成功")
            for s in result['major_successes']:
                lines.append(f"- ✅ {s}")

        # 核心未解决问题（面向研究结论）
        koq = result.get('key_open_questions', [])
        if koq:
            lines.append("\n### 影响结论的核心未解决问题")
            for i, q in enumerate(koq, 1):
                lines.append(
                    f"- 🔴 **问题{i}**: {q.get('question', '')}"
                )
                lines.append(
                    f"  → 影响结论: {q.get('affects', '?')}"
                    f" (提出者: {q.get('raised_by', '?')})"
                )

        # 教训
        if result.get('lessons'):
            lines.append("\n### 教训")
            for l in result['lessons']:
                lines.append(f"- 📝 {l}")

        # 策略建议
        if result.get('policy_updates'):
            lines.append("\n### 策略建议")
            for p in result['policy_updates']:
                lines.append(
                    f"- 🔧 **{p.get('policy', '')}**: {p.get('action', '')} "
                    f"(触发: {p.get('trigger', '')})"
                )

        return '\n'.join(lines)
