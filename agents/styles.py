"""
投资大师风格定义 - 所有 prompt 从文件加载
两层委员会架构：
- Layer A (投研层，年尺度): Buffett, Munger, Marks, Graham, Lynch
- Layer B (交易层，日周尺度): Livermore, Druckenmiller, Soros, Simons, Behavioral
"""
from .prompt_loader import load_prompt

# 专家配置：name, layer, decision_horizon
AGENT_CONFIG = {
    'buffett': {
        'name': 'Warren Buffett (沃伦巴菲特)',
        'layer': 'research',  # 投研层
        'horizon': 'multi_year',  # 多年尺度
    },
    'munger': {
        'name': 'Charlie Munger (查理芒格)',
        'layer': 'research',
        'horizon': 'multi_year',
    },
    'howard_marks': {
        'name': 'Howard Marks (霍华德马克斯)',
        'layer': 'research',
        'horizon': 'cycle',  # 周期尺度
    },
    'graham_deep_value': {
        'name': 'Benjamin Graham (本杰明格雷厄姆 - 深度价值)',
        'layer': 'research',
        'horizon': 'multi_year',
    },
    'lynch': {
        'name': 'Peter Lynch (彼得林奇)',
        'layer': 'research',
        'horizon': 'yearly',  # 年度尺度
    },
    'ashare_market_expert': {
        'name': 'A股市场结构专家',
        'layer': 'research',
        'horizon': 'multi_horizon',  # 长中短三层判断
    },
    'industry_mechanism_expert': {
        'name': '行业机制专家',
        'layer': 'research',
        'horizon': 'multi_horizon',
    },
    'druckenmiller': {
        'name': 'Stanley Druckenmiller (德鲁肯米勒)',
        'layer': 'trading',  # 交易层
        'horizon': 'weekly',  # 周尺度
    },
    'soros': {
        'name': 'George Soros (乔治索罗斯)',
        'layer': 'trading',
        'horizon': 'weekly',
    },
    'livermore': {
        'name': 'Jesse Livermore (杰西利弗莫尔)',
        'layer': 'trading',
        'horizon': 'daily',  # 日尺度
    },
    'simons': {
        'name': 'Jim Simons (詹姆斯西蒙斯)',
        'layer': 'trading',
        'horizon': 'daily',
    },
    'behavior_finance': {
        'name': 'Behavioral Finance Expert (行为金融专家)',
        'layer': 'trading',
        'horizon': 'weekly',
    },
}

# ── 专家权重矩阵（三维度聚合用）───────────────────────────
# 每位专家对三个维度的影响力不同：
#   fundamental = 长期投资价值 (2-3年，基本面主导)
#   positioning = 中期配置价值 (3-6月，A股定价逻辑+风格主导)
#   trading     = 短期交易价值 (1-4周，催化剂+资金行为主导)
EXPERT_HORIZON_WEIGHTS = {
    'buffett':                  {'fundamental': 1.5, 'positioning': 0.5, 'trading': 0.2},
    'munger':                   {'fundamental': 1.5, 'positioning': 0.5, 'trading': 0.2},
    'howard_marks':             {'fundamental': 1.2, 'positioning': 0.8, 'trading': 0.3},
    'graham_deep_value':        {'fundamental': 1.3, 'positioning': 0.3, 'trading': 0.1},
    'lynch':                    {'fundamental': 1.0, 'positioning': 0.7, 'trading': 0.5},
    'ashare_market_expert':     {'fundamental': 0.6, 'positioning': 2.0, 'trading': 1.8},
    'industry_mechanism_expert': {'fundamental': 0.8, 'positioning': 1.8, 'trading': 1.2},
}

# 传统价值专家的decision → 中期positioning映射
# 核心原则："长期不看好" ≠ "中期不能配"
DECISION_TO_POSITIONING_MAP = {
    'BUY': 'BUY',
    'SETUP': 'SETUP',
    'WATCH': 'WATCH',
    'REJECT': 'WATCH',   # REJECT仅影响长期，中期降为WATCH而非REJECT
}

# 传统价值专家的decision → 短期trading映射
DECISION_TO_TRADING_MAP = {
    'BUY': 'WATCH',     # 长期BUY不等于短期可做
    'SETUP': 'WATCH',
    'WATCH': 'WATCH',
    'REJECT': 'WATCH',
}

# 向后兼容
AGENT_NAMES = {k: v['name'] for k, v in AGENT_CONFIG.items()}

def _load_investor_styles():
    styles = {}
    for agent_id, name in AGENT_NAMES.items():
        try:
            prompt_content = load_prompt(agent_id)
            styles[agent_id] = {'name': name, 'system_prompt': prompt_content}
        except Exception as e:
            print(f'Warning: Failed to load {agent_id}: {e}')
            styles[agent_id] = {'name': name, 'system_prompt': f'你是{name}'}
    return styles

INVESTOR_STYLES = _load_investor_styles()

def get_style_prompt(style_id):
    return INVESTOR_STYLES.get(style_id, INVESTOR_STYLES.get('buffett'))

def list_available_styles():
    return list(INVESTOR_STYLES.keys())
