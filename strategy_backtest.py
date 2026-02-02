"""
单股票交易策略回测模块
用于验证委员会交易计划的历史有效性
"""
import pandas as pd
import numpy as np
from typing import Dict, List, Tuple, Optional
import logging
from datetime import datetime
import os
import config

logger = logging.getLogger(__name__)


class TradeStrategyBacktest:
    """交易策略回测器"""
    
    def __init__(self, price_data: pd.DataFrame):
        """
        初始化回测器
        
        Args:
            price_data: 包含日期、收盘价、高价、低价的DataFrame
        """
        self.price_data = price_data.copy()
        self.price_data['date'] = pd.to_datetime(self.price_data['date'])
        self.price_data = self.price_data.sort_values('date').reset_index(drop=True)
    
    def backtest_single_trade(self,
                             entry_date: str,
                             entry_price: float,
                             stop_loss: Optional[float] = None,
                             take_profit: Optional[float] = None,
                             max_holding_days: int = 120) -> Dict:
        """
        回测单次交易
        
        Args:
            entry_date: 入场日期 'YYYY-MM-DD'
            entry_price: 入场价格
            stop_loss: 止损价格（None表示不设止损）
            take_profit: 止盈价格（None表示不设止盈）
            max_holding_days: 最大持仓天数
        
        Returns:
            回测结果字典
        """
        entry_date = pd.to_datetime(entry_date)
        
        # 找到入场日期之后的数据
        future_data = self.price_data[self.price_data['date'] > entry_date].copy()
        
        if future_data.empty:
            return {
                'status': 'no_data',
                'message': '入场日期之后无数据',
                'entry_date': entry_date,
                'entry_price': entry_price,
            }
        
        # 限制最大持仓天数
        future_data = future_data.head(max_holding_days)
        
        # 逐日检查是否触发止损/止盈
        for idx, row in future_data.iterrows():
            current_date = row['date']
            high_price = row['high']
            low_price = row['low']
            close_price = row['close']
            
            # 检查止损（使用日内低点）
            if stop_loss is not None and low_price <= stop_loss:
                holding_days = (current_date - entry_date).days
                actual_exit_price = stop_loss  # 假设在止损价成交
                return_pct = (actual_exit_price - entry_price) / entry_price
                
                return {
                    'status': 'stop_loss_triggered',
                    'entry_date': entry_date,
                    'exit_date': current_date,
                    'entry_price': entry_price,
                    'exit_price': actual_exit_price,
                    'stop_loss': stop_loss,
                    'take_profit': take_profit,
                    'holding_days': holding_days,
                    'return_pct': return_pct,
                    'return_abs': actual_exit_price - entry_price,
                    'daily_high': high_price,
                    'daily_low': low_price,
                }
            
            # 检查止盈（使用日内高点）
            if take_profit is not None and high_price >= take_profit:
                holding_days = (current_date - entry_date).days
                actual_exit_price = take_profit  # 假设在止盈价成交
                return_pct = (actual_exit_price - entry_price) / entry_price
                
                return {
                    'status': 'take_profit_triggered',
                    'entry_date': entry_date,
                    'exit_date': current_date,
                    'entry_price': entry_price,
                    'exit_price': actual_exit_price,
                    'stop_loss': stop_loss,
                    'take_profit': take_profit,
                    'holding_days': holding_days,
                    'return_pct': return_pct,
                    'return_abs': actual_exit_price - entry_price,
                    'daily_high': high_price,
                    'daily_low': low_price,
                }
        
        # 如果到最大持仓天数都没触发止损/止盈，使用最后一天收盘价
        last_row = future_data.iloc[-1]
        last_date = last_row['date']
        last_close = last_row['close']
        holding_days = (last_date - entry_date).days
        return_pct = (last_close - entry_price) / entry_price
        
        return {
            'status': 'max_holding_reached',
            'entry_date': entry_date,
            'exit_date': last_date,
            'entry_price': entry_price,
            'exit_price': last_close,
            'stop_loss': stop_loss,
            'take_profit': take_profit,
            'holding_days': holding_days,
            'return_pct': return_pct,
            'return_abs': last_close - entry_price,
            'message': f'持有{holding_days}天未触发止损/止盈',
        }
    
    def backtest_multiple_scenarios(self,
                                   entry_date: str,
                                   entry_price: float,
                                   scenarios: List[Dict]) -> pd.DataFrame:
        """
        回测多个止损/止盈方案
        
        Args:
            entry_date: 入场日期
            entry_price: 入场价格
            scenarios: 方案列表，每个方案包含 {'name': '', 'stop_loss_pct': 0.05, 'take_profit_pct': 0.10}
        
        Returns:
            回测结果DataFrame
        """
        results = []
        
        for scenario in scenarios:
            name = scenario['name']
            stop_loss_pct = scenario.get('stop_loss_pct')
            take_profit_pct = scenario.get('take_profit_pct')
            
            # 计算止损/止盈价格
            stop_loss = entry_price * (1 - stop_loss_pct) if stop_loss_pct else None
            take_profit = entry_price * (1 + take_profit_pct) if take_profit_pct else None
            
            # 执行回测
            result = self.backtest_single_trade(
                entry_date=entry_date,
                entry_price=entry_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                max_holding_days=scenario.get('max_holding_days', 120)
            )
            
            result['scenario_name'] = name
            result['stop_loss_pct'] = stop_loss_pct
            result['take_profit_pct'] = take_profit_pct
            results.append(result)
        
        return pd.DataFrame(results)
    
    def get_price_path(self, entry_date: str, days: int = 120) -> pd.DataFrame:
        """
        获取入场后的价格走势
        
        Args:
            entry_date: 入场日期
            days: 获取天数
        
        Returns:
            价格走势DataFrame
        """
        entry_date = pd.to_datetime(entry_date)
        future_data = self.price_data[self.price_data['date'] > entry_date].head(days)
        return future_data[['date', 'open', 'high', 'low', 'close']].copy()


def backtest_committee_decision(code: str,
                                entry_date: str,
                                committee_report: Dict) -> Dict:
    """
    回测委员会交易决策
    
    Args:
        code: 股票代码
        entry_date: 入场日期
        committee_report: 委员会报告（包含trading_decision）
    
    Returns:
        回测结果
    """
    # 加载历史价格数据
    cache_dir = os.path.join(config.DATA_CACHE_DIR, 'daily')
    cache_file = os.path.join(cache_dir, f'{code.replace(".", "_")}.csv')
    
    if not os.path.exists(cache_file):
        logger.error(f"Price data not found for {code}")
        return {'error': f'Price data not found for {code}'}
    
    price_data = pd.read_csv(cache_file)
    
    # 获取交易决策
    trading_decision = committee_report.get('trading_decision', {})
    entry_price = trading_decision.get('entry_price')
    stop_loss = trading_decision.get('stop_loss')
    take_profit = trading_decision.get('take_profit')
    
    if entry_price is None:
        logger.error(f"No entry price in committee report")
        return {'error': 'No entry price in committee report'}
    
    # 创建回测器
    backtester = TradeStrategyBacktest(price_data)
    
    # 回测委员会建议
    logger.info(f"Backtesting committee decision for {code}")
    logger.info(f"  Entry: {entry_date} @ {entry_price:.2f}")
    stop_loss_str = f"{stop_loss:.2f}" if stop_loss else "None"
    take_profit_str = f"{take_profit:.2f}" if take_profit else "None"
    logger.info(f"  Stop Loss: {stop_loss_str}")
    logger.info(f"  Take Profit: {take_profit_str}")
    
    result = backtester.backtest_single_trade(
        entry_date=entry_date,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        max_holding_days=120
    )
    
    # 获取价格走势
    price_path = backtester.get_price_path(entry_date, days=120)
    result['price_path'] = price_path
    
    # 回测不同方案对比
    scenarios = [
        {'name': '委员会建议', 
         'stop_loss_pct': (entry_price - stop_loss) / entry_price if stop_loss else None,
         'take_profit_pct': (take_profit - entry_price) / entry_price if take_profit else None},
        {'name': 'Livermore激进(5%止损/15%止盈)', 'stop_loss_pct': 0.05, 'take_profit_pct': 0.15},
        {'name': 'Soros稳健(8%止损/12%止盈)', 'stop_loss_pct': 0.08, 'take_profit_pct': 0.12},
        {'name': '无止损止盈', 'stop_loss_pct': None, 'take_profit_pct': None},
    ]
    
    comparison_results = backtester.backtest_multiple_scenarios(
        entry_date=entry_date,
        entry_price=entry_price,
        scenarios=scenarios
    )
    
    result['scenario_comparison'] = comparison_results
    
    return result


def generate_backtest_report(code: str, 
                             entry_date: str,
                             backtest_result: Dict) -> str:
    """
    生成回测报告
    
    Args:
        code: 股票代码
        entry_date: 入场日期
        backtest_result: 回测结果
    
    Returns:
        Markdown格式报告
    """
    report = f"""# 交易策略回测报告

## 基本信息
- **股票代码**: {code}
- **入场日期**: {entry_date}
- **入场价格**: {backtest_result['entry_price']:.2f}元
- **回测生成时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

---

## 委员会建议回测结果

### 交易执行情况
"""
    
    status = backtest_result['status']
    if status == 'stop_loss_triggered':
        report += f"""
- **结果**: ❌ **触发止损**
- **出场日期**: {backtest_result['exit_date'].strftime('%Y-%m-%d')}
- **出场价格**: {backtest_result['exit_price']:.2f}元
- **持仓天数**: {backtest_result['holding_days']}天
- **收益率**: {backtest_result['return_pct']*100:.2f}%
- **盈亏金额**: {backtest_result['return_abs']:.2f}元/股

**触发原因**: 股价下跌触及止损价 {backtest_result['stop_loss']:.2f}元
"""
    elif status == 'take_profit_triggered':
        report += f"""
- **结果**: ✅ **触发止盈**
- **出场日期**: {backtest_result['exit_date'].strftime('%Y-%m-%d')}
- **出场价格**: {backtest_result['exit_price']:.2f}元
- **持仓天数**: {backtest_result['holding_days']}天
- **收益率**: {backtest_result['return_pct']*100:.2f}%
- **盈利金额**: {backtest_result['return_abs']:.2f}元/股

**触发原因**: 股价上涨达到止盈目标 {backtest_result['take_profit']:.2f}元
"""
    elif status == 'max_holding_reached':
        report += f"""
- **结果**: ⏱️ **达到最大持仓期**
- **出场日期**: {backtest_result['exit_date'].strftime('%Y-%m-%d')}
- **出场价格**: {backtest_result['exit_price']:.2f}元
- **持仓天数**: {backtest_result['holding_days']}天
- **收益率**: {backtest_result['return_pct']*100:.2f}%
- **盈亏金额**: {backtest_result['return_abs']:.2f}元/股

**说明**: {backtest_result.get('message', '持有期间未触发止损/止盈')}
"""
    
    # 方案对比
    if 'scenario_comparison' in backtest_result:
        comparison = backtest_result['scenario_comparison']
        report += "\n---\n\n## 不同策略方案对比\n\n"
        report += "| 策略方案 | 结果 | 出场日期 | 持仓天数 | 收益率 | 盈亏(元/股) |\n"
        report += "|---------|------|----------|----------|--------|-------------|\n"
        
        for _, row in comparison.iterrows():
            status_emoji = {
                'stop_loss_triggered': '❌ 止损',
                'take_profit_triggered': '✅ 止盈',
                'max_holding_reached': '⏱️ 持有',
                'no_data': '❓ 无数据',
            }.get(row['status'], row['status'])
            
            exit_date = row.get('exit_date')
            exit_date_str = exit_date.strftime('%Y-%m-%d') if pd.notna(exit_date) else 'N/A'
            
            report += f"| {row['scenario_name']} | {status_emoji} | {exit_date_str} | "
            report += f"{row.get('holding_days', 'N/A')} | "
            report += f"{row.get('return_pct', 0)*100:.2f}% | "
            report += f"{row.get('return_abs', 0):.2f} |\n"
    
    report += "\n---\n\n## 结论\n\n"
    
    # 生成结论
    if status == 'take_profit_triggered':
        report += "✅ **委员会交易策略成功**：止盈目标达成，策略有效。\n"
    elif status == 'stop_loss_triggered':
        report += "⚠️ **触发止损保护**：虽然产生亏损，但止损机制有效控制了风险。\n"
    else:
        return_pct = backtest_result.get('return_pct', 0)
        if return_pct > 0:
            report += f"📊 **持有期间盈利{return_pct*100:.2f}%**：策略基本有效，但未达到止盈目标。\n"
        else:
            report += f"📉 **持有期间亏损{return_pct*100:.2f}%**：策略表现不佳。\n"
    
    return report


if __name__ == "__main__":
    # 测试代码
    logging.basicConfig(level=logging.INFO)
    
    # 示例：回测贵州茅台
    code = 'sh.600519'
    entry_date = '2024-07-31'
    
    # 模拟委员会报告
    mock_committee_report = {
        'trading_decision': {
            'entry_price': 1421.28,
            'stop_loss': 1328.90,
            'take_profit': 1563.41,
        }
    }
    
    result = backtest_committee_decision(code, entry_date, mock_committee_report)
    
    if 'error' not in result:
        report = generate_backtest_report(code, entry_date, result)
        print(report)
