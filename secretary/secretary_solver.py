"""
Secretary Solver — 问题求解器

职责：
  将专家提出的自然语言问题转化为可执行的数据计算，
  并生成直接回答问题的文本（而非回显无关指标）。

核心原则：
  1. 必须回答问题本身，不能只返回现成指标
  2. 如果无法回答，明确说明缺什么数据/能力，而非返回不相关内容
  3. 能算的就算，算不出的标注"需要外部数据"
  4. 每个回答都附带口径说明和局限性

支持的求解模式：
  - forward_pe      : 基于预告/指引数据估算前瞻PE
  - organic_growth   : 剥离并表/一次性因素后的内生增速
  - merger_impact    : 并购前后关键指标对比
  - custom_ratio     : 自定义比率计算
  - trend_decompose  : 趋势分解（结构性 vs 一次性）
  - fallback         : 无法精确求解时的诚实回复
"""
import logging
import re
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger(__name__)


class SecretarySolver:
    """
    问题求解器：解析专家问题 → 匹配求解模式 → 计算 → 生成回答。

    用法：
        solver = SecretarySolver(panel_df, asof_date, code, industry_context)
        answer = solver.solve(question, task_type, params)
        # answer = {'summary': [...], 'data': {...}, 'answered': True/False, ...}
    """

    def __init__(
        self,
        panel_df: pd.DataFrame,
        asof_date,
        code: str = '',
        industry_context: Optional[Dict] = None,
        quality_report: Optional[Dict] = None,
        pdf_financial_fields: Optional[Dict] = None,
    ):
        self.panel_df = panel_df
        self.asof_date = pd.Timestamp(str(asof_date)[:10])
        self.code = code
        self.industry_context = industry_context or {}
        self.quality_report = quality_report or {}
        self.suspended = self.quality_report.get('suspended_fields', set())
        self._pdf = pdf_financial_fields or {}

        self.df = panel_df[panel_df['date'] <= self.asof_date].copy()
        # 季度采样
        if not self.df.empty:
            tmp = self.df.copy()
            tmp['_q'] = pd.to_datetime(tmp['date']).dt.to_period('Q')
            self._quarterly = tmp.groupby('_q').last().reset_index(drop=True)
        else:
            self._quarterly = pd.DataFrame()

    def solve(self, question: str, task_type: str = 'custom', params: Dict = None) -> Dict[str, Any]:
        """
        尝试回答专家的问题。

        Returns:
            {
                'answered': bool,        # 是否真正回答了问题
                'summary': [str],        # 回答文本
                'data': dict,            # 结构化数据
                'caveats': [str],        # 局限性
                'unanswered_reason': str # 如果没回答，原因
            }
        """
        params = params or {}
        q_lower = question.lower()

        # 按优先级尝试匹配求解模式
        if self._matches_forward_pe(question):
            r = self._solve_forward_pe(question, params)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        if self._matches_organic_growth(question):
            r = self._solve_organic_growth(question, params)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        if self._matches_merger_impact(question):
            r = self._solve_merger_impact(question, params)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        if self._matches_trend_decompose(question):
            r = self._solve_trend_decompose(question, params)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        if self._matches_event_window(question):
            r = self._solve_event_window(question, params)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        if self._matches_balance_sheet_verify(question):
            r = self._solve_balance_sheet_verify(question, params)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        if self._matches_adjusted_roe(question):
            r = self._solve_adjusted_roe(question, params)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        if self._matches_ncav(question):
            r = self._solve_ncav(question, params)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        # 如果 task_type 有具体指向且 params 充分，执行标准任务
        if task_type not in ('custom', '') and params:
            r = self._solve_standard_task(task_type, params, question)
            r.setdefault('resolve_level', 'EXACT')
            return self._validate_resolve_level(r)

        # 无法匹配 → 诚实回复
        return self._solve_fallback(question, task_type, params)

    # ══════════════════════════════════════════════════════════
    # 结果校验 — 防止假精确标签
    # ══════════════════════════════════════════════════════════

    # 表明结果实质失败的关键词
    _FAILURE_MARKERS = (
        '缺少', '无法', '不足', '缺失', '未能', '没有数据',
        '无精确', '无法从原始数据', '无法计算', '数据不足',
    )
    # 表明结果是近似/代理的关键词
    _PROXY_MARKERS = (
        '粗估', '近似', '推算', '代理', '估算', '方向性',
        '⚠️', '用.*代替', '可能包含',
    )

    def _validate_resolve_level(self, result: Dict) -> Dict:
        """
        校验 resolve_level 是否与实际结果一致。
        如果标为 EXACT 但 summary 包含失败/近似标记，自动降级。

        规则：
          - summary 包含 _FAILURE_MARKERS → 降级为 FAILED
          - summary 包含 _PROXY_MARKERS → 降级为 PROXY
          - answered=False → 强制 FAILED
          - data 为空且 summary 含 ⚠️ → 降级为 PROXY
        """
        if result.get('resolve_level') != 'EXACT':
            return result  # 只校验标为 EXACT 的

        summary_text = ' '.join(str(s) for s in result.get('summary', []))
        caveats_text = ' '.join(str(c) for c in result.get('caveats', []))
        full_text = summary_text + ' ' + caveats_text

        # 规则1：answered=False → FAILED
        if not result.get('answered', True):
            result['resolve_level'] = 'FAILED'
            return result

        # 规则2：summary 包含明确失败标记 → FAILED
        for marker in self._FAILURE_MARKERS:
            if marker in summary_text:
                result['resolve_level'] = 'FAILED'
                result['answered'] = False
                result.setdefault('unanswered_reason',
                    f'求解器匹配但未能计算: {marker}')
                return result

        # 规则3：summary/caveats 包含近似标记 → PROXY
        for marker in self._PROXY_MARKERS:
            if re.search(marker, full_text):
                result['resolve_level'] = 'PROXY'
                result.setdefault('caveats', [])
                if '无精确求解器匹配，以下为代理变量/近似求解' not in result['caveats']:
                    result['caveats'].insert(0, '求解器匹配但结果为近似值')
                return result

        # 规则4：data 为空/无实质内容 → PROXY
        data = result.get('data', {})
        if not data or (isinstance(data, dict) and all(v is None for v in data.values())):
            result['resolve_level'] = 'PROXY'
            return result

        return result

    # ══════════════════════════════════════════════════════════
    # 问题匹配器
    # ══════════════════════════════════════════════════════════

    def _matches_forward_pe(self, q: str) -> bool:
        keywords = ['前瞻pe', 'forward pe', '远期pe', '预告.*pe', 'pe.*年化',
                     '年化.*pe', '预期.*市盈率', '市盈率.*预期', '前瞻.*市盈率']
        return any(re.search(kw, q, re.IGNORECASE) for kw in keywords)

    def _matches_organic_growth(self, q: str) -> bool:
        keywords = ['内生增长', '剥离.*并购', '剥离.*并表', '剔除.*并购', '剔除.*并表',
                     '原有业务', '有机增长', '核心利润', '主营.*增速', '内生.*趋势']
        return any(re.search(kw, q, re.IGNORECASE) for kw in keywords)

    def _matches_merger_impact(self, q: str) -> bool:
        keywords = ['并购.*前后', '收购.*前后', '并表.*前后', '重组.*前后',
                     '并购.*影响', '商誉.*占比', '并购.*资产', '并表后.*贡献']
        return any(re.search(kw, q, re.IGNORECASE) for kw in keywords)

    def _matches_trend_decompose(self, q: str) -> bool:
        keywords = ['一次性.*剥离', '非经常.*剥离', '趋势.*分解', '结构性.*临时',
                     '经常性.*vs.*非经常', '扣非.*趋势']
        return any(re.search(kw, q, re.IGNORECASE) for kw in keywords)

    def _matches_event_window(self, q: str) -> bool:
        keywords = ['事件.*窗口', '前后.*交易日', '公告.*前后', '预告.*前后',
                     '累计涨跌', '超额收益', '事件反应']
        return any(re.search(kw, q, re.IGNORECASE) for kw in keywords)

    def _matches_balance_sheet_verify(self, q: str) -> bool:
        keywords = ['资产负债率.*真实', '核查.*资产负债率', '验证.*负债率',
                     '手动.*验证', '核查.*ROE', '验证.*ROE', '资产负债表.*计算',
                     '调整后.*资产负债率', '总负债.*总资产', '真实.*负债率',
                     '真实值', '确认.*异常']
        return any(re.search(kw, q, re.IGNORECASE) for kw in keywords)

    def _matches_adjusted_roe(self, q: str) -> bool:
        keywords = ['扣非.*ROE', 'ROE.*扣非', '扣非后.*ROE', 'ROE.*序列',
                     '扣非净利.*ROE', '加权.*ROE.*序列', '扣非.*盈利能力',
                     '排除.*一次性.*ROE']
        return any(re.search(kw, q, re.IGNORECASE) for kw in keywords)

    def _matches_ncav(self, q: str) -> bool:
        keywords = ['NCAV', '净流动资产', 'net current asset',
                     '流动资产.*总负债', 'Graham.*价值', '清算价值']
        return any(re.search(kw, q, re.IGNORECASE) for kw in keywords)

    # ══════════════════════════════════════════════════════════
    # 求解器
    # ══════════════════════════════════════════════════════════

    def _solve_forward_pe(self, question: str, params: Dict) -> Dict:
        """估算前瞻PE"""
        # 获取当前市值
        close = self._latest('close', daily=True)
        total_share = self._latest('totalShare')
        liq_share = self._latest('liqaShare')

        if close is None:
            return self._cannot_answer(question, "缺少当前收盘价")

        # 获取总股本（用于计算市值）
        shares = total_share or liq_share
        if shares is None or shares <= 0:
            return self._cannot_answer(question,
                "缺少总股本数据，无法计算市值。需要手动提供总股本或直接提供年化利润。")

        market_cap = close * shares

        # 当前TTM PE
        pe_ttm = self._latest('peTTM', daily=True)

        # 当前TTM净利润（从PE反推）
        ttm_profit = market_cap / pe_ttm if pe_ttm and abs(pe_ttm) > 0.1 else None

        # 尝试从问题中提取预告利润
        forecast_profit = params.get('forecast_profit')
        extra_note = ''
        if forecast_profit is None:
            forecast_profit = self._extract_number_from_question(question, '亿')
            if forecast_profit:
                forecast_profit = forecast_profit * 1e8  # 转为元

        # 如果还没有预告利润，尝试从问题中提取增长率并基于TTM推算
        if forecast_profit is None and pe_ttm and abs(pe_ttm) > 0.1 and ttm_profit and ttm_profit > 0:
            growth_rate = self._extract_growth_rate(question)
            if growth_rate is not None:
                forecast_profit = ttm_profit * (1 + growth_rate / 100)
                extra_note = f'基于问题中提到的增速 {growth_rate:.0f}% 和TTM利润 {ttm_profit/1e8:.2f}亿 推算'

        summary = []
        data = {'close': close, 'market_cap': market_cap, 'pe_ttm': pe_ttm}

        if forecast_profit:
            # 计算前瞻PE
            forward_pe = market_cap / forecast_profit if forecast_profit > 0 else None
            data['forecast_profit'] = forecast_profit
            data['forward_pe'] = forward_pe

            summary.append(f"当前市值: {market_cap/1e8:.1f}亿")
            summary.append(f"TTM PE: {pe_ttm:.1f}x（基于过去12个月利润）")
            if extra_note:
                summary.append(f"推算依据: {extra_note}")
            if forward_pe:
                summary.append(f"前瞻PE: {forward_pe:.1f}x（= 市值 / 预期利润）")
                if pe_ttm:
                    compression = (1 - forward_pe / pe_ttm) * 100
                    summary.append(f"估值压缩: {compression:+.0f}%（TTM→前瞻）")
                # 与行业对比
                ind_pe = self.industry_context.get('industry_pe_median')
                if ind_pe:
                    premium = (forward_pe / ind_pe - 1) * 100
                    summary.append(f"vs 行业中位数 {ind_pe:.1f}x: {'溢价' if premium > 0 else '折价'}{abs(premium):.0f}%")
            summary.append("⚠️ 前瞻PE基于推算利润，实际可能有季节性和非经常性波动")
        else:
            # 没有预告利润，只能给出框架
            summary.append(f"当前市值: {market_cap/1e8:.1f}亿, TTM PE: {pe_ttm:.1f}x")
            if ttm_profit:
                summary.append(f"TTM净利润: {ttm_profit/1e8:.2f}亿")
            summary.append("⚠️ 未提取到预告利润数值，无法计算前瞻PE。")
            summary.append("如需计算，请在 params 中提供 forecast_profit（单位：元）")
            return {
                'answered': False,
                'summary': summary,
                'data': data,
                'caveats': ['需要预告利润数值才能计算前瞻PE'],
                'unanswered_reason': '缺少预告利润数值',
            }

        return {
            'answered': True,
            'summary': summary,
            'data': data,
            'caveats': ['Q1年化是粗略估算，季节性和非经常性损益会导致偏差',
                        '如果Q1利润含负商誉等一次性项目，年化PE会严重失真'],
        }

    def _solve_organic_growth(self, question: str, params: Dict) -> Dict:
        """估算剥离并表因素后的内生增速"""
        revenue = self._get_series('MBRevenue', 12)
        net_profit = self._get_series('netProfit', 12)
        yoy_ni = self._get_series('YOYNI', 12)
        yoy_pni = self._get_series('YOYPNI', 12)
        total_assets = self._get_series('totalAssets', 12)

        summary = []
        data = {}

        # 方法1：扣非增速 vs 报表增速差异
        if yoy_ni and yoy_pni:
            clean_ni = [(i, v) for i, v in enumerate(yoy_ni) if v is not None]
            clean_pni = [(i, v) for i, v in enumerate(yoy_pni) if v is not None]

            if clean_ni and clean_pni:
                latest_ni = clean_ni[-1][1]
                latest_pni = clean_pni[-1][1]
                gap = latest_ni - latest_pni
                data['latest_yoy_ni'] = latest_ni
                data['latest_yoy_pni'] = latest_pni
                data['nonrecurring_gap_pp'] = gap

                summary.append(f"报表净利增速: {latest_ni:.1f}%")
                summary.append(f"扣非净利增速: {latest_pni:.1f}%")
                summary.append(f"非经常性损益扰动: {gap:+.1f}pp")
                if abs(gap) > 20:
                    summary.append(f"⚠️ 扣非与报表增速差距 {abs(gap):.0f}pp，非经常性损益影响巨大")
                    summary.append(f"内生增长更接近扣非口径: {latest_pni:.1f}%")
                else:
                    summary.append(f"内生增长与报表口径基本一致")

        # 方法2：检测资产断点（并表信号）
        if total_assets:
            clean_assets = [v for v in total_assets if v is not None and v > 0]
            breakpoints = []
            for i in range(1, len(clean_assets)):
                chg = clean_assets[i] / clean_assets[i-1] - 1
                if abs(chg) > 0.3:  # 30%以上跳变
                    breakpoints.append((i, chg))
            if breakpoints:
                bp_idx, bp_chg = breakpoints[-1]  # 最近的断点
                data['asset_breakpoint_idx'] = bp_idx
                data['asset_breakpoint_change'] = bp_chg
                summary.append(f"检测到资产断点: 第{bp_idx}季资产变化 {bp_chg:+.0%}，疑似并表")

                # 断点前的增速（代表内生增长）
                if net_profit and bp_idx >= 2:
                    pre_merger = [v for v in net_profit[:bp_idx] if v is not None and v > 0]
                    if len(pre_merger) >= 4:
                        pre_growth = (pre_merger[-1] / pre_merger[0]) ** (1/max(len(pre_merger)-1, 1)) - 1
                        data['pre_merger_profit_cagr'] = pre_growth
                        summary.append(f"并表前净利润CAGR: {pre_growth:.1%}")

        # 方法3：序列趋势分析
        if net_profit:
            clean_np = [(i, v) for i, v in enumerate(net_profit) if v is not None]
            if len(clean_np) >= 4:
                data['net_profit_series'] = [v for _, v in clean_np]
                # 输出序列供专家自行判断
                formatted = ' → '.join(
                    f"{v/1e8:.2f}亿" if abs(v) >= 1e8 else f"{v/1e4:.0f}万"
                    for _, v in clean_np[-8:]
                )
                summary.append(f"净利润序列: {formatted}")

        if not summary:
            return self._cannot_answer(question, "缺少足够的财务序列数据")

        return {
            'answered': True,
            'summary': summary,
            'data': data,
            'caveats': [
                '内生增长估算基于扣非增速和资产断点推断，非精确剥离',
                '真正的内生增长需要逐笔剥离并购标的财务数据（本系统暂不支持）',
                '如果公司有多次并购，断点检测可能不完整',
            ],
        }

    def _solve_merger_impact(self, question: str, params: Dict) -> Dict:
        """分析并购前后关键指标对比"""
        total_assets = self._get_series('totalAssets', 12)
        total_liab = self._get_series('totalLiability', 12)
        net_profit = self._get_series('netProfit', 12)
        revenue = self._get_series('MBRevenue', 12)
        roe = self._get_series('roeAvg', 12)
        leverage = self._get_series('leverage', 12)

        summary = []
        data = {}

        # 检测并表断点
        if total_assets:
            clean = [v for v in total_assets if v is not None and v > 0]
            bp_idx = None
            for i in range(1, len(clean)):
                if clean[i] / clean[i-1] - 1 > 0.3:
                    bp_idx = i
                    break

            if bp_idx is not None and bp_idx >= 2:
                # 并表前后对比
                pre = clean[:bp_idx]
                post = clean[bp_idx:]
                data['pre_total_assets_avg'] = np.mean(pre)
                data['post_total_assets_avg'] = np.mean(post) if post else None
                data['asset_jump'] = clean[bp_idx] / clean[bp_idx-1] - 1

                summary.append(f"疑似并表时点: 第{bp_idx+1}季")
                summary.append(f"总资产跳变: {clean[bp_idx-1]/1e8:.1f}亿 → {clean[bp_idx]/1e8:.1f}亿 ({data['asset_jump']:+.0%})")

                # 负债变化
                if total_liab and len(total_liab) > bp_idx:
                    cl = [v for v in total_liab if v is not None]
                    if len(cl) > bp_idx:
                        pre_liab = cl[bp_idx-1]
                        post_liab = cl[bp_idx]
                        if pre_liab > 0:
                            liab_chg = post_liab / pre_liab - 1
                            data['liability_jump'] = liab_chg
                            summary.append(f"总负债跳变: {pre_liab/1e8:.1f}亿 → {post_liab/1e8:.1f}亿 ({liab_chg:+.0%})")

                # 净利润变化
                if net_profit and len(net_profit) > bp_idx:
                    cn = [v for v in net_profit if v is not None]
                    if len(cn) > bp_idx:
                        summary.append(f"净利润: {cn[bp_idx-1]/1e8:.2f}亿 → {cn[bp_idx]/1e8:.2f}亿")

                # 商誉估算（总资产增量 - 可辨认净资产增量的差额）
                if total_liab:
                    cla = [v for v in total_assets if v is not None]
                    cll = [v for v in total_liab if v is not None]
                    if len(cla) > bp_idx and len(cll) > bp_idx:
                        pre_equity = cla[bp_idx-1] - cll[bp_idx-1]
                        post_equity = cla[bp_idx] - cll[bp_idx]
                        equity_jump = post_equity - pre_equity
                        data['equity_jump'] = equity_jump
                        summary.append(f"净资产变化: {pre_equity/1e8:.1f}亿 → {post_equity/1e8:.1f}亿 (+{equity_jump/1e8:.1f}亿)")
                        summary.append("⚠️ 商誉 = 对价 - 可辨认净资产公允价值，仅靠报表无法精确计算")
            else:
                summary.append("未检测到明显的总资产断点（并表信号）")
                summary.append("可能并表时点在数据窗口之外，或资产增长较为平缓")
        else:
            return self._cannot_answer(question, "缺少总资产序列数据")

        if not summary:
            return self._cannot_answer(question, "数据不足以分析并购影响")

        return {
            'answered': True,
            'summary': summary,
            'data': data,
            'caveats': [
                '并表断点基于总资产季度跳变检测，可能有误判',
                '商誉和对价需要查阅公告原文，本系统无法从报表精确推算',
                '如果并购采用分步收购或逐步并表，断点检测可能不准确',
            ],
        }

    def _solve_trend_decompose(self, question: str, params: Dict) -> Dict:
        """利润趋势分解：经常性 vs 非经常性"""
        yoy_ni = self._get_series('YOYNI', 12)
        yoy_pni = self._get_series('YOYPNI', 12)
        net_profit = self._get_series('netProfit', 12)
        cfo_quality = self._get_series('cfo_quality', 8)

        summary = []
        data = {}

        if yoy_ni and yoy_pni:
            # 逐季比对
            gaps = []
            for i in range(min(len(yoy_ni), len(yoy_pni))):
                ni = yoy_ni[i]
                pni = yoy_pni[i]
                if ni is not None and pni is not None:
                    gaps.append(ni - pni)

            data['quarterly_nonrecurring_gap'] = gaps
            if gaps:
                avg_gap = np.mean(gaps)
                max_gap = max(gaps, key=abs)
                summary.append(f"报表 vs 扣非增速差距: 平均 {avg_gap:+.1f}pp, 最大 {max_gap:+.1f}pp")

                # 最近趋势
                recent_gaps = gaps[-4:] if len(gaps) >= 4 else gaps
                if abs(np.mean(recent_gaps)) > 20:
                    summary.append(f"近期非经常性损益扰动加剧（近{len(recent_gaps)}季均差 {np.mean(recent_gaps):+.1f}pp）")
                else:
                    summary.append(f"近期非经常性损益扰动可控")

        # CFO质量分析
        if cfo_quality:
            clean_cfo = [v for v in cfo_quality if v is not None]
            if clean_cfo:
                avg_cfo = np.mean(clean_cfo)
                data['avg_cfo_quality'] = avg_cfo
                if avg_cfo < 0.5:
                    summary.append(f"CFO/净利润均值 {avg_cfo:.2f} — 利润含金量低，应计项目占比大")
                elif avg_cfo > 1.2:
                    summary.append(f"CFO/净利润均值 {avg_cfo:.2f} — 利润现金含量充足")
                else:
                    summary.append(f"CFO/净利润均值 {avg_cfo:.2f} — 利润质量正常")

        # 净利润序列
        if net_profit:
            clean_np = [v for v in net_profit if v is not None]
            if clean_np:
                formatted = ' → '.join(
                    f"{v/1e8:.2f}亿" if abs(v) >= 1e8 else f"{v/1e4:.0f}万"
                    for v in clean_np[-8:]
                )
                summary.append(f"净利润序列（近8季）: {formatted}")

        if not summary:
            return self._cannot_answer(question, "缺少增速或利润数据")

        return {
            'answered': True,
            'summary': summary,
            'data': data,
            'caveats': [
                '扣非净利润仍可能包含某些非经营性项目',
                '精确的一次性损益剥离需要查阅财报附注',
            ],
        }

    def _solve_balance_sheet_verify(self, question: str, params: Dict) -> Dict:
        """从原始字段重新计算资产负债率和ROE"""
        total_assets = self._latest('totalAssets')
        total_liab = self._latest('totalLiability')
        equity = self._latest('totalShare')  # 净资产
        net_profit = self._latest('netProfit')
        current_assets = None
        current_liab = None

        # 尝试从流动比率反推
        current_ratio = self._latest('currentRatio')

        summary = []
        data = {}

        # 方法1: 直接从 totalAssets/totalLiability 计算
        if total_assets and total_assets > 0:
            data['total_assets'] = total_assets
            summary.append(f"总资产: {total_assets/1e8:.2f}亿")

            if total_liab is not None:
                data['total_liability'] = total_liab
                real_leverage = total_liab / total_assets
                data['calculated_leverage'] = real_leverage
                summary.append(f"总负债: {total_liab/1e8:.2f}亿")
                summary.append(f"重新计算的资产负债率: {real_leverage:.2%}")

                # 与 panel 中的 leverage 字段对比
                panel_leverage = self._latest('leverage')
                if panel_leverage is not None:
                    if abs(real_leverage - panel_leverage) > 0.05:
                        summary.append(
                            f"⚠️ panel中leverage={panel_leverage:.4f}，"
                            f"与重算值{real_leverage:.2%}严重不符！"
                            f"panel数据可能停更或口径不同。"
                        )
                    else:
                        summary.append(f"panel中leverage={panel_leverage:.4f}，与重算值一致")

                # 净资产
                net_equity = total_assets - total_liab
                data['net_equity'] = net_equity
                summary.append(f"净资产: {net_equity/1e8:.2f}亿")

                # 计算ROE
                if net_profit and net_equity > 0:
                    # 简单ROE = 净利润/净资产（非加权，但可作参考）
                    simple_roe = net_profit / net_equity * 100
                    data['simple_roe_pct'] = simple_roe
                    summary.append(f"简单ROE(净利润/净资产): {simple_roe:.2f}%")

                    panel_roe = self._latest('roeAvg')
                    if panel_roe is not None:
                        if abs(simple_roe) > 1 and abs(panel_roe) < 1:
                            summary.append(
                                f"⚠️ panel中ROE={panel_roe:.4f}%，"
                                f"重算值={simple_roe:.2f}%。"
                                f"panel的ROE很可能是小数形式（如0.04=4%），系统误读为百分比。"
                            )
                        elif abs(simple_roe - panel_roe) > 2:
                            summary.append(f"⚠️ panel中ROE={panel_roe:.2f}%，与重算值{simple_roe:.2f}%差异较大")
        else:
            summary.append("缺少 totalAssets 字段，无法从原始数据重算")

        if not summary:
            return self._cannot_answer(question, "缺少资产负债表原始字段")

        return {
            'answered': True,
            'summary': summary,
            'data': data,
            'caveats': [
                '简单ROE=净利润/期末净资产，与加权ROE有差异',
                '如果最近季度有并表，净资产可能包含少数股东权益',
                '建议以年报披露的加权ROE为准',
            ],
        }

    def _solve_adjusted_roe(self, question: str, params: Dict) -> Dict:
        """计算扣非ROE序列（近似）"""
        net_profit = self._get_series('netProfit', 12)
        yoy_ni = self._get_series('YOYNI', 12)
        yoy_pni = self._get_series('YOYPNI', 12)
        total_assets = self._get_series('totalAssets', 12)
        total_liab = self._get_series('totalLiability', 12)

        summary = []
        data = {}

        # 方法: 用 YOYPNI/YOYNI 比率估算扣非利润占比
        if net_profit and yoy_ni and yoy_pni:
            # 扣非净利 ≈ 净利润 × (扣非增速 / 报表增速) ... 但这不准确
            # 更好的方法: 如果有基期数据，可以从增速反推
            adjusted_roe_series = []
            np_series = []

            for i in range(min(len(net_profit), len(total_assets), len(total_liab))):
                np_val = net_profit[i]
                ta_val = total_assets[i] if i < len(total_assets) else None
                tl_val = total_liab[i] if i < len(total_liab) else None

                if np_val is not None and ta_val and tl_val:
                    equity = ta_val - tl_val
                    if equity > 0:
                        roe = np_val / equity * 100
                        adjusted_roe_series.append(roe)
                    else:
                        adjusted_roe_series.append(None)
                else:
                    adjusted_roe_series.append(None)

            if adjusted_roe_series:
                data['roe_from_raw_series'] = adjusted_roe_series
                formatted = ' → '.join(
                    f"{v:.2f}%" if v is not None else "N/A"
                    for v in adjusted_roe_series[-8:]
                )
                summary.append(f"ROE序列(净利润/净资产，近8季): {formatted}")

                # 对比 panel 的 roeAvg
                panel_roe = self._get_series('roeAvg', 8)
                if panel_roe:
                    formatted_panel = ' → '.join(
                        f"{v:.4f}%" if v is not None else "N/A"
                        for v in panel_roe
                    )
                    summary.append(f"panel中ROE序列: {formatted_panel}")
                    # 检查是否是小数vs百分比口径
                    clean_raw = [v for v in adjusted_roe_series[-8:] if v is not None]
                    clean_panel = [v for v in panel_roe if v is not None]
                    if clean_raw and clean_panel:
                        avg_raw = np.mean(clean_raw)
                        avg_panel = np.mean(clean_panel)
                        if avg_raw > 1 and avg_panel < 1:
                            ratio = avg_raw / avg_panel if avg_panel > 0 else 0
                            summary.append(
                                f"⚠️ 确认口径问题: 重算ROE均值={avg_raw:.2f}%，"
                                f"panel均值={avg_panel:.4f}%，"
                                f"相差约{ratio:.0f}倍。panel的ROE是小数形式（0.04=4%）。"
                            )

        # 报表vs扣非增速对比
        if yoy_ni and yoy_pni:
            clean_pairs = []
            for i in range(min(len(yoy_ni), len(yoy_pni))):
                ni = yoy_ni[i]
                pni = yoy_pni[i]
                if ni is not None and pni is not None:
                    clean_pairs.append((ni, pni))
            if clean_pairs:
                ni_str = ' → '.join(f"{ni:.1f}%" for ni, _ in clean_pairs[-8:])
                pni_str = ' → '.join(f"{pni:.1f}%" for _, pni in clean_pairs[-8:])
                summary.append(f"报表净利增速序列: {ni_str}")
                summary.append(f"扣非净利增速序列: {pni_str}")
                gaps = [ni - pni for ni, pni in clean_pairs[-8:]]
                avg_gap = np.mean(gaps)
                summary.append(f"报表-扣非增速差均值: {avg_gap:+.1f}pp")
                if abs(avg_gap) > 15:
                    summary.append("⚠️ 非经常性损益对盈利能力判断有显著干扰")

        if not summary:
            return self._cannot_answer(question, "缺少净利润或净资产序列数据")

        return {
            'answered': True,
            'summary': summary,
            'data': data,
            'caveats': [
                'ROE=净利润/期末净资产（简单法），与加权ROE有差异',
                '扣非净利润本身未直接提供，仅能从增速差异间接判断非经常性损益影响',
                '如需精确扣非ROE，需要查阅财报附注中的扣非净利润数据',
            ],
        }

    def _solve_ncav(self, question: str, params: Dict) -> Dict:
        """计算Graham式净流动资产价值"""
        total_assets = self._latest('totalAssets')
        total_liab = self._latest('totalLiability')
        current_ratio = self._latest('currentRatio')
        close = self._latest('close', daily=True)
        total_share = self._latest('totalShare')

        summary = []
        data = {}

        if total_assets is None or total_liab is None:
            return self._cannot_answer(question, "缺少总资产/总负债数据")

        data['total_assets'] = total_assets
        data['total_liability'] = total_liab
        net_equity = total_assets - total_liab
        data['net_equity'] = net_equity

        summary.append(f"总资产: {total_assets/1e8:.2f}亿")
        summary.append(f"总负债: {total_liab/1e8:.2f}亿")
        summary.append(f"净资产: {net_equity/1e8:.2f}亿")

        # 估算流动资产（从流动比率反推）
        if current_ratio and current_ratio > 0 and total_liab > 0:
            # 流动比率 = 流动资产/流动负债
            # 粗略估算：假设流动负债 ≈ 总负债×k（典型制造业k≈0.6~0.8）
            est_current_liab = total_liab * 0.7  # 粗略
            est_current_assets = current_ratio * est_current_liab
            ncav = est_current_assets - total_liab
            data['est_current_assets'] = est_current_assets
            data['est_ncav'] = ncav

            summary.append(f"流动比率: {current_ratio:.2f}")
            summary.append(f"估算流动资产: {est_current_assets/1e8:.2f}亿 (基于流动比率×估算流动负债)")
            summary.append(f"NCAV = 流动资产 - 总负债 ≈ {ncav/1e8:.2f}亿")

            if close and total_share and total_share > 0:
                market_cap = close * total_share
                data['market_cap'] = market_cap
                ncav_ratio = market_cap / ncav if ncav > 0 else None
                data['market_cap_to_ncav'] = ncav_ratio

                if ncav > 0:
                    summary.append(f"当前市值: {market_cap/1e8:.1f}亿")
                    summary.append(f"市值/NCAV = {ncav_ratio:.2f}x")
                    if ncav_ratio < 0.67:
                        summary.append("✅ 符合Graham标准（市值<2/3 NCAV）")
                    elif ncav_ratio < 1.0:
                        summary.append("接近Graham标准但未达到严格的2/3折扣")
                    else:
                        summary.append("❌ 不符合Graham标准（市值 > NCAV）")
                else:
                    summary.append(f"NCAV为负值，不符合Graham筛选标准")
        else:
            summary.append("⚠️ 流动比率数据不可用，无法精确估算流动资产")
            summary.append(f"退而求其次: 净资产={net_equity/1e8:.2f}亿，可作为粗略替代")

        return {
            'answered': True,
            'summary': summary,
            'data': data,
            'caveats': [
                'NCAV估算基于流动比率反推，非精确的流动资产数据',
                '流动负债占总负债比例假设为70%，实际可能不同',
                '如需精确NCAV，需要资产负债表中的流动资产和流动负债明细',
            ],
        }

    def _solve_event_window(self, question: str, params: Dict) -> Dict:
        """事件窗口分析：公告/预告前后的价格反应"""
        if self.df.empty or 'close' not in self.df.columns:
            return self._cannot_answer(question, "缺少日线价格数据")

        # 尝试从 params 或问题中提取窗口大小
        window = params.get('window', 20)

        prices = self.df[['date', 'close', 'volume', 'turn']].tail(window * 3).copy()
        if prices.empty:
            return self._cannot_answer(question, "价格数据不足")

        # 计算最近N日的累计涨跌和量价统计
        recent = prices.tail(window)
        if len(recent) < 5:
            return self._cannot_answer(question, f"近{window}日数据不足")

        start_price = float(recent['close'].iloc[0])
        end_price = float(recent['close'].iloc[-1])
        cum_return = (end_price / start_price - 1) * 100

        avg_volume = float(recent['volume'].mean()) if 'volume' in recent.columns else None
        avg_turn = float(recent['turn'].mean()) if 'turn' in recent.columns and recent['turn'].notna().any() else None

        # 前一个窗口的累计收益（对比用）
        prev = prices.iloc[-(window*2):-window] if len(prices) >= window * 2 else pd.DataFrame()
        prev_return = None
        if not prev.empty and len(prev) >= 5:
            prev_return = (float(prev['close'].iloc[-1]) / float(prev['close'].iloc[0]) - 1) * 100

        summary = [
            f"近{window}个交易日累计涨跌: {cum_return:+.1f}%",
            f"  期初: {start_price:.2f} → 期末: {end_price:.2f}",
        ]
        if avg_turn is not None:
            summary.append(f"  平均换手率: {avg_turn:.2f}%")
        if prev_return is not None:
            summary.append(f"  前{window}日累计涨跌: {prev_return:+.1f}%（对比窗口）")
            accel = cum_return - prev_return
            summary.append(f"  动量变化: {accel:+.1f}pp")

        data = {
            'window': window,
            'cum_return_pct': cum_return,
            'start_price': start_price,
            'end_price': end_price,
            'avg_turnover': avg_turn,
            'prev_window_return': prev_return,
        }

        return {
            'answered': True,
            'summary': summary,
            'data': data,
            'caveats': [
                '窗口分析基于截止日期前的交易日，不一定对应具体公告日期',
                '超额收益计算需要基准指数数据',
            ],
        }

    def _solve_standard_task(self, task_type: str, params: Dict, question: str) -> Dict:
        """标准任务但有参数 → 直接执行"""
        from secretary_data import DataSecretary
        ds = DataSecretary(
            panel_df=self.panel_df,
            asof_date=self.asof_date,
            code=self.code,
            industry_context=self.industry_context,
        )
        result = ds.execute_task(task_type, params)
        if result.get('status') == 'ok':
            result['answered'] = True
        else:
            result['answered'] = False
            result['unanswered_reason'] = f"标准任务 {task_type} 执行失败"
        return result

    def _solve_fallback(self, question: str, task_type: str, params: Dict) -> Dict:
        """
        无法匹配任何精确求解模式时的三层求解链：

          第一层（已跳过）: 精确求解器匹配
          第二层: 代理变量 / 近似求解
          第三层: 问题重构 + 方向性分析
          兜底: 诚实说明能力边界
        """
        # ── 第二层：代理变量求解 ──
        proxy_result = self._resolve_with_proxies(question)
        if proxy_result:
            proxy_result.setdefault('caveats', [])
            proxy_result['caveats'].insert(0, '无精确求解器匹配，以下为代理变量/近似求解')
            proxy_result['resolve_level'] = 'PROXY'
            return proxy_result

        # ── 第三层：问题重构 ──
        metrics = self._detect_target_metrics(question)
        if metrics:
            reframe_result = self._reframe_and_approximate(question, metrics)
            if reframe_result:
                reframe_result['resolve_level'] = 'REFRAMED'
                return reframe_result

        # ── 兜底：诚实说明 ──
        summary = [
            f"❌ 无法精确回答: 「{question[:80]}」",
            "",
            "原因: 该问题需要的数据或计算超出了数据秘书的当前能力。",
        ]

        available = []
        if 'pe' in question.lower() or '市盈率' in question:
            available.append("- 可以计算 TTM PE 历史分位，但前瞻PE需要提供预告利润数值")
        if '增速' in question or '增长' in question:
            available.append("- 可以提供报表口径和扣非口径增速序列，但无法精确剥离并表标的")
        if '商誉' in question or '对价' in question:
            available.append("- 商誉和对价数据需要查阅公告原文，数据秘书无法从报表推算")
        if '模拟' in question or '估算' in question:
            available.append("- 模拟合并利润需要分部数据，本系统目前只有合并报表数据")

        if available:
            summary.append("可以做到的:")
            summary.extend(available)
        else:
            summary.append("建议: 将此问题转交研究员通过联网搜索获取具体数据。")

        return {
            'answered': False,
            'resolve_level': 'FAILED',
            'summary': summary,
            'data': {},
            'caveats': [],
            'unanswered_reason': f'问题超出数据秘书计算能力: {question[:60]}',
        }

    # ══════════════════════════════════════════════════════════
    # 第二层：代理变量 / 平替求解引擎
    # ══════════════════════════════════════════════════════════

    # 意图关键词 → 目标指标映射
    _INTENT_MAP = {
        'leverage': [
            '资产负债率', '负债率', 'leverage', 'debt.?ratio', '杠杆',
            '负债.*总资产', '总负债.*总资产', '财务杠杆',
        ],
        'interest_coverage': [
            '利息保障', 'interest.?coverage', 'ICR', 'EBIT.*利息',
            '偿债能力', '利息.*覆盖', '财务费用.*覆盖',
        ],
        'dividend_yield': [
            '股息率', 'dividend.?yield', '分红率', '派息率',
            '分红.*收益', '每股.*分红', '每股.*派息', 'DPS',
        ],
        'roic': [
            'ROIC', '投入资本回报', '资本回报率', 'return.*invested',
            '投资回报率', 'ROCE',
        ],
        'peg': [
            'PEG', 'PE.*增长', '市盈率.*增速', '估值.*成长',
        ],
        'fcf': [
            '自由现金流', 'free.?cash', 'FCF', 'CFO.*CAPEX',
            '经营现金.*资本开支',
        ],
        'irr': [
            'IRR', '内部收益率', '项目回报', '投资回报.*新能源',
            '资本回报.*项目', '项目.*收益率',
        ],
        'net_debt': [
            '净负债', '有息负债', 'net.?debt', '带息负债',
            '净有息负债', '借款.*合计',
        ],
        'roe_real': [
            '真实.*ROE', 'ROE.*真实', '实际.*ROE', '扣非.*ROE',
            '净资产收益率.*验证',
        ],
    }

    def _detect_target_metrics(self, question: str) -> List[str]:
        """从问题文本中识别目标指标（可能多个）"""
        targets = []
        q = question.lower()
        for metric, keywords in self._INTENT_MAP.items():
            for kw in keywords:
                if re.search(kw, q, re.IGNORECASE):
                    if metric not in targets:
                        targets.append(metric)
                    break
        return targets

    def _resolve_with_proxies(self, question: str, failed_metric: str = '') -> Optional[Dict]:
        """
        代理变量求解分发器。

        当直接字段缺失时，尝试用替代数据源和近似计算逼近答案。
        返回 None 表示所有代理路径都失败。
        """
        targets = self._detect_target_metrics(question)
        if failed_metric and failed_metric not in targets:
            targets.insert(0, failed_metric)

        if not targets:
            return None

        all_summaries = []
        all_data = {}
        all_caveats = []
        any_resolved = False

        for metric in targets:
            result = self._try_proxy(metric)
            if result:
                any_resolved = True
                all_summaries.extend(result.get('summary', []))
                all_data.update(result.get('data', {}))
                all_caveats.extend(result.get('caveats', []))

        if not any_resolved:
            return None

        return {
            'answered': True,
            'answer_quality': 'approximate',
            'summary': all_summaries,
            'data': all_data,
            'caveats': all_caveats,
        }

    def _try_proxy(self, metric: str) -> Optional[Dict]:
        """根据指标名分发到具体的代理求解方法"""
        dispatch = {
            'leverage': self._proxy_leverage,
            'interest_coverage': self._proxy_interest_coverage,
            'dividend_yield': self._proxy_dividend_yield,
            'roic': self._proxy_roic,
            'peg': self._proxy_peg,
            'fcf': self._proxy_fcf,
            'irr': self._proxy_irr,
            'net_debt': self._proxy_net_debt,
            'roe_real': self._proxy_roe_real,
        }
        fn = dispatch.get(metric)
        if fn:
            try:
                return fn()
            except Exception as e:
                logger.warning(f"[Solver] proxy {metric} failed: {e}")
        return None

    # ── 代理求解方法 ────────────────────────────────────────

    def _proxy_leverage(self) -> Optional[Dict]:
        """资产负债率：PDF → panel原始重算 → 已知组件方向性推断"""
        summary = []
        data = {}
        caveats = []
        quality = None

        # Path 1: PDF直接提取
        pdf_alr = self._pdf_val('asset_liability_ratio')
        pdf_ta = self._pdf_val('total_assets')
        pdf_tl = self._pdf_val('total_liabilities')
        if pdf_alr:
            summary.append(f"📋 资产负债率(年报PDF): {pdf_alr:.2%}")
            data['leverage_pdf'] = pdf_alr
            quality = 'exact'
            if pdf_ta:
                summary.append(f"  总资产: {pdf_ta/1e8:.1f}亿")
                data['total_assets_pdf'] = pdf_ta
            if pdf_tl:
                summary.append(f"  总负债: {pdf_tl/1e8:.1f}亿")
                data['total_liabilities_pdf'] = pdf_tl
            caveats.append('数据来源: 年报PDF直接提取，为报告期末值')
        elif pdf_ta and pdf_tl:
            alr = pdf_tl / pdf_ta
            summary.append(f"📋 资产负债率(年报PDF重算): {alr:.2%} = 总负债{pdf_tl/1e8:.1f}亿 / 总资产{pdf_ta/1e8:.1f}亿")
            data['leverage_pdf_calc'] = alr
            data['total_assets_pdf'] = pdf_ta
            data['total_liabilities_pdf'] = pdf_tl
            quality = 'exact'
            caveats.append('从年报PDF中的总资产和总负债重新计算')

        # Path 2: panel原始字段重算
        if quality is None:
            panel_ta = self._latest('totalAssets')
            panel_tl = self._latest('totalLiability')
            if panel_ta and panel_tl and panel_ta > 0:
                alr = panel_tl / panel_ta
                summary.append(f"资产负债率(panel重算): {alr:.2%}")
                data['leverage_panel_calc'] = alr
                quality = 'exact'

        # Path 3: 方向性推断 — 从已知组件拼凑
        if quality is None:
            evidence = []
            cr = self._latest('currentRatio')
            if cr is not None:
                evidence.append(f"流动比率={cr:.2f}")
                if cr < 1.0:
                    evidence.append("(流动资产不足以覆盖流动负债)")
            qr = self._latest('quickRatio')
            if qr is not None:
                evidence.append(f"速动比率={qr:.2f}")
            cash_r = self._latest('cashRatio')
            if cash_r is not None:
                evidence.append(f"现金比率={cash_r:.2f}")

            # PDF有息负债数据
            ibd = self._pdf_val('interest_bearing_debt')
            cash = self._pdf_val('cash_and_equivalents')
            if ibd:
                evidence.append(f"有息负债={ibd/1e8:.1f}亿(PDF)")
            if cash:
                evidence.append(f"货币资金={cash/1e8:.1f}亿(PDF)")

            if evidence:
                # 方向性判断
                direction = '未知'
                if cr is not None:
                    if cr < 0.6:
                        direction = '高杠杆方向基本成立（流动比率极低）'
                    elif cr < 1.0:
                        direction = '偏高杠杆（流动比率<1）'
                    elif cr > 2.0:
                        direction = '杠杆相对可控（流动比率充裕）'
                    else:
                        direction = '杠杆水平需进一步验证'

                summary.append(f"⚠️ 无法精确计算资产负债率，但方向性证据如下:")
                summary.append(f"  已知信息: {'; '.join(evidence)}")
                summary.append(f"  方向性判断: {direction}")
                data['leverage_direction'] = direction
                data['leverage_evidence'] = evidence
                quality = 'directional'
                caveats.append('无法给出精确资产负债率，仅为方向性推断')

        if not summary:
            return None

        data['_proxy_quality'] = quality
        return {'summary': summary, 'data': data, 'caveats': caveats}

    def _proxy_interest_coverage(self) -> Optional[Dict]:
        """利息保障倍数：PDF → EBIT近似(利润总额+财务费用) → 方向性"""
        summary = []
        data = {}
        caveats = []
        quality = None

        # Path 1: PDF已计算好
        icr_pdf = self._pdf_val('interest_coverage_ratio')
        if icr_pdf:
            summary.append(f"📋 利息保障倍数(年报PDF): {icr_pdf:.2f}x")
            data['icr_pdf'] = icr_pdf
            quality = 'approximate'
            caveats.append('EBIT近似=全年净利润+财务费用，与标准EBIT有差异')
            # 补充细节
            np_ = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
            fin_exp = self._pdf_val('financial_expense')
            int_exp = self._pdf_val('interest_expense')
            if np_ and fin_exp:
                summary.append(f"  净利润={np_/1e8:.2f}亿, 财务费用={fin_exp/1e8:.2f}亿")
            if int_exp:
                summary.append(f"  利息支出={int_exp/1e8:.2f}亿")

        # Path 2: 从PDF组件近似计算
        if quality is None:
            np_ = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
            fin_exp = self._pdf_val('financial_expense')
            int_exp = self._pdf_val('interest_expense')

            if np_ and int_exp and int_exp > 0:
                ebit_approx = np_ + (fin_exp or 0)
                icr = ebit_approx / int_exp
                summary.append(f"利息保障倍数(近似): {icr:.2f}x")
                summary.append(f"  近似EBIT = 净利润{np_/1e8:.2f}亿 + 财务费用{(fin_exp or 0)/1e8:.2f}亿 = {ebit_approx/1e8:.2f}亿")
                summary.append(f"  利息支出 = {int_exp/1e8:.2f}亿")
                data['icr_approx'] = icr
                data['ebit_approx'] = ebit_approx
                quality = 'approximate'
                caveats.append('EBIT=净利润+财务费用（近似），真实EBIT还应加回所得税')
            elif np_ and fin_exp and fin_exp > 0:
                # 没有利息支出，用财务费用近似
                ebit_approx = np_ + fin_exp
                icr = ebit_approx / fin_exp
                summary.append(f"利息保障倍数(粗估): {icr:.2f}x")
                summary.append(f"  ⚠️ 用财务费用{fin_exp/1e8:.2f}亿代替利息支出（可能包含汇兑损益等）")
                data['icr_rough'] = icr
                quality = 'approximate'
                caveats.append('财务费用≠利息支出，包含汇兑损益等，ICR可能偏低')

        # Path 3: 方向性推断
        if quality is None:
            ibd = self._pdf_val('interest_bearing_debt')
            np_ = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
            if ibd and np_:
                # 假设平均利率4%~6%估算利息区间
                int_low = ibd * 0.04
                int_high = ibd * 0.06
                if np_ > 0:
                    icr_high = np_ / int_low if int_low > 0 else None
                    icr_low = np_ / int_high if int_high > 0 else None
                    summary.append(f"⚠️ 利息保障倍数(区间估计):")
                    summary.append(f"  有息负债={ibd/1e8:.1f}亿, 净利润={np_/1e8:.2f}亿")
                    summary.append(f"  假设平均利率4%~6%:")
                    if icr_low and icr_high:
                        summary.append(f"  ICR估计区间: {icr_low:.1f}x ~ {icr_high:.1f}x")
                        data['icr_range'] = [round(icr_low, 2), round(icr_high, 2)]
                    quality = 'directional'
                    caveats.append('基于假设利率区间的粗估，误差可能较大')

        if not summary:
            return None

        data['_proxy_quality'] = quality
        return {'summary': summary, 'data': data, 'caveats': caveats}

    def _proxy_dividend_yield(self) -> Optional[Dict]:
        """股息率：PDF分红数据 → DPS+股价 → 方向性"""
        summary = []
        data = {}
        caveats = []
        quality = None

        close = self._latest('close', daily=True)
        total_share = self._latest('totalShare')

        # Path 1: PDF有每股派息
        dps = self._pdf_val('dividend_per_share')
        if dps and close and close > 0:
            div_yield = dps / close * 100
            summary.append(f"📋 股息率: {div_yield:.2f}%")
            summary.append(f"  每股派息={dps:.4f}元, 股价={close:.2f}元")
            data['dividend_yield_pct'] = div_yield
            data['dps'] = dps
            quality = 'exact'
            caveats.append('股息率=每股派息/当前股价，基于最近一期分红')

        # Path 2: PDF有分红总额
        if quality is None:
            total_div = self._pdf_val('total_dividend')
            if total_div and total_share and total_share > 0 and close and close > 0:
                dps_calc = total_div / total_share
                div_yield = dps_calc / close * 100
                market_cap = close * total_share
                payout = total_div / (self._pdf_val('attr_net_profit') or self._pdf_val('net_profit') or 1) * 100
                summary.append(f"股息率(推算): {div_yield:.2f}%")
                summary.append(f"  分红总额={total_div/1e8:.2f}亿, 总股本={total_share/1e8:.2f}亿股")
                summary.append(f"  推算每股派息={dps_calc:.4f}元, 股价={close:.2f}元")
                np_val = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
                if np_val and np_val > 0:
                    payout = total_div / np_val * 100
                    summary.append(f"  分红率(派息率): {payout:.1f}%")
                    data['payout_ratio_pct'] = payout
                data['dividend_yield_pct'] = div_yield
                data['dps_calc'] = dps_calc
                data['total_dividend'] = total_div
                quality = 'approximate'
                caveats.append('分红总额从年报提取，可能含特别派息')

        # Path 3: 方向性 — 只知道有分红但无法精确算
        if quality is None:
            total_div = self._pdf_val('total_dividend')
            np_val = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
            if total_div:
                summary.append(f"⚠️ 已知分红总额: {total_div/1e8:.2f}亿")
                if np_val and np_val > 0:
                    payout = total_div / np_val * 100
                    summary.append(f"  分红率: {payout:.1f}%")
                    data['payout_ratio_pct'] = payout
                summary.append(f"  缺少总股本或股价，无法精确计算股息率")
                quality = 'directional'
            elif np_val:
                summary.append(f"⚠️ 未从年报中提取到分红数据")
                summary.append(f"  已知净利润={np_val/1e8:.2f}亿，可参考行业平均分红率估算")
                quality = 'directional'

        if not summary:
            return None

        data['_proxy_quality'] = quality
        return {'summary': summary, 'data': data, 'caveats': caveats}

    def _proxy_roic(self) -> Optional[Dict]:
        """ROIC：ROE+资本结构代理 → 方向性"""
        summary = []
        data = {}
        caveats = []

        roe = self._latest('roeAvg')
        pdf_ta = self._pdf_val('total_assets')
        pdf_tl = self._pdf_val('total_liabilities')
        pdf_np = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
        ibd = self._pdf_val('interest_bearing_debt')
        cash = self._pdf_val('cash_and_equivalents')

        # Path 1: 从PDF数据近似计算 ROIC = NOPAT / (Equity + Net Debt)
        if pdf_np and pdf_ta and pdf_tl:
            equity = pdf_ta - pdf_tl
            net_debt = (ibd - cash) if ibd else pdf_tl  # 粗略
            invested_capital = equity + net_debt if net_debt > 0 else equity
            if invested_capital > 0:
                # NOPAT ≈ 净利润（忽略税盾，近似）
                roic_approx = pdf_np / invested_capital * 100
                summary.append(f"ROIC(近似): {roic_approx:.2f}%")
                summary.append(f"  NOPAT≈净利润{pdf_np/1e8:.2f}亿 (未调整税盾)")
                summary.append(f"  投入资本≈净资产{equity/1e8:.1f}亿 + 净负债{net_debt/1e8:.1f}亿 = {invested_capital/1e8:.1f}亿")
                data['roic_approx_pct'] = roic_approx
                data['invested_capital'] = invested_capital
                caveats.append('ROIC=净利润/(净资产+净有息负债)，未调整税盾和非经营资产，与标准ROIC有偏差')

                if roe:
                    summary.append(f"  对比: ROE={roe:.2f}%")
                    data['roe_panel'] = roe
                    if abs(roic_approx) > 0.1:
                        spread = roe - roic_approx
                        summary.append(f"  ROE-ROIC利差={spread:+.2f}pp ({'杠杆放大' if spread > 0 else '杠杆拖累'})")

                data['_proxy_quality'] = 'approximate'
                return {'summary': summary, 'data': data, 'caveats': caveats}

        # Path 2: 仅有ROE，给出方向性替代
        if roe is not None:
            summary.append(f"⚠️ 无法精确计算ROIC，但ROE可作为代理指标:")
            summary.append(f"  ROE = {roe:.2f}%")

            gp = self._latest('gpMargin')
            if gp is not None:
                summary.append(f"  毛利率 = {gp:.1f}%")
                data['gross_margin'] = gp

            # 资本密集度推断
            if pdf_ta and pdf_np and pdf_np > 0:
                asset_turnover = pdf_np / pdf_ta  # 粗略资产周转
                summary.append(f"  资产周转率(粗估) = {asset_turnover:.3f}")
                summary.append(f"  对于资本密集行业，ROIC通常低于ROE（因有息负债放大ROE）")

            data['roe_panel'] = roe
            data['_proxy_quality'] = 'directional'
            caveats.append('ROIC不可得时ROE是最常用代理，但高杠杆公司ROE会显著高估真实资本回报')
            return {'summary': summary, 'data': data, 'caveats': caveats}

        return None

    def _proxy_peg(self) -> Optional[Dict]:
        """PEG：PE/增速估算"""
        summary = []
        data = {}
        caveats = []

        pe = self._latest('peTTM', daily=True)
        yoy_ni = self._latest('YOYNI')
        yoy_pni = self._latest('YOYPNI')

        if pe is None or pe <= 0:
            return None

        data['pe_ttm'] = pe

        # Path 1: 直接用扣非增速
        growth = yoy_pni if yoy_pni is not None else yoy_ni
        growth_label = '扣非净利增速' if yoy_pni is not None else '净利增速'

        if growth is not None and growth > 1:
            peg = pe / growth
            summary.append(f"PEG(近似) = {peg:.2f}")
            summary.append(f"  PE(TTM)={pe:.1f}x / {growth_label}={growth:.1f}% = {peg:.2f}")
            data['peg_approx'] = peg
            data['growth_used'] = growth
            data['growth_label'] = growth_label
            caveats.append(f'PEG基于当期{growth_label}，非未来预期增速。周期股/低增长股PEG可能失真')
            data['_proxy_quality'] = 'approximate'
        elif growth is not None:
            summary.append(f"⚠️ PEG失效: {growth_label}={growth:.1f}%")
            summary.append(f"  增速≤0或极低时PEG无意义，PE(TTM)={pe:.1f}x")
            # 尝试用行业增速
            ind_growth = self.industry_context.get('financials', {}).get('industry_growth_median')
            if ind_growth and ind_growth > 1:
                peg_ind = pe / ind_growth
                summary.append(f"  参考行业增速{ind_growth:.1f}%: 隐含PEG={peg_ind:.2f}")
                data['peg_industry_proxy'] = peg_ind
            data['_proxy_quality'] = 'directional'
            caveats.append('当期增速失效，PEG仅供参考')
        else:
            summary.append(f"⚠️ 缺少增速数据，无法计算PEG")
            summary.append(f"  PE(TTM)={pe:.1f}x")
            data['_proxy_quality'] = 'directional'

        return {'summary': summary, 'data': data, 'caveats': caveats}

    def _proxy_fcf(self) -> Optional[Dict]:
        """自由现金流：CFO-CAPEX → PDF数据 → 方向性"""
        summary = []
        data = {}
        caveats = []

        # Path 1: PDF有经营现金流
        cfo = self._pdf_val('operating_cash_flow') or self._pdf_val('cfo')
        capex = self._pdf_val('capital_expenditure') or self._pdf_val('capex')

        if cfo:
            data['cfo_pdf'] = cfo
            summary.append(f"经营活动现金流(年报): {cfo/1e8:.2f}亿")

            if capex:
                fcf = cfo - abs(capex)
                summary.append(f"资本开支(年报): {abs(capex)/1e8:.2f}亿")
                summary.append(f"自由现金流(近似) = CFO - CAPEX = {fcf/1e8:.2f}亿")
                data['fcf_approx'] = fcf
                data['capex_pdf'] = abs(capex)
                data['_proxy_quality'] = 'approximate'
                caveats.append('FCF=经营现金流-资本开支，未扣除维持性资本开支与扩张性资本开支的区别')
            else:
                summary.append(f"⚠️ 缺少资本开支数据，无法计算FCF")
                summary.append(f"  方向性: CFO={cfo/1e8:.2f}亿，{'正向现金流' if cfo > 0 else '经营现金为负'}")
                data['_proxy_quality'] = 'directional'

        # Path 2: panel中有CFO质量指标
        if not cfo:
            cfo_q_series = self._get_series('cfo_quality', 8)
            np_val = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
            clean_cfo_q = [v for v in cfo_q_series if v is not None]
            if clean_cfo_q and np_val:
                avg_cfo_q = np.mean(clean_cfo_q)
                est_cfo = np_val * avg_cfo_q
                summary.append(f"⚠️ 自由现金流(粗估):")
                summary.append(f"  CFO/净利润历史均值={avg_cfo_q:.2f}")
                summary.append(f"  估算CFO ≈ 净利润{np_val/1e8:.2f}亿 × {avg_cfo_q:.2f} = {est_cfo/1e8:.2f}亿")
                data['est_cfo'] = est_cfo
                data['cfo_quality_avg'] = avg_cfo_q
                data['_proxy_quality'] = 'directional'
                caveats.append('CFO基于历史CFO/净利润比率估算，仅为方向性参考')

        if not summary:
            return None

        return {'summary': summary, 'data': data, 'caveats': caveats}

    def _proxy_irr(self) -> Optional[Dict]:
        """项目IRR：无法直接计算，但可提供替代路径逼近"""
        summary = []
        data = {}
        caveats = []

        roe = self._latest('roeAvg')
        gp = self._latest('gpMargin')
        np_margin = self._latest('npMargin')
        pdf_np = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
        pdf_ta = self._pdf_val('total_assets')

        summary.append(f"⚠️ 项目IRR无法从公开报表直接计算，以下为替代路径逼近:")
        summary.append(f"")

        # 替代路径1: 整体ROE/ROA作为资本回报代理
        if roe is not None:
            summary.append(f"  【替代指标1】整体ROE = {roe:.2f}%")
            summary.append(f"    ROE反映股东权益回报，可作为项目回报的上限参考")
            data['roe'] = roe

        if pdf_np and pdf_ta and pdf_ta > 0:
            roa = pdf_np / pdf_ta * 100
            summary.append(f"  【替代指标2】ROA(年报) = {roa:.2f}%")
            summary.append(f"    ROA更接近项目真实回报（不含杠杆放大效应）")
            data['roa_approx'] = roa

        # 替代路径2: 毛利率/净利率趋势
        if gp is not None:
            summary.append(f"  【替代指标3】毛利率 = {gp:.1f}%, 净利率 = {np_margin:.1f}%" if np_margin else f"  【替代指标3】毛利率 = {gp:.1f}%")
            summary.append(f"    新业务毛利率趋势可辅助判断新项目盈利能力")

        # 替代路径3: 行业可比
        summary.append(f"")
        summary.append(f"  【建议的替代分析路径】:")
        summary.append(f"    1. 管理层是否在年报/投资者交流中提到过预期收益率？")
        summary.append(f"    2. 已投运同类项目的实际盈利表现？")
        summary.append(f"    3. 同行业可比公司的公开项目IRR数据？")
        summary.append(f"    4. 行业协会/研究机构发布的基准IRR区间？")

        data['_proxy_quality'] = 'directional'
        caveats.append('项目IRR需要现金流折现模型和具体项目数据，公开报表无法直接获得')
        caveats.append('ROE/ROA可作为资本回报的方向性参考，但与项目级IRR有本质区别')

        return {'summary': summary, 'data': data, 'caveats': caveats}

    def _proxy_net_debt(self) -> Optional[Dict]:
        """有息负债/净负债：PDF组件拼接"""
        summary = []
        data = {}
        caveats = []

        ibd = self._pdf_val('interest_bearing_debt')
        net_ibd = self._pdf_val('net_interest_bearing_debt')
        cash = self._pdf_val('cash_and_equivalents')
        stb = self._pdf_val('short_term_borrowing')
        ltb = self._pdf_val('long_term_borrowing')
        bonds = self._pdf_val('bonds_payable')

        if ibd:
            summary.append(f"📋 有息负债(年报PDF): {ibd/1e8:.1f}亿")
            data['interest_bearing_debt'] = ibd
            # 组件明细
            components = []
            if stb: components.append(f"短期借款{stb/1e8:.1f}亿")
            if ltb: components.append(f"长期借款{ltb/1e8:.1f}亿")
            if bonds: components.append(f"应付债券{bonds/1e8:.1f}亿")
            if components:
                summary.append(f"  构成: {' + '.join(components)}")
            if cash:
                summary.append(f"  货币资金: {cash/1e8:.1f}亿")
                data['cash'] = cash
            if net_ibd is not None:
                summary.append(f"  净有息负债: {net_ibd/1e8:.1f}亿")
                data['net_interest_bearing_debt'] = net_ibd

            pdf_ta = self._pdf_val('total_assets')
            if pdf_ta:
                ibd_ratio = ibd / pdf_ta
                summary.append(f"  有息负债率: {ibd_ratio:.1%}")
                data['ibd_ratio'] = ibd_ratio

            data['_proxy_quality'] = 'exact'
            caveats.append('有息负债=短借+长借+应付债券+长期应付款，从年报PDF提取')
            return {'summary': summary, 'data': data, 'caveats': caveats}

        return None

    def _proxy_roe_real(self) -> Optional[Dict]:
        """真实ROE：从PDF净利润和净资产重算"""
        summary = []
        data = {}
        caveats = []

        pdf_np = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
        pdf_ta = self._pdf_val('total_assets')
        pdf_tl = self._pdf_val('total_liabilities')

        if pdf_np and pdf_ta and pdf_tl:
            equity = pdf_ta - pdf_tl
            if equity > 0:
                roe = pdf_np / equity * 100
                summary.append(f"📋 ROE(年报PDF重算): {roe:.2f}%")
                summary.append(f"  归母净利润={pdf_np/1e8:.2f}亿, 净资产={equity/1e8:.1f}亿")
                data['roe_pdf_calc'] = roe
                data['equity_pdf'] = equity

                panel_roe = self._latest('roeAvg')
                if panel_roe is not None:
                    summary.append(f"  panel中ROE={panel_roe:.4f}%")
                    if abs(roe) > 1 and abs(panel_roe) < 1:
                        summary.append(f"  ⚠️ panel的ROE可能是小数形式（{panel_roe:.4f}=约{panel_roe*100:.2f}%?）")

                data['_proxy_quality'] = 'exact'
                caveats.append('简单ROE=期末净利润/期末净资产，与加权ROE有差异')
                return {'summary': summary, 'data': data, 'caveats': caveats}

        return None

    # ══════════════════════════════════════════════════════════
    # 第三层：问题重构与方向性回答
    # ══════════════════════════════════════════════════════════

    # 问题真正意图映射（当所有精确/近似路径都失败时使用）
    _REFRAME_MAP = {
        'leverage': {
            'real_intent': '公司的财务杠杆是否处于危险水平？偿债能力是否足够？',
            'alternative_questions': [
                '流动比率和速动比率如何？短期偿债有无压力？',
                '有息负债规模和货币资金储备如何？',
                '经营现金流能否覆盖利息支出？',
                '与同行业相比杠杆水平处于什么位置？',
            ],
        },
        'interest_coverage': {
            'real_intent': '公司的盈利能否安全地覆盖利息支出？',
            'alternative_questions': [
                '经营现金流与财务费用的比率如何？',
                '近几年财务费用占营业利润的比例趋势？',
                '有息负债规模与盈利规模的对比？',
            ],
        },
        'dividend_yield': {
            'real_intent': '公司的分红回报是否有吸引力？分红政策是否可持续？',
            'alternative_questions': [
                '公司历年分红政策和承诺是怎样的？',
                '盈利水平和现金流是否支撑持续分红？',
                '与同行或存款利率相比回报如何？',
            ],
        },
        'irr': {
            'real_intent': '新业务/新项目能否带来足够高的资本回报？',
            'alternative_questions': [
                '新业务分部的毛利率、净利率趋势如何？',
                '管理层对新项目的预期回报有何表态？',
                '已投运项目的实际经营效率如何？',
                '同类型项目在行业中的通常回报率区间？',
            ],
        },
        'roic': {
            'real_intent': '公司创造的价值是否超过其资本成本？',
            'alternative_questions': [
                'ROE与行业平均水平相比如何？',
                '毛利率和资产周转率的趋势？',
                '经营现金流与资本开支的关系？',
            ],
        },
    }

    def _reframe_and_approximate(self, question: str, metrics: List[str]) -> Optional[Dict]:
        """
        第三层：当精确和近似路径都失败时，重构问题提供方向性分析。

        不是说"算不了"就结束，而是告诉专家：
        - 这个问题真正想判断的是什么
        - 有哪些替代分析路径
        - 现有数据能支撑什么方向性结论
        """
        summary = []
        data = {}
        caveats = []

        for metric in metrics:
            reframe = self._REFRAME_MAP.get(metric)
            if not reframe:
                continue

            summary.append(f"🔄 **问题重构** — 原始指标({metric})无法精确计算")
            summary.append(f"  真正要判断的是: {reframe['real_intent']}")
            summary.append(f"")
            summary.append(f"  可替代的分析路径:")
            for i, alt_q in enumerate(reframe['alternative_questions'], 1):
                summary.append(f"    {i}. {alt_q}")

            # 尝试用现有数据给出部分方向性回答
            partial = self._gather_directional_evidence(metric)
            if partial:
                summary.append(f"")
                summary.append(f"  现有数据支撑的方向性结论:")
                summary.extend(f"    {line}" for line in partial)

        if not summary:
            return None

        data['_proxy_quality'] = 'reframed'
        caveats.append('以上为问题重构后的方向性分析，非精确数值回答')

        return {
            'answered': True,
            'resolve_level': 'REFRAMED',
            'answer_quality': 'reframed',
            'summary': summary,
            'data': data,
            'caveats': caveats,
        }

    def _gather_directional_evidence(self, metric: str) -> List[str]:
        """收集某个指标方向上的所有可用证据"""
        lines = []

        if metric in ('leverage', 'interest_coverage', 'net_debt'):
            cr = self._latest('currentRatio')
            if cr is not None:
                health = '危险' if cr < 0.6 else '偏紧' if cr < 1.0 else '正常' if cr < 2.0 else '充裕'
                lines.append(f"- 流动比率={cr:.2f} ({health})")
            qr = self._latest('quickRatio')
            if qr is not None:
                lines.append(f"- 速动比率={qr:.2f}")
            ibd = self._pdf_val('interest_bearing_debt')
            if ibd:
                lines.append(f"- 有息负债={ibd/1e8:.1f}亿(年报)")
            cash = self._pdf_val('cash_and_equivalents')
            if cash:
                lines.append(f"- 货币资金={cash/1e8:.1f}亿(年报)")

        elif metric == 'dividend_yield':
            np_ = self._pdf_val('attr_net_profit') or self._pdf_val('net_profit')
            if np_:
                lines.append(f"- 净利润={np_/1e8:.2f}亿")
            cfo_q = self._get_series('cfo_quality', 4)
            clean_q = [v for v in cfo_q if v is not None]
            if clean_q:
                lines.append(f"- CFO/净利润近4季均值={np.mean(clean_q):.2f} ({'可支撑分红' if np.mean(clean_q) > 0.7 else '分红可持续性存疑'})")

        elif metric == 'irr':
            roe = self._latest('roeAvg')
            if roe is not None:
                lines.append(f"- 整体ROE={roe:.2f}% (新项目IRR通常不高于整体ROE)")
            gp = self._latest('gpMargin')
            if gp is not None:
                lines.append(f"- 毛利率={gp:.1f}%")

        elif metric == 'roic':
            roe = self._latest('roeAvg')
            if roe is not None:
                lines.append(f"- ROE={roe:.2f}% (高杠杆下ROIC通常低于ROE)")

        return lines

    # ══════════════════════════════════════════════════════════
    # 工具方法
    # ══════════════════════════════════════════════════════════

    def _cannot_answer(self, question: str, reason: str) -> Dict:
        """
        智能兜底：在真正放弃前，尝试代理变量和问题重构。

        三层求解链:
          1. 代理变量（_resolve_with_proxies）
          2. 问题重构（_reframe_and_approximate）
          3. 诚实说明能力边界
        """
        # 第二层：尝试代理变量
        proxy_result = self._resolve_with_proxies(question)
        if proxy_result:
            proxy_result.setdefault('caveats', [])
            proxy_result['caveats'].insert(0, f'原始问题无法直接回答({reason})，以下为代理变量/近似求解')
            proxy_result['resolve_level'] = 'PROXY'
            return proxy_result

        # 第三层：问题重构
        metrics = self._detect_target_metrics(question)
        if metrics:
            reframe_result = self._reframe_and_approximate(question, metrics)
            if reframe_result:
                reframe_result.setdefault('caveats', [])
                reframe_result['caveats'].insert(0, f'原始问题无法直接回答({reason})，已重构为方向性分析')
                reframe_result['resolve_level'] = 'REFRAMED'
                return reframe_result

        # 三层都失败，诚实说明
        return {
            'answered': False,
            'resolve_level': 'FAILED',
            'summary': [f"❌ 无法回答: {reason}"],
            'data': {},
            'caveats': [],
            'unanswered_reason': reason,
        }

    def _latest(self, field: str, daily: bool = False):
        src = self.df if daily else self._quarterly
        if field not in src.columns or src.empty:
            return None
        v = src[field].iloc[-1]
        return float(v) if pd.notna(v) else None

    def _pdf_val(self, field: str) -> Optional[float]:
        """从年报PDF提取的结构化字段中获取值"""
        v = self._pdf.get(field)
        if v is None or (isinstance(v, str) and v.startswith('_')):
            return None
        try:
            return float(v)
        except (ValueError, TypeError):
            return None

    def _get_series(self, field: str, quarters: int = 8) -> List:
        if field not in self._quarterly.columns:
            return []
        vals = self._quarterly[field].tail(quarters).tolist()
        return [float(v) if pd.notna(v) else None for v in vals]

    def _extract_number_from_question(self, question: str, unit: str = '亿') -> Optional[float]:
        """从问题文本中提取数字"""
        patterns = [
            rf'([\d.]+)\s*{unit}',
            rf'{unit}\s*([\d.]+)',
        ]
        for pat in patterns:
            m = re.search(pat, question)
            if m:
                try:
                    return float(m.group(1))
                except ValueError:
                    pass
        return None

    def _extract_growth_rate(self, question: str) -> Optional[float]:
        """从问题文本中提取增长率（百分比）"""
        patterns = [
            r'增长\s*(\d+)\s*%',
            r'增速\s*(\d+)\s*%',
            r'预增\s*(\d+)\s*%',
            r'(\d+)\s*%\s*增长',
            r'增长率\s*(\d+)\s*%',
        ]
        for pat in patterns:
            m = re.search(pat, question)
            if m:
                try:
                    return float(m.group(1))
                except ValueError:
                    pass
        return None
