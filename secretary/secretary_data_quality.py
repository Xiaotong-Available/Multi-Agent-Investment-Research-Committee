"""
Data Quality Gatekeeper — 数据质量守门员

职责：
  在秘书团计算指标之前，对原始 panel 数据进行系统性校验：
    1. 零值/NaN 连续段检测 → 字段可能缺失或停报
    2. 突变/断点检测      → 并表/重组/剥离导致数据跳变
    3. 口径一致性校验      → 累计值 vs 单季值、百分比 vs 小数
    4. 交叉字段矛盾        → 净利润 vs ROE、资产负债率 vs 流动比率
    5. 数值合理性范围       → ROE=0.02% 是否合理、负债率=0 是否真实

输出：
  quality_alerts: List[Dict]  — 每条包含 severity/field/description/recommendation
  suspended_fields: Set[str]  — 建议暂停使用的字段
  quality_text: str           — 供专家阅读的质量报告

原则：不修改数据，只标注问题。让下游（秘书/专家）决定是否使用。
"""
import logging
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Set, Optional, Tuple

logger = logging.getLogger(__name__)


# ── 合理性范围定义 ────────────────────────────────────────────
# {field: (min_normal, max_normal, unit_desc)}
FIELD_RANGES = {
    'roeAvg':         (-50, 50,   '% (百分比)'),
    'gpMargin':       (0, 100,    '% (百分比)'),
    'npMargin':       (-200, 100, '% (百分比)'),
    'leverage':       (0.01, 0.99, '比率 (0~1)'),
    'liabilityToAsset': (0.01, 0.99, '比率 (0~1)'),
    'currentRatio':   (0.1, 30,   '倍'),
    'quickRatio':     (0.05, 25,  '倍'),
    'cashRatio':      (0, 20,     '倍'),
    'peTTM':          (-2000, 2000, '倍'),
    'pbMRQ':          (0, 200,    '倍'),
    'YOYNI':          (-100, 5000, '% (百分比)'),
    'YOYPNI':         (-100, 5000, '% (百分比)'),
    'turn':           (0, 80,     '% (百分比)'),
    'cfo_quality':    (-10, 20,   'CFO/NP 比率'),
    'netProfit':      (None, None, '元'),  # 无固定范围，用断点检测
    'MBRevenue':      (None, None, '元'),
}

# ── 断点检测阈值 ────────────────────────────────────────────
BREAKPOINT_THRESHOLD = 3.0   # 季度间变化超过3倍标准差视为断点
ZERO_RUN_MIN_LENGTH = 3      # 连续3个零值视为异常
NAN_CONCENTRATION_LIMIT = 0.5  # 超过50% NaN视为数据缺失


class DataQualityGatekeeper:
    """
    数据质量守门员。

    在所有秘书计算之前运行，生成质量报告和暂停建议。

    用法：
        gk = DataQualityGatekeeper(panel_df, asof_date)
        report = gk.run_full_check()
        # report = {
        #     'alerts': [...],
        #     'suspended_fields': {'leverage', ...},
        #     'quality_text': '...',
        #     'field_status': {'leverage': 'suspended', 'roeAvg': 'warning', ...}
        # }
    """

    def __init__(self, panel_df: pd.DataFrame, asof_date, code: str = ''):
        self.panel_df = panel_df
        self.asof_date = pd.Timestamp(str(asof_date)[:10])
        self.code = code
        self.df = panel_df[panel_df['date'] <= self.asof_date].copy()

        # 按季度采样
        if not self.df.empty:
            tmp = self.df.copy()
            tmp['_q'] = pd.to_datetime(tmp['date']).dt.to_period('Q')
            self._quarterly = tmp.groupby('_q').last().reset_index(drop=True)
        else:
            self._quarterly = pd.DataFrame()

        self.alerts: List[Dict[str, Any]] = []
        self.suspended_fields: Set[str] = set()

    def run_full_check(self) -> Dict[str, Any]:
        """执行全部质量检查，返回综合报告"""
        self.alerts = []
        self.suspended_fields = set()

        self._check_zero_runs()
        self._check_nan_concentration()
        self._check_value_ranges()
        self._check_breakpoints()
        self._check_cross_field_consistency()
        self._check_caliber_issues()

        # 按严重性排序
        severity_order = {'critical': 0, 'warning': 1, 'info': 2}
        self.alerts.sort(key=lambda a: severity_order.get(a.get('severity', 'info'), 9))

        # 生成字段状态映射
        field_status = {}
        for a in self.alerts:
            field = a.get('field', '')
            if not field:
                continue
            sev = a.get('severity', 'info')
            if field in self.suspended_fields:
                field_status[field] = 'suspended'
            elif sev == 'critical':
                field_status[field] = 'critical'
            elif sev == 'warning' and field_status.get(field) not in ('critical', 'suspended'):
                field_status[field] = 'warning'

        quality_text = self._format_report()

        logger.info(
            f"[DataQuality] {self.code}: {len(self.alerts)} alerts, "
            f"{len(self.suspended_fields)} suspended fields"
        )

        return {
            'alerts': self.alerts,
            'suspended_fields': self.suspended_fields,
            'field_status': field_status,
            'quality_text': quality_text,
        }

    # ══════════════════════════════════════════════════════════
    # 检查项
    # ══════════════════════════════════════════════════════════

    def _check_zero_runs(self):
        """检测连续零值段（如 leverage 连续为 0）"""
        financial_fields = [
            'leverage', 'liabilityToAsset', 'currentRatio', 'quickRatio',
            'cashRatio', 'roeAvg', 'gpMargin', 'npMargin',
        ]
        for field in financial_fields:
            if field not in self._quarterly.columns:
                continue
            series = self._quarterly[field].tail(12)
            vals = series.tolist()

            # 找连续零值段
            zero_run = 0
            max_zero_run = 0
            for v in vals:
                if pd.notna(v) and abs(float(v)) < 1e-10:
                    zero_run += 1
                    max_zero_run = max(max_zero_run, zero_run)
                else:
                    zero_run = 0

            # 尾部零值（最近的连续零值）
            tail_zeros = 0
            for v in reversed(vals):
                if pd.notna(v) and abs(float(v)) < 1e-10:
                    tail_zeros += 1
                else:
                    break

            if tail_zeros >= ZERO_RUN_MIN_LENGTH:
                self.alerts.append({
                    'severity': 'critical',
                    'field': field,
                    'check': 'zero_run',
                    'description': (
                        f'{field} 最近 {tail_zeros} 个季度为 0.00 — '
                        f'可能是数据源停更、字段口径变更或并表/重组导致。'
                        f'该指标当前不可信。'
                    ),
                    'recommendation': 'suspend',
                    'detail': {
                        'tail_zeros': tail_zeros,
                        'recent_values': [float(v) if pd.notna(v) else None for v in vals[-8:]],
                    },
                })
                self.suspended_fields.add(field)

    def _check_nan_concentration(self):
        """检测NaN浓度过高的字段"""
        for field in self._quarterly.columns:
            if field in ('date', 'code', '_q'):
                continue
            recent = self._quarterly[field].tail(8)
            if len(recent) == 0:
                continue
            nan_ratio = recent.isna().mean()
            if nan_ratio >= NAN_CONCENTRATION_LIMIT:
                self.alerts.append({
                    'severity': 'warning',
                    'field': field,
                    'check': 'nan_concentration',
                    'description': (
                        f'{field} 最近8季中 {nan_ratio:.0%} 为空值 — '
                        f'数据严重不完整，趋势分析不可靠。'
                    ),
                    'recommendation': 'caveat',
                })

    def _check_value_ranges(self):
        """检测数值是否在合理范围内"""
        for field, (lo, hi, unit) in FIELD_RANGES.items():
            if field not in self._quarterly.columns:
                continue
            recent = self._quarterly[field].tail(8).dropna()
            if recent.empty:
                continue

            latest = float(recent.iloc[-1])

            # 检查范围
            if lo is not None and latest < lo:
                if field == 'leverage' and latest < 0.01:
                    # 特殊处理：负债率极低可能是真实的（如初创公司），但也可能是字段问题
                    self.alerts.append({
                        'severity': 'critical',
                        'field': field,
                        'check': 'out_of_range',
                        'description': (
                            f'{field} = {latest:.4f}，单位应为 {unit}。'
                            f'负债率接近0极为罕见（除非无债经营），'
                            f'更可能是字段缺失或口径变更。请交叉验证。'
                        ),
                        'recommendation': 'suspend',
                    })
                    self.suspended_fields.add(field)
                else:
                    self.alerts.append({
                        'severity': 'warning',
                        'field': field,
                        'check': 'out_of_range',
                        'description': f'{field} = {latest:.4f}，低于正常范围下限 {lo} ({unit})',
                        'recommendation': 'caveat',
                    })

            if hi is not None and latest > hi:
                self.alerts.append({
                    'severity': 'warning',
                    'field': field,
                    'check': 'out_of_range',
                    'description': f'{field} = {latest:.4f}，高于正常范围上限 {hi} ({unit})',
                    'recommendation': 'caveat',
                })

            # 检查ROE量级：如果ROE在0~1之间，可能是小数而非百分比
            if field == 'roeAvg':
                nonzero = recent[recent.abs() > 0]
                if not nonzero.empty and nonzero.abs().max() < 1.0:
                    self.alerts.append({
                        'severity': 'critical',
                        'field': 'roeAvg',
                        'check': 'unit_mismatch',
                        'description': (
                            f'ROE 最近8季全部在 -1%~1% 之间（最大 {nonzero.abs().max():.4f}），'
                            f'可能是小数形式而非百分比形式。如果 0.04 表示 4%，'
                            f'则系统显示"0.04%"是口径错误。'
                            f'该指标需要确认单位后方可使用。'
                        ),
                        'recommendation': 'suspend',
                        'detail': {
                            'values': [float(v) for v in nonzero.tolist()[:8]],
                            'likely_unit': 'ratio_not_percent',
                        },
                    })
                    self.suspended_fields.add('roeAvg')

    def _check_breakpoints(self):
        """检测因并表/重组/剥离导致的数据断点"""
        # 检查营收和净利润的季度跳变
        for field in ['MBRevenue', 'netProfit', 'totalAssets', 'totalLiability']:
            if field not in self._quarterly.columns:
                continue
            series = self._quarterly[field].tail(12).dropna()
            if len(series) < 4:
                continue

            values = series.values.astype(float)
            # 计算相邻季度变化率
            pct_changes = []
            for i in range(1, len(values)):
                if abs(values[i-1]) > 1e-6:
                    pct_changes.append(values[i] / values[i-1] - 1)

            if not pct_changes:
                continue

            pct_arr = np.array(pct_changes)
            mean_chg = np.mean(pct_arr)
            std_chg = np.std(pct_arr) if len(pct_arr) > 2 else abs(mean_chg) + 0.1

            # 找极端跳变
            for i, chg in enumerate(pct_changes):
                if std_chg > 0 and abs(chg - mean_chg) > BREAKPOINT_THRESHOLD * std_chg:
                    quarter_idx = len(values) - len(pct_changes) + i
                    self.alerts.append({
                        'severity': 'warning',
                        'field': field,
                        'check': 'breakpoint',
                        'description': (
                            f'{field} 在第 {quarter_idx+1} 季出现异常跳变 '
                            f'({chg:+.0%})，可能因并表/重组/剥离/一次性事项。'
                            f'该断点前后的趋势分析可能失真。'
                        ),
                        'recommendation': 'caveat',
                        'detail': {
                            'change_pct': float(chg),
                            'threshold': float(BREAKPOINT_THRESHOLD * std_chg),
                        },
                    })

    def _check_cross_field_consistency(self):
        """交叉字段一致性检查"""
        if self._quarterly.empty:
            return

        latest = self._quarterly.iloc[-1]

        # 1. 净利润 vs ROE 一致性
        net_profit = latest.get('netProfit')
        roe = latest.get('roeAvg')
        if pd.notna(net_profit) and pd.notna(roe):
            # 如果净利润是亿级别，但ROE<1%，很可能ROE单位有问题
            if abs(float(net_profit)) > 1e8 and abs(float(roe)) < 1.0:
                self.alerts.append({
                    'severity': 'critical',
                    'field': 'roeAvg',
                    'check': 'cross_field_mismatch',
                    'description': (
                        f'净利润 = {float(net_profit)/1e8:.2f}亿，但 ROE = {float(roe):.4f}%。'
                        f'对于亿级利润的公司，ROE<1% 极不合理。'
                        f'ROE 数值很可能是小数形式（0.04 = 4%），系统误读为百分比。'
                    ),
                    'recommendation': 'suspend',
                })
                self.suspended_fields.add('roeAvg')

        # 2. 资产负债率 vs 流动比率一致性
        lev = latest.get('leverage')
        cr = latest.get('currentRatio')
        if pd.notna(lev) and pd.notna(cr):
            lev_f = float(lev)
            cr_f = float(cr)
            # 负债率=0 但流动比率不是无穷大 → 矛盾
            if lev_f < 0.01 and 0 < cr_f < 100:
                self.alerts.append({
                    'severity': 'critical',
                    'field': 'leverage',
                    'check': 'cross_field_mismatch',
                    'description': (
                        f'资产负债率 = {lev_f:.4f}（接近0），但流动比率 = {cr_f:.2f}（有限值）。'
                        f'如果真的没有负债，流动比率应极大。'
                        f'更可能是 leverage 字段停更或口径变更。'
                    ),
                    'recommendation': 'suspend',
                })
                self.suspended_fields.add('leverage')

        # 3. 扣非增速 vs 报表增速大幅背离（非经常性损益扰动）
        yoy_ni = latest.get('YOYNI')
        yoy_pni = latest.get('YOYPNI')
        if pd.notna(yoy_ni) and pd.notna(yoy_pni):
            gap = abs(float(yoy_ni) - float(yoy_pni))
            if gap > 50:  # 差距超过50个百分点
                self.alerts.append({
                    'severity': 'warning',
                    'field': 'YOYNI',
                    'check': 'nonrecurring_distortion',
                    'description': (
                        f'报表净利增速 = {float(yoy_ni):.1f}%，扣非净利增速 = {float(yoy_pni):.1f}%，'
                        f'差距 {gap:.0f}pp。'
                        f'存在大额非经常性损益（如负商誉、资产处置、政府补贴），'
                        f'TTM PE 可能严重失真。'
                    ),
                    'recommendation': 'caveat',
                    'detail': {
                        'yoy_ni': float(yoy_ni),
                        'yoy_pni': float(yoy_pni),
                        'gap_pp': float(gap),
                    },
                })

    def _check_caliber_issues(self):
        """口径问题检测：累计值/单季、并表前后"""
        if self._quarterly.empty or len(self._quarterly) < 4:
            return

        # 检查季度净利润是否为累计值（Q1, Q2累计, Q3累计, Q4年报）
        # 如果 Q2 净利润 > Q1 净利润 且 Q3 > Q2，可能是累计值
        if 'netProfit' in self._quarterly.columns:
            recent4 = self._quarterly['netProfit'].tail(4).tolist()
            recent4_clean = [float(v) for v in recent4 if pd.notna(v) and float(v) > 0]
            if len(recent4_clean) == 4:
                # 检查是否严格递增（累计值特征）
                if (recent4_clean[0] < recent4_clean[1] < recent4_clean[2] < recent4_clean[3]):
                    ratio = recent4_clean[3] / recent4_clean[0] if recent4_clean[0] > 0 else 0
                    if ratio > 3:  # Q4 是 Q1 的3倍以上 → 很可能是累计值
                        self.alerts.append({
                            'severity': 'warning',
                            'field': 'netProfit',
                            'check': 'cumulative_vs_single',
                            'description': (
                                f'近4季净利润严格递增（{recent4_clean[0]/1e8:.2f}亿 → '
                                f'{recent4_clean[3]/1e8:.2f}亿），Q4/Q1 = {ratio:.1f}x。'
                                f'大概率为累计口径而非单季口径。'
                                f'基于此计算的增速/CAGR 需注意同口径对比。'
                            ),
                            'recommendation': 'caveat',
                        })

        # 检查是否存在并表断点（总资产突然翻倍）
        if 'totalAssets' in self._quarterly.columns:
            assets = self._quarterly['totalAssets'].tail(8).dropna()
            if len(assets) >= 4:
                vals = assets.values.astype(float)
                for i in range(1, len(vals)):
                    if vals[i-1] > 0:
                        chg = vals[i] / vals[i-1] - 1
                        if chg > 0.5:  # 单季总资产增长50%以上
                            self.alerts.append({
                                'severity': 'warning',
                                'field': 'totalAssets',
                                'check': 'merger_breakpoint',
                                'description': (
                                    f'总资产在季度间增长 {chg:.0%}，疑似并表事件。'
                                    f'并表前后的 ROE、净利率、增速等指标不具连续可比性。'
                                    f'建议将并表前后分段分析。'
                                ),
                                'recommendation': 'caveat',
                            })
                            break  # 只报一次

    # ══════════════════════════════════════════════════════════
    # 自动修复
    # ══════════════════════════════════════════════════════════

    def auto_repair(self, panel_df: pd.DataFrame) -> tuple:
        """
        根据质量检查结果，自动修复 panel_df 中可修复的问题。

        修复策略（保守原则：只修高置信度的口径问题）：
          1. ROE 小数→百分比：检测到 |ROE| < 1 全覆盖 → ×100
          2. leverage 停更重算：leverage=0 但有 totalLiability/totalAssets → 重算
          3. gpMargin/npMargin 小数→百分比：同 ROE 逻辑

        Returns:
            (repaired_df, repair_log)
            repair_log: List[Dict] 记录每次修复
        """
        df = panel_df.copy()
        repair_log: List[Dict[str, Any]] = []

        # ── 1. ROE 小数→百分比 ────────────────────────────────
        if 'roeAvg' in df.columns:
            roe_alerts = [a for a in self.alerts
                         if a.get('field') == 'roeAvg'
                         and a.get('check') in ('unit_mismatch', 'cross_field_mismatch')]
            if roe_alerts:
                # 确认：最近8季全部 |ROE| < 1
                recent_roe = self._quarterly['roeAvg'].tail(8).dropna()
                if not recent_roe.empty and recent_roe.abs().max() < 1.0:
                    old_vals = df['roeAvg'].dropna().tail(4).tolist()
                    df['roeAvg'] = df['roeAvg'] * 100
                    # 同步修复季度表
                    if 'roeAvg' in self._quarterly.columns:
                        self._quarterly['roeAvg'] = self._quarterly['roeAvg'] * 100
                    new_vals = df['roeAvg'].dropna().tail(4).tolist()
                    repair_log.append({
                        'field': 'roeAvg',
                        'action': 'multiply_100',
                        'reason': 'ROE 疑似小数形式（0.04→4%），已乘以100修正',
                        'sample_before': [f'{v:.4f}' for v in old_vals[-4:]],
                        'sample_after': [f'{v:.2f}%' for v in new_vals[-4:]],
                    })
                    # 从暂停列表中移除（已修复）
                    self.suspended_fields.discard('roeAvg')
                    logger.info(f"[DataQuality] AUTO-REPAIR: roeAvg ×100 (小数→百分比)")

        # ── 2. leverage 重算 ──────────────────────────────────
        if 'leverage' in self.suspended_fields:
            can_recompute = (
                'totalLiability' in df.columns and 'totalAssets' in df.columns
            )
            if not can_recompute:
                # 回退：用 liabilityToAsset 字段
                can_recompute = 'liabilityToAsset' in df.columns
                if can_recompute:
                    lat = df['liabilityToAsset'].dropna()
                    if lat.empty or lat.tail(4).abs().max() < 0.001:
                        can_recompute = False

            if can_recompute and 'totalLiability' in df.columns:
                old_vals = df['leverage'].dropna().tail(4).tolist()
                # 重新计算 leverage = totalLiability / totalAssets
                mask = (df['totalAssets'].notna()) & (df['totalAssets'].abs() > 1e-6)
                df.loc[mask, 'leverage'] = (
                    df.loc[mask, 'totalLiability'] / df.loc[mask, 'totalAssets']
                )
                # 同步修复季度表
                if not self._quarterly.empty:
                    q_mask = (
                        (self._quarterly['totalAssets'].notna())
                        & (self._quarterly['totalAssets'].abs() > 1e-6)
                    ) if 'totalAssets' in self._quarterly.columns else pd.Series(False, index=self._quarterly.index)
                    if q_mask.any():
                        self._quarterly.loc[q_mask, 'leverage'] = (
                            self._quarterly.loc[q_mask, 'totalLiability']
                            / self._quarterly.loc[q_mask, 'totalAssets']
                        )
                new_vals = df['leverage'].dropna().tail(4).tolist()
                # 检查修复后是否合理
                if new_vals and 0.01 < new_vals[-1] < 0.99:
                    self.suspended_fields.discard('leverage')
                    repair_log.append({
                        'field': 'leverage',
                        'action': 'recompute_from_raw',
                        'reason': 'leverage 字段停更，从 totalLiability/totalAssets 重新计算',
                        'sample_before': [f'{v:.4f}' for v in old_vals[-4:]],
                        'sample_after': [f'{v:.2%}' for v in new_vals[-4:]],
                    })
                    logger.info(
                        f"[DataQuality] AUTO-REPAIR: leverage recomputed "
                        f"(latest={new_vals[-1]:.2%})"
                    )
                else:
                    logger.info(
                        f"[DataQuality] leverage recompute failed "
                        f"(result={new_vals[-1] if new_vals else 'empty'}), keeping suspended"
                    )

        # ── 3. gpMargin / npMargin 小数→百分比 ───────────────
        for field in ['gpMargin', 'npMargin']:
            if field not in df.columns:
                continue
            margin_alerts = [a for a in self.alerts
                            if a.get('field') == field
                            and a.get('check') == 'unit_mismatch']
            if not margin_alerts:
                # 主动检测：如果最近数据全部 < 1，可能也是小数形式
                recent = self._quarterly[field].tail(8).dropna() if field in self._quarterly.columns else pd.Series()
                if not recent.empty and recent.abs().max() < 1.0 and recent.abs().max() > 0.001:
                    margin_alerts = [{'field': field, 'check': 'unit_mismatch'}]

            if margin_alerts:
                recent = self._quarterly[field].tail(8).dropna() if field in self._quarterly.columns else pd.Series()
                if not recent.empty and recent.abs().max() < 1.0:
                    old_vals = df[field].dropna().tail(4).tolist()
                    df[field] = df[field] * 100
                    if field in self._quarterly.columns:
                        self._quarterly[field] = self._quarterly[field] * 100
                    new_vals = df[field].dropna().tail(4).tolist()
                    repair_log.append({
                        'field': field,
                        'action': 'multiply_100',
                        'reason': f'{field} 疑似小数形式，已乘以100修正',
                        'sample_before': [f'{v:.4f}' for v in old_vals[-4:]],
                        'sample_after': [f'{v:.2f}%' for v in new_vals[-4:]],
                    })
                    self.suspended_fields.discard(field)
                    logger.info(f"[DataQuality] AUTO-REPAIR: {field} ×100")

        # ── 更新报告 ─────────────────────────────────────────
        if repair_log:
            # 重新生成报告文本
            self._repair_log = repair_log
            logger.info(
                f"[DataQuality] Auto-repaired {len(repair_log)} fields: "
                f"{[r['field'] for r in repair_log]}"
            )

        return df, repair_log

    def format_repair_report(self, repair_log: List[Dict] = None) -> str:
        """格式化修复报告"""
        log = repair_log or getattr(self, '_repair_log', [])
        if not log:
            return ''

        lines = ['## 🔧 数据自动修复报告', '']
        for r in log:
            lines.append(f"### {r['field']}")
            lines.append(f"- **操作**: {r['reason']}")
            if r.get('sample_before'):
                lines.append(f"- **修复前**: {', '.join(r['sample_before'])}")
            if r.get('sample_after'):
                lines.append(f"- **修复后**: {', '.join(r['sample_after'])}")
            lines.append('')

        lines.append('> 以上修复基于交叉验证自动执行，修复后数据从暂停名单中恢复。')
        return '\n'.join(lines)

    # ══════════════════════════════════════════════════════════
    # 格式化输出
    # ══════════════════════════════════════════════════════════

    def _format_report(self) -> str:
        """生成供专家阅读的质量报告"""
        if not self.alerts:
            return ""

        lines = ["## ⚠️ 数据质量警报（守门员报告）", ""]

        # 先输出 critical / suspended
        critical = [a for a in self.alerts if a['severity'] == 'critical']
        warnings = [a for a in self.alerts if a['severity'] == 'warning']

        if self.suspended_fields:
            lines.append(f"**🚫 已暂停使用的指标**: {', '.join(sorted(self.suspended_fields))}")
            lines.append("以下指标因数据质量问题被暂停，秘书计算结果中这些字段标注为不可信：")
            lines.append("")

        if critical:
            lines.append("### 严重问题（可能导致分析失真）")
            for a in critical:
                lines.append(f"- **{a['field']}**: {a['description']}")
            lines.append("")

        if warnings:
            lines.append("### 需注意（可能影响判断）")
            for a in warnings:
                lines.append(f"- **{a['field']}**: {a['description']}")
            lines.append("")

        lines.append("**专家须知**: 上述异常指标的计算结果仅供参考，不应作为核心判断依据。")
        lines.append("如需使用，请先确认口径和数据源。")

        return '\n'.join(lines)
