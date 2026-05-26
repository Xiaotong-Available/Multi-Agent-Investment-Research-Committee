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

    # 10. 应收账款/营收 趋势
    if 'receivable_ratio' in df_asof.columns:
        trend_features['receivable_ratio'] = extract_financial_trend(df_asof, 'receivable_ratio', periods=20)

    # 11. 存货/营收 趋势
    if 'inventory_ratio' in df_asof.columns:
        trend_features['inventory_ratio'] = extract_financial_trend(df_asof, 'inventory_ratio', periods=20)

    # 12. 资产负债率 趋势
    if 'leverage' in df_asof.columns:
        trend_features['leverage'] = extract_financial_trend(df_asof, 'leverage', periods=20)

    logger.info(f"Generated {len(trend_features)} trend features")
    return trend_features


def _fmt_series(lines: list, label: str, feat: Dict, fmt_fn, note: str = ''):
    """Format a single metric series as raw observation"""
    if feat is None:
        return
    history = feat.get('history', [])
    current = feat.get('current', np.nan)
    avg = feat.get('avg_5y', np.nan)
    mn = feat.get('min_5y', np.nan)
    mx = feat.get('max_5y', np.nan)

    clean_hist = [v for v in history if not (isinstance(v, float) and np.isnan(v))]
    if not clean_hist and (isinstance(current, float) and np.isnan(current)):
        return

    lines.append(f"\n{label}:")
    if clean_hist:
        hist_str = " → ".join([fmt_fn(v) for v in clean_hist])
        lines.append(f"  近{len(clean_hist)}期序列: {hist_str}")

    parts = []
    if not (isinstance(avg, float) and np.isnan(avg)):
        parts.append(f"5年均值: {fmt_fn(avg)}")
    if not (isinstance(mn, float) and np.isnan(mn)) and not (isinstance(mx, float) and np.isnan(mx)):
        parts.append(f"5年区间: {fmt_fn(mn)} ~ {fmt_fn(mx)}")
    if parts:
        lines.append(f"  {' | '.join(parts)}")

    if note:
        lines.append(f"  ⚠️ {note}")


def format_trend_features_for_llm(trend_features: Dict[str, Any]) -> str:
    """
    将趋势特征格式化为LLM可读的文本
    
    设计原则：
    - 展示原始季度序列，不做趋势预判
    - 给出5年均值和极值区间，让专家自行判断是波动还是趋势
    - 附加数据口径和局限性说明
    
    Args:
        trend_features: 趋势特征字典
    
    Returns:
        格式化的文本
    """
    if not trend_features:
        return "暂无历史趋势数据"

    pct = lambda v: f"{v:.1%}"
    flt2 = lambda v: f"{v:.2f}"

    lines = ["以下为季度采样的历史序列（从旧到新），请结合序列走势自行判断趋势方向。"]

    # ---- 盈利能力 ----
    lines.append("\n--- 盈利能力 ---")
    _fmt_series(lines, "ROE（加权平均）", trend_features.get('roe'), pct)
    _fmt_series(lines, "毛利率", trend_features.get('gross_margin'), pct)
    _fmt_series(lines, "净利润率", trend_features.get('margin'), pct)

    # ---- 增长 ----
    lines.append("\n--- 增长 ---")
    yoy_feat = trend_features.get('profit_yoy')
    if yoy_feat:
        _fmt_series(lines, "净利润增速（YoY）", yoy_feat, pct)
    growth_feat = trend_features.get('profit_growth')
    if growth_feat:
        cagr = growth_feat.get('cagr_5y', np.nan)
        if not (isinstance(cagr, float) and np.isnan(cagr)):
            lines.append(f"  5年净利润CAGR: {cagr:.1%}")
    rev_feat = trend_features.get('revenue_growth')
    if rev_feat:
        rev_cagr = rev_feat.get('cagr_5y', np.nan)
        if not (isinstance(rev_cagr, float) and np.isnan(rev_cagr)):
            lines.append(f"  5年营收CAGR: {rev_cagr:.1%}")

    # ---- 现金流与资产质量 ----
    lines.append("\n--- 现金流与资产质量 ---")
    _fmt_series(lines, "CFO/净利润（现金流质量）", trend_features.get('cfo_quality'), flt2,
                note="单季极端值常见于制造业（备货/回款节奏）、建筑业（项目结算周期），"
                     "不宜仅凭单期负值判定利润质量结构性恶化，需观察连续多季趋势")
    _fmt_series(lines, "应收账款/营收", trend_features.get('receivable_ratio'), flt2)
    _fmt_series(lines, "存货/营收", trend_features.get('inventory_ratio'), flt2)
    _fmt_series(lines, "资产负债率", trend_features.get('leverage'), pct)

    # ---- 估值历史位置 ----
    lines.append("\n--- 估值历史位置 ---")
    for key, label in [('pe_valuation', 'PE(TTM)'), ('pb_valuation', 'PB(MRQ)')]:
        v = trend_features.get(key)
        if v:
            parts = []
            cur = v.get('current', np.nan)
            avg5 = v.get('avg_5y', np.nan)
            pctl = v.get('percentile_5y', np.nan)
            if not (isinstance(cur, float) and np.isnan(cur)):
                parts.append(f"当前 {cur:.1f}x")
            if not (isinstance(avg5, float) and np.isnan(avg5)):
                parts.append(f"5年均值 {avg5:.1f}x")
            if not (isinstance(pctl, float) and np.isnan(pctl)):
                parts.append(f"5年分位 {pctl:.0%}")
            if parts:
                lines.append(f"{label}: {' | '.join(parts)}")
    lines.append("  ⚠️ 低分位可能是错杀、价值陷阱、周期底部或结构性下台阶，仅凭分位高低不能判定")

    # ---- 数据局限性 ----
    lines.append("\n--- 数据局限性说明（专家必读） ---")
    lines.append("1. 财务数据为季报/半年报/年报混合口径，季节性差异可能很大")
    lines.append("2. 单期极端值（如CFO负、ROE骤降）不能直接等同于结构性恶化，需至少连续4季确认")
    lines.append("3. 以上数据不包含经营层面信息（产品结构、下游需求、产能利用率、订单趋势），"
                 "财务指标不能替代商业分析")
    lines.append("4. 若要做结构性判断（如'坏生意''护城河消失'），需要的证据门槛远高于当前数据所能提供的")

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
