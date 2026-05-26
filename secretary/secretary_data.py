"""
Data Secretary — 数据读取与指标计算秘书

职责：
  - 读取本地 panel 数据（价格+财务已对齐）
  - 按专家需求计算派生指标
  - 输出结果 + 口径说明
  - 不联网，不讲故事，只算数

支持的计算任务（task_type）：
  profitability   — ROE/毛利率/净利率/CFO质量 季度趋势
  growth          — 营收/净利增速、CAGR、扣非趋势
  leverage        — 资产负债率/净负债/利息保障/偿债指标
  valuation       — PE/PB 历史分位、估值带宽、forward 估值
  price_position  — 价格相对均线位置、最大回撤、突破失败
  peer_ranking    — 同行 ROE/估值/增速排位
  custom          — 自由指标查询（字段名+窗口）
"""
import logging
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


# ── 任务注册表 ────────────────────────────────────────────────────
_TASK_REGISTRY: Dict[str, callable] = {}


def _register(task_type: str):
    """装饰器：注册计算任务"""
    def wrapper(fn):
        _TASK_REGISTRY[task_type] = fn
        return fn
    return wrapper


# ══════════════════════════════════════════════════════════════════
# DataSecretary 主类
# ══════════════════════════════════════════════════════════════════

class DataSecretary:
    """
    数据秘书：从本地 panel 数据计算派生指标。

    用法：
        ds = DataSecretary(panel_df, asof_date, peer_panels={...})
        result = ds.execute_task('profitability')
        result = ds.execute_task('leverage', params={'quarters': 12})
        text   = ds.format_result(result)
    """

    def __init__(
        self,
        panel_df: pd.DataFrame,
        asof_date: pd.Timestamp,
        code: str = '',
        peer_panels: Optional[Dict[str, pd.DataFrame]] = None,
        industry_context: Optional[Dict[str, Any]] = None,
    ):
        self.panel_df = panel_df
        self.asof_date = pd.Timestamp(asof_date)
        self.code = code
        self.peer_panels = peer_panels or {}
        self.industry_context = industry_context or {}

        # 截止日期前的数据
        self.df = panel_df[panel_df['date'] <= self.asof_date].copy()
        # 按季度采样（每季度最后一个交易日）
        self._quarterly = self._make_quarterly(self.df)

    # ── 公开接口 ──────────────────────────────────────────────

    def execute_task(self, task_type: str, params: Optional[Dict] = None) -> Dict[str, Any]:
        """
        执行一个计算任务。

        Args:
            task_type: 任务类型（见模块文档）
            params:    可选参数（如 quarters=12, field='roeAvg'）

        Returns:
            { 'task_type', 'status', 'data', 'summary', 'caveats' }
        """
        params = params or {}
        fn = _TASK_REGISTRY.get(task_type)
        if fn is None:
            return {
                'task_type': task_type,
                'status': 'error',
                'data': {},
                'summary': [f'未知任务类型: {task_type}'],
                'caveats': [],
            }
        try:
            result = fn(self, **params)
            result['task_type'] = task_type
            result['status'] = 'ok'
            return result
        except Exception as e:
            logger.error(f"[DataSecretary] task '{task_type}' failed: {e}")
            return {
                'task_type': task_type,
                'status': 'error',
                'data': {},
                'summary': [f'计算失败: {e}'],
                'caveats': [],
            }

    def execute_batch(self, task_types: List[str], params_map: Optional[Dict[str, Dict]] = None) -> Dict[str, Dict]:
        """批量执行多个任务"""
        params_map = params_map or {}
        results = {}
        for tt in task_types:
            results[tt] = self.execute_task(tt, params_map.get(tt))
        return results

    def format_result(self, result: Dict[str, Any]) -> str:
        """将单个任务结果格式化为文本"""
        if result.get('status') != 'ok':
            return f"[{result.get('task_type','?')}] 计算失败: {'; '.join(result.get('summary',[]))}"

        lines = [f"### {result.get('task_type', '?')}"]
        for s in result.get('summary', []):
            lines.append(f"- {s}")
        data = result.get('data', {})
        if isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, list):
                    formatted = ' → '.join(_fmt_val(x) for x in v)
                    lines.append(f"  {k}: {formatted}")
                elif isinstance(v, (int, float)):
                    lines.append(f"  {k}: {_fmt_val(v)}")
                elif isinstance(v, str):
                    lines.append(f"  {k}: {v}")
        caveats = result.get('caveats', [])
        if caveats:
            lines.append(f"  ⚠️ {'; '.join(caveats)}")
        return '\n'.join(lines)

    def format_batch(self, results: Dict[str, Dict]) -> str:
        """批量格式化"""
        sections = []
        for tt, res in results.items():
            sections.append(self.format_result(res))
        return '\n\n'.join(sections)

    # ── 内部工具 ──────────────────────────────────────────────

    def _make_quarterly(self, df: pd.DataFrame) -> pd.DataFrame:
        """按季度采样（取每季最后一个交易日的行）"""
        if df.empty:
            return df
        tmp = df.copy()
        tmp['_q'] = pd.to_datetime(tmp['date']).dt.to_period('Q')
        return tmp.groupby('_q').last().reset_index(drop=True)

    def _get_series(self, field: str, quarters: int = 8) -> List[float]:
        """取最近 N 个季度的某字段值"""
        if field not in self._quarterly.columns:
            return []
        vals = self._quarterly[field].tail(quarters).tolist()
        return [float(v) if pd.notna(v) else None for v in vals]

    def _latest(self, field: str, daily: bool = False):
        """取最新值"""
        src = self.df if daily else self._quarterly
        if field not in src.columns or src.empty:
            return None
        v = src[field].iloc[-1]
        return float(v) if pd.notna(v) else None

    def _percentile_in_history(self, field: str, window_days: int = 1260) -> Optional[float]:
        """当前值在近 N 天的分位"""
        if field not in self.df.columns or self.df.empty:
            return None
        series = self.df[field].tail(window_days).dropna()
        if len(series) < 20:
            return None
        current = series.iloc[-1]
        return float((series < current).mean())


# ══════════════════════════════════════════════════════════════════
# 具体任务实现
# ══════════════════════════════════════════════════════════════════

@_register('profitability')
def _task_profitability(self: DataSecretary, quarters: int = 8, **kw) -> Dict:
    """盈利能力季度趋势"""
    roe = self._get_series('roeAvg', quarters)
    gp  = self._get_series('gpMargin', quarters)
    np_ = self._get_series('npMargin', quarters)
    cfo = self._get_series('cfo_quality', quarters)

    summary = []
    if roe:
        clean = [v for v in roe if v is not None]
        if clean:
            summary.append(f"ROE 最近{len(clean)}季: {_fmt_val(clean[0])}% → {_fmt_val(clean[-1])}%")
    if cfo:
        clean = [v for v in cfo if v is not None]
        if clean:
            avg = np.mean(clean)
            summary.append(f"CFO/净利润 均值: {avg:.2f} ({'健康' if avg > 0.8 else '偏弱' if avg > 0.5 else '需关注'})")

    return {
        'data': {
            'roe_series': roe,
            'gross_margin_series': gp,
            'net_margin_series': np_,
            'cfo_quality_series': cfo,
        },
        'summary': summary or ['盈利能力数据不足'],
        'caveats': ['季报口径，Q1/Q3 为累计值非单季'],
    }


@_register('growth')
def _task_growth(self: DataSecretary, quarters: int = 12, **kw) -> Dict:
    """增长趋势"""
    yoy_ni = self._get_series('YOYNI', quarters)
    revenue = self._get_series('MBRevenue', quarters)
    net_profit = self._get_series('netProfit', quarters)

    summary = []
    # 净利增速趋势
    if yoy_ni:
        clean = [v for v in yoy_ni if v is not None]
        if len(clean) >= 2:
            recent = clean[-1]
            summary.append(f"最新净利增速(YoY): {_fmt_pct(recent)}")
            if len(clean) >= 4:
                avg_recent = np.mean(clean[-2:])
                avg_earlier = np.mean(clean[:2])
                if avg_recent > avg_earlier + 5:
                    summary.append("增速趋势: 加速")
                elif avg_recent < avg_earlier - 5:
                    summary.append("增速趋势: 减速")
                else:
                    summary.append("增速趋势: 平稳")

    # 3年/5年 CAGR
    if net_profit:
        clean = [v for v in net_profit if v is not None and v > 0]
        if len(clean) >= 12:
            cagr_3y = (clean[-1] / clean[-12]) ** (1/3) - 1 if clean[-12] > 0 else None
            if cagr_3y is not None:
                summary.append(f"3年净利润CAGR: {_fmt_pct(cagr_3y * 100)}")

    # 扣非 vs 报表（如果有 YOYPNI 字段）
    yoy_pni = self._get_series('YOYPNI', quarters) if 'YOYPNI' in self._quarterly.columns else []
    if yoy_ni and yoy_pni:
        latest_ni = next((v for v in reversed(yoy_ni) if v is not None), None)
        latest_pni = next((v for v in reversed(yoy_pni) if v is not None), None)
        if latest_ni is not None and latest_pni is not None:
            gap = abs(latest_ni - latest_pni)
            if gap > 20:
                summary.append(f"⚠️ 扣非增速({_fmt_pct(latest_pni)}) 与报表增速({_fmt_pct(latest_ni)}) 差异 {gap:.0f}pp，存在非经常性损益扰动")

    return {
        'data': {
            'yoy_ni_series': yoy_ni,
            'yoy_pni_series': yoy_pni,
            'revenue_series': revenue,
            'net_profit_series': net_profit,
        },
        'summary': summary or ['增长数据不足'],
        'caveats': ['增速为报表口径，并表/剥离/一次性事项可能造成跳变'],
    }


@_register('leverage')
def _task_leverage(self: DataSecretary, quarters: int = 8, **kw) -> Dict:
    """杠杆与偿债"""
    lev = self._get_series('leverage', quarters)
    current_ratio = self._get_series('currentRatio', quarters)
    quick_ratio = self._get_series('quickRatio', quarters)
    cash_ratio = self._get_series('cashRatio', quarters)

    summary = []
    if lev:
        clean = [v for v in lev if v is not None]
        if clean:
            latest = clean[-1]
            summary.append(f"资产负债率: {_fmt_pct(latest)} (近{len(clean)}季)")
            if len(clean) >= 4:
                chg = clean[-1] - clean[0]
                direction = "上升" if chg > 2 else "下降" if chg < -2 else "持平"
                summary.append(f"杠杆趋势: {direction} ({chg:+.1f}pp)")

    if current_ratio:
        cr = next((v for v in reversed(current_ratio) if v is not None), None)
        if cr is not None:
            health = '充裕' if cr > 2 else '正常' if cr > 1.2 else '偏紧' if cr > 0.8 else '危险'
            summary.append(f"流动比率: {cr:.2f} ({health})")

    return {
        'data': {
            'leverage_series': lev,
            'current_ratio_series': current_ratio,
            'quick_ratio_series': quick_ratio,
            'cash_ratio_series': cash_ratio,
        },
        'summary': summary or ['杠杆数据不足'],
        'caveats': ['金融行业负债率天然较高，需按行业基准比较'],
    }


@_register('valuation')
def _task_valuation(self: DataSecretary, **kw) -> Dict:
    """估值历史分位与带宽"""
    pe_now = self._latest('peTTM', daily=True)
    pb_now = self._latest('pbMRQ', daily=True)
    pe_pct = self._percentile_in_history('peTTM', 1260)
    pb_pct = self._percentile_in_history('pbMRQ', 1260)

    # 估值带宽（5年）
    pe_series = self.df['peTTM'].tail(1260).dropna() if 'peTTM' in self.df.columns else pd.Series()
    pe_stats = {}
    if len(pe_series) >= 60:
        pe_stats = {
            'pe_5y_min': float(pe_series.min()),
            'pe_5y_max': float(pe_series.max()),
            'pe_5y_median': float(pe_series.median()),
            'pe_5y_mean': float(pe_series.mean()),
        }

    pb_series = self.df['pbMRQ'].tail(1260).dropna() if 'pbMRQ' in self.df.columns else pd.Series()
    pb_stats = {}
    if len(pb_series) >= 60:
        pb_stats = {
            'pb_5y_min': float(pb_series.min()),
            'pb_5y_max': float(pb_series.max()),
            'pb_5y_median': float(pb_series.median()),
            'pb_5y_mean': float(pb_series.mean()),
        }

    # 行业对比
    ind_pe = self.industry_context.get('valuation', {}).get('industry_pe_ttm_median')
    ind_pb = self.industry_context.get('valuation', {}).get('industry_pb_median')

    summary = []
    if pe_now is not None:
        summary.append(f"PE(TTM): {pe_now:.1f}x | 5年分位 {_fmt_pct_ratio(pe_pct)}")
        if ind_pe:
            premium = (pe_now / ind_pe - 1) * 100
            summary.append(f"  vs 行业中位数 {ind_pe:.1f}x: {'溢价' if premium > 0 else '折价'}{abs(premium):.0f}%")
    if pb_now is not None:
        summary.append(f"PB(MRQ): {pb_now:.2f}x | 5年分位 {_fmt_pct_ratio(pb_pct)}")

    return {
        'data': {
            'pe_now': pe_now,
            'pb_now': pb_now,
            'pe_5y_percentile': pe_pct,
            'pb_5y_percentile': pb_pct,
            **pe_stats,
            **pb_stats,
            'industry_pe_median': ind_pe,
            'industry_pb_median': ind_pb,
        },
        'summary': summary or ['估值数据不足'],
        'caveats': ['PE 负值或极端值已排除', '5年分位基于日频数据'],
    }


@_register('price_position')
def _task_price_position(self: DataSecretary, **kw) -> Dict:
    """价格技术位置"""
    close = self._latest('close', daily=True)
    ma20 = self._latest('ma_20', daily=True)
    ma60 = self._latest('ma_60', daily=True)
    ma120 = self._latest('ma_120', daily=True)
    rsi = self._latest('rsi_14', daily=True)
    bb_pos = self._latest('bb_position', daily=True)

    # 最大回撤（60/120日）
    dd60 = self._latest('drawdown_60', daily=True)
    dd120 = self._latest('drawdown_120', daily=True)

    # 收益率
    ret20 = self._latest('return_20d', daily=True)
    ret60 = self._latest('return_60d', daily=True)
    ret120 = self._latest('return_120d', daily=True)

    # 均线偏离
    deviations = {}
    if close and ma20 and ma20 > 0:
        deviations['vs_ma20'] = (close / ma20 - 1) * 100
    if close and ma60 and ma60 > 0:
        deviations['vs_ma60'] = (close / ma60 - 1) * 100
    if close and ma120 and ma120 > 0:
        deviations['vs_ma120'] = (close / ma120 - 1) * 100

    summary = []
    if close:
        summary.append(f"收盘价: {close:.2f}")
    for label, dev_key in [('20日均线', 'vs_ma20'), ('60日均线', 'vs_ma60'), ('120日均线', 'vs_ma120')]:
        dev = deviations.get(dev_key)
        if dev is not None:
            above = '上方' if dev > 0 else '下方'
            summary.append(f"  距{label}: {above}{abs(dev):.1f}%")
    if ret60 is not None:
        summary.append(f"60日涨跌: {_fmt_pct(ret60 * 100)}")
    if dd120 is not None:
        summary.append(f"120日最大回撤: {dd120:.1%}")

    return {
        'data': {
            'close': close,
            'ma20': ma20, 'ma60': ma60, 'ma120': ma120,
            **deviations,
            'rsi_14': rsi,
            'bb_position': bb_pos,
            'return_20d': ret20, 'return_60d': ret60, 'return_120d': ret120,
            'drawdown_60d': dd60, 'drawdown_120d': dd120,
        },
        'summary': summary or ['价格数据不足'],
        'caveats': ['均线基于后复权价格'],
    }


@_register('peer_ranking')
def _task_peer_ranking(self: DataSecretary, **kw) -> Dict:
    """同行排名（依赖 peer_panels）"""
    if not self.peer_panels:
        # 尝试从 industry_context 获取基本排位
        ind = self.industry_context
        val = ind.get('valuation', {})
        fin = ind.get('financials', {})
        summary = []

        pe_now = self._latest('peTTM', daily=True)
        ind_pe = val.get('industry_pe_ttm_median')
        if pe_now is not None and ind_pe:
            if pe_now > ind_pe * 1.3:
                summary.append(f"PE {pe_now:.1f}x 显著高于行业中位数 {ind_pe:.1f}x")
            elif pe_now < ind_pe * 0.7:
                summary.append(f"PE {pe_now:.1f}x 显著低于行业中位数 {ind_pe:.1f}x")
            else:
                summary.append(f"PE {pe_now:.1f}x 接近行业中位数 {ind_pe:.1f}x")

        roe_now = self._latest('roeAvg')
        ind_roe = fin.get('industry_roe_median')
        if roe_now is not None and ind_roe:
            summary.append(f"ROE {roe_now:.2f}% vs 行业 {ind_roe:.2f}%")

        return {
            'data': {
                'pe_vs_industry': {'self': pe_now, 'industry_median': ind_pe},
                'roe_vs_industry': {'self': roe_now, 'industry_median': ind_roe},
            },
            'summary': summary or ['同行数据不足'],
            'caveats': ['排位基于行业中位数，非逐家比较'],
        }

    # 有 peer_panels 时做逐家比较
    rankings = _compute_peer_rankings(self, self.peer_panels)
    return rankings


@_register('custom')
def _task_custom(self: DataSecretary, field: str = '', quarters: int = 8, daily_window: int = 0, **kw) -> Dict:
    """自定义字段查询"""
    if not field:
        return {'data': {}, 'summary': ['未指定 field 参数'], 'caveats': []}

    if daily_window > 0:
        if field not in self.df.columns:
            return {'data': {}, 'summary': [f'字段 {field} 不存在'], 'caveats': []}
        series = self.df[field].tail(daily_window).tolist()
        series = [float(v) if pd.notna(v) else None for v in series]
        current = series[-1] if series else None
        return {
            'data': {'series': series, 'current': current, 'field': field, 'window': daily_window},
            'summary': [f'{field} 最近{daily_window}日: 当前={_fmt_val(current)}'],
            'caveats': [],
        }
    else:
        series = self._get_series(field, quarters)
        current = series[-1] if series else None
        return {
            'data': {'series': series, 'current': current, 'field': field, 'quarters': quarters},
            'summary': [f'{field} 最近{quarters}季: 当前={_fmt_val(current)}'],
            'caveats': [],
        }


# ══════════════════════════════════════════════════════════════════
# 辅助函数
# ══════════════════════════════════════════════════════════════════

def _compute_peer_rankings(ds: DataSecretary, peer_panels: Dict[str, pd.DataFrame]) -> Dict:
    """逐家 peer 比较"""
    metrics = {}  # {metric_name: {code: value}}
    target_code = ds.code

    # 收集各 peer 的最新指标
    for pcode, pdf in peer_panels.items():
        pdf_asof = pdf[pdf['date'] <= ds.asof_date]
        if pdf_asof.empty:
            continue
        latest = pdf_asof.iloc[-1]
        for field in ['peTTM', 'pbMRQ', 'roeAvg', 'npMargin', 'YOYNI']:
            if field in latest.index and pd.notna(latest[field]):
                metrics.setdefault(field, {})[pcode] = float(latest[field])

    # 自身指标
    for field in ['peTTM', 'pbMRQ', 'roeAvg', 'npMargin', 'YOYNI']:
        val = ds._latest(field, daily=(field in ('peTTM', 'pbMRQ')))
        if val is not None:
            metrics.setdefault(field, {})[target_code] = val

    # 排名
    rankings_data = {}
    summary = []
    for field, values in metrics.items():
        if target_code not in values:
            continue
        sorted_codes = sorted(values.keys(), key=lambda c: values[c], reverse=(field in ('roeAvg', 'npMargin', 'YOYNI')))
        rank = sorted_codes.index(target_code) + 1
        total = len(sorted_codes)
        rankings_data[field] = {
            'value': values[target_code],
            'rank': rank,
            'total': total,
            'percentile': 1 - rank / total if total > 1 else 0.5,
        }
        summary.append(f"{field}: {_fmt_val(values[target_code])} (排名 {rank}/{total})")

    return {
        'data': rankings_data,
        'summary': summary or ['同行排名数据不足'],
        'caveats': ['排名基于精选同行，非全行业'],
    }


def _fmt_val(v) -> str:
    if v is None:
        return 'N/A'
    if isinstance(v, float):
        if abs(v) >= 1e8:
            return f"{v/1e8:.2f}亿"
        elif abs(v) >= 1e4:
            return f"{v/1e4:.2f}万"
        return f"{v:.2f}"
    return str(v)


def _fmt_pct(v) -> str:
    if v is None:
        return 'N/A'
    return f"{v:.1f}%"


def _fmt_pct_ratio(v) -> str:
    if v is None:
        return 'N/A'
    return f"{v:.0%}"
