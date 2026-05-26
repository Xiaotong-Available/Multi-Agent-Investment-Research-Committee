"""
Integrity Gate — 专家输出完整性校验

在专家输出进入最终报告前，强制校验关键字段：
  - thesis / reason 非空
  - evidence_for 至少1条
  - change_conditions 非空
  - scenario_review 已填写（当推演层存在时）
  - flip_conditions 非空
  - confidence 在合理范围

校验失败时：
  1. 如果有 LLM 客户端，尝试 retry（最多1次）
  2. 否则在输出上标注 _integrity_flags，供报告层展示

用法：
    from integrity_gate import IntegrityGate
    gate = IntegrityGate(has_inference=True)
    opinion, flags = gate.check(opinion)
    # 或批量：
    opinions, all_flags = gate.check_all(opinions_dict, llm_client, agents_map, evidence_pack)
"""
import logging
from typing import Dict, Any, List, Tuple, Optional

logger = logging.getLogger(__name__)


# ── 完整性规则定义 ──────────────────────────────────────────────

REQUIRED_FIELDS = [
    # (字段路径, 人类可读名称, 严重等级 'critical'|'warning')
    ('thesis',             '核心论点',       'critical'),
    ('decision',           '决策',           'critical'),
    ('confidence',         '置信度',         'critical'),
    ('evidence_for',       '支持证据',       'critical'),
    ('evidence_against',   '反对证据',       'warning'),
    ('flip_conditions',    '改票条件',       'critical'),
    ('change_conditions',  '条件化变更路径', 'warning'),
    ('primary_failure_path', '主要失败路径', 'warning'),
    ('core_assumptions',   '核心前提',       'warning'),
]

SCENARIO_REVIEW_FIELDS = [
    ('most_agreed_scenario',  '最认同路径',   'critical'),
    ('agree_reason',          '认同理由',     'critical'),
    ('most_disagreed_scenario', '最不认同路径', 'critical'),
    ('disagree_reason',       '不认同理由',   'critical'),
    ('key_branch_variable',   '关键分叉变量', 'warning'),
    ('probability_adjust_trigger', '概率调整触发', 'warning'),
]


class IntegrityGate:
    """专家输出完整性校验门"""

    def __init__(self, has_inference: bool = False):
        """
        Args:
            has_inference: 是否存在推演层输出（若是，则 scenario_review 为必填）
        """
        self.has_inference = has_inference

    def check(self, opinion: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
        """
        校验单个专家输出的完整性。

        Returns:
            (opinion_with_flags, flags_list)
            flags_list: [{'field': ..., 'level': 'critical'|'warning', 'message': ...}]
        """
        flags: List[Dict[str, str]] = []
        agent_id = opinion.get('agent', '?')

        # 1. 基础字段校验
        for field, label, level in REQUIRED_FIELDS:
            val = opinion.get(field)
            if self._is_empty(val):
                flags.append({
                    'field': field,
                    'level': level,
                    'message': f'{agent_id}: {label}({field})为空',
                })

        # 2. confidence 范围校验
        conf = opinion.get('confidence')
        if conf is not None:
            try:
                conf_f = float(conf)
                if conf_f <= 0 or conf_f > 1:
                    flags.append({
                        'field': 'confidence',
                        'level': 'warning',
                        'message': f'{agent_id}: confidence={conf_f} 超出(0,1]范围',
                    })
            except (ValueError, TypeError):
                flags.append({
                    'field': 'confidence',
                    'level': 'critical',
                    'message': f'{agent_id}: confidence无法解析为数字',
                })

        # 3. evidence_for 数量校验（至少1条含数字的证据）
        ev_for = opinion.get('evidence_for', [])
        if isinstance(ev_for, list) and len(ev_for) > 0:
            has_quant = any(
                any(c.isdigit() for c in str(e))
                for e in ev_for
            )
            if not has_quant:
                flags.append({
                    'field': 'evidence_for',
                    'level': 'warning',
                    'message': f'{agent_id}: evidence_for中无量化数据',
                })

        # 4. scenario_review 校验（仅当推演层存在时）
        if self.has_inference:
            sr = opinion.get('scenario_review', {})
            if not isinstance(sr, dict) or not sr:
                flags.append({
                    'field': 'scenario_review',
                    'level': 'critical',
                    'message': f'{agent_id}: scenario_review完全缺失（推演层已注入）',
                })
            else:
                for field, label, level in SCENARIO_REVIEW_FIELDS:
                    val = sr.get(field)
                    if self._is_empty(val):
                        flags.append({
                            'field': f'scenario_review.{field}',
                            'level': level,
                            'message': f'{agent_id}: {label}({field})为空',
                        })

        # 5. 计算完整性得分
        critical_count = sum(1 for f in flags if f['level'] == 'critical')
        warning_count = sum(1 for f in flags if f['level'] == 'warning')
        total_checks = len(REQUIRED_FIELDS) + (len(SCENARIO_REVIEW_FIELDS) if self.has_inference else 0)
        integrity_score = max(0, 1.0 - critical_count * 0.15 - warning_count * 0.05)

        # 注入标志
        opinion['_integrity_flags'] = flags
        opinion['_integrity_score'] = round(integrity_score, 2)
        opinion['_integrity_pass'] = critical_count == 0

        return opinion, flags

    def check_all(
        self,
        opinions: Dict[str, Dict[str, Any]],
        llm_client=None,
        agents_map: Optional[Dict] = None,
        evidence_pack: Optional[Dict] = None,
        max_retries: int = 1,
    ) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[Dict]]]:
        """
        批量校验所有专家输出。

        对于 critical 不通过的专家，如果有 llm_client + agents_map，则尝试 retry。

        Returns:
            (fixed_opinions, all_flags_by_agent)
        """
        all_flags: Dict[str, List[Dict]] = {}
        fixed_opinions = dict(opinions)

        for agent_id, opinion in opinions.items():
            opinion, flags = self.check(opinion)
            all_flags[agent_id] = flags

            critical_count = sum(1 for f in flags if f['level'] == 'critical')

            if critical_count > 0 and llm_client and agents_map and evidence_pack:
                agent = agents_map.get(agent_id)
                if agent:
                    for attempt in range(max_retries):
                        logger.warning(
                            f"[IntegrityGate] {agent_id}: {critical_count} critical failures, "
                            f"retrying (attempt {attempt+1}/{max_retries})..."
                        )
                        try:
                            ep = evidence_pack.copy()
                            # 在 retry prompt 中加入完整性提醒
                            ep['_integrity_retry'] = True
                            ep['_integrity_failures'] = [
                                f['message'] for f in flags if f['level'] == 'critical'
                            ]
                            new_opinion = agent.analyze(ep, llm_client)
                            new_opinion, new_flags = self.check(new_opinion)
                            new_critical = sum(1 for f in new_flags if f['level'] == 'critical')

                            if new_critical < critical_count:
                                logger.info(
                                    f"[IntegrityGate] {agent_id}: retry improved "
                                    f"({critical_count} → {new_critical} critical)"
                                )
                                fixed_opinions[agent_id] = new_opinion
                                all_flags[agent_id] = new_flags
                                critical_count = new_critical
                            else:
                                logger.warning(
                                    f"[IntegrityGate] {agent_id}: retry did not improve"
                                )
                        except Exception as e:
                            logger.error(
                                f"[IntegrityGate] {agent_id}: retry failed: {e}"
                            )

            fixed_opinions[agent_id] = opinion

        # 汇总统计
        total_critical = sum(
            sum(1 for f in flags if f['level'] == 'critical')
            for flags in all_flags.values()
        )
        total_warning = sum(
            sum(1 for f in flags if f['level'] == 'warning')
            for flags in all_flags.values()
        )
        pass_count = sum(
            1 for aid in fixed_opinions
            if fixed_opinions[aid].get('_integrity_pass', False)
        )
        logger.info(
            f"[IntegrityGate] Summary: {pass_count}/{len(fixed_opinions)} passed, "
            f"{total_critical} critical, {total_warning} warnings"
        )

        return fixed_opinions, all_flags

    def format_report(self, all_flags: Dict[str, List[Dict]]) -> str:
        """格式化完整性报告用于Markdown输出"""
        lines = ["## 专家输出完整性校验（Integrity Gate）\n"]

        any_flag = False
        for agent_id, flags in sorted(all_flags.items()):
            if not flags:
                continue
            any_flag = True
            critical = [f for f in flags if f['level'] == 'critical']
            warning = [f for f in flags if f['level'] == 'warning']

            status = '❌ 不通过' if critical else '⚠️ 部分缺失'
            lines.append(f"**{agent_id}** — {status}")
            for f in critical:
                lines.append(f"  - 🔴 {f['message']}")
            for f in warning:
                lines.append(f"  - 🟡 {f['message']}")
            lines.append('')

        if not any_flag:
            lines.append("✅ 所有专家输出通过完整性校验\n")

        return '\n'.join(lines)

    @staticmethod
    def _is_empty(val) -> bool:
        """判断值是否为"实质性空"：None、空字符串、空列表、空dict"""
        if val is None:
            return True
        if isinstance(val, str) and val.strip() == '':
            return True
        if isinstance(val, (list, dict)) and len(val) == 0:
            return True
        return False
