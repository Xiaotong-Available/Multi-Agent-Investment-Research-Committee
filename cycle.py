"""
周期提取与状态识别模块
从价格序列中提取周期信息、相位、强度及市场状态
"""
import pandas as pd
import numpy as np
import logging
from typing import Tuple, Optional, Dict
from scipy import signal
import config

logger = logging.getLogger(__name__)


def extract_cycle_fft(prices: pd.Series, 
                      min_period: int = 20, 
                      max_period: int = 120) -> Dict[str, float]:
    """
    使用 FFT 提取主周期
    
    Args:
        prices: 价格序列
        min_period: 最小周期（天）
        max_period: 最大周期（天）
    
    Returns:
        {
            'cycle_period': 主周期长度,
            'cycle_phase': 相位 (0~2π),
            'cycle_strength': 周期强度 (0~1),
            'regime': 状态 (up/down/neutral)
        }
    """
    try:
        if len(prices) < min_period * 2:
            logger.warning(f"Price series too short: {len(prices)}")
            return {
                'cycle_period': np.nan,
                'cycle_phase': np.nan,
                'cycle_strength': np.nan,
                'regime': 'neutral'
            }
        
        # 取对数价格（平稳化）
        log_prices = np.log(prices.dropna())
        
        if len(log_prices) < min_period * 2:
            return {
                'cycle_period': np.nan,
                'cycle_phase': np.nan,
                'cycle_strength': np.nan,
                'regime': 'neutral'
            }
        
        # 去趋势（线性）
        x = np.arange(len(log_prices))
        coeffs = np.polyfit(x, log_prices, 1)
        trend = coeffs[0] * x + coeffs[1]
        detrended = log_prices - trend
        
        # FFT
        fft_result = np.fft.fft(detrended)
        fft_freq = np.fft.fftfreq(len(detrended))
        
        # 只看正频率
        positive_freq_idx = fft_freq > 0
        fft_power = np.abs(fft_result[positive_freq_idx])
        fft_freq_positive = fft_freq[positive_freq_idx]
        
        # 转换为周期（天）
        periods = 1.0 / fft_freq_positive
        
        # 筛选周期范围
        valid_mask = (periods >= min_period) & (periods <= max_period)
        if not valid_mask.any():
            return {
                'cycle_period': np.nan,
                'cycle_phase': np.nan,
                'cycle_strength': np.nan,
                'regime': 'neutral'
            }
        
        valid_periods = periods[valid_mask]
        valid_power = fft_power[valid_mask]
        
        # 找到最强周期
        max_power_idx = np.argmax(valid_power)
        dominant_period = valid_periods[max_power_idx]
        dominant_power = valid_power[max_power_idx]
        
        # 计算周期强度（占总能量比例）
        total_power = np.sum(fft_power)
        cycle_strength = dominant_power / total_power if total_power > 0 else 0
        
        # 计算相位（使用复数相位）
        fft_complex = fft_result[positive_freq_idx][valid_mask]
        dominant_complex = fft_complex[max_power_idx]
        phase = np.angle(dominant_complex)  # -π ~ π
        phase = (phase + 2 * np.pi) % (2 * np.pi)  # 0 ~ 2π
        
        # 判断趋势状态
        trend_slope = coeffs[0]
        if trend_slope > 0.001:
            regime = 'up'
        elif trend_slope < -0.001:
            regime = 'down'
        else:
            regime = 'neutral'
        
        return {
            'cycle_period': float(dominant_period),
            'cycle_phase': float(phase),
            'cycle_strength': float(cycle_strength),
            'regime': regime
        }
    
    except Exception as e:
        logger.error(f"FFT cycle extraction failed: {e}")
        return {
            'cycle_period': np.nan,
            'cycle_phase': np.nan,
            'cycle_strength': np.nan,
            'regime': 'neutral'
        }


def extract_cycle_hp_filter(prices: pd.Series, 
                            lambda_param: int = 1600) -> Dict[str, float]:
    """
    使用 HP 滤波提取周期（可选实现）
    
    Args:
        prices: 价格序列
        lambda_param: HP 滤波参数
    
    Returns:
        周期信息字典
    """
    try:
        from statsmodels.tsa.filters.hp_filter import hpfilter
        
        if len(prices) < 50:
            return {
                'cycle_period': np.nan,
                'cycle_phase': np.nan,
                'cycle_strength': np.nan,
                'regime': 'neutral'
            }
        
        log_prices = np.log(prices.dropna())
        cycle, trend = hpfilter(log_prices, lamb=lambda_param)
        
        # 用 FFT 分析周期分量
        return extract_cycle_fft(pd.Series(cycle))
    
    except ImportError:
        logger.warning("statsmodels not installed, HP filter unavailable")
        return extract_cycle_fft(prices)
    except Exception as e:
        logger.error(f"HP filter failed: {e}")
        return extract_cycle_fft(prices)


def extract_cycle_rolling(df: pd.DataFrame, 
                         window: int = 252,
                         method: str = "fft") -> pd.DataFrame:
    """
    滚动提取周期特征
    
    Args:
        df: 包含 close 列的 DataFrame
        window: 滚动窗口
        method: fft, hp_filter
    
    Returns:
        添加周期特征的 DataFrame
    """
    if df is None or df.empty or 'close' not in df.columns:
        return df
    
    df = df.copy()
    
    # 初始化列
    df['cycle_period'] = np.nan
    df['cycle_phase'] = np.nan
    df['cycle_strength'] = np.nan
    df['cycle_regime'] = 'neutral'
    
    # 滚动计算
    for i in range(window, len(df)):
        window_data = df.iloc[i-window:i]['close']
        
        if method == "fft":
            result = extract_cycle_fft(
                window_data,
                min_period=config.CYCLE_PARAMS['min_period'],
                max_period=config.CYCLE_PARAMS['max_period']
            )
        elif method == "hp_filter":
            result = extract_cycle_hp_filter(
                window_data,
                lambda_param=config.CYCLE_PARAMS['hp_lambda']
            )
        else:
            result = extract_cycle_fft(window_data)
        
        df.loc[df.index[i], 'cycle_period'] = result['cycle_period']
        df.loc[df.index[i], 'cycle_phase'] = result['cycle_phase']
        df.loc[df.index[i], 'cycle_strength'] = result['cycle_strength']
        df.loc[df.index[i], 'cycle_regime'] = result['regime']
    
    logger.info(f"Extracted cycle features with window={window}, method={method}")
    return df


def add_cycle_features(panel_dict: Dict[str, pd.DataFrame]) -> Dict[str, pd.DataFrame]:
    """
    为所有股票添加周期特征
    
    Args:
        panel_dict: {code: panel_df}
    
    Returns:
        添加周期特征后的 panel_dict
    """
    result = {}
    
    for code, df in panel_dict.items():
        logger.info(f"Extracting cycle features for {code}...")
        
        df_with_cycle = extract_cycle_rolling(
            df,
            window=config.CYCLE_PARAMS['window'],
            method=config.CYCLE_PARAMS['method']
        )
        
        result[code] = df_with_cycle
    
    return result


def detect_cycle_peak(cycle_phase: float, 
                     cycle_strength: float,
                     thresholds: Dict[str, any]) -> bool:
    """
    判断是否处于周期顶部
    
    Args:
        cycle_phase: 相位 (0~2π)
        cycle_strength: 强度 (0~1)
        thresholds: 阈值配置
    
    Returns:
        是否处于顶部
    """
    if pd.isna(cycle_phase) or pd.isna(cycle_strength):
        return False
    
    # 周期强度足够高
    if cycle_strength < thresholds['cycle_strength_high']:
        return False
    
    # 相位在顶部区间（π/2 ~ π，即 1.57 ~ 3.14）
    peak_range = thresholds['cycle_phase_peak']
    if peak_range[0] <= cycle_phase <= peak_range[1]:
        return True
    
    return False


def classify_regime(df: pd.DataFrame, 
                   ma_short: int = 20,
                   ma_long: int = 60) -> pd.DataFrame:
    """
    基于均线和周期信息分类市场状态
    
    Args:
        df: 包含价格和周期信息的 DataFrame
        ma_short: 短期均线
        ma_long: 长期均线
    
    Returns:
        添加状态分类的 DataFrame
    """
    if df is None or df.empty:
        return df
    
    df = df.copy()
    
    # 基于均线趋势
    if f'ma_{ma_short}' in df.columns and f'ma_{ma_long}' in df.columns:
        df['ma_trend'] = np.where(
            df[f'ma_{ma_short}'] > df[f'ma_{ma_long}'],
            'bullish',
            'bearish'
        )
    
    # 结合周期相位
    if 'cycle_phase' in df.columns and 'cycle_strength' in df.columns:
        def classify_phase(row):
            phase = row.get('cycle_phase', np.nan)
            strength = row.get('cycle_strength', np.nan)
            
            if pd.isna(phase) or pd.isna(strength):
                return 'neutral'
            
            if strength < 0.3:
                return 'neutral'
            
            # 0 ~ π/2: 上升
            # π/2 ~ π: 顶部
            # π ~ 3π/2: 下降
            # 3π/2 ~ 2π: 底部
            if 0 <= phase < np.pi / 2:
                return 'rising'
            elif np.pi / 2 <= phase < np.pi:
                return 'peak'
            elif np.pi <= phase < 3 * np.pi / 2:
                return 'falling'
            else:
                return 'trough'
        
        df['cycle_state'] = df.apply(classify_phase, axis=1)
    
    return df


if __name__ == "__main__":
    # 测试代码
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    # 生成测试数据（含周期）
    t = np.arange(300)
    trend = 0.001 * t + 100
    cycle_component = 10 * np.sin(2 * np.pi * t / 60)  # 60天周期
    noise = np.random.randn(300) * 2
    test_prices = pd.Series(trend + cycle_component + noise)
    
    # 测试 FFT 提取
    result = extract_cycle_fft(test_prices)
    print(f"\n=== FFT Cycle Extraction ===")
    print(f"Period: {result['cycle_period']:.2f} days")
    print(f"Phase: {result['cycle_phase']:.2f} rad")
    print(f"Strength: {result['cycle_strength']:.2f}")
    print(f"Regime: {result['regime']}")
    
    # 测试滚动提取
    test_df = pd.DataFrame({'close': test_prices})
    result_df = extract_cycle_rolling(test_df, window=120)
    print(f"\n=== Rolling Extraction ===")
    print(result_df[['close', 'cycle_period', 'cycle_phase', 'cycle_strength', 'cycle_regime']].tail(10))
