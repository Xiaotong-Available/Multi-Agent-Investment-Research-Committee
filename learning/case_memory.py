"""
CaseMemoryManager — 案例经验存储与检索

三层记忆：
  1. Case Memory:    按案例存储（tags、争议、lessons、证据价值）
  2. Pattern Memory: 跨案例抽象模式（并购→优先做pro forma）
  3. Policy Memory:  系统级调度规则（并购+高估值→提高DataSecretary优先级）

存储：JSON 文件，按 case_id 索引
检索：按 tags 匹配 + 相似度排序
"""
import json
import logging
import os
from typing import Dict, Any, List, Optional, Set
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# 默认存储目录
DEFAULT_MEMORY_DIR = os.path.join(os.path.dirname(__file__), 'output', 'memory')


class CaseMemoryManager:
    """
    案例经验管理器。

    用法：
        mem = CaseMemoryManager()
        # 写入
        mem.write_case(case_id, meta_eval_result, case_tags, belief_states)
        # 检索
        relevant = mem.recall(tags=['merger', 'high_valuation'], top_k=3)
        policies = mem.get_active_policies(tags=['merger'])
    """

    def __init__(self, memory_dir: str = DEFAULT_MEMORY_DIR):
        self.memory_dir = memory_dir
        self._case_dir = os.path.join(memory_dir, 'cases')
        self._pattern_file = os.path.join(memory_dir, 'patterns.json')
        self._policy_file = os.path.join(memory_dir, 'policies.json')

        # 确保目录存在
        os.makedirs(self._case_dir, exist_ok=True)

        # 缓存
        self._patterns: List[Dict] = self._load_json(self._pattern_file, [])
        self._policies: List[Dict] = self._load_json(self._policy_file, [])

    # ══════════════════════════════════════════════════════════
    # Case Memory: 写入
    # ══════════════════════════════════════════════════════════

    def write_case(
        self,
        case_id: str,
        meta_eval_result: Dict[str, Any],
        case_tags: List[str],
        belief_states: Optional[Dict[str, Dict]] = None,
        core_disputes: Optional[List[Dict]] = None,
        final_action: str = '',
    ) -> Dict[str, Any]:
        """
        将一次案例的经验写入记忆。

        Args:
            case_id: 案例ID（如 sz_000973_2025-04-15）
            meta_eval_result: MetaEvaluator 的输出
            case_tags: 案例标签（如 ['merger', 'high_valuation', 'chemical']）
            belief_states: 最终 belief state 字典
            core_disputes: 核心争议列表
            final_action: 最终决策

        Returns:
            写入的 case memory 对象
        """
        case_memory = {
            'case_id': case_id,
            'timestamp': datetime.now().isoformat(),
            'tags': case_tags,
            'final_action': final_action,
            'process_score': meta_eval_result.get('process_score', 0),
            'dimension_scores': meta_eval_result.get('dimension_scores', {}),
            'lessons': meta_eval_result.get('lessons', []),
            'policy_updates': meta_eval_result.get('policy_updates', []),
            'major_failures': meta_eval_result.get('major_failures', []),
            'major_successes': meta_eval_result.get('major_successes', []),
            'core_disputes': [
                {
                    'question': d.get('question', ''),
                    'why_it_matters': d.get('why_it_matters', ''),
                }
                for d in (core_disputes or [])
            ],
            'belief_snapshot': self._compress_beliefs(belief_states) if belief_states else {},
        }

        # 写入文件
        safe_id = case_id.replace('/', '_').replace('\\', '_')
        path = os.path.join(self._case_dir, f'{safe_id}.json')
        self._save_json(path, case_memory)

        # 从 policy_updates 中提取并合并到全局 policies
        for pu in meta_eval_result.get('policy_updates', []):
            self._merge_policy(pu, case_tags)

        # 尝试从 lessons 中提取 patterns
        self._extract_patterns(case_memory)

        logger.info(
            f"[CaseMemory] Written: {case_id} "
            f"(tags={case_tags}, score={case_memory['process_score']:.2f})"
        )
        return case_memory

    # ══════════════════════════════════════════════════════════
    # Case Memory: 检索
    # ══════════════════════════════════════════════════════════

    def recall(
        self, tags: List[str], top_k: int = 3,
    ) -> List[Dict[str, Any]]:
        """
        根据标签检索相关案例经验。

        匹配逻辑：tags 交集越多越相关，process_score 作为次排序。
        """
        cases = self._load_all_cases()
        if not cases:
            return []

        tag_set = set(tags)
        scored = []
        for c in cases:
            c_tags = set(c.get('tags', []))
            overlap = len(tag_set & c_tags)
            if overlap == 0:
                continue
            # 得分 = tag重叠数 * 10 + process_score
            score = overlap * 10 + c.get('process_score', 0)
            scored.append((score, c))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [c for _, c in scored[:top_k]]

    def get_active_policies(
        self, tags: List[str],
    ) -> List[Dict[str, Any]]:
        """
        获取对当前案例生效的策略。

        匹配逻辑：policy 的 if_case_tags 与当前 tags 有交集即生效。
        """
        tag_set = set(tags)
        active = []
        for p in self._policies:
            p_tags = set(p.get('if_case_tags', []))
            if p_tags & tag_set:
                active.append(p)
        return active

    def get_relevant_lessons(
        self, tags: List[str], top_k: int = 5,
    ) -> List[str]:
        """获取与当前标签相关的历史教训"""
        cases = self.recall(tags, top_k=top_k)
        lessons = []
        seen = set()
        for c in cases:
            for l in c.get('lessons', []):
                if l not in seen:
                    lessons.append(l)
                    seen.add(l)
        return lessons[:top_k]

    def get_relevant_patterns(
        self, tags: List[str],
    ) -> List[Dict[str, Any]]:
        """获取匹配当前标签的跨案例模式"""
        tag_set = set(tags)
        matched = []
        for p in self._patterns:
            trigger_tags = set(p.get('trigger_tags', []))
            if trigger_tags & tag_set:
                matched.append(p)
        return matched

    # ══════════════════════════════════════════════════════════
    # Pattern 提取
    # ══════════════════════════════════════════════════════════

    def _extract_patterns(self, case_memory: Dict[str, Any]):
        """从案例经验中尝试提取跨案例模式"""
        tags = set(case_memory.get('tags', []))
        lessons = case_memory.get('lessons', [])

        # 预定义的模式提取规则
        pattern_rules = [
            {
                'trigger_tags': {'merger', 'acquisition', '并购', '重组'},
                'pattern_id': 'merger_valuation_distortion',
                'recommended_actions': [
                    '优先做 pro forma earnings',
                    '优先算 forward PE',
                    '不要直接用 TTM PE 下结论',
                    '检查商誉占比和一次性损益',
                ],
            },
            {
                'trigger_tags': {'high_valuation', '高估值'},
                'pattern_id': 'high_valuation_verification',
                'recommended_actions': [
                    '必须计算 forward PE',
                    '检查估值扩张是否由盈利驱动',
                    '对比同行估值水平',
                ],
            },
            {
                'trigger_tags': {'cyclical', '周期'},
                'pattern_id': 'cyclical_timing',
                'recommended_actions': [
                    '判断当前处于周期什么位置',
                    '使用正常化盈利而非当期盈利',
                    '关注利润率回归中位数的速度',
                ],
            },
            {
                'trigger_tags': {'financial', '金融', '银行', '保险'},
                'pattern_id': 'financial_sector_special',
                'recommended_actions': [
                    '关注资本充足率和拨备覆盖率',
                    '使用 PB 而非 PE 作为主估值工具',
                    '检查表外风险和关联交易',
                ],
            },
        ]

        for rule in pattern_rules:
            if tags & rule['trigger_tags']:
                # 检查是否已存在
                existing = next(
                    (p for p in self._patterns if p['pattern_id'] == rule['pattern_id']),
                    None,
                )
                if existing:
                    # 增加置信度
                    existing['confidence'] = min(0.95, existing.get('confidence', 0.5) + 0.05)
                    existing['case_count'] = existing.get('case_count', 0) + 1
                    # 补充 lessons
                    for l in lessons:
                        if l not in existing.get('lessons_from_cases', []):
                            existing.setdefault('lessons_from_cases', []).append(l)
                else:
                    self._patterns.append({
                        'pattern_id': rule['pattern_id'],
                        'trigger_tags': list(rule['trigger_tags']),
                        'recommended_actions': rule['recommended_actions'],
                        'confidence': 0.6,
                        'case_count': 1,
                        'lessons_from_cases': lessons[:3],
                        'created_at': datetime.now().isoformat(),
                    })

        self._save_json(self._pattern_file, self._patterns)

    # ══════════════════════════════════════════════════════════
    # Policy 管理
    # ══════════════════════════════════════════════════════════

    def _merge_policy(self, policy_update: Dict, case_tags: List[str]):
        """将 MetaEvaluator 产生的 policy_update 合并到全局策略"""
        policy_id = policy_update.get('policy', '')
        if not policy_id:
            return

        existing = next(
            (p for p in self._policies if p.get('policy_id') == policy_id),
            None,
        )
        if existing:
            # 增加触发次数
            existing['trigger_count'] = existing.get('trigger_count', 0) + 1
            existing['last_triggered'] = datetime.now().isoformat()
        else:
            self._policies.append({
                'policy_id': policy_id,
                'if_case_tags': case_tags,
                'action': policy_update.get('action', ''),
                'trigger': policy_update.get('trigger', ''),
                'trigger_count': 1,
                'created_at': datetime.now().isoformat(),
                'last_triggered': datetime.now().isoformat(),
            })

        self._save_json(self._policy_file, self._policies)

    # ══════════════════════════════════════════════════════════
    # 工具方法
    # ══════════════════════════════════════════════════════════

    def _compress_beliefs(self, beliefs: Dict[str, Dict]) -> Dict[str, Dict]:
        """压缩 belief states 用于存储（只保留关键字段）"""
        compressed = {}
        for eid, bs in beliefs.items():
            if isinstance(bs, dict):
                compressed[eid] = {
                    'stance': bs.get('stance', bs.get('decision', '')),
                    'confidence': bs.get('confidence', 0.5),
                    'thesis': str(bs.get('thesis', ''))[:200],
                    'evidence_quality_score': bs.get('evidence_quality_score', 0.7),
                }
        return compressed

    def _load_all_cases(self) -> List[Dict]:
        """加载所有案例记忆"""
        cases = []
        if not os.path.exists(self._case_dir):
            return cases
        for fname in os.listdir(self._case_dir):
            if fname.endswith('.json'):
                path = os.path.join(self._case_dir, fname)
                data = self._load_json(path, None)
                if data:
                    cases.append(data)
        return cases

    @staticmethod
    def _load_json(path: str, default=None):
        try:
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load {path}: {e}")
        return default if default is not None else {}

    @staticmethod
    def _save_json(path: str, data):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        except Exception as e:
            logger.warning(f"Failed to save {path}: {e}")

    # ══════════════════════════════════════════════════════════
    # 格式化（供 prompt 注入）
    # ══════════════════════════════════════════════════════════

    def format_memory_context(self, tags: List[str]) -> str:
        """
        格式化历史记忆为可注入 prompt 的文本。

        供 Pipeline 在 INIT 阶段调用，让专家和秘书了解历史教训。
        """
        lines = []

        # 相关教训
        lessons = self.get_relevant_lessons(tags, top_k=5)
        if lessons:
            lines.append("### 历史教训（来自类似案例）")
            for l in lessons:
                lines.append(f"- {l}")
            lines.append("")

        # 相关模式
        patterns = self.get_relevant_patterns(tags)
        if patterns:
            lines.append("### 跨案例模式")
            for p in patterns:
                lines.append(
                    f"- **{p['pattern_id']}** (置信度 {p.get('confidence', 0):.0%}, "
                    f"{p.get('case_count', 0)}个案例)"
                )
                for action in p.get('recommended_actions', [])[:3]:
                    lines.append(f"  - {action}")
            lines.append("")

        # 活跃策略
        policies = self.get_active_policies(tags)
        if policies:
            lines.append("### 活跃策略")
            for p in policies:
                lines.append(
                    f"- **{p.get('policy_id', '')}**: {p.get('action', '')} "
                    f"(触发{p.get('trigger_count', 0)}次)"
                )

        if not lines:
            return ''
        return '\n'.join(lines)
