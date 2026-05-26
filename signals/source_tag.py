"""
Source Level Tags — 数据来源等级标记系统

为每个数值标记来源等级，使报告消费者一眼可知数据可信度。

等级定义：
  FACT_PDF       — 年报PDF直接提取（最高可信度）
  FACT_STRUCTURED — 结构化数据源（AKShare/Tushare/CNINFO，高可信度）
  FACT_REPORTED  — 公司公告/一手披露（高可信度）
  PROXY_CALCULATED — 代理变量/近似求解（中等可信度，标注误差来源）
  ESTIMATE_ANALYST — 分析师/第三方估算（中低可信度）
  PATTERN_MEMORY — 模式记忆库推断（低可信度，仅供参考）
  HEURISTIC_SCENARIO — 启发式情景推演（最低可信度，概率为推演辅助）
  SEED_ANALOGY   — 种子类比库（手工录入，非严格历史回溯）

用法：
    from source_tag import SourceLevel, TaggedValue, tag, format_tagged_value

    v = tag(70.15, SourceLevel.FACT_PDF, '资产负债率', note='年报P12')
    print(format_tagged_value(v))  # "70.15% [FACT_PDF]"

    # 批量标记 evidence_pack 中的 pdf_financial_fields
    tagged_pack = tag_evidence_pack(evidence_pack)
"""
import logging
from enum import Enum
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


class SourceLevel(str, Enum):
    """数据来源等级"""
    FACT_PDF = 'FACT_PDF'
    FACT_STRUCTURED = 'FACT_STRUCTURED'
    FACT_REPORTED = 'FACT_REPORTED'
    PROXY_CALCULATED = 'PROXY_CALCULATED'
    ESTIMATE_ANALYST = 'ESTIMATE_ANALYST'
    PATTERN_MEMORY = 'PATTERN_MEMORY'
    HEURISTIC_SCENARIO = 'HEURISTIC_SCENARIO'
    SEED_ANALOGY = 'SEED_ANALOGY'
    UNKNOWN = 'UNKNOWN'


# 可信度排序（越高越可信）
SOURCE_TRUST = {
    SourceLevel.FACT_PDF: 0.95,
    SourceLevel.FACT_STRUCTURED: 0.90,
    SourceLevel.FACT_REPORTED: 0.85,
    SourceLevel.PROXY_CALCULATED: 0.60,
    SourceLevel.ESTIMATE_ANALYST: 0.50,
    SourceLevel.PATTERN_MEMORY: 0.35,
    SourceLevel.HEURISTIC_SCENARIO: 0.25,
    SourceLevel.SEED_ANALOGY: 0.30,
    SourceLevel.UNKNOWN: 0.20,
}

# 显示符号
SOURCE_EMOJI = {
    SourceLevel.FACT_PDF: '📋',
    SourceLevel.FACT_STRUCTURED: '📊',
    SourceLevel.FACT_REPORTED: '📄',
    SourceLevel.PROXY_CALCULATED: '🔶',
    SourceLevel.ESTIMATE_ANALYST: '📐',
    SourceLevel.PATTERN_MEMORY: '🧠',
    SourceLevel.HEURISTIC_SCENARIO: '🎲',
    SourceLevel.SEED_ANALOGY: '🌱',
    SourceLevel.UNKNOWN: '❓',
}


@dataclass
class TaggedValue:
    """带来源标签的数值"""
    value: Any
    source: SourceLevel
    label: str = ''
    note: str = ''
    unit: str = ''
    trust: float = 0.0

    def __post_init__(self):
        if self.trust == 0.0:
            self.trust = SOURCE_TRUST.get(self.source, 0.2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            'value': self.value,
            'source': self.source.value,
            'label': self.label,
            'note': self.note,
            'unit': self.unit,
            'trust': self.trust,
        }

    def format_short(self) -> str:
        """短格式: "70.15% [FACT_PDF]" """
        emoji = SOURCE_EMOJI.get(self.source, '')
        val_str = self._format_value()
        return f"{val_str} {emoji}[{self.source.value}]"

    def format_full(self) -> str:
        """长格式: "📋 资产负债率: 70.15% [FACT_PDF, trust=95%] (年报P12)" """
        emoji = SOURCE_EMOJI.get(self.source, '')
        val_str = self._format_value()
        parts = [f"{emoji} **{self.label}**: {val_str}" if self.label else f"{emoji} {val_str}"]
        parts.append(f"[{self.source.value}, trust={self.trust:.0%}]")
        if self.note:
            parts.append(f"({self.note})")
        return ' '.join(parts)

    def _format_value(self) -> str:
        if self.value is None:
            return 'N/A'
        if isinstance(self.value, float):
            if self.unit == '%':
                return f"{self.value:.2f}%"
            elif self.unit == '亿':
                return f"{self.value:.2f}亿"
            elif self.unit == 'x':
                return f"{self.value:.2f}x"
            else:
                if abs(self.value) > 1e8:
                    return f"{self.value/1e8:.2f}亿"
                return f"{self.value:.2f}"
        return str(self.value)


def tag(value, source: SourceLevel, label: str = '', note: str = '', unit: str = '') -> TaggedValue:
    """快捷标记函数"""
    return TaggedValue(value=value, source=source, label=label, note=note, unit=unit)


def format_tagged_value(tv: TaggedValue) -> str:
    """格式化单个 TaggedValue"""
    return tv.format_short()


# ── 批量标记 evidence_pack ────────────────────────────────────

def tag_evidence_pack(evidence_pack: Dict[str, Any]) -> Dict[str, Any]:
    """
    为 evidence_pack 中的关键数值添加来源标签。

    标记结果存入 evidence_pack['source_tags'] 字典：
        { 'asset_liability_ratio': TaggedValue(...), ... }

    同时生成 evidence_pack['source_tags_text'] 文本摘要。
    """
    tags: Dict[str, TaggedValue] = {}

    # 1. PDF 直接提取的字段（最高可信度）
    pdf_fields = evidence_pack.get('pdf_financial_fields', {})
    _PDF_LABELS = {
        'total_assets': ('总资产', '亿'),
        'total_liabilities': ('总负债', '亿'),
        'asset_liability_ratio': ('资产负债率', '%'),
        'interest_bearing_debt': ('有息负债', '亿'),
        'net_interest_bearing_debt': ('净有息负债', '亿'),
        'interest_coverage_ratio': ('利息保障倍数', 'x'),
        'cash_and_equivalents': ('货币资金', '亿'),
        'total_dividend': ('现金分红总额', '亿'),
        'dividend_per_share': ('每股股利', ''),
        'cfo': ('经营活动现金流', '亿'),
        'ncav': ('净流动资产', '亿'),
        'current_ratio_pdf': ('流动比率(年报)', ''),
    }
    for k, (label, unit) in _PDF_LABELS.items():
        v = pdf_fields.get(k)
        if v is not None:
            # 大金额转亿
            actual_val = v
            if unit == '亿' and abs(v) > 1e6:
                actual_val = v / 1e8
            tags[k] = tag(actual_val, SourceLevel.FACT_PDF, label, note='年报PDF提取', unit=unit)

    # 2. 结构化数据源（AKShare/Tushare）
    secretary_results = evidence_pack.get('secretary_results', {})
    sec_data = secretary_results.get('data', {})

    # PE/PB分位 — 从秘书团
    val_data = sec_data.get('valuation', {})
    if val_data.get('pe_percentile') is not None:
        tags['pe_percentile'] = tag(
            val_data['pe_percentile'] * 100, SourceLevel.FACT_STRUCTURED,
            'PE分位', note='5年历史分位', unit='%',
        )
    if val_data.get('pb_percentile') is not None:
        tags['pb_percentile'] = tag(
            val_data['pb_percentile'] * 100, SourceLevel.FACT_STRUCTURED,
            'PB分位', note='5年历史分位', unit='%',
        )

    # 杠杆/增长从秘书团
    lev_data = sec_data.get('leverage', {})
    if lev_data.get('current_ratio') is not None:
        tags['current_ratio'] = tag(
            lev_data['current_ratio'], SourceLevel.FACT_STRUCTURED,
            '流动比率', note='秘书团计算',
        )

    # 3. 秘书团代理计算（PROXY）
    secretary_tasks = evidence_pack.get('secretary_task_results', [])
    if isinstance(secretary_tasks, list):
        for task in secretary_tasks:
            if task.get('match_type') == 'proxy':
                q = task.get('question', '')[:30]
                for k2, v2 in task.get('result', {}).items():
                    if isinstance(v2, (int, float)):
                        tags[f'proxy_{k2}'] = tag(
                            v2, SourceLevel.PROXY_CALCULATED,
                            k2, note=f'秘书团代理: {q}',
                        )

    # 4. 推演层情景概率（HEURISTIC）
    inference_pack = evidence_pack.get('inference_pack', {})
    for scenario in inference_pack.get('scenarios', []):
        name = scenario.get('name', '')
        prob = scenario.get('probability', 0)
        tags[f'scenario_prob_{name}'] = tag(
            prob * 100, SourceLevel.HEURISTIC_SCENARIO,
            f'{name}概率', note='启发式校准，非精确计算', unit='%',
        )

    # 5. 历史类比相似度（SEED_ANALOGY or PATTERN_MEMORY）
    for case in inference_pack.get('similar_cases', []):
        src = case.get('source', 'seed')
        sl = SourceLevel.SEED_ANALOGY if src == 'seed' else SourceLevel.PATTERN_MEMORY
        cid = case.get('case_id', '?')[:30]
        tags[f'analogy_{cid}'] = tag(
            case.get('similarity_score', 0) * 100, sl,
            f'相似度:{cid}', note=f'来源:{src}', unit='%',
        )

    # 存入 evidence_pack
    evidence_pack['source_tags'] = {k: tv.to_dict() for k, tv in tags.items()}

    # 生成文本摘要
    evidence_pack['source_tags_text'] = _format_source_tags_text(tags)

    logger.info(f"[SourceTag] Tagged {len(tags)} values across {_count_by_level(tags)} levels")
    return evidence_pack


def _format_source_tags_text(tags: Dict[str, TaggedValue]) -> str:
    """生成来源标签文本摘要，按可信度分组"""
    lines = ["## 数据来源等级标注（Source Level Tags）\n"]

    # 按等级分组
    by_level: Dict[SourceLevel, List[TaggedValue]] = {}
    for tv in tags.values():
        by_level.setdefault(tv.source, []).append(tv)

    # 按可信度排序展示
    level_order = sorted(by_level.keys(), key=lambda l: SOURCE_TRUST.get(l, 0), reverse=True)

    for level in level_order:
        items = by_level[level]
        emoji = SOURCE_EMOJI.get(level, '')
        trust = SOURCE_TRUST.get(level, 0)
        lines.append(f"### {emoji} {level.value} (trust={trust:.0%})")
        for tv in items[:10]:  # 每级最多展示10个
            lines.append(f"- {tv.format_full()}")
        if len(items) > 10:
            lines.append(f"- ... 及其他 {len(items)-10} 项")
        lines.append('')

    return '\n'.join(lines)


def _count_by_level(tags: Dict[str, TaggedValue]) -> str:
    """统计各等级数量"""
    counts: Dict[str, int] = {}
    for tv in tags.values():
        counts[tv.source.value] = counts.get(tv.source.value, 0) + 1
    return ', '.join(f"{k}={v}" for k, v in sorted(counts.items()))
