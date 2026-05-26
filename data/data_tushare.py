"""
Tushare Pro 数据下载与缓存模块
提供:
  P0 - 行业对比数据: 行业PE/PB均值、行业ROE/毛利率中位数、股票在行业中的分位
  P1 - 宏观经济指标: GDP增速、PMI、Shibor利率、M2增速、CPI

所有数据自动缓存到本地 data_cache/industry/ 和 data_cache/macro/
"""
import os
import json
import time
import logging
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List, Tuple

import config

logger = logging.getLogger(__name__)

# ======================================================================
# 配置
# ======================================================================
TUSHARE_TOKEN = "90d89dbea832d5a6754e7d50fdec5af0d27a627f6c9b358324655821"

INDUSTRY_CACHE_DIR = os.path.join(config.DATA_CACHE_DIR, "industry")
MACRO_CACHE_DIR    = os.path.join(config.DATA_CACHE_DIR, "macro")
os.makedirs(INDUSTRY_CACHE_DIR, exist_ok=True)
os.makedirs(MACRO_CACHE_DIR,    exist_ok=True)

# 申万一级行业指数代码
SW_L1_INDEX = {
    "农林牧渔":  "801010.SI", "采掘":    "801020.SI", "化工":    "801030.SI",
    "钢铁":      "801040.SI", "有色金属":"801050.SI", "电子":    "801080.SI",
    "家用电器":  "801110.SI", "食品饮料":"801120.SI", "纺织服装":"801130.SI",
    "轻工制造":  "801140.SI", "医药生物":"801150.SI", "公用事业":"801160.SI",
    "交通运输":  "801170.SI", "房地产":  "801180.SI", "商业贸易":"801200.SI",
    "休闲服务":  "801210.SI", "综合":    "801230.SI", "建筑材料":"801710.SI",
    "建筑装饰":  "801720.SI", "电气设备":"801730.SI", "国防军工":"801740.SI",
    "计算机":    "801750.SI", "传媒":    "801760.SI", "通信":    "801770.SI",
    "银行":      "801780.SI", "非银金融":"801790.SI", "汽车":    "801880.SI",
    "机械设备":  "801890.SI",
}

# Tushare行业名称 → 申万一级映射（处理Tushare industry字段的多种写法）
INDUSTRY_NAME_ALIAS = {
    "白酒":    "食品饮料", "啤酒":   "食品饮料", "饮料":   "食品饮料",
    "锂电池":  "电气设备", "新能源": "电气设备", "光伏":   "电气设备",
    "半导体":  "电子",     "芯片":   "电子",      "消费电子":"电子",
    "保险":    "非银金融", "证券":   "非银金融",  "期货":   "非银金融",
    "CRO":     "医药生物", "创新药": "医药生物",  "医疗器械":"医药生物",
    "煤炭":    "采掘",     "石油":   "采掘",
    "稀土":    "有色金属",
    "航空":    "交通运输",
    "互联网":  "计算机",   "软件":   "计算机",
}

_pro = None

def get_pro():
    """懒初始化 Tushare Pro API"""
    global _pro
    if _pro is None:
        try:
            import tushare as ts
            ts.set_token(TUSHARE_TOKEN)
            _pro = ts.pro_api()
            logger.info("Tushare Pro API initialized")
        except ImportError:
            logger.error("tushare not installed. Run: pip install tushare")
            raise
        except Exception as e:
            logger.error(f"Tushare init failed: {e}")
            raise
    return _pro


# ======================================================================
# 工具函数
# ======================================================================

def baostock_to_tushare(code: str) -> str:
    """sh.600519 → 600519.SH"""
    parts = code.split(".")
    if len(parts) == 2:
        return f"{parts[1]}.{parts[0].upper()}"
    return code


def tushare_to_baostock(ts_code: str) -> str:
    """600519.SH → sh.600519"""
    parts = ts_code.split(".")
    if len(parts) == 2:
        return f"{parts[1].lower()}.{parts[0]}"
    return ts_code


def to_tushare_date(dt) -> str:
    """转换为 Tushare 日期格式 YYYYMMDD"""
    if isinstance(dt, str):
        return dt.replace("-", "")
    if hasattr(dt, "strftime"):
        return dt.strftime("%Y%m%d")
    return str(dt)


def _safe_api_call(fn, *args, retries=3, sleep=1.5, **kwargs):
    """带重试的 Tushare API 调用（处理限流）"""
    for i in range(retries):
        try:
            result = fn(*args, **kwargs)
            if result is not None and not (hasattr(result, "empty") and result.empty):
                return result
            time.sleep(sleep)
        except Exception as e:
            if i < retries - 1:
                logger.warning(f"  API call retry {i+1}/{retries}: {e}")
                time.sleep(sleep * (i + 1))
            else:
                logger.error(f"  API call failed after {retries} retries: {e}")
                return None
    return None


def _cache_path(subdir: str, filename: str) -> str:
    return os.path.join(subdir, filename)


def _save_df(df: pd.DataFrame, path: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    df.to_parquet(path, index=False)


def _load_df(path: str) -> Optional[pd.DataFrame]:
    if os.path.exists(path):
        try:
            return pd.read_parquet(path)
        except Exception as e:
            logger.warning(f"Failed to load cache {path}: {e}")
    return None


def _is_fresh(path: str, max_age_hours: float = 24) -> bool:
    if not os.path.exists(path):
        return False
    mtime = os.path.getmtime(path)
    age_hours = (time.time() - mtime) / 3600
    return age_hours < max_age_hours


# ======================================================================
# P0: 行业对比数据
# ======================================================================

def get_stock_industry_sw(ts_code: str) -> Optional[str]:
    """
    获取股票所属申万一级行业名称

    Returns:
        申万一级行业名称 (如 "食品饮料"), 或 None
    """
    cache_file = _cache_path(INDUSTRY_CACHE_DIR, "stock_industry_map.json")
    industry_map: Dict[str, str] = {}

    if os.path.exists(cache_file):
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                industry_map = json.load(f)
        except Exception:
            pass

    if ts_code in industry_map:
        return industry_map[ts_code]

    pro = get_pro()
    try:
        # 先尝试从stock_basic获取行业
        df = _safe_api_call(
            pro.stock_basic, ts_code=ts_code,
            fields="ts_code,name,industry,sector"
        )
        if df is not None and not df.empty:
            industry_raw = str(df["industry"].iloc[0])
            # 映射到申万一级
            sw_industry = INDUSTRY_NAME_ALIAS.get(industry_raw, industry_raw)
            if sw_industry not in SW_L1_INDEX:
                # 模糊匹配
                for key in SW_L1_INDEX:
                    if key in industry_raw or industry_raw in key:
                        sw_industry = key
                        break
            industry_map[ts_code] = sw_industry
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(industry_map, f, ensure_ascii=False, indent=2)
            logger.info(f"  {ts_code} industry: {industry_raw} → {sw_industry}")
            return sw_industry
    except Exception as e:
        logger.error(f"  Failed to get industry for {ts_code}: {e}")
    return None


def download_industry_valuation(industry_name: str,
                                 start_date: str = "20150101",
                                 end_date: str = None) -> Optional[pd.DataFrame]:
    """
    下载申万一级行业指数的每日估值数据 (PE/PB)
    数据存于 data_cache/industry/{industry_name}_valuation.parquet

    Returns:
        DataFrame with columns: trade_date, pe_ttm, pb
    """
    if end_date is None:
        end_date = datetime.now().strftime("%Y%m%d")

    sw_code = SW_L1_INDEX.get(industry_name)
    if not sw_code:
        logger.warning(f"No SW index for industry: {industry_name}")
        return None

    cache_file = _cache_path(INDUSTRY_CACHE_DIR, f"{industry_name}_valuation.parquet")

    # 检查缓存（行业估值每日更新，24小时内认为新鲜）
    cached = _load_df(cache_file)
    if cached is not None and _is_fresh(cache_file, max_age_hours=24):
        return cached

    pro = get_pro()
    logger.info(f"  Downloading industry valuation: {industry_name} ({sw_code})")
    try:
        df = _safe_api_call(
            pro.index_dailybasic,
            ts_code=sw_code,
            start_date=start_date,
            end_date=end_date,
            fields="ts_code,trade_date,pe,pe_ttm,pb,float_mv,total_mv"
        )
        if df is not None and not df.empty:
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            df = df.sort_values("trade_date").reset_index(drop=True)
            _save_df(df, cache_file)
            logger.info(f"  Saved {len(df)} rows to {cache_file}")
            return df
    except Exception as e:
        logger.error(f"  Failed to download industry valuation for {industry_name}: {e}")

    return cached  # 返回旧缓存（如果有）


def download_industry_financials(industry_name: str,
                                  periods: List[str] = None) -> Optional[pd.DataFrame]:
    """
    下载行业内主要成分股的财务指标（ROE/净利率/增速）并计算行业中位数
    数据存于 data_cache/industry/{industry_name}_financials.parquet

    Returns:
        DataFrame with columns: period, roe_median, np_margin_median, yoy_ni_median, n_stocks
    """
    cache_file = _cache_path(INDUSTRY_CACHE_DIR, f"{industry_name}_financials.parquet")

    # 财务数据按季度更新，7天内认为新鲜
    cached = _load_df(cache_file)
    if cached is not None and _is_fresh(cache_file, max_age_hours=7 * 24):
        return cached

    sw_code = SW_L1_INDEX.get(industry_name)
    if not sw_code:
        return cached

    pro = get_pro()
    logger.info(f"  Downloading industry financials: {industry_name}")

    # 生成季度日期列表（最近20个季度）
    if periods is None:
        periods = []
        now = datetime.now()
        year, q = now.year, (now.month - 1) // 3
        for _ in range(20):
            if q == 0:
                year -= 1
                q = 3
            periods.append(f"{year}{'0331' if q==1 else '0630' if q==2 else '0930' if q==3 else '1231'}")
            q -= 1

    try:
        # 获取行业成分股
        members_df = _safe_api_call(
            pro.index_weight,
            index_code=sw_code,
            trade_date=datetime.now().strftime("%Y%m%d"),
            fields="index_code,con_code,trade_date,weight"
        )
        if members_df is None or members_df.empty:
            logger.warning(f"  No members found for {sw_code}, using stock_basic filter")
            return cached

        member_codes = members_df["con_code"].tolist()[:30]  # 最多30只成分股

        rows = []
        for period in periods[:8]:  # 最近8个季度
            try:
                df = _safe_api_call(
                    pro.fina_indicator,
                    period=period,
                    fields="ts_code,period,roe,netprofit_margin,grossprofit_margin,yoy_sales,yoy_net_profit"
                )
                if df is None or df.empty:
                    continue
                # 筛选行业成分股
                df_filtered = df[df["ts_code"].isin(member_codes)]
                if df_filtered.empty:
                    continue

                rows.append({
                    "period": period,
                    "roe_median":        df_filtered["roe"].median(),
                    "np_margin_median":  df_filtered["netprofit_margin"].median(),
                    "gp_margin_median":  df_filtered["grossprofit_margin"].median(),
                    "yoy_ni_median":     df_filtered["yoy_net_profit"].median(),
                    "n_stocks":          len(df_filtered),
                })
                time.sleep(0.3)
            except Exception as e:
                logger.warning(f"  Failed for period {period}: {e}")

        if rows:
            result = pd.DataFrame(rows)
            result = result.sort_values("period").reset_index(drop=True)
            _save_df(result, cache_file)
            logger.info(f"  Saved industry financials: {len(result)} periods")
            return result

    except Exception as e:
        logger.error(f"  Failed to download industry financials: {e}")

    return cached


def get_industry_context(baostock_code: str, asof_date) -> Dict[str, Any]:
    """
    获取股票的行业对比上下文（P0核心函数）

    Args:
        baostock_code: 如 "sh.600519"
        asof_date: 分析日期 (str 或 pd.Timestamp)

    Returns:
        {
          'industry_name': str,
          'sw_index_code': str,
          'valuation': {
              'industry_pe_ttm': float,
              'industry_pb': float,
              'stock_pe_percentile_vs_industry': str, (e.g. "低于行业中位数")
          },
          'financials': {
              'industry_roe_median': float,
              'industry_np_margin_median': float,
              'industry_yoy_ni_median': float,
          },
          'context_text': str,  # 格式化文本供LLM使用
        }
    """
    ts_code = baostock_to_tushare(baostock_code)
    trade_date_str = to_tushare_date(asof_date)

    result: Dict[str, Any] = {
        'industry_name': None,
        'sw_index_code': None,
        'valuation': {},
        'financials': {},
        'context_text': '暂无行业对比数据',
    }

    try:
        # Step 1: 获取行业分类
        industry_name = get_stock_industry_sw(ts_code)
        if not industry_name:
            return result

        result['industry_name'] = industry_name
        result['sw_index_code'] = SW_L1_INDEX.get(industry_name, '')

        # Step 2: 获取行业估值数据
        val_df = download_industry_valuation(
            industry_name,
            start_date="20150101",
            end_date=trade_date_str,
        )

        industry_pe_ttm = None
        industry_pb = None
        if val_df is not None and not val_df.empty:
            asof_ts = pd.to_datetime(str(asof_date)[:10])
            # 找最近交易日的数据
            df_before = val_df[val_df["trade_date"] <= asof_ts]
            if not df_before.empty:
                latest = df_before.iloc[-1]
                industry_pe_ttm = float(latest.get("pe_ttm", np.nan))
                industry_pb = float(latest.get("pb", np.nan))
                result['valuation']['industry_pe_ttm'] = industry_pe_ttm
                result['valuation']['industry_pb'] = industry_pb

                # 计算行业PE历史中位数（近5年）
                df_5y = df_before[df_before["trade_date"] >= asof_ts - pd.Timedelta(days=1825)]
                if not df_5y.empty:
                    result['valuation']['industry_pe_5y_median'] = float(df_5y["pe_ttm"].median())
                    result['valuation']['industry_pb_5y_median'] = float(df_5y["pb"].median())

        # Step 3: 获取行业财务数据
        fin_df = download_industry_financials(industry_name)
        if fin_df is not None and not fin_df.empty:
            latest_fin = fin_df.iloc[-1]
            result['financials']['industry_roe_median']       = float(latest_fin.get('roe_median', np.nan))
            result['financials']['industry_np_margin_median'] = float(latest_fin.get('np_margin_median', np.nan))
            result['financials']['industry_gp_margin_median'] = float(latest_fin.get('gp_margin_median', np.nan))
            result['financials']['industry_yoy_ni_median']    = float(latest_fin.get('yoy_ni_median', np.nan))
            result['financials']['n_stocks_in_sample']        = int(latest_fin.get('n_stocks', 0))

        # Step 4: 格式化文本
        result['context_text'] = _format_industry_context_text(result, industry_name, asof_date)

    except Exception as e:
        logger.error(f"get_industry_context failed for {baostock_code}: {e}")

    return result


def _format_industry_context_text(ctx: Dict, industry_name: str, asof_date) -> str:
    """将行业上下文格式化为LLM可读文本"""
    lines = [f"**所属行业**: {industry_name}"]

    val = ctx.get('valuation', {})
    if val.get('industry_pe_ttm') and not np.isnan(val['industry_pe_ttm']):
        pe_5y = val.get('industry_pe_5y_median', float('nan'))
        pb_5y = val.get('industry_pb_5y_median', float('nan'))
        lines.append(f"**行业估值（当前）**: PE(TTM)={val['industry_pe_ttm']:.1f}x, PB={val.get('industry_pb', float('nan')):.2f}x")
        if not np.isnan(pe_5y):
            lines.append(f"**行业PE 5年中位数**: {pe_5y:.1f}x  {'↑当前高于历史' if val['industry_pe_ttm']>pe_5y else '↓当前低于历史'}")
        if not np.isnan(pb_5y):
            lines.append(f"**行业PB 5年中位数**: {pb_5y:.2f}x")

    fin = ctx.get('financials', {})
    if fin.get('industry_roe_median') and not np.isnan(fin.get('industry_roe_median', float('nan'))):
        lines.append(f"**行业ROE中位数**: {fin['industry_roe_median']:.2f}%")
    if fin.get('industry_np_margin_median') and not np.isnan(fin.get('industry_np_margin_median', float('nan'))):
        lines.append(f"**行业净利率中位数**: {fin['industry_np_margin_median']:.2f}%")
    if fin.get('industry_yoy_ni_median') is not None and not np.isnan(fin.get('industry_yoy_ni_median', float('nan'))):
        lines.append(f"**行业净利润增速中位数**: {fin['industry_yoy_ni_median']:.2f}%")

    lines.append("\n【使用提示】请将个股PE/ROE/增速与上述行业数据对比，判断个股是否优于行业平均。")
    return "\n".join(lines)


# ======================================================================
# P1: 宏观经济指标
# ======================================================================

def download_macro_gdp(start_date: str = "2010Q1") -> Optional[pd.DataFrame]:
    """下载季度GDP数据"""
    cache_file = _cache_path(MACRO_CACHE_DIR, "cn_gdp.parquet")
    if _is_fresh(cache_file, max_age_hours=7 * 24):
        return _load_df(cache_file)

    pro = get_pro()
    logger.info("  Downloading CN GDP data...")
    try:
        df = _safe_api_call(pro.cn_gdp, start_q=start_date, fields="quarter,gdp,gdp_yoy")
        if df is not None and not df.empty:
            df = df.sort_values("quarter").reset_index(drop=True)
            _save_df(df, cache_file)
            return df
    except Exception as e:
        logger.error(f"  GDP download failed: {e}")
    return _load_df(cache_file)


def download_macro_pmi(start_date: str = "20100101") -> Optional[pd.DataFrame]:
    """下载月度PMI数据（制造业）"""
    cache_file = _cache_path(MACRO_CACHE_DIR, "cn_pmi.parquet")
    if _is_fresh(cache_file, max_age_hours=7 * 24):
        return _load_df(cache_file)

    pro = get_pro()
    logger.info("  Downloading CN PMI data...")
    try:
        end_date = datetime.now().strftime("%Y%m%d")
        df = _safe_api_call(
            pro.cn_pmi,
            start_m=start_date[:6],
            end_m=end_date[:6],
            fields="month,pmi010000,pmi010001"   # 制造业PMI, 服务业PMI
        )
        if df is None or df.empty:
            # 兼容不同字段名
            df = _safe_api_call(pro.cn_pmi, start_m=start_date[:6], end_m=end_date[:6])
        if df is not None and not df.empty:
            df = df.sort_values(df.columns[0]).reset_index(drop=True)
            _save_df(df, cache_file)
            return df
    except Exception as e:
        logger.error(f"  PMI download failed: {e}")
    return _load_df(cache_file)


def download_macro_shibor(start_date: str = "20100101") -> Optional[pd.DataFrame]:
    """下载 Shibor 利率（1年期作为无风险利率参考）"""
    cache_file = _cache_path(MACRO_CACHE_DIR, "shibor.parquet")
    if _is_fresh(cache_file, max_age_hours=24):
        return _load_df(cache_file)

    pro = get_pro()
    logger.info("  Downloading Shibor data...")
    try:
        end_date = datetime.now().strftime("%Y%m%d")
        df = _safe_api_call(
            pro.shibor,
            start_date=start_date,
            end_date=end_date,
            fields="date,on,1w,1m,3m,6m,1y"
        )
        if df is not None and not df.empty:
            df = df.rename(columns={"date": "trade_date"})
            df["trade_date"] = pd.to_datetime(df["trade_date"])
            df = df.sort_values("trade_date").reset_index(drop=True)
            _save_df(df, cache_file)
            return df
    except Exception as e:
        logger.error(f"  Shibor download failed: {e}")
    return _load_df(cache_file)


def download_macro_m2(start_date: str = "201001") -> Optional[pd.DataFrame]:
    """下载 M2 货币供给增速"""
    cache_file = _cache_path(MACRO_CACHE_DIR, "cn_m2.parquet")
    if _is_fresh(cache_file, max_age_hours=7 * 24):
        return _load_df(cache_file)

    pro = get_pro()
    logger.info("  Downloading M2 data...")
    try:
        end_m = datetime.now().strftime("%Y%m")
        df = _safe_api_call(
            pro.cn_m,
            start_m=start_date,
            end_m=end_m,
            fields="month,m2,m2_yoy,m1,m1_yoy"
        )
        if df is not None and not df.empty:
            df = df.sort_values("month").reset_index(drop=True)
            _save_df(df, cache_file)
            return df
    except Exception as e:
        logger.error(f"  M2 download failed: {e}")
    return _load_df(cache_file)


def download_macro_cpi(start_date: str = "201001") -> Optional[pd.DataFrame]:
    """下载 CPI 通胀数据"""
    cache_file = _cache_path(MACRO_CACHE_DIR, "cn_cpi.parquet")
    if _is_fresh(cache_file, max_age_hours=7 * 24):
        return _load_df(cache_file)

    pro = get_pro()
    logger.info("  Downloading CPI data...")
    try:
        end_m = datetime.now().strftime("%Y%m")
        df = _safe_api_call(
            pro.cn_cpi,
            start_m=start_date,
            end_m=end_m,
            fields="month,nt_yoy,nt_mom"
        )
        if df is not None and not df.empty:
            df = df.sort_values("month").reset_index(drop=True)
            _save_df(df, cache_file)
            return df
    except Exception as e:
        logger.error(f"  CPI download failed: {e}")
    return _load_df(cache_file)


def get_macro_context(asof_date) -> Dict[str, Any]:
    """
    获取宏观经济上下文快照（P1核心函数）

    Args:
        asof_date: 分析日期

    Returns:
        {
          'gdp_yoy': float,          # 最近一季度GDP同比增速
          'gdp_trend': str,          # '加速' / '减速' / '稳定'
          'pmi_mfg': float,          # 最近制造业PMI
          'pmi_signal': str,         # '扩张' / '收缩'
          'shibor_1y': float,        # 1年期Shibor
          'rate_trend': str,         # '上升' / '下降' / '平稳'
          'm2_yoy': float,           # M2同比增速
          'monetary_stance': str,    # '宽松' / '中性' / '偏紧'
          'cpi_yoy': float,
          'context_text': str,
        }
    """
    asof_ts = pd.to_datetime(str(asof_date)[:10])
    result: Dict[str, Any] = {'context_text': '暂无宏观数据'}

    try:
        # --- GDP ---
        gdp_df = download_macro_gdp()
        if gdp_df is not None and not gdp_df.empty:
            latest_gdp = gdp_df.iloc[-1]
            result['gdp_yoy'] = float(latest_gdp.get('gdp_yoy', np.nan))
            if len(gdp_df) >= 2:
                prev_gdp_yoy = float(gdp_df.iloc[-2].get('gdp_yoy', np.nan))
                diff = result['gdp_yoy'] - prev_gdp_yoy
                result['gdp_trend'] = '加速' if diff > 0.2 else ('减速' if diff < -0.2 else '稳定')
            result['gdp_quarter'] = str(latest_gdp.get('quarter', ''))

        # --- PMI ---
        pmi_df = download_macro_pmi()
        if pmi_df is not None and not pmi_df.empty:
            latest_pmi = pmi_df.iloc[-1]
            # 尝试多个字段名
            pmi_val = None
            for col in ['pmi010000', 'mfg_pmi', 'pmi', pmi_df.columns[1]]:
                if col in pmi_df.columns:
                    pmi_val = float(latest_pmi.get(col, np.nan))
                    if not np.isnan(pmi_val):
                        break
            if pmi_val is not None:
                result['pmi_mfg'] = pmi_val
                result['pmi_signal'] = '扩张' if pmi_val > 50 else '收缩'

        # --- Shibor ---
        shibor_df = download_macro_shibor()
        if shibor_df is not None and not shibor_df.empty:
            df_before = shibor_df[shibor_df["trade_date"] <= asof_ts]
            if not df_before.empty:
                latest = df_before.iloc[-1]
                result['shibor_1y'] = float(latest.get('1y', np.nan))
                # 计算利率趋势（与3个月前比较）
                df_3m = df_before[df_before["trade_date"] >= asof_ts - pd.Timedelta(days=90)]
                if len(df_3m) >= 2:
                    rate_change = float(df_3m.iloc[-1].get('1y', 0)) - float(df_3m.iloc[0].get('1y', 0))
                    result['rate_trend'] = '上升' if rate_change > 0.1 else ('下降' if rate_change < -0.1 else '平稳')

        # --- M2 ---
        m2_df = download_macro_m2()
        if m2_df is not None and not m2_df.empty:
            latest_m2 = m2_df.iloc[-1]
            result['m2_yoy'] = float(latest_m2.get('m2_yoy', np.nan))
            m2_yoy = result.get('m2_yoy', np.nan)
            if not np.isnan(m2_yoy):
                result['monetary_stance'] = '宽松' if m2_yoy > 10 else ('偏紧' if m2_yoy < 7 else '中性')

        # --- CPI ---
        cpi_df = download_macro_cpi()
        if cpi_df is not None and not cpi_df.empty:
            latest_cpi = cpi_df.iloc[-1]
            result['cpi_yoy'] = float(latest_cpi.get('nt_yoy', np.nan))

        # 格式化文本
        result['context_text'] = _format_macro_context_text(result)

    except Exception as e:
        logger.error(f"get_macro_context failed: {e}")

    return result


def _format_macro_context_text(ctx: Dict) -> str:
    """将宏观上下文格式化为LLM可读文本"""
    lines = []

    gdp_yoy = ctx.get('gdp_yoy', float('nan'))
    if not np.isnan(gdp_yoy):
        trend = ctx.get('gdp_trend', '')
        quarter = ctx.get('gdp_quarter', '')
        lines.append(f"**GDP增速**: {gdp_yoy:.1f}% ({quarter}) — 趋势{trend}")

    pmi = ctx.get('pmi_mfg', float('nan'))
    if not np.isnan(pmi):
        signal = ctx.get('pmi_signal', '')
        lines.append(f"**制造业PMI**: {pmi:.1f} — 经济{signal}（>50扩张，<50收缩）")

    shibor = ctx.get('shibor_1y', float('nan'))
    if not np.isnan(shibor):
        rate_trend = ctx.get('rate_trend', '')
        lines.append(f"**Shibor 1年期**: {shibor:.2f}% — 利率{rate_trend}")

    m2_yoy = ctx.get('m2_yoy', float('nan'))
    if not np.isnan(m2_yoy):
        stance = ctx.get('monetary_stance', '')
        lines.append(f"**M2增速**: {m2_yoy:.1f}% — 货币政策{stance}")

    cpi = ctx.get('cpi_yoy', float('nan'))
    if not np.isnan(cpi):
        lines.append(f"**CPI同比**: {cpi:.1f}%")

    lines.append("\n【使用提示】请结合以上宏观背景判断当前经济周期位置，评估市场估值扩张或收缩的大环境。")
    return "\n".join(lines) if lines else "暂无宏观数据"


# ======================================================================
# 批量下载入口（初始化/更新缓存）
# ======================================================================

def download_all_macro(start_date: str = "20100101"):
    """批量下载并缓存所有宏观数据"""
    logger.info("=== 下载宏观数据 ===")
    download_macro_gdp()
    time.sleep(0.5)
    download_macro_pmi(start_date)
    time.sleep(0.5)
    download_macro_shibor(start_date)
    time.sleep(0.5)
    download_macro_m2(start_date[:6])
    time.sleep(0.5)
    download_macro_cpi(start_date[:6])
    logger.info("=== 宏观数据下载完成 ===")


def download_all_industry(industry_list: List[str] = None):
    """批量下载并缓存指定行业（默认下载全部申万一级行业）的估值数据"""
    if industry_list is None:
        industry_list = list(SW_L1_INDEX.keys())

    logger.info(f"=== 下载行业估值数据（{len(industry_list)} 个行业）===")
    for i, industry in enumerate(industry_list):
        logger.info(f"  [{i+1}/{len(industry_list)}] {industry}")
        download_industry_valuation(industry)
        time.sleep(0.4)
    logger.info("=== 行业估值数据下载完成 ===")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    logger.info("=== Tushare 数据下载测试 ===")

    # 1. 下载宏观数据
    download_all_macro()

    # 2. 下载测试股票的行业数据
    test_stocks = ["sh.600519", "sz.300750"]
    for bs_code in test_stocks:
        ts_code = baostock_to_tushare(bs_code)
        industry = get_stock_industry_sw(ts_code)
        if industry:
            download_industry_valuation(industry)

    # 3. 获取并打印上下文
    asof = "2024-07-31"
    print("\n=== 行业上下文（贵州茅台）===")
    ctx = get_industry_context("sh.600519", asof)
    print(ctx['context_text'])

    print("\n=== 宏观上下文 ===")
    macro = get_macro_context(asof)
    print(macro['context_text'])
