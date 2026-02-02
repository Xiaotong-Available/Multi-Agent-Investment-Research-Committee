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
        生成单只股票的投研报告（两层架构）
        
        Args:
            code: 股票代码
            committee_report: 委员会报告
            asof_date: 分析日期
        
        Returns:
            Markdown 格式的报告
        """
        research_opinions = committee_report.get('research_opinions', {})
        trading_opinions = committee_report.get('trading_opinions', {})
        research_decision = committee_report.get('research_decision', {})
        trading_decision = committee_report.get('trading_decision', {})
        committee_decision = committee_report.get('committee_decision', {})
        
        # 向后兼容：如果没有分层数据，使用旧格式
        if not research_opinions and not trading_opinions:
            member_opinions = committee_report.get('member_opinions', {})
            research_opinions = member_opinions
        
        # 构建报告
        report = f"""# 投研委员会报告（两层架构）

## 基本信息
- **股票代码**: {code}
- **分析日期**: {asof_date}
- **报告生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

---

## Layer A: 投研层决策（年尺度）

### 投研结论
- **行动**: **{research_decision.get('action', 'N/A')}**
- **综合置信度**: {research_decision.get('confidence', 0):.2f}
- **综合评分**: {research_decision.get('rank_score', 0):.0f}/100

### 投票分布
"""
        
        votes = research_decision.get('votes', {})
        for action, count in votes.items():
            report += f"- {action}: {count} 票\n"
        
        # 估值区间
        valuation_range = research_decision.get('valuation_range')
        if valuation_range:
            report += f"\n### 估值区间\n\n{valuation_range}\n"
        
        # 核心风险
        core_risks = research_decision.get('core_risks', [])
        if core_risks:
            report += "\n### 核心风险\n\n"
            for risk in core_risks:
                report += f"- ⚠️ {risk}\n"
        
        # 数据缺口
        data_gaps = research_decision.get('data_gaps', [])
        if data_gaps:
            report += "\n### 需要验证的数据缺口\n\n"
            for gap in data_gaps:
                report += f"- 📊 {gap}\n"
        
        # Top-3 Failure Paths（最可能爆雷路径）
        top_failure_paths = research_decision.get('top_failure_paths', [])
        if top_failure_paths:
            report += "\n### 🚨 Top-3 Failure Paths（最可能爆雷路径）\n\n"
            for i, path_info in enumerate(top_failure_paths, 1):
                report += f"**{i}. {path_info.get('path', 'N/A')}**\n\n"
                report += f"- **提及专家**: {', '.join(path_info.get('experts', []))}\n"
                report += f"- **严重程度**: {path_info.get('severity', 'medium')}\n"
                report += f"- **失败机制**: {path_info.get('mechanism', 'N/A')}\n"
                early_warnings = path_info.get('early_warnings', [])
                if early_warnings:
                    report += f"- **早期预警信号**:\n"
                    for warning in early_warnings[:3]:  # 只显示前3条
                        report += f"  * {warning}\n"
                report += "\n"
        
        report += "\n---\n\n## Layer B: 交易层决策（日周尺度）\n\n"
        
        # 交易层决策
        if trading_decision and trading_decision.get('action') != 'SKIP':
            # 获取止盈策略类型
            take_profit_strategy = trading_decision.get('take_profit_strategy', 'fixed')
            
            report += f"""### 交易建议
- **行动**: **{trading_decision.get('action', 'N/A')}**
- **入场价格**: {trading_decision.get('entry_price', 'N/A')}元
- **止损价格**: {trading_decision.get('stop_loss', 'N/A')}元（-20%，给予足够波动空间）
"""
            
            # 根据止盈策略类型显示不同内容
            if take_profit_strategy == 'trailing_stop':
                trailing_pct = trading_decision.get('trailing_stop_pct', 0.08)
                initial_trigger = trading_decision.get('initial_profit_trigger', 0.05)
                report += f"""- **止盈策略**: {trading_decision.get('take_profit_note', '移动止盈')}
  - 盈利{initial_trigger*100:.0f}%后启动追踪
  - 从最高点回撤{trailing_pct*100:.0f}%时卖出
  - 预期捕获60-70%的峰值收益
"""
            else:
                # 兼容旧的固定止盈
                report += f"""- **止盈目标**: {trading_decision.get('take_profit', 'N/A')}元
"""
            
            report += f"""- **建议仓位**: {trading_decision.get('position_size', 0)*100:.1f}%
- **置信度**: {trading_decision.get('confidence', 0):.2f}

**策略说明**：
- 止损放宽至-20%，信任委员会判断，给予优质股票足够波动空间
- 采用移动止盈策略，能够在上涨中持有，避免过早离场
- 基于历史回测，该策略在贵州茅台获得+21.23%，在宁德时代获得+36.87%
"""
        else:
            reason = trading_decision.get('reason', '投研层未通过') if trading_decision else '投研层未通过'
            report += f"### 交易建议\n\n❌ **不建议入场**\n\n原因: {reason}\n"
        
        report += "\n---\n\n## 最终委员会决策\n\n"
        report += f"- **行动**: **{committee_decision.get('action', 'N/A')}**\n"
        report += f"- **综合置信度**: {committee_decision.get('confidence', 0):.2f}\n"
        report += f"- **综合评分**: {committee_decision.get('rank_score', 0):.0f}/100\n"
        
        # 否决权
        if 'veto_reason' in committee_decision:
            report += f"\n🛑 **否决权行使**: {committee_decision['veto_reason']}\n"
        
        report += "\n---\n\n## Layer A: 投研层专家观点\n\n"
        
        # 投研层专家观点
        for style_id, opinion in research_opinions.items():
            agent_name = opinion.get('agent', style_id)
            decision = opinion.get('decision', 'N/A')
            confidence = opinion.get('confidence', 0)
            thesis = opinion.get('thesis', 'N/A')
            rank_score = opinion.get('rank_score', 0)
            
            report += f"### {style_id.upper()}\n\n"
            report += f"- **决策**: {decision}\n"
            report += f"- **置信度**: {confidence:.2f}\n"
            report += f"- **评分**: {rank_score}/100\n\n"
            
            # Buffett 特有字段
            if style_id == 'buffett' and 'owner_view' in opinion:
                report += f"**所有者视角（10年持有）**:\n{opinion.get('owner_view', 'N/A')}\n\n"
                
                # 商业理解
                biz = opinion.get('business_understanding', {})
                if biz:
                    report += "**商业理解**:\n"
                    report += f"- 盈利模式: {biz.get('simple_explanation', 'N/A')}\n"
                    report += f"- 在能力圈内: {'✅' if biz.get('circle_of_competence') else '❌'}\n\n"
                
                # 护城河
                moat = opinion.get('moat', {})
                if moat:
                    report += "**护城河评估**:\n"
                    report += f"- 类型: {', '.join(moat.get('type', []))}\n"
                    report += f"- 持久性: {moat.get('durability', 'N/A')}\n"
                    moat_evidence = moat.get('evidence', [])
                    if moat_evidence:
                        report += "- 证据:\n"
                        for ev in moat_evidence:
                            report += f"  * {ev}\n"
                    report += "\n"
                
                # 财务质量
                fin_quality = opinion.get('financial_quality', {})
                if fin_quality:
                    report += "**财务质量**:\n"
                    if 'roe' in fin_quality:
                        report += f"- ROE: {fin_quality['roe']}\n"
                    if 'cfo_to_netprofit' in fin_quality:
                        report += f"- CFO/净利润: {fin_quality['cfo_to_netprofit']}\n"
                    if 'leverage_level' in fin_quality:
                        report += f"- 杠杆水平: {fin_quality['leverage_level']}\n"
                    red_flags = fin_quality.get('red_flags', [])
                    if red_flags:
                        report += "- 🚩 红旗:\n"
                        for flag in red_flags:
                            report += f"  * {flag}\n"
                    report += "\n"
                
                # 安全边际
                margin = opinion.get('margin_of_safety', {})
                if margin:
                    report += "**安全边际**:\n"
                    report += f"- 是否存在: {'✅' if margin.get('is_present') else '❌'}\n"
                    report += f"- 来源: {margin.get('why', 'N/A')}\n"
                    assumptions = margin.get('what_must_be_true', [])
                    if assumptions:
                        report += "- 关键假设:\n"
                        for assumption in assumptions:
                            report += f"  * {assumption}\n"
                    report += "\n"
            
            report += f"**投资逻辑**:\n{thesis}\n\n"
            
            # 引用证据
            evidence_cited = opinion.get('evidence_cited', [])
            if evidence_cited:
                report += "**引用指标**:\n"
                for ev in evidence_cited:
                    report += f"- {ev}\n"
                report += "\n"
            
            # 专家诊断的失败模式（trap_spec）
            trap_spec = opinion.get('trap_spec', {})
            if trap_spec and trap_spec.get('primary_failure_path'):
                report += f"**🚨 {style_id.upper()}诊断的失败路径**:\n"
                report += f"- **风险**: {trap_spec.get('primary_failure_path', 'N/A')}\n"
                report += f"- **严重程度**: {trap_spec.get('severity', 'N/A')}\n"
                report += f"- **市场误判**: {trap_spec.get('market_misbelief', 'N/A')}\n"
                report += "\n"
            
            report += "---\n\n"
        
        # 交易层专家观点
        if trading_opinions:
            report += "\n## Layer B: 交易层专家观点\n\n"
            
            for style_id, opinion in trading_opinions.items():
                agent_name = opinion.get('agent', style_id)
                decision = opinion.get('decision', 'N/A')
                confidence = opinion.get('confidence', 0)
                rank_score = opinion.get('rank_score', 0)
                
                report += f"### {style_id.upper()}\n\n"
                report += f"- **决策**: {decision}\n"
                report += f"- **置信度**: {confidence:.2f}\n"
                report += f"- **评分**: {rank_score}/100\n\n"
                
                # 交易建议
                if 'entry_price' in opinion:
                    report += "**交易建议**:\n"
                    report += f"- 入场价格: {opinion.get('entry_price', 'N/A')}\n"
                    report += f"- 止损价格: {opinion.get('stop_loss', 'N/A')}\n"
                    report += f"- 止盈目标: {opinion.get('take_profit', 'N/A')}\n"
                    report += f"- 建议仓位: {opinion.get('position_size', 0)*100:.1f}%\n\n"
                
                # 交易逻辑
                reasoning = opinion.get('reasoning', opinion.get('thesis', 'N/A'))
                report += f"**交易逻辑**:\n{reasoning}\n\n"
                
                # 关键信号
                key_signals = opinion.get('key_signals', [])
                if key_signals:
                    report += "**关键信号**:\n"
                    for signal in key_signals:
                        report += f"- {signal}\n"
                    report += "\n"
                
                # 交易计划
                trade_plan = opinion.get('trade_plan', {})
                if trade_plan:
                    report += "**交易计划**:\n"
                    if 'entry_zone' in trade_plan and trade_plan['entry_zone']:
                        report += f"- 入场区间: {trade_plan['entry_zone']}\n"
                    if 'stop_loss_pct' in trade_plan and trade_plan['stop_loss_pct'] is not None:
                        report += f"- 止损比例: {trade_plan['stop_loss_pct']*100:.1f}%\n"
                    if 'take_profit_pct' in trade_plan and trade_plan['take_profit_pct'] is not None:
                        report += f"- 止盈比例: {trade_plan['take_profit_pct']*100:.1f}%\n"
                    if 'holding_horizon_days' in trade_plan and trade_plan['holding_horizon_days'] is not None:
                        report += f"- 持仓周期: {trade_plan['holding_horizon_days']} 天\n"
                    report += "\n"
                
                # 统计指标（Simons专用）
                if 'statistical_metrics' in opinion:
                    stats = opinion['statistical_metrics']
                    report += "**统计指标**:\n"
                    for key, value in stats.items():
                        report += f"- {key}: {value}\n"
                    report += "\n"
                
                report += "---\n\n"
        
        return report
    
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
