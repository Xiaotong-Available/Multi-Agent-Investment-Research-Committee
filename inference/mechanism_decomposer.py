"""
Mechanism Decomposer — 经济传导机制拆解器

从 evidence_pack 中提取当前案例的关键传导机制链。
优先从 mechanism_library 匹配已知机制，再根据数据补充案例特定细节。

输入：evidence_pack + case_tags + mechanism_library
输出：List[Mechanism] — 2~4 条结构化机制链
"""
import logging
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


class MechanismDecomposer:
    """
    经济机制拆解器。

    工作流：
      1. 从 case_tags 识别行业和关键变量
      2. 从 mechanism_library 检索相关已知机制
      3. 根据 evidence_pack 中的实际数据，校准每条机制的置信度
      4. 若发现新传导逻辑（library 中没有的），生成候选新机制
    """

    def __init__(self, mechanism_library=None):
        self.library = mechanism_library

    def decompose(
        self,
        evidence_pack: Dict[str, Any],
        case_tags: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        拆解当前案例的关键经济传导机制。

        Returns:
            List of Mechanism-like dicts
        """
        mechanisms = []

        # Step 1: 从 library 检索
        library_mechs = self._retrieve_from_library(case_tags)

        # Step 2: 校准置信度
        for m in library_mechs:
            calibrated = self._calibrate_mechanism(m, evidence_pack, case_tags)
            if calibrated['confidence'] > 0.2:
                mechanisms.append(calibrated)

        # Step 3: 检测案例特定机制（library 中可能没有的）
        specific_mechs = self._detect_case_specific(evidence_pack, case_tags)
        for sm in specific_mechs:
            # 避免重复
            if not any(sm['name'] == m['name'] for m in mechanisms):
                mechanisms.append(sm)

        # 按置信度排序，取 top 4
        mechanisms.sort(key=lambda x: x.get('confidence', 0), reverse=True)
        result = mechanisms[:4]

        logger.info(
            f"[MechanismDecomposer] Decomposed {len(result)} mechanisms: "
            + ', '.join(f"{m['name']}({m['confidence']:.0%})" for m in result)
        )
        return result

    def get_new_mechanism_candidates(
        self,
        mechanisms: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        返回 decomposer 新发现的、library 中不存在的机制候选。
        供案例结束后写回 mechanism_library。
        """
        if not self.library:
            return []
        candidates = []
        for m in mechanisms:
            if m.get('source') == 'case_specific':
                candidates.append(m)
        return candidates

    # ── 从 library 检索 ──────────────────────────────────────

    def _retrieve_from_library(self, case_tags: Dict[str, Any]) -> List[Dict[str, Any]]:
        if not self.library:
            return self._fallback_mechanisms(case_tags)

        industry = case_tags.get('industry', '')
        domain = self._industry_to_domain(industry)
        key_vars = case_tags.get('key_variables', [])
        style_tags = case_tags.get('style_tags', [])

        # 构造关键词
        keywords = list(style_tags)
        if case_tags.get('soe'):
            keywords.append('央企')
        if case_tags.get('leverage_state') == 'high':
            keywords.append('杠杆')
        if case_tags.get('transformation'):
            keywords.append('转型')
        if case_tags.get('cycle_state') == 'recovery':
            keywords.append('修复')

        results = self.library.search(
            domain=domain,
            variables=key_vars,
            keywords=keywords,
            top_k=6,
        )

        # 转换为 Mechanism 格式
        mechs = []
        for entry in results:
            mechs.append({
                'name': entry.get('title', ''),
                'driver': entry.get('key_variables', [''])[0] if entry.get('key_variables') else '',
                'transmission_chain': entry.get('transmission_chain', []),
                'key_variables': entry.get('key_variables', []),
                'scope_conditions': entry.get('scope_conditions', []),
                'failure_conditions': entry.get('failure_conditions', []),
                'confidence': 0.5,  # 初始，后续校准
                'source': 'library',
                '_mechanism_id': entry.get('mechanism_id', ''),
            })

        return mechs

    # ── 置信度校准 ────────────────────────────────────────────

    def _calibrate_mechanism(
        self,
        mechanism: Dict[str, Any],
        evidence_pack: Dict[str, Any],
        case_tags: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        根据 evidence_pack 中的实际数据，调整机制的置信度。

        逻辑：
          - 关键变量在数据中有实际值 → +0.1
          - 适用条件被满足 → +0.15
          - 失效条件被触发 → -0.2
          - 行业完全匹配 → +0.1
        """
        m = dict(mechanism)
        conf = m.get('confidence', 0.5)

        # 检查关键变量是否在数据中有值
        secretary_results = evidence_pack.get('secretary_results', {})
        data_results = secretary_results.get('data', {})
        ashare_signals = evidence_pack.get('ashare_signals', {})
        pdf_fields = evidence_pack.get('pdf_financial_fields', {})

        # 简单版：检查关键变量的数据可得性
        key_vars = m.get('key_variables', [])
        data_available = 0
        for var in key_vars:
            var_lower = var.lower()
            # 检查是否在各数据源中有对应值
            if any(var_lower in str(v).lower() for v in _flatten_dict_values(data_results)):
                data_available += 1
            elif any(var_lower in str(v).lower() for v in _flatten_dict_values(ashare_signals)):
                data_available += 1
            elif any(var_lower in str(k).lower() for k in pdf_fields.keys()):
                data_available += 1

        if key_vars:
            data_ratio = data_available / len(key_vars)
            conf += data_ratio * 0.15

        # 检查适用条件
        scope_met = self._check_conditions(
            m.get('scope_conditions', []), evidence_pack, case_tags, positive=True
        )
        conf += scope_met * 0.15

        # 检查失效条件
        failure_met = self._check_conditions(
            m.get('failure_conditions', []), evidence_pack, case_tags, positive=False
        )
        conf -= failure_met * 0.2

        # 行业匹配
        mid = m.get('_mechanism_id', '')
        industry = case_tags.get('industry', '')
        domain = self._industry_to_domain(industry)
        if self.library:
            entry = self.library.get_by_id(mid)
            if entry and entry.get('domain') == domain:
                conf += 0.1

        m['confidence'] = max(0.0, min(1.0, conf))
        return m

    def _check_conditions(
        self,
        conditions: List[str],
        evidence_pack: Dict[str, Any],
        case_tags: Dict[str, Any],
        positive: bool,
    ) -> float:
        """检查条件列表中有多少比例被满足。返回 0~1。"""
        if not conditions:
            return 0.0

        met = 0
        text_blob = str(evidence_pack.get('research_brief_text', '')) + \
                     str(evidence_pack.get('secretary_brief_text', '')) + \
                     str(evidence_pack.get('ashare_signal_text', ''))

        for cond in conditions:
            # 简单关键词匹配
            cond_keywords = [w for w in cond.replace('（', ' ').replace('）', ' ').split() if len(w) >= 2]
            if cond_keywords:
                hits = sum(1 for kw in cond_keywords if kw in text_blob)
                if hits >= len(cond_keywords) * 0.5:
                    met += 1

        return met / len(conditions) if conditions else 0.0

    # ── 案例特定机制检测 ──────────────────────────────────────

    def _detect_case_specific(
        self,
        evidence_pack: Dict[str, Any],
        case_tags: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        检测 library 中可能没有的、案例特定的传导机制。
        基于规则匹配，不依赖 LLM。
        """
        mechs = []

        style_tags = set(case_tags.get('style_tags', []))
        leverage = case_tags.get('leverage_state', '')
        cycle = case_tags.get('cycle_state', '')
        soe = case_tags.get('soe', False)
        transformation = case_tags.get('transformation', False)
        dividend_yield = case_tags.get('dividend_yield', 0)

        # 高股息 + 高杠杆 → 分红可持续性风险传导
        if dividend_yield > 3 and leverage == 'high':
            mechs.append({
                'name': '高股息+高杠杆下的分红可持续性风险',
                'driver': '利息负担',
                'transmission_chain': [
                    '高杠杆导致利息负担重',
                    '经营现金流需优先偿债',
                    '分红空间受限',
                    '若强行维持高分红→资产负债表恶化',
                    '股息率可能不可持续',
                ],
                'key_variables': ['利息保障倍数', 'CFO/分红覆盖', '有息负债率', '分红率'],
                'scope_conditions': ['有息负债率>40%', '利息保障倍数<3x'],
                'failure_conditions': ['盈利大幅改善使杠杆问题缓解', '资产注入降低负债率'],
                'confidence': 0.6,
                'source': 'case_specific',
            })

        # 央企 + 转型 → 双重叙事博弈
        if soe and transformation:
            mechs.append({
                'name': '央企转型中的旧业务现金流vs新业务投资博弈',
                'driver': '资本配置决策',
                'transmission_chain': [
                    '旧业务提供稳定现金流',
                    '管理层将现金流投入新业务',
                    '短期FCF下降',
                    '新业务若成功→长期价值重估',
                    '新业务若失败→旧业务也被拖累',
                ],
                'key_variables': ['新业务收入占比', '新业务ROIC', '旧业务CFO', '资本开支/折旧'],
                'scope_conditions': ['旧业务现金流能支撑转型投入', '转型方向有行业逻辑'],
                'failure_conditions': ['新业务持续亏损', '旧业务现金流恶化', '管理层转型执行力不足'],
                'confidence': 0.5,
                'source': 'case_specific',
            })

        # 盈利修复 + 红利风格 → 戴维斯双击 vs 均值回归
        if cycle == 'recovery' and '红利' in style_tags:
            mechs.append({
                'name': '盈利修复期红利股的估值弹性与均值回归风险',
                'driver': '盈利修复',
                'transmission_chain': [
                    '盈利从低位回升',
                    '分红预期改善',
                    '红利风格加持下估值修复',
                    '短期可能出现戴维斯双击',
                    '但盈利回归正常后估值溢价消失',
                ],
                'key_variables': ['EPS同比', '分红率', '红利指数相对强弱', 'PE分位'],
                'scope_conditions': ['盈利修复有持续性', '红利风格仍在'],
                'failure_conditions': ['盈利修复是一次性', '红利风格退潮', '估值已修复到位'],
                'confidence': 0.5,
                'source': 'case_specific',
            })

        return mechs

    # ── Fallback（无 library 时）──────────────────────────────

    def _fallback_mechanisms(self, case_tags: Dict[str, Any]) -> List[Dict[str, Any]]:
        """当 library 不可用时，基于 case_tags 生成基本机制"""
        mechs = []
        industry = case_tags.get('industry', '')

        if any(kw in industry for kw in ['电力', '发电', '能源']):
            mechs.append({
                'name': '煤价下行驱动火电盈利修复',
                'driver': '煤价',
                'transmission_chain': ['煤价下降', '度电成本下降', '火电毛利改善', '经营现金流改善', '中期估值修复'],
                'key_variables': ['标煤单价', '上网电价', '火电毛利率', 'CFO'],
                'scope_conditions': ['电价未显著下行'],
                'failure_conditions': ['煤价反弹'],
                'confidence': 0.5,
                'source': 'fallback',
            })

        return mechs

    # ── 工具方法 ──────────────────────────────────────────────

    @staticmethod
    def _industry_to_domain(industry: str) -> str:
        if any(kw in industry for kw in ['电力', '发电', '能源', '电气']):
            return 'power'
        elif any(kw in industry for kw in ['银行', '金融']):
            return 'banking'
        elif any(kw in industry for kw in ['房地产', '地产']):
            return 'real_estate'
        elif any(kw in industry for kw in ['煤炭', '采矿']):
            return 'coal'
        return 'general'


def _flatten_dict_values(d: Dict, depth: int = 2) -> List:
    """递归展开字典值为扁平列表"""
    values = []
    if depth <= 0:
        return values
    for v in d.values():
        if isinstance(v, dict):
            values.extend(_flatten_dict_values(v, depth - 1))
        elif isinstance(v, list):
            values.extend(v)
        else:
            values.append(v)
    return values
