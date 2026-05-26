"""
Economic Mechanism Library — 经济机制知识库

可持续扩展的经济传导机制库。
支持：按行业/变量/关键词检索、增量写入、去重、版本控制。

存储：JSON 文件 output/memory/mechanism_library.json
"""
import json
import logging
import os
from typing import Dict, Any, List, Optional, Set
from datetime import datetime

logger = logging.getLogger(__name__)

# 默认存储路径
DEFAULT_LIB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), 'output', 'memory', 'mechanism_library.json'
)


# ── 种子机制（初始内置知识）──────────────────────────────────
SEED_MECHANISMS: List[Dict[str, Any]] = [
    {
        'mechanism_id': 'coal_to_thermal_margin',
        'title': '煤价下降驱动火电盈利修复',
        'domain': 'power',
        'description': '动力煤是火电最大成本项(60-70%)。煤价下降直接降低度电成本，推升火电毛利和CFO。',
        'key_variables': ['标煤单价', '上网电价', '上网电量', '火电毛利率', 'CFO'],
        'transmission_chain': ['煤价下降', '度电燃料成本下降', '火电毛利改善', '经营现金流改善', '中期估值修复'],
        'scope_conditions': ['电价未显著下行', '煤价下降具持续性（非季节性波动）'],
        'failure_conditions': ['煤价反弹', '市场化电价压降超预期', '利用小时数大幅下降抵消成本改善'],
        'related_patterns': ['state_owned_dividend_repair'],
        'example_cases': [],
    },
    {
        'mechanism_id': 'capacity_price_fixed_income',
        'title': '容量电价提供类固定收益',
        'domain': 'power',
        'description': '容量电价机制为火电机组提供与发电量无关的固定补偿，降低盈利波动性。',
        'key_variables': ['容量电价标准', '火电装机容量', '固定成本覆盖率'],
        'transmission_chain': ['容量电价政策落地', '固定收入增加', '盈利波动性下降', 'ROE稳定性提升', '红利可持续性增强'],
        'scope_conditions': ['容量电价政策持续执行', '火电机组未大规模退役'],
        'failure_conditions': ['容量电价政策取消或大幅降低', '新能源替代加速导致火电容量过剩'],
        'related_patterns': [],
        'example_cases': [],
    },
    {
        'mechanism_id': 'ppi_to_industrial_profit',
        'title': 'PPI传导至工业利润',
        'domain': 'general',
        'description': 'PPI上行阶段，上游/中游企业量价齐升，利润弹性显著。PPI下行阶段利润承压。',
        'key_variables': ['PPI同比', '工业增加值', '产能利用率', '库存周期'],
        'transmission_chain': ['PPI上行', '出厂价提升快于成本', '毛利率扩张', '工业利润增长', '周期股估值修复'],
        'scope_conditions': ['需求侧支撑（非纯供给收缩驱动）', '库存处于补库阶段'],
        'failure_conditions': ['下游需求坍缩', '库存转入去库', '政策限产导致量缩'],
        'related_patterns': [],
        'example_cases': [],
    },
    {
        'mechanism_id': 'rate_down_dividend_revalue',
        'title': '利率下行驱动红利资产重估',
        'domain': 'general',
        'description': '无风险利率下降时，高股息资产的相对收益优势凸显，吸引配置资金流入。',
        'key_variables': ['10年国债收益率', '股息率', 'ERP', '险资/理财配置比例'],
        'transmission_chain': ['无风险利率下行', '股息率利差扩大', '配置资金流入红利资产', '红利股估值抬升', 'PB/PE修复'],
        'scope_conditions': ['利率下行趋势持续', '企业分红政策稳定', '市场风险偏好未大幅提升'],
        'failure_conditions': ['利率反转上行', '企业削减分红', '市场风格切换至成长/题材'],
        'related_patterns': ['state_owned_dividend_repair'],
        'example_cases': [],
    },
    {
        'mechanism_id': 'leverage_roe_amplifier',
        'title': '杠杆放大ROE与风险的双刃剑',
        'domain': 'general',
        'description': '高杠杆在盈利修复期放大ROE，但在下行期放大亏损和流动性风险。',
        'key_variables': ['资产负债率', '有息负债率', '利息保障倍数', 'ROE', 'ROIC'],
        'transmission_chain': ['盈利改善', '杠杆放大ROE', '表观回报率吸引', '但利息负担侵蚀真实回报', 'ROIC<WACC时杠杆毁灭价值'],
        'scope_conditions': ['盈利处于上行期', 'ROIC > 融资成本'],
        'failure_conditions': ['盈利下行', '利息保障倍数低于1.5x', '再融资困难'],
        'related_patterns': [],
        'example_cases': [],
    },
    {
        'mechanism_id': 'soe_revaluation',
        'title': '央企估值重估机制',
        'domain': 'general',
        'description': '中特估政策驱动央国企估值修复，核心逻辑是提升分红+改善治理+资产注入。',
        'key_variables': ['PB', '分红率', 'ROE', '国资委考核指标', '央企市值管理政策'],
        'transmission_chain': ['中特估政策出台', '央企提升分红率', '市值管理考核加强', '估值折价收窄', 'PB向1x修复'],
        'scope_conditions': ['政策持续推动', '央企有提分红空间', '市场认可央企治理改善'],
        'failure_conditions': ['政策转向', '央企盈利恶化无力提分红', '市场风格完全转向成长'],
        'related_patterns': ['state_owned_dividend_repair'],
        'example_cases': [],
    },
    {
        'mechanism_id': 'transformation_capex_fcf_mismatch',
        'title': '转型资本开支与FCF/回报错配',
        'domain': 'general',
        'description': '企业大规模转型投资（如传统能源→新能源）短期内大幅消耗FCF，降低当期回报，但可能带来长期增长。',
        'key_variables': ['资本开支/折旧', 'FCF', 'ROIC(新业务)', '在建工程/总资产', '新业务收入占比'],
        'transmission_chain': ['转型战略确立', '资本开支大幅增加', 'FCF转负或大幅下降', '短期ROIC被拉低',
                               '新业务若成功→长期ROIC回升; 若失败→资产减值'],
        'scope_conditions': ['转型方向具备行业逻辑', '融资能力支撑资本开支', '管理层有转型执行力'],
        'failure_conditions': ['新业务ROIC持续低于资本成本', '融资环境恶化', '技术路线选择错误'],
        'related_patterns': [],
        'example_cases': [],
    },
    {
        'mechanism_id': 'high_dividend_style_preference',
        'title': '高股息A股风格偏好机制',
        'domain': 'ashare',
        'description': 'A股市场震荡/下行期，高股息低波动股票成为机构避风港，资金抱团推动估值溢价。',
        'key_variables': ['股息率', '波动率', '公募持仓集中度', '市场波动率(VIX)', '风格轮动指标'],
        'transmission_chain': ['市场波动上升', '风险偏好下降', '资金流向高股息低波动', '红利指数跑赢',
                               '但风格切换时抱团瓦解→回调'],
        'scope_conditions': ['市场处于震荡或下行', '无强主线题材分流资金'],
        'failure_conditions': ['市场转入趋势性上涨', '强题材出现（如AI/新能源）', '利率上行削弱股息吸引力'],
        'related_patterns': ['state_owned_dividend_repair'],
        'example_cases': [],
    },
]


class MechanismLibrary:
    """
    经济机制知识库。

    功能：
      - 按行业/变量/关键词检索
      - 增量写入（append + merge + de-duplicate）
      - 版本管理
      - 从案例中学习新机制
    """

    def __init__(self, lib_path: str = DEFAULT_LIB_PATH):
        self.lib_path = lib_path
        os.makedirs(os.path.dirname(lib_path), exist_ok=True)
        self._entries: List[Dict[str, Any]] = self._load()

        # 若库为空，注入种子机制
        if not self._entries:
            self._entries = [dict(e) for e in SEED_MECHANISMS]
            self._save()
            logger.info(f"[MechanismLibrary] Seeded {len(SEED_MECHANISMS)} mechanisms")

    # ── 检索 ──────────────────────────────────────────────────

    def search(
        self,
        domain: Optional[str] = None,
        variables: Optional[List[str]] = None,
        keywords: Optional[List[str]] = None,
        top_k: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        按行业/变量/关键词检索机制。

        打分逻辑：
          - domain 完全匹配 +10, domain='general' 视为通用 +3
          - 变量交集每个 +5
          - 关键词命中每个 +3
        """
        scored = []
        for entry in self._entries:
            score = 0.0

            # domain
            e_domain = entry.get('domain', '')
            if domain:
                if e_domain == domain:
                    score += 10
                elif e_domain == 'general':
                    score += 3
                elif e_domain == 'ashare':
                    score += 2

            # 变量交集
            if variables:
                e_vars = set(entry.get('key_variables', []))
                for v in variables:
                    for ev in e_vars:
                        if v in ev or ev in v:
                            score += 5
                            break

            # 关键词命中
            if keywords:
                text_blob = ' '.join([
                    entry.get('title', ''),
                    entry.get('description', ''),
                    ' '.join(entry.get('transmission_chain', [])),
                    ' '.join(entry.get('key_variables', [])),
                ])
                for kw in keywords:
                    if kw in text_blob:
                        score += 3

            if score > 0:
                scored.append((score, entry))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [e for _, e in scored[:top_k]]

    def get_by_id(self, mechanism_id: str) -> Optional[Dict[str, Any]]:
        """按 ID 精确检索"""
        for e in self._entries:
            if e.get('mechanism_id') == mechanism_id:
                return e
        return None

    def get_all(self) -> List[Dict[str, Any]]:
        return list(self._entries)

    # ── 写入 ──────────────────────────────────────────────────

    def add_or_update(self, entry: Dict[str, Any]) -> str:
        """
        增量写入一条机制。
        若 mechanism_id 已存在则合并（merge example_cases, related_patterns, 版本+1）。
        若不存在则 append。

        Returns: 'created' / 'updated'
        """
        mid = entry.get('mechanism_id', '')
        if not mid:
            mid = self._generate_id(entry.get('title', ''))
            entry['mechanism_id'] = mid

        existing = self.get_by_id(mid)
        if existing:
            # merge
            existing['example_cases'] = list(set(
                existing.get('example_cases', []) + entry.get('example_cases', [])
            ))
            existing['related_patterns'] = list(set(
                existing.get('related_patterns', []) + entry.get('related_patterns', [])
            ))
            # 更新描述和链条（如果新的更详细）
            if len(entry.get('description', '')) > len(existing.get('description', '')):
                existing['description'] = entry['description']
            if len(entry.get('transmission_chain', [])) > len(existing.get('transmission_chain', [])):
                existing['transmission_chain'] = entry['transmission_chain']
            existing['version'] = existing.get('version', 1) + 1
            self._save()
            logger.info(f"[MechanismLibrary] Updated: {mid} (v{existing['version']})")
            return 'updated'
        else:
            entry.setdefault('version', 1)
            self._entries.append(entry)
            self._save()
            logger.info(f"[MechanismLibrary] Created: {mid}")
            return 'created'

    def link_case(self, mechanism_id: str, case_id: str):
        """将一个案例关联到某机制"""
        entry = self.get_by_id(mechanism_id)
        if entry:
            cases = entry.get('example_cases', [])
            if case_id not in cases:
                cases.append(case_id)
                entry['example_cases'] = cases
                self._save()

    def link_pattern(self, mechanism_id: str, pattern_id: str):
        """将一个 pattern 关联到某机制"""
        entry = self.get_by_id(mechanism_id)
        if entry:
            pats = entry.get('related_patterns', [])
            if pattern_id not in pats:
                pats.append(pattern_id)
                entry['related_patterns'] = pats
                self._save()

    # ── 内部方法 ──────────────────────────────────────────────

    def _load(self) -> List[Dict[str, Any]]:
        if os.path.exists(self.lib_path):
            try:
                with open(self.lib_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    return data if isinstance(data, list) else []
            except Exception as e:
                logger.warning(f"[MechanismLibrary] Load failed: {e}")
        return []

    def _save(self):
        try:
            with open(self.lib_path, 'w', encoding='utf-8') as f:
                json.dump(self._entries, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"[MechanismLibrary] Save failed: {e}")

    @staticmethod
    def _generate_id(title: str) -> str:
        """从标题生成简单ID"""
        import re
        slug = re.sub(r'[^\w]', '_', title)[:40].strip('_').lower()
        return slug or f"mechanism_{datetime.now().strftime('%Y%m%d%H%M%S')}"
