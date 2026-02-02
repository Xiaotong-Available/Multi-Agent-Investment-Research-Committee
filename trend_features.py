"""
历史趋势特征提取模块
为专家提供多年历史数据的趋势分析
"""
import pandas as pd
import numpy as np
from typing import Dict, List, Any, Optional
import logging

logger = logging.getLogger(__name__)


def calculate_trend_direction(values: List[float], threshold: float = 0.05) -> str:
    """
    计算趋势方向
    
    Args:
        values: 数值列表（从旧到新）
        threshold: 判断阈值
    
    Returns:
        'improving', 'stable', 'declining'
    """
    if not values or len(values) < 2:
        return 'unknown'
    
    # 过滤NaN
    clean_values = [v for v in values if not np.isnan(v)]
    if len(clean_values) < 2:
        return 'unknown'
    
    # 计算首尾变化率
    first_val = clean_values[0]
    last_val = clean_values[-1]
    
    if first_val == 0:
        return 'unknown'
    
    change_rate = (last_val - first_val) / abs(first_val)
    
    if change_rate > threshold:
        return 'improving'
    elif change_rate < -threshold:
        return 'declining'
    else:
        return 'stable'


def extract_financial_trend(df: pd.DataFrame, 
                            field: str, 
                            periods: int = 20,
                            quarterly: bool = True) -> Dict[str, Any]:
    """
    提取财务指标的历史趋势
    
    Args:
        df: panel数据（日频，已对齐财务数据）
        field: 财务字段名
        periods: 回溯期数（默认20期=5年）
        quarterly: 是否按季度采样
    
    Returns:
        趋势特征字典
    """
    if df.empty or field not in df.columns:
        return {
            'trend': 'unknown',
            'current': np.nan,
            'history': [],
            'avg_3y': np.nan,
        }
    
    # 按季度采样（取每季度最后一个交易日）
    if quarterly:
        df_sample = df.copy()
        df_sample['quarter'] = pd.to_datetime(df_sample['date']).dt.to_period('Q')
        df_sample = df_sample.groupby('quarter').last().reset_index()
    else:
        df_sample = df
    
    # 取最近N期
    recent_data = df_sample[field].tail(periods).values
    
    # 计算趋势
    trend = calculate_trend_direction(recent_data.tolist())
    
    # 计算5年均值（约20个季度）
    avg_5y = np.nanmean(recent_data[-20:]) if len(recent_data) >= 20 else np.nanmean(recent_data)
    
    return {
        'trend': trend,
        'current': recent_data[-1] if len(recent_data) > 0 else np.nan,
        'history': recent_data[-8:].tolist(),  # 最近8期（2年）
        'avg_5y': avg_5y,
        'min_5y': np.nanmin(recent_data[-20:]) if len(recent_data) >= 20 else np.nan,
        'max_5y': np.nanmax(recent_data[-20:]) if len(recent_data) >= 20 else np.nan,
    }


def extract_valuation_trend(df: pd.DataFrame, 
                            field: str,
                            window_days: int = 1260) -> Dict[str, Any]:
    """
    提取估值指标的历史趋势
    
    Args:
        df: panel数据（日频）
        field: 估值字段名（如peTTM, pbMRQ）
        window_days: 回溯天数（默认5年约1260交易日）
    
    Returns:
        估值趋势特征字典
    """
    if df.empty or field not in df.columns:
        return {
            'trend': 'unknown',
            'current': np.nan,
            'vs_5y_avg': np.nan,
            'percentile_5y': np.nan,
        }
    
    # 取最近window_days的数据
    recent_data = df[field].tail(window_days)
    
    current = recent_data.iloc[-1] if len(recent_data) > 0 else np.nan
    avg_5y = recent_data.mean()
    
    # 计算当前值在历史中的百分位
    if not np.isnan(current) and len(recent_data) > 0:
        percentile_5y = (recent_data < current).sum() / len(recent_data)
    else:
        percentile_5y = np.nan
    
    # 计算相对倍数
    vs_5y_avg = current / avg_5y if (avg_5y and not np.isnan(avg_5y) and avg_5y != 0) else np.nan
    
    # 判断趋势
    if not np.isnan(vs_5y_avg):
        if vs_5y_avg > 1.2:
            trend = 'expanding'
        elif vs_5y_avg < 0.8:
            trend = 'compressing'
        else:
            trend = 'stable'
    else:
        trend = 'unknown'
    
    return {
        'trend': trend,
        'current': float(current) if not np.isnan(current) else np.nan,
        'avg_5y': float(avg_5y) if not np.isnan(avg_5y) else np.nan,
        'vs_5y_avg': float(vs_5y_avg) if not np.isnan(vs_5y_avg) else np.nan,
        'percentile_5y': float(percentile_5y) if not np.isnan(percentile_5y) else np.nan,
    }


def extract_growth_trend(df: pd.DataFrame,
                        base_field: str,
                        periods: int = 20) -> Dict[str, Any]:
    """
    提取增长趋势（判断加速/减速）
    
    Args:
        df: panel数据
        base_field: 基础字段（如netProfit）
        periods: 回溯期数（默认20期=5年）
    
    Returns:
        增长趋势特征
    """
    if df.empty or base_field not in df.columns:
        return {
            'trend': 'unknown',
            'current_yoy': np.nan,
            'cagr_3y': np.nan,
        }
    
    # 按季度采样
    df_sample = df.copy()
    df_sample['quarter'] = pd.to_datetime(df_sample['date']).dt.to_period('Q')
    df_sample = df_sample.groupby('quarter').last().reset_index()
    
    # 取最近N期
    recent_data = df_sample[base_field].tail(periods).values
    
    # 计算YoY增速（最近4期）
    yoy_rates = []
    if len(recent_data) >= 4:
        for i in range(3, len(recent_data)):
            if recent_data[i-4] != 0 and not np.isnan(recent_data[i-4]):
                yoy = (recent_data[i] - recent_data[i-4]) / abs(recent_data[i-4])
                yoy_rates.append(yoy)
    
    current_yoy = yoy_rates[-1] if yoy_rates else np.nan
    
    # 计算CAGR（如果有5年数据）
    cagr_5y = np.nan
    if len(recent_data) >= 20:
        start_val = recent_data[-20]
        end_val = recent_data[-1]
        if start_val > 0 and not np.isnan(start_val):
            cagr_5y = (end_val / start_val) ** (1/5) - 1
    
    # 判断增长趋势（看YoY增速是否加速）
    trend = 'unknown'
    if len(yoy_rates) >= 3:
        recent_avg = np.mean(yoy_rates[-2:])
        earlier_avg = np.mean(yoy_rates[:2])
        if recent_avg > earlier_avg + 0.05:
            trend = 'accelerating'
        elif recent_avg < earlier_avg - 0.05:
            trend = 'decelerating'
        else:
            trend = 'stable'
    
    return {
        'trend': trend,
        'current_yoy': float(current_yoy) if not np.isnan(current_yoy) else np.nan,
        'yoy_history': [float(r) for r in yoy_rates[-8:]] if yoy_rates else [],
        'cagr_5y': float(cagr_5y) if not np.isnan(cagr_5y) else np.nan,
    }


def generate_trend_features(panel_df: pd.DataFrame, asof_date: pd.Timestamp) -> Dict[str, Any]:
    """
    生成完整的趋势特征包
    
    Args:
        panel_df: 面板数据
        asof_date: 截止日期
    
    Returns:
        趋势特征字典
    """
    # 筛选截止日期之前的数据
    df_asof = panel_df[panel_df['date'] <= asof_date].copy()
    
    if df_asof.empty:
        logger.warning(f"No data before {asof_date}")
        return {}
    
    trend_features = {}
    
    # 1. ROE趋势（5年）
    if 'roeAvg' in df_asof.columns:
        trend_features['roe'] = extract_financial_trend(df_asof, 'roeAvg', periods=20)
    
    # 2. 净利润增长趋势（5年）
    if 'netProfit' in df_asof.columns:
        trend_features['profit_growth'] = extract_growth_trend(df_asof, 'netProfit', periods=20)
    
    # 3. 净利润增速趋势（5年）
    if 'YOYNI' in df_asof.columns:
        trend_features['profit_yoy'] = extract_financial_trend(df_asof, 'YOYNI', periods=20)
    
    # 4. 净利润率趋势（5年）
    if 'npMargin' in df_asof.columns:
        trend_features['margin'] = extract_financial_trend(df_asof, 'npMargin', periods=20)
    
    # 5. 毛利率趋势（5年）
    if 'gpMargin' in df_asof.columns:
        trend_features['gross_margin'] = extract_financial_trend(df_asof, 'gpMargin', periods=20)
    
    # 6. 现金流质量趋势（5年）
    if 'cfo_quality' in df_asof.columns:
        trend_features['cfo_quality'] = extract_financial_trend(df_asof, 'cfo_quality', periods=20)
    
    # 7. PE估值趋势
    if 'peTTM' in df_asof.columns:
        trend_features['pe_valuation'] = extract_valuation_trend(df_asof, 'peTTM', window_days=1260)
    
    # 8. PB估值趋势
    if 'pbMRQ' in df_asof.columns:
        trend_features['pb_valuation'] = extract_valuation_trend(df_asof, 'pbMRQ', window_days=1260)
    
    # 9. 营收增长趋势（5年）
    if 'MBRevenue' in df_asof.columns:
        trend_features['revenue_growth'] = extract_growth_trend(df_asof, 'MBRevenue', periods=20)
    
    logger.info(f"Generated {len(trend_features)} trend features")
    return trend_features


def format_trend_features_for_llm(trend_features: Dict[str, Any]) -> str:
    """
    将趋势特征格式化为LLM可读的文本
    
    Args:
        trend_features: 趋势特征字典
    
    Returns:
        格式化的文本
    """
    if not trend_features:
        return "暂无历史趋势数据"
    
    lines = []
    
    # ROE趋势
    if 'roe' in trend_features:
        roe = trend_features['roe']
        lines.append(f"**ROE趋势（5年）**: {roe['trend']}")
        lines.append(f"  - 当前值: {roe['current']:.2%}" if not np.isnan(roe['current']) else "  - 当前值: N/A")
        lines.append(f"  - 5年均值: {roe['avg_5y']:.2%}" if not np.isnan(roe['avg_5y']) else "  - 5年均值: N/A")
        if roe['history']:
            hist_str = " → ".join([f"{v:.1%}" for v in roe['history'] if not np.isnan(v)])
            lines.append(f"  - 近8期（2年）: {hist_str}")
    
    # 盈利增长趋势
    if 'profit_growth' in trend_features:
        growth = trend_features['profit_growth']
        lines.append(f"\n**盈利增长趋势（5年）**: {growth['trend']}")
        if not np.isnan(growth['current_yoy']):
            lines.append(f"  - 当前YoY: {growth['current_yoy']:.1%}")
        if not np.isnan(growth['cagr_5y']):
            lines.append(f"  - 5年CAGR: {growth['cagr_5y']:.1%}")
    
    # 净利润增速趋势
    if 'profit_yoy' in trend_features:
        yoy = trend_features['profit_yoy']
        lines.append(f"\n**净利润增速趋势（5年）**: {yoy['trend']}")
        if not np.isnan(yoy['current']):
            lines.append(f"  - 当前增速: {yoy['current']:.1%}")
        if yoy['history']:
            hist_str = " → ".join([f"{v:.1%}" for v in yoy['history'] if not np.isnan(v)])
            lines.append(f"  - 近8期（2年）: {hist_str}")
    
    # 利润率趋势
    if 'margin' in trend_features:
        margin = trend_features['margin']
        lines.append(f"\n**净利润率趋势（5年）**: {margin['trend']}")
        if not np.isnan(margin['current']):
            lines.append(f"  - 当前值: {margin['current']:.2%}")
        if not np.isnan(margin['avg_5y']):
            lines.append(f"  - 5年均值: {margin['avg_5y']:.2%}")
    
    # PE估值趋势
    if 'pe_valuation' in trend_features:
        pe = trend_features['pe_valuation']
        lines.append(f"\n**PE估值趋势**: {pe['trend']}")
        if not np.isnan(pe['current']):
            lines.append(f"  - 当前PE: {pe['current']:.1f}倍")
        if not np.isnan(pe['avg_5y']):
            lines.append(f"  - 5年均值: {pe['avg_5y']:.1f}倍")
        if not np.isnan(pe['vs_5y_avg']):
            lines.append(f"  - 相对位置: {pe['vs_5y_avg']:.2f}x (当前/均值)")
        if not np.isnan(pe['percentile_5y']):
            lines.append(f"  - 历史分位数: {pe['percentile_5y']:.1%}")
    
    # PB估值趋势
    if 'pb_valuation' in trend_features:
        pb = trend_features['pb_valuation']
        lines.append(f"\n**PB估值趋势**: {pb['trend']}")
        if not np.isnan(pb['current']):
            lines.append(f"  - 当前PB: {pb['current']:.2f}倍")
        if not np.isnan(pb['vs_5y_avg']):
            lines.append(f"  - 相对位置: {pb['vs_5y_avg']:.2f}x")
    
    return "\n".join(lines)


if __name__ == "__main__":
    # 测试代码
    import sys
    sys.path.insert(0, '.')
    from preprocess import merge_price_financial_to_panel
    
    logging.basicConfig(level=logging.INFO)
    
    # 测试贵州茅台
    code = 'sh.600519'
    daily_df = pd.read_csv(f'data_cache/daily/{code.replace(".", "_")}.csv')
    financial_df = pd.read_csv(f'data_cache/financial/{code.replace(".", "_")}.csv')
    
    panel_dict = merge_price_financial_to_panel({code: daily_df}, {code: financial_df})
    panel_df = panel_dict[code]
    
    asof_date = pd.Timestamp('2024-07-31')
    
    print("="*80)
    print(f"测试趋势特征提取：{code} @ {asof_date}")
    print("="*80)
    
    trend_features = generate_trend_features(panel_df, asof_date)
    
    print("\n结构化数据：")
    for key, value in trend_features.items():
        print(f"\n{key}:")
        print(f"  {value}")
    
    print("\n"+"="*80)
    print("LLM可读格式：")
    print("="*80)
    print(format_trend_features_for_llm(trend_features))
