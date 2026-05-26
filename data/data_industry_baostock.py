"""
行业对比与市场宏观代理数据模块（Baostock版）

P0 - 行业对比:
  - 通过 bs.query_stock_industry() 获取个股行业分类
  - 批量获取同行业股票的 PE/PB/ROE/净利率/增速
  - 计算行业中位数，供专家进行横向比较

P1 - 市场宏观代理（baostock无真实宏观数据，用市场指数代替）:
  - 沪深300 (sh.000300) PE/PB 代表大盘估值水位
  - 中证500 (sh.000905) PE/PB 代表中小盘估值
  - 可在 get_macro_proxy_context() 中扩展接入 Tushare/Wind 真实宏观数据

所有数据自动缓存到 data_cache/industry/
"""
import os
import json
import time
import logging
import baostock as bs
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List, Tuple

import config

logger = logging.getLogger(__name__)

INDUSTRY_CACHE_DIR = os.path.join(config.DATA_CACHE_DIR, "industry")
os.makedirs(INDUSTRY_CACHE_DIR, exist_ok=True)

# ======================================================================
# 精选同行对照组（按股票代码，覆盖申万宽泛分类的不足）
# 每条记录: label=展示名称, peers=可比公司代码列表（不含自身）
# ======================================================================
CURATED_PEERS: Dict[str, Dict] = {
    # ── 金融科技/证券IT ──────────────────────────────────────────────
    'sh.600570': {   # 恒生电子
        'label': '金融科技（证券IT）',
        'peers': ['sz.300033', 'sz.002579', 'sh.603383', 'sz.300377', 'sz.300059', 'sh.601519'],
        # 同花顺 / 金证股份 / 顶点软件 / 赢时胜 / 东方财富 / 大智慧
    },
    # ── 人工智能/语音认知 ────────────────────────────────────────────
    'sz.002230': {   # 科大讯飞
        'label': '人工智能（语音/认知计算）',
        'peers': ['sh.688256', 'sh.688327', 'sz.300496', 'sz.300229',
                  'sz.002362', 'sh.600718', 'sh.603019', 'sz.300479', 'sh.688787'],
        # 寒武纪 / 云从科技 / 中科创达 / 拓尔思 /
        # 汉王科技 / 东软集团 / 中科曙光 / 神思电子 / 海天瑞声
    },
    # ── 特种薄膜/新材料 ──────────────────────────────────────────────
    'sz.000973': {   # 佛塑科技
        'label': '特种薄膜与新材料',
        'peers': ['sh.601002', 'sh.002812', 'sz.300568', 'sh.603659', 'sh.601208', 'sz.002080'],
        # 双星新材(BOPET) / 恩捷股份(隔膜+薄膜) / 星源材质(隔膜) /
        # 璞泰来(负极+隔膜) / 东材科技(特种材料) / 中材科技(复合材料)
    },
    # ── 安防/AI视觉 ──────────────────────────────────────────────────
    'sz.002415': {   # 海康威视
        'label': '安防/AI视觉',
        'peers': ['sz.002236', 'sz.300479', 'sh.603019', 'sh.688561', 'sz.300433'],
        # 大华股份 / 神思电子 / 中科曙光 / 奥普特 / 蓝思科技
    },
    # ── 动力电池/储能 ────────────────────────────────────────────────
    'sz.300750': {   # 宁德时代
        'label': '动力电池与储能',
        'peers': ['sh.601238', 'sz.002460', 'sh.603612', 'sz.300014', 'sh.688819'],
        # 广汽集团(整车参照) / 欣旺达 / 正泰电器 / 亿纬锂能 / 江苏国泰
    },
    # ── 网络安全/AI ──────────────────────────────────────────────────
    'sh.601360': {   # 三六零
        'label': '网络安全',
        'peers': ['sz.002268', 'sh.688065', 'sz.300454', 'sh.603619', 'sz.002439'],
        # 卫士通 / 科恒股份 / 深信服 / 中亦科技 / 启明星辰
    },
}

# 用于市场宏观代理的指数
MARKET_INDICES = {
    "hs300": "sh.000300",   # 沪深300
    "zz500": "sh.000905",   # 中证500
    "sz50":  "sh.000016",   # 上证50
}

# ======================================================================
# Baostock 登录助手
# ======================================================================

_logged_in = False

def _ensure_login():
    global _logged_in
    if not _logged_in:
        lg = bs.login()
        if lg.error_code == '0':
            _logged_in = True
        else:
            raise RuntimeError(f"Baostock login failed: {lg.error_msg}")

def _logout():
    global _logged_in
    if _logged_in:
        bs.logout()
        _logged_in = False

# ======================================================================
# 缓存工具
# ======================================================================

def _cache_path(filename: str) -> str:
    return os.path.join(INDUSTRY_CACHE_DIR, filename)

def _save_df(df: pd.DataFrame, path: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    df.to_csv(path, index=False, encoding='utf-8-sig')

def _load_df(path: str) -> Optional[pd.DataFrame]:
    if os.path.exists(path):
        try:
            return pd.read_csv(path)
        except Exception as e:
            logger.warning(f"Failed to load cache {path}: {e}")
    return None

def _is_fresh(path: str, max_age_hours: float = 24) -> bool:
    if not os.path.exists(path):
        return False
    age_hours = (time.time() - os.path.getmtime(path)) / 3600
    return age_hours < max_age_hours

def _load_json(path: str) -> Optional[dict]:
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return None

def _save_json(data: dict, path: str):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# ======================================================================
# P0 Step 1: 获取个股行业分类
# ======================================================================

def get_stock_industry(code: str) -> Optional[str]:
    """
    获取股票所属行业（申万行业一级分类名称）

    Args:
        code: baostock格式股票代码，如 'sh.600519'

    Returns:
        行业名称，如 '食品饮料'，或 None
    """
    cache_path = _cache_path("stock_industry_map.json")
    industry_map = _load_json(cache_path) or {}

    if code in industry_map:
        return industry_map[code]

    try:
        _ensure_login()
        rs = bs.query_stock_industry(code=code)
        if rs.error_code != '0':
            logger.warning(f"query_stock_industry failed for {code}: {rs.error_msg}")
            return None

        data_list = []
        while (rs.error_code == '0') & rs.next():
            data_list.append(rs.get_row_data())

        if not data_list:
            return None

        row = data_list[0]
        # fields: updateDate, code, code_name, industry, industryClassification
        fields = rs.fields
        row_dict = dict(zip(fields, row))
        industry = row_dict.get('industry', '')
        code_name = row_dict.get('code_name', '')

        if code_name:
            name_cache_path = _cache_path('stock_name_map.json')
            name_map = _load_json(name_cache_path) or {}
            name_map[code] = code_name
            _save_json(name_map, name_cache_path)

        if industry:
            industry_map[code] = industry
            _save_json(industry_map, cache_path)
            logger.info(f"  {code} industry: {industry}, name: {code_name}")
            return industry

    except Exception as e:
        logger.error(f"get_stock_industry failed for {code}: {e}")

    return None


def get_stock_name(code: str) -> Optional[str]:
    """
    获取股票中文名称。先查缓存，未命中则触发行业查询（顺带缓存名称）。
    """
    name_cache_path = _cache_path('stock_name_map.json')
    name_map = _load_json(name_cache_path) or {}
    if code in name_map:
        return name_map[code]
    get_stock_industry(code)
    name_map = _load_json(name_cache_path) or {}
    return name_map.get(code)


# ======================================================================
# P0 Step 2: 获取同行业股票列表
# ======================================================================

def get_industry_stocks(industry_name: str,
                        min_cache_age_hours: float = 24 * 7) -> List[str]:
    """
    获取同行业所有A股代码列表（从baostock全量查询）

    Args:
        industry_name: 行业名称，如 '食品饮料'
        min_cache_age_hours: 缓存有效期

    Returns:
        股票代码列表 ['sh.600519', 'sz.000858', ...]
    """
    cache_path = _cache_path(f"industry_stocks_{industry_name}.json")

    if _is_fresh(cache_path, min_cache_age_hours):
        data = _load_json(cache_path)
        if data:
            return data.get('stocks', [])

    logger.info(f"  Fetching all stocks in industry: {industry_name}")
    try:
        _ensure_login()
        # 查询所有A股的行业分类
        rs = bs.query_stock_industry()
        if rs.error_code != '0':
            logger.warning(f"query_stock_industry (all) failed: {rs.error_msg}")
            return []

        data_list = []
        while (rs.error_code == '0') & rs.next():
            data_list.append(rs.get_row_data())

        if not data_list:
            return []

        fields = rs.fields
        df = pd.DataFrame(data_list, columns=fields)
        # 筛选目标行业
        filtered = df[df['industry'] == industry_name]['code'].tolist()
        # 只保留 sh./ sz. 前缀的A股代码
        stocks = [c for c in filtered if c.startswith(('sh.', 'sz.'))]

        _save_json({'industry': industry_name, 'stocks': stocks,
                    'updated': datetime.now().isoformat()}, cache_path)
        logger.info(f"  Found {len(stocks)} stocks in {industry_name}")
        return stocks

    except Exception as e:
        logger.error(f"get_industry_stocks failed: {e}")
        # 降级：从缓存中读取（即使过期）
        data = _load_json(cache_path)
        return data.get('stocks', []) if data else []


# ======================================================================
# P0 Step 3: 获取行业估值和财务中位数
# ======================================================================

def download_industry_pe_pb_series(industry_name: str,
                                    start_date: str = "2019-01-01",
                                    end_date: str = None,
                                    max_stocks: int = 30,
                                    peer_codes: Optional[List[str]] = None,
                                    exclude_code: Optional[str] = None) -> Optional[pd.DataFrame]:
    """
    计算行业PE/PB每日中位数时间序列。

    Args:
        peer_codes: 若传入，则使用精选同行列表，忽略 industry_name 宽泛查询。
        exclude_code: 从同行中排除的股票（通常为被分析目标股本身）。
    Returns:
        DataFrame: date, pe_ttm_median, pb_median, n_stocks
    """
    if end_date is None:
        end_date = datetime.now().strftime("%Y-%m-%d")

    # 精选同行路径 vs 宽泛行业路径
    if peer_codes:
        _stocks = [c for c in peer_codes if c != exclude_code]
        cache_key = f"curated_{industry_name}"
    else:
        _stocks = None
        cache_key = industry_name

    cache_file = _cache_path(f"{cache_key}_pe_pb_series.csv")
    cached = _load_df(cache_file)
    if cached is not None and _is_fresh(cache_file, max_age_hours=24):
        return cached

    if _stocks is None:
        _stocks = get_industry_stocks(industry_name)
        if exclude_code:
            _stocks = [c for c in _stocks if c != exclude_code]
    if not _stocks:
        return cached

    # 优先使用已有日线缓存的股票，精选模式强制下载缺失数据
    daily_cache_dir = os.path.join(config.DATA_CACHE_DIR, "daily")
    cached_stocks = []
    uncached_stocks = []
    for s in _stocks[:max_stocks * 2]:
        fn = f"{s.replace('.', '_')}.csv"
        if os.path.exists(os.path.join(daily_cache_dir, fn)):
            cached_stocks.append(s)
        else:
            uncached_stocks.append(s)

    # 精选模式：同行数量少，强制下载所有缺失股票
    force_download = peer_codes is not None
    min_threshold = 3 if force_download else 10

    selected = cached_stocks[:max_stocks]
    if (len(selected) < min_threshold or force_download) and uncached_stocks:
        to_download = uncached_stocks[:max(0, max_stocks - len(selected))]
        logger.info(f"  Downloading daily data for {len(to_download)} peer stocks ({cache_key})...")
        _ensure_login()
        for s in to_download:
            _download_stock_daily_pe(s, start_date, end_date)
            time.sleep(0.2)
            if os.path.exists(os.path.join(daily_cache_dir, f"{s.replace('.', '_')}.csv")):
                selected.append(s)

    if not selected:
        logger.warning(f"  No stocks with PE data for: {cache_key}")
        return cached

    logger.info(f"  Computing industry PE/PB median for {industry_name} from {len(selected)} stocks")

    # 读取每只股票的PE/PB日数据
    all_pe_data: List[pd.DataFrame] = []
    for s in selected:
        fn = os.path.join(daily_cache_dir, f"{s.replace('.', '_')}.csv")
        if not os.path.exists(fn):
            continue
        try:
            df = pd.read_csv(fn)
            df['date'] = pd.to_datetime(df['date'])
            df['peTTM'] = pd.to_numeric(df['peTTM'], errors='coerce')
            df['pbMRQ'] = pd.to_numeric(df['pbMRQ'], errors='coerce')
            # 过滤无效PE（负数/极端值）
            df = df[(df['peTTM'] > 0) & (df['peTTM'] < 500)]
            df = df[(df['pbMRQ'] > 0) & (df['pbMRQ'] < 100)]
            df = df[df['date'] >= pd.to_datetime(start_date)]
            df = df[['date', 'peTTM', 'pbMRQ']].copy()
            df['code'] = s
            all_pe_data.append(df)
        except Exception as e:
            logger.warning(f"    Failed to read {s}: {e}")

    if not all_pe_data:
        return cached

    combined = pd.concat(all_pe_data, ignore_index=True)
    # 按日期计算中位数
    industry_series = (
        combined.groupby('date')
        .agg(
            pe_ttm_median=('peTTM', 'median'),
            pb_median=('pbMRQ', 'median'),
            n_stocks=('code', 'count')
        )
        .reset_index()
        .sort_values('date')
    )

    _save_df(industry_series, cache_file)
    logger.info(f"  Saved {len(industry_series)} rows of {industry_name} PE/PB series")
    return industry_series


def _download_stock_daily_pe(code: str, start_date: str, end_date: str):
    """下载单只股票的日线PE/PB数据并存入 daily cache"""
    try:
        fields = "date,code,close,peTTM,pbMRQ,psTTM,turn"
        rs = bs.query_history_k_data_plus(
            code, fields,
            start_date=start_date, end_date=end_date,
            frequency='d', adjustflag='3'
        )
        if rs.error_code != '0':
            return
        data_list = []
        while (rs.error_code == '0') & rs.next():
            data_list.append(rs.get_row_data())
        if not data_list:
            return
        df = pd.DataFrame(data_list, columns=rs.fields)
        cache_dir = os.path.join(config.DATA_CACHE_DIR, "daily")
        os.makedirs(cache_dir, exist_ok=True)
        fn = os.path.join(cache_dir, f"{code.replace('.', '_')}.csv")
        df.to_csv(fn, index=False, encoding='utf-8-sig')
    except Exception as e:
        logger.warning(f"    _download_stock_daily_pe failed for {code}: {e}")


def download_industry_financials(industry_name: str,
                                  max_stocks: int = 20,
                                  peer_codes: Optional[List[str]] = None,
                                  exclude_code: Optional[str] = None) -> Optional[pd.DataFrame]:
    """
    计算行业财务指标（ROE/净利率/增速）最近4个季度中位数。

    Args:
        peer_codes: 若传入，则使用精选同行列表。
        exclude_code: 从同行中排除的股票（通常为被分析目标股本身）。
    Returns:
        DataFrame: statDate, roe_median, np_margin_median, yoy_ni_median, n_stocks
    """
    if peer_codes:
        _stocks = [c for c in peer_codes if c != exclude_code]
        cache_key = f"curated_{industry_name}"
    else:
        _stocks = None
        cache_key = industry_name

    cache_file = _cache_path(f"{cache_key}_financials.csv")
    cached = _load_df(cache_file)
    if cached is not None and _is_fresh(cache_file, max_age_hours=24 * 7):
        return cached

    if _stocks is None:
        _stocks = get_industry_stocks(industry_name)
        if exclude_code:
            _stocks = [c for c in _stocks if c != exclude_code]
    if not _stocks:
        return cached

    fin_cache_dir = os.path.join(config.DATA_CACHE_DIR, "financial")
    available = []
    for s in _stocks:
        fn = f"{s.replace('.', '_')}.csv"
        if os.path.exists(os.path.join(fin_cache_dir, fn)):
            available.append(s)
    selected = available[:max_stocks]

    if not selected:
        logger.warning(f"  No financial cache for industry: {industry_name}")
        return cached

    logger.info(f"  Computing industry financials median for {industry_name} from {len(selected)} stocks")

    all_fin: List[pd.DataFrame] = []
    for s in selected:
        fn = os.path.join(fin_cache_dir, f"{s.replace('.', '_')}.csv")
        try:
            df = pd.read_csv(fn)
            for col in ['roeAvg', 'npMargin', 'YOYNI']:
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors='coerce')
            if 'statDate' in df.columns:
                df['statDate'] = pd.to_datetime(df['statDate'], errors='coerce')
            keep_cols = ['statDate'] + [c for c in ['roeAvg', 'npMargin', 'gpMargin', 'YOYNI'] if c in df.columns]
            df = df[keep_cols].copy()
            df['code'] = s
            all_fin.append(df)
        except Exception as e:
            logger.warning(f"    Failed to read financial for {s}: {e}")

    if not all_fin:
        return cached

    combined = pd.concat(all_fin, ignore_index=True)
    combined = combined.dropna(subset=['statDate'])

    agg_dict = {'code': 'count'}
    if 'roeAvg'   in combined.columns: agg_dict['roeAvg']   = 'median'
    if 'npMargin' in combined.columns: agg_dict['npMargin'] = 'median'
    if 'gpMargin' in combined.columns: agg_dict['gpMargin'] = 'median'
    if 'YOYNI'    in combined.columns: agg_dict['YOYNI']    = 'median'

    industry_fin = (
        combined.groupby('statDate')
        .agg(agg_dict)
        .reset_index()
        .rename(columns={
            'code': 'n_stocks',
            'roeAvg': 'roe_median',
            'npMargin': 'np_margin_median',
            'gpMargin': 'gp_margin_median',
            'YOYNI': 'yoy_ni_median',
        })
        .sort_values('statDate')
    )

    _save_df(industry_fin, cache_file)
    logger.info(f"  Saved {len(industry_fin)} rows of {cache_key} financials")
    return industry_fin


# ======================================================================
# P0 主函数: get_industry_context
# ======================================================================

def get_industry_context(baostock_code: str, asof_date) -> Dict[str, Any]:
    """
    获取行业对比上下文（P0）。

    Args:
        baostock_code: 如 'sh.600519'
        asof_date: 分析截止日期

    Returns:
        {
          'industry_name': str,
          'valuation': { industry_pe_ttm_median, industry_pb_median, ... },
          'financials': { industry_roe_median, ... },
          'context_text': str,
        }
    """
    asof_ts = pd.to_datetime(str(asof_date)[:10])
    result: Dict[str, Any] = {
        'industry_name': None,
        'valuation': {},
        'financials': {},
        'context_text': '暂无行业对比数据',
    }

    try:
        # Step 1: 行业分类
        industry_name = get_stock_industry(baostock_code)
        if not industry_name:
            logger.warning(f"  Could not determine industry for {baostock_code}")
            return result
        result['industry_name'] = industry_name

        # 查找精选同行（若有）
        curated = CURATED_PEERS.get(baostock_code, {})
        peer_codes = curated.get('peers')
        curated_label = curated.get('label')
        if curated_label:
            result['industry_name'] = f"{industry_name}（{curated_label}）"
        if peer_codes:
            logger.info(f"  Using curated peers for {baostock_code}: {peer_codes}")
            result['peer_codes'] = peer_codes

        # Step 2: 行业PE/PB时间序列
        pe_series = download_industry_pe_pb_series(
            industry_name, max_stocks=30,
            peer_codes=peer_codes, exclude_code=baostock_code
        )
        if pe_series is not None and not pe_series.empty:
            pe_series['date'] = pd.to_datetime(pe_series['date'])
            df_before = pe_series[pe_series['date'] <= asof_ts]
            if not df_before.empty:
                latest = df_before.iloc[-1]
                result['valuation']['industry_pe_ttm_median'] = float(latest.get('pe_ttm_median', np.nan))
                result['valuation']['industry_pb_median']     = float(latest.get('pb_median', np.nan))
                result['valuation']['n_stocks_pe_sample']     = int(latest.get('n_stocks', 0))

                # 5年历史分位（判断当前行业估值在历史的位置）
                df_5y = df_before[df_before['date'] >= asof_ts - pd.Timedelta(days=1825)]
                if len(df_5y) >= 20:
                    pe_vals = df_5y['pe_ttm_median'].dropna()
                    if len(pe_vals) > 0:
                        current_pe = result['valuation']['industry_pe_ttm_median']
                        pct = float((pe_vals < current_pe).mean())
                        result['valuation']['industry_pe_5y_percentile'] = round(pct, 2)
                        result['valuation']['industry_pe_5y_median']     = float(pe_vals.median())

        # Step 3: 行业财务中位数
        fin_df = download_industry_financials(
            industry_name, max_stocks=20,
            peer_codes=peer_codes, exclude_code=baostock_code
        )
        if fin_df is not None and not fin_df.empty:
            fin_df['statDate'] = pd.to_datetime(fin_df['statDate'], errors='coerce')
            df_before = fin_df[fin_df['statDate'] <= asof_ts]
            if not df_before.empty:
                latest_fin = df_before.iloc[-1]
                for col, key in [
                    ('roe_median',        'industry_roe_median'),
                    ('np_margin_median',  'industry_np_margin_median'),
                    ('gp_margin_median',  'industry_gp_margin_median'),
                    ('yoy_ni_median',     'industry_yoy_ni_median'),
                    ('n_stocks',          'n_stocks_fin_sample'),
                ]:
                    if col in latest_fin.index:
                        result['financials'][key] = float(latest_fin[col]) if col != 'n_stocks' else int(latest_fin[col])

        # Step 4: 格式化文本
        result['context_text'] = _format_industry_text(result)

    except Exception as e:
        logger.error(f"get_industry_context failed for {baostock_code}: {e}")

    return result


# 股票代码 → 中文名称简映射（方便_format_industry_text显示同行名称）
_CODE_NAME_MAP: Dict[str, str] = {
    'sz.300033': '同花顺', 'sz.002579': '金证股份', 'sh.603383': '顶点软件',
    'sz.300377': '赢时胜',   'sz.300059': '东方财富', 'sh.601519': '大智慧',
    'sh.688256': '寒武纪',   'sh.688327': '云从科技', 'sz.300496': '中科创达',
    'sz.300229': '拓尔思',   'sz.002362': '汉王科技', 'sh.600718': '东软集团',
    'sh.603019': '中科曙光', 'sz.300479': '神思电子', 'sh.688787': '海天瑞声',
    'sh.601002': '双星新材', 'sh.002812': '恩捷股份', 'sz.300568': '星源材质',
    'sh.603659': '璞泰来',   'sh.601208': '东材科技', 'sz.002080': '中材科技',
    'sz.002236': '大华股份', 'sh.688561': '奥普特',   'sz.300433': '蓝思科技',
    'sh.601238': '广汽集团', 'sz.002460': '欣旺达',   'sh.603612': '正泰电器',
    'sz.300014': '亿纬锂能', 'sh.688819': '江苏国泰',
    'sz.002268': '卫士通',   'sh.688065': '科恒股份', 'sz.300454': '深信服',
    'sh.603619': '中亦科技', 'sz.002439': '启明星辰',
}


def _format_industry_text(ctx: Dict) -> str:
    industry = ctx.get('industry_name', '未知')
    lines = [f"**所属行业**: {industry}（申万行业）"]

    # 显示精选同行名单
    peer_codes = ctx.get('peer_codes', [])
    if peer_codes:
        peer_names = [_CODE_NAME_MAP.get(c, c) for c in peer_codes]
        lines.append(f"**精选同行（{len(peer_names)}家）**: {'、'.join(peer_names)}")
        lines.append("  → 中位数已排除被分析股本身，仅有以上同行计算")

    val = ctx.get('valuation', {})
    pe = val.get('industry_pe_ttm_median', float('nan'))
    pb = val.get('industry_pb_median', float('nan'))
    n_pe = val.get('n_stocks_pe_sample', 0)
    if not np.isnan(pe):
        pe5y_med = val.get('industry_pe_5y_median', float('nan'))
        pe5y_pct = val.get('industry_pe_5y_percentile', float('nan'))
        lines.append(f"**行业PE中位数（当前）**: {pe:.1f}x  (样本{n_pe}只股票)")
        if not np.isnan(pe5y_med):
            rel = "↑高于" if pe > pe5y_med else "↓低于"
            lines.append(f"**行业PE 5年中位数**: {pe5y_med:.1f}x — 当前{rel}历史中位数")
        if not np.isnan(pe5y_pct):
            lines.append(f"**行业PE 5年分位**: {pe5y_pct:.0%} （当前估值处于近5年{pe5y_pct:.0%}分位）")
    if not np.isnan(pb):
        lines.append(f"**行业PB中位数（当前）**: {pb:.2f}x")

    fin = ctx.get('financials', {})
    roe = fin.get('industry_roe_median', float('nan'))
    npm = fin.get('industry_np_margin_median', float('nan'))
    yoy = fin.get('industry_yoy_ni_median', float('nan'))
    n_f = fin.get('n_stocks_fin_sample', 0)
    if not np.isnan(roe):
        lines.append(f"**行业ROE中位数**: {roe:.2f}%  (样本{n_f}只股票)")
    if not np.isnan(npm):
        lines.append(f"**行业净利率中位数**: {npm:.2f}%")
    if not np.isnan(yoy):
        lines.append(f"**行业净利润增速中位数**: {yoy:.2f}%")

    lines.append("\n【同行对比局限性 — 专家必读】")
    lines.append("1. 同行池按申万行业分类选取，同一行业内公司的细分赛道、盈利周期、估值体系可能差异显著")
    n_total = len(peer_codes) if peer_codes else 0
    n_valid = max(n_pe, n_f) if (n_pe or n_f) else 0
    if n_total > 0 and n_valid < n_total:
        lines.append(f"2. 精选同行{n_total}家，但有效估值/财务样本仅{n_valid}家，中位数稳健性有限")
    lines.append(f"{'3' if n_total > 0 and n_valid < n_total else '2'}. 行业中位数仅供参考框架，不宜作为个股定性的唯一依据")
    return "\n".join(lines)


# ======================================================================
# P1 宏观代理: 用沪深300/中证500指数PE/PB代替真实宏观数据
# ======================================================================

def download_index_pe_pb(index_code: str = "sh.000300",
                          start_date: str = "2015-01-01",
                          end_date: str = None) -> Optional[pd.DataFrame]:
    """
    下载大盘指数的日线PE/PB数据（作为市场估值宏观代理）。
    缓存到 data_cache/industry/index_{index_name}.csv
    """
    if end_date is None:
        end_date = datetime.now().strftime("%Y-%m-%d")

    name = index_code.replace(".", "_")
    cache_file = _cache_path(f"index_{name}.csv")

    if _is_fresh(cache_file, max_age_hours=24):
        return _load_df(cache_file)

    try:
        _ensure_login()
        # 注意：baostock 的 peTTM/pbMRQ 字段仅对个股有效，指数代码不返回这些字段
        fields = "date,code,close,preclose,volume,amount,pctChg"
        rs = bs.query_history_k_data_plus(
            index_code, fields,
            start_date=start_date, end_date=end_date,
            frequency='d', adjustflag='3'
        )
        if rs.error_code != '0':
            logger.warning(f"Download index {index_code} failed: {rs.error_msg}")
            return _load_df(cache_file)

        data_list = []
        while (rs.error_code == '0') & rs.next():
            data_list.append(rs.get_row_data())

        if not data_list:
            return _load_df(cache_file)

        df = pd.DataFrame(data_list, columns=rs.fields)
        df['date'] = pd.to_datetime(df['date'])
        for col in ['close', 'preclose', 'volume', 'amount', 'pctChg']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        df = df.sort_values('date').reset_index(drop=True)
        _save_df(df, cache_file)
        logger.info(f"  Saved {len(df)} rows for index {index_code}")
        return df

    except Exception as e:
        logger.error(f"download_index_pe_pb failed for {index_code}: {e}")
        return _load_df(cache_file)


def get_macro_proxy_context(asof_date) -> Dict[str, Any]:
    """
    获取宏观市场代理上下文（P1）。

    注意：baostock 无 GDP/PMI/Shibor 等真实宏观数据。
    此函数使用大盘指数 PE/PB 作为市场估值周期代理。
    如需真实宏观数据，可在此函数末尾集成 Tushare 数据。

    Returns:
        {
          'hs300_pe': float, 'hs300_pb': float,
          'hs300_pe_5y_percentile': float,
          'market_valuation_level': str,   # '低估' / '合理' / '高估'
          'context_text': str,
        }
    """
    asof_ts = pd.to_datetime(str(asof_date)[:10])
    result: Dict[str, Any] = {'context_text': '暂无市场宏观代理数据'}

    try:
        hs300_df = download_index_pe_pb("sh.000300", start_date="2015-01-01")
        if hs300_df is not None and not hs300_df.empty:
            hs300_df['date'] = pd.to_datetime(hs300_df['date'])
            df_before = hs300_df[hs300_df['date'] <= asof_ts]
            if not df_before.empty:
                latest = df_before.iloc[-1]
                result['hs300_date'] = str(latest['date'])[:10]
                result['hs300_close'] = float(latest.get('close', np.nan))

                # 市场动量（近60/120/250日涨跌幅，判断牛熊）
                for days, key in [(60, 'hs300_return_60d'), (120, 'hs300_return_120d'), (250, 'hs300_return_1y')]:
                    df_nd = df_before[df_before['date'] >= asof_ts - pd.Timedelta(days=int(days * 1.5))]
                    if len(df_nd) >= 2:
                        c0 = float(df_nd.iloc[0].get('close', np.nan))
                        c1 = float(df_nd.iloc[-1].get('close', np.nan))
                        if not np.isnan(c0) and c0 > 0:
                            result[key] = round((c1 - c0) / c0, 4)

                # 市场位置（近5年最高最低分位）
                df_5y = df_before[df_before['date'] >= asof_ts - pd.Timedelta(days=1825)]
                if len(df_5y) >= 20:
                    closes = df_5y['close'].dropna()
                    current_close = result['hs300_close']
                    pct = float((closes < current_close).mean())
                    result['hs300_price_5y_percentile'] = round(pct, 2)
                    result['market_valuation_level'] = (
                        '历史低位' if pct < 0.25 else
                        '历史高位' if pct > 0.75 else '历史中位'
                    )

        result['context_text'] = _format_macro_proxy_text(result)

    except Exception as e:
        logger.error(f"get_macro_proxy_context failed: {e}")

    return result


def _format_macro_proxy_text(ctx: Dict) -> str:
    lines = ["**市场宏观代理（沪深300指数价格）**"]

    dt = ctx.get('hs300_date', '')
    close = ctx.get('hs300_close', float('nan'))
    if not np.isnan(close):
        lines.append(f"沪深300 收盘点位: {close:.0f}  （{dt}）")

    price_pct = ctx.get('hs300_price_5y_percentile', float('nan'))
    val_level = ctx.get('market_valuation_level', '')
    if not np.isnan(price_pct):
        lines.append(f"沪深300 近5年价格分位: {price_pct:.0%}  → 市场处于**{val_level}**")

    for key, label in [
        ('hs300_return_60d',  '近60日'),
        ('hs300_return_120d', '近120日'),
        ('hs300_return_1y',   '近1年'),
    ]:
        val = ctx.get(key, float('nan'))
        if not np.isnan(val):
            trend = '↑' if val > 0 else '↓'
            lines.append(f"沪深300 {label}涨跌: {trend}{val:+.2%}")

    lines.append("")
    lines.append("⚠️ 注：baostock无PE/PMI/Shibor数据，以价格分位代替估值水位参考。")
    lines.append("【用途】请结合大盘所处历史位置，判断市场整体的风险偏好与估值扩张/收缩空间。")
    return "\n".join(lines)


# ======================================================================
# 批量下载入口
# ======================================================================

def download_all_for_stocks(stock_codes: List[str],
                             asof_date: str = None,
                             start_date: str = "2015-01-01"):
    """
    为指定股票列表下载所有行业+市场代理数据并缓存。

    Args:
        stock_codes: baostock格式代码列表
        asof_date: 截止日期（默认今天）
        start_date: 数据起始日期
    """
    if asof_date is None:
        asof_date = datetime.now().strftime("%Y-%m-%d")

    _ensure_login()
    try:
        # 1. 下载大盘指数（P1代理）
        logger.info("=== 下载大盘指数PE/PB（宏观代理）===")
        for name, code in MARKET_INDICES.items():
            logger.info(f"  {name}: {code}")
            download_index_pe_pb(code, start_date=start_date, end_date=asof_date)
            time.sleep(0.3)

        # 2. 获取行业分类 + 下载行业数据
        logger.info("=== 下载行业对比数据 ===")
        industries_seen = set()
        for bs_code in stock_codes:
            ind = get_stock_industry(bs_code)
            if ind and ind not in industries_seen:
                industries_seen.add(ind)
                logger.info(f"  行业: {ind}")
                download_industry_pe_pb_series(ind, start_date=start_date, end_date=asof_date)
                time.sleep(0.2)
                download_industry_financials(ind)
                time.sleep(0.2)

        logger.info("=== 数据下载完成 ===")

    finally:
        _logout()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

    TEST_STOCKS = ["sh.600519", "sz.300750"]
    ASOF = "2024-07-31"

    print("=== 下载行业+市场代理数据 ===")
    download_all_for_stocks(TEST_STOCKS, asof_date=ASOF)

    print("\n=== 茅台行业上下文 ===")
    _ensure_login()
    try:
        ctx = get_industry_context("sh.600519", ASOF)
        print(ctx['context_text'])

        print("\n=== 市场宏观代理 ===")
        macro = get_macro_proxy_context(ASOF)
        print(macro['context_text'])
    finally:
        _logout()
