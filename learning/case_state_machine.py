"""
Case State Machine — 案例运行状态机

明确的状态转移，替代隐式的函数调用流。

状态：
  INIT → FACT_BUILDING → INITIAL_ANALYSIS → DISPUTE_EXTRACTION
  → TASK_PLANNING → RESEARCH_EXECUTION → BELIEF_UPDATE
  → DECISION_SYNTHESIS → META_EVALUATION → MEMORY_WRITEBACK → DONE

每个状态有：
  - 进入条件
  - 执行内容
  - 退出条件
  - 可回退到的状态（如 BELIEF_UPDATE → RESEARCH_EXECUTION 循环）
"""
import logging
from enum import Enum
from typing import Dict, Any, List, Optional, Callable
from datetime import datetime

logger = logging.getLogger(__name__)


class CaseState(Enum):
    INIT = 'INIT'
    FACT_BUILDING = 'FACT_BUILDING'
    INITIAL_ANALYSIS = 'INITIAL_ANALYSIS'
    DISPUTE_EXTRACTION = 'DISPUTE_EXTRACTION'
    TASK_PLANNING = 'TASK_PLANNING'
    RESEARCH_EXECUTION = 'RESEARCH_EXECUTION'
    BELIEF_UPDATE = 'BELIEF_UPDATE'
    DECISION_SYNTHESIS = 'DECISION_SYNTHESIS'
    META_EVALUATION = 'META_EVALUATION'
    MEMORY_WRITEBACK = 'MEMORY_WRITEBACK'
    DONE = 'DONE'
    ERROR = 'ERROR'


# 合法的状态转移
VALID_TRANSITIONS = {
    CaseState.INIT: [CaseState.FACT_BUILDING, CaseState.ERROR],
    CaseState.FACT_BUILDING: [CaseState.INITIAL_ANALYSIS, CaseState.ERROR],
    CaseState.INITIAL_ANALYSIS: [CaseState.DISPUTE_EXTRACTION, CaseState.ERROR],
    CaseState.DISPUTE_EXTRACTION: [CaseState.TASK_PLANNING, CaseState.DECISION_SYNTHESIS, CaseState.ERROR],
    CaseState.TASK_PLANNING: [CaseState.RESEARCH_EXECUTION, CaseState.ERROR],
    CaseState.RESEARCH_EXECUTION: [CaseState.BELIEF_UPDATE, CaseState.ERROR],
    CaseState.BELIEF_UPDATE: [
        CaseState.DECISION_SYNTHESIS,   # 正常前进
        CaseState.RESEARCH_EXECUTION,   # 回退：新证据触发新任务
        CaseState.ERROR,
    ],
    CaseState.DECISION_SYNTHESIS: [CaseState.META_EVALUATION, CaseState.ERROR],
    CaseState.META_EVALUATION: [CaseState.MEMORY_WRITEBACK, CaseState.ERROR],
    CaseState.MEMORY_WRITEBACK: [CaseState.DONE, CaseState.ERROR],
    CaseState.DONE: [],
    CaseState.ERROR: [CaseState.DONE],  # 错误后可以标记完成
}

# 状态到现有 Pipeline Phase 的映射
STATE_TO_PHASE = {
    CaseState.INIT: 'Phase 0: 初始化',
    CaseState.FACT_BUILDING: 'Phase 0.5~0.8: 研究简报 + 秘书团基础分析',
    CaseState.INITIAL_ANALYSIS: 'Phase 1: 独立分析',
    CaseState.DISPUTE_EXTRACTION: 'Phase 1.5~1.8: 证据缺口 + 研究补充 + Gap Hunter',
    CaseState.TASK_PLANNING: 'Phase 1.6: 专家数据请求',
    CaseState.RESEARCH_EXECUTION: 'Phase 2: 辩论',
    CaseState.BELIEF_UPDATE: 'Phase 2.5: 信念更新（NEW）',
    CaseState.DECISION_SYNTHESIS: 'Phase 3~4: 研究层+交易层聚合',
    CaseState.META_EVALUATION: 'Phase 5: 元评价（NEW）',
    CaseState.MEMORY_WRITEBACK: 'Phase 6: 记忆写入（NEW）',
    CaseState.DONE: '完成',
}


class CaseContext:
    """
    案例运行上下文，管理状态转移和执行日志。

    用法：
        ctx = CaseContext(case_id='sz_000973_2025-04-15', ...)
        ctx.transition_to(CaseState.FACT_BUILDING)
        # ... 执行 ...
        ctx.transition_to(CaseState.INITIAL_ANALYSIS)
    """

    def __init__(
        self,
        case_id: str,
        ticker: str = '',
        asof_date: str = '',
        mode: str = 'committee',
    ):
        self.case_id = case_id
        self.ticker = ticker
        self.asof_date = asof_date
        self.mode = mode
        self.state = CaseState.INIT
        self.state_log: List[Dict[str, Any]] = []
        self.started_at = datetime.now().isoformat()
        self.finished_at: Optional[str] = None
        self.research_loops: int = 0     # BELIEF_UPDATE → RESEARCH_EXECUTION 回退次数
        self.max_research_loops: int = 2  # 最多回退2次

        self._log_transition(CaseState.INIT, 'case created')

    def transition_to(self, new_state: CaseState, reason: str = '') -> bool:
        """
        尝试状态转移，返回是否成功。

        如果转移非法，记录错误但不抛异常。
        """
        valid_next = VALID_TRANSITIONS.get(self.state, [])
        if new_state not in valid_next:
            logger.warning(
                f"[StateMachine] Invalid transition: {self.state.value} → {new_state.value} "
                f"(valid: {[s.value for s in valid_next]})"
            )
            self._log_transition(new_state, f'BLOCKED: {reason}', success=False)
            return False

        # 检查回退限制
        if (self.state == CaseState.BELIEF_UPDATE
                and new_state == CaseState.RESEARCH_EXECUTION):
            if self.research_loops >= self.max_research_loops:
                logger.info(
                    f"[StateMachine] Research loop limit reached ({self.max_research_loops}), "
                    f"forcing forward to DECISION_SYNTHESIS"
                )
                self._log_transition(
                    CaseState.DECISION_SYNTHESIS,
                    f'research loop limit reached, forced forward',
                )
                self.state = CaseState.DECISION_SYNTHESIS
                return True
            self.research_loops += 1

        old_state = self.state
        self.state = new_state
        self._log_transition(new_state, reason)

        if new_state == CaseState.DONE:
            self.finished_at = datetime.now().isoformat()

        logger.info(
            f"[StateMachine] {old_state.value} → {new_state.value}"
            + (f' ({reason})' if reason else '')
        )
        return True

    def should_loop_research(self, belief_update_report: List[Dict]) -> bool:
        """
        根据信念更新结果判断是否需要回退到 RESEARCH_EXECUTION。

        条件：
          - Rule A 触发了（前提被反证，需要更多证据）
          - 且回退次数未超限
        """
        if self.research_loops >= self.max_research_loops:
            return False

        rule_a_triggered = any(
            t.get('rule') == 'A_premise_refuted' for t in belief_update_report
        )
        return rule_a_triggered

    def to_dict(self) -> Dict[str, Any]:
        return {
            'case_id': self.case_id,
            'ticker': self.ticker,
            'asof_date': self.asof_date,
            'mode': self.mode,
            'current_state': self.state.value,
            'started_at': self.started_at,
            'finished_at': self.finished_at,
            'research_loops': self.research_loops,
            'state_log': self.state_log,
        }

    def get_progress_text(self) -> str:
        """获取当前进度文本"""
        phase = STATE_TO_PHASE.get(self.state, self.state.value)
        return f"[{self.case_id}] {phase} (loop {self.research_loops}/{self.max_research_loops})"

    def _log_transition(self, new_state: CaseState, reason: str, success: bool = True):
        self.state_log.append({
            'from': self.state.value if hasattr(self, 'state') else 'NONE',
            'to': new_state.value,
            'reason': reason,
            'success': success,
            'timestamp': datetime.now().isoformat(),
        })
