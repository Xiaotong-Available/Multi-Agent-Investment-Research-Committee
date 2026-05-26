"""
Market Secretary — 价格与市场行为秘书

职责：
  - 观察市场对故事的定价方式（不讲故事，只看价格行为）
  - 分析事件前后的价格反应
  - 判断估值扩张/收缩方向
  - 评估交易行为质量（量价关系、情绪透支）

支持的分析任务：
  pricing_position  — 当前估值在历史的位置+扩张/收缩方向
  event_reaction    — 指定日期窗口前后的超额收益和换手变化
  behavior_quality  — 近期涨跌是否伴随健康量价关系
  expectation_gap   — 价格已提前反映了多少预期
"""
import logging
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger(__name__)


class MarketSecretary:
    """
    市场行为秘书：从本地价格/成交量数据分析市场定价行为。
    不依赖联网，完全基于本地 panel 数据。
    """

    def __init__(
        self,
        panel_df: pd.DataFrame,
        asof_date: pd.Timestamp,
        code: str = '',
        benchmark_df: Optional[pd.DataFrame] = None,
    ):
        """
        Args:
            panel_df:      目标股票的 panel 数据（日频，含 close/volume/turn/peTTM 等）
            asof_date:     分析截止日期
            code:          股票代码
            benchmark_df:  基准指数日线（date, close），用于计算超额收益
        """
        self.asof_date = pd.Timestamp(asof_date)
        self.code = code
        self.df = panel_df[panel_df['date'] <= self.asof_date].copy()
        self.benchmark_df = benchmark_df

    # ── 公开接口 ──────────────────────────────────────────────

    def analyze_all(self) -> Dict[str, Any]:
        """执行全部市场行为分析，返回汇总"""
        results = {}
        results['pricing_position'] = self.analyze_pricing_position()
        results['behavior_quality'] = self.analyze_behavior_quality()
        results['expectation_gap'] = self.analyze_expectation_gap()
        return results

    def format_all(self, results: Optional[Dict] = None) -> str:
        """格式化全部分析结果为文本"""
        if results is None:
            results = self.analyze_all()
        sections = []
        for key, res in results.items():
            sections.append(self._format_one(key, res))
        return '\n\n'.join(sections)

    # ── 1. 定价位置 ──────────────────────────────────────────

    def analyze_pricing_position(self) -> Dict[str, Any]:
        """
        定价位置分析：
        - PE/PB 在历史什么分位
        - 估值是在扩张还是收缩（近60日 vs 近250日均值）
        - 相对行业偏贵还是偏便宜
        """
        data = {}
        summary = []

        for field, label in [('peTTM', 'PE(TTM)'), ('pbMRQ', 'PB(MRQ)')]:
            if field not in self.df.columns:
                continue
            series = self.df[field].dropna()
            if len(series) < 60:
                continue

            current = float(series.iloc[-1])
            s_5y = series.tail(1260)
            s_1y = series.tail(250)
            s_60d = series.tail(60)

            pct_5y = float((s_5y < current).mean()) if len(s_5y) >= 60 else None
            pct_1y = float((s_1y < current).mean()) if len(s_1y) >= 60 else None
            avg_60d = float(s_60d.mean())
            avg_250d = float(s_1y.mean()) if len(s_1y) >= 60 else None

            # 估值扩张/收缩方向
            direction = None
            if avg_250d and avg_250d > 0:
                ratio = avg_60d / avg_250d
                if ratio > 1.15:
                    direction = '扩张'
                elif ratio < 0.85:
                    direction = '收缩'
                else:
                    direction = '平稳'

            data[field] = {
                'current': current,
                'pct_5y': pct_5y,
                'pct_1y': pct_1y,
                'avg_60d': avg_60d,
                'avg_250d': avg_250d,
                'direction': direction,
            }
            summary.append(
                f"{label}: {current:.1f}x | 5年分位 {_pct(pct_5y)} | "
                f"1年分位 {_pct(pct_1y)} | 方向: {direction or '?'}"
            )

        return {'data': data, 'summary': summary, 'caveats': ['PE 负值已排除']}

    # ── 2. 事件反应 ──────────────────────────────────────────

    def analyze_event_reaction(
        self,
        event_date: str,
        event_label: str = '事件',
        pre_days: int = 5,
        post_days: int = 20,
    ) -> Dict[str, Any]:
        """
        分析特定日期前后的价格反应。

        Args:
            event_date:  事件日期 'YYYY-MM-DD'
            event_label: 事件标签
            pre_days:    事件前观察天数
            post_days:   事件后观察天数

        Returns:
            { data: {pre_return, post_return, abnormal_volume, ...}, summary, caveats }
        """
        ed = pd.Timestamp(event_date)
        if 'close' not in self.df.columns:
            return {'data': {}, 'summary': ['价格数据不可用'], 'caveats': []}

        df = self.df.copy()

        # 找到事件日（或最近的交易日）
        idx_on_or_after = df[df['date'] >= ed].index
        idx_on_or_before = df[df['date'] <= ed].index
        if len(idx_on_or_before) == 0:
            return {'data': {}, 'summary': [f'{event_label}日期早于数据范围'], 'caveats': []}
        event_idx = idx_on_or_before[-1]

        pre_start = max(0, event_idx - pre_days)
        post_end = min(len(df) - 1, event_idx + post_days)

        close_pre = float(df.loc[pre_start, 'close'])
        close_event = float(df.loc[event_idx, 'close'])
        close_post = float(df.loc[post_end, 'close'])

        pre_return = (close_event / close_pre - 1) if close_pre > 0 else None
        post_return = (close_post / close_event - 1) if close_event > 0 else None

        # 事件日前后换手率变化
        turn_pre = turn_post = None
        if 'turn' in df.columns:
            turns_pre = df.loc[pre_start:event_idx, 'turn'].dropna()
            turns_post = df.loc[event_idx:post_end, 'turn'].dropna()
            turn_pre = float(turns_pre.mean()) if len(turns_pre) > 0 else None
            turn_post = float(turns_post.mean()) if len(turns_post) > 0 else None

        # 超额收益（如果有基准）
        excess = None
        if self.benchmark_df is not None and 'close' in self.benchmark_df.columns:
            bm = self.benchmark_df[self.benchmark_df['date'] <= self.asof_date].copy()
            if len(bm) > event_idx:
                bm_pre = float(bm.iloc[pre_start]['close']) if pre_start < len(bm) else None
                bm_post = float(bm.iloc[min(post_end, len(bm) - 1)]['close']) if post_end < len(bm) else None
                bm_event = float(bm.iloc[min(event_idx, len(bm) - 1)]['close'])
                if bm_pre and bm_event and bm_post:
                    bm_return = bm_post / bm_pre - 1
                    stock_return = close_post / close_pre - 1 if close_pre > 0 else 0
                    excess = stock_return - bm_return

        summary = [
            f"【{event_label}】{event_date}",
            f"  事件前{pre_days}日涨跌: {_pct_signed(pre_return)}",
            f"  事件后{post_days}日涨跌: {_pct_signed(post_return)}",
        ]
        if turn_pre is not None and turn_post is not None:
            turn_chg = (turn_post / turn_pre - 1) * 100 if turn_pre > 0 else 0
            summary.append(f"  换手率变化: {turn_chg:+.0f}% (前{turn_pre:.2f}% → 后{turn_post:.2f}%)")
        if excess is not None:
            summary.append(f"  超额收益: {excess:+.1%}")

        return {
            'data': {
                'event_date': event_date,
                'event_label': event_label,
                'pre_return': pre_return,
                'post_return': post_return,
                'turn_pre': turn_pre,
                'turn_post': turn_post,
                'excess_return': excess,
            },
            'summary': summary,
            'caveats': ['超额收益基于沪深300，非精确归因'],
        }

    # ── 3. 行为质量 ──────────────────────────────────────────

    def analyze_behavior_quality(self, lookback: int = 60) -> Dict[str, Any]:
        """
        近期涨跌的行为质量：
        - 放量上涨 vs 缩量脉冲
        - 涨幅是否依赖高换手
        - 量价背离信号
        """
        df = self.df.tail(lookback).copy()
        if len(df) < 20 or 'close' not in df.columns:
            return {'data': {}, 'summary': ['数据不足以评估行为质量'], 'caveats': []}

        # 收益率
        total_return = float(df['close'].iloc[-1] / df['close'].iloc[0] - 1)

        # 上涨日 vs 下跌日的成交量对比
        df['ret'] = df['close'].pct_change()
        up_days = df[df['ret'] > 0]
        down_days = df[df['ret'] < 0]

        vol_field = 'volume' if 'volume' in df.columns else 'amount'
        up_vol = float(up_days[vol_field].mean()) if len(up_days) > 0 and vol_field in df.columns else None
        down_vol = float(down_days[vol_field].mean()) if len(down_days) > 0 and vol_field in df.columns else None

        # 量价质量评分
        vol_price_quality = None
        if up_vol and down_vol and down_vol > 0:
            ratio = up_vol / down_vol
            if total_return > 0.05:
                # 上涨行情：上涨日放量 > 下跌日缩量 = 健康
                vol_price_quality = '健康' if ratio > 1.2 else '一般' if ratio > 0.9 else '量价背离'
            elif total_return < -0.05:
                # 下跌行情
                vol_price_quality = '恐慌出逃' if ratio < 0.8 else '有序回调' if ratio < 1.1 else '抄底分歧'
            else:
                vol_price_quality = '震荡整理'

        # 换手率集中度
        turn_stats = {}
        if 'turn' in df.columns:
            turn_series = df['turn'].dropna()
            if len(turn_series) > 0:
                turn_stats = {
                    'avg_turn': float(turn_series.mean()),
                    'max_turn': float(turn_series.max()),
                    'turn_std': float(turn_series.std()),
                }
                # 高换手依赖
                high_turn_days = (turn_series > turn_series.quantile(0.8)).sum()
                turn_stats['high_turn_days_ratio'] = float(high_turn_days / len(turn_series))

        # 连续涨跌统计
        streak = _compute_streak(df['ret'].dropna().values)

        summary = [
            f"近{lookback}日涨跌: {total_return:+.1%}",
            f"量价质量: {vol_price_quality or '未知'}",
        ]
        if up_vol and down_vol:
            summary.append(f"  上涨日均量/下跌日均量: {up_vol/down_vol:.2f}")
        if turn_stats:
            summary.append(f"  平均换手率: {turn_stats.get('avg_turn', 0):.2f}%")
        if streak:
            summary.append(f"  最长连涨: {streak.get('max_up_streak', 0)}日 | 最长连跌: {streak.get('max_down_streak', 0)}日")

        return {
            'data': {
                'total_return': total_return,
                'vol_price_quality': vol_price_quality,
                'up_vol_ratio': up_vol / down_vol if up_vol and down_vol and down_vol > 0 else None,
                **turn_stats,
                **streak,
            },
            'summary': summary,
            'caveats': ['量价分析为统计观察，非因果推断'],
        }

    # ── 4. 预期 vs 兑现 ──────────────────────────────────────

    def analyze_expectation_gap(self, lookback_days: int = 120) -> Dict[str, Any]:
        """
        价格提前反映了多少预期：
        - 近 N 日累计涨幅 vs 盈利变化
        - 估值扩张是否已透支增长
        """
        if len(self.df) < lookback_days or 'close' not in self.df.columns:
            return {'data': {}, 'summary': ['数据不足'], 'caveats': []}

        df = self.df.tail(lookback_days)
        price_return = float(df['close'].iloc[-1] / df['close'].iloc[0] - 1)

        # 盈利变化（用 YOYNI 代理）
        earnings_chg = None
        if 'YOYNI' in self.df.columns:
            yoy_series = self.df['YOYNI'].dropna()
            if len(yoy_series) >= 2:
                earnings_chg = float(yoy_series.iloc[-1])

        # PE 变化
        pe_chg = None
        if 'peTTM' in df.columns:
            pe_start = df['peTTM'].dropna()
            if len(pe_start) >= 2:
                pe_chg = float(pe_start.iloc[-1] / pe_start.iloc[0] - 1)

        summary = []
        summary.append(f"近{lookback_days}日价格涨跌: {price_return:+.1%}")
        if pe_chg is not None:
            summary.append(f"同期PE变化: {pe_chg:+.1%} ({'估值扩张驱动' if pe_chg > 0.1 else '盈利驱动' if pe_chg < -0.05 else '混合'})")
        if earnings_chg is not None:
            summary.append(f"最新盈利增速: {earnings_chg:.1f}%")
            if price_return > 0.3 and (earnings_chg is None or earnings_chg < 30):
                summary.append("⚠️ 价格涨幅可能已透支盈利预期")
            elif price_return < -0.2 and earnings_chg and earnings_chg > 20:
                summary.append("⚠️ 价格跌幅与盈利增速背离，可能存在其他压力")

        return {
            'data': {
                'price_return': price_return,
                'pe_change': pe_chg,
                'earnings_change': earnings_chg,
                'lookback_days': lookback_days,
            },
            'summary': summary,
            'caveats': ['盈利增速为报表口径，可能包含非经常性损益'],
        }

    # ── 格式化 ────────────────────────────────────────────────

    def _format_one(self, key: str, result: Dict) -> str:
        title_map = {
            'pricing_position': '定价位置',
            'event_reaction': '事件反应',
            'behavior_quality': '行为质量',
            'expectation_gap': '预期 vs 兑现',
        }
        lines = [f"### {title_map.get(key, key)}"]
        for s in result.get('summary', []):
            lines.append(f"- {s}")
        caveats = result.get('caveats', [])
        if caveats:
            lines.append(f"  ⚠️ {'; '.join(caveats)}")
        return '\n'.join(lines)


# ── 辅助函数 ──────────────────────────────────────────────────

def _pct(v) -> str:
    if v is None:
        return 'N/A'
    return f"{v:.0%}"


def _pct_signed(v) -> str:
    if v is None:
        return 'N/A'
    return f"{v:+.1%}"


def _compute_streak(returns: np.ndarray) -> Dict[str, int]:
    """计算最长连涨/连跌天数"""
    if len(returns) == 0:
        return {}
    max_up = max_down = 0
    cur_up = cur_down = 0
    for r in returns:
        if r > 0:
            cur_up += 1
            cur_down = 0
        elif r < 0:
            cur_down += 1
            cur_up = 0
        else:
            cur_up = cur_down = 0
        max_up = max(max_up, cur_up)
        max_down = max(max_down, cur_down)
    return {'max_up_streak': max_up, 'max_down_streak': max_down}
