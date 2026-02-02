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
