"""
Moderator Agent — 冲突图谱提取器

Phase 1 of the 4-layer debate mechanism.
Takes structured Belief States from all experts and produces a ConflictMap:
  - consensus_points:    what everyone agrees on
  - premise_conflicts:   where assumptions directly contradict
  - evidence_disputes:   same data point, different interpretations
  - missing_facts:       key unknowns shared across experts
  - key_dependencies:    if X then Y logic gates that gate the decision

This runs BEFORE any debate round so agents debate a specific issue,
not the entire stock thesis.
"""
import logging
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)

# ── Prompt ────────────────────────────────────────────────────────────────────

_MODERATOR_SYSTEM = """你是一个投研辩论主持人（Moderator）。
你的任务不是发表投资意见，而是从多位专家的独立分析中提取"认知结构差异"。

你要做的事：
1. 找出专家间真正一致的共识点（不是表面相似）
2. 识别前提冲突（不同专家对同一问题有不同的基本假设）
3. 识别证据解释分歧（同一指标，不同专家得出不同结论）
4. 汇总所有专家都提到的关键缺失信息
5. 提取"如果…那么…"的关键逻辑依赖关系

你的输出直接决定辩论围绕什么展开，所以要抓住真正的分歧，而不是表面措辞差异。
"""

_MODERATOR_PROMPT_TEMPLATE = """
===== 股票 =====
代码: {stock}   日期: {asof}

===== 各专家独立立场 =====
{belief_states_text}

===== 你的任务 =====
请严格分析以上独立立场，提取冲突图谱。

输出要求：
- premise_conflicts 里每条都要写明：哪两位专家冲突、冲突的核心前提是什么
- evidence_disputes 里每条要写明：哪条具体指标、各方如何解读
- 每个 conflict_point 都要加上 priority（high/medium/low）和建议的辩论切入角度 debate_focus
- missing_facts 里只写那些"如果有这个信息，可能改变至少一位专家立场"的缺失信息

只输出 JSON，不要任何其他文字：
{{
  "consensus_points": [
    {{"description": "所有专家都认同的结论", "agents": ["buffett", "munger"]}}
  ],
  "premise_conflicts": [
    {{
      "id": "PC1",
      "description": "冲突描述（一句话）",
      "agents_for": ["持此前提的专家"],
      "agents_against": ["持反对前提的专家"],
      "premise_A": "前提A内容",
      "premise_B": "前提B内容",
      "priority": "high/medium/low",
      "debate_focus": "建议辩论角度（一句话）"
    }}
  ],
  "evidence_disputes": [
    {{
      "id": "ED1",
      "indicator": "具体指标名称（如PE=29.76x）",
      "interpretation_A": {{"agents": [], "view": "解读A"}},
      "interpretation_B": {{"agents": [], "view": "解读B"}},
      "priority": "high/medium/low",
      "debate_focus": "建议辩论角度"
    }}
  ],
  "missing_facts": [
    {{
      "description": "缺失信息描述",
      "affects_agents": ["受影响专家"],
      "impact_if_known": "如果知道会如何影响决策"
    }}
  ],
  "key_dependencies": [
    {{
      "condition": "如果…（具体可验证条件）",
      "outcome": "那么…（哪位专家的决策会改变）",
      "favors": "BUY/WATCH/REJECT"
    }}
  ],
  "debate_agenda": [
    "第1优先辩论点ID（如PC1）",
    "第2优先辩论点ID（如ED1）"
  ]
}}
"""


# ── Data structures ────────────────────────────────────────────────────────────

class ConflictPoint:
    def __init__(self, cid: str, ctype: str, description: str,
                 priority: str, debate_focus: str, raw: Dict):
        self.id = cid
        self.type = ctype        # "premise_conflict" | "evidence_dispute"
        self.description = description
        self.priority = priority
        self.debate_focus = debate_focus
        self.raw = raw
        self.status = "open"     # open | resolved | unresolvable | needs_data
        self.resolution = None


class ConflictMap:
    def __init__(self, raw: Dict):
        self.consensus_points: List[Dict]   = raw.get("consensus_points", [])
        self.premise_conflicts: List[Dict]  = raw.get("premise_conflicts", [])
        self.evidence_disputes: List[Dict]  = raw.get("evidence_disputes", [])
        self.missing_facts: List[Dict]      = raw.get("missing_facts", [])
        self.key_dependencies: List[Dict]   = raw.get("key_dependencies", [])
        self.debate_agenda: List[str]       = raw.get("debate_agenda", [])
        self._all_conflicts: List[ConflictPoint] = self._build_conflicts()

    def _build_conflicts(self) -> List[ConflictPoint]:
        out = []
        for c in self.premise_conflicts:
            out.append(ConflictPoint(
                cid=c.get("id", "PC?"),
                ctype="premise_conflict",
                description=c.get("description", ""),
                priority=c.get("priority", "medium"),
                debate_focus=c.get("debate_focus", ""),
                raw=c,
            ))
        for e in self.evidence_disputes:
            out.append(ConflictPoint(
                cid=e.get("id", "ED?"),
                ctype="evidence_dispute",
                description=e.get("indicator", ""),
                priority=e.get("priority", "medium"),
                debate_focus=e.get("debate_focus", ""),
                raw=e,
            ))
        # Sort by agenda order, then priority
        priority_rank = {"high": 0, "medium": 1, "low": 2}
        agenda = self.debate_agenda
        def sort_key(cp: ConflictPoint):
            try:
                agenda_pos = agenda.index(cp.id)
            except ValueError:
                agenda_pos = 99
            return (agenda_pos, priority_rank.get(cp.priority, 1))
        out.sort(key=sort_key)
        return out

    def get_open_conflicts(self) -> List[ConflictPoint]:
        return [c for c in self._all_conflicts if c.status == "open"]

    def summarize(self) -> str:
        lines = ["## 冲突图谱摘要"]
        if self.consensus_points:
            lines.append(f"**共识点** ({len(self.consensus_points)}条):")
            for c in self.consensus_points:
                lines.append(f"  ✓ {c['description']}")
        if self._all_conflicts:
            lines.append(f"\n**待辩冲突** ({len(self._all_conflicts)}条，按优先级排序):")
            for cp in self._all_conflicts:
                tag = "🔴" if cp.priority == "high" else "🟡" if cp.priority == "medium" else "⚪"
                lines.append(f"  {tag} [{cp.id}] {cp.description}")
                lines.append(f"     → 辩论切入: {cp.debate_focus}")
        if self.missing_facts:
            lines.append(f"\n**缺失证据** ({len(self.missing_facts)}条):")
            for m in self.missing_facts:
                lines.append(f"  ？ {m['description']}")
        return "\n".join(lines)


# ── Moderator class ────────────────────────────────────────────────────────────

class ModeratorAgent:
    """
    Stateless agent that takes initial belief states and produces a ConflictMap.
    Called once before any debate rounds begin.
    """

    def __init__(self, llm_client=None):
        self.llm_client = llm_client

    def extract_conflict_map(
        self,
        stock: str,
        asof: str,
        belief_states: Dict[str, Dict],
    ) -> ConflictMap:
        """
        Args:
            belief_states: {agent_id: initial_opinion_dict}

        Returns:
            ConflictMap with structured conflict points
        """
        if not belief_states:
            return ConflictMap({})

        belief_text = self._format_belief_states(belief_states)
        prompt = _MODERATOR_SYSTEM + _MODERATOR_PROMPT_TEMPLATE.format(
            stock=stock,
            asof=asof,
            belief_states_text=belief_text,
        )

        if self.llm_client is None:
            logger.info("[Moderator] No LLM client — returning empty conflict map")
            return ConflictMap({})

        # Use reasoner for better conflict detection
        original_model = None
        if hasattr(self.llm_client, 'model_name'):
            original_model = self.llm_client.model_name
            self.llm_client.model_name = 'deepseek-reasoner'

        try:
            raw_response = self.llm_client.call(prompt)
            parsed = self.llm_client.parse_json(raw_response)
            if not parsed:
                logger.warning("[Moderator] Failed to parse conflict map, using empty")
                return ConflictMap({})
            cmap = ConflictMap(parsed)
            logger.info(
                f"[Moderator] Conflict map: {len(cmap.consensus_points)} consensus, "
                f"{len(cmap._all_conflicts)} conflicts, {len(cmap.missing_facts)} missing facts"
            )
            return cmap
        except Exception as e:
            logger.error(f"[Moderator] LLM call failed: {e}")
            return ConflictMap({})
        finally:
            if original_model and hasattr(self.llm_client, 'model_name'):
                self.llm_client.model_name = original_model

    @staticmethod
    def _format_belief_states(belief_states: Dict[str, Dict]) -> str:
        lines = []
        for agent_id, op in belief_states.items():
            lines.append(f"【{agent_id}】 决策={op.get('decision','?')} 置信度={op.get('confidence',0):.0%}")
            lines.append(f"  核心逻辑: {op.get('thesis','')[:150]}")

            ev_for = op.get('evidence_for') or op.get('evidence_cited', [])
            if ev_for:
                lines.append(f"  支持证据: {'; '.join(str(e) for e in ev_for[:3])}")

            ev_against = op.get('evidence_against', [])
            if ev_against:
                lines.append(f"  反对证据: {'; '.join(str(e) for e in ev_against[:3])}")

            assumptions = op.get('key_assumptions', [])
            if assumptions:
                lines.append(f"  核心假设: {'; '.join(str(a) for a in assumptions[:3])}")

            veto = op.get('veto_conditions', [])
            if veto:
                lines.append(f"  否决条件: {'; '.join(str(v) for v in veto[:2])}")

            unknowns = op.get('unknowns', [])
            if unknowns:
                lines.append(f"  缺失信息: {'; '.join(str(u) for u in unknowns[:2])}")

            lines.append("")
        return "\n".join(lines)
