"""
全局配置中心
所有参数集中管理，便于调整和扩展
"""
from typing import List, Dict, Any
from datetime import datetime
import os

# ====================================================
# 基础路径配置
# ====================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_CACHE_DIR = os.path.join(BASE_DIR, "data_cache")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")

# 确保目录存在
os.makedirs(DATA_CACHE_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(os.path.join(DATA_CACHE_DIR, "daily"), exist_ok=True)
os.makedirs(os.path.join(DATA_CACHE_DIR, "financial"), exist_ok=True)
os.makedirs(os.path.join(DATA_CACHE_DIR, "valuation"), exist_ok=True)
os.makedirs(os.path.join(OUTPUT_DIR, "nav"), exist_ok=True)
os.makedirs(os.path.join(OUTPUT_DIR, "positions"), exist_ok=True)
os.makedirs(os.path.join(OUTPUT_DIR, "reports"), exist_ok=True)
os.makedirs(os.path.join(OUTPUT_DIR, "metrics"), exist_ok=True)

# ====================================================
# 日期与股票池配置
# ====================================================
DEFAULT_START_DATE = "2015-01-01"
DEFAULT_END_DATE = "2025-12-31"

# Demo 模式日期（改为2020年开始，确保有足够历史数据计算指标）
DEMO_START_DATE = "2024-07-01"  # 最新调仓：确保有120日历史数据
DEMO_END_DATE = "2024-12-31"

# 股票池类型: all, hs300, zz500, custom
DEFAULT_UNIVERSE = "hs300"

# 自定义股票列表（用于测试）
CUSTOM_STOCK_LIST = [
    "sh.603214",  # 天箭科技
]

# Demo 模式配置
DEMO_MODE = True  # 默认开启 demo 模式

# 5只风格各异的代表性股票（第二批测试）
DEMO_STOCK_LIST = [
    "sh.601857",  # 中国石油（传统能源，周期股）
    "sh.601318",  # 中国平安（金融保险龙头）
    "sz.000858",  # 五粮液（白酒，品牌护城河）
    "sh.603288",  # 海天味业（调味品，消费品）
    "sh.603259",  # 药明康德（CRO，医药外包）
]

DEMO_REBALANCE_COUNT = 1  # demo 模式只跑 1 次调仓（最新日期）

# ====================================================
# Baostock 数据字段配置
# ====================================================
# 日线数据字段
DAILY_FIELDS = "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,pctChg,peTTM,pbMRQ,psTTM,pcfNcfTTM,isST"

# 财务数据字段（季频）
# 盈利能力
PROFIT_FIELDS = "code,pubDate,statDate,roeAvg,npMargin,gpMargin,netProfit,epsTTM,MBRevenue,totalShare,liqaShare"

# 营运能力
OPERATION_FIELDS = "code,pubDate,statDate,NRTurnRatio,NRTurnDays,INVTurnRatio,INVTurnDays,CATurnRatio,AssetTurnRatio"

# 成长能力
GROWTH_FIELDS = "code,pubDate,statDate,YOYEquity,YOYAsset,YOYNI,YOYEPSBasic,YOYPNI"

# 偿债能力
BALANCE_FIELDS = "code,pubDate,statDate,currentRatio,quickRatio,cashRatio,YOYLiability,liabilityToAsset,assetToEquity"

# 杜邦指数
DUPONT_FIELDS = "code,pubDate,statDate,dupontROE,dupontAssetStoEquity,dupontAssetTurn,dupontPnitoni,dupontNitogr,dupontTaxBurden,dupontIntburden,dupontEbittogr"

# 现金流
CASHFLOW_FIELDS = "code,pubDate,statDate,CAToAsset,NCAToAsset,tangibleAssetToAsset,ebitToInterest,CFOToOR,CFOToNP,CFOToGr"

# 资产负债表关键项
BALANCE_SHEET_FIELDS = "code,pubDate,statDate,totalAssets,totalLiability,accountsReceivable,inventory,fixedAssets"

# 业绩预告
FORECAST_FIELDS = "code,pubDate,profitForcastExpPubDate,profitForcastType"

# 分红
DIVIDEND_FIELDS = "code,dividOperateDate,dividPrePlanDate,dividPrePlanPubDate"

# ====================================================
# 衍生指标参数
# ====================================================
# 均线窗口
MA_WINDOWS = [20, 60, 120]

# 波动率窗口
VOL_WINDOWS = [20, 60]

# 收益率计算窗口
RETURN_WINDOWS = [1, 5, 20, 60]

# 回撤窗口
DRAWDOWN_WINDOWS = [60, 120]

# 流动性窗口（平均成交额）
LIQUIDITY_WINDOW = 20

# ====================================================
# 周期提取参数
# ====================================================
CYCLE_PARAMS = {
    "method": "fft",  # fft, hp_filter, stl
    "window": 252,  # 分析窗口（交易日）
    "min_period": 20,  # 最小周期
    "max_period": 120,  # 最大周期
    "hp_lambda": 1600,  # HP 滤波参数
    "stl_period": 60,  # STL 周期
}

# ====================================================
# 陷阱信号阈值配置
# ====================================================
TRAP_THRESHOLDS = {
    # 财务幻象
    "cfo_quality_low": 0.7,  # CFO/NP < 0.7 触发
    "receivable_high": 0.8,  # 应收占比历史分位 > 0.8
    "inventory_high": 0.8,  # 存货占比历史分位 > 0.8
    
    # 周期顶部
    "profit_growth_high": 0.9,  # 净利润增速历史分位 > 0.9
    "cycle_strength_high": 0.7,  # 周期强度 > 0.7
    "cycle_phase_peak": (1.3, 1.8),  # 相位在顶部区间（0.5π - π）
    
    # 拥挤交易
    "turnover_high": 0.9,  # 换手率分位 > 0.9
    "volatility_high": 0.85,  # 波动率分位 > 0.85
    "extreme_moves_count": 5,  # 过去20天极端涨跌次数 > 5
    
    # 估值共识
    "pe_high": 0.9,  # PE 历史分位 > 0.9
    "pb_high": 0.9,  # PB 历史分位 > 0.9
    
    # 叙事泡沫（proxy）
    "valuation_expansion": 0.5,  # 估值扩张速度（PE 增速）> 50%
    "profit_mismatch": -0.2,  # 净利润增速 < -20%（估值涨但盈利不涨）
}

# ====================================================
# LLM 配置
# ====================================================
LLM_CONFIG = {
    "provider": "deepseek",  # deepseek, glm, openai, dummy
    "model_name": "deepseek-chat",  # 默认使用chat（速度快、成本低），核心专家动态切换到reasoner
    "api_key": "sk-dad03f36107f416d82d8648ef49fb760",  # 从环境变量读取或在此填入
    "api_base": "https://api.deepseek.com/v1/chat/completions",
    "max_tokens": 8192,  # 8K足够容纳trap_spec完整输出
    "temperature": 0.3,
    "retry_times": 3,
    "retry_delay": 2,  # 秒
    "timeout": 300,  # 秒（5分钟，适配复杂prompt）
    "cache_enabled": True,
    "cache_file": os.path.join(OUTPUT_DIR, "llm_cache.jsonl"),
    
    # 搜索API配置
    "search_config": {
        "enable_real_search": True,  # 是否启用真实联网搜索
        "primary_engine": "duckduckgo",  # duckduckgo（免费）, serper（需要key）, baidu
        "serper_api_key": "",  # Serper.dev API key（可选，注册: https://serper.dev/）
        "enable_cache": True,  # 启用搜索结果缓存
        "cache_ttl_hours": 24,  # 缓存有效期24小时
        "max_results_per_query": 3,  # 每个查询返回最多3条结果
    }
}

# ====================================================
# Multi-Agent 配置
# ====================================================
AGENT_CONFIG = {
    # Agent 调用模式
    "use_real_llm": True,  # True=全部使用真实LLM, False=规则化回退
    "llm_agent_count": 8,  # 当use_real_llm=False时，只让前N个agent使用真实LLM，其余用规则
    
    # 启用的投资大师风格（按两层架构组织）
    "enabled_styles": [
        # Layer A: 投研层（年尺度）
        "buffett",
        "munger", 
        "howard_marks",
        "graham_deep_value",
        "lynch",
        # Layer B: 交易层（日周尺度）
        "livermore",
        "druckenmiller",
        "soros",
        "simons",
        "behavior_finance",
    ],
    
    # 否决权机制（某些大师的强信号可以一票否决）
    "veto_enabled": True,
    "veto_rules": [
        {
            "agent": "howard_marks",
            "condition": "cycle_peak",
            "confidence_threshold": 0.8,
        },
        {
            "agent": "munger",
            "condition": "financial_illusion",
            "confidence_threshold": 0.8,
        },
        {
            "agent": "behavior_finance",
            "condition": "crowded_trade",
            "confidence_threshold": 0.85,
        },
    ],
    
    # 委员会决策规则
    "committee_rules": {
        "min_buy_votes": 5,  # 至少 5 个 agent 投 BUY
        "min_confidence": 0.6,  # 平均置信度 >= 0.6
        "consensus_weight": 0.4,  # 共识度权重
        "confidence_weight": 0.3,  # 置信度权重
        "score_weight": 0.3,  # 分数权重
    },
}

# ====================================================
# 策略参数
# ====================================================
STRATEGY_CONFIG = {
    "rebalance_freq": "M",  # M=月度, W=周度, Q=季度
    "top_n": 20,  # 持仓数量
    "candidate_pool_size": 100,  # 候选池大小（粗筛后送入 LLM）
    
    # 粗筛条件（过滤低质量股票，减少 LLM 成本）
    "pre_filter": {
        "min_liquidity_amount": 1e6,  # 最小日均成交额 100万（放宽）
        "max_pe": 500,  # 最大 PE（放宽，允许成长股）
        "min_pb": 0.3,  # 最小 PB（放宽）
        "exclude_st": True,  # 排除 ST
        "min_data_coverage": 0.5,  # 最小数据完整度（放宽到50%）
    },
    
    # 止损止盈（可选，agent 可覆盖）
    "default_stop_loss": None,  # None 或 0.15（-15%）
    "default_take_profit": None,  # None 或 0.50（+50%）
    "default_holding_days": 30,  # 默认持仓天数
}

# ====================================================
# 回测参数
# ====================================================
BACKTEST_CONFIG = {
    "initial_capital": 1_000_000,  # 初始资金 100万
    "commission_rate": 0.0003,  # 双边手续费 0.03%
    "slippage_rate": 0.001,  # 滑点 0.1%
    "min_position": 0.01,  # 最小仓位 1%
    "max_position": 0.20,  # 最大仓位 20%（单只股票）
    "benchmark": "hs300",  # 基准指数
}

# ====================================================
# 日志配置
# ====================================================
LOG_CONFIG = {
    "level": "INFO",  # DEBUG, INFO, WARNING, ERROR
    "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    "file": os.path.join(OUTPUT_DIR, "pipeline.log"),
}

# ====================================================
# 经验记忆配置（预留接口）
# ====================================================
EXPERIENCE_CONFIG = {
    "enabled": False,  # 暂未实现
    "principles_file": os.path.join(BASE_DIR, "agents", "experience", "principles.yaml"),
    "cases_file": os.path.join(BASE_DIR, "agents", "experience", "cases.jsonl"),
    "memory_db": os.path.join(BASE_DIR, "agents", "experience", "memory.db"),
}

DEMO_MODE = {
    'enabled': False,
    'max_rebalance_dates': 1,  # 仅运行前N个调仓日（加快测试）
    'stock_list': DEMO_STOCK_LIST,
    'start_date': DEMO_START_DATE,
    'end_date': DEMO_END_DATE,
}
