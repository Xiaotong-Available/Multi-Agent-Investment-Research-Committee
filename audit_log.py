"""
决策审计日志 - 工业化稳定性保障

记录每一次委员会决策的完整上下文，支持：
- 决策复盘与追责
- 性能指标统计（胜率、收益）
- 异常检测与告警
- 决策幂等性验证（相同输入应产生相同输出）
"""
import json
import os
import hashlib
import logging
from datetime import datetime
from typing import Dict, Any, Optional, List
import config

logger = logging.getLogger(__name__)

AUDIT_DIR = os.path.join(config.OUTPUT_DIR, "audit")
os.makedirs(AUDIT_DIR, exist_ok=True)

AUDIT_LOG_FILE   = os.path.join(AUDIT_DIR, "decisions.jsonl")
OUTCOME_LOG_FILE = os.path.join(AUDIT_DIR, "outcomes.jsonl")
ALERT_LOG_FILE   = os.path.join(AUDIT_DIR, "alerts.jsonl")


# ======================================================================
# 核心审计函数
# ======================================================================

def log_decision(
    committee_result: Dict[str, Any],
    evidence_pack: Dict[str, Any],
    mode: str = "standard",
) -> str:
    """
    记录一次委员会决策到审计日志。

    Args:
        committee_result: run_committee 或 run_committee_with_debate 的返回值
        evidence_pack: 该决策使用的证据包
        mode: "standard" 或 "debate"

    Returns:
        decision_id (用于后续关联 outcome)
    """
    code    = evidence_pack.get('code', 'unknown')
    asof    = evidence_pack.get('asof_date', 'unknown')
    action  = committee_result.get('committee_decision', {}).get('action', 'unknown')
    score   = committee_result.get('committee_decision', {}).get('rank_score', 0)
    conf    = committee_result.get('committee_decision', {}).get('confidence', 0)

    # 生成幂等性哈希（相同 code+asof+key_metrics 应对应相同决策）
    key_metrics = evidence_pack.get('key_metrics', {})
    fingerprint_src = json.dumps(
        {'code': code, 'asof': asof, 'close': key_metrics.get('close'), 'pe': key_metrics.get('peTTM')},
        sort_keys=True
    )
    decision_id = hashlib.md5(fingerprint_src.encode()).hexdigest()[:12]

    # 辩论摘要（仅 debate 模式）
    debate_info = {}
    if mode == "debate":
        debate_info = {
            'debate_rounds':    committee_result.get('committee_decision', {}).get('debate_rounds', 0),
            'debate_influenced': committee_result.get('committee_decision', {}).get('debate_influenced', False),
            'position_changes': committee_result.get('position_changes', []),
            'initial_votes':    committee_result.get('debate_summary', {}).get('initial_votes', {}),
            'final_votes':      committee_result.get('debate_summary', {}).get('final_votes', {}),
        }

    dec = committee_result.get('committee_decision', {})
    entry = {
        'decision_id':   decision_id,
        'timestamp':     datetime.now().isoformat(),
        'code':          code,
        'asof':          asof,
        'mode':          mode,
        'action':        action,
        'fundamental_verdict': dec.get('fundamental_verdict', action),
        'positioning_verdict': dec.get('positioning_verdict', '?'),
        'trading_verdict':     dec.get('trading_verdict', '?'),
        'rank_score':    round(score, 2),
        'confidence':    round(conf, 3),
        'research_votes': committee_result.get('research_decision', {}).get('votes', {}),
        'debate_info':   debate_info,
        'trade_plan':    committee_result.get('trading_decision', {}),
        'key_metrics_snapshot': {
            'close':     key_metrics.get('close'),
            'peTTM':     key_metrics.get('peTTM'),
            'pbMRQ':     key_metrics.get('pbMRQ'),
            'roeAvg':    key_metrics.get('roeAvg'),
            'risk_score': evidence_pack.get('overall_risk_score'),
        },
        'signals_triggered': [
            k for k, v in evidence_pack.get('signals', {}).items()
            if isinstance(v, dict) and v.get('triggered', False)
        ],
    }

    _append_jsonl(AUDIT_LOG_FILE, entry)
    logger.info(f"[Audit] Decision logged: {decision_id} | {code} {asof} → {action} (score={score:.1f})")
    return decision_id


def log_outcome(
    decision_id: str,
    code: str,
    asof: str,
    action: str,
    return_5d:  Optional[float] = None,
    return_20d: Optional[float] = None,
    return_60d: Optional[float] = None,
    hit_stop_loss:   bool = False,
    hit_take_profit: bool = False,
    notes: str = "",
) -> None:
    """
    记录决策事后收益（用于持续评估专家质量）。

    Args:
        decision_id: log_decision 返回的 ID
        code: 股票代码
        asof: 决策日期
        action: 当时决策 (BUY/HOLD/REJECT)
        return_5d/20d/60d: 决策后 N 日收益率
        hit_stop_loss: 是否触发止损
        hit_take_profit: 是否触发止盈
        notes: 备注
    """
    entry = {
        'decision_id':    decision_id,
        'timestamp':      datetime.now().isoformat(),
        'code':           code,
        'asof':           asof,
        'action':         action,
        'return_5d':      return_5d,
        'return_20d':     return_20d,
        'return_60d':     return_60d,
        'hit_stop_loss':  hit_stop_loss,
        'hit_take_profit': hit_take_profit,
        'correct':        _is_correct(action, return_20d),
        'notes':          notes,
    }
    _append_jsonl(OUTCOME_LOG_FILE, entry)
    logger.info(f"[Audit] Outcome logged: {decision_id} | {return_20d=:.2%}" if return_20d else
                f"[Audit] Outcome logged: {decision_id}")


def log_alert(
    alert_type: str,
    code: str,
    asof: str,
    message: str,
    severity: str = "warning",
    context: Optional[Dict] = None,
) -> None:
    """
    记录异常告警（数据质量、模型异常、API失败等）。

    severity: "info" | "warning" | "error" | "critical"
    """
    entry = {
        'timestamp': datetime.now().isoformat(),
        'type':      alert_type,
        'severity':  severity,
        'code':      code,
        'asof':      asof,
        'message':   message,
        'context':   context or {},
    }
    _append_jsonl(ALERT_LOG_FILE, entry)

    log_fn = {
        'info':     logger.info,
        'warning':  logger.warning,
        'error':    logger.error,
        'critical': logger.critical,
    }.get(severity, logger.warning)
    log_fn(f"[Alert:{severity.upper()}] {alert_type} | {code} {asof}: {message}")


# ======================================================================
# 统计分析
# ======================================================================

def compute_performance_stats(last_n: int = 100) -> Dict[str, Any]:
    """
    计算最近 N 条决策的性能统计。

    Returns:
        {
          'win_rate': 0.0-1.0,       # BUY决策中盈利比例
          'avg_return_20d': float,   # 平均20日收益
          'debate_win_rate': float,  # 辩论模式的胜率
          'std_win_rate': float,     # 标准模式的胜率
          'total': int,
          'by_action': {...}
        }
    """
    outcomes = _load_jsonl(OUTCOME_LOG_FILE)[-last_n:]
    decisions = {d['decision_id']: d for d in _load_jsonl(AUDIT_LOG_FILE)}

    if not outcomes:
        return {'total': 0, 'win_rate': None, 'avg_return_20d': None}

    buy_returns = []
    debate_correct = []
    std_correct = []
    by_action: Dict[str, List[float]] = {}

    for o in outcomes:
        r = o.get('return_20d')
        action = o.get('action', 'HOLD')
        d = decisions.get(o.get('decision_id'), {})
        mode = d.get('mode', 'standard')

        if r is not None:
            by_action.setdefault(action, []).append(r)
            if action == 'BUY':
                buy_returns.append(r)
                correct = r > 0
                if mode == 'debate':
                    debate_correct.append(correct)
                else:
                    std_correct.append(correct)

    return {
        'total': len(outcomes),
        'win_rate':          _safe_mean([r > 0 for r in buy_returns]),
        'avg_return_20d':    _safe_mean(buy_returns),
        'debate_win_rate':   _safe_mean(debate_correct),
        'std_win_rate':      _safe_mean(std_correct),
        'by_action': {
            k: {'count': len(v), 'avg_return': _safe_mean(v)}
            for k, v in by_action.items()
        },
    }


def get_recent_decisions(n: int = 20) -> List[Dict]:
    """获取最近 N 条决策审计记录"""
    return _load_jsonl(AUDIT_LOG_FILE)[-n:]


def get_recent_alerts(severity_filter: Optional[str] = None, n: int = 50) -> List[Dict]:
    """获取最近告警"""
    alerts = _load_jsonl(ALERT_LOG_FILE)[-n:]
    if severity_filter:
        alerts = [a for a in alerts if a.get('severity') == severity_filter]
    return alerts


def check_idempotency(decision_id: str) -> Dict[str, Any]:
    """
    检查某个 decision_id 是否出现多次（幂等性验证）。
    同一 decision_id 出现多次说明相同条件被重复决策（可能有缓存失效问题）。
    """
    all_decisions = _load_jsonl(AUDIT_LOG_FILE)
    matches = [d for d in all_decisions if d.get('decision_id') == decision_id]
    return {
        'decision_id': decision_id,
        'count': len(matches),
        'idempotent': len(matches) <= 1,
        'records': matches,
    }


# ======================================================================
# 辅助函数
# ======================================================================

def _append_jsonl(filepath: str, entry: Dict) -> None:
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + '\n')
    except Exception as e:
        logger.error(f"[Audit] Failed to write {filepath}: {e}")


def _load_jsonl(filepath: str) -> List[Dict]:
    if not os.path.exists(filepath):
        return []
    records = []
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except Exception as e:
        logger.error(f"[Audit] Failed to read {filepath}: {e}")
    return records


def _is_correct(action: str, return_20d: Optional[float]) -> Optional[bool]:
    if return_20d is None:
        return None
    if action == 'BUY':
        return return_20d > 0
    if action == 'REJECT':
        return return_20d < 0
    return None  # HOLD 中性，不计入胜率


def _safe_mean(lst: List) -> Optional[float]:
    if not lst:
        return None
    return sum(lst) / len(lst)
