"""
A股信号层 — ashare_signal_layer.py

为 ashare_market_expert 提供独立证据增量，而非仅做解释员。

数据能力:
  1. 股息率 / 分红率 — 从PDF或panel计算
  2. 风格标签 — 红利、中特估、周期、防守、成长
  3. 资金行为 — 简化版量价信号
  4. 事件催化 — 政策/煤价/电价/板块轮动标签
  5. 行业机制变量 — 度电毛利、燃料成本弹性等

输出格式:
  ashare_signals = {
      'dividend_signal': {...},
      'style_tags': [...],
      'capital_behavior': {...},
      'event_catalysts': [...],
      'industry_mechanism': {...},
  }
"""
import logging
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


class AShareSignalLayer:
    """
    A股独立信号计算层。

    使用方法:
        layer = AShareSignalLayer(panel_df, asof_date, code, pdf_fields, industry_context)
        signals = layer.compute_all()
        # signals 注入 evidence_pack['ashare_signals']
    """

    # ── 风格标签判定阈值 ────────────────────────────────────
    STYLE_THRESHOLDS = {
        'dividend': {
            'yield_min': 3.0,       # 股息率>3%
            'payout_min': 30.0,     # 分红率>30%
            'pe_max': 20.0,         # PE<20
        },
        'zhongtegu': {
            'is_soe': True,         # 央企/国企
            'pb_max': 1.5,          # PB<1.5
            'roe_min': 5.0,         # ROE>5%
        },
        'cyclical': {
            'yoy_ni_std_min': 30.0, # 净利增速标准差>30%
            'gp_margin_cv_min': 0.15,  # 毛利率变异系数>15%
        },
        'defensive': {
            'beta_max': 0.8,        # beta<0.8
            'vol_20d_max': 0.25,    # 20日年化波动率<25%
            'dividend_yield_min': 2.0,
        },
    }

    # ── 行业机制模板 ────────────────────────────────────────
    INDUSTRY_MECHANISMS = {
        'electric_power': {
            'profit_formula': '度电毛利 × 发电量 = 毛利润',
            'key_variables': ['煤电价差', '利用小时数', '容量电价', '新能源装机占比'],
            'sensitivity': {
                '煤价每降10元/吨': '度电成本约降0.4分/kWh',
                '利用小时每增100h': '发电量增约2-3%',
                '容量电价每增1分': '固定收入增约X亿',
            },
        },
        'banking': {
            'profit_formula': '净息差 × 生息资产 - 信用成本 = 净利润',
            'key_variables': ['净息差', '不良率', '拨备覆盖率', '信贷增速'],
            'sensitivity': {
                '净息差每降1bp': '净利润约降X%',
                '不良率每升10bp': '拨备计提增约X亿',
            },
        },
        'real_estate': {
            'profit_formula': '销售面积 × 均价 × 结算毛利率 = 毛利润',
            'key_variables': ['销售面积', '均价', '拿地成本', '去化率', '融资成本'],
            'sensitivity': {},
        },
        'coal': {
            'profit_formula': '(坑口价-开采成本) × 产量 = 毛利润',
            'key_variables': ['动力煤价', '产量', '运费', '长协比例'],
            'sensitivity': {
                '煤价每涨50元/吨': '吨煤毛利增约50元',
            },
        },
    }

    def __init__(
        self,
        panel_df: pd.DataFrame,
        asof_date,
        code: str,
        pdf_financial_fields: Optional[Dict] = None,
        industry_context: Optional[Dict] = None,
        company_info: Optional[Dict] = None,
    ):
        self.panel_df = panel_df
        self.asof = pd.Timestamp(str(asof_date)[:10])
        self.code = code
        self._pdf = pdf_financial_fields or {}
        self.industry_context = industry_context or {}
        self.company_info = company_info or {}

        # 截至分析日的数据
        self.df = panel_df[panel_df['date'] <= self.asof].copy()

    def compute_all(self) -> Dict[str, Any]:
        """计算所有A股信号并返回结构化结果"""
        signals = {}

        try:
            signals['dividend_signal'] = self._compute_dividend_signal()
        except Exception as e:
            logger.warning(f"[AShareSignal] dividend_signal failed: {e}")
            signals['dividend_signal'] = {}

        try:
            signals['style_tags'] = self._compute_style_tags()
        except Exception as e:
            logger.warning(f"[AShareSignal] style_tags failed: {e}")
            signals['style_tags'] = []

        try:
            signals['capital_behavior'] = self._compute_capital_behavior()
        except Exception as e:
            logger.warning(f"[AShareSignal] capital_behavior failed: {e}")
            signals['capital_behavior'] = {}

        try:
            signals['event_catalysts'] = self._compute_event_catalysts()
        except Exception as e:
            logger.warning(f"[AShareSignal] event_catalysts failed: {e}")
            signals['event_catalysts'] = []

        try:
            signals['industry_mechanism'] = self._compute_industry_mechanism()
        except Exception as e:
            logger.warning(f"[AShareSignal] industry_mechanism failed: {e}")
            signals['industry_mechanism'] = {}

        return signals

    def format_as_text(self, signals: Dict[str, Any]) -> str:
        """将信号格式化为专家可消费的文本（双子视图）"""
        style_text = self.format_style_view(signals)
        flow_text = self.format_flow_view(signals)

        parts = ["## 🔍 A股信号层（独立证据增量）", ""]
        if style_text:
            parts.append(style_text)
        if flow_text:
            parts.append(flow_text)

        if len(parts) <= 2:
            return ''
        return '\n'.join(parts)

    def format_style_view(self, signals: Dict[str, Any]) -> str:
        """
        AShareStyleView — 风格/政策/红利/主题维度。
        用于判断中期配置价值。
        """
        lines = ["### AShareStyleView（风格·政策·红利·主题）", ""]

        # 风格标签
        tags = signals.get('style_tags', [])
        if tags:
            lines.append("**风格定位**:")
            for tag in tags:
                label = tag.get('label', '?')
                conf = tag.get('confidence', 0)
                reason = tag.get('reason', '')
                impl = tag.get('implication', '')
                lines.append(f"- **{label}** (置信度{conf:.0%}): {reason}")
                if impl:
                    lines.append(f"  → 含义: {impl}")
            lines.append("")

        # 股息率信号
        div = signals.get('dividend_signal', {})
        if div:
            lines.append("**股息率/分红信号**:")
            if 'dividend_yield_pct' in div:
                lines.append(f"- 股息率: **{div['dividend_yield_pct']:.2f}%**")
            if 'payout_ratio_pct' in div:
                lines.append(f"- 分红率: {div['payout_ratio_pct']:.1f}%")
            if 'dividend_sustainability' in div:
                lines.append(f"- 分红可持续性: {div['dividend_sustainability']}")
            if 'dividend_growth_3y' in div:
                lines.append(f"- 3年分红增长趋势: {div['dividend_growth_3y']}")
            lines.append("")

        # 事件催化（政策/主题类）
        events = signals.get('event_catalysts', [])
        policy_events = [e for e in events if e.get('type') in ('电价政策', '央企改革', '利率政策', '红利配置', '新能源')]
        if policy_events:
            lines.append("**政策/主题催化**:")
            for ev in policy_events:
                lines.append(f"- [{ev.get('type', '?')}] {ev.get('description', '')}")
                if ev.get('monitoring'):
                    lines.append(f"  监测: {ev['monitoring']}")
            lines.append("")

        # 行业机制
        mech = signals.get('industry_mechanism', {})
        if mech:
            lines.append("**行业盈利机制**:")
            if 'profit_formula' in mech:
                lines.append(f"- 利润公式: {mech['profit_formula']}")
            if 'key_variables' in mech:
                lines.append(f"- 关键变量: {', '.join(mech['key_variables'])}")
            if 'current_position' in mech:
                lines.append(f"- 当前位置: {mech['current_position']}")
            lines.append("")

        # 初始推理（综合判断）
        style_reasoning = self._derive_style_reasoning(signals)
        if style_reasoning:
            lines.append(f"**StyleView 初始推理**: {style_reasoning}")
            lines.append("")

        if len(lines) <= 2:
            return ''
        return '\n'.join(lines)

    def format_flow_view(self, signals: Dict[str, Any]) -> str:
        """
        AShareFlowView — 资金/成交/拥挤度/板块轮动维度。
        用于判断短期交易价值。
        """
        lines = ["### AShareFlowView（资金·成交·拥挤度·轮动）", ""]

        # 资金行为
        cap = signals.get('capital_behavior', {})
        if cap:
            lines.append("**资金行为**:")
            if 'volume_trend' in cap:
                lines.append(f"- 量能趋势: {cap['volume_trend']}")
            if 'price_volume_divergence' in cap:
                lines.append(f"- 量价关系: {cap['price_volume_divergence']}")
            if 'turnover_percentile' in cap:
                pctl = cap['turnover_percentile']
                crowd_label = '拥挤' if pctl > 80 else '活跃' if pctl > 50 else '冷清'
                lines.append(f"- 换手率分位: {pctl:.0f}% ({crowd_label})")
            if 'ma_alignment' in cap:
                lines.append(f"- 均线排列: {cap['ma_alignment']}")
            lines.append("")

        # 市场类催化（煤价、量价相关）
        events = signals.get('event_catalysts', [])
        market_events = [e for e in events if e.get('type') in ('煤价',)]
        if market_events:
            lines.append("**市场/价格催化**:")
            for ev in market_events:
                lines.append(f"- [{ev.get('type', '?')}] {ev.get('description', '')}")
            lines.append("")

        # 初始推理（综合判断）
        flow_reasoning = self._derive_flow_reasoning(signals)
        if flow_reasoning:
            lines.append(f"**FlowView 初始推理**: {flow_reasoning}")
            lines.append("")

        if len(lines) <= 2:
            return ''
        return '\n'.join(lines)

    def _derive_style_reasoning(self, signals: Dict[str, Any]) -> str:
        """从 StyleView 数据推导初始判断"""
        parts = []
        tags = signals.get('style_tags', [])
        tag_labels = [t.get('label', '') for t in tags]

        if '红利' in tag_labels and '中特估' in tag_labels:
            parts.append('红利+中特估双重属性，政策顺风期配置价值突出')
        elif '红利' in tag_labels:
            parts.append('红利属性明确，适合防御型配置')
        elif '中特估' in tag_labels:
            parts.append('中特估逻辑驱动，关注政策催化节奏')

        div = signals.get('dividend_signal', {})
        dy = div.get('dividend_yield_pct', 0)
        if dy > 4:
            parts.append(f'股息率{dy:.1f}%高于无风险利率，具备绝对收益吸引力')
        elif dy > 3:
            parts.append(f'股息率{dy:.1f}%在红利阈值附近')

        mech = signals.get('industry_mechanism', {})
        pos = mech.get('current_position', '')
        if '高位' in pos:
            parts.append('行业盈利处于周期高位，注意均值回归风险')
        elif '低位' in pos:
            parts.append('行业盈利处于周期低位，存在边际改善空间')

        return '；'.join(parts) if parts else ''

    def _derive_flow_reasoning(self, signals: Dict[str, Any]) -> str:
        """从 FlowView 数据推导初始判断"""
        parts = []
        cap = signals.get('capital_behavior', {})

        ma = cap.get('ma_alignment', '')
        if '多头' in ma:
            parts.append('均线多头排列，技术面偏多')
        elif '空头' in ma:
            parts.append('均线空头排列，技术面偏空')

        pvd = cap.get('price_volume_divergence', '')
        if '顶背离' in pvd:
            parts.append('量价顶背离，短期需警惕回调')
        elif '健康上涨' in pvd:
            parts.append('量价配合良好')
        elif '抛压减弱' in pvd:
            parts.append('抛压减弱，可能接近底部')

        pctl = cap.get('turnover_percentile', 50)
        if pctl > 80:
            parts.append(f'换手率{pctl:.0f}%分位，交易拥挤')
        elif pctl < 20:
            parts.append(f'换手率{pctl:.0f}%分位，关注度极低')

        return '；'.join(parts) if parts else ''

    # ══════════════════════════════════════════════════════════
    # 信号计算方法
    # ══════════════════════════════════════════════════════════

    def _compute_dividend_signal(self) -> Dict[str, Any]:
        """计算股息率和分红可持续性"""
        result = {}

        close = self._latest('close')
        total_share = self._latest('totalShare')

        # 从PDF获取分红数据
        dps = self._pdf_val('dividend_per_share')
        total_div = self._pdf_val('total_dividend')
        np_val = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
        cfo = self._pdf_val('operating_cash_flow')

        # 股息率
        if dps and close and close > 0:
            result['dividend_yield_pct'] = dps / close * 100
            result['dps'] = dps
        elif total_div and total_share and total_share > 0 and close and close > 0:
            dps_calc = total_div / total_share
            result['dividend_yield_pct'] = dps_calc / close * 100
            result['dps'] = dps_calc

        # 分红率
        if total_div and np_val and np_val > 0:
            result['payout_ratio_pct'] = total_div / np_val * 100

        # 分红可持续性评估
        if cfo and total_div:
            cfo_coverage = cfo / total_div
            if cfo_coverage > 2.0:
                result['dividend_sustainability'] = '强（CFO覆盖分红>2x）'
            elif cfo_coverage > 1.2:
                result['dividend_sustainability'] = '中（CFO覆盖分红1.2-2x）'
            elif cfo_coverage > 0.8:
                result['dividend_sustainability'] = '弱（CFO勉强覆盖分红）'
            else:
                result['dividend_sustainability'] = '危险（CFO不足以覆盖分红）'
            result['cfo_dividend_coverage'] = round(cfo_coverage, 2)

        # 分红增长趋势（使用panel中的历史DPS如果有）
        if 'dividendPerShare' in self.df.columns:
            dps_series = self.df['dividendPerShare'].dropna().tail(12)
            if len(dps_series) >= 4:
                first_half = dps_series.iloc[:len(dps_series)//2].mean()
                second_half = dps_series.iloc[len(dps_series)//2:].mean()
                if first_half > 0:
                    growth = (second_half / first_half - 1) * 100
                    result['dividend_growth_3y'] = f"{'增长' if growth > 5 else '稳定' if growth > -5 else '下降'} ({growth:+.1f}%)"

        return result

    def _compute_style_tags(self) -> List[Dict]:
        """计算风格标签"""
        tags = []

        div_signal = self._compute_dividend_signal()
        pe = self._latest('peTTM')
        pb = self._latest('pbMRQ')
        roe = self._latest('roeAvg')

        # ── 红利风格 ──
        div_yield = div_signal.get('dividend_yield_pct', 0)
        payout = div_signal.get('payout_ratio_pct', 0)
        if div_yield >= self.STYLE_THRESHOLDS['dividend']['yield_min']:
            conf = min(1.0, div_yield / 5.0)  # 5%以上满置信
            tags.append({
                'label': '红利',
                'confidence': conf,
                'reason': f'股息率{div_yield:.2f}%，分红率{payout:.0f}%',
                'implication': '适合红利策略配置，防守属性强',
            })

        # ── 中特估 ──
        company_name = self.company_info.get('company_name', '')
        is_soe = any(kw in company_name for kw in ['集团', '国', '央', '中国', '华能', '大唐', '华电', '国电'])
        # 也可从股东信息判断
        if not is_soe:
            shareholders = self.company_info.get('top_shareholders', [])
            if shareholders:
                top1 = shareholders[0].get('name', '') if isinstance(shareholders[0], dict) else str(shareholders[0])
                is_soe = any(kw in top1 for kw in ['国资', '财政', '国有', 'SASAC', '中央'])

        if is_soe and pb and pb < self.STYLE_THRESHOLDS['zhongtegu']['pb_max']:
            conf = 0.7 if pb < 1.0 else 0.5
            if roe and roe > self.STYLE_THRESHOLDS['zhongtegu']['roe_min']:
                conf += 0.2
            tags.append({
                'label': '中特估',
                'confidence': min(1.0, conf),
                'reason': f'国/央企，PB={pb:.2f}x，{"ROE=" + f"{roe:.1f}%" if roe else ""}',
                'implication': '受益于央企估值重估政策，PB修复空间存在',
            })

        # ── 周期股 ──
        if 'YOYNI' in self.df.columns:
            yoy_series = self.df['YOYNI'].dropna().tail(12)
            if len(yoy_series) >= 4:
                yoy_std = yoy_series.std()
                if yoy_std > self.STYLE_THRESHOLDS['cyclical']['yoy_ni_std_min']:
                    tags.append({
                        'label': '周期',
                        'confidence': min(1.0, yoy_std / 60.0),
                        'reason': f'净利增速波动率{yoy_std:.1f}%，盈利周期性强',
                        'implication': '估值需用周期方法（如正常化PE），而非简单TTM',
                    })

        # ── 防守型 ──
        if 'close' in self.df.columns and len(self.df) >= 20:
            returns = self.df['close'].pct_change().tail(60)
            vol_annual = returns.std() * np.sqrt(252)
            if vol_annual < self.STYLE_THRESHOLDS['defensive']['vol_20d_max']:
                conf = 0.5
                if div_yield > 2.0:
                    conf += 0.3
                tags.append({
                    'label': '防守',
                    'confidence': min(1.0, conf),
                    'reason': f'年化波动率{vol_annual:.1%}，低波动特征',
                    'implication': '市场震荡期避风港，适合低风险偏好配置',
                })

        return tags

    def _compute_capital_behavior(self) -> Dict[str, Any]:
        """计算简化版资金行为信号"""
        result = {}

        if self.df.empty or 'close' not in self.df.columns:
            return result

        df = self.df.tail(120)  # 近半年数据

        # 量能趋势
        if 'volume' in df.columns:
            vol = df['volume'].dropna()
            if len(vol) >= 40:
                vol_20 = vol.tail(20).mean()
                vol_60 = vol.tail(60).mean()
                if vol_60 > 0:
                    vol_ratio = vol_20 / vol_60
                    if vol_ratio > 1.3:
                        result['volume_trend'] = f'放量（近20日均量/60日={vol_ratio:.2f}）'
                    elif vol_ratio < 0.7:
                        result['volume_trend'] = f'缩量（近20日均量/60日={vol_ratio:.2f}）'
                    else:
                        result['volume_trend'] = f'平稳（近20日均量/60日={vol_ratio:.2f}）'

        # 量价背离
        if 'close' in df.columns and 'volume' in df.columns:
            close_20 = df['close'].tail(20)
            vol_20 = df['volume'].tail(20)
            if len(close_20) >= 20 and len(vol_20) >= 20:
                price_change = (close_20.iloc[-1] / close_20.iloc[0] - 1)
                vol_change = (vol_20.mean() / df['volume'].tail(60).mean() - 1) if df['volume'].tail(60).mean() > 0 else 0
                if price_change > 0.05 and vol_change < -0.2:
                    result['price_volume_divergence'] = '价升量缩（顶背离风险）'
                elif price_change < -0.05 and vol_change < -0.2:
                    result['price_volume_divergence'] = '价跌量缩（抛压减弱）'
                elif price_change > 0.03 and vol_change > 0.2:
                    result['price_volume_divergence'] = '价升量增（健康上涨）'
                else:
                    result['price_volume_divergence'] = '无明显背离'

        # 换手率分位
        if 'turn' in df.columns:
            turn = df['turn'].dropna()
            if len(turn) >= 60:
                current_turn = turn.iloc[-1]
                percentile = (turn < current_turn).sum() / len(turn) * 100
                result['turnover_percentile'] = percentile

        # 均线排列
        if 'close' in df.columns and len(df) >= 60:
            close = df['close']
            ma5 = close.tail(5).mean()
            ma20 = close.tail(20).mean()
            ma60 = close.tail(60).mean()
            if ma5 > ma20 > ma60:
                result['ma_alignment'] = '多头排列（MA5>MA20>MA60）'
            elif ma5 < ma20 < ma60:
                result['ma_alignment'] = '空头排列（MA5<MA20<MA60）'
            else:
                result['ma_alignment'] = '震荡交织'

        return result

    def _compute_event_catalysts(self) -> List[Dict]:
        """识别潜在事件催化剂（基于行业和公司特征）"""
        catalysts = []

        # 从行业上下文推断
        industry = self.industry_context.get('industry', '')
        if not industry:
            industry = self.company_info.get('行业', '')

        # 电力行业催化剂
        if any(kw in industry for kw in ['电力', '发电', '能源']):
            catalysts.append({
                'type': '煤价',
                'description': '动力煤价格下行将直接改善火电毛利',
                'direction': 'positive_if_down',
                'monitoring': '关注秦皇岛5500大卡动力煤价格',
            })
            catalysts.append({
                'type': '电价政策',
                'description': '容量电价/市场化电价改革可能提供增量收入',
                'direction': 'positive_if_reform',
                'monitoring': '关注发改委电价政策文件',
            })
            catalysts.append({
                'type': '新能源',
                'description': '新能源装机增长提升长期盈利中枢和估值',
                'direction': 'positive',
                'monitoring': '关注公司新能源装机规划和投产进度',
            })

        # 银行催化剂
        elif any(kw in industry for kw in ['银行', '金融']):
            catalysts.append({
                'type': '利率政策',
                'description': 'LPR调整直接影响净息差',
                'direction': 'negative_if_cut',
                'monitoring': '关注MLF/LPR利率',
            })

        # 央企通用催化剂
        company_name = self.company_info.get('company_name', '')
        if any(kw in company_name for kw in ['中国', '国家', '大唐', '华能', '华电']):
            catalysts.append({
                'type': '央企改革',
                'description': '国企改革/中特估政策催化估值修复',
                'direction': 'positive',
                'monitoring': '关注国资委央企考核/分红政策',
            })

        # 红利策略催化
        div_signal = self._compute_dividend_signal()
        if div_signal.get('dividend_yield_pct', 0) > 4.0:
            catalysts.append({
                'type': '红利配置',
                'description': f'股息率{div_signal["dividend_yield_pct"]:.1f}%，市场震荡期吸引避险资金',
                'direction': 'positive_in_volatility',
                'monitoring': '关注市场波动率和机构持仓变化',
            })

        return catalysts

    def _compute_industry_mechanism(self) -> Dict[str, Any]:
        """识别行业并返回对应的盈利机制模板"""
        industry = self.industry_context.get('industry', '')
        if not industry:
            industry = self.company_info.get('行业', '')

        # 匹配行业模板
        if any(kw in industry for kw in ['电力', '发电', '能源', '电气']):
            mech = self.INDUSTRY_MECHANISMS['electric_power'].copy()
            # 补充当前位置判断
            gp = self._latest('gpMargin')
            if gp is not None:
                if gp > 20:
                    mech['current_position'] = f'毛利率{gp:.1f}%，处于周期高位'
                elif gp > 15:
                    mech['current_position'] = f'毛利率{gp:.1f}%，处于中位'
                else:
                    mech['current_position'] = f'毛利率{gp:.1f}%，处于周期低位'
            return mech

        elif any(kw in industry for kw in ['银行']):
            return self.INDUSTRY_MECHANISMS['banking'].copy()

        elif any(kw in industry for kw in ['房地产', '地产']):
            return self.INDUSTRY_MECHANISMS['real_estate'].copy()

        elif any(kw in industry for kw in ['煤炭', '采矿']):
            return self.INDUSTRY_MECHANISMS['coal'].copy()

        # 通用模板
        return {
            'profit_formula': '收入 × 净利率 = 净利润',
            'key_variables': ['收入增速', '毛利率', '费用率', '行业竞争格局'],
            'current_position': '需要更多行业信息来判断周期位置',
        }

    # ══════════════════════════════════════════════════════════
    # 工具方法
    # ══════════════════════════════════════════════════════════

    def _latest(self, field: str) -> Optional[float]:
        """获取最新值"""
        if field not in self.df.columns or self.df.empty:
            return None
        v = self.df[field].iloc[-1]
        return float(v) if pd.notna(v) else None

    def _pdf_val(self, field: str) -> Optional[float]:
        """从PDF字段获取值"""
        v = self._pdf.get(field)
        if v is None:
            return None
        try:
            return float(v)
        except (ValueError, TypeError):
            return None
