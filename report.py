"""
报告生成模块
输出多人格投研报告和委员会纪要
"""
import pandas as pd
import logging
from typing import Dict, List, Any
import os
from datetime import datetime
import json
import config

logger = logging.getLogger(__name__)


class ReportGenerator:
    """报告生成器"""
    
    def __init__(self, output_dir: str = None):
        """
        初始化报告生成器
        
        Args:
            output_dir: 输出目录
        """
        self.output_dir = output_dir or os.path.join(config.OUTPUT_DIR, 'reports')
        os.makedirs(self.output_dir, exist_ok=True)
    
    def generate_stock_report(self,
                             code: str,
                             committee_report: Dict[str, Any],
                             asof_date: str) -> str:
        """
        生成单只股票的投研报告（决策卡片格式）。

        正式报告只保留：决策/置信度/3条主证据/1条失败路径/触发条件。
        expert-level reasoning_content 降级为调试附录，不进入正文。
        """
        research_opinions = committee_report.get('research_opinions', {})
        if not research_opinions:
            research_opinions = committee_report.get('member_opinions', {})

        research_decision = committee_report.get('research_decision', {})
        trading_decision  = committee_report.get('trading_decision', {})
        committee_decision = committee_report.get('committee_decision', {})

        action     = research_decision.get('action', committee_decision.get('action', 'N/A'))
        confidence = research_decision.get('confidence', committee_decision.get('confidence', 0))
        rank_score = research_decision.get('rank_score', committee_decision.get('rank_score', 0))
        votes      = research_decision.get('votes', {})

        # ── 汇聚全专家证据（最多3条去重） ─────────────────────────
        all_evidence: List[str] = []
        all_failure_paths: List[str] = []
        all_watch_conditions: List[str] = []
        expert_cards: List[str] = []

        for style_id, op in research_opinions.items():
            # 证据
            for ev in (op.get('evidence_cited') or [])[:2]:
                if ev and ev not in all_evidence:
                    all_evidence.append(ev)
            # 失败路径
            pfp = op.get('primary_failure_path', '')
            if pfp and pfp not in all_failure_paths:
                all_failure_paths.append(pfp)
            # 触发条件
            for wc in (op.get('watch_conditions') or [])[:2]:
                if wc and wc not in all_watch_conditions:
                    all_watch_conditions.append(wc)

            # 专家简卡（thesis + 最关键证据）
            dec   = op.get('decision', '?')
            conf  = op.get('confidence', 0)
            thesis = (op.get('thesis') or '')[:120]
            ev1   = (op.get('evidence_cited') or [''])[0]
            expert_cards.append(
                f"| {style_id} | {dec} | {conf:.0%} | {thesis}… | {ev1} |"
            )

        top_evidence     = all_evidence[:3]
        top_failure_path = all_failure_paths[0] if all_failure_paths else '暂无'
        top_watch        = all_watch_conditions[:3]

        # ── 主拒绝因子轴（REJECT/WATCH 时）────────────────────────
        rejection_axis = research_decision.get('rejection_axis', {})
        primary_factors = rejection_axis.get('primary_factors', [])
        evidence_gaps   = rejection_axis.get('evidence_gaps', all_watch_conditions[:3])

        # ── 状态标签 ───────────────────────────────────────────────
        _state_label = {
            'BUY':    '✅ BUY — 全条件满足，路由交易层',
            'SETUP':  '⏳ SETUP — 逻辑成立，等待触发器',
            'WATCH':  '👁 WATCH — 进入观察池，证据待补',
            'REJECT': '❌ REJECT — 逻辑不成立',
            'HOLD':   '👁 WATCH（兼容）',
        }.get(action, action)

        # ── 报告正文 ───────────────────────────────────────────────
        lines = [
            f"# 投研委员会决策卡 — {code}",
            f"**分析日期**: {asof_date}　**生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            "",
            "---",
            "",
            "## 委员会决策",
            f"| 字段 | 值 |",
            f"|------|-----|",
            f"| **决策** | **{_state_label}** |",
            f"| 置信度 | {confidence:.1%} |",
            f"| 综合评分 | {rank_score:.0f}/100 |",
            f"| 投票分布 | " + " / ".join(f"{k}={v}" for k, v in votes.items() if v > 0) + " |",
            "",
            "## 三条主证据",
        ]
        for i, ev in enumerate(top_evidence, 1):
            lines.append(f"{i}. {ev}")
        if not top_evidence:
            lines.append("_暂无汇聚证据_")

        lines += [
            "",
            "## 核心失败路径",
            f"> {top_failure_path}",
            "",
        ]

        # 触发条件（SETUP/WATCH）
        if action in ('SETUP', 'WATCH') and top_watch:
            lines += ["## 进阶触发条件（满足则重评）"]
            for wc in top_watch:
                lines.append(f"- {wc}")
            lines.append("")

        # 拒绝因子轴（REJECT/WATCH）
        if action in ('REJECT', 'WATCH') and primary_factors:
            lines += ["## 主拒绝因子分析"]
            for f in primary_factors[:3]:
                lines.append(f"- {f}")
            if evidence_gaps:
                lines.append("")
                lines.append("**待补证据**（若改变则重评）:")
                for g in evidence_gaps[:3]:
                    lines.append(f"  * {g}")
            lines.append("")

        # 交易层信号（仅BUY时）
        if action == 'BUY' and trading_decision and trading_decision.get('action') != 'SKIP':
            td = trading_decision
            lines += [
                "## 交易信号",
                f"| 字段 | 值 |",
                f"|------|-----|",
                f"| 入场价 | {td.get('entry_price', 'N/A')} 元 |",
                f"| 止损价 | {td.get('stop_loss', 'N/A')} 元 |",
                f"| 仓位 | {td.get('position_size', 0)*100:.1f}% |",
                "",
            ]
        elif action != 'BUY':
            reason = (trading_decision or {}).get('reason', '') or ''
            if reason:
                lines += ["## 交易层", f"⏸ 跳过　理由: {reason[:120]}", ""]

        # ── 专家简卡表格（附录，替代冗长的 reasoning_content）───
        lines += [
            "---",
            "",
            "## 专家简报（附录）",
            "| 专家 | 决策 | 置信度 | 核心逻辑摘要 | 第一证据 |",
            "|------|------|--------|------------|---------|",
        ]
        lines += expert_cards
        lines.append("")

        return "\n".join(lines)
    
    def generate_committee_minutes(self,
                                   signals_history: List[Dict],
                                   metrics: Dict[str, float] = None) -> str:
        """
        生成组合层面的委员会纪要
        
        Args:
            signals_history: 信号历史
            metrics: 回测指标
        
        Returns:
            Markdown 格式的纪要
        """
        minutes = f"""# 投资委员会纪要

## 概览
- **报告生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
- **调仓次数**: {len(signals_history)}
- **策略类型**: Multi-Agent 委员会决策

---

## 回测绩效

"""
        
        if metrics:
            minutes += f"""- **总收益率**: {metrics.get('total_return', 0):.2%}
- **年化收益率**: {metrics.get('annual_return', 0):.2%}
- **年化波动率**: {metrics.get('annual_volatility', 0):.2%}
- **夏普比率**: {metrics.get('sharpe_ratio', 0):.2f}
- **最大回撤**: {metrics.get('max_drawdown', 0):.2%}
- **卡尔玛比率**: {metrics.get('calmar_ratio', 0):.2f}
- **胜率**: {metrics.get('win_rate', 0):.2%}
- **平均换手率**: {metrics.get('avg_turnover', 0):.2%}

"""
        
        minutes += "\n---\n\n## 调仓历史\n\n"
        
        for i, signal_dict in enumerate(signals_history, 1):
            date = signal_dict['date']
            if isinstance(date, pd.Timestamp):
                date_str = date.strftime('%Y-%m-%d')
            else:
                date_str = str(date)
            
            signals = signal_dict['signals']
            rejected = signal_dict.get('rejected', [])
            
            minutes += f"### 第 {i} 次调仓 ({date_str})\n\n"
            minutes += f"- **买入股票数**: {len(signals)}\n"
            minutes += f"- **拒绝股票数**: {len(rejected)}\n\n"
            
            if signals:
                minutes += "**持仓清单**:\n\n"
                minutes += "| 股票代码 | 权重 | 综合评分 | 置信度 |\n"
                minutes += "|---------|------|---------|--------|\n"
                
                for code, action, weight, report in signals:
                    decision = report['committee_decision']
                    score = decision.get('rank_score', 0)
                    conf = decision.get('confidence', 0)
                    minutes += f"| {code} | {weight:.2%} | {score:.0f} | {conf:.2f} |\n"
                
                minutes += "\n"
            
            # 风险汇总
            all_risks = []
            for code, action, weight, report in signals:
                risks = report['committee_decision'].get('dominant_risks', [])
                all_risks.extend(risks)
            
            if all_risks:
                risk_counts = {}
                for risk in all_risks:
                    risk_counts[risk] = risk_counts.get(risk, 0) + 1
                
                minutes += "**本期风险汇总**:\n"
                for risk, count in sorted(risk_counts.items(), key=lambda x: x[1], reverse=True):
                    minutes += f"- {risk}: {count} 次提及\n"
                minutes += "\n"
            
            minutes += "---\n\n"
        
        # 策略风格分析
        minutes += "\n## 策略风格分析\n\n"
        minutes += self._analyze_strategy_style(signals_history)
        
        return minutes
    
    def _analyze_strategy_style(self, signals_history: List[Dict]) -> str:
        """分析策略风格偏向"""
        style_votes = {}
        
        for signal_dict in signals_history:
            signals = signal_dict['signals']
            for code, action, weight, report in signals:
                opinions = report.get('member_opinions', {})
                for style_id, opinion in opinions.items():
                    if opinion.get('decision') == 'BUY':
                        style_votes[style_id] = style_votes.get(style_id, 0) + 1
        
        if not style_votes:
            return "暂无数据\n"
        
        total_votes = sum(style_votes.values())
        
        analysis = "各投资风格活跃度:\n\n"
        for style_id, votes in sorted(style_votes.items(), key=lambda x: x[1], reverse=True):
            pct = votes / total_votes
            analysis += f"- **{style_id}**: {votes} 票 ({pct:.1%})\n"
        
        # 判断主导风格
        top_style = max(style_votes.items(), key=lambda x: x[1])
        if top_style[1] / total_votes > 0.3:
            analysis += f"\n本期策略偏向 **{top_style[0]}** 风格。\n"
        else:
            analysis += f"\n本期策略较为均衡，无明显风格偏向。\n"
        
        return analysis
    
    def save_stock_reports(self, signals_history: List[Dict]):
        """保存所有股票报告（包括BUY和REJECT）"""
        total_reports = 0
        
        for signal_dict in signals_history:
            date = signal_dict['date']
            if isinstance(date, pd.Timestamp):
                date_str = date.strftime('%Y%m%d')
            else:
                date_str = str(date).replace('-', '')
            
            # 处理BUY信号
            signals = signal_dict['signals']
            for code, action, weight, report in signals:
                report_md = self.generate_stock_report(
                    code,
                    report,
                    date.strftime('%Y-%m-%d') if isinstance(date, pd.Timestamp) else str(date)
                )
                
                code_clean = code.replace('.', '_')
                filename = f"{date_str}_{code_clean}_BUY.md"
                filepath = os.path.join(self.output_dir, filename)
                
                with open(filepath, 'w', encoding='utf-8') as f:
                    f.write(report_md)
                total_reports += 1
            
            # 处理REJECT信号 - 新增
            rejected = signal_dict.get('rejected', [])
            for item in rejected:
                # 兼容旧格式(tuple)和新格式(dict)
                if isinstance(item, dict):
                    code = item['code']
                    report = item.get('committee_report')
                    if report:  # 只有当有完整报告时才生成
                        report_md = self.generate_stock_report(
                            code,
                            report,
                            date.strftime('%Y-%m-%d') if isinstance(date, pd.Timestamp) else str(date)
                        )
                        
                        code_clean = code.replace('.', '_')
                        filename = f"{date_str}_{code_clean}_REJECT.md"
                        filepath = os.path.join(self.output_dir, filename)
                        
                        with open(filepath, 'w', encoding='utf-8') as f:
                            f.write(report_md)
                        total_reports += 1
        
        logger.info(f"Saved {total_reports} stock reports (BUY + REJECT) to {self.output_dir}")
    
    def save_committee_minutes(self, 
                              signals_history: List[Dict],
                              metrics: Dict[str, float] = None):
        """保存委员会纪要"""
        minutes_md = self.generate_committee_minutes(signals_history, metrics)
        
        filename = f"committee_minutes_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        filepath = os.path.join(self.output_dir, filename)
        
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(minutes_md)
        
        logger.info(f"Saved committee minutes to {filepath}")


if __name__ == "__main__":
    # 测试代码
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    # 创建测试数据
    test_committee_report = {
        'stock': 'sh.603214',
        'asof': '2024-12-31',
        'member_opinions': {
            'buffett': {
                'agent': 'buffett',
                'decision': 'BUY',
                'confidence': 0.75,
                'thesis': '公司具有持久竞争优势',
                'evidence_cited': ['ROE', '自由现金流'],
                'trap_diagnosis': {
                    'narrative_bubble': False,
                    'financial_illusion': False,
                    'valuation_consensus': False,
                    'cycle_peak': False,
                    'crowded_trade': False,
                },
                'rank_score': 75,
            },
        },
        'committee_decision': {
            'action': 'BUY',
            'confidence': 0.75,
            'rank_score': 75,
            'votes': {'BUY': 1, 'HOLD': 0, 'REJECT': 0},
            'key_agreements': ['看好长期价值'],
            'key_disagreements': [],
            'dominant_risks': [],
            'trade_plan': {
                'stop_loss_pct': 0.15,
                'take_profit_pct': 0.30,
                'holding_horizon_days': 90,
            },
        },
    }
    
    generator = ReportGenerator()
    report = generator.generate_stock_report('sh.603214', test_committee_report, '2024-12-31')
    
    print(report)
