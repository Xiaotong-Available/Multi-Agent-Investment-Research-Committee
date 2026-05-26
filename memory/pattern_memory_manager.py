"""
Pattern Memory Manager — 跨案例推演模式记忆

每次案例结束后，自动抽取：
  - 当前案例的机制标签
  - 最终主路径是否兑现
  - 哪条路径被证实/被否
  - 哪些 early signals 最有用
  - 哪些推演失败

并写入可检索、可复用的 pattern memory。

存储：JSON 文件 output/memory/inference_patterns.json
"""
import json
import logging
import os
from typing import Dict, Any, List, Optional, Set
from datetime import datetime

logger = logging.getLogger(__name__)

DEFAULT_PATTERN_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), 'output', 'memory', 'inference_patterns.json'
)

# ── 种子模式 ──────────────────────────────────────────────────
SEED_PATTERNS: List[Dict[str, Any]] = [
    {
        'pattern_id': 'state_owned_dividend_repair',
        'case_ids': [],
        'pattern_summary': '高股息央企在盈利修复初期出现中期配置价值，但长期仍受财务结构约束',
        'common_signals': ['股息率高', '估值分位低', '盈利修复', '高杠杆', '央企属性'],
        'key_branch_variables': ['CFO修复是否持续', '利息保障倍数是否恶化', '红利风格偏好是否持续'],
        'dominant_mechanism_ids': ['coal_to_thermal_margin', 'rate_down_dividend_revalue',
                                   'soe_revaluation', 'leverage_roe_amplifier'],
        'historical_outcomes': ['中期估值修复20-40%', '长期受资本开支和高杠杆拖累'],
        'validated': False,
        'version': 1,
    },
    {
        'pattern_id': 'cyclical_profit_recovery',
        'case_ids': [],
        'pattern_summary': '周期股在PPI上行+补库阶段盈利弹性大，但需区分持续性vs脉冲式',
        'common_signals': ['PPI上行', '产能利用率回升', '库存低位', '毛利率扩张'],
        'key_branch_variables': ['需求是否持续', '库存周期阶段', '产能释放节奏'],
        'dominant_mechanism_ids': ['ppi_to_industrial_profit'],
        'historical_outcomes': ['持续性修复→估值+盈利双击', '脉冲式→仅一个季度反弹后回落'],
        'validated': False,
        'version': 1,
    },
    {
        'pattern_id': 'transformation_narrative_lead',
        'case_ids': [],
        'pattern_summary': '转型叙事先行但盈利兑现滞后的企业，短期可能享受估值溢价，但中期面临证伪风险',
        'common_signals': ['转型战略公告', '资本开支大幅增加', '新业务收入占比低', '旧业务承压'],
        'key_branch_variables': ['新业务ROIC', '转型进度兑现', '旧业务现金流支撑'],
        'dominant_mechanism_ids': ['transformation_capex_fcf_mismatch'],
        'historical_outcomes': ['成功转型→长期估值重塑', '失败→资产减值+估值回落'],
        'validated': False,
        'version': 1,
    },
]


class PatternMemoryManager:
    """
    推演模式记忆管理器。

    功能：
      - 检索历史推演模式（按信号/机制/标签匹配）
      - 写入新模式（案例结束后自动抽取）
      - 更新已有模式（追加 case_id, 更新 outcomes）
      - 与 mechanism_library 互链
    """

    def __init__(self, pattern_path: str = DEFAULT_PATTERN_PATH):
        self.pattern_path = pattern_path
        os.makedirs(os.path.dirname(pattern_path), exist_ok=True)
        self._patterns: List[Dict[str, Any]] = self._load()

        if not self._patterns:
            self._patterns = [dict(p) for p in SEED_PATTERNS]
            self._save()
            logger.info(f"[PatternMemory] Seeded {len(SEED_PATTERNS)} patterns")

    # ── 检索 ──────────────────────────────────────────────────

    def search(
        self,
        signals: Optional[List[str]] = None,
        mechanism_ids: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        top_k: int = 3,
    ) -> List[Dict[str, Any]]:
        """
        按信号/机制/标签检索匹配的推演模式。

        打分：
          - 信号命中 +3/个
          - 机制ID命中 +5/个
          - 标签命中 +2/个
          - validated +5
        """
        scored = []
        for p in self._patterns:
            score = 0.0

            # 信号匹配
            if signals:
                p_signals = set(p.get('common_signals', []))
                for s in signals:
                    for ps in p_signals:
                        if s in ps or ps in s:
                            score += 3
                            break

            # 机制ID匹配
            if mechanism_ids:
                p_mechs = set(p.get('dominant_mechanism_ids', []))
                overlap = set(mechanism_ids) & p_mechs
                score += len(overlap) * 5

            # 标签匹配（用common_signals + pattern_summary做模糊匹配）
            if tags:
                text_blob = ' '.join([
                    p.get('pattern_summary', ''),
                    ' '.join(p.get('common_signals', [])),
                    ' '.join(p.get('key_branch_variables', [])),
                ])
                for t in tags:
                    if t in text_blob:
                        score += 2

            if p.get('validated'):
                score += 5

            if score > 0:
                scored.append((score, p))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [p for _, p in scored[:top_k]]

    def get_by_id(self, pattern_id: str) -> Optional[Dict[str, Any]]:
        for p in self._patterns:
            if p.get('pattern_id') == pattern_id:
                return p
        return None

    def get_all(self) -> List[Dict[str, Any]]:
        return list(self._patterns)

    # ── 写入/更新 ──────────────────────────────────────────────

    def write_pattern(
        self,
        pattern_id: str,
        case_id: str,
        pattern_summary: str,
        common_signals: List[str],
        key_branch_variables: List[str],
        dominant_mechanism_ids: Optional[List[str]] = None,
        historical_outcomes: Optional[List[str]] = None,
    ) -> str:
        """
        写入或更新一个推演模式。

        若 pattern_id 已存在 → 追加 case_id / 合并 signals / 版本+1
        若不存在 → 创建新模式

        Returns: 'created' / 'updated'
        """
        existing = self.get_by_id(pattern_id)
        if existing:
            # 追加 case_id
            cases = existing.get('case_ids', [])
            if case_id and case_id not in cases:
                cases.append(case_id)
                existing['case_ids'] = cases

            # 合并 signals
            existing['common_signals'] = list(set(
                existing.get('common_signals', []) + common_signals
            ))
            existing['key_branch_variables'] = list(set(
                existing.get('key_branch_variables', []) + key_branch_variables
            ))
            if dominant_mechanism_ids:
                existing['dominant_mechanism_ids'] = list(set(
                    existing.get('dominant_mechanism_ids', []) + dominant_mechanism_ids
                ))
            if historical_outcomes:
                existing['historical_outcomes'] = list(set(
                    existing.get('historical_outcomes', []) + historical_outcomes
                ))

            existing['version'] = existing.get('version', 1) + 1
            self._save()
            logger.info(f"[PatternMemory] Updated: {pattern_id} (v{existing['version']}, {len(cases)} cases)")
            return 'updated'
        else:
            new_p = {
                'pattern_id': pattern_id,
                'case_ids': [case_id] if case_id else [],
                'pattern_summary': pattern_summary,
                'common_signals': common_signals,
                'key_branch_variables': key_branch_variables,
                'dominant_mechanism_ids': dominant_mechanism_ids or [],
                'historical_outcomes': historical_outcomes or [],
                'validated': False,
                'version': 1,
            }
            self._patterns.append(new_p)
            self._save()
            logger.info(f"[PatternMemory] Created: {pattern_id}")
            return 'created'

    def record_outcome(
        self,
        pattern_id: str,
        case_id: str,
        outcome_description: str,
        scenario_validated: Optional[str] = None,
        scenario_falsified: Optional[str] = None,
        useful_early_signals: Optional[List[str]] = None,
        inference_failures: Optional[List[str]] = None,
    ):
        """
        案例结束后记录推演结果回溯。

        Args:
            pattern_id: 被匹配的模式ID
            case_id: 本次案例ID
            outcome_description: 实际结局描述
            scenario_validated: 被验证的情景路径名
            scenario_falsified: 被否定的情景路径名
            useful_early_signals: 最有用的早期信号
            inference_failures: 推演失败点
        """
        p = self.get_by_id(pattern_id)
        if not p:
            return

        outcomes_log = p.setdefault('outcomes_log', [])
        outcomes_log.append({
            'case_id': case_id,
            'timestamp': datetime.now().isoformat(),
            'outcome': outcome_description,
            'scenario_validated': scenario_validated,
            'scenario_falsified': scenario_falsified,
            'useful_early_signals': useful_early_signals or [],
            'inference_failures': inference_failures or [],
        })
        p['outcomes_log'] = outcomes_log[-10:]  # 保留最近10条

        # 如果有3+案例验证同一模式，标记为 validated
        if len(p.get('case_ids', [])) >= 3:
            p['validated'] = True

        self._save()
        logger.info(f"[PatternMemory] Recorded outcome for {pattern_id}/{case_id}")

    # ── 内部方法 ──────────────────────────────────────────────

    def _load(self) -> List[Dict[str, Any]]:
        if os.path.exists(self.pattern_path):
            try:
                with open(self.pattern_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    return data if isinstance(data, list) else []
            except Exception as e:
                logger.warning(f"[PatternMemory] Load failed: {e}")
        return []

    def _save(self):
        try:
            with open(self.pattern_path, 'w', encoding='utf-8') as f:
                json.dump(self._patterns, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"[PatternMemory] Save failed: {e}")
