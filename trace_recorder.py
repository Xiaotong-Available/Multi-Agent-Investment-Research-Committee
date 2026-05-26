"""
TraceRecorder — 专家思考轨迹 / 工具调用轨迹 / 辩论轨迹记录器

设计原则：
  - 侵入性极低：通过 recorder 参数可选注入，不改变原有调用接口
  - 完整捕获：LLM prompt、reasoning_content（思维链）、raw response、parsed JSON
  - 结构化存储：JSONL（每行一个事件）+ Markdown 可读报告
  - 零依赖：只用标准库 + 已有依赖

事件类型：
  EXPERT_ANALYSIS  - 专家独立分析（含思维链）
  DEBATE_ROUND     - 辩论轮次（含每位专家的回应与思维链）
  TOOL_CALL        - 搜索 / 工具调用
  COMMITTEE_FINAL  - 最终委员会决策
"""
import os
import json
import time
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


class TraceRecorder:
    """
    轨迹记录器，全程跟踪一次完整的委员会分析过程。

    用法:
        recorder = TraceRecorder(stock='sh.600570', asof='2024-07-31')
        llm_client.recorder = recorder   # 注入到 LLM 客户端
        runner.recorder = recorder       # 注入到 MultiAgentRunner
        # ... 运行分析 ...
        recorder.save_all(output_dir)    # 保存 JSONL + MD 报告
    """

    def __init__(self, stock: str, asof: str, output_dir: str = None):
        self.stock = stock
        self.asof  = asof
        self.output_dir = output_dir or os.path.join('output', 'traces')
        os.makedirs(self.output_dir, exist_ok=True)

        self.session_id = f"{stock.replace('.','_')}_{asof}_{datetime.now().strftime('%H%M%S')}"
        self.started_at = datetime.now().isoformat()

        # 事件列表（按时间顺序）
        self.events: List[Dict[str, Any]] = []

        logger.info(f"[Trace] Session started: {self.session_id}")

    # ──────────────────────────────────────────────────────────
    # 公开记录接口
    # ──────────────────────────────────────────────────────────

    def record_expert_analysis(
        self,
        agent_id: str,
        phase: str,           # 'independent' | 'debate_round_N'
        prompt: str,
        raw_response: str,
        reasoning_content: str,   # deepseek-reasoner 思维链
        parsed: Dict[str, Any],
        model: str = '',
        elapsed_s: float = 0.0,
    ):
        event = {
            'type': 'EXPERT_ANALYSIS',
            'ts': datetime.now().isoformat(),
            'agent_id': agent_id,
            'phase': phase,
            'model': model,
            'elapsed_s': round(elapsed_s, 2),
            'prompt_len': len(prompt),
            'prompt_preview': prompt[:500],          # 前500字
            'prompt_full': prompt,                   # 完整 prompt
            'reasoning_content': reasoning_content,  # 思维链（可能很长）
            'raw_response': raw_response,
            'parsed_decision': parsed.get('decision'),
            'parsed_confidence': parsed.get('confidence'),
            'parsed_rank_score': parsed.get('rank_score'),
            'parsed_thesis': parsed.get('thesis', '')[:300],
            'parsed_full': parsed,
        }
        self.events.append(event)
        logger.info(f"[Trace] EXPERT_ANALYSIS | {agent_id} | {phase} | {parsed.get('decision')} | reasoning_len={len(reasoning_content)}")

    def record_tool_call(
        self,
        agent_id: str,
        tool_name: str,       # 'web_search' | 'baostock_query' | ...
        query: str,
        results: Any,
        elapsed_s: float = 0.0,
        success: bool = True,
        error: str = '',
    ):
        event = {
            'type': 'TOOL_CALL',
            'ts': datetime.now().isoformat(),
            'agent_id': agent_id,
            'tool_name': tool_name,
            'query': query,
            'elapsed_s': round(elapsed_s, 2),
            'success': success,
            'error': error,
            'results_preview': str(results)[:600] if results else '',
            'results_full': results,
        }
        self.events.append(event)
        logger.info(f"[Trace] TOOL_CALL | {agent_id} | {tool_name} | query={query[:60]} | ok={success}")

    def record_debate_round(
        self,
        round_num: int,
        challenger: str,
        vote_before: Dict[str, int],
        vote_after: Dict[str, int],
        responses: Dict[str, Dict],       # {agent_id -> updated opinion}
        position_changes: List[Dict],
        reasoning_map: Dict[str, str],    # {agent_id -> reasoning_content}
        prompt_map: Dict[str, str],       # {agent_id -> prompt}
        raw_map: Dict[str, str],          # {agent_id -> raw LLM response}
    ):
        event = {
            'type': 'DEBATE_ROUND',
            'ts': datetime.now().isoformat(),
            'round_num': round_num,
            'challenger': challenger,
            'vote_before': vote_before,
            'vote_after': vote_after,
            'position_changes': position_changes,
            'per_expert': {
                aid: {
                    'decision': responses.get(aid, {}).get('decision'),
                    'thesis_preview': responses.get(aid, {}).get('thesis', '')[:200],
                    'debate_response': responses.get(aid, {}).get('debate_response', {}),
                    'reasoning_preview': reasoning_map.get(aid, '')[:500],
                    'reasoning_full': reasoning_map.get(aid, ''),
                    'prompt_full': prompt_map.get(aid, ''),
                    'raw_response': raw_map.get(aid, ''),
                }
                for aid in responses
            },
        }
        self.events.append(event)
        logger.info(f"[Trace] DEBATE_ROUND {round_num} | changes={len(position_changes)} | "
                    f"votes {vote_before} → {vote_after}")

    def record_committee_final(
        self,
        research_action: str,
        hold_sub: str,
        final_action: str,
        votes: Dict[str, int],
        rank_score: float,
        confidence: float,
        debate_influenced: bool,
    ):
        event = {
            'type': 'COMMITTEE_FINAL',
            'ts': datetime.now().isoformat(),
            'research_action': research_action,
            'hold_sub_state': hold_sub,
            'final_action': final_action,
            'votes': votes,
            'rank_score': rank_score,
            'confidence': confidence,
            'debate_influenced': debate_influenced,
        }
        self.events.append(event)
        logger.info(f"[Trace] COMMITTEE_FINAL | research={research_action}({hold_sub}) final={final_action} score={rank_score:.1f}")

    # ──────────────────────────────────────────────────────────
    # 保存
    # ──────────────────────────────────────────────────────────

    def save_all(self) -> Dict[str, str]:
        """保存 JSONL + Markdown 报告，返回文件路径字典"""
        jsonl_path = os.path.join(self.output_dir, f"{self.session_id}.jsonl")
        md_path    = os.path.join(self.output_dir, f"{self.session_id}.md")

        # JSONL 原始轨迹
        with open(jsonl_path, 'w', encoding='utf-8') as f:
            for evt in self.events:
                f.write(json.dumps(evt, ensure_ascii=False) + '\n')

        # Markdown 可读报告
        md = self._build_markdown()
        with open(md_path, 'w', encoding='utf-8') as f:
            f.write(md)

        logger.info(f"[Trace] Saved JSONL → {jsonl_path}")
        logger.info(f"[Trace] Saved MD   → {md_path}")
        return {'jsonl': jsonl_path, 'md': md_path}

    # ──────────────────────────────────────────────────────────
    # Markdown 生成
    # ──────────────────────────────────────────────────────────

    def _build_markdown(self) -> str:
        lines = [
            f"# 专家委员会全程轨迹报告",
            f"**股票**: {self.stock}  **日期**: {self.asof}",
            f"**会话ID**: {self.session_id}",
            f"**开始时间**: {self.started_at}",
            f"**事件总数**: {len(self.events)}",
            "",
            "---",
            "",
        ]

        # 目录
        lines += [
            "## 目录",
            "1. [独立分析阶段](#独立分析阶段)",
            "2. [工具调用记录](#工具调用记录)",
            "3. [辩论轨迹](#辩论轨迹)",
            "4. [最终委员会决策](#最终委员会决策)",
            "",
            "---",
            "",
        ]

        expert_events  = [e for e in self.events if e['type'] == 'EXPERT_ANALYSIS' and 'independent' in e.get('phase','')]
        tool_events    = [e for e in self.events if e['type'] == 'TOOL_CALL']
        debate_events  = [e for e in self.events if e['type'] == 'DEBATE_ROUND']
        final_events   = [e for e in self.events if e['type'] == 'COMMITTEE_FINAL']

        # ── 1. 独立分析 ──
        lines += ["## 独立分析阶段", ""]
        for evt in expert_events:
            lines += self._render_expert_analysis(evt)

        # ── 2. 工具调用 ──
        lines += ["## 工具调用记录", ""]
        if tool_events:
            for evt in tool_events:
                lines += self._render_tool_call(evt)
        else:
            lines.append("*本次未记录到工具调用（搜索结果在日志中）*")
        lines.append("")

        # ── 3. 辩论轨迹 ──
        lines += ["## 辩论轨迹", ""]
        for evt in debate_events:
            lines += self._render_debate_round(evt)

        # ── 4. 最终决策 ──
        lines += ["## 最终委员会决策", ""]
        for evt in final_events:
            lines += self._render_committee_final(evt)

        return "\n".join(lines)

    def _render_expert_analysis(self, evt: Dict) -> List[str]:
        aid   = evt['agent_id']
        dec   = evt.get('parsed_decision', '?')
        conf  = evt.get('parsed_confidence', 0)
        score = evt.get('parsed_rank_score') or 0
        model = evt.get('model', '')
        elapsed = evt.get('elapsed_s') or 0.0
        reasoning = evt.get('reasoning_content', '')
        thesis = evt.get('parsed_thesis', '')
        conf = conf or 0.0

        lines = [
            f"### {aid}（{model}）",
            f"**决策**: {dec}  **置信度**: {conf:.0%}  **评分**: {score}  **耗时**: {elapsed:.1f}s",
            "",
        ]

        if reasoning:
            lines += [
                "<details>",
                f"<summary>💭 思维链（reasoning_content，{len(reasoning)}字符）</summary>",
                "",
                "```",
                reasoning[:3000] + ("..." if len(reasoning) > 3000 else ""),
                "```",
                "",
                "</details>",
                "",
            ]

        lines += [
            f"**核心论点**: {thesis}",
            "",
            "---",
            "",
        ]
        return lines

    def _render_tool_call(self, evt: Dict) -> List[str]:
        return [
            f"### [{evt['agent_id']}] {evt['tool_name']}",
            f"**查询**: `{evt['query']}`",
            f"**耗时**: {evt['elapsed_s']:.1f}s  **成功**: {'✅' if evt['success'] else '❌'}",
            f"**结果预览**: {evt['results_preview'][:300]}",
            "",
        ]

    def _render_debate_round(self, evt: Dict) -> List[str]:
        rn = evt['round_num']
        challenger = evt.get('challenger', '?')
        vb = evt.get('vote_before', {})
        va = evt.get('vote_after', {})
        changes = evt.get('position_changes', [])
        per_expert = evt.get('per_expert', {})

        lines = [
            f"### Round {rn}",
            f"**质疑者**: {challenger}",
            f"**投票变化**: BUY {vb.get('BUY',0)}→{va.get('BUY',0)} | "
            f"HOLD {vb.get('HOLD',0)}→{va.get('HOLD',0)} | "
            f"REJECT {vb.get('REJECT',0)}→{va.get('REJECT',0)}",
            "",
        ]

        if changes:
            lines.append("**⚡ 立场变化**:")
            for c in changes:
                lines.append(f"- **{c['expert']}**: {c['from']} → {c['to']}  （被 {c.get('convinced_by','?')} 说服）")
            lines.append("")

        for aid, data in per_expert.items():
            dec = data.get('decision', '?')
            dr  = data.get('debate_response', {})
            challenged_arg = dr.get('challenged_argument', '') if dr else ''
            counter        = dr.get('your_counter', '') if dr else ''
            reasoning_preview = data.get('reasoning_preview', '')

            lines.append(f"#### {aid}: {dec}")
            if challenged_arg and challenged_arg not in ('无', 'null', ''):
                lines.append(f"- 质疑: {challenged_arg[:150]}")
            if counter:
                lines.append(f"- 回应: {counter[:150]}")
            if reasoning_preview:
                lines += [
                    "<details>",
                    "<summary>💭 思维链预览</summary>",
                    "",
                    "```",
                    reasoning_preview,
                    "```",
                    "</details>",
                ]
            lines.append("")

        lines += ["---", ""]
        return lines

    def _render_committee_final(self, evt: Dict) -> List[str]:
        votes = evt.get('votes', {})
        return [
            f"| 项目 | 值 |",
            f"|------|-----|",
            f"| 研究层决策 | {evt.get('research_action')} ({evt.get('hold_sub_state') or '-'}) |",
            f"| 最终决策 | **{evt.get('final_action')}** |",
            f"| 研究层投票 | BUY={votes.get('BUY',0)} HOLD={votes.get('HOLD',0)} REJECT={votes.get('REJECT',0)} |",
            f"| 综合评分 | {evt.get('rank_score',0):.1f}/100 |",
            f"| 置信度 | {evt.get('confidence',0):.1%} |",
            f"| 辩论改变决策 | {'是' if evt.get('debate_influenced') else '否'} |",
            "",
        ]
