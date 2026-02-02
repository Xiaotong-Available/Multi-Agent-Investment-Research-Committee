"""
数据预处理与特征工程模块
包含价格数据清洗、衍生指标计算、财务指标加工、数据对齐
"""
import pandas as pd
import numpy as np
import logging
from typing import Optional, Dict, List
import config

logger = logging.getLogger(__name__)


def clean_price_df(df: pd.DataFrame) -> pd.DataFrame:
    """
    清洗价格数据
    
    Args:
        df: 原始日线数据
    
    Returns:
        清洗后的数据
    """
    if df is None or df.empty:
        return df
    
    df = df.copy()
    
    # 确保日期列为 datetime
    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'])
        df = df.sort_values('date').reset_index(drop=True)
    
    # 处理停牌日（tradestatus）
    if 'tradestatus' in df.columns:
        # 0=停牌 1=正常交易（tradestatus是int类型）
        df = df[df['tradestatus'] == 1].copy()
    
    # 处理缺失值（向前填充价格）
    price_cols = ['open', 'high', 'low', 'close', 'preclose']
    for col in price_cols:
        if col in df.columns:
            df[col] = df[col].fillna(method='ffill')
    
    # 处理成交量成交额缺失（填0）
    volume_cols = ['volume', 'amount', 'turn']
    for col in volume_cols:
        if col in df.columns:
            df[col] = df[col].fillna(0)
    
    # 删除价格全为 NaN 的行
    if 'close' in df.columns:
        df = df.dropna(subset=['close'])
    
    logger.info(f"Cleaned price data: {len(df)} records")
    return df


def add_derived_features_price(df: pd.DataFrame) -> pd.DataFrame:
    """
    添加价格衍生指标
    
    Features:
        - returns (1d, 5d, 20d, 60d)
        - MA (20, 60, 120) + MA slope
        - volatility (20, 60)
        - drawdown (60, 120)
        - liquidity (20d avg amount)
        - extreme moves count
    
    Args:
        df: 清洗后的日线数据
    
    Returns:
        添加特征后的数据
    """
    if df is None or df.empty:
        return df
    
    df = df.copy()
    
    # 收益率
    for window in config.RETURN_WINDOWS:
        df[f'return_{window}d'] = df['close'].pct_change(window)
    
    # 均线
    for window in config.MA_WINDOWS:
        df[f'ma_{window}'] = df['close'].rolling(window).mean()
        # 均线斜率（标准化）
        df[f'ma_{window}_slope'] = df[f'ma_{window}'].diff(5) / df[f'ma_{window}']
    
    # 波动率（收益率标准差）
    for window in config.VOL_WINDOWS:
        df[f'vol_{window}'] = df['return_1d'].rolling(window).std()
    
    # 回撤
    for window in config.DRAWDOWN_WINDOWS:
        rolling_max = df['close'].rolling(window, min_periods=1).max()
        df[f'drawdown_{window}'] = (df['close'] - rolling_max) / rolling_max
    
    # 流动性（平均成交额）
    if 'amount' in df.columns:
        df[f'liquidity_{config.LIQUIDITY_WINDOW}d'] = df['amount'].rolling(
            config.LIQUIDITY_WINDOW
        ).mean()
    
    # 换手率分位数（过去252天）
    if 'turn' in df.columns:
        df['turn_percentile'] = df['turn'].rolling(252, min_periods=20).apply(
            lambda x: pd.Series(x).rank(pct=True).iloc[-1] if len(x) > 0 else np.nan
        )
    
    # 极端波动次数（过去20天，涨跌幅 > 5%）
    df['extreme_move'] = (df['return_1d'].abs() > 0.05).astype(int)
    df['extreme_count_20d'] = df['extreme_move'].rolling(20).sum()
    
    # ===== 技术指标 =====
    # RSI (14日)
    df['rsi_14'] = calculate_rsi(df['close'], 14)
    
    # MACD
    macd_result = calculate_macd(df['close'])
    df['macd'] = macd_result['macd']
    df['macd_signal'] = macd_result['signal']
    df['macd_hist'] = macd_result['hist']
    
    # 布林带 (20日, 2倍标准差)
    bollinger = calculate_bollinger_bands(df['close'], 20, 2)
    df['bb_upper'] = bollinger['upper']
    df['bb_middle'] = bollinger['middle']
    df['bb_lower'] = bollinger['lower']
    df['bb_width'] = (bollinger['upper'] - bollinger['lower']) / bollinger['middle']
    df['bb_position'] = (df['close'] - bollinger['lower']) / (bollinger['upper'] - bollinger['lower'])
    
    # 估值分位数 (PE/PB 相对历史252日)
    if 'peTTM' in df.columns:
        df['pe_percentile_252d'] = df['peTTM'].rolling(252, min_periods=60).apply(
            lambda x: pd.Series(x).rank(pct=True).iloc[-1] if len(x) > 0 else np.nan
        )
    
    if 'pbMRQ' in df.columns:
        df['pb_percentile_252d'] = df['pbMRQ'].rolling(252, min_periods=60).apply(
            lambda x: pd.Series(x).rank(pct=True).iloc[-1] if len(x) > 0 else np.nan
        )
    
    # 价格动量 (120日收益率)
    df['return_120d'] = df['close'].pct_change(120)
    
    # 成交量动量 (20日成交量 vs 60日平均)
    if 'volume' in df.columns:
        df['volume_ma_20'] = df['volume'].rolling(20).mean()
        df['volume_ma_60'] = df['volume'].rolling(60).mean()
        df['volume_ratio'] = df['volume_ma_20'] / df['volume_ma_60']
    
    logger.info(f"Added price derived features: {df.shape[1]} columns")
    return df


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    """计算RSI指标"""
    delta = prices.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    return rsi


def calculate_macd(prices: pd.Series, fast=12, slow=26, signal=9) -> Dict[str, pd.Series]:
    """计算MACD指标"""
    ema_fast = prices.ewm(span=fast, adjust=False).mean()
    ema_slow = prices.ewm(span=slow, adjust=False).mean()
    macd = ema_fast - ema_slow
    macd_signal = macd.ewm(span=signal, adjust=False).mean()
    macd_hist = macd - macd_signal
    return {'macd': macd, 'signal': macd_signal, 'hist': macd_hist}


def calculate_bollinger_bands(prices: pd.Series, period=20, std_dev=2) -> Dict[str, pd.Series]:
    """计算布林带"""
    middle = prices.rolling(window=period).mean()
    std = prices.rolling(window=period).std()
    upper = middle + (std * std_dev)
    lower = middle - (std * std_dev)
    return {'upper': upper, 'middle': middle, 'lower': lower}


def add_derived_features_financial(df: pd.DataFrame) -> pd.DataFrame:
    """
    添加财务衍生指标
    
    Features:
        - CFO_quality = operatingCashFlow / netProfit
        - leverage = totalLiability / totalAsset
        - receivable_ratio = accountsReceivable / (MBRevenue or totalAssets)
        - inventory_ratio = inventory / (MBRevenue or totalAssets)
        - dupont sanity check
        - YoY growth rates
    
    Args:
        df: 财务数据
    
    Returns:
        添加特征后的数据
    """
    if df is None or df.empty:
        return df
    
    df = df.copy()
    
    # CFO质量（现金流/净利润）
    if 'CFOToNP' in df.columns:
        df['cfo_quality'] = df['CFOToNP']
    elif 'CFOToGr' in df.columns:
        # 用经营现金流/营收作为替代
        df['cfo_quality'] = df['CFOToGr']
    else:
        df['cfo_quality'] = np.nan
    
    # 杠杆率
    if 'liabilityToAsset' in df.columns:
        df['leverage'] = df['liabilityToAsset']
    elif 'totalLiability' in df.columns and 'totalAssets' in df.columns:
        df['leverage'] = df['totalLiability'] / df['totalAssets'].replace(0, np.nan)
    else:
        df['leverage'] = np.nan
    
    # 应收账款占比
    if 'accountsReceivable' in df.columns:
        if 'MBRevenue' in df.columns:
            df['receivable_ratio'] = df['accountsReceivable'] / df['MBRevenue'].replace(0, np.nan)
        elif 'totalAssets' in df.columns:
            df['receivable_ratio'] = df['accountsReceivable'] / df['totalAssets'].replace(0, np.nan)
        else:
            df['receivable_ratio'] = np.nan
    else:
        df['receivable_ratio'] = np.nan
    
    # 存货占比
    if 'inventory' in df.columns:
        if 'MBRevenue' in df.columns:
            df['inventory_ratio'] = df['inventory'] / df['MBRevenue'].replace(0, np.nan)
        elif 'totalAssets' in df.columns:
            df['inventory_ratio'] = df['inventory'] / df['totalAssets'].replace(0, np.nan)
        else:
            df['inventory_ratio'] = np.nan
    else:
        df['inventory_ratio'] = np.nan
    
    # 计算分位数（相对自身历史）
    for col in ['receivable_ratio', 'inventory_ratio', 'leverage']:
        if col in df.columns:
            df[f'{col}_percentile'] = df[col].rank(pct=True)
    
    # ===== 盈利周期指标 =====
    # 净利润增速分位数（相对历史）
    if 'YOYNI' in df.columns:
        df['yoyni_percentile'] = df['YOYNI'].rank(pct=True)
    
    # ROE分位数（相对历史）
    if 'roeAvg' in df.columns:
        df['roe_percentile'] = df['roeAvg'].rank(pct=True)
    
    # 毛利率分位数
    if 'gpMargin' in df.columns:
        df['gp_margin_percentile'] = df['gpMargin'].rank(pct=True)
    
    # 净利率分位数
    if 'npMargin' in df.columns:
        df['np_margin_percentile'] = df['npMargin'].rank(pct=True)
    
    logger.info(f"Added financial derived features: {df.shape[1]} columns")
    return df


def align_financial_to_daily(daily_df: pd.DataFrame, 
                             financial_df: pd.DataFrame) -> pd.DataFrame:
    """
    将季频财务数据对齐到日频
    使用最近一期已发布财报向前填充
    
    Args:
        daily_df: 日线数据 (date, ...)
        financial_df: 财务数据 (pubDate, statDate, ...)
    
    Returns:
        合并后的 panel 数据
    """
    if daily_df is None or daily_df.empty:
        return daily_df
    
    if financial_df is None or financial_df.empty:
        logger.warning("No financial data to align")
        return daily_df
    
    daily_df = daily_df.copy()
    financial_df = financial_df.copy()
    
    # 确保日期列为 datetime
    daily_df['date'] = pd.to_datetime(daily_df['date'])
    financial_df['pubDate'] = pd.to_datetime(financial_df['pubDate'])
    financial_df['statDate'] = pd.to_datetime(financial_df['statDate'])
    
    # 排序
    daily_df = daily_df.sort_values('date').reset_index(drop=True)
    financial_df = financial_df.sort_values('pubDate').reset_index(drop=True)
    
    # 使用 merge_asof 做时间对齐（基于 pubDate）
    # 对每个交易日，匹配最近的已发布财报
    merged = pd.merge_asof(
        daily_df,
        financial_df.drop(columns=['code'], errors='ignore'),
        left_on='date',
        right_on='pubDate',
        direction='backward'
    )
    
    logger.info(f"Aligned financial to daily: {merged.shape}")
    return merged


def merge_price_financial_to_panel(price_dict: Dict[str, pd.DataFrame],
                                   financial_dict: Dict[str, pd.DataFrame]) -> Dict[str, pd.DataFrame]:
    """
    合并价格与财务数据到统一 panel
    
    Args:
        price_dict: {code: daily_df}
        financial_dict: {code: financial_df}
    
    Returns:
        {code: merged_panel}
    """
    result = {}
    
    for code in price_dict.keys():
        daily_df = price_dict.get(code)
        financial_df = financial_dict.get(code)
        
        if daily_df is None or daily_df.empty:
            continue
        
        # 清洗价格数据
        daily_df = clean_price_df(daily_df)
        
        # 添加价格衍生指标
        daily_df = add_derived_features_price(daily_df)
        
        # 如果有财务数据，添加财务衍生指标并对齐
        if financial_df is not None and not financial_df.empty:
            financial_df = add_derived_features_financial(financial_df)
            merged = align_financial_to_daily(daily_df, financial_df)
        else:
            merged = daily_df
        
        result[code] = merged
        logger.info(f"Merged panel for {code}: shape={merged.shape}")
    
    return result


def calculate_percentile_features(panel_dict: Dict[str, pd.DataFrame],
                                  columns: List[str]) -> Dict[str, pd.DataFrame]:
    """
    计算指定列的历史分位数
    
    Args:
        panel_dict: {code: panel_df}
        columns: 要计算分位数的列名
    
    Returns:
        添加分位数列后的 panel_dict
    """
    result = {}
    
    for code, df in panel_dict.items():
        df = df.copy()
        
        for col in columns:
            if col in df.columns:
                # 使用滚动窗口计算分位数（过去252天）
                df[f'{col}_pct'] = df[col].rolling(
                    252, min_periods=20
                ).apply(
                    lambda x: pd.Series(x).rank(pct=True).iloc[-1] if len(x) > 0 else np.nan
                )
        
        result[code] = df
    
    return result


def filter_low_quality_stocks(panel_dict: Dict[str, pd.DataFrame],
                              asof_date: pd.Timestamp) -> List[str]:
    """
    粗筛：过滤低质量股票
    
    Args:
        panel_dict: {code: panel_df}
        asof_date: 截止日期
    
    Returns:
        通过筛选的股票代码列表
    """
    filters = config.STRATEGY_CONFIG['pre_filter']
    qualified = []
    
    for code, df in panel_dict.items():
        # 获取截止日期的数据
        df_asof = df[df['date'] <= asof_date]
        if df_asof.empty:
            continue
        
        latest = df_asof.iloc[-1]
        
        # 流动性检查
        liquidity_col = f'liquidity_{config.LIQUIDITY_WINDOW}d'
        if liquidity_col in latest.index:
            if pd.notna(latest[liquidity_col]) and latest[liquidity_col] < filters['min_liquidity_amount']:
                continue
        
        # PE 检查
        if 'peTTM' in latest.index:
            if pd.notna(latest['peTTM']) and latest['peTTM'] > filters['max_pe']:
                continue
        
        # PB 检查
        if 'pbMRQ' in latest.index:
            if pd.notna(latest['pbMRQ']) and latest['pbMRQ'] < filters['min_pb']:
                continue
        
        # ST 检查（isST是int类型）
        if filters['exclude_st'] and 'isST' in latest.index:
            if latest['isST'] == 1:
                continue
        
        # 数据完整度检查
        required_cols = ['close', 'return_1d', 'vol_20']
        missing = sum(pd.isna(latest[col]) if col in latest.index else 1 for col in required_cols)
        if missing / len(required_cols) > (1 - filters['min_data_coverage']):
            continue
        
        qualified.append(code)
    
    logger.info(f"Pre-filter: {len(qualified)} / {len(panel_dict)} stocks qualified")
    return qualified


if __name__ == "__main__":
    # 测试代码
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    # 创建测试数据
    test_daily = pd.DataFrame({
        'date': pd.date_range('2023-01-01', periods=100),
        'code': 'sh.603214',
        'close': np.random.randn(100).cumsum() + 100,
        'open': np.random.randn(100).cumsum() + 100,
        'high': np.random.randn(100).cumsum() + 100,
        'low': np.random.randn(100).cumsum() + 100,
        'volume': np.random.randint(1000000, 10000000, 100),
        'amount': np.random.randint(10000000, 100000000, 100),
        'turn': np.random.rand(100) * 10,
        'tradestatus': '1',
    })
    
    # 测试清洗
    cleaned = clean_price_df(test_daily)
    print(f"Cleaned shape: {cleaned.shape}")
    
    # 测试衍生指标
    derived = add_derived_features_price(cleaned)
    print(f"Derived shape: {derived.shape}")
    print(f"Columns: {derived.columns.tolist()}")
