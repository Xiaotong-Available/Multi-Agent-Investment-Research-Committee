"""
Secretary Orchestrator — 秘书团协调器

将 Data Quality Gatekeeper / Data Secretary / Market Secretary / Gap Hunter / Solver
统一编排，嵌入现有辩论委员会流程。

集成点：
  Phase 0.7:  数据质量守门员 — 在所有计算前检测异常
  Phase 0.8:  基础数据分析（本地数据）
  Phase 1.5+: Gap Hunter 缺口驱动补充
  Phase 1.6:  专家数据请求（Solver 模式）
  Phase 2.x:  辩论间专家追加任务

输出：
  evidence_pack['data_quality_text']     — 数据质量警报
  evidence_pack['secretary_brief_text']  — 结构化数据摘要（含质量标注）
  evidence_pack['gap_report_text']       — 证据缺口报告
  evidence_pack['secretary_results']     — 原始计算结果
"""
import logging
import pandas as pd
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


class SecretaryOrchestrator:
    """
    秘书团协调器。

    用法（在 MultiAgentRunner.run_committee_with_debate 中）：

        orch = SecretaryOrchestrator(panel_df, asof_date, code, ...)
        # Phase 0.8: 基础分析
        orch.run_baseline(evidence_pack)
        # Phase 1.5+: 缺口驱动补充
        orch.run_gap_driven(expert_opinions, evidence_pack)
        # 专家主动任务
        orch.execute_expert_tasks(task_requests, evidence_pack)
    """

    def __init__(
        self,
        panel_df: pd.DataFrame,
        asof_date,
        code: str,
        industry_context: Optional[Dict] = None,
        benchmark_df: Optional[pd.DataFrame] = None,
        peer_panels: Optional[Dict[str, pd.DataFrame]] = None,
    ):
        self.panel_df = panel_df
        self.asof_date = pd.Timestamp(str(asof_date)[:10])
        self.code = code
        self.industry_context = industry_context or {}
        self.benchmark_df = benchmark_df
        self.peer_panels = peer_panels or {}

        # 延迟初始化秘书实例
        self._data_sec = None
        self._market_sec = None
        self._gap_hunter = None
        self._quality_gk = None
        self._solver = None
        self._computed_tasks: List[str] = []  # 已执行的任务类型
        self._quality_report: Dict = {}  # 数据质量报告
        self._pdf_financial_fields: Dict = {}  # 年报PDF结构化字段（Phase 0.15注入）

    # ── 延迟初始化 ────────────────────────────────────────────

    @property
    def data_secretary(self):
        if self._data_sec is None:
            from secretary_data import DataSecretary
            self._data_sec = DataSecretary(
                panel_df=self.panel_df,
                asof_date=self.asof_date,
                code=self.code,
                peer_panels=self.peer_panels,
                industry_context=self.industry_context,
            )
        return self._data_sec

    @property
    def market_secretary(self):
        if self._market_sec is None:
            from secretary_market import MarketSecretary
            self._market_sec = MarketSecretary(
                panel_df=self.panel_df,
                asof_date=self.asof_date,
                code=self.code,
                benchmark_df=self.benchmark_df,
            )
        return self._market_sec

    @property
    def gap_hunter(self):
        if self._gap_hunter is None:
            from secretary_gap_hunter import GapHunter
            self._gap_hunter = GapHunter()
        return self._gap_hunter

    @property
    def quality_gatekeeper(self):
        if self._quality_gk is None:
            from secretary_data_quality import DataQualityGatekeeper
            self._quality_gk = DataQualityGatekeeper(
                panel_df=self.panel_df,
                asof_date=self.asof_date,
                code=self.code,
            )
        return self._quality_gk

    @property
    def solver(self):
        if self._solver is None:
            from secretary_solver import SecretarySolver
            self._solver = SecretarySolver(
                panel_df=self.panel_df,
                asof_date=self.asof_date,
                code=self.code,
                industry_context=self.industry_context,
                quality_report=self._quality_report,
                pdf_financial_fields=self._pdf_financial_fields,
            )
        return self._solver

    def inject_pdf_financial_fields(self, fields: Dict):
        """注入年报PDF结构化字段，供Solver做代理变量求解"""
        self._pdf_financial_fields = fields or {}
        self._solver = None  # 重建solver以使用新数据

    # ══════════════════════════════════════════════════════════
    # Phase 0.8: 基础数据分析（专家分析前）
    # ══════════════════════════════════════════════════════════

    def run_baseline(self, evidence_pack: Dict[str, Any]) -> Dict[str, Any]:
        """
        执行基础数据分析，将结果注入 evidence_pack。

        流程：
          Phase 0.7: 数据质量检查 → 标注异常字段
          Phase 0.8: Data Secretary + Market Secretary 基础分析
        """
        # ── Phase 0.7: 数据质量守门员 ────────────────────
        logger.info(f"[SecretaryOrch] Phase 0.7: 数据质量检查 ({self.code})")
        self._quality_report = self.quality_gatekeeper.run_full_check()
        suspended = self._quality_report.get('suspended_fields', set())
        quality_text = self._quality_report.get('quality_text', '')

        evidence_pack['data_quality_report'] = self._quality_report
        evidence_pack['data_quality_text'] = quality_text
        evidence_pack['suspended_fields'] = suspended

        if suspended:
            logger.warning(f"[SecretaryOrch] SUSPENDED fields: {suspended}")

        # ── Phase 0.75: 数据自动修复 ──────────────────────
        repair_log = []
        try:
            repaired_df, repair_log = self.quality_gatekeeper.auto_repair(self.panel_df)
            if repair_log:
                logger.info(f"[SecretaryOrch] Phase 0.75: 自动修复 {len(repair_log)} 个字段")
                # 用修复后的 panel_df 重新初始化秘书
                self.panel_df = repaired_df
                self._data_secretary = None  # 强制重建
                self._market_secretary = None
                # 更新 suspended_fields（修复后部分字段恢复）
                suspended = self.quality_gatekeeper.suspended_fields
                evidence_pack['suspended_fields'] = suspended
                evidence_pack['data_quality_report']['suspended_fields'] = suspended
                # 注入修复报告
                repair_text = self.quality_gatekeeper.format_repair_report(repair_log)
                evidence_pack['data_repair_text'] = repair_text
                evidence_pack['data_repair_log'] = repair_log
                if suspended:
                    logger.info(f"[SecretaryOrch] Post-repair still suspended: {suspended}")
                else:
                    logger.info(f"[SecretaryOrch] All fields recovered after repair")
        except Exception as e:
            logger.warning(f"[SecretaryOrch] Auto-repair failed (non-fatal): {e}")

        # ── Phase 0.8: 基础数据分析 ─────────────────────
        logger.info(f"[SecretaryOrch] Phase 0.8: 基础数据分析 ({self.code})")

        # Data Secretary 基础任务
        baseline_tasks = ['profitability', 'growth', 'leverage', 'valuation', 'price_position', 'peer_ranking']
        data_results = self.data_secretary.execute_batch(baseline_tasks)
        self._computed_tasks.extend(baseline_tasks)

        # 对暂停字段的结果追加警告
        self._annotate_suspended_fields(data_results, suspended)

        # Market Secretary 全量分析
        market_results = self.market_secretary.analyze_all()
        self._computed_tasks.extend(['pricing_position', 'behavior_quality', 'expectation_gap'])

        # 格式化
        data_text = self.data_secretary.format_batch(data_results)
        market_text = self.market_secretary.format_all(market_results)

        brief_text = (
            "## 数据秘书分析（本地数据计算，非联网）\n\n"
            f"{data_text}\n\n"
            "## 市场行为秘书分析（价格行为观察）\n\n"
            f"{market_text}"
        )

        # 注入 evidence_pack
        evidence_pack['secretary_results'] = {
            'data': data_results,
            'market': market_results,
        }
        evidence_pack['secretary_brief_text'] = brief_text

        logger.info(
            f"[SecretaryOrch] Baseline done: {len(data_results)} data tasks, "
            f"{len(market_results)} market tasks, {len(suspended)} suspended fields"
        )
        return evidence_pack

    def _annotate_suspended_fields(self, results: Dict[str, Dict], suspended: set):
        """对涉及暂停字段的结果追加严重警告"""
        # 字段 → 任务类型映射
        field_to_task = {
            'roeAvg': 'profitability', 'gpMargin': 'profitability', 'npMargin': 'profitability',
            'leverage': 'leverage', 'liabilityToAsset': 'leverage',
            'currentRatio': 'leverage', 'quickRatio': 'leverage',
            'YOYNI': 'growth', 'YOYPNI': 'growth',
            'peTTM': 'valuation', 'pbMRQ': 'valuation',
        }
        for field in suspended:
            task = field_to_task.get(field)
            if task and task in results:
                result = results[task]
                if 'caveats' not in result:
                    result['caveats'] = []
                result['caveats'].insert(0,
                    f'🚫 {field} 已被数据质量守门员标记为不可信（详见质量警报），该指标可能失真'
                )

    # ══════════════════════════════════════════════════════════
    # Phase 1.5+: 缺口驱动补充
    # ══════════════════════════════════════════════════════════

    def run_gap_driven(
        self,
        expert_opinions: Dict[str, Dict],
        evidence_pack: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        扫描专家意见中的证据缺口，自动补充。
        """
        logger.info(f"[SecretaryOrch] Gap-driven analysis ({len(expert_opinions)} experts)")

        # 1. 扫描缺口（含数据驱动冲突检测）
        gaps = self.gap_hunter.scan(
            expert_opinions,
            already_computed=self._computed_tasks,
            quality_report=self._quality_report,
            secretary_results=evidence_pack.get('secretary_results', {}),
        )
        gap_text = self.gap_hunter.format_gaps(gaps)

        # 2. 将缺口转为任务
        task_plan = self.gap_hunter.generate_tasks_for_secretaries(gaps)
        data_tasks = task_plan.get('data_secretary', [])
        market_tasks = task_plan.get('market_secretary', [])

        # 3. 执行补充任务
        supplement_results = {}
        for t in data_tasks:
            tt = t['task_type']
            if tt in self._computed_tasks:
                continue
            result = self.data_secretary.execute_task(tt, t.get('params'))
            supplement_results[f"data:{tt}"] = result
            self._computed_tasks.append(tt)

        # Market Secretary 补充（大部分已在 baseline 做过）
        for t in market_tasks:
            tt = t['task_type']
            if tt in self._computed_tasks:
                continue
            # event_reaction 需要特殊参数，跳过自动执行
            if tt == 'event_reaction':
                continue
            self._computed_tasks.append(tt)

        # 4. 格式化补充结果
        supplement_text = ''
        if supplement_results:
            parts = []
            for key, res in supplement_results.items():
                parts.append(self.data_secretary.format_result(res))
            supplement_text = "## 秘书补充分析（缺口驱动）\n\n" + '\n\n'.join(parts)

        # 5. 注入 evidence_pack
        evidence_pack['gap_report'] = gaps
        evidence_pack['gap_report_text'] = gap_text
        if supplement_text:
            existing = evidence_pack.get('secretary_brief_text', '')
            evidence_pack['secretary_brief_text'] = existing + '\n\n' + supplement_text

        # 更新 secretary_results
        existing_results = evidence_pack.get('secretary_results', {})
        existing_results['gap_supplement'] = supplement_results
        evidence_pack['secretary_results'] = existing_results

        logger.info(
            f"[SecretaryOrch] Gap analysis: {len(gaps)} gaps, "
            f"{len(supplement_results)} supplemental tasks executed"
        )
        return evidence_pack

    # ══════════════════════════════════════════════════════════
    # 专家主动任务
    # ══════════════════════════════════════════════════════════

    def execute_expert_tasks(
        self,
        task_requests: List[Dict[str, Any]],
        evidence_pack: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        执行专家主动下发的数据任务（Solver模式）。

        与旧版区别：
          - 优先使用 Solver 解析问题语义并定制计算
          - 如果无法回答，明确说明原因而非回显无关指标
          - 每个回答标注 answered=True/False
        """
        if not task_requests:
            return evidence_pack

        logger.info(f"[SecretaryOrch] Executing {len(task_requests)} expert-initiated tasks (Solver mode)")

        results = []
        answered_count = 0

        for req in task_requests:
            task_type = req.get('task_type', 'custom')
            params = req.get('params', {})
            expert_id = req.get('expert_id', '?')
            question = req.get('question', '')

            # 优先让 Solver 尝试回答
            if question:
                result = self.solver.solve(question, task_type, params)
            else:
                # 没有问题文本，退回标准任务
                market_task_types = {'pricing_position', 'event_reaction', 'behavior_quality', 'expectation_gap'}
                if task_type in market_task_types:
                    if task_type == 'event_reaction':
                        result = self.market_secretary.analyze_event_reaction(**params)
                    elif task_type == 'behavior_quality':
                        result = self.market_secretary.analyze_behavior_quality(**params)
                    elif task_type == 'expectation_gap':
                        result = self.market_secretary.analyze_expectation_gap(**params)
                    else:
                        result = self.market_secretary.analyze_pricing_position()
                    result['task_type'] = task_type
                    result['status'] = 'ok'
                    result['answered'] = True
                else:
                    result = self.data_secretary.execute_task(task_type, params)
                    result['answered'] = result.get('status') == 'ok'

            result['requested_by'] = expert_id
            result['original_question'] = question
            result.setdefault('task_type', task_type)
            results.append(result)

            if result.get('answered'):
                answered_count += 1

        logger.info(
            f"[SecretaryOrch] Expert tasks: {answered_count}/{len(results)} answered"
        )

        # 格式化（带 resolve_level 标签）
        _LEVEL_ICON = {
            'EXACT': '🎯 [EXACT]',
            'PROXY': '🔶 [PROXY]',
            'REFRAMED': '🔄 [REFRAMED]',
            'FAILED': '❌ [FAILED]',
        }
        _LEVEL_DESC = {
            'EXACT': '精确求解',
            'PROXY': '代理变量/近似求解',
            'REFRAMED': '问题重构，方向性回答',
            'FAILED': '无法回答',
        }
        if results:
            lines = ["## 秘书回复专家任务"]
            for res in results:
                expert = res.get('requested_by', '?')
                q = res.get('original_question', '')
                level = res.get('resolve_level', 'EXACT' if res.get('answered') else 'FAILED')
                icon = _LEVEL_ICON.get(level, '❓')
                lines.append(f"\n{icon} **来自 {expert}**: {q}")
                for s in res.get('summary', []):
                    lines.append(f"  - {s}")
                caveats = res.get('caveats', [])
                if caveats:
                    caveat_text = '; '.join(caveats)
                    if level == 'PROXY':
                        lines.append(f"  ⚠️ 误差来源: {caveat_text}")
                    else:
                        lines.append(f"  ⚠️ {caveat_text}")
                if level == 'FAILED':
                    reason = res.get('unanswered_reason', '未知原因')
                    lines.append(f"  💡 未回答原因: {reason}")

            expert_task_text = '\n'.join(lines)

            existing = evidence_pack.get('secretary_brief_text', '')
            evidence_pack['secretary_brief_text'] = existing + '\n\n' + expert_task_text

        # 存储原始结果
        existing_results = evidence_pack.get('secretary_results', {})
        existing_results['expert_tasks'] = results
        evidence_pack['secretary_results'] = existing_results

        return evidence_pack


# ══════════════════════════════════════════════════════════════════
# 便捷工厂函数
# ══════════════════════════════════════════════════════════════════

def create_orchestrator(
    panel_df: pd.DataFrame,
    asof_date,
    code: str,
    evidence_pack: Dict[str, Any],
) -> SecretaryOrchestrator:
    """
    从 evidence_pack 中提取必要上下文，创建 SecretaryOrchestrator。
    """
    industry_context = evidence_pack.get('industry_context', {})

    # 尝试加载基准指数数据
    benchmark_df = _load_benchmark(asof_date)

    return SecretaryOrchestrator(
        panel_df=panel_df,
        asof_date=asof_date,
        code=code,
        industry_context=industry_context,
        benchmark_df=benchmark_df,
    )


def _load_benchmark(asof_date) -> Optional[pd.DataFrame]:
    """尝试加载沪深300日线作为基准"""
    try:
        import os
        import config
        cache_path = os.path.join(config.DATA_CACHE_DIR, 'industry', 'index_sh_000300.csv')
        if os.path.exists(cache_path):
            df = pd.read_csv(cache_path)
            df['date'] = pd.to_datetime(df['date'])
            return df
    except Exception:
        pass
    return None
