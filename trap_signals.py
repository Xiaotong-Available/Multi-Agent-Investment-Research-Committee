"""
陷阱信号检测模块
基于硬信号生成陷阱证据包，用于 LLM 分析
"""
import pandas as pd
import numpy as np
import logging
from typing import Dict, Any, List
import config
from search_tool import search_company_info, format_company_info_for_llm
from datetime import datetime

logger = logging.getLogger(__name__)


def detect_financial_illusion(row: pd.Series, 
                               thresholds: Dict[str, float]) -> Dict[str, Any]:
    """
    检测财务幻象
    
    Signals:
        - CFO质量低（现金流/净利润 < 阈值）
        - 应收账款异常（历史分位高）
        - 存货异常（历史分位高）
    
    Args:
        row: 单日数据行
        thresholds: 阈值配置
    
    Returns:
        检测结果字典
    """
    signals = {}
    triggered = False
    evidence = []
    
    # CFO质量（比率层面）
    cfo_quality = row.get('cfo_quality', np.nan)
    if pd.notna(cfo_quality):
        if cfo_quality < thresholds['cfo_quality_low']:
            triggered = True
            evidence.append(f"CFO质量低: CFO/净利润={cfo_quality:.2f}（阈值{thresholds['cfo_quality_low']}）")
            signals['cfo_quality_low'] = True
        else:
            signals['cfo_quality_low'] = False

        # 方向性失败：CFO为负而利润为正（比低比率更严重）
        np_margin = row.get('npMargin', np.nan)
        if cfo_quality < 0 and pd.notna(np_margin) and np_margin > 0:
            triggered = True
            evidence.append(f"经营现金流方向性为负（利润正+CFO负）：CFO/NI={cfo_quality:.2f}，净利率={np_margin:.2%}——利润缺乏现金支撑")
            signals['cfo_directional_negative'] = True
        else:
            signals['cfo_directional_negative'] = False

        # 应计项目比率：accruals = NI - CFO，用CFO/NI倒推
        # accruals_ratio = 1 - cfo_quality（即NI中有多少比例是"纸面"利润）
        accruals_ratio = 1.0 - cfo_quality
        if accruals_ratio > thresholds.get('accruals_ratio_high', 1.5):
            triggered = True
            evidence.append(f"应计项目比率极高: {accruals_ratio:.2f}（即利润中约{accruals_ratio:.0%}为非现金应计，质量堪忧）")
            signals['accruals_ratio_high'] = True
        else:
            signals['accruals_ratio_high'] = False

    # 应收账款占比分位
    receivable_pct = row.get('receivable_ratio_percentile', np.nan)
    if pd.notna(receivable_pct):
        if receivable_pct > thresholds['receivable_high']:
            triggered = True
            evidence.append(f"应收账款占比处于历史高位: 分位={receivable_pct:.2f}")
            signals['receivable_high'] = True
        else:
            signals['receivable_high'] = False

    # 存货占比分位
    inventory_pct = row.get('inventory_ratio_percentile', np.nan)
    if pd.notna(inventory_pct):
        if inventory_pct > thresholds['inventory_high']:
            triggered = True
            evidence.append(f"存货占比处于历史高位: 分位={inventory_pct:.2f}")
            signals['inventory_high'] = True
        else:
            signals['inventory_high'] = False

    # 毛利率-净利率剪刀差：毛利分位高但净利分位低，说明费用/损耗吸收利润
    gp_pct = row.get('gp_margin_percentile', np.nan)
    np_pct = row.get('np_margin_percentile', np.nan)
    if pd.notna(gp_pct) and pd.notna(np_pct):
        margin_gap = gp_pct - np_pct
        if margin_gap > thresholds.get('margin_gap_high', 0.4):
            triggered = True
            evidence.append(f"毛利率-净利率剪刀差扩大: 毛利分位={gp_pct:.2f}，净利分位={np_pct:.2f}（差值{margin_gap:.2f}）——期间费用或减值大幅侵蚀毛利")
            signals['margin_gap_high'] = True
        else:
            signals['margin_gap_high'] = False

    max_signals = 6  # CFO低/CFO负/应计/应收/存货/剪刀差
    return {
        'triggered': triggered,
        'signals': signals,
        'evidence': evidence,
        'severity': min(len(evidence) / max_signals, 1.0)
    }


def detect_cycle_peak(row: pd.Series, 
                     thresholds: Dict[str, float]) -> Dict[str, Any]:
    """
    检测周期顶部
    
    Signals:
        - 盈利增速处于历史高位
        - 周期强度高
        - 相位接近顶部
    
    Args:
        row: 单日数据行
        thresholds: 阈值配置
    
    Returns:
        检测结果字典
    """
    signals = {}
    triggered = False
    evidence = []
    
    # 净利润增速分位（如果有 YOYNI）
    profit_growth_pct = row.get('YOYNI', np.nan)
    if pd.notna(profit_growth_pct):
        # 简化：直接用值判断（实际应计算历史分位）
        if profit_growth_pct > 50:  # 增速 > 50%
            triggered = True
            evidence.append(f"净利润高增长: YoY={profit_growth_pct:.2f}%")
            signals['profit_growth_high'] = True
        else:
            signals['profit_growth_high'] = False
    
    # 周期强度
    cycle_strength = row.get('cycle_strength', np.nan)
    if pd.notna(cycle_strength):
        if cycle_strength > thresholds['cycle_strength_high']:
            triggered = True
            evidence.append(f"周期强度高: {cycle_strength:.2f}")
            signals['cycle_strength_high'] = True
        else:
            signals['cycle_strength_high'] = False
    
    # 周期相位（顶部区间）
    cycle_phase = row.get('cycle_phase', np.nan)
    if pd.notna(cycle_phase):
        peak_range = thresholds['cycle_phase_peak']
        if peak_range[0] <= cycle_phase <= peak_range[1]:
            triggered = True
            evidence.append(f"周期相位在顶部: {cycle_phase:.2f} rad")
            signals['cycle_phase_peak'] = True
        else:
            signals['cycle_phase_peak'] = False
    
    return {
        'triggered': triggered,
        'signals': signals,
        'evidence': evidence,
        'severity': len(evidence) / 3.0
    }


def detect_crowded_trade(row: pd.Series, 
                        thresholds: Dict[str, float]) -> Dict[str, Any]:
    """
    检测拥挤交易
    
    Signals:
        - 换手率历史高位
        - 波动率高
        - 极端涨跌频繁
    
    Args:
        row: 单日数据行
        thresholds: 阈值配置
    
    Returns:
        检测结果字典
    """
    signals = {}
    triggered = False
    evidence = []
    
    # 换手率分位
    turnover_pct = row.get('turn_percentile', np.nan)
    if pd.notna(turnover_pct):
        if turnover_pct > thresholds['turnover_high']:
            triggered = True
            evidence.append(f"换手率高: 分位={turnover_pct:.2f}")
            signals['turnover_high'] = True
        else:
            signals['turnover_high'] = False
    
    # 波动率分位
    vol_20 = row.get('vol_20', np.nan)
    vol_20_pct = row.get('vol_20_pct', np.nan)
    if pd.notna(vol_20_pct):
        if vol_20_pct > thresholds['volatility_high']:
            triggered = True
            evidence.append(f"波动率高: 分位={vol_20_pct:.2f}")
            signals['volatility_high'] = True
        else:
            signals['volatility_high'] = False
    
    # 极端波动次数
    extreme_count = row.get('extreme_count_20d', np.nan)
    if pd.notna(extreme_count):
        if extreme_count > thresholds['extreme_moves_count']:
            triggered = True
            evidence.append(f"极端波动频繁: {int(extreme_count)}次/20天")
            signals['extreme_moves_frequent'] = True
        else:
            signals['extreme_moves_frequent'] = False
    
    return {
        'triggered': triggered,
        'signals': signals,
        'evidence': evidence,
        'severity': len(evidence) / 3.0
    }


def detect_valuation_consensus(row: pd.Series, 
                               thresholds: Dict[str, float]) -> Dict[str, Any]:
    """
    检测估值共识（估值过高）
    
    Signals:
        - PE 历史高位
        - PB 历史高位
    
    Args:
        row: 单日数据行
        thresholds: 阈值配置
    
    Returns:
        检测结果字典
    """
    signals = {}
    triggered = False
    evidence = []
    
    # PE 分位
    pe = row.get('peTTM', np.nan)
    pe_pct = row.get('peTTM_pct', np.nan)
    if pd.notna(pe_pct):
        if pe_pct > thresholds['pe_high']:
            triggered = True
            evidence.append(f"PE历史高位: 分位={pe_pct:.2f}, PE={pe:.2f}")
            signals['pe_high'] = True
        else:
            signals['pe_high'] = False
    
    # PB 分位
    pb = row.get('pbMRQ', np.nan)
    pb_pct = row.get('pbMRQ_pct', np.nan)
    if pd.notna(pb_pct):
        if pb_pct > thresholds['pb_high']:
            triggered = True
            evidence.append(f"PB历史高位: 分位={pb_pct:.2f}, PB={pb:.2f}")
            signals['pb_high'] = True
        else:
            signals['pb_high'] = False
    
    return {
        'triggered': triggered,
        'signals': signals,
        'evidence': evidence,
        'severity': len(evidence) / 2.0
    }


def detect_narrative_bubble(row: pd.Series, 
                            thresholds: Dict[str, float]) -> Dict[str, Any]:
    """
    检测叙事泡沫（proxy: 估值扩张但盈利不匹配）
    
    Signals:
        - PE 快速扩张
        - 净利润增速低或负
    
    Args:
        row: 单日数据行
        thresholds: 阈值配置
    
    Returns:
        检测结果字典
    """
    signals = {}
    triggered = False
    evidence = []
    
    # 估值扩张速度（简化：用 PE 增长率）
    # 这里需要前一期的 PE，简化处理
    pe = row.get('peTTM', np.nan)
    
    # 净利润增速
    profit_growth = row.get('YOYNI', np.nan)
    if pd.notna(profit_growth):
        if profit_growth < thresholds['profit_mismatch'] * 100:
            triggered = True
            evidence.append(f"盈利与估值不匹配: 净利润YoY={profit_growth:.2f}%")
            signals['profit_mismatch'] = True
        else:
            signals['profit_mismatch'] = False
    
    # 简化判断：PE 很高且盈利低增长
    if pd.notna(pe) and pe > 60 and pd.notna(profit_growth) and profit_growth < 10:
        triggered = True
        evidence.append(f"高估值低增长: PE={pe:.2f}, 增速={profit_growth:.2f}%")
        signals['valuation_profit_divergence'] = True
    
    return {
        'triggered': triggered,
        'signals': signals,
        'evidence': evidence,
        'severity': len(evidence) / 2.0
    }


def generate_evidence_pack(code: str, 
                          asof_date: pd.Timestamp,
                          panel_df: pd.DataFrame) -> Dict[str, Any]:
    """
    生成陷阱证据包
    
    Args:
        code: 股票代码
        asof_date: 截止日期
        panel_df: 面板数据
    
    Returns:
        证据包字典
    """
    # 获取截止日期的数据
    df_asof = panel_df[panel_df['date'] <= asof_date]
    if df_asof.empty:
        logger.warning(f"No data for {code} at {asof_date}")
        return None
    
    latest_row = df_asof.iloc[-1]
    thresholds = config.TRAP_THRESHOLDS
    
    # 运行各个检测器
    financial_illusion = detect_financial_illusion(latest_row, thresholds)
    cycle_peak = detect_cycle_peak(latest_row, thresholds)
    crowded_trade = detect_crowded_trade(latest_row, thresholds)
    valuation_consensus = detect_valuation_consensus(latest_row, thresholds)
    narrative_bubble = detect_narrative_bubble(latest_row, thresholds)
    
    # 提取关键指标
    key_metrics = {
        # 基础价格
        'close': float(latest_row.get('close', np.nan)),
        
        # 估值指标
        'peTTM': float(latest_row.get('peTTM', np.nan)),
        'pbMRQ': float(latest_row.get('pbMRQ', np.nan)),
        'pe_percentile_252d': float(latest_row.get('pe_percentile_252d', np.nan)),
        'pb_percentile_252d': float(latest_row.get('pb_percentile_252d', np.nan)),
        
        # 收益率与动量
        'return_20d': float(latest_row.get('return_20d', np.nan)),
        'return_60d': float(latest_row.get('return_60d', np.nan)),
        'return_120d': float(latest_row.get('return_120d', np.nan)),
        
        # 波动率
        'vol_20': float(latest_row.get('vol_20', np.nan)),
        'vol_60': float(latest_row.get('vol_60', np.nan)),
        
        # 均线系统
        'ma_20': float(latest_row.get('ma_20', np.nan)),
        'ma_60': float(latest_row.get('ma_60', np.nan)),
        'ma_120': float(latest_row.get('ma_120', np.nan)),
        
        # 技术指标
        'rsi_14': float(latest_row.get('rsi_14', np.nan)),
        'macd': float(latest_row.get('macd', np.nan)),
        'macd_signal': float(latest_row.get('macd_signal', np.nan)),
        'macd_hist': float(latest_row.get('macd_hist', np.nan)),
        'bb_position': float(latest_row.get('bb_position', np.nan)),
        'bb_width': float(latest_row.get('bb_width', np.nan)),
        
        # 周期指标
        'cycle_period': float(latest_row.get('cycle_period', np.nan)),
        'cycle_phase': float(latest_row.get('cycle_phase', np.nan)),
        'cycle_strength': float(latest_row.get('cycle_strength', np.nan)),
        'cycle_regime': str(latest_row.get('cycle_regime', 'neutral')),
        
        # 交易指标
        'turnover': float(latest_row.get('turn', np.nan)),
        'turn_percentile': float(latest_row.get('turn_percentile', np.nan)),
        'liquidity_20d': float(latest_row.get('liquidity_20d', np.nan)),
        'volume_ratio': float(latest_row.get('volume_ratio', np.nan)),
        
        # 盈利绝对值（供参考量级）
        'netProfit': float(latest_row.get('netProfit', np.nan)),

        # ⚠️ 财务质量与盈利能力指标（ROE/CFO/利润率/应收/存货/杠杆等）
        # 已移至【历史趋势分析】中的季度序列，请勿仅依据单点值判断。
    }
    
    # 获取公司商业信息
    company_info = search_company_info(code)
    company_info_text = format_company_info_for_llm(company_info)
    
    # 生成历史趋势特征
    from data.trend_features import generate_trend_features, format_trend_features_for_llm
    trend_features = generate_trend_features(panel_df, asof_date)
    trend_features_text = format_trend_features_for_llm(trend_features)

    # P0: 行业对比数据
    industry_context = {}
    industry_context_text = '暂无行业对比数据'
    try:
        from data_industry_baostock import get_industry_context
        industry_context = get_industry_context(code, asof_date)
        industry_context_text = industry_context.get('context_text', '暂无行业对比数据')
        # Enrich company_info with dynamically resolved industry name and company name
        ind_name = industry_context.get('industry_name')
        if ind_name and company_info.get('industry', '未知') in ('未知', '', None):
            company_info['industry'] = ind_name
        if company_info.get('company_name', code) == code:
            try:
                from data_industry_baostock import get_stock_name
                resolved = get_stock_name(code)
                if resolved:
                    company_info['company_name'] = resolved
            except Exception:
                pass
    except Exception as e:
        logger.warning(f"Industry context unavailable for {code}: {e}")

    # P1: 市场宏观代理（沪深300 PE/PB）
    macro_context = {}
    macro_context_text = '暂无宏观数据'
    try:
        from data_industry_baostock import get_macro_proxy_context
        macro_context = get_macro_proxy_context(asof_date)
        macro_context_text = macro_context.get('context_text', '暂无宏观数据')
    except Exception as e:
        logger.warning(f"Macro proxy context unavailable: {e}")

    # 构建证据包
    evidence_pack = {
        'code': code,
        'asof_date': asof_date.strftime('%Y-%m-%d'),
        'company_info': company_info,
        'company_info_text': company_info_text,
        'signals': {
            'financial_illusion': financial_illusion,
            'cycle_peak': cycle_peak,
            'crowded_trade': crowded_trade,
            'valuation_consensus': valuation_consensus,
            'narrative_bubble': narrative_bubble,
        },
        'key_metrics': key_metrics,
        'trend_features': trend_features,
        'trend_features_text': trend_features_text,
        'industry_context': industry_context,
        'industry_context_text': industry_context_text,
        'macro_context': macro_context,
        'macro_context_text': macro_context_text,
        'overall_risk_score': calculate_overall_risk_score(
            financial_illusion, cycle_peak, crowded_trade,
            valuation_consensus, narrative_bubble
        ),
    }
    
    return evidence_pack


def calculate_overall_risk_score(financial_illusion: Dict,
                                 cycle_peak: Dict,
                                 crowded_trade: Dict,
                                 valuation_consensus: Dict,
                                 narrative_bubble: Dict) -> float:
    """
    计算综合风险评分
    
    Args:
        各个陷阱检测结果
    
    Returns:
        0~1 的风险评分
    """
    # 简单加权平均
    weights = {
        'financial_illusion': 0.25,
        'cycle_peak': 0.20,
        'crowded_trade': 0.25,
        'valuation_consensus': 0.15,
        'narrative_bubble': 0.15,
    }
    
    score = 0.0
    for trap_type, weight in weights.items():
        trap_result = locals()[trap_type]
        if trap_result['triggered']:
            score += weight * trap_result['severity']
    
    return min(score, 1.0)


def batch_generate_evidence_packs(panel_dict: Dict[str, pd.DataFrame],
                                  asof_date: pd.Timestamp,
                                  stock_list: List[str]) -> Dict[str, Dict]:
    """
    批量生成证据包
    
    Args:
        panel_dict: {code: panel_df}
        asof_date: 截止日期
        stock_list: 要分析的股票列表
    
    Returns:
        {code: evidence_pack}
    """
    evidence_packs = {}
    
    for code in stock_list:
        if code not in panel_dict:
            logger.warning(f"No panel data for {code}")
            continue
        
        panel_df = panel_dict[code]
        evidence_pack = generate_evidence_pack(code, asof_date, panel_df)
        
        if evidence_pack is not None:
            evidence_packs[code] = evidence_pack
            logger.info(f"Generated evidence pack for {code}, risk_score={evidence_pack['overall_risk_score']:.2f}")
    
    return evidence_packs


if __name__ == "__main__":
    # 测试代码
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    # 创建测试数据
    test_row = pd.Series({
        'date': pd.Timestamp('2024-12-31'),
        'close': 50.0,
        'peTTM': 80.0,
        'pbMRQ': 10.0,
        'cfo_quality': 0.5,  # 低于阈值 0.7
        'receivable_ratio_percentile': 0.85,  # 高于阈值 0.8
        'cycle_strength': 0.75,  # 高于阈值 0.7
        'cycle_phase': 1.5,  # 在顶部区间
        'turn_percentile': 0.95,  # 高于阈值 0.9
        'vol_20': 0.03,
        'extreme_count_20d': 6,  # 高于阈值 5
        'YOYNI': -10,  # 低于阈值
    })
    
    thresholds = config.TRAP_THRESHOLDS
    
    print("\n=== Financial Illusion ===")
    result = detect_financial_illusion(test_row, thresholds)
    print(f"Triggered: {result['triggered']}")
    print(f"Evidence: {result['evidence']}")
    
    print("\n=== Cycle Peak ===")
    result = detect_cycle_peak(test_row, thresholds)
    print(f"Triggered: {result['triggered']}")
    print(f"Evidence: {result['evidence']}")
    
    print("\n=== Crowded Trade ===")
    result = detect_crowded_trade(test_row, thresholds)
    print(f"Triggered: {result['triggered']}")
    print(f"Evidence: {result['evidence']}")
