"""
专家辩论机制（委员会共议模式）
多位投资大师围绕公司层面核心争议展开结构化辩论。

辩论流程:
  Round 0:  独立分析 → 初始立场（由外部调用已完成）
  Dispute:  从初始立场提取 2-3 个公司层面核心争议问题（共享议程）
  Round 1:  所有专家围绕同一组核心争议逐一回答
  Round 2:  基于 Round 1 各方回答做收敛 → 识别剩余未知 → 最终判断
  Final:    后辩论聚合 → 基于修正后立场做出最终委员会决策
"""
import logging
import json
from typing import Dict, Any, List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class DebateSession:
    """
    专家辩论会话管理器

    管理一次完整的多轮辩论过程，追踪立场变化，生成辩论记录。
    """

    def __init__(
        self,
        evidence_pack: Dict[str, Any],
        llm_client=None,
        max_rounds: int = 2,
        enable_devil_advocate: bool = True,
        recorder=None,
    ):
        """
        Args:
            evidence_pack: 股票证据包
            llm_client: LLM客户端
            max_rounds: 最多辩论轮次（建议2轮，控制API成本）
            enable_devil_advocate: 是否启用"魔鬼代言人"机制（强制质疑多数派）
        """
        self.evidence_pack = evidence_pack
        self.llm_client = llm_client
        self.max_rounds = max_rounds
        self.enable_devil_advocate = enable_devil_advocate

        self.stock = evidence_pack.get('code', 'Unknown')
        self.asof = evidence_pack.get('asof_date', 'Unknown')

        self.initial_opinions: Dict[str, Dict] = {}
        self.debate_rounds: List[Dict] = []
        self.final_opinions: Dict[str, Dict] = {}
        self.position_changes: List[Dict] = []
        self.last_round_change_count: int = 0  # 上一轮立场变化数
        self.core_disputes: List[Dict] = []     # 公司层面核心争议
        self.started_at = datetime.now().isoformat()
        self.recorder = recorder  # TraceRecorder (optional)

    # ------------------------------------------------------------------
    # 公开接口
    # ------------------------------------------------------------------

    def load_initial_opinions(self, opinions: Dict[str, Dict]):
        """加载第一轮独立分析结果作为辩论起点"""
        self.initial_opinions = {k: v.copy() for k, v in opinions.items()}
        self.final_opinions = {k: v.copy() for k, v in opinions.items()}
        logger.info(
            f"[Debate] Loaded {len(opinions)} initial positions for {self.stock}: "
            + ", ".join(f"{k}={v.get('decision','?')}" for k, v in opinions.items())
        )

    def run(self, agents_map: Dict[str, Any]) -> Dict[str, Dict]:
        """
        执行完整辩论流程。

        当所有专家初始立场已一致时，跳过标准辩论轮次，改为执行
        "分歧轴提取"（divergence axis extraction）——压缩每位专家
        的核心拒绝因子 + 缺失证据，生成比"大家都拒绝了"更有价值的输出。

        Args:
            agents_map: {style_id -> agent实例}

        Returns:
            最终立场字典 {style_id -> updated_opinion}
        """
        if not self.initial_opinions:
            logger.warning("[Debate] No initial opinions loaded, skipping debate")
            return self.final_opinions

        # 若初始已全票一致 → 强制认知更新轮 + 分歧轴提取
        if self._is_converged():
            logger.info(
                "[Debate] Pre-debate consensus detected — running forced cognitive update round"
            )
            # 强制一轮"证据压力测试"，即使全票一致也必须回答
            self._run_cognitive_update_round(agents_map)
            self._extract_divergence_axis()
            self._record_position_changes()
            return self.final_opinions

        # ── 提取核心争议（共享辩论议程）──────────────────
        self._extract_core_disputes()

        for round_num in range(1, self.max_rounds + 1):
            logger.info(f"[Debate] === Round {round_num}/{self.max_rounds} ===")
            self._run_round(agents_map, round_num)

            # 收集并执行专家的数据请求（如果有秘书团可用）
            self._process_expert_data_requests(round_num)

            if self._is_converged():
                logger.info(f"[Debate] Consensus reached at round {round_num}, stopping early")
                break

        self._record_position_changes()
        return self.final_opinions

    def get_transcript(self) -> str:
        """生成完整辩论记录文本（委员会共议格式）"""
        lines = [
            f"# 专家辩论记录（委员会共议）",
            f"**股票**: {self.stock}  **日期**: {self.asof}",
            f"**辩论开始**: {self.started_at}",
            "",
        ]

        # ── 初始立场 ──────────────────────────────────────
        lines.append("## 初始立场（独立分析）")
        vote_dist = self._vote_distribution(self.initial_opinions)
        lines.append(
            f"投票分布: BUY={vote_dist['BUY']}, SETUP={vote_dist['SETUP']}, "
            f"WATCH={vote_dist['WATCH']}, REJECT={vote_dist['REJECT']}"
        )
        lines.append("")
        for eid, op in self.initial_opinions.items():
            thesis = op.get('thesis', '')[:150]
            lines.append(
                f"- **{eid}** [{op.get('decision','?')} {op.get('confidence',0):.0%}]: {thesis}"
            )
        lines.append("")

        # ── 核心争议（共享议程） ──────────────────────────
        if self.core_disputes:
            lines.append("## 核心争议（辩论议程）")
            for d in self.core_disputes:
                did = d.get('id', '?')
                q = d.get('question', '')
                why = d.get('why_it_matters', '')
                bull = d.get('bull_assumption', '')
                bear = d.get('bear_assumption', '')
                lines.append(f"### 争议{did}: {q}")
                if why:
                    lines.append(f"  **为何关键**: {why}")
                if bull:
                    lines.append(f"  **看多假设**: {bull}")
                if bear:
                    lines.append(f"  **看空假设**: {bear}")
                lines.append("")

        # ── 各轮辩论（按争议维度展示） ────────────────────
        for rdata in self.debate_rounds:
            round_num = rdata['round']
            responses = rdata.get('responses', {})
            lines.append(f"## 辩论 Round {round_num}")
            lines.append("")

            # 先按争议维度汇总各方回答
            if self.core_disputes:
                for d in self.core_disputes:
                    did = d.get('id', '?')
                    q = d.get('question', '')
                    lines.append(f"### 争议{did}: {q}")
                    lines.append("")
                    lines.append("| 专家 | 判断 | 关键证据 | 不确定性 |")
                    lines.append("|------|------|---------|---------|")
                    for eid, resp in responses.items():
                        dr = resp.get('debate_response', {})
                        answers = dr.get('dispute_answers', []) if dr else []
                        # 找到对应争议的回答
                        ans = self._find_dispute_answer(answers, did, q)
                        answer_text = (ans.get('answer', '') or '')[:80]
                        evidence_text = (ans.get('evidence', '') or '')[:60]
                        uncertainty_text = (ans.get('uncertainty', '') or '')[:60]
                        lines.append(
                            f"| {eid} | {answer_text} | {evidence_text} | {uncertainty_text} |"
                        )
                    lines.append("")

            # 再展示各专家的立场变化和关键认知
            lines.append("#### 立场与关键认知")
            for eid, resp in responses.items():
                init_dec = self.initial_opinions.get(eid, {}).get('decision', '?')
                new_dec = resp.get('decision', '?')
                conf = resp.get('confidence', 0)
                changed_mark = " ⚡" if new_dec != init_dec else ""
                dr = resp.get('debate_response', {})
                insight = dr.get('key_insight', '') if dr else ''
                change_reason = dr.get('change_reason', '') if dr else ''
                gaps = dr.get('evidence_gaps', []) if dr else []

                lines.append(f"- **{eid}** [{new_dec} {conf:.0%}]{changed_mark}")
                if insight:
                    lines.append(f"  - 关键认知: {insight[:150]}")
                if change_reason:
                    lines.append(f"  - 变化原因: {change_reason[:150]}")

                # 展示stance_change_trigger（如果改票）
                trigger = resp.get('stance_change_trigger', {})
                if trigger and trigger.get('hit_assumption'):
                    lines.append(f"  - 🎯 被击中前提: {trigger['hit_assumption'][:100]}")
                    lines.append(f"  - 触发证据: {trigger.get('evidence_id', '?')[:80]}")
                    lines.append(f"  - 适用规则: {trigger.get('rule_id', '?')}")

                if gaps:
                    lines.append(f"  - 证据缺口: {'; '.join(str(g)[:60] for g in gaps[:2])}")

            # 展示本轮挑战关系图
            challenges_in_round = []
            for eid, resp in responses.items():
                cts = resp.get('challenge_targets', [])
                if isinstance(cts, list):
                    for ct in cts:
                        if isinstance(ct, dict) and ct.get('target_expert'):
                            challenges_in_round.append({
                                'attacker': eid,
                                'target': ct.get('target_expert', '?'),
                                'assumption': str(ct.get('target_assumption', ''))[:60],
                                'strength': ct.get('challenge_strength', 0),
                                'novelty': ct.get('evidence_novelty', '?'),
                            })
            if challenges_in_round:
                lines.append("")
                lines.append("#### 挑战关系")
                lines.append("| 攻击者 | 目标 | 被攻击前提 | 强度 | 新证据? |")
                lines.append("|--------|------|-----------|------|---------|")
                for ch in challenges_in_round:
                    lines.append(
                        f"| {ch['attacker']} | {ch['target']} | "
                        f"{ch['assumption']} | {ch['strength']:.2f} | {ch['novelty']} |"
                    )

            lines.append("")

        # ── 最终立场汇总 ─────────────────────────────────
        lines.append("## 最终立场汇总")
        final_dist = self._vote_distribution(self.final_opinions)
        lines.append(
            f"最终投票: BUY={final_dist['BUY']}, SETUP={final_dist['SETUP']}, "
            f"WATCH={final_dist['WATCH']}, REJECT={final_dist['REJECT']}"
        )
        lines.append("")
        for eid in self.initial_opinions:
            init = self.initial_opinions[eid]
            final = self.final_opinions.get(eid, init)
            i_dec = init.get('decision', '?')
            f_dec = final.get('decision', '?')
            mark = f" → **{f_dec}** (已改变)" if f_dec != i_dec else f" (保持 {f_dec})"
            lines.append(f"- **{eid}**: {i_dec}{mark}")

        if self.position_changes:
            lines.append(f"\n**共 {len(self.position_changes)} 位专家在辩论后改变立场**")
        else:
            lines.append("\n**辩论后所有专家维持初始立场**")

        # ── 分歧轴（全票一致时替代辩论的压缩输出） ────────
        da = self.evidence_pack.get('divergence_axis')
        if da:
            lines.append("\n## 主拒绝因子分析（分歧轴）")
            lines.append(f"**共识决策**: {da.get('consensus', '?')}")
            pf = da.get('primary_factors', [])
            if pf:
                lines.append("\n**主因子**（每位专家的核心失败路径）:")
                for f in pf:
                    lines.append(f"  - {f}")
            eg = da.get('evidence_gaps', [])
            if eg:
                lines.append("\n**待补证据**（若这些条件改变，决策可能翻转）:")
                for g in eg:
                    lines.append(f"  - {g}")

        return "\n".join(lines)

    def get_position_changes(self) -> List[Dict]:
        """返回辩论前后的立场变化列表"""
        return self.position_changes

    def get_final_vote_distribution(self) -> Dict[str, int]:
        return self._vote_distribution(self.final_opinions)

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _run_round(self, agents_map: Dict[str, Any], round_num: int):
        """执行单轮辩论（委员会共议模式：所有专家围绕同一组核心争议回答）"""
        opinions_summary = self._format_opinions_for_debate(self.final_opinions)

        # Round 2 额外准备：按争议维度汇总 Round 1 各方回答
        round1_dispute_summary = ''
        if round_num >= 2 and self.debate_rounds:
            round1_dispute_summary = self._summarize_round_by_dispute(
                self.debate_rounds[-1].get('responses', {})
            )

        round_responses: Dict[str, Dict] = {}
        _reasoning_map: Dict[str, str] = {}
        _prompt_map:    Dict[str, str] = {}
        _raw_map:       Dict[str, str] = {}
        vote_before = self._vote_distribution(self.final_opinions)

        for eid, agent in agents_map.items():
            own_opinion = self.final_opinions.get(eid, {})

            prompt = self._build_debate_prompt(
                agent=agent,
                own_opinion=own_opinion,
                opinions_summary=opinions_summary,
                round_num=round_num,
                round1_dispute_summary=round1_dispute_summary,
            )
            _prompt_map[eid] = prompt

            updated = self._call_llm_for_debate(agent, prompt, own_opinion)
            round_responses[eid] = updated

            # 捕获 reasoning_content（若 LLM 客户端支持）
            if self.llm_client and hasattr(self.llm_client, 'last_reasoning_content'):
                _reasoning_map[eid] = self.llm_client.last_reasoning_content
                _raw_map[eid]       = getattr(self.llm_client, 'last_raw_response', '')

        # 记录本轮并更新 final
        self.debate_rounds.append({'round': round_num, 'responses': round_responses})
        # 计算本轮立场变化数
        prev_opinions = self.final_opinions
        change_count = sum(
            1 for eid in round_responses
            if round_responses[eid].get('decision') != prev_opinions.get(eid, {}).get('decision')
        )
        self.last_round_change_count = change_count
        self.final_opinions = round_responses

        # 记录到 TraceRecorder
        if self.recorder:
            vote_after = self._vote_distribution(self.final_opinions)
            self._record_position_changes()
            self.recorder.record_debate_round(
                round_num=round_num,
                challenger='committee',
                vote_before=vote_before,
                vote_after=vote_after,
                responses=round_responses,
                position_changes=self.position_changes,
                reasoning_map=_reasoning_map,
                prompt_map=_prompt_map,
                raw_map=_raw_map,
            )

    def _process_expert_data_requests(self, round_num: int):
        """
        收集本轮专家的 data_requests，通过秘书团执行并回注 evidence_pack。
        
        专家在 debate_response.data_requests 中提交任务，格式：
          [{"task_type": "leverage", "question": "...", "params": {...}}]
        """
        # 从 evidence_pack 获取秘书团实例（由 llm_agent.py Phase 0.8 注入）
        secretary_orch = self.evidence_pack.get('_secretary_orch')
        if secretary_orch is None:
            return

        # 收集所有专家的数据请求
        all_requests = []
        for eid, opinion in self.final_opinions.items():
            dr = opinion.get('debate_response', {})
            if not isinstance(dr, dict):
                continue
            requests = dr.get('data_requests', [])
            if not isinstance(requests, list):
                continue
            for req in requests:
                if not isinstance(req, dict) or 'task_type' not in req:
                    continue
                all_requests.append({
                    'expert_id': eid,
                    'task_type': req.get('task_type', 'custom'),
                    'params': req.get('params', {}),
                    'question': req.get('question', ''),
                })

        if not all_requests:
            return

        logger.info(
            f"[Debate] Round {round_num}: {len(all_requests)} expert data requests "
            f"from {len(set(r['expert_id'] for r in all_requests))} experts"
        )

        try:
            secretary_orch.execute_expert_tasks(all_requests, self.evidence_pack)
            logger.info(f"[Debate] Expert data requests fulfilled and injected into evidence_pack")
        except Exception as e:
            logger.warning(f"[Debate] Failed to execute expert data requests: {e}")

    def _run_cognitive_update_round(self, agents_map: Dict[str, Any]):
        """
        强制认知更新轮：即使全票一致也必须过一轮证据压力测试。

        每位专家必须回答：
          1. 你的判断中最脆弱的一条证据是什么？
          2. 数据质量警报中哪条最可能让你改票？
          3. 如果秘书的某个计算结果与你的假设矛盾，你会怎样修正？
          4. 在什么具体条件下你会改变当前投票？（量化）
        """
        logger.info("[Debate] === Cognitive Update Round (forced) ===")

        round_responses: Dict[str, Dict] = {}
        _reasoning_map: Dict[str, str] = {}
        _prompt_map: Dict[str, str] = {}
        _raw_map: Dict[str, str] = {}
        vote_before = self._vote_distribution(self.final_opinions)

        for eid, agent in agents_map.items():
            own_opinion = self.final_opinions.get(eid, {})
            prompt = self._build_cognitive_update_prompt(agent, own_opinion)
            _prompt_map[eid] = prompt

            updated = self._call_llm_for_debate(agent, prompt, own_opinion)
            round_responses[eid] = updated

            if self.llm_client and hasattr(self.llm_client, 'last_reasoning_content'):
                _reasoning_map[eid] = self.llm_client.last_reasoning_content
                _raw_map[eid] = getattr(self.llm_client, 'last_raw_response', '')

        # 记录
        self.debate_rounds.append({'round': 'cognitive_update', 'responses': round_responses})
        prev_opinions = self.final_opinions
        change_count = sum(
            1 for eid in round_responses
            if round_responses[eid].get('decision') != prev_opinions.get(eid, {}).get('decision')
        )
        self.last_round_change_count = change_count
        self.final_opinions = round_responses

        if change_count > 0:
            logger.info(f"[Debate] Cognitive update: {change_count} experts changed position!")
        else:
            logger.info("[Debate] Cognitive update: no position changes, but reasoning updated")

        # 收集并执行专家数据请求
        self._process_expert_data_requests('cognitive_update')

        if self.recorder:
            vote_after = self._vote_distribution(self.final_opinions)
            self._record_position_changes()
            self.recorder.record_debate_round(
                round_num='cognitive_update',
                challenger='evidence_stress_test',
                vote_before=vote_before,
                vote_after=vote_after,
                responses=round_responses,
                position_changes=self.position_changes,
                reasoning_map=_reasoning_map,
                prompt_map=_prompt_map,
                raw_map=_raw_map,
            )

    def _build_cognitive_update_prompt(self, agent, own_opinion: Dict) -> str:
        """构建认知更新轮的Prompt"""
        own_decision = own_opinion.get('decision', 'HOLD')
        own_thesis = own_opinion.get('thesis', '尚无观点')
        own_confidence = own_opinion.get('confidence', 0.5)
        flip_conditions = own_opinion.get('flip_conditions', [])
        failure_path = own_opinion.get('primary_failure_path', '')

        # 数据质量警报
        quality_text = self.evidence_pack.get('data_quality_text', '')
        # 证据缺口
        gap_text = self.evidence_pack.get('gap_report_text', '')
        # 秘书数据摘要
        secretary_text = self.evidence_pack.get('secretary_brief_text', '')
        # 年报结构化财务数据（新证据注入）
        pdf_financial_text = self.evidence_pack.get('pdf_financial_text', '')

        # 所有专家的投票汇总
        opinions_summary = self._format_opinions_for_debate(self.final_opinions)

        # 构建压力测试
        challenges = []
        if pdf_financial_text:
            challenges.append(
                f"=== 年报结构化财务数据（PDF直接提取，高可信度） ===\n"
                f"以下数据从最新年报PDF中直接提取，优先级高于秘书团推算值。\n"
                f"如果之前因'数据不可信'而退缩，请重新评估——这些数据可以验证或推翻你的假设。\n\n"
                f"{pdf_financial_text}"
            )
        if quality_text:
            challenges.append(f"=== 数据质量警报 ===\n{quality_text}")
        if gap_text:
            challenges.append(f"=== 证据缺口报告 ===\n{gap_text}")

        # 从证据包提取暂停字段
        suspended = self.evidence_pack.get('suspended_fields', set())
        if suspended:
            challenges.append(
                f"=== 暂停使用的指标 ===\n"
                f"以下指标因数据质量问题被暂停: {', '.join(sorted(suspended))}\n"
                f"如果你的判断引用了这些指标，你的结论可能基于错误前提。"
            )

        # 推演层分析（Phase 0.9 产出）
        inference_text = self.evidence_pack.get('inference_text', '')
        if inference_text and inference_text.strip():
            challenges.append(
                f"=== 推演层分析（历史模式+机制链+多路径情景） ===\n"
                f"请审视推演层提出的多路径情景，哪条路径与你的判断一致？哪条路径你最不认同？\n\n"
                f"{inference_text}"
            )

        challenge_text = '\n\n'.join(challenges) if challenges else '暂无特殊数据异常。'

        prompt = f"""你是 {agent.style_id}，投资委员会成员。

=== 认知更新轮（强制证据压力测试） ===
当前所有专家初始立场一致：{own_decision}
但投委会规定：即使共识，也必须过一轮证据压力测试。
你必须认真审视自己判断中最脆弱的环节。

=== 你的当前立场 ===
决策: {own_decision} (置信度 {own_confidence:.0%})
核心论点: {own_thesis}
主要失败路径: {failure_path}
改票条件: {'; '.join(str(f) for f in flip_conditions) if flip_conditions else '未指定'}

=== 全体专家立场 ===
{opinions_summary}

=== 秘书团数据摘要（必须引用） ===
{secretary_text[:3000] if secretary_text else '暂无'}

{challenge_text}

=== 你必须回答以下问题 ===
1. 你的判断中最脆弱的一条证据是什么？如果这条证据被推翻，你的结论还成立吗？
2. 数据质量警报中，哪条最可能让当前共识失效？
3. 秘书的计算结果中，有哪个数字让你意外或不舒服？为什么？
4. 在什么具体、可量化的条件下你会改变投票？（必须写出具体数字）
5. 如果你错了，最可能的失败原因是什么？这个失败多快会显现？

只输出JSON，不要任何其他文字：
{{
  "agent": "{agent.style_id}",
  "decision": "BUY/SETUP/WATCH/REJECT",
  "confidence": 0.0-1.0,
  "thesis": "经过证据压力测试后的核心判断（3句以内，必须引用具体数字）",
  "evidence_cited": ["关键证据1", "关键证据2"],
  "core_assumptions": [
    "压力测试后仍成立的核心前提1",
    "核心前提2",
    "核心前提3"
  ],
  "change_conditions": [
    "若前提X被推翻，我将从当前决策改为Y"
  ],
  "cognitive_update": {{
    "weakest_evidence": "我的判断中最脆弱的一条证据",
    "weakest_impact": "如果这条证据被推翻，我的结论是否/如何改变",
    "most_dangerous_alert": "数据质量警报中最危险的一条",
    "surprising_number": "秘书数据中最让我意外的数字及原因",
    "quantified_flip": "具体改票条件（必须含数字，如'若扣非PE<25x且内生ROE>8%连续2季'）",
    "failure_scenario": "如果我错了，最可能的原因和时间框架",
    "confidence_change": "置信度变化原因（即使不变也要说明为什么不变）"
  }},
  "stance_change_trigger": {{
    "hit_assumption": "被击中的核心前提原文（若未改票则为null）",
    "evidence_id": "触发改票的具体证据（若未改票则为null）",
    "rule_id": "适用的规则编号Rule-1/2/3/4（若未改票则为null）"
  }},
  "flip_conditions": ["量化改票条件1", "量化改票条件2"],
  "primary_failure_path": "经过压力测试后修正的失败路径",
  "rank_score": 0-100,
  "triple_layer_verdict": {{
    "long_term": {{"verdict": "BUY/SETUP/WATCH/REJECT", "reason": "长期2-3年判断理由"}},
    "medium_term": {{"verdict": "BUY/SETUP/WATCH/REJECT", "reason": "中期3-6月判断理由"}},
    "short_term": {{"verdict": "BUY/SETUP/WATCH/REJECT", "reason": "短期1-4周判断理由"}}
  }}
}}"""
        return prompt

    def _call_llm_for_debate(
        self, agent, prompt: str, fallback_opinion: Dict
    ) -> Dict:
        """调用LLM获取辩论回应，失败时保持原立场；dispute_answers缺失时自动补问"""
        if self.llm_client is None:
            return fallback_opinion

        # 辩论需要推理能力：强制切换到 deepseek-reasoner
        original_model = None
        if hasattr(self.llm_client, 'model_name'):
            original_model = self.llm_client.model_name
            self.llm_client.model_name = 'deepseek-reasoner'

        try:
            raw = self.llm_client.call(prompt)
            parsed = self.llm_client.parse_json(raw)
            if parsed and 'decision' in parsed:
                old_dec = fallback_opinion.get('decision', 'HOLD')
                new_dec = parsed.get('decision', old_dec)
                if old_dec != new_dec:
                    logger.info(f"  [Debate] {agent.style_id}: {old_dec} → {new_dec}")
                else:
                    logger.info(f"  [Debate] {agent.style_id}: maintain {old_dec}")

                # ── 检查 dispute_answers 是否缺失，缺失则补问 ──
                parsed = self._retry_if_dispute_answers_missing(agent, parsed)

                return parsed
            else:
                logger.warning(f"  [Debate] {agent.style_id}: invalid response, keeping position")
                return fallback_opinion
        except Exception as e:
            logger.error(f"  [Debate] {agent.style_id} LLM call failed: {e}")
            return fallback_opinion
        finally:
            if original_model and hasattr(self.llm_client, 'model_name'):
                self.llm_client.model_name = original_model

    def _retry_if_dispute_answers_missing(
        self, agent, parsed: Dict
    ) -> Dict:
        """
        当主调用返回有效 decision 但 dispute_answers 为空时，
        用精简 prompt 单独补问争议回答，然后合并回原 response。
        """
        dr = parsed.get('debate_response', {})
        answers = (dr.get('dispute_answers', []) if isinstance(dr, dict) else [])
        # 已有实质回答 → 不需要重试
        if answers and len(answers) > 0:
            return parsed
        # 没有核心争议 → 无法补问
        if not self.core_disputes:
            return parsed
        if self.llm_client is None:
            return parsed

        logger.info(f"  [Debate] {agent.style_id}: dispute_answers missing, retrying with focused prompt")

        # ── 构建精简补问 prompt（远短于完整辩论 prompt）──
        disputes_text = self._format_disputes_for_prompt()
        own_decision = parsed.get('decision', 'HOLD')
        own_thesis = (parsed.get('thesis', '') or '')[:200]

        retry_prompt = f"""你是 {agent.style_id}。你刚刚在辩论中给出了判断：{own_decision}。
核心论点：{own_thesis}

但你遗漏了对核心争议的逐条回答。请现在补充。

===== 核心争议 =====
{disputes_text}

请逐一回答每个争议。只输出JSON，不要其他文字：
{{
  "dispute_answers": [
    {{"dispute": "争议1简述", "answer": "你的判断", "evidence": "支撑证据", "uncertainty": "不确定性"}},
    {{"dispute": "争议2简述", "answer": "你的判断", "evidence": "支撑证据", "uncertainty": "不确定性"}}
  ],
  "key_insight": "本轮辩论中你获得的最重要认知更新（一句话）"
}}"""

        # 补问用 deepseek-chat 即可（短 prompt、低成本）
        prev_model = None
        if hasattr(self.llm_client, 'model_name'):
            prev_model = self.llm_client.model_name
            self.llm_client.model_name = 'deepseek-chat'

        try:
            raw = self.llm_client.call(retry_prompt)
            retry_parsed = self.llm_client.parse_json(raw)
            if retry_parsed:
                new_answers = retry_parsed.get('dispute_answers', [])
                new_insight = retry_parsed.get('key_insight', '')
                if new_answers:
                    # 合并回原 response
                    if not isinstance(parsed.get('debate_response'), dict):
                        parsed['debate_response'] = {}
                    parsed['debate_response']['dispute_answers'] = new_answers
                    if new_insight and not parsed['debate_response'].get('key_insight'):
                        parsed['debate_response']['key_insight'] = new_insight
                    logger.info(f"  [Debate] {agent.style_id}: retry succeeded, {len(new_answers)} dispute answers filled")
                else:
                    logger.warning(f"  [Debate] {agent.style_id}: retry returned no dispute_answers")
        except Exception as e:
            logger.warning(f"  [Debate] {agent.style_id}: retry failed: {e}")
        finally:
            if prev_model and hasattr(self.llm_client, 'model_name'):
                self.llm_client.model_name = prev_model

        return parsed

    def _build_debate_prompt(
        self,
        agent,
        own_opinion: Dict,
        opinions_summary: str,
        round_num: int,
        round1_dispute_summary: str = '',
    ) -> str:
        """构建辩论回应的Prompt（委员会共议模式）"""
        own_decision = own_opinion.get('decision', 'HOLD')
        own_thesis = own_opinion.get('thesis', '尚无观点')
        own_confidence = own_opinion.get('confidence', 0.5)

        # ── 核心争议文本 ──────────────────────────────────
        disputes_text = self._format_disputes_for_prompt()

        # ── 公司画像 ─────────────────────────────────────
        profile_text = self.evidence_pack.get('company_profile_text', '')

        # ── 研究简报（Phase 0.5 / 1.5 产出）──────────────
        research_brief_text = self.evidence_pack.get('research_brief_text', '')
        research_supplement_text = self.evidence_pack.get('research_supplement_text', '')
        research_section = ''
        if research_brief_text and research_brief_text.strip():
            research_section = (
                f"\n===== 研究员调研简报（多源检索+结构化整理，优先引用） =====\n"
                f"{research_brief_text}\n"
            )
        if research_supplement_text and research_supplement_text.strip():
            research_section += (
                f"\n===== 研究员补充调研 =====\n"
                f"{research_supplement_text}\n"
            )

        # ── 数据质量警报（Phase 0.7 产出）──────
        quality_text = self.evidence_pack.get('data_quality_text', '')
        if quality_text and quality_text.strip():
            research_section += (
                f"\n===== ⚠️ 数据质量警报（必读） =====\n"
                f"{quality_text}\n"
            )

        # ── 年报结构化财务数据（Phase 0.15 产出，高可信度）──────
        pdf_financial_text = self.evidence_pack.get('pdf_financial_text', '')
        if pdf_financial_text and pdf_financial_text.strip():
            research_section += (
                f"\n===== 年报结构化财务数据（PDF直接提取，高可信度） =====\n"
                f"以下数据从最新年报PDF中直接提取，可验证之前的数据质量疑虑。\n"
                f"{pdf_financial_text}\n"
            )

        # ── 秘书团数据分析（Phase 0.8 / 1.8 产出）──────
        secretary_text = self.evidence_pack.get('secretary_brief_text', '')
        if secretary_text and secretary_text.strip():
            research_section += (
                f"\n===== 数据秘书团分析（本地数据计算，可验证，优先引用） =====\n"
                f"{secretary_text}\n"
            )
        gap_text = self.evidence_pack.get('gap_report_text', '')
        if gap_text and gap_text.strip():
            research_section += (
                f"\n===== 证据缺口报告 =====\n"
                f"{gap_text}\n"
            )

        # ── A股信号层（Phase 0.85 产出）──────
        ashare_signal_text = self.evidence_pack.get('ashare_signal_text', '')
        if ashare_signal_text and ashare_signal_text.strip():
            research_section += (
                f"\n===== A股信号层（独立证据增量） =====\n"
                f"以下为A股定量信号，可作为挑战或支撑其他专家前提的证据。\n"
                f"{ashare_signal_text}\n"
            )

        # ── 推演层分析（Phase 0.9 产出）──────
        inference_text = self.evidence_pack.get('inference_text', '')
        if inference_text and inference_text.strip():
            research_section += (
                f"\n===== 推演层分析（历史模式+机制链+多路径情景） =====\n"
                f"辩论中可引用推演层的情景路径、机制链和反驳问题来支撑或挑战对手前提。\n"
                f"{inference_text}\n"
            )

        # ── 数据参考 ─────────────────────────────────────
        key_metrics = self.evidence_pack.get('key_metrics', {})
        metrics_lines = "\n".join(
            f"  {k}: {v}" for k, v in list(key_metrics.items())[:18]
        )
        trend_text = self.evidence_pack.get('trend_features_text', '')

        # ── 立场更新规则（所有轮次通用）──────────────────
        stance_rules = (
            "===== ⚠️ 立场更新纪律（必须遵守） =====\n"
            "【允许改变 stance 的条件】（满足任一即可）:\n"
            "  Rule-1: 你的某条核心前提(core_assumptions)被高质量新证据反证\n"
            "  Rule-2: 你引用的某条关键支撑证据被其他专家证明无效\n"
            "  Rule-3: 之前标注的 critical gap 被补上，且改变了风险判断\n"
            "  Rule-4: 多条中等强度挑战累计（challenge_strength总和 > 2.0）\n"
            "\n"
            "【仅允许调整 confidence，不允许改 stance 的情况】:\n"
            "  - 对方只是重复已有观点（evidence_novelty=repeat）\n"
            "  - 对方只是换框架解释同一数据\n"
            "  - 对方只是对未来风险做泛化担忧（无具体数据支撑）\n"
            "  - 你只是觉得对方'听起来更保守'，但无新事实\n"
            "\n"
            "【如果你改票，必须输出】:\n"
            "  - stance_change_trigger.hit_assumption: 被击中的是哪条前提\n"
            "  - stance_change_trigger.evidence_id: 触发的证据是什么\n"
            "  - stance_change_trigger.rule_id: 适用的规则编号(Rule-1/2/3/4)\n"
        )

        # ── Round 1 vs Round 2 任务 ──────────────────────
        if round_num == 1:
            task = (
                "这是委员会辩论第一轮。你的任务：\n"
                "1. 针对上方【核心争议】中的每个问题，给出你的独立判断（必须引用具体数据或公司事实）\n"
                "2. 明确声明你的3条核心前提(core_assumptions)和改票条件(change_conditions)\n"
                "3. 对其他专家的核心前提提出挑战(challenge_targets)——不是泛泛而谈，而是精确攻击某人某条前提\n"
                "4. 综合所有争议的分析，决定你的最终立场\n\n"
                "注意：你的回答应聚焦于公司本身（业务、竞争力、盈利驱动），而非仅仅重复财务指标。"
            )
            round1_section = ''
        else:
            # Round 2: 基于 Round 1 各方回答做收敛
            stale_note = ''
            if self.last_round_change_count == 0:
                stale_note = (
                    "⚠️ 上一轮无人改变立场。请特别关注：\n"
                    "- 哪些争议的证据确实不足以下结论？\n"
                    "- 若证据不足，应降低 confidence 或改用 WATCH\n\n"
                )
            task = (
                f"{stale_note}"
                "这是最终辩论轮。你的任务：\n"
                "1. 基于 Round 1 各方对核心争议的回答，判断哪些争议已有共识、哪些仍有分歧\n"
                "2. 检查你的核心前提是否被本轮挑战击中——如果是，必须按规则更新stance\n"
                "3. 对其他专家剩余的脆弱前提发起精准挑战(challenge_targets)\n"
                "4. 如果改变立场，必须填写 stance_change_trigger（被击中的前提+证据+规则）\n"
                "5. 综合给出最终判断，在 thesis 中注明判断的确定性和边界"
            )
            round1_section = (
                f"\n===== Round 1 各方回答汇总（按争议维度） =====\n"
                f"{round1_dispute_summary}\n"
                if round1_dispute_summary else ''
            )

        prompt = f"""{agent.system_prompt}

===== 辩论场景 =====
股票: {self.stock}   分析日期: {self.asof}
辩论轮次: Round {round_num}/{self.max_rounds}

===== 公司画像（共享事实底座） =====
{profile_text if profile_text else '（画像不可用）'}
{research_section}
===== 核心争议（本次辩论的共享议程 — 所有专家须逐一回答） =====
{disputes_text if disputes_text else '（未提取到核心争议）'}

===== 你的当前立场 =====
决策: {own_decision}  置信度: {own_confidence:.0%}
核心逻辑: {own_thesis}

===== 所有专家的当前立场（注意每人的核心前提编号，你的挑战必须指向具体前提） =====
{opinions_summary}
{round1_section}
===== 数据参考（价格/估值/交易快照） =====
{metrics_lines if metrics_lines else '暂无'}

===== 财务季度序列（必须引用序列趋势） =====
{trend_text if trend_text else '暂无'}

{stance_rules}

===== 本轮任务 =====
{task}

只输出JSON，不要任何其他文字：
{{
  "agent": "{agent.style_id}",
  "decision": "BUY/SETUP/WATCH/REJECT",
  "confidence": 0.0-1.0,
  "thesis": "综合核心争议后的判断（引用公司事实和数据，3句以内）",
  "evidence_cited": ["关键证据1", "关键证据2"],
  "core_assumptions": [
    "我的判断成立所依赖的核心前提1（具体、可证伪）",
    "核心前提2",
    "核心前提3"
  ],
  "change_conditions": [
    "若前提X被推翻，我将从当前决策改为Y（写明迁移路径）"
  ],
  "challenge_targets": [
    {{
      "target_expert": "被攻击的专家id",
      "target_assumption": "被攻击的具体前提内容（引用其[expert_A1]等编号）",
      "evidence": "你用什么证据攻击这条前提",
      "evidence_novelty": "new/repeat/reframe",
      "challenge_strength": 0.0-1.0
    }}
  ],
  "debate_response": {{
    "dispute_answers": [
      {{"dispute": "争议1简述", "answer": "你的判断", "evidence": "支撑证据", "uncertainty": "不确定性"}},
      {{"dispute": "争议2简述", "answer": "你的判断", "evidence": "支撑证据", "uncertainty": "不确定性"}}
    ],
    "key_insight": "本轮辩论中你获得的最重要认知更新（一句话）",
    "evidence_gaps": ["当前最缺乏的关键证据1", "关键证据2"],
    "data_requests": [
      {{"task_type": "leverage/growth/valuation/profitability/price_position/custom/event_reaction", "question": "你想让数据秘书验证的具体问题", "params": {{}}}}
    ],
    "position_changed": true/false,
    "change_reason": "立场变化原因（若无变化则为null）"
  }},
  "stance_change_trigger": {{
    "hit_assumption": "被击中的核心前提原文（若未改票则为null）",
    "evidence_id": "触发改票的具体证据（若未改票则为null）",
    "rule_id": "适用的规则编号Rule-1/2/3/4（若未改票则为null）"
  }},
  "flip_conditions": ["如果满足什么条件我会改票（必填，即使不改票也要写）"],
  "primary_failure_path": "若该判断错误，最可能的失败原因（一句话）",
  "rank_score": 0-100,
  "triple_layer_verdict": {{
    "long_term": {{"verdict": "BUY/SETUP/WATCH/REJECT", "reason": "长期2-3年判断理由"}},
    "medium_term": {{"verdict": "BUY/SETUP/WATCH/REJECT", "reason": "中期3-6月判断理由"}},
    "short_term": {{"verdict": "BUY/SETUP/WATCH/REJECT", "reason": "短期1-4周判断理由"}}
  }}
}}"""
        return prompt

    def _format_opinions_for_debate(self, opinions: Dict[str, Dict]) -> str:
        """将所有专家意见格式化为辩论背景文本（含核心前提，供攻击定位）"""
        dist = self._vote_distribution(opinions)
        lines = [
            f"当前投票: BUY={dist['BUY']}, SETUP={dist['SETUP']}, WATCH={dist['WATCH']}, REJECT={dist['REJECT']}",
            "",
        ]
        for eid, op in opinions.items():
            dec = op.get('decision', 'HOLD')
            conf = op.get('confidence', 0.5)
            thesis = op.get('thesis', '')[:180]
            evidence = op.get('evidence_cited', [])
            dr = op.get('debate_response', {})

            lines.append(f"【{eid}】 {dec} (置信度{conf:.0%})")
            lines.append(f"  论点: {thesis}")

            # 展示核心前提（供辩论攻击定位）
            assumptions = op.get('core_assumptions', [])
            if assumptions:
                lines.append(f"  核心前提:")
                for i, a in enumerate(assumptions[:3], 1):
                    lines.append(f"    [{eid}_A{i}] {str(a)[:80]}")
            change_conds = op.get('change_conditions', [])
            if change_conds:
                lines.append(f"  改票条件: {'; '.join(str(c)[:60] for c in change_conds[:2])}")

            if evidence:
                lines.append(f"  依据: {', '.join(str(e) for e in evidence[:5])}")
            # 展示上轮争议回答（如有）
            if dr:
                insight = dr.get('key_insight', '')
                if insight:
                    lines.append(f"  关键认知: {insight[:100]}")
                gaps = dr.get('evidence_gaps', [])
                if gaps:
                    lines.append(f"  证据缺口: {'; '.join(str(g)[:50] for g in gaps[:2])}")
            lines.append("")
        return "\n".join(lines)

    # ── 核心争议提取 ─────────────────────────────────────

    def _extract_core_disputes(self):
        """
        从初始立场中提取 2-3 个公司层面核心争议问题（用 LLM）。

        争议必须是关于公司本身的（业务质量、盈利驱动、竞争力、风险来源），
        而不是关于某个财务指标的技术性解读。
        """
        if self.llm_client is None:
            self.core_disputes = self._extract_core_disputes_heuristic()
            return

        # 构建 opinions 摘要
        op_lines = []
        for eid, op in self.initial_opinions.items():
            thesis = op.get('thesis', '')[:200]
            pfp = op.get('primary_failure_path', '')[:100]
            unknowns = op.get('unknowns', [])
            unknowns_str = '; '.join(str(u)[:60] for u in unknowns[:3]) if unknowns else ''
            op_lines.append(
                f"[{eid}] {op.get('decision','?')} ({op.get('confidence',0):.0%})\n"
                f"  thesis: {thesis}\n"
                f"  failure_path: {pfp}\n"
                f"  unknowns: {unknowns_str}"
            )
        opinions_text = "\n".join(op_lines)

        profile_text = self.evidence_pack.get('company_profile_text', '（无画像）')
        company_info = self.evidence_pack.get('company_info', {})
        company_name = company_info.get('company_name', self.stock)

        prompt = f"""你是投资委员会主席。以下是{len(self.initial_opinions)}位专家对{self.stock}（{company_name}）的独立分析结果。

公司画像：
{profile_text}

专家意见：
{opinions_text}

请提取2-3个**公司层面的核心争议问题**作为辩论议程。

要求：
1. 争议必须关于公司本身（业务质量、盈利驱动、竞争力、治理、风险来源），不是关于某个财务指标的解读
2. 每个争议以问句形式呈现
3. 优先提取"如果答案不同，投资决策就会不同"的关键争议
4. 争议应让看多方和看空方都能给出有实质内容的回答

只输出JSON：
{{
  "core_disputes": [
    {{
      "id": 1,
      "question": "核心争议问题（一句话问句）",
      "why_it_matters": "这个争议为什么决定投资判断（一句话）",
      "bull_assumption": "看多/观望方隐含的假设",
      "bear_assumption": "看空方隐含的假设"
    }}
  ]
}}"""

        # 用 deepseek-chat 控制成本
        original_model = None
        if hasattr(self.llm_client, 'model_name'):
            original_model = self.llm_client.model_name
            self.llm_client.model_name = 'deepseek-chat'

        try:
            raw = self.llm_client.call(prompt)
            parsed = self.llm_client.parse_json(raw)
            disputes = parsed.get('core_disputes', []) if parsed else []
            if disputes and len(disputes) >= 2:
                self.core_disputes = disputes
                logger.info(
                    f"[Debate] Extracted {len(disputes)} core disputes: "
                    + " | ".join(d.get('question', '')[:40] for d in disputes)
                )
            else:
                logger.warning("[Debate] LLM returned insufficient disputes, using heuristic")
                self.core_disputes = self._extract_core_disputes_heuristic()
        except Exception as e:
            logger.error(f"[Debate] Core dispute extraction failed: {e}")
            self.core_disputes = self._extract_core_disputes_heuristic()
        finally:
            if original_model and hasattr(self.llm_client, 'model_name'):
                self.llm_client.model_name = original_model

    def _extract_core_disputes_heuristic(self) -> List[Dict]:
        """无 LLM 回退：从初始意见中启发式提取核心争议"""
        disputes = [
            {
                'id': 1,
                'question': '公司的盈利波动主要来自行业周期，还是自身竞争力不足？',
                'why_it_matters': '决定当前低迷是暂时的还是持久的',
                'bull_assumption': '周期性低谷，基本面将随行业回暖',
                'bear_assumption': '结构性衰退，竞争力不足导致持续恶化',
            },
            {
                'id': 2,
                'question': '当前低估值是在定价"短期压力"还是"长期平庸"？',
                'why_it_matters': '决定低估值是安全边际还是价值陷阱',
                'bull_assumption': '市场过度悲观，估值提供安全边际',
                'bear_assumption': '低估值反映基本面真实恶化',
            },
            {
                'id': 3,
                'question': '公司是否有可验证的改善路径（产品升级、客户扩张、治理改善）？',
                'why_it_matters': '决定是否值得等待和跟踪',
                'bull_assumption': '存在具体催化剂可观察',
                'bear_assumption': '无明确改善路径，等待无意义',
            },
        ]
        logger.info("[Debate] Using heuristic core disputes (3 default questions)")
        return disputes

    def _format_disputes_for_prompt(self) -> str:
        """将核心争议格式化为 prompt 文本"""
        if not self.core_disputes:
            return ''
        lines = []
        for d in self.core_disputes:
            did = d.get('id', '?')
            q = d.get('question', '')
            why = d.get('why_it_matters', '')
            bull = d.get('bull_assumption', '')
            bear = d.get('bear_assumption', '')
            lines.append(f"争议{did}: {q}")
            if why:
                lines.append(f"  → 为何关键: {why}")
            if bull:
                lines.append(f"  → 看多假设: {bull}")
            if bear:
                lines.append(f"  → 看空假设: {bear}")
            lines.append("")
        return "\n".join(lines)

    def _summarize_round_by_dispute(self, round_responses: Dict[str, Dict]) -> str:
        """将上一轮各专家的回答按争议维度汇总（供 Round 2 使用）"""
        if not self.core_disputes or not round_responses:
            return ''

        lines = []
        for d in self.core_disputes:
            did = d.get('id', '?')
            q = d.get('question', '')
            lines.append(f"--- 争议{did}: {q} ---")
            for eid, resp in round_responses.items():
                dr = resp.get('debate_response', {})
                answers = dr.get('dispute_answers', []) if dr else []
                ans = self._find_dispute_answer(answers, did, q)
                answer_text = ans.get('answer', '（未回答）')[:120]
                uncertainty = ans.get('uncertainty', '')[:80]
                lines.append(f"  [{eid}] {answer_text}")
                if uncertainty:
                    lines.append(f"    不确定性: {uncertainty}")
            lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _find_dispute_answer(
        answers: List[Dict], dispute_id, dispute_question: str
    ) -> Dict:
        """从专家的 dispute_answers 列表中找到对应争议的回答"""
        if not answers:
            return {}
        # 优先按 id 匹配
        for a in answers:
            a_disp = str(a.get('dispute', ''))
            if str(dispute_id) in a_disp:
                return a
        # 回退：按关键词匹配
        q_keywords = set(dispute_question[:20])
        for a in answers:
            a_disp = str(a.get('dispute', ''))
            if len(set(a_disp) & q_keywords) > 5:
                return a
        # 再回退：按位置匹配
        idx = int(dispute_id) - 1 if str(dispute_id).isdigit() else 0
        if 0 <= idx < len(answers):
            return answers[idx]
        return answers[0] if answers else {}

    def _find_minority_agents(self) -> List[str]:
        """找出少数派专家（与多数决策相反的）"""
        dist = self._vote_distribution(self.final_opinions)
        majority_action = max(dist, key=dist.__getitem__)
        return [
            eid for eid, op in self.final_opinions.items()
            if op.get('decision', 'HOLD') != majority_action
        ]

    def _is_converged(self) -> bool:
        """检查是否所有专家已达成一致"""
        decisions = [op.get('decision', 'HOLD') for op in self.final_opinions.values()]
        return len(set(decisions)) <= 1

    def _vote_distribution(self, opinions: Dict[str, Dict]) -> Dict[str, int]:
        dist = {'BUY': 0, 'SETUP': 0, 'WATCH': 0, 'HOLD': 0, 'REJECT': 0}
        for op in opinions.values():
            dec = op.get('decision', 'HOLD')
            # 向后兼容：HOLD → WATCH
            if dec == 'HOLD':
                dec = 'WATCH'
            dist[dec] = dist.get(dec, 0) + 1
        return dist

    def _extract_majority_premises(self, opinions: Dict[str, Dict]) -> List[str]:
        """
        从多数派 thesis 中提取 2-3 个核心前提供魔鬼代言人精准攻击。

        提取策略：每位专家 thesis 的第一句话即为其核心前提；
        去重后取前 3 条，保证每条不超过 60 字。
        """
        seen: set = set()
        premises: List[str] = []
        for eid, op in opinions.items():
            thesis = op.get('thesis', '') or ''
            # 取第一句（。或.截断）
            first_sent = thesis.split('。')[0].split('.')[0].strip()
            if not first_sent or first_sent in seen:
                continue
            # 也接受 primary_failure_path 作为备选
            pfp = op.get('primary_failure_path', '')
            premise = first_sent[:60]
            seen.add(first_sent)
            premises.append(premise)
            if len(premises) >= 3:
                break
        return premises

    def _extract_divergence_axis(self):
        """
        全票一致时的"分歧轴提取"替代辩论。

        不调用额外 LLM。从各专家的 thesis + primary_failure_path 中
        压缩出：主拒绝因子 / 次拒绝因子 / 待补证据，
        写入 self.evidence_pack['divergence_axis'] 供报告使用。
        """
        consensus_decision = next(iter(self.final_opinions.values())).get('decision', 'REJECT')

        axes: Dict[str, List[str]] = {
            'primary_factors': [],
            'secondary_factors': [],
            'evidence_gaps': [],
        }

        for eid, op in self.final_opinions.items():
            pfp = op.get('primary_failure_path', '')
            thesis = op.get('thesis', '')
            watch_cond = op.get('watch_conditions', []) or []

            if pfp:
                axes['primary_factors'].append(f"[{eid}] {pfp[:80]}")
            elif thesis:
                axes['secondary_factors'].append(f"[{eid}] {thesis[:60]}")

            for cond in (watch_cond if isinstance(watch_cond, list) else [watch_cond]):
                if cond:
                    axes['evidence_gaps'].append(str(cond)[:60])

        # 去重
        for k in axes:
            seen: set = set()
            deduped = []
            for item in axes[k]:
                key = item[item.find(']')+1:].strip()[:30]
                if key not in seen:
                    seen.add(key)
                    deduped.append(item)
            axes[k] = deduped

        self.evidence_pack['divergence_axis'] = {
            'consensus': consensus_decision,
            **axes,
        }

        logger.info(
            f"[Debate] Divergence axis extracted: "
            f"{len(axes['primary_factors'])} primary, "
            f"{len(axes['secondary_factors'])} secondary, "
            f"{len(axes['evidence_gaps'])} evidence gaps"
        )

    def _record_position_changes(self):
        """记录辩论前后的所有立场变化（含结构化触发原因）"""
        self.position_changes = []
        for eid in self.initial_opinions:
            init = self.initial_opinions[eid]
            final = self.final_opinions.get(eid, init)
            i_dec = init.get('decision', 'HOLD')
            f_dec = final.get('decision', 'HOLD')
            if i_dec != f_dec:
                dr = final.get('debate_response', {})
                trigger = final.get('stance_change_trigger', {}) or {}
                self.position_changes.append({
                    'expert': eid,
                    'from': i_dec,
                    'to': f_dec,
                    'reason': dr.get('change_reason', '') if dr else '',
                    'convinced_by': dr.get('challenged_expert', '') if dr else '',
                    'hit_assumption': trigger.get('hit_assumption', ''),
                    'evidence_id': trigger.get('evidence_id', ''),
                    'rule_id': trigger.get('rule_id', ''),
                })
        if self.position_changes:
            logger.info(
                f"[Debate] {len(self.position_changes)} position change(s): "
                + ", ".join(
                    f"{c['expert']}:{c['from']}→{c['to']}"
                    f"(Rule:{c.get('rule_id','?')})" for c in self.position_changes
                )
            )

    def to_summary_dict(self) -> Dict[str, Any]:
        """返回辩论摘要（用于报告和审计）"""
        return {
            'stock': self.stock,
            'asof': self.asof,
            'started_at': self.started_at,
            'rounds_completed': len(self.debate_rounds),
            'initial_votes': self._vote_distribution(self.initial_opinions),
            'final_votes': self._vote_distribution(self.final_opinions),
            'position_changes': self.position_changes,
            'converged': self._is_converged(),
            'transcript_available': True,
        }
