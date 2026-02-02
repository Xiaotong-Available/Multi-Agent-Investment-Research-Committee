"""
Baostock 数据下载与缓存模块
支持日线、财务、估值数据的下载与增量更新
"""
import baostock as bs
import pandas as pd
import numpy as np
import os
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
import config

logger = logging.getLogger(__name__)


class BaostockClient:
    """Baostock 数据客户端"""
    
    def __init__(self):
        self.logged_in = False
        
    def login(self) -> bool:
        """登录 baostock"""
        try:
            lg = bs.login()
            if lg.error_code != '0':
                logger.error(f"Baostock login failed: {lg.error_msg}")
                return False
            self.logged_in = True
            logger.info("Baostock login successful")
            return True
        except Exception as e:
            logger.error(f"Baostock login exception: {e}")
            return False
    
    def logout(self):
        """登出 baostock"""
        if self.logged_in:
            bs.logout()
            self.logged_in = False
            logger.info("Baostock logout")
    
    def __enter__(self):
        self.login()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.logout()


def get_stock_universe(date: str, universe: str = "hs300") -> List[str]:
    """
    获取股票池
    
    Args:
        date: 日期 YYYY-MM-DD
        universe: all, hs300, zz500, custom
    
    Returns:
        股票代码列表 ['sh.600000', 'sz.000001', ...]
    """
    if universe == "custom":
        return config.CUSTOM_STOCK_LIST
    
    if config.DEMO_MODE:
        logger.info(f"Demo mode enabled, using demo stock list: {config.DEMO_STOCK_LIST}")
        return config.DEMO_STOCK_LIST
    
    try:
        if universe == "hs300":
            rs = bs.query_hs300_stocks(date=date)
        elif universe == "zz500":
            rs = bs.query_zz500_stocks(date=date)
        elif universe == "all":
            # 获取所有 A 股（较慢，慎用）
            rs = bs.query_all_stock(day=date)
        else:
            raise ValueError(f"Unknown universe: {universe}")
        
        if rs.error_code != '0':
            logger.error(f"Query stock universe failed: {rs.error_msg}")
            return []
        
        stocks = []
        while (rs.error_code == '0') & rs.next():
            row = rs.get_row_data()
            code = row[1] if universe in ["hs300", "zz500"] else row[0]
            stocks.append(code)
        
        logger.info(f"Got {len(stocks)} stocks for universe={universe}, date={date}")
        return stocks
    
    except Exception as e:
        logger.error(f"Get stock universe exception: {e}")
        return []


def download_daily_k(code: str, start_date: str, end_date: str, 
                     adjustflag: str = "3") -> Optional[pd.DataFrame]:
    """
    下载日线数据
    
    Args:
        code: 股票代码 sh.600000
        start_date: 开始日期
        end_date: 结束日期
        adjustflag: 复权类型 1=后复权 2=前复权 3=不复权
    
    Returns:
        DataFrame with columns: date, open, high, low, close, volume, ...
    """
    try:
        rs = bs.query_history_k_data_plus(
            code,
            config.DAILY_FIELDS,
            start_date=start_date,
            end_date=end_date,
            frequency="d",
            adjustflag=adjustflag
        )
        
        if rs.error_code != '0':
            logger.warning(f"Download daily data failed for {code}: {rs.error_msg}")
            return None
        
        data_list = []
        while (rs.error_code == '0') & rs.next():
            data_list.append(rs.get_row_data())
        
        if not data_list:
            logger.warning(f"No daily data for {code}")
            return None
        
        df = pd.DataFrame(data_list, columns=rs.fields)
        
        # 数据类型转换
        df['date'] = pd.to_datetime(df['date'])
        numeric_cols = ['open', 'high', 'low', 'close', 'preclose', 'volume', 
                        'amount', 'turn', 'pctChg', 'peTTM', 'pbMRQ', 'psTTM', 'pcfNcfTTM']
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        logger.info(f"Downloaded {len(df)} daily records for {code}")
        return df
    
    except Exception as e:
        logger.error(f"Download daily data exception for {code}: {e}")
        return None


def download_financials(code: str, start_date: str, end_date: str) -> Optional[pd.DataFrame]:
    """
    下载财务数据（季频）
    整合多个财务指标接口，遍历所有年份和季度
    
    Args:
        code: 股票代码
        start_date: 开始日期 YYYY-MM-DD
        end_date: 结束日期 YYYY-MM-DD
    
    Returns:
        合并后的财务 DataFrame
    """
    # 计算年份和季度范围
    start_year = int(start_date[:4])
    end_year = int(end_date[:4])
    
    all_records = []
    
    # 遍历每年每季度
    for year in range(start_year, end_year + 1):
        for quarter in [1, 2, 3, 4]:
            quarter_data = {}
            
            # 依次查询各类财务数据
            financial_types = [
                ("profit", bs.query_profit_data),
                ("operation", bs.query_operation_data),
                ("growth", bs.query_growth_data),
                ("balance", bs.query_balance_data),
                ("dupont", bs.query_dupont_data),
                ("cashflow", bs.query_cash_flow_data),
            ]
            
            for fin_type, query_func in financial_types:
                try:
                    rs = query_func(code=code, year=year, quarter=quarter)
                    
                    if rs.error_code != '0':
                        continue
                    
                    data_list = []
                    while (rs.error_code == '0') & rs.next():
                        data_list.append(rs.get_row_data())
                    
                    if not data_list:
                        continue
                    
                    df = pd.DataFrame(data_list, columns=rs.fields)
                    
                    # 合并到本季度数据
                    if not quarter_data:
                        quarter_data = df.to_dict('records')[0] if len(df) > 0 else {}
                    else:
                        # 将当前类型的数据合并进去（排除重复的key列）
                        record = df.to_dict('records')[0] if len(df) > 0 else {}
                        for k, v in record.items():
                            if k not in ['code', 'pubDate', 'statDate']:
                                quarter_data[k] = v
                
                except Exception as e:
                    continue
            
            if quarter_data:
                all_records.append(quarter_data)
    
    if not all_records:
        logger.warning(f"No financial data for {code}")
        return None
    
    # 转换为 DataFrame
    merged = pd.DataFrame(all_records)
    
    # 转换日期
    if 'pubDate' in merged.columns:
        merged['pubDate'] = pd.to_datetime(merged['pubDate'], errors='coerce')
    if 'statDate' in merged.columns:
        merged['statDate'] = pd.to_datetime(merged['statDate'], errors='coerce')
        
        # 转换数值列
        for col in merged.columns:
            if col not in ['code', 'pubDate', 'statDate']:
                merged[col] = pd.to_numeric(merged[col], errors='coerce')
        
        logger.info(f"Downloaded {len(merged)} financial records for {code}")
    
    return merged


def download_valuation(code: str, start_date: str, end_date: str) -> Optional[pd.DataFrame]:
    """
    下载估值数据（日频）
    注意：baostock 日线中已包含 peTTM, pbMRQ, psTTM 等，此函数为扩展接口
    
    Args:
        code: 股票代码
        start_date: 开始日期
        end_date: 结束日期
    
    Returns:
        估值 DataFrame
    """
    # baostock 的估值数据已经在日线中，这里返回 None 或从日线提取
    logger.info(f"Valuation data is included in daily K data for {code}")
    return None


def save_cache(df: pd.DataFrame, code: str, data_type: str = "daily"):
    """
    保存数据缓存
    
    Args:
        df: 数据 DataFrame
        code: 股票代码
        data_type: daily, financial, valuation
    """
    if df is None or df.empty:
        return
    
    cache_dir = os.path.join(config.DATA_CACHE_DIR, data_type)
    os.makedirs(cache_dir, exist_ok=True)
    
    # 文件名：code.csv（替换 . 为 _）
    filename = f"{code.replace('.', '_')}.csv"
    filepath = os.path.join(cache_dir, filename)
    
    try:
        df.to_csv(filepath, index=False, encoding='utf-8-sig')
        logger.info(f"Saved {data_type} cache for {code}: {filepath}")
    except Exception as e:
        logger.error(f"Save cache failed for {code}: {e}")


def load_cache(code: str, data_type: str = "daily") -> Optional[pd.DataFrame]:
    """
    加载数据缓存
    
    Args:
        code: 股票代码
        data_type: daily, financial, valuation
    
    Returns:
        DataFrame or None
    """
    cache_dir = os.path.join(config.DATA_CACHE_DIR, data_type)
    filename = f"{code.replace('.', '_')}.csv"
    filepath = os.path.join(cache_dir, filename)
    
    if not os.path.exists(filepath):
        return None
    
    try:
        df = pd.read_csv(filepath, encoding='utf-8-sig')
        
        # 恢复日期类型
        if 'date' in df.columns:
            df['date'] = pd.to_datetime(df['date'])
        if 'pubDate' in df.columns:
            df['pubDate'] = pd.to_datetime(df['pubDate'])
        if 'statDate' in df.columns:
            df['statDate'] = pd.to_datetime(df['statDate'])
        
        logger.info(f"Loaded {data_type} cache for {code}: {len(df)} records")
        return df
    
    except Exception as e:
        logger.error(f"Load cache failed for {code}: {e}")
        return None


def download_with_cache(code: str, start_date: str, end_date: str, 
                        data_type: str = "daily", force_update: bool = False) -> Optional[pd.DataFrame]:
    """
    带缓存的数据下载（支持增量更新）
    
    Args:
        code: 股票代码
        start_date: 开始日期
        end_date: 结束日期
        data_type: daily, financial
        force_update: 强制更新
    
    Returns:
        DataFrame
    """
    # 尝试加载缓存
    cached_df = None if force_update else load_cache(code, data_type)
    
    if cached_df is not None and not cached_df.empty:
        # 检查是否需要增量更新
        if data_type == "daily":
            date_col = 'date'
        elif data_type == "financial":
            date_col = 'pubDate'
        else:
            date_col = 'date'
        
        if date_col in cached_df.columns:
            cached_max_date = cached_df[date_col].max()
            end_dt = pd.to_datetime(end_date)
            
            if cached_max_date >= end_dt:
                logger.info(f"Cache is up-to-date for {code} {data_type}")
                return cached_df
            
            # 增量下载
            increment_start = (cached_max_date + timedelta(days=1)).strftime('%Y-%m-%d')
            logger.info(f"Incremental download for {code} from {increment_start}")
            
            if data_type == "daily":
                new_df = download_daily_k(code, increment_start, end_date)
            elif data_type == "financial":
                new_df = download_financials(code, increment_start, end_date)
            else:
                new_df = None
            
            if new_df is not None and not new_df.empty:
                # 合并
                combined_df = pd.concat([cached_df, new_df], ignore_index=True)
                combined_df = combined_df.drop_duplicates(subset=[date_col], keep='last')
                combined_df = combined_df.sort_values(date_col).reset_index(drop=True)
                save_cache(combined_df, code, data_type)
                return combined_df
            else:
                return cached_df
    
    # 全量下载
    if data_type == "daily":
        df = download_daily_k(code, start_date, end_date)
    elif data_type == "financial":
        df = download_financials(code, start_date, end_date)
    else:
        df = None
    
    if df is not None and not df.empty:
        save_cache(df, code, data_type)
    
    return df


def batch_download(stock_list: List[str], start_date: str, end_date: str, 
                   data_types: List[str] = ["daily", "financial"]) -> Dict[str, Dict[str, pd.DataFrame]]:
    """
    批量下载数据
    
    Args:
        stock_list: 股票代码列表
        start_date: 开始日期
        end_date: 结束日期
        data_types: 数据类型列表
    
    Returns:
        {code: {data_type: DataFrame}}
    """
    result = {}
    
    with BaostockClient():
        for code in stock_list:
            logger.info(f"Downloading data for {code}...")
            code_data = {}
            
            for data_type in data_types:
                df = download_with_cache(code, start_date, end_date, data_type)
                if df is not None:
                    code_data[data_type] = df
            
            if code_data:
                result[code] = code_data
    
    logger.info(f"Batch download completed: {len(result)} / {len(stock_list)} stocks")
    return result


if __name__ == "__main__":
    # 测试代码
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    # 测试天箭科技
    test_code = "sh.603214"
    test_start = "2023-01-01"
    test_end = "2024-12-31"
    
    with BaostockClient():
        # 下载日线
        daily_df = download_with_cache(test_code, test_start, test_end, "daily")
        if daily_df is not None:
            print(f"\n=== Daily Data ===")
            print(daily_df.head())
            print(f"Shape: {daily_df.shape}")
        
        # 下载财务
        financial_df = download_with_cache(test_code, test_start, test_end, "financial")
        if financial_df is not None:
            print(f"\n=== Financial Data ===")
            print(financial_df.head())
            print(f"Shape: {financial_df.shape}")
