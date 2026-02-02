"""
止盈策略深度分析工具
基于历史数据测试不同止盈策略的效果
"""
import pandas as pd
import numpy as np
from typing import Dict, List, Tuple
import logging
import os
import config

logger = logging.getLogger(__name__)


class TakeProfitStrategyAnalyzer:
    """止盈策略分析器"""
    
    def __init__(self, price_data: pd.DataFrame):
        """
        初始化分析器
        
        Args:
            price_data: 包含日期、收盘价、高价、低价的DataFrame
        """
        self.price_data = price_data.copy()
        self.price_data['date'] = pd.to_datetime(self.price_data['date'])
        self.price_data = self.price_data.sort_values('date').reset_index(drop=True)
    
    def analyze_price_path(self, entry_date: str, entry_price: float, days: int = 180) -> Dict:
        """
        分析入场后的完整价格路径
        
        Returns:
            包含峰值、谷值、波动等信息的字典
        """
        entry_date = pd.to_datetime(entry_date)
        future_data = self.price_data[self.price_data['date'] > entry_date].head(days).copy()
        
        if future_data.empty:
            return {'error': '无后续数据'}
        
        # 计算收益率路径
        future_data['return_pct'] = (future_data['close'] - entry_price) / entry_price
        future_data['high_return'] = (future_data['high'] - entry_price) / entry_price
        future_data['low_return'] = (future_data['low'] - entry_price) / entry_price
        
        # 找到峰值和谷值
        max_return_idx = future_data['high_return'].idxmax()
        min_return_idx = future_data['low_return'].idxmin()
        
        max_return_date = future_data.loc[max_return_idx, 'date']
        max_return = future_data.loc[max_return_idx, 'high_return']
        max_return_days = (max_return_date - entry_date).days
        
        min_return_date = future_data.loc[min_return_idx, 'date']
        min_return = future_data.loc[min_return_idx, 'low_return']
        min_return_days = (min_return_date - entry_date).days
        
        # 最终收益
        final_return = future_data.iloc[-1]['return_pct']
        final_date = future_data.iloc[-1]['date']
        
        return {
            'max_return': max_return,
            'max_return_date': max_return_date,
            'max_return_days': max_return_days,
            'min_return': min_return,
            'min_return_date': min_return_date,
            'min_return_days': min_return_days,
            'final_return': final_return,
            'final_date': final_date,
            'total_days': len(future_data),
            'price_path': future_data[['date', 'close', 'return_pct', 'high_return', 'low_return']],
        }
    
    def test_fixed_take_profit(self, entry_date: str, entry_price: float, 
                               take_profit_pct: float, stop_loss_pct: float = None) -> Dict:
        """
        测试固定止盈策略
        
        Args:
            entry_date: 入场日期
            entry_price: 入场价格
            take_profit_pct: 止盈比例（如0.10表示+10%）
            stop_loss_pct: 止损比例（如0.20表示-20%，None表示不设止损）
        """
        entry_date = pd.to_datetime(entry_date)
        future_data = self.price_data[self.price_data['date'] > entry_date].head(180).copy()
        
        take_profit_price = entry_price * (1 + take_profit_pct)
        stop_loss_price = entry_price * (1 - stop_loss_pct) if stop_loss_pct else None
        
        for idx, row in future_data.iterrows():
            high = row['high']
            low = row['low']
            
            # 检查止损
            if stop_loss_price and low <= stop_loss_price:
                return {
                    'strategy': f'固定止盈{take_profit_pct*100:.0f}%',
                    'result': 'stop_loss',
                    'exit_date': row['date'],
                    'exit_price': stop_loss_price,
                    'return_pct': -stop_loss_pct,
                    'holding_days': (row['date'] - entry_date).days,
                }
            
            # 检查止盈
            if high >= take_profit_price:
                return {
                    'strategy': f'固定止盈{take_profit_pct*100:.0f}%',
                    'result': 'take_profit',
                    'exit_date': row['date'],
                    'exit_price': take_profit_price,
                    'return_pct': take_profit_pct,
                    'holding_days': (row['date'] - entry_date).days,
                }
        
        # 未触发止盈/止损
        last_row = future_data.iloc[-1]
        return {
            'strategy': f'固定止盈{take_profit_pct*100:.0f}%',
            'result': 'holding',
            'exit_date': last_row['date'],
            'exit_price': last_row['close'],
            'return_pct': (last_row['close'] - entry_price) / entry_price,
            'holding_days': (last_row['date'] - entry_date).days,
        }
    
    def test_trailing_stop(self, entry_date: str, entry_price: float,
                           trailing_pct: float, initial_profit_trigger: float = 0.05) -> Dict:
        """
        测试移动止盈策略（追踪止损）
        
        Args:
            entry_date: 入场日期
            entry_price: 入场价格
            trailing_pct: 回撤比例（如0.08表示从最高点回撤8%时卖出）
            initial_profit_trigger: 初始盈利触发点（如0.05表示盈利5%后才启动移动止盈）
        """
        entry_date = pd.to_datetime(entry_date)
        future_data = self.price_data[self.price_data['date'] > entry_date].head(180).copy()
        
        max_price = entry_price
        trailing_activated = False
        
        for idx, row in future_data.iterrows():
            close = row['close']
            high = row['high']
            
            # 更新最高价
            if high > max_price:
                max_price = high
            
            # 检查是否达到启动条件
            if not trailing_activated and (max_price - entry_price) / entry_price >= initial_profit_trigger:
                trailing_activated = True
            
            # 如果已启动，检查是否触发移动止盈
            if trailing_activated:
                trailing_stop_price = max_price * (1 - trailing_pct)
                if close <= trailing_stop_price:
                    return {
                        'strategy': f'移动止盈(回撤{trailing_pct*100:.0f}%)',
                        'result': 'trailing_stop',
                        'exit_date': row['date'],
                        'exit_price': close,
                        'return_pct': (close - entry_price) / entry_price,
                        'holding_days': (row['date'] - entry_date).days,
                        'max_price_reached': max_price,
                        'max_return': (max_price - entry_price) / entry_price,
                    }
        
        # 未触发
        last_row = future_data.iloc[-1]
        return {
            'strategy': f'移动止盈(回撤{trailing_pct*100:.0f}%)',
            'result': 'holding',
            'exit_date': last_row['date'],
            'exit_price': last_row['close'],
            'return_pct': (last_row['close'] - entry_price) / entry_price,
            'holding_days': (last_row['date'] - entry_date).days,
            'max_price_reached': max_price,
            'max_return': (max_price - entry_price) / entry_price,
        }
    
    def test_tiered_take_profit(self, entry_date: str, entry_price: float,
                                tiers: List[Tuple[float, float]]) -> Dict:
        """
        测试分批止盈策略
        
        Args:
            entry_date: 入场日期
            entry_price: 入场价格
            tiers: 分批列表，如[(0.10, 0.3), (0.20, 0.3), (0.30, 0.4)]
                   表示：+10%卖30%，+20%卖30%，+30%卖40%
        """
        entry_date = pd.to_datetime(entry_date)
        future_data = self.price_data[self.price_data['date'] > entry_date].head(180).copy()
        
        remaining_position = 1.0  # 剩余仓位比例
        total_return = 0.0
        exits = []
        
        for idx, row in future_data.iterrows():
            high = row['high']
            
            for target_return, sell_ratio in tiers:
                if remaining_position <= 0:
                    break
                
                target_price = entry_price * (1 + target_return)
                if high >= target_price:
                    # 执行分批卖出
                    sell_amount = min(sell_ratio, remaining_position)
                    exit_return = target_return * sell_amount
                    total_return += exit_return
                    remaining_position -= sell_amount
                    
                    exits.append({
                        'date': row['date'],
                        'price': target_price,
                        'return_pct': target_return,
                        'sell_ratio': sell_amount,
                    })
                    
                    # 从列表中移除已触发的档位
                    tiers = [(r, s) for r, s in tiers if r > target_return]
        
        # 如果还有剩余仓位，按最后价格计算
        if remaining_position > 0:
            last_row = future_data.iloc[-1]
            last_return = (last_row['close'] - entry_price) / entry_price
            total_return += last_return * remaining_position
            
            exits.append({
                'date': last_row['date'],
                'price': last_row['close'],
                'return_pct': last_return,
                'sell_ratio': remaining_position,
            })
        
        return {
            'strategy': '分批止盈',
            'result': 'partial_exits',
            'total_return': total_return,
            'exits': exits,
            'holding_days': (exits[-1]['date'] - entry_date).days if exits else 0,
        }


def comprehensive_analysis(code: str, entry_date: str, entry_price: float, 
                          stock_name: str = '') -> str:
    """
    综合分析不同止盈策略的效果
    
    Returns:
        Markdown格式的分析报告
    """
    # 加载价格数据
    cache_dir = os.path.join(config.DATA_CACHE_DIR, 'daily')
    cache_file = os.path.join(cache_dir, f'{code.replace(".", "_")}.csv')
    
    if not os.path.exists(cache_file):
        return f"❌ 无法找到{code}的价格数据"
    
    price_data = pd.read_csv(cache_file)
    analyzer = TakeProfitStrategyAnalyzer(price_data)
    
    # 1. 分析价格路径
    path_info = analyzer.analyze_price_path(entry_date, entry_price, days=180)
    
    report = f"""# {stock_name}（{code}）止盈策略深度分析

## 基本信息
- **入场日期**: {entry_date}
- **入场价格**: {entry_price:.2f}元
- **分析时长**: {path_info['total_days']}天

---

## 一、价格路径分析

### 关键节点

| 指标 | 数值 | 日期 | 天数 |
|------|------|------|------|
| **峰值收益** | **+{path_info['max_return']*100:.2f}%** | {path_info['max_return_date'].strftime('%Y-%m-%d')} | {path_info['max_return_days']}天 |
| **谷值收益** | {path_info['min_return']*100:.2f}% | {path_info['min_return_date'].strftime('%Y-%m-%d')} | {path_info['min_return_days']}天 |
| **最终收益** | {path_info['final_return']*100:.2f}% | {path_info['final_date'].strftime('%Y-%m-%d')} | {path_info['total_days']}天 |

### 关键洞察

"""
    
    # 分析是否应该止盈
    max_return = path_info['max_return']
    final_return = path_info['final_return']
    
    if max_return > 0.15 and final_return < max_return * 0.7:
        report += f"""
⚠️ **应该止盈！** 股价曾达到+{max_return*100:.2f}%，但最终只有+{final_return*100:.2f}%。
   如果在高点附近止盈，可以多获得{(max_return - final_return)*100:.2f}%的收益。
"""
    elif max_return < 0.10:
        report += f"""
📊 **涨幅有限**：最高仅涨至+{max_return*100:.2f}%，固定止盈策略可能难以触发。
   建议采用移动止盈或长期持有策略。
"""
    else:
        report += f"""
✅ **表现稳健**：峰值+{max_return*100:.2f}%，最终+{final_return*100:.2f}%，回撤可控。
"""
    
    report += "\n---\n\n## 二、不同止盈策略回测对比\n\n"
    
    # 2. 测试多种固定止盈策略
    fixed_strategies = [
        ('委员会建议10%', 0.10),
        ('保守15%', 0.15),
        ('适中20%', 0.20),
        ('激进30%', 0.30),
        ('长期持有', None),
    ]
    
    report += "### 2.1 固定止盈策略\n\n"
    report += "| 策略 | 结果 | 出场日期 | 持仓天数 | 收益率 |\n"
    report += "|------|------|----------|----------|--------|\n"
    
    fixed_results = []
    for name, tp_pct in fixed_strategies:
        if tp_pct:
            result = analyzer.test_fixed_take_profit(entry_date, entry_price, tp_pct, stop_loss_pct=None)
            status_emoji = '✅' if result['result'] == 'take_profit' else '⏱️'
            report += f"| {name} | {status_emoji} {result['result']} | {result['exit_date'].strftime('%Y-%m-%d')} | "
            report += f"{result['holding_days']} | {result['return_pct']*100:.2f}% |\n"
            fixed_results.append((name, result))
        else:
            # 长期持有
            report += f"| {name} | ⏱️ holding | {path_info['final_date'].strftime('%Y-%m-%d')} | "
            report += f"{path_info['total_days']} | {path_info['final_return']*100:.2f}% |\n"
    
    # 3. 测试移动止盈策略
    report += "\n### 2.2 移动止盈策略（追踪止损）\n\n"
    report += "| 策略 | 结果 | 出场日期 | 持仓天数 | 收益率 | 峰值收益 |\n"
    report += "|------|------|----------|----------|--------|----------|\n"
    
    trailing_strategies = [
        ('回撤5%', 0.05),
        ('回撤8%', 0.08),
        ('回撤10%', 0.10),
        ('回撤15%', 0.15),
    ]
    
    trailing_results = []
    for name, trail_pct in trailing_strategies:
        result = analyzer.test_trailing_stop(entry_date, entry_price, trail_pct, initial_profit_trigger=0.05)
        status_emoji = '✅' if result['result'] == 'trailing_stop' else '⏱️'
        report += f"| {name} | {status_emoji} {result['result']} | {result['exit_date'].strftime('%Y-%m-%d')} | "
        report += f"{result['holding_days']} | {result['return_pct']*100:.2f}% | "
        report += f"+{result['max_return']*100:.2f}% |\n"
        trailing_results.append((name, result))
    
    # 4. 测试分批止盈策略
    report += "\n### 2.3 分批止盈策略\n\n"
    
    tiered_strategies = [
        ('保守分批', [(0.10, 0.5), (0.20, 0.5)]),
        ('均衡分批', [(0.15, 0.33), (0.25, 0.33), (0.35, 0.34)]),
        ('激进分批', [(0.20, 0.3), (0.30, 0.3), (0.40, 0.4)]),
    ]
    
    for name, tiers in tiered_strategies:
        result = analyzer.test_tiered_take_profit(entry_date, entry_price, tiers)
        report += f"\n**{name}**：\n"
        for exit in result['exits']:
            report += f"- {exit['date'].strftime('%Y-%m-%d')}: "
            report += f"卖出{exit['sell_ratio']*100:.0f}%仓位 @ +{exit['return_pct']*100:.2f}%\n"
        report += f"- **综合收益率**: {result['total_return']*100:.2f}%\n"
    
    # 5. 结论和建议
    report += "\n---\n\n## 三、结论与建议\n\n"
    
    # 找到最佳策略
    best_fixed = max(fixed_results, key=lambda x: x[1]['return_pct'])
    best_trailing = max(trailing_results, key=lambda x: x[1]['return_pct'])
    
    report += f"### 最佳策略\n\n"
    report += f"- **固定止盈最优**: {best_fixed[0]}，收益{best_fixed[1]['return_pct']*100:.2f}%\n"
    report += f"- **移动止盈最优**: {best_trailing[0]}，收益{best_trailing[1]['return_pct']*100:.2f}%\n\n"
    
    # 综合建议
    if max_return > 0.30:
        report += f"""### 针对性建议

该股票属于**高成长类型**（峰值+{max_return*100:.0f}%），建议：

1. **主策略**：移动止盈（回撤8-10%）
   - 优势：能够在上涨中持有，避免过早离场
   - 在盈利5%后启动，从最高点回撤8-10%时卖出

2. **辅助策略**：分批止盈
   - 第一批：+15%卖出30%（锁定部分利润）
   - 第二批：+25%卖出30%（继续享受上涨）
   - 第三批：+35%或移动止盈触发

3. **止损设置**：放宽至-20%（给予成长股足够空间）
"""
    elif max_return > 0.15:
        report += f"""### 针对性建议

该股票属于**稳健增长类型**（峰值+{max_return*100:.0f}%），建议：

1. **主策略**：固定止盈20%
   - 适中的止盈目标，避免过早或过晚离场

2. **辅助策略**：移动止盈（回撤10%）
   - 如果涨幅超过20%，启动移动止盈锁定利润

3. **止损设置**：-15%（平衡风险收益）
"""
    else:
        report += f"""### 针对性建议

该股票属于**低波动类型**（峰值+{max_return*100:.0f}%），建议：

1. **主策略**：长期持有
   - 涨幅有限，过早止盈反而错失收益

2. **辅助策略**：移动止盈（回撤15%）
   - 给予更大空间，仅防止深度回撤

3. **止损设置**：基本面止损（不设技术止损）
"""
    
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    # 分析贵州茅台
    print("=" * 80)
    print("贵州茅台止盈策略分析")
    print("=" * 80)
    report1 = comprehensive_analysis('sh.600519', '2024-07-31', 1421.28, '贵州茅台')
    print(report1)
    
    with open('output/reports/take_profit_analysis_sh_600519.md', 'w', encoding='utf-8') as f:
        f.write(report1)
    
    print("\n" + "=" * 80)
    print("宁德时代止盈策略分析")
    print("=" * 80)
    report2 = comprehensive_analysis('sz.300750', '2024-07-31', 186.31, '宁德时代')
    print(report2)
    
    with open('output/reports/take_profit_analysis_sz_300750.md', 'w', encoding='utf-8') as f:
        f.write(report2)
    
    print("\n✅ 分析报告已保存")
