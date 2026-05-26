"""
Historical Analogy Retriever — 历史相似案例检索

从 case_memory + pattern_memory 中检索与当前案例结构相似的问题。
相似度不只按行业，而是按多维结构标签（杠杆/估值/风格/周期/转型等）计算。

输入：当前案例的结构标签集合
输出：SimilarCase 列表（含相似度评分与匹配解释）
"""
import logging
from typing import Dict, Any, List, Optional, Set

logger = logging.getLogger(__name__)


# ── 结构标签提取器 ────────────────────────────────────────────

def extract_case_tags(evidence_pack: Dict[str, Any]) -> Dict[str, Any]:
    """
    从 evidence_pack 中提取当前案例的多维结构标签。

    返回:
        {
            'industry': str,
            'leverage_state': str,      # 'high' / 'medium' / 'low'
            'valuation_position': str,  # 'high' / 'medium' / 'low'
            'style_tags': List[str],    # ['红利', '中特估', ...]
            'cycle_state': str,         # 'recovery' / 'peak' / 'downturn' / 'trough'
            'transformation': bool,
            'key_variables': List[str],
            'soe': bool,               # 央企/国企
        }
    """
    tags: Dict[str, Any] = {}

    # 行业
    company_info = evidence_pack.get('company_info', {})
    tags['industry'] = company_info.get('industry', company_info.get('行业', ''))

    # A股信号
    ashare_signals = evidence_pack.get('ashare_signals', {})
    style_tags_raw = ashare_signals.get('style_tags', [])
    tags['style_tags'] = [t.get('label', '') for t in style_tags_raw if isinstance(t, dict)]

    # 股息率
    div_signal = ashare_signals.get('dividend_signal', {})
    tags['dividend_yield'] = div_signal.get('dividend_yield_pct', 0)

    # 央企
    company_name = company_info.get('company_name', '')
    tags['soe'] = any(kw in company_name for kw in ['集团', '国', '央', '中国', '华能', '大唐', '华电', '国电'])

    # 杠杆状态（从秘书团数据或PDF）
    secretary_results = evidence_pack.get('secretary_results', {})
    leverage_data = secretary_results.get('data', {}).get('leverage', {})
    debt_ratio = leverage_data.get('asset_liability_ratio')
    pdf_fields = evidence_pack.get('pdf_financial_fields', {})

    if debt_ratio is None:
        dr_val = pdf_fields.get('asset_liability_ratio')
        if dr_val is not None:
            try:
                debt_ratio = float(dr_val)
            except (ValueError, TypeError):
                pass

    if debt_ratio is not None:
        if debt_ratio > 65:
            tags['leverage_state'] = 'high'
        elif debt_ratio > 45:
            tags['leverage_state'] = 'medium'
        else:
            tags['leverage_state'] = 'low'
    else:
        tags['leverage_state'] = 'unknown'

    # 估值分位
    val_data = secretary_results.get('data', {}).get('valuation', {})
    pe_pctl = val_data.get('pe_percentile')
    if pe_pctl is not None:
        if pe_pctl > 0.7:
            tags['valuation_position'] = 'high'
        elif pe_pctl > 0.3:
            tags['valuation_position'] = 'medium'
        else:
            tags['valuation_position'] = 'low'
    else:
        tags['valuation_position'] = 'unknown'

    # 周期状态（从行业机制或增长数据推断）
    growth_data = secretary_results.get('data', {}).get('growth', {})
    growth_summary = growth_data.get('summary', '')
    if any(kw in growth_summary for kw in ['修复', '回升', '改善', '转正']):
        tags['cycle_state'] = 'recovery'
    elif any(kw in growth_summary for kw in ['高增', '景气', '高位']):
        tags['cycle_state'] = 'peak'
    elif any(kw in growth_summary for kw in ['下降', '恶化', '负增长', '下滑']):
        tags['cycle_state'] = 'downturn'
    else:
        tags['cycle_state'] = 'unknown'

    # 转型状态
    industry_mech = ashare_signals.get('industry_mechanism', {})
    tags['transformation'] = any(
        kw in str(evidence_pack.get('research_brief_text', ''))
        for kw in ['转型', '新能源', '新业务', '战略调整']
    )

    # 关键变量
    key_vars = []
    mech = ashare_signals.get('industry_mechanism', {})
    key_vars.extend(mech.get('key_variables', []))
    if tags.get('dividend_yield', 0) > 3:
        key_vars.append('股息率')
    if tags.get('leverage_state') == 'high':
        key_vars.append('杠杆压力')
    if tags.get('transformation'):
        key_vars.append('转型资本开支')
    tags['key_variables'] = key_vars[:8]

    return tags


# ── 核心检索器 ────────────────────────────────────────────────

class HistoricalAnalogyRetriever:
    """
    历史相似案例检索器。

    从三个来源检索：
      1. case_memory（已有案例经验）
      2. pattern_memory（跨案例抽象模式）
      3. seed_analogies（内置种子类比库）
    """

    # 种子类比库（在系统没有历史案例时提供基础推演能力）
    SEED_ANALOGIES = [
        {
            'case_id': 'seed:高股息央企修复_华能国际2022',
            'match_conditions': {
                'style_tags': ['红利', '中特估'],
                'leverage_state': 'high',
                'soe': True,
            },
            'historical_outcome': '煤价下行+中特估政策→PB从0.6x修复至0.9x，持续约8个月。但高杠杆限制了长期ROIC，修复后回归震荡。',
            'key_turning_signals': ['CFO持续改善', '煤价维持低位', '红利风格持续'],
            'failure_signals': ['利息保障倍数恶化', '风格切换至成长', '煤价反弹'],
        },
        {
            'case_id': 'seed:周期修复_宝钢股份2020Q3',
            'match_conditions': {
                'cycle_state': 'recovery',
                'style_tags': ['周期'],
            },
            'historical_outcome': '补库+PPI上行驱动盈利弹性，股价6个月涨40%。但PPI见顶后快速回落。',
            'key_turning_signals': ['PPI持续上行', '产能利用率回升', '库存低位补库'],
            'failure_signals': ['PPI见顶', '需求走弱', '库存累积'],
        },
        {
            'case_id': 'seed:转型叙事_中国神华2021',
            'match_conditions': {
                'transformation': True,
                'soe': True,
                'style_tags': ['红利'],
            },
            'historical_outcome': '从纯煤炭向综合能源转型叙事，短期享受估值溢价。但新能源业务占比仍低，最终回归高股息定价。',
            'key_turning_signals': ['新业务收入占比提升', '分红率维持', '转型项目落地'],
            'failure_signals': ['新业务ROIC低', '旧业务现金流恶化', '分红率下降'],
        },
        {
            'case_id': 'seed:利率下行红利风格_长江电力2023',
            'match_conditions': {
                'style_tags': ['红利', '防守'],
                'valuation_position': 'low',
            },
            'historical_outcome': '10Y国债收益率从2.8%降至2.5%，红利资产获得显著超额。长江电力PB从1.8x升至2.5x。',
            'key_turning_signals': ['国债收益率持续下行', '险资配置红利增加', '市场波动上升'],
            'failure_signals': ['利率反转', '红利拥挤度过高', '市场风格切换'],
        },
    ]

    def __init__(self, case_memory=None, pattern_memory=None):
        """
        Args:
            case_memory: CaseMemoryManager 实例
            pattern_memory: PatternMemoryManager 实例
        """
        self.case_memory = case_memory
        self.pattern_memory = pattern_memory

    # 来源可信度上限 — 防止种子/模式产生虚假高相似度
    _SOURCE_CAPS = {
        'case_memory': 0.90,   # 真实历史案例，最高可信
        'pattern_memory': 0.80, # 抽象模式，稍有折扣
        'seed': 0.70,           # 手工种子，上限最低
    }

    def retrieve(
        self,
        case_tags: Dict[str, Any],
        top_k: int = 3,
        current_case_id: str = '',
    ) -> List[Dict[str, Any]]:
        """
        检索与当前案例最相似的历史案例/模式。

        Args:
            case_tags: extract_case_tags() 的输出
            top_k: 返回最多几条
            current_case_id: 当前案例ID，用于排除自引用

        Returns:
            List[SimilarCase-like dicts]
        """
        candidates = []

        # 来源1：从 case_memory 检索
        candidates.extend(self._from_case_memory(case_tags, current_case_id))

        # 来源2：从 pattern_memory 检索
        candidates.extend(self._from_pattern_memory(case_tags))

        # 来源3：种子类比库（仅当其他来源不足时作为兜底）
        candidates.extend(self._from_seeds(case_tags))

        # 去重（按 case_id）
        seen = set()
        unique = []
        for c in candidates:
            cid = c.get('case_id', '')
            if cid not in seen:
                seen.add(cid)
                unique.append(c)

        # 应用来源可信度上限
        for c in unique:
            source = c.get('source', 'seed')
            cap = self._SOURCE_CAPS.get(source, 0.70)
            raw_sim = c.get('similarity_score', 0)
            capped = min(raw_sim, cap)
            if capped != raw_sim:
                logger.debug(
                    f"[Retriever] {c.get('case_id','?')}: sim {raw_sim:.2f} → {capped:.2f} (capped by {source})"
                )
            c['similarity_score'] = round(capped, 3)
            c['similarity_raw'] = round(raw_sim, 3)

        # 按 similarity_score 排序
        unique.sort(key=lambda x: x.get('similarity_score', 0), reverse=True)
        return unique[:top_k]

    # ── 来源1: case_memory ────────────────────────────────────

    def _from_case_memory(self, case_tags: Dict[str, Any], current_case_id: str = '') -> List[Dict[str, Any]]:
        if not self.case_memory:
            return []

        # 构造搜索标签
        search_tags = []
        industry = case_tags.get('industry', '')
        if industry:
            search_tags.append(f'industry:{industry}')
        if case_tags.get('soe'):
            search_tags.append('央企')
        for st in case_tags.get('style_tags', []):
            search_tags.append(st)
        leverage = case_tags.get('leverage_state', '')
        if leverage == 'high':
            search_tags.append('financial')
        if case_tags.get('transformation'):
            search_tags.append('transformation')
        cycle = case_tags.get('cycle_state', '')
        if cycle:
            search_tags.append('cyclical')

        if not search_tags:
            return []

        cases = self.case_memory.recall(tags=search_tags, top_k=5)
        results = []
        for c in cases:
            # 排除自引用：跳过当前案例自身
            cid = c.get('case_id', '')
            if current_case_id and cid == current_case_id:
                logger.debug(f"[Retriever] Skipping self-reference: {cid}")
                continue

            # 计算多维匹配
            c_tags = set(c.get('tags', []))
            st_set = set(search_tags)
            matched_dims = list(st_set & c_tags)
            sim = len(matched_dims) / max(len(st_set), 1)

            # 从案例中提取 outcome
            outcome_parts = []
            action = c.get('final_action', '')
            if action:
                outcome_parts.append(f'最终决策: {action}')
            score = c.get('process_score', 0)
            outcome_parts.append(f'过程分: {score:.0%}')
            lessons = c.get('lessons', [])
            if lessons:
                outcome_parts.append(lessons[0][:80])

            results.append({
                'case_id': c.get('case_id', '?'),
                'similarity_score': sim,
                'matched_dimensions': matched_dims,
                'historical_outcome': '; '.join(outcome_parts),
                'key_turning_signals': [],
                'failure_signals': [f['question'][:60] for f in c.get('core_disputes', [])[:2]],
                'source': 'case_memory',
            })

        return results

    # ── 来源2: pattern_memory ─────────────────────────────────

    def _from_pattern_memory(self, case_tags: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not self.pattern_memory:
            return []

        signals = case_tags.get('style_tags', []) + case_tags.get('key_variables', [])
        if case_tags.get('leverage_state') == 'high':
            signals.append('高杠杆')
        if case_tags.get('soe'):
            signals.append('央企属性')
        if case_tags.get('transformation'):
            signals.append('转型')

        patterns = self.pattern_memory.search(
            signals=signals,
            tags=signals,
            top_k=3,
        )

        results = []
        for p in patterns:
            # 计算匹配维度
            p_signals = set(p.get('common_signals', []))
            signal_set = set(signals)
            matched = []
            for s in signal_set:
                for ps in p_signals:
                    if s in ps or ps in s:
                        matched.append(ps)
                        break
            sim = len(matched) / max(len(signal_set), 1)

            results.append({
                'case_id': f"pattern:{p.get('pattern_id', '?')}",
                'similarity_score': sim,  # 不再人为加权，由 _SOURCE_CAPS 控制上限
                'matched_dimensions': matched[:6],
                'historical_outcome': p.get('pattern_summary', ''),
                'key_turning_signals': p.get('key_branch_variables', [])[:3],
                'failure_signals': [],
                'source': 'pattern_memory',
            })

        return results

    # ── 来源3: 种子类比 ──────────────────────────────────────

    def _from_seeds(self, case_tags: Dict[str, Any]) -> List[Dict[str, Any]]:
        results = []
        for seed in self.SEED_ANALOGIES:
            conds = seed.get('match_conditions', {})
            matched = []
            total_dims = 0

            # 风格标签匹配
            required_styles = conds.get('style_tags', [])
            if required_styles:
                total_dims += len(required_styles)
                current_styles = set(case_tags.get('style_tags', []))
                for rs in required_styles:
                    if rs in current_styles:
                        matched.append(rs)

            # 杠杆匹配
            if 'leverage_state' in conds:
                total_dims += 1
                if case_tags.get('leverage_state') == conds['leverage_state']:
                    matched.append(f"杠杆:{conds['leverage_state']}")

            # SOE匹配
            if 'soe' in conds:
                total_dims += 1
                if case_tags.get('soe') == conds['soe']:
                    matched.append('央企')

            # 周期匹配
            if 'cycle_state' in conds:
                total_dims += 1
                if case_tags.get('cycle_state') == conds['cycle_state']:
                    matched.append(f"周期:{conds['cycle_state']}")

            # 转型匹配
            if 'transformation' in conds:
                total_dims += 1
                if case_tags.get('transformation') == conds['transformation']:
                    matched.append('转型')

            # 估值匹配
            if 'valuation_position' in conds:
                total_dims += 1
                if case_tags.get('valuation_position') == conds['valuation_position']:
                    matched.append(f"估值:{conds['valuation_position']}")

            if matched and total_dims > 0:
                sim = len(matched) / total_dims
                if sim >= 0.4:  # 至少40%匹配
                    results.append({
                        'case_id': seed['case_id'],
                        'similarity_score': sim,
                        'matched_dimensions': matched,
                        'historical_outcome': seed.get('historical_outcome', ''),
                        'key_turning_signals': seed.get('key_turning_signals', []),
                        'failure_signals': seed.get('failure_signals', []),
                        'source': 'seed',
                    })

        return results
