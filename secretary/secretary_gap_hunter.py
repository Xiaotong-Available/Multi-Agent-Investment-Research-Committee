"""
Gap Hunter — 证据缺口识别秘书

职责：
  - 扫描专家当前用了哪些证据
  - 识别关键变量是否被验证
  - 生成结构化的"待验证清单"
  - 为 Data Secretary / Market Secretary 生成可执行任务

不做主观判断，只做结构化缺口检测。
"""
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


# ── 关键变量检查清单 ─────────────────────────────────────────
# 每条规则：如果专家提到某类叙事，就检查对应的数据是否已被验证
VERIFICATION_RULES = [
    {
        'id': 'VR01',
        'trigger_keywords': ['并购', '重组', '蛇吞象', '收购', '并表'],
        'required_checks': [
            {'task': 'leverage', 'desc': '并购前后资产负债率变化'},
            {'task': 'growth', 'desc': '扣非净利润 vs 报表净利润差异（剥离并表影响）'},
            {'task': 'custom', 'params': {'field': 'currentRatio', 'quarters': 8}, 'desc': '流动比率趋势'},
        ],
        'label': '并购/重组验证',
    },
    {
        'id': 'VR02',
        'trigger_keywords': ['高增长', '暴增', '业绩预告', '预增', '翻倍', 'CAGR'],
        'required_checks': [
            {'task': 'growth', 'desc': '增速加速/减速趋势'},
            {'task': 'growth', 'desc': '扣非增速 vs 报表增速差异'},
            {'task': 'profitability', 'desc': 'CFO/净利润 > 1 验证利润现金含量'},
            {'task': 'expectation_gap', 'desc': '价格是否已提前反映增长预期'},
        ],
        'label': '高增长验证',
    },
    {
        'id': 'VR03',
        'trigger_keywords': ['高估值', '估值高', 'PE高', '贵', '泡沫', '透支'],
        'required_checks': [
            {'task': 'valuation', 'desc': 'PE/PB 历史分位和带宽'},
            {'task': 'pricing_position', 'desc': '估值扩张还是收缩方向'},
            {'task': 'peer_ranking', 'desc': '同行估值排位'},
        ],
        'label': '高估值验证',
    },
    {
        'id': 'VR04',
        'trigger_keywords': ['低估', '安全边际', '便宜', '被低估', '价值'],
        'required_checks': [
            {'task': 'valuation', 'desc': 'PE/PB 历史分位确认'},
            {'task': 'profitability', 'desc': 'ROE 趋势（排除价值陷阱）'},
            {'task': 'leverage', 'desc': '财务健康度'},
            {'task': 'behavior_quality', 'desc': '市场是否已开始定价反转'},
        ],
        'label': '低估值验证',
    },
    {
        'id': 'VR05',
        'trigger_keywords': ['杠杆', '负债', '债务', '资产负债率', '偿债'],
        'required_checks': [
            {'task': 'leverage', 'desc': '杠杆率趋势和偿债指标'},
            {'task': 'profitability', 'desc': 'CFO 覆盖能力'},
        ],
        'label': '杠杆风险验证',
    },
    {
        'id': 'VR06',
        'trigger_keywords': ['周期', '景气', '底部', '顶部', '反转', '拐点'],
        'required_checks': [
            {'task': 'growth', 'desc': '盈利增速趋势（加速/减速）'},
            {'task': 'profitability', 'desc': '毛利率/净利率 是否触底'},
            {'task': 'price_position', 'desc': '价格相对均线位置'},
            {'task': 'expectation_gap', 'desc': '价格是否已提前定价周期反转'},
        ],
        'label': '周期判断验证',
    },
    {
        'id': 'VR07',
        'trigger_keywords': ['护城河', '竞争力', '壁垒', '品牌', '垄断'],
        'required_checks': [
            {'task': 'profitability', 'desc': 'ROE/毛利率长期稳定性'},
            {'task': 'peer_ranking', 'desc': '盈利能力同行排位'},
        ],
        'label': '护城河验证',
    },
]


class GapHunter:
    """
    证据缺口猎手（v2）。

    两层检测：
      1. 关键词触发规则（原有）
      2. 数据驱动冲突检测（新增）— 检查实际计算结果中的异常和矛盾

    用法：
        hunter = GapHunter()
        gaps = hunter.scan(expert_opinions, already_computed,
                           quality_report=..., secretary_results=...)
        text = hunter.format_gaps(gaps)
    """

    def scan(
        self,
        expert_opinions: Dict[str, Dict],
        already_computed: Optional[List[str]] = None,
        quality_report: Optional[Dict] = None,
        secretary_results: Optional[Dict] = None,
    ) -> List[Dict[str, Any]]:
        """
        扫描专家意见 + 数据结果，识别证据缺口。

        Args:
            expert_opinions:   {expert_id: opinion_dict}
            already_computed:  已经完成的计算任务列表
            quality_report:    数据质量守门员报告
            secretary_results: 秘书计算结果

        Returns:
            证据缺口列表
        """
        already_computed = set(already_computed or [])

        # ── 第一层：关键词触发规则 ──────────────────────
        all_text = self._collect_expert_text(expert_opinions)

        gaps = []
        for rule in VERIFICATION_RULES:
            triggered_by = []
            for kw in rule['trigger_keywords']:
                if kw in all_text:
                    triggered_by.append(kw)

            if not triggered_by:
                continue

            missing = []
            for check in rule['required_checks']:
                task = check['task']
                if task not in already_computed:
                    missing.append(check)

            if not missing:
                continue

            experts_mentioning = self._which_experts_mention(expert_opinions, rule['trigger_keywords'])
            if len(experts_mentioning) >= 3:
                priority = 'high'
            elif len(experts_mentioning) >= 2:
                priority = 'medium'
            else:
                priority = 'low'

            gaps.append({
                'rule_id': rule['id'],
                'label': rule['label'],
                'triggered_by': triggered_by[:3],
                'experts_mentioning': experts_mentioning,
                'missing_checks': missing,
                'priority': priority,
            })

        # ── 第二层：数据驱动冲突检测 ──────────────────
        if quality_report or secretary_results:
            data_gaps = self._scan_data_conflicts(
                expert_opinions, quality_report or {}, secretary_results or {},
            )
            gaps.extend(data_gaps)

        # 按优先级排序
        priority_order = {'high': 0, 'medium': 1, 'low': 2}
        gaps.sort(key=lambda g: priority_order.get(g['priority'], 9))

        logger.info(f"[GapHunter] Found {len(gaps)} evidence gaps from {len(expert_opinions)} experts")
        return gaps

    def generate_tasks_for_secretaries(
        self,
        gaps: List[Dict],
    ) -> Dict[str, List[Dict]]:
        """
        将缺口转化为 Data Secretary / Market Secretary 可执行的任务。

        Returns:
            {
                'data_secretary': [{'task_type': ..., 'params': {}, 'reason': ...}],
                'market_secretary': [{'task_type': ..., 'params': {}, 'reason': ...}],
            }
        """
        data_tasks = []
        market_tasks = []
        seen_tasks = set()

        market_task_types = {'pricing_position', 'event_reaction', 'behavior_quality', 'expectation_gap'}

        for gap in gaps:
            for check in gap.get('missing_checks', []):
                task_type = check['task']
                task_key = f"{task_type}:{check.get('desc', '')}"
                if task_key in seen_tasks:
                    continue
                seen_tasks.add(task_key)

                entry = {
                    'task_type': task_type,
                    'params': check.get('params', {}),
                    'reason': f"{gap['label']} → {check['desc']}",
                    'priority': gap['priority'],
                }
                if task_type in market_task_types:
                    market_tasks.append(entry)
                else:
                    data_tasks.append(entry)

        return {
            'data_secretary': data_tasks,
            'market_secretary': market_tasks,
        }

    def format_gaps(self, gaps: List[Dict]) -> str:
        """格式化缺口报告"""
        if not gaps:
            return "未发现显著证据缺口。"

        lines = ["## 证据缺口分析（Gap Hunter）", ""]
        for g in gaps:
            icon = '🔴' if g['priority'] == 'high' else '🟡' if g['priority'] == 'medium' else '⚪'
            lines.append(f"{icon} **{g['label']}** [{g['rule_id']}] (触发词: {', '.join(g['triggered_by'])})")
            experts = g.get('experts_mentioning', [])
            if experts:
                lines.append(f"   提及专家: {', '.join(experts)}")
            for check in g['missing_checks']:
                lines.append(f"   - 待验证: {check['desc']} (→ {check['task']})")
            lines.append("")
        return '\n'.join(lines)

    # ── 数据驱动冲突检测 ──────────────────────────────────────

    def _scan_data_conflicts(
        self,
        expert_opinions: Dict[str, Dict],
        quality_report: Dict,
        secretary_results: Dict,
    ) -> List[Dict[str, Any]]:
        """
        检查实际计算结果中的数据冲突和异常。

        检测项：
          DC01: 质量守门员暂停字段 → 但专家仍在引用
          DC02: PE 口径可能失真（非经常性损益扰动 + 并表）
          DC03: 叙事-数据矛盾（专家说高增长但数据显示负增长等）
          DC04: 估值-盈利脱钩（价格涨但盈利跌，或反之）
          DC05: 数据断点未被专家识别
        """
        gaps = []
        alerts = quality_report.get('alerts', [])
        suspended = quality_report.get('suspended_fields', set())
        data_results = secretary_results.get('data', {})
        market_results = secretary_results.get('market', {})

        # DC01: 暂停字段但专家仍在引用
        if suspended:
            all_text = self._collect_expert_text(expert_opinions)
            field_display = {
                'roeAvg': 'ROE', 'leverage': '资产负债率', 'liabilityToAsset': '负债率',
                'gpMargin': '毛利率', 'npMargin': '净利率', 'peTTM': 'PE',
            }
            cited_suspended = []
            for field in suspended:
                display = field_display.get(field, field)
                if display.lower() in all_text.lower() or field in all_text:
                    cited_suspended.append(display)
            if cited_suspended:
                gaps.append({
                    'rule_id': 'DC01',
                    'label': '专家引用了不可信数据',
                    'triggered_by': cited_suspended,
                    'experts_mentioning': list(expert_opinions.keys()),
                    'missing_checks': [{
                        'task': 'custom',
                        'desc': f'字段 {", ".join(cited_suspended)} 已被质量守门员暂停，专家判断中引用了这些数据，结论可能基于错误前提',
                    }],
                    'priority': 'high',
                })

        # DC02: PE 口径失真检测
        val_result = data_results.get('valuation', {})
        growth_result = data_results.get('growth', {})
        if val_result.get('status') == 'ok' and growth_result.get('status') == 'ok':
            pe_now = val_result.get('data', {}).get('pe_now')
            val_data = val_result.get('data', {})
            growth_data = growth_result.get('data', {})

            yoy_ni_series = growth_data.get('yoy_ni_series', [])
            yoy_pni_series = growth_data.get('yoy_pni_series', [])

            if pe_now and yoy_ni_series and yoy_pni_series:
                latest_ni = next((v for v in reversed(yoy_ni_series) if v is not None), None)
                latest_pni = next((v for v in reversed(yoy_pni_series) if v is not None), None)
                if latest_ni is not None and latest_pni is not None:
                    gap_pp = abs(latest_ni - latest_pni)
                    if gap_pp > 30:
                        gaps.append({
                            'rule_id': 'DC02',
                            'label': 'PE口径可能严重失真',
                            'triggered_by': [f'扣非增速差距{gap_pp:.0f}pp'],
                            'experts_mentioning': list(expert_opinions.keys()),
                            'missing_checks': [{
                                'task': 'valuation',
                                'desc': (
                                    f'TTM PE={pe_now:.1f}x 基于报表利润，但报表增速({latest_ni:.1f}%) '
                                    f'与扣非增速({latest_pni:.1f}%) 差距 {gap_pp:.0f}pp。'
                                    f'PE可能因负商誉/一次性收入而严重低估或高估。'
                                    f'建议计算基于扣非利润的调整PE。'
                                ),
                            }],
                            'priority': 'high',
                        })

        # DC03: 叙事-数据矛盾
        if growth_result.get('status') == 'ok':
            growth_data = growth_result.get('data', {})
            yoy_ni = growth_data.get('yoy_ni_series', [])
            latest_growth = next((v for v in reversed(yoy_ni) if v is not None), None)

            if latest_growth is not None:
                all_text = self._collect_expert_text(expert_opinions)
                # 专家说"高增长"但数据是负增长
                growth_positive_kw = ['高增长', '快速增长', '强劲增长', '增速加快', '业绩爆发']
                if any(kw in all_text for kw in growth_positive_kw) and latest_growth < 0:
                    gaps.append({
                        'rule_id': 'DC03',
                        'label': '叙事与数据矛盾：专家称高增长但实际增速为负',
                        'triggered_by': ['叙事-数据冲突'],
                        'experts_mentioning': self._which_experts_mention(expert_opinions, growth_positive_kw),
                        'missing_checks': [{
                            'task': 'growth',
                            'desc': f'最新净利增速 {latest_growth:.1f}%，与专家"高增长"叙事矛盾。需确认增速口径（累计/单季/并表前后）。',
                        }],
                        'priority': 'high',
                    })

        # DC04: 估值-盈利脱钩
        exp_gap = market_results.get('expectation_gap', {})
        if isinstance(exp_gap, dict) and exp_gap.get('status') == 'ok':
            exp_data = exp_gap.get('data', {})
            price_chg = exp_data.get('price_change_120d')
            pe_chg = exp_data.get('pe_change_120d')
            eps_growth = exp_data.get('latest_earnings_growth')

            if price_chg is not None and pe_chg is not None and eps_growth is not None:
                # 价格涨幅大 + 盈利负增长 + 估值扩张驱动 → 严重脱钩
                if price_chg > 30 and eps_growth < 0 and pe_chg > 50:
                    gaps.append({
                        'rule_id': 'DC04',
                        'label': '估值-盈利严重脱钩',
                        'triggered_by': [f'120日涨{price_chg:.0f}%但盈利{eps_growth:.0f}%'],
                        'experts_mentioning': list(expert_opinions.keys()),
                        'missing_checks': [{
                            'task': 'valuation',
                            'desc': (
                                f'近120日股价涨 {price_chg:.0f}%，但盈利增速 {eps_growth:.0f}%，'
                                f'估值扩张 {pe_chg:.0f}%。'
                                f'当前价格可能完全由预期驱动而非基本面支撑。'
                                f'需要评估：预期是否合理？什么条件下预期会落空？'
                            ),
                        }],
                        'priority': 'high',
                    })

        # DC05: 数据断点
        breakpoint_alerts = [a for a in alerts if a.get('check') in ('breakpoint', 'merger_breakpoint')]
        if breakpoint_alerts:
            all_text = self._collect_expert_text(expert_opinions)
            # 如果专家没有提到并表/断点问题
            breakpoint_acknowledged = any(
                kw in all_text for kw in ['并表', '口径不连续', '断点', '不可比']
            )
            if not breakpoint_acknowledged:
                fields = [a.get('field', '?') for a in breakpoint_alerts]
                gaps.append({
                    'rule_id': 'DC05',
                    'label': '数据断点未被专家识别',
                    'triggered_by': fields,
                    'experts_mentioning': [],
                    'missing_checks': [{
                        'task': 'custom',
                        'desc': (
                            f'字段 {", ".join(fields)} 存在数据断点（疑似并表/重组），'
                            f'但没有专家在分析中提到口径不连续问题。'
                            f'断点前后的趋势分析（增速、ROE等）可能失真。'
                        ),
                    }],
                    'priority': 'high',
                })

        return gaps

    # ── 内部方法 ──────────────────────────────────────────────

    def _collect_expert_text(self, opinions: Dict[str, Dict]) -> str:
        """将所有专家意见合并为一个文本串，用于关键词匹配"""
        parts = []
        for eid, op in opinions.items():
            parts.append(op.get('thesis', ''))
            parts.append(str(op.get('evidence_cited', '')))
            # debate_response
            dr = op.get('debate_response', {})
            if isinstance(dr, dict):
                parts.append(dr.get('key_insight', ''))
                for g in dr.get('evidence_gaps', []):
                    parts.append(str(g))
                for a in dr.get('dispute_answers', []):
                    if isinstance(a, dict):
                        parts.append(a.get('answer', ''))
                        parts.append(a.get('evidence', ''))
            # unknowns
            for u in op.get('unknowns', []):
                parts.append(str(u))
            # primary_failure_path
            parts.append(op.get('primary_failure_path', ''))
        return ' '.join(parts)

    def _which_experts_mention(self, opinions: Dict[str, Dict], keywords: List[str]) -> List[str]:
        """找出哪些专家提到了关键词"""
        result = []
        for eid, op in opinions.items():
            text = ' '.join([
                op.get('thesis', ''),
                str(op.get('evidence_cited', '')),
                op.get('primary_failure_path', ''),
            ])
            if any(kw in text for kw in keywords):
                result.append(eid)
        return result
