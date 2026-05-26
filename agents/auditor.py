"""
Auditor Agent — 逻辑质量审查器

Runs after each debate response to check:
  1. 偷换概念 (concept substitution) — e.g. "历史低分位" → "绝对便宜"
  2. 无证据推断 (unsupported inference) — conclusion not grounded in cited data
  3. 重复论证 (low-gain repetition) — same argument as previous round, no new evidence

Returns an AuditResult with a quality score and flags.
If low_gain=True, the debate controller can skip this agent's turn or
mark the round as evidence-exhausted.
"""
import logging
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)

_AUDITOR_SYSTEM = """你是一个投研辩论审查员（Auditor）。
你不评判谁的投资观点正确，只检查论证质量。
你要发现三类问题：

1. **偷换概念**：用一个概念替代另一个，例如：
   - 把"历史低分位"当成"绝对便宜"
   - 把"营收增长"当成"盈利质量改善"
   - 把"估值低于行业均值"当成"估值合理"

2. **无证据推断**：结论没有对应的具体数据支撑，例如：
   - 声称"现金流恶化"但没有引用现金流数据
   - 声称"护城河深"但没有引用具体竞争壁垒数据

3. **低增益重复**：与上一轮相比没有新论据，只是换了措辞重复，辩论陷入空转。

如果以上三类都没有，则为高质量论证。
"""

_AUDITOR_PROMPT_TEMPLATE = """
===== 当前辩论轮次信息 =====
股票: {stock}   争议点: {conflict_description}

===== 该 agent 本轮输出 =====
Agent: {agent_id}
立场变化: {stance}
攻击前提: {target_claim}
反驳内容: {rebuttal}
引用证据: {evidence}
改变条件: {change_condition}

===== 上一轮该 agent 的输出（用于检测重复）=====
{prev_round_text}

===== 可用的真实数据（用于校验推断）=====
{key_metrics_text}

===== 你的任务 =====
只输出 JSON，不要任何其他文字：
{{
  "quality_score": 0-100,
  "low_gain": true/false,
  "flags": {{
    "concept_substitution": {{
      "detected": true/false,
      "description": "描述问题（没有则为null）"
    }},
    "unsupported_inference": {{
      "detected": true/false,
      "description": "描述问题（没有则为null）"
    }},
    "repetition": {{
      "detected": true/false,
      "description": "描述问题（没有则为null）"
    }}
  }},
  "audit_note": "一句话总结质量判断（如：高质量新论据 / 偷换概念已标记 / 纯重复低增益）"
}}

评分规则：
- 有新证据且逻辑清晰：80-100
- 有新视角但缺乏数据支撑：50-70
- 重复已有论点或存在逻辑问题：20-40
- 完全没有新信息：0-20
"""


class AuditResult:
    def __init__(self, raw: Dict):
        self.quality_score: int = raw.get("quality_score", 50)
        self.low_gain: bool     = raw.get("low_gain", False)
        flags = raw.get("flags", {})
        self.concept_substitution: Optional[str] = (
            flags.get("concept_substitution", {}).get("description")
            if flags.get("concept_substitution", {}).get("detected")
            else None
        )
        self.unsupported_inference: Optional[str] = (
            flags.get("unsupported_inference", {}).get("description")
            if flags.get("unsupported_inference", {}).get("detected")
            else None
        )
        self.repetition: Optional[str] = (
            flags.get("repetition", {}).get("description")
            if flags.get("repetition", {}).get("detected")
            else None
        )
        self.audit_note: str = raw.get("audit_note", "")

    @property
    def any_flag(self) -> bool:
        return any([self.concept_substitution, self.unsupported_inference, self.repetition])

    def to_dict(self) -> Dict:
        return {
            "quality_score": self.quality_score,
            "low_gain": self.low_gain,
            "concept_substitution": self.concept_substitution,
            "unsupported_inference": self.unsupported_inference,
            "repetition": self.repetition,
            "audit_note": self.audit_note,
        }


# Fallback when no LLM — lightweight heuristic check
def _heuristic_audit(response: Dict, prev_response: Optional[Dict]) -> AuditResult:
    rebuttal = (response.get("rebuttal") or "")
    evidence  = response.get("evidence") or []
    repetition = False
    if prev_response:
        prev_rebuttal = (prev_response.get("rebuttal") or "")
        # Simple overlap check
        if prev_rebuttal and len(rebuttal) > 0:
            overlap = len(set(rebuttal.split()) & set(prev_rebuttal.split()))
            total   = max(len(set(rebuttal.split())), 1)
            if overlap / total > 0.7:
                repetition = True
    low_gain = repetition or len(evidence) == 0
    return AuditResult({
        "quality_score": 30 if low_gain else 70,
        "low_gain": low_gain,
        "flags": {
            "concept_substitution": {"detected": False, "description": None},
            "unsupported_inference": {"detected": len(evidence) == 0, "description": "未引用具体证据" if len(evidence) == 0 else None},
            "repetition": {"detected": repetition, "description": "与上轮高度重复" if repetition else None},
        },
        "audit_note": "启发式检查（无LLM）" + ("：低增益" if low_gain else "：通过"),
    })


class AuditorAgent:
    """
    Stateless agent. Call audit() after each debate response.
    Uses deepseek-chat (not reasoner) — this is a structural check, not deep reasoning.
    """

    def __init__(self, llm_client=None):
        self.llm_client = llm_client

    def audit(
        self,
        stock: str,
        conflict_description: str,
        agent_id: str,
        response: Dict,
        prev_response: Optional[Dict],
        key_metrics: Dict,
    ) -> AuditResult:

        if self.llm_client is None:
            return _heuristic_audit(response, prev_response)

        # Format metrics for audit context
        metrics_text = "\n".join(f"  {k}: {v}" for k, v in list(key_metrics.items())[:10])

        prev_text = "（第一轮，无上轮记录）"
        if prev_response:
            prev_text = (
                f"立场: {prev_response.get('stance','')}\n"
                f"反驳: {(prev_response.get('rebuttal') or '')[:200]}\n"
                f"证据: {prev_response.get('evidence', [])}"
            )

        prompt = _AUDITOR_SYSTEM + _AUDITOR_PROMPT_TEMPLATE.format(
            stock=stock,
            conflict_description=conflict_description[:120],
            agent_id=agent_id,
            stance=response.get("stance", ""),
            target_claim=(response.get("target_claim") or "")[:120],
            rebuttal=(response.get("rebuttal") or "")[:300],
            evidence=response.get("evidence", []),
            change_condition=(response.get("change_condition") or "")[:150],
            prev_round_text=prev_text,
            key_metrics_text=metrics_text,
        )

        # Use chat model — fast structural check
        original_model = None
        if hasattr(self.llm_client, 'model_name'):
            original_model = self.llm_client.model_name
            self.llm_client.model_name = 'deepseek-chat'

        try:
            raw = self.llm_client.call(prompt)
            parsed = self.llm_client.parse_json(raw)
            if parsed:
                result = AuditResult(parsed)
                if result.any_flag or result.low_gain:
                    logger.info(
                        f"[Auditor] {agent_id}: score={result.quality_score} "
                        f"low_gain={result.low_gain} note={result.audit_note}"
                    )
                return result
            return _heuristic_audit(response, prev_response)
        except Exception as e:
            logger.warning(f"[Auditor] LLM call failed for {agent_id}: {e}")
            return _heuristic_audit(response, prev_response)
        finally:
            if original_model and hasattr(self.llm_client, 'model_name'):
                self.llm_client.model_name = original_model
