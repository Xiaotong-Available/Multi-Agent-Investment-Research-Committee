"""
PolicyRouter — 运行模式自动选择

根据案例复杂度、历史记忆、数据可用性自动选择运行模式：
  Mode 1: single    — 单分析师 + GapHunter + DataSecretary（信息稀薄/初筛/简单标的）
  Mode 2: dual      — 双辩模式：Bull + Bear + Moderator（高争议/正反逻辑明显）
  Mode 3: committee — 完整委员会 4-5 专家 + 全研究支持层（高价值/并购/重组/重大分歧）

决策依据：
  - 案例标签（并购/重组/转型 → committee）
  - 数据质量（数据太差 → single，避免放大噪声）
  - 历史策略记忆
  - 研究简报信息量
"""
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


# 运行模式定义
MODE_SINGLE = 'single'
MODE_DUAL = 'dual'
MODE_COMMITTEE = 'committee'


class PolicyRouter:
    """
    运行模式路由器。

    用法：
        router = PolicyRouter(case_tags, evidence_pack, memory_context)
        mode = router.decide()
        # mode = 'single' | 'dual' | 'committee'
        config = router.get_mode_config()
    """

    def __init__(
        self,
        case_tags: List[str],
        evidence_pack: Optional[Dict[str, Any]] = None,
        memory_policies: Optional[List[Dict]] = None,
        force_mode: Optional[str] = None,
    ):
        self.case_tags = set(case_tags)
        self.evidence_pack = evidence_pack or {}
        self.memory_policies = memory_policies or []
        self.force_mode = force_mode
        self._decision_log: List[str] = []

    def decide(self) -> str:
        """
        决定运行模式，返回 'single' / 'dual' / 'committee'。
        """
        if self.force_mode:
            self._decision_log.append(f'强制模式: {self.force_mode}')
            return self.force_mode

        score = self._compute_complexity_score()

        if score >= 7:
            mode = MODE_COMMITTEE
            self._decision_log.append(f'复杂度={score} ≥7 → 完整委员会模式')
        elif score >= 4:
            mode = MODE_DUAL
            self._decision_log.append(f'复杂度={score} ∈[4,7) → 双辩模式')
        else:
            mode = MODE_SINGLE
            self._decision_log.append(f'复杂度={score} <4 → 单分析师模式')

        logger.info(f"[PolicyRouter] mode={mode} (complexity={score})")
        return mode

    def get_mode_config(self, mode: Optional[str] = None) -> Dict[str, Any]:
        """获取指定模式的运行配置"""
        mode = mode or self.decide()

        configs = {
            MODE_SINGLE: {
                'mode': MODE_SINGLE,
                'n_research_experts': 1,
                'expert_styles': ['lead_analyst'],
                'enable_debate': False,
                'debate_rounds': 0,
                'enable_secretary': True,
                'enable_gap_hunter': True,
                'enable_research_agent': True,
                'enable_belief_update': True,
                'enable_meta_eval': True,
            },
            MODE_DUAL: {
                'mode': MODE_DUAL,
                'n_research_experts': 2,
                'expert_styles': ['bull_framework', 'bear_framework'],
                'enable_debate': True,
                'debate_rounds': 2,
                'enable_secretary': True,
                'enable_gap_hunter': True,
                'enable_research_agent': True,
                'enable_belief_update': True,
                'enable_meta_eval': True,
            },
            MODE_COMMITTEE: {
                'mode': MODE_COMMITTEE,
                'n_research_experts': 5,
                'expert_styles': None,  # 使用默认全量专家
                'enable_debate': True,
                'debate_rounds': 2,
                'enable_secretary': True,
                'enable_gap_hunter': True,
                'enable_research_agent': True,
                'enable_belief_update': True,
                'enable_meta_eval': True,
            },
        }

        config = configs.get(mode, configs[MODE_COMMITTEE])

        # 应用记忆策略覆盖
        for policy in self.memory_policies:
            action = policy.get('action', '')
            if 'reduce_expert' in policy.get('policy_id', '') or '减少专家' in action:
                if config['n_research_experts'] > 3:
                    config['n_research_experts'] = 3
                    self._decision_log.append(f'记忆策略: 减少专家至3人')
            if 'enhance_debate' in policy.get('policy_id', '') or '增加辩论' in action:
                config['debate_rounds'] = min(config['debate_rounds'] + 1, 3)
                self._decision_log.append(f'记忆策略: 辩论轮次+1')

        return config

    def get_decision_log(self) -> List[str]:
        return self._decision_log

    # ── 内部计算 ──────────────────────────────────────────────

    def _compute_complexity_score(self) -> int:
        """计算案例复杂度（0-10），决定运行模式"""
        score = 0

        # 标签驱动
        high_complexity_tags = {
            'merger', 'acquisition', '并购', '重组', 'restructuring',
            'transformation', '转型', 'ipo', 'spin_off', '分拆',
        }
        medium_complexity_tags = {
            'high_valuation', '高估值', 'cyclical', '周期',
            'financial', '金融', 'tech', '科技', 'controversial', '争议',
        }
        low_complexity_tags = {
            'screening', '初筛', 'simple', '简单',
            'etf', 'index', '指数',
        }

        if self.case_tags & high_complexity_tags:
            score += 4
            self._decision_log.append(f'高复杂度标签: {self.case_tags & high_complexity_tags}')
        if self.case_tags & medium_complexity_tags:
            score += 2
            self._decision_log.append(f'中复杂度标签: {self.case_tags & medium_complexity_tags}')
        if self.case_tags & low_complexity_tags:
            score -= 2
            self._decision_log.append(f'低复杂度标签: {self.case_tags & low_complexity_tags}')

        # 数据质量驱动
        quality_report = self.evidence_pack.get('data_quality_report', {})
        n_alerts = len(quality_report.get('alerts', []))
        n_suspended = len(quality_report.get('suspended_fields', set()))
        if n_suspended >= 3:
            # 数据太差 → 降低复杂度（避免放大噪声）
            score -= 1
            self._decision_log.append(f'{n_suspended}个字段被暂停，降低复杂度（避免噪声放大）')
        elif n_alerts >= 5:
            score += 1
            self._decision_log.append(f'{n_alerts}个质量警报，需要更多专家交叉验证')

        # 研究简报信息量
        brief = self.evidence_pack.get('research_brief', {})
        if isinstance(brief, dict):
            n_sections = len(brief.get('sections', {}))
            total_results = brief.get('total_raw_results', 0)
            if total_results > 15:
                score += 1
                self._decision_log.append(f'研究简报丰富({total_results}条结果)，值得深入')
            elif total_results < 3:
                score -= 1
                self._decision_log.append(f'研究简报稀薄({total_results}条结果)，信息不足')

        # 记忆策略驱动
        for policy in self.memory_policies:
            pid = policy.get('policy_id', '')
            if 'raise' in pid or '提高' in policy.get('action', ''):
                score += 1
                self._decision_log.append(f'记忆策略 {pid} 提升复杂度')

        return max(0, min(10, score))


def auto_tag_case(
    evidence_pack: Dict[str, Any],
    code: str = '',
) -> List[str]:
    """
    根据 evidence_pack 自动为案例打标签。

    供 Pipeline 在 INIT 阶段调用。
    """
    tags = []

    # 从公司画像和研究简报提取
    brief_text = evidence_pack.get('research_brief_text', '')
    secretary_text = evidence_pack.get('secretary_brief_text', '')
    profile_text = evidence_pack.get('company_profile_text', '')
    all_text = (brief_text + secretary_text + profile_text).lower()

    # 并购/重组
    if any(kw in all_text for kw in ['并购', '重组', '收购', '合并', '蛇吞象', '并表']):
        tags.append('merger')
    # 高估值
    market_results = evidence_pack.get('secretary_results', {}).get('market', {})
    exp_gap = market_results.get('expectation_gap', {})
    pe_change = exp_gap.get('pe_change_pct')
    if pe_change is not None and pe_change > 0.5:
        tags.append('high_valuation')
    # 也从文本中检测
    if any(kw in all_text for kw in ['高估值', '泡沫', '透支', '估值扩张']):
        if 'high_valuation' not in tags:
            tags.append('high_valuation')

    # 周期
    if any(kw in all_text for kw in ['周期', '景气', '产能过剩', '库存周期']):
        tags.append('cyclical')

    # 金融
    if any(kw in all_text for kw in ['银行', '保险', '券商', '金融', '信托']):
        tags.append('financial')

    # 转型
    if any(kw in all_text for kw in ['转型', '战略调整', '新业务', '第二曲线']):
        tags.append('transformation')

    # 科技/成长
    if any(kw in all_text for kw in ['科技', '芯片', '半导体', 'ai', '人工智能', '新能源']):
        tags.append('tech')

    # 争议
    quality_report = evidence_pack.get('data_quality_report', {})
    if len(quality_report.get('suspended_fields', set())) >= 2:
        tags.append('data_quality_issue')

    # 从行业信息提取
    industry = evidence_pack.get('company_info', {}).get('industry', '')
    if industry:
        tags.append(f'industry:{industry}')

    return tags
