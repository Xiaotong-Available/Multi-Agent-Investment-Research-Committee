"""
Inference Layer — 结构化数据模型

所有推演层模块的输入输出数据结构。
使用 dataclass 而非 pydantic，保持与现有系统一致。
"""
from dataclasses import dataclass, field, asdict
from typing import Dict, Any, List, Optional


# ══════════════════════════════════════════════════════════════
# 1. 历史相似案例
# ══════════════════════════════════════════════════════════════

@dataclass
class SimilarCase:
    """一条历史相似案例"""
    case_id: str = ''
    similarity_score: float = 0.0
    matched_dimensions: List[str] = field(default_factory=list)
    historical_outcome: str = ''
    key_turning_signals: List[str] = field(default_factory=list)
    failure_signals: List[str] = field(default_factory=list)
    source: str = ''  # 'case_memory' / 'pattern_memory' / 'seed'

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ══════════════════════════════════════════════════════════════
# 2. 经济传导机制
# ══════════════════════════════════════════════════════════════

@dataclass
class Mechanism:
    """一条经济传导机制链"""
    name: str = ''
    driver: str = ''
    transmission_chain: List[str] = field(default_factory=list)
    key_variables: List[str] = field(default_factory=list)
    scope_conditions: List[str] = field(default_factory=list)
    failure_conditions: List[str] = field(default_factory=list)
    confidence: float = 0.5  # 当前案例下该机制成立的置信度
    source: str = ''  # 'library' / 'decomposer' / 'llm'

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ══════════════════════════════════════════════════════════════
# 3. 情景路径
# ══════════════════════════════════════════════════════════════

@dataclass
class Scenario:
    """一条未来情景路径"""
    name: str = ''              # 'bull_case' / 'base_case' / 'bear_case'
    probability: float = 0.33
    core_assumption: str = ''
    path: List[str] = field(default_factory=list)
    trigger_signals: List[str] = field(default_factory=list)
    break_signals: List[str] = field(default_factory=list)
    supporting_mechanisms: List[str] = field(default_factory=list)
    supporting_cases: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ══════════════════════════════════════════════════════════════
# 4. 推演包（完整输出）
# ══════════════════════════════════════════════════════════════

@dataclass
class InferencePack:
    """推演层的完整输出，注入到 evidence_pack 供专家消费"""
    dominant_variables: List[str] = field(default_factory=list)
    similar_cases: List[SimilarCase] = field(default_factory=list)
    mechanisms: List[Mechanism] = field(default_factory=list)
    scenarios: List[Scenario] = field(default_factory=list)
    key_counter_questions: List[str] = field(default_factory=list)
    monitoring_signals: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            'dominant_variables': self.dominant_variables,
            'similar_cases': [c.to_dict() for c in self.similar_cases],
            'mechanisms': [m.to_dict() for m in self.mechanisms],
            'scenarios': [s.to_dict() for s in self.scenarios],
            'key_counter_questions': self.key_counter_questions,
            'monitoring_signals': self.monitoring_signals,
        }

    def format_for_experts(self) -> str:
        """格式化为专家可消费的文本"""
        lines = ["## 🔮 推演层分析（Inference Layer）", ""]

        # 主导变量
        if self.dominant_variables:
            lines.append("### 当前主导变量")
            for v in self.dominant_variables:
                lines.append(f"- **{v}**")
            lines.append("")

        # 历史相似案例
        if self.similar_cases:
            lines.append("### 历史相似案例")
            for c in self.similar_cases[:3]:
                lines.append(f"**{c.case_id}** (相似度 {c.similarity_score:.0%})")
                lines.append(f"  匹配维度: {', '.join(c.matched_dimensions)}")
                lines.append(f"  历史结局: {c.historical_outcome}")
                if c.key_turning_signals:
                    lines.append(f"  关键转折信号: {', '.join(c.key_turning_signals[:3])}")
                if c.failure_signals:
                    lines.append(f"  失败信号: {', '.join(c.failure_signals[:3])}")
                lines.append("")

        # 机制链
        if self.mechanisms:
            lines.append("### 关键传导机制")
            for m in self.mechanisms[:4]:
                lines.append(f"**{m.name}** (置信度 {m.confidence:.0%})")
                lines.append(f"  驱动变量: {m.driver}")
                lines.append(f"  传导链: {' → '.join(m.transmission_chain)}")
                lines.append(f"  关键变量: {', '.join(m.key_variables)}")
                if m.scope_conditions:
                    lines.append(f"  适用条件: {'; '.join(m.scope_conditions)}")
                if m.failure_conditions:
                    lines.append(f"  失效条件: {'; '.join(m.failure_conditions)}")
                lines.append("")

        # 情景路径
        if self.scenarios:
            lines.append("### 多路径情景推演")
            _ICON = {'bull_case': '🟢', 'base_case': '🟡', 'bear_case': '🔴'}
            for s in self.scenarios:
                icon = _ICON.get(s.name, '⚪')
                lines.append(f"{icon} **{s.name}** (概率 {s.probability:.0%})")
                lines.append(f"  核心假设: {s.core_assumption}")
                lines.append(f"  路径链: {' → '.join(s.path)}")
                if s.trigger_signals:
                    lines.append(f"  触发信号: {', '.join(s.trigger_signals[:3])}")
                if s.break_signals:
                    lines.append(f"  失效信号: {', '.join(s.break_signals[:3])}")
                if s.supporting_mechanisms:
                    lines.append(f"  支撑机制: {', '.join(s.supporting_mechanisms)}")
                lines.append("")

        # 关键反驳问题
        if self.key_counter_questions:
            lines.append("### 推演层提出的关键反驳问题")
            for q in self.key_counter_questions:
                lines.append(f"- ❓ {q}")
            lines.append("")

        # 监测信号
        if self.monitoring_signals:
            lines.append("### 后续监测信号清单")
            for s in self.monitoring_signals:
                lines.append(f"- 📡 {s}")
            lines.append("")

        return '\n'.join(lines)


# ══════════════════════════════════════════════════════════════
# 5. 经济机制库条目（用于持久化）
# ══════════════════════════════════════════════════════════════

@dataclass
class MechanismEntry:
    """经济机制知识库中的一条记录"""
    mechanism_id: str = ''
    title: str = ''
    domain: str = ''          # 'power' / 'banking' / 'general' ...
    description: str = ''
    key_variables: List[str] = field(default_factory=list)
    transmission_chain: List[str] = field(default_factory=list)
    scope_conditions: List[str] = field(default_factory=list)
    failure_conditions: List[str] = field(default_factory=list)
    related_patterns: List[str] = field(default_factory=list)
    example_cases: List[str] = field(default_factory=list)
    version: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'MechanismEntry':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ══════════════════════════════════════════════════════════════
# 6. Pattern Memory 条目（用于持久化）
# ══════════════════════════════════════════════════════════════

@dataclass
class PatternEntry:
    """跨案例抽象模式"""
    pattern_id: str = ''
    case_ids: List[str] = field(default_factory=list)
    pattern_summary: str = ''
    common_signals: List[str] = field(default_factory=list)
    key_branch_variables: List[str] = field(default_factory=list)
    dominant_mechanism_ids: List[str] = field(default_factory=list)
    historical_outcomes: List[str] = field(default_factory=list)
    validated: bool = False
    version: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> 'PatternEntry':
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
