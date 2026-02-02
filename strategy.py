"""
策略生成模块
基于委员会决策生成交易信号和持仓
"""
import pandas as pd
import numpy as np
import logging
import os
from typing import Dict, List, Tuple, Optional, Any
from datetime import datetime, timedelta
import config
from llm_agent import MultiAgentRunner
from agents import AgentRegistry
from report import ReportGenerator

logger = logging.getLogger(__name__)


class StrategyGenerator:
    """策略生成器"""
    
    def __init__(self, runner: MultiAgentRunner = None):
        """
        初始化策略生成器
        
        Args:
            runner: MultiAgentRunner 实例
        """
        self.runner = runner or MultiAgentRunner()
        self.strategy_config = config.STRATEGY_CONFIG
        self.report_generator = ReportGenerator()  # 实例化报告生成器
    
    def generate_rebalance_dates(self, start_date: str, end_date: str, 
                                 freq: str = "M") -> List[pd.Timestamp]:
        """
        生成调仓日期列表
        
        Args:
            start_date: 开始日期
            end_date: 结束日期
            freq: 频率 M=月度, W=周度, Q=季度
        
        Returns:
            调仓日期列表
        """
        start = pd.to_datetime(start_date)
        end = pd.to_datetime(end_date)
        
        if freq == "M":
            # 每月最后一个交易日
            dates = pd.date_range(start, end, freq='M')
        elif freq == "W":
            # 每周最后一个交易日
            dates = pd.date_range(start, end, freq='W')
        elif freq == "Q":
            # 每季度最后一个交易日
            dates = pd.date_range(start, end, freq='Q')
        else:
            raise ValueError(f"Unknown frequency: {freq}")
        
        # 转换为 Timestamp 列表
        rebalance_dates = [d for d in dates if start <= d <= end]
        
        logger.info(f"Generated {len(rebalance_dates)} rebalance dates")
        return rebalance_dates
    
    def generate_signals(self, 
                        evidence_packs: Dict[str, Dict],
                        asof_date: pd.Timestamp,
                        top_n: int = None) -> Dict[str, Any]:
        """
        生成交易信号
        
        Args:
            evidence_packs: {code: evidence_pack}
            asof_date: 截止日期
            top_n: 选股数量
        
        Returns:
            {
                'date': asof_date,
                'signals': [(code, action, weight, committee_report), ...],
                'rejected': [(code, reason), ...],
            }
        """
        if top_n is None:
            top_n = self.strategy_config['top_n']
        
        logger.info(f"Generating signals for {len(evidence_packs)} stocks on {asof_date.date()}")
        
        buy_candidates = []
        rejected_stocks = []
        
        # 对每只股票运行委员会决策
        for code, evidence_pack in evidence_packs.items():
            try:
                committee_report = self.runner.run_committee(evidence_pack)
                decision = committee_report['committee_decision']
                
                action = decision['action']
                confidence = decision['confidence']
                rank_score = decision['rank_score']
                
                if action == 'BUY':
                    buy_candidates.append({
                        'code': code,
                        'action': 'BUY',
                        'confidence': confidence,
                        'rank_score': rank_score,
                        'committee_report': committee_report,
                    })
                    logger.info(f"  {code}: BUY, score={rank_score:.0f}, conf={confidence:.2f}")
                    
                    # 立即生成报告
                    self._save_single_stock_report(code, committee_report, asof_date, 'BUY')
                
                elif action == 'REJECT':
                    veto_reason = decision.get('veto_reason', 'Committee rejected')
                    rejected_stocks.append({
                        'code': code,
                        'action': 'REJECT',
                        'reason': veto_reason,
                        'committee_report': committee_report,
                    })
                    logger.info(f"  {code}: REJECT, reason={veto_reason}")
                    
                    # 立即生成报告
                    self._save_single_stock_report(code, committee_report, asof_date, 'REJECT')
                
                else:  # HOLD
                    logger.info(f"  {code}: HOLD, score={rank_score:.0f}")
            
            except Exception as e:
                logger.error(f"Failed to generate signal for {code}: {e}")
                rejected_stocks.append({
                    'code': code,
                    'action': 'REJECT',
                    'reason': f"Error: {str(e)}",
                    'committee_report': None,
                })
        
        # 按 rank_score 排序，取 Top N
        buy_candidates.sort(key=lambda x: x['rank_score'], reverse=True)
        top_candidates = buy_candidates[:top_n]
        
        # 计算权重（等权或按置信度加权）
        signals = []
        if top_candidates:
            # 等权
            weight = 1.0 / len(top_candidates)
            for candidate in top_candidates:
                signals.append((
                    candidate['code'],
                    'BUY',
                    weight,
                    candidate['committee_report']
                ))
        
        logger.info(f"Generated {len(signals)} BUY signals, {len(rejected_stocks)} rejected")
        
        return {
            'date': asof_date,
            'signals': signals,
            'rejected': rejected_stocks,
            'all_candidates': buy_candidates,
        }
    
    def _save_single_stock_report(self, code: str, committee_report: Dict[str, Any], 
                                   asof_date: pd.Timestamp, action: str):
        """
        立即保存单只股票的分析报告
        
        Args:
            code: 股票代码
            committee_report: 委员会报告
            asof_date: 分析日期
            action: BUY 或 REJECT
        """
        try:
            # 生成报告内容
            report_md = self.report_generator.generate_stock_report(
                code,
                committee_report,
                asof_date.strftime('%Y-%m-%d')
            )
            
            # 构建文件名
            date_str = asof_date.strftime('%Y%m%d')
            code_clean = code.replace('.', '_')
            filename = f"{date_str}_{code_clean}_{action}.md"
            filepath = os.path.join(self.report_generator.output_dir, filename)
            
            # 保存报告
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(report_md)
            
            logger.info(f"Saved {action} report for {code}: {filename}")
        
        except Exception as e:
            logger.error(f"Failed to save report for {code}: {e}")
    
    def generate_positions(self, 
                          signals_history: List[Dict],
                          rebalance_dates: List[pd.Timestamp]) -> pd.DataFrame:
        """
        生成持仓序列
        
        Args:
            signals_history: 历史信号列表
            rebalance_dates: 调仓日期列表
        
        Returns:
            DataFrame with columns: date, code, weight
        """
        positions_list = []
        
        for signal_dict in signals_history:
            date = signal_dict['date']
            signals = signal_dict['signals']
            
            for code, action, weight, _ in signals:
                positions_list.append({
                    'date': date,
                    'code': code,
                    'weight': weight,
                    'action': action,
                })
        
        if not positions_list:
            return pd.DataFrame(columns=['date', 'code', 'weight', 'action'])
        
        positions_df = pd.DataFrame(positions_list)
        logger.info(f"Generated positions: {len(positions_df)} records")
        
        return positions_df
    
    def run_full_strategy(self,
                         panel_dict: Dict[str, pd.DataFrame],
                         start_date: str,
                         end_date: str) -> Tuple[pd.DataFrame, List[Dict]]:
        """
        运行完整策略流程
        
        Args:
            panel_dict: {code: panel_df}
            start_date: 开始日期
            end_date: 结束日期
        
        Returns:
            (positions_df, signals_history)
        """
        from preprocess import filter_low_quality_stocks
        from trap_signals import batch_generate_evidence_packs
        
        # 生成调仓日期
        rebalance_dates = self.generate_rebalance_dates(
            start_date, 
            end_date,
            freq=self.strategy_config['rebalance_freq']
        )
        
        # Demo 模式：只取前 N 次调仓
        if config.DEMO_MODE:
            rebalance_dates = rebalance_dates[:config.DEMO_REBALANCE_COUNT]
            logger.info(f"Demo mode: limiting to {len(rebalance_dates)} rebalance dates")
        
        signals_history = []
        
        for asof_date in rebalance_dates:
            logger.info(f"\n{'='*60}")
            logger.info(f"Rebalancing on {asof_date.date()}")
            logger.info(f"{'='*60}")
            
            # 1. 粗筛：过滤低质量股票
            qualified_stocks = filter_low_quality_stocks(panel_dict, asof_date)
            logger.info(f"Pre-filter: {len(qualified_stocks)} qualified stocks")
            
            # 限制候选池大小（控制 LLM 成本）
            candidate_pool_size = self.strategy_config['candidate_pool_size']
            if len(qualified_stocks) > candidate_pool_size:
                # 简单随机抽样（实际可用更复杂的排序）
                qualified_stocks = qualified_stocks[:candidate_pool_size]
                logger.info(f"Limited to {len(qualified_stocks)} candidates for LLM analysis")
            
            # 2. 生成证据包
            evidence_packs = batch_generate_evidence_packs(
                panel_dict,
                asof_date,
                qualified_stocks
            )
            
            if not evidence_packs:
                logger.warning(f"No evidence packs generated for {asof_date.date()}")
                continue
            
            # 3. 生成信号
            signal_dict = self.generate_signals(
                evidence_packs,
                asof_date,
                top_n=self.strategy_config['top_n']
            )
            
            signals_history.append(signal_dict)
        
        # 4. 生成持仓序列
        positions_df = self.generate_positions(signals_history, rebalance_dates)
        
        return positions_df, signals_history


def save_positions(positions_df: pd.DataFrame, output_dir: str = None):
    """
    保存持仓到文件
    
    Args:
        positions_df: 持仓 DataFrame
        output_dir: 输出目录
    """
    if output_dir is None:
        output_dir = config.OUTPUT_DIR
    
    positions_dir = os.path.join(output_dir, 'positions')
    os.makedirs(positions_dir, exist_ok=True)
    
    # 保存全部持仓
    filepath = os.path.join(positions_dir, 'positions_all.csv')
    positions_df.to_csv(filepath, index=False, encoding='utf-8-sig')
    logger.info(f"Saved positions to {filepath}")
    
    # 按日期分组保存
    for date, group in positions_df.groupby('date'):
        date_str = pd.to_datetime(date).strftime('%Y%m%d')
        filepath = os.path.join(positions_dir, f'positions_{date_str}.csv')
        group.to_csv(filepath, index=False, encoding='utf-8-sig')


def save_signals_history(signals_history: List[Dict], output_dir: str = None):
    """
    保存信号历史到文件
    
    Args:
        signals_history: 信号历史列表
        output_dir: 输出目录
    """
    import json
    
    if output_dir is None:
        output_dir = config.OUTPUT_DIR
    
    filepath = os.path.join(output_dir, 'signals_history.jsonl')
    
    with open(filepath, 'w', encoding='utf-8') as f:
        for signal_dict in signals_history:
            # 简化：不保存完整的 committee_report（太大）
            simplified = {
                'date': signal_dict['date'].strftime('%Y-%m-%d'),
                'signals': [
                    {
                        'code': code,
                        'action': action,
                        'weight': weight,
                        'decision': report['committee_decision']
                    }
                    for code, action, weight, report in signal_dict['signals']
                ],
                'rejected_count': len(signal_dict['rejected']),
            }
            f.write(json.dumps(simplified, ensure_ascii=False) + '\n')
    
    logger.info(f"Saved signals history to {filepath}")


if __name__ == "__main__":
    # 测试代码
    import os
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    # 创建测试数据
    test_panel = {
        'sh.603214': pd.DataFrame({
            'date': pd.date_range('2023-01-01', periods=300),
            'close': np.random.randn(300).cumsum() + 100,
            'peTTM': np.random.rand(300) * 30 + 10,
        })
    }
    
    # 测试调仓日期生成
    generator = StrategyGenerator()
    dates = generator.generate_rebalance_dates('2023-01-01', '2023-12-31', 'M')
    print(f"\nRebalance dates: {len(dates)}")
    for d in dates[:5]:
        print(f"  {d.date()}")
