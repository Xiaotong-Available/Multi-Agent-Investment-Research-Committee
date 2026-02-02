"""
联网搜索工具
为专家提供公司商业信息、行业背景等外部数据
"""
import logging
from typing import Dict, Any, Optional, List
import config

logger = logging.getLogger(__name__)

# 尝试导入真实搜索模块
try:
    from web_search import UnifiedSearchAPI
    REAL_SEARCH_AVAILABLE = True
    logger.info("Real web search module loaded successfully")
except ImportError:
    REAL_SEARCH_AVAILABLE = False
    logger.warning("Real web search module not available, will use predefined data")

# 全局搜索API实例（延迟初始化）
_search_api = None


def get_search_api():
    """获取或初始化搜索API实例"""
    global _search_api
    if _search_api is None and REAL_SEARCH_AVAILABLE:
        # 从config获取搜索配置
        search_config = config.LLM_CONFIG.get('search_config', {})
        primary_engine = search_config.get('primary_engine', 'duckduckgo')
        serper_key = search_config.get('serper_api_key', '')
        enable_cache = search_config.get('enable_cache', True)
        
        _search_api = UnifiedSearchAPI(
            primary_api=primary_engine,
            serper_api_key=serper_key,
            enable_cache=enable_cache
        )
        logger.info(f"Initialized search API with engine: {primary_engine}")
    return _search_api


def web_search(query: str, max_results: int = 5) -> List[Dict[str, Any]]:
    """
    真实联网搜索
    
    Args:
        query: 搜索查询
        max_results: 最大结果数
    
    Returns:
        搜索结果列表
    """
    search_api = get_search_api()
    if search_api:
        try:
            return search_api.search(query, max_results)
        except Exception as e:
            logger.error(f"Web search failed for '{query}': {e}")
            return []
    else:
        logger.warning("Real search not available, returning empty results")
        return []

# 股票代码到公司名称的映射
STOCK_NAME_MAP = {
    'sh.600519': '贵州茅台',
    'sh.600036': '招商银行',
    'sh.600276': '恒瑞医药',
    'sh.601318': '中国平安',
    'sh.601398': '工商银行',
    'sh.601857': '中国石油',
    'sh.603288': '海天味业',
    'sz.000002': '万科A',
    'sz.002594': '比亚迪',
    'sz.300750': '宁德时代',
}


def get_company_name(code: str) -> str:
    """
    获取股票代码对应的公司名称
    
    Args:
        code: 股票代码，如'sh.600519'
    
    Returns:
        公司名称
    """
    return STOCK_NAME_MAP.get(code, code)


def search_company_info(code: str, company_name: str = None) -> Dict[str, Any]:
    """
    搜索公司的商业信息
    
    Args:
        code: 股票代码
        company_name: 公司名称（可选）
    
    Returns:
        包含商业信息的字典
    """
    if company_name is None:
        company_name = get_company_name(code)
    
    logger.info(f"Searching company info for {code} ({company_name})")
    
    # 构建商业理解的结构化信息
    # 由于无法实际调用搜索API，这里使用预定义的公司信息
    company_info = _get_predefined_company_info(code, company_name)
    
    if company_info:
        logger.info(f"Found company info for {company_name}")
    else:
        logger.warning(f"No company info found for {code}")
    
    return company_info


def _get_predefined_company_info(code: str, company_name: str) -> Dict[str, Any]:
    """
    获取预定义的公司信息
    
    TODO: 在未来可以集成真实的搜索API或知识库
    """
    
    company_database = {
        'sh.600519': {
            'company_name': '贵州茅台',
            'industry': '白酒制造',
            'business_model': '通过生产和销售高端白酒（茅台酒）赚取利润，依靠品牌溢价、稀缺性和文化价值实现高毛利',
            'core_products': '茅台酒系列（飞天茅台、五星茅台等）',
            'competitive_advantage': '品牌护城河极深（国酒地位）、产能受限（稀缺性）、渠道控制力强、定价权强',
            'industry_position': '中国高端白酒龙头，市占率第一',
            'growth_drivers': '消费升级、品牌溢价持续提升、供需缺口',
            'risk_factors': '政策风险（限酒令）、渠道库存、经济周期影响高端消费',
        },
        'sh.600036': {
            'company_name': '招商银行',
            'industry': '商业银行',
            'business_model': '通过吸收存款和发放贷款的利差、中间业务收入（财富管理、信用卡等）赚取利润',
            'core_products': '零售银行业务、公司银行业务、财富管理',
            'competitive_advantage': '零售银行龙头地位、MAU领先、风控能力强、金融科技应用领先',
            'industry_position': '中国零售银行第一梯队',
            'growth_drivers': '零售转型、财富管理、数字化',
            'risk_factors': '利率市场化、不良贷款、经济下行周期',
        },
        'sh.600276': {
            'company_name': '恒瑞医药',
            'industry': '医药制造',
            'business_model': '通过研发、生产和销售创新药及仿制药赚取利润，核心在于持续的创新药管线',
            'core_products': '抗肿瘤药、麻醉药、造影剂等',
            'competitive_advantage': '国内创新药龙头、研发投入高、管线丰富、销售网络强',
            'industry_position': '中国创新药龙头企业',
            'growth_drivers': '创新药上市、医保谈判、国际化',
            'risk_factors': '药品降价（集采）、研发失败风险、医保控费',
        },
        'sh.601318': {
            'company_name': '中国平安',
            'industry': '综合金融',
            'business_model': '通过保险、银行、投资等综合金融服务赚取利润，核心是保险业务的承保利润和投资收益',
            'core_products': '寿险、财险、银行、投资',
            'competitive_advantage': '综合金融平台、科技赋能、代理人规模、品牌',
            'industry_position': '中国保险业龙头',
            'growth_drivers': '保险深度提升、科技金融、综合金融协同',
            'risk_factors': '利率下行、投资波动、代理人流失、监管政策',
        },
        'sh.601398': {
            'company_name': '工商银行',
            'industry': '商业银行',
            'business_model': '通过存贷款利差和金融服务赚取利润，规模优势显著',
            'core_products': '公司银行业务、个人银行业务、资金业务',
            'competitive_advantage': '全球最大银行、网点覆盖广、客户基础庞大、成本优势',
            'industry_position': '中国银行业绝对龙头',
            'growth_drivers': '经济增长、普惠金融、国际化',
            'risk_factors': '利率市场化、不良贷款、经济周期、数字化转型压力',
        },
        'sh.601857': {
            'company_name': '中国石油',
            'industry': '石油天然气',
            'business_model': '通过勘探、开发、生产和销售石油天然气赚取利润，产业链一体化',
            'core_products': '原油、天然气、成品油',
            'competitive_advantage': '资源储量、产业链一体化、国企地位',
            'industry_position': '中国最大油气生产商',
            'growth_drivers': '油价上涨、天然气需求增长、海外业务',
            'risk_factors': '油价波动、能源转型、地缘政治、成本管控',
        },
        'sh.603288': {
            'company_name': '海天味业',
            'industry': '调味品制造',
            'business_model': '通过生产和销售酱油、蚝油等调味品赚取利润，依靠品牌、规模和渠道优势',
            'core_products': '酱油、蚝油、酱料',
            'competitive_advantage': '品牌龙头地位、规模效应、渠道下沉、成本控制',
            'industry_position': '中国调味品行业龙头',
            'growth_drivers': '渗透率提升、品类扩张、提价、餐饮恢复',
            'risk_factors': '原材料成本上涨、竞争加剧、食品安全',
        },
        'sz.000002': {
            'company_name': '万科A',
            'industry': '房地产开发',
            'business_model': '通过开发和销售住宅及商业地产赚取利润，高周转模式',
            'core_products': '住宅开发、商业地产、物业管理',
            'competitive_advantage': '品牌、管理能力、融资成本低、全国布局',
            'industry_position': '中国房地产龙头企业',
            'growth_drivers': '城镇化、旧改、物业管理',
            'risk_factors': '房地产调控、负债率、行业周期下行、融资收紧',
        },
        'sz.002594': {
            'company_name': '比亚迪',
            'industry': '新能源汽车',
            'business_model': '通过设计、制造和销售新能源汽车及动力电池赚取利润，垂直整合优势',
            'core_products': '新能源汽车（DM-i/EV）、动力电池',
            'competitive_advantage': '垂直整合（电池自产）、技术积累、产品矩阵丰富、成本控制',
            'industry_position': '中国新能源汽车销量第一',
            'growth_drivers': '新能源渗透率提升、出口增长、技术迭代',
            'risk_factors': '补贴退坡、竞争加剧、原材料涨价、产能扩张风险',
        },
        'sz.300750': {
            'company_name': '宁德时代',
            'industry': '动力电池',
            'business_model': '通过研发、制造和销售锂离子动力电池系统赚取利润，服务新能源汽车行业',
            'core_products': '动力电池系统、储能系统',
            'competitive_advantage': '全球市占率第一、技术领先、客户覆盖广、规模效应',
            'industry_position': '全球动力电池龙头',
            'growth_drivers': '电动车渗透率提升、储能需求、海外扩张',
            'risk_factors': '客户集中度、上游原材料涨价、技术路线变化、竞争加剧',
        },
    }
    
    return company_database.get(code, {
        'company_name': company_name,
        'industry': '未知',
        'business_model': '信息不足',
        'core_products': '未知',
        'competitive_advantage': '未知',
        'industry_position': '未知',
        'growth_drivers': '未知',
        'risk_factors': '未知',
    })


def format_company_info_for_llm(company_info: Dict[str, Any]) -> str:
    """
    将公司信息格式化为LLM友好的文本
    
    Args:
        company_info: 公司信息字典
    
    Returns:
        格式化的文本
    """
    if not company_info:
        return "商业信息不足"
    
    formatted = f"""
【公司基本信息】
- 公司名称: {company_info.get('company_name', '未知')}
- 所属行业: {company_info.get('industry', '未知')}
- 行业地位: {company_info.get('industry_position', '未知')}

【商业模式】
{company_info.get('business_model', '信息不足')}

【核心产品/服务】
{company_info.get('core_products', '未知')}

【核心竞争优势】
{company_info.get('competitive_advantage', '未知')}

【增长驱动因素】
{company_info.get('growth_drivers', '未知')}

【主要风险因素】
{company_info.get('risk_factors', '未知')}
"""
    return formatted.strip()
