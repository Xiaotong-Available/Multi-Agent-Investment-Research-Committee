"""
个性化搜索策略
为每位专家定制差异化的信息搜索需求
"""
from typing import Dict, List, Any
import logging

logger = logging.getLogger(__name__)


# 每位专家的搜索策略配置
EXPERT_SEARCH_STRATEGIES = {
    'buffett': {
        'name': 'Warren Buffett',
        'search_focus': [
            'moat_analysis',      # 护城河分析
            'brand_strength',     # 品牌力
            'competitive_landscape',  # 竞争格局
            'management_quality',  # 管理层质量
            'business_simplicity',  # 商业模式简单性
        ],
        'search_queries': {
            'moat': [
                '{company_name} 核心竞争优势',
                '{company_name} 护城河 品牌',
                '{company_name} vs 竞品对比',
                '{industry} 行业壁垒',
            ],
            'management': [
                '{company_name} 管理层履历',
                '{company_name} 董事长 声誉',
                '{company_name} 股东回报',
            ],
            'business': [
                '{company_name} 商业模式',
                '{company_name} 盈利来源',
            ],
        },
        'information_priority': ['business_model', 'competitive_advantage', 'management', 'moat_durability'],
    },
    
    'munger': {
        'name': 'Charlie Munger',
        'search_focus': [
            'incentive_structure',  # 激励机制
            'governance_quality',   # 治理质量
            'acquisition_history',  # 并购历史
            'related_transactions', # 关联交易
            'capital_allocation',   # 资本配置
        ],
        'search_queries': {
            'governance': [
                '{company_name} 高管薪酬',
                '{company_name} 股权激励计划',
                '{company_name} 独立董事',
                '{company_name} 内控问题',
            ],
            'capital': [
                '{company_name} 并购历史',
                '{company_name} 分红政策',
                '{company_name} 再融资',
                '{company_name} 商誉减值',
            ],
            'red_flags': [
                '{company_name} 违规处罚',
                '{company_name} 关联交易',
                '{company_name} 财务造假',
            ],
        },
        'information_priority': ['incentive_red_flags', 'acquisition_track_record', 'capital_discipline'],
    },
    
    'howard_marks': {
        'name': 'Howard Marks',
        'search_focus': [
            'industry_cycle',      # 行业周期
            'market_sentiment',    # 市场情绪
            'peer_valuation',      # 同业估值
            'institutional_position',  # 机构持仓
            'market_consensus',    # 市场共识
        ],
        'search_queries': {
            'cycle': [
                '{industry} 行业周期',
                '{industry} 景气度',
                '{industry} 供需关系',
                '{industry} 政策周期',
            ],
            'sentiment': [
                '{company_name} 机构调研',
                '{company_name} 研报观点',
                '{company_name} 一致预期',
                '{industry} 板块热度',
            ],
            'valuation': [
                '{industry} 龙头估值对比',
                '{company_name} 历史估值分位',
                '{company_name} 相对估值',
            ],
        },
        'information_priority': ['cycle_position', 'market_mood', 'consensus_view', 'risk_premium'],
    },
    
    'graham_deep_value': {
        'name': 'Benjamin Graham',
        'search_focus': [
            'asset_quality',       # 资产质量
            'liquidation_value',   # 清算价值
            'contingent_liabilities',  # 或有负债
            'collateral_quality',  # 抵押品质量
            'bankruptcy_risk',     # 破产风险
        ],
        'search_queries': {
            'assets': [
                '{company_name} 资产构成',
                '{company_name} 应收账款质量',
                '{company_name} 存货周转',
                '{company_name} 固定资产折旧',
            ],
            'liabilities': [
                '{company_name} 债务结构',
                '{company_name} 或有负债',
                '{company_name} 担保情况',
                '{company_name} 诉讼风险',
            ],
            'value': [
                '{company_name} 净资产',
                '{company_name} 破净',
                '{industry} 清算案例',
            ],
        },
        'information_priority': ['asset_quality', 'debt_structure', 'liquidation_buffer'],
    },
    
    'lynch': {
        'name': 'Peter Lynch',
        'search_focus': [
            'growth_story',        # 成长故事
            'product_pipeline',    # 产品管线
            'market_expansion',    # 市场扩张
            'competitive_comparison',  # 竞品对比
            'industry_growth',     # 行业增速
        ],
        'search_queries': {
            'growth': [
                '{company_name} 新产品',
                '{company_name} 研发管线',
                '{company_name} 市场份额',
                '{company_name} 业务扩张',
            ],
            'market': [
                '{industry} 市场规模',
                '{industry} 增长率',
                '{industry} 渗透率',
                '{company_name} 出海',
            ],
            'competition': [
                '{company_name} 竞争对手',
                '{industry} 龙头对比',
                '{company_name} 市场地位',
            ],
        },
        'information_priority': ['growth_drivers', 'product_pipeline', 'market_opportunity', 'competitive_position'],
    },
    
    'soros': {
        'name': 'George Soros',
        'search_focus': [
            'policy_shift',        # 政策转向
            'narrative_change',    # 叙事变化
            'capital_flow',        # 资金流向
            'reflexivity_loop',    # 反身性循环
            'sentiment_inflection', # 情绪拐点
        ],
        'search_queries': {
            'policy': [
                '{industry} 政策动向',
                '{company_name} 政策影响',
                '{industry} 监管变化',
                '政府报告 {industry}',
            ],
            'narrative': [
                '{company_name} 市场叙事',
                '{industry} 投资主题',
                '{company_name} 舆情',
                '{company_name} 热搜',
            ],
            'flow': [
                '{company_name} 北向资金',
                '{industry} 资金流向',
                '{company_name} ETF持仓',
                '{company_name} 融资融券',
            ],
        },
        'information_priority': ['policy_change', 'market_narrative', 'reflexivity_signals'],
    },
    
    'druckenmiller': {
        'name': 'Stanley Druckenmiller',
        'search_focus': [
            'macro_inflection',    # 宏观拐点
            'supply_demand_shift', # 供需拐点
            'catalyst_events',     # 事件催化
            'policy_turning_point', # 政策拐点
            'liquidity_change',    # 流动性变化
        ],
        'search_queries': {
            'macro': [
                'GDP 经济增速',
                'PMI 制造业',
                '利率 货币政策',
                '汇率 人民币',
            ],
            'supply_demand': [
                '{industry} 供给侧',
                '{industry} 需求变化',
                '{industry} 库存周期',
                '{company_name} 产能',
            ],
            'catalyst': [
                '{company_name} 重大事件',
                '{company_name} 并购',
                '{industry} 政策催化',
                '{company_name} 业绩拐点',
            ],
        },
        'information_priority': ['macro_trends', 'inflection_points', 'catalysts'],
    },
    
    'behavioral': {
        'name': 'Behavioral Finance Expert',
        'search_focus': [
            'retail_sentiment',    # 散户情绪
            'cognitive_bias',      # 认知偏差
            'herding_behavior',    # 羊群行为
            'social_media_buzz',   # 社交媒体热度
            'search_trends',       # 搜索趋势
        ],
        'search_queries': {
            'sentiment': [
                '{company_name} 股吧',
                '{company_name} 雪球',
                '{company_name} 微博',
                '{company_name} 散户情绪',
            ],
            'attention': [
                '{company_name} 百度指数',
                '{company_name} 搜索热度',
                '{company_name} 媒体报道',
                '{company_name} 网红推荐',
            ],
            'bias': [
                '{company_name} 追涨',
                '{industry} 板块轮动',
                '{company_name} 抱团',
            ],
        },
        'information_priority': ['retail_sentiment', 'attention_metrics', 'bias_signals'],
    },
    
    'hetty': {
        'name': 'Hetty Green',
        'search_focus': [
            'survival_risk',       # 生存风险
            'liquidity_crisis',    # 流动性危机
            'debt_maturity',       # 债务到期
            'pledge_risk',         # 质押风险
            'litigation_risk',     # 诉讼风险
        ],
        'search_queries': {
            'debt': [
                '{company_name} 债务到期',
                '{company_name} 融资困难',
                '{company_name} 债券违约',
                '{company_name} 信用评级',
            ],
            'pledge': [
                '{company_name} 股权质押',
                '{company_name} 大股东质押',
                '{company_name} 平仓风险',
            ],
            'crisis': [
                '{company_name} 现金流断裂',
                '{company_name} 裁员',
                '{company_name} 破产重组',
                '{company_name} 诉讼',
            ],
        },
        'information_priority': ['liquidity_risk', 'debt_crisis', 'survival_threats'],
    },
    
    'jim': {
        'name': 'Jesse Livermore',
        'search_focus': [
            'technical_pattern',   # 技术形态
            'volume_analysis',     # 成交量分析
            'fund_flow',          # 资金流向
            'key_levels',         # 关键价位
            'sector_rotation',    # 板块轮动
        ],
        'search_queries': {
            'technical': [
                '{company_name} 技术形态',
                '{company_name} 突破',
                '{company_name} 支撑阻力',
                '{company_name} 均线',
            ],
            'flow': [
                '{company_name} 大单',
                '{company_name} 主力资金',
                '{company_name} 龙虎榜',
                '{company_name} 北向资金',
            ],
            'sentiment': [
                '{industry} 板块热度',
                '{industry} 领涨股',
                '{company_name} 题材',
            ],
        },
        'information_priority': ['price_action', 'volume_pattern', 'momentum'],
    },
    
    'simons': {
        'name': 'Jim Simons',
        'search_focus': [
            'statistical_anomaly', # 统计异常
            'pattern_recognition', # 模式识别
            'market_microstructure', # 市场微观结构
            'factor_exposure',     # 因子暴露
            'correlation_shift',   # 相关性变化
        ],
        'search_queries': {
            'anomaly': [
                '{company_name} 统计异常',
                '{company_name} 估值偏离',
                '{industry} 板块异动',
            ],
            'pattern': [
                '{company_name} 历史模式',
                '{industry} 周期规律',
                '{company_name} 季节性',
            ],
            'factor': [
                '{company_name} 因子分析',
                '{industry} 风格因子',
                '{company_name} beta',
            ],
        },
        'information_priority': ['statistical_signals', 'pattern_breaks', 'factor_anomalies'],
    },
}


def get_personalized_search_queries(expert_id: str, code: str, company_name: str, industry: str) -> List[str]:
    """
    为特定专家生成个性化搜索查询
    
    Args:
        expert_id: 专家ID
        code: 股票代码
        company_name: 公司名称
        industry: 行业
    
    Returns:
        搜索查询列表
    """
    strategy = EXPERT_SEARCH_STRATEGIES.get(expert_id)
    if not strategy:
        logger.warning(f"No search strategy found for expert {expert_id}")
        return []
    
    queries = []
    for category, query_templates in strategy.get('search_queries', {}).items():
        for template in query_templates:
            query = template.format(
                code=code,
                company_name=company_name,
                industry=industry
            )
            queries.append(query)
    
    logger.info(f"Generated {len(queries)} personalized queries for {expert_id}")
    return queries


def filter_information_for_expert(expert_id: str, full_info: Dict[str, Any]) -> Dict[str, Any]:
    """
    根据专家关注点过滤信息
    
    Args:
        expert_id: 专家ID
        full_info: 完整信息字典
    
    Returns:
        过滤后的信息字典
    """
    strategy = EXPERT_SEARCH_STRATEGIES.get(expert_id)
    if not strategy:
        return full_info
    
    priority_fields = strategy.get('information_priority', [])
    
    # 根据优先级字段过滤信息
    filtered_info = {
        'expert_focus': strategy['search_focus'],
        'priority_information': {}
    }
    
    for field in priority_fields:
        if field in full_info:
            filtered_info['priority_information'][field] = full_info[field]
    
    return filtered_info


def format_personalized_context(expert_id: str, search_results: Dict[str, Any]) -> str:
    """
    为专家格式化个性化背景信息
    
    Args:
        expert_id: 专家ID
        search_results: 搜索结果
    
    Returns:
        格式化的文本
    """
    strategy = EXPERT_SEARCH_STRATEGIES.get(expert_id)
    if not strategy:
        return ""
    
    context = f"\n【{strategy['name']} 专属背景信息】\n"
    context += f"关注重点: {', '.join(strategy['search_focus'])}\n\n"
    
    # 添加搜索结果（按优先级）
    for priority in strategy.get('information_priority', []):
        if priority in search_results:
            context += f"- {priority}: {search_results[priority]}\n"
    
    return context
