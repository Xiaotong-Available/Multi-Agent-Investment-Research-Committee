"""
回测引擎模块
计算组合净值、绩效指标、风险指标
"""
import pandas as pd
import numpy as np
import logging
from typing import Dict, List, Tuple, Optional
import os
import json
import config

logger = logging.getLogger(__name__)


class BacktestEngine:
    """简洁的回测引擎"""
    
    def __init__(self, 
                 initial_capital: float = None,
                 commission_rate: float = None,
                 slippage_rate: float = None):
        """
        初始化回测引擎
        
        Args:
            initial_capital: 初始资金
            commission_rate: 手续费率（双边）
            slippage_rate: 滑点率
        """
        bt_config = config.BACKTEST_CONFIG
        self.initial_capital = initial_capital or bt_config['initial_capital']
        self.commission_rate = commission_rate or bt_config['commission_rate']
        self.slippage_rate = slippage_rate or bt_config['slippage_rate']
    
    def prepare_returns(self, 
                       panel_dict: Dict[str, pd.DataFrame]) -> Dict[str, pd.Series]:
        """
        准备收益率序列
        
        Args:
            panel_dict: {code: panel_df}
        
        Returns:
            {code: returns_series}
        """
        returns_dict = {}
        
        for code, df in panel_dict.items():
            if 'return_1d' in df.columns:
                returns = df.set_index('date')['return_1d']
            elif 'close' in df.columns:
                returns = df.set_index('date')['close'].pct_change()
            else:
                logger.warning(f"No price data for {code}")
                continue
            
            returns_dict[code] = returns
        
        return returns_dict
    
    def calculate_portfolio_returns(self,
                                    positions_df: pd.DataFrame,
                                    returns_dict: Dict[str, pd.Series]) -> pd.DataFrame:
        """
        计算组合收益率序列
        
        Args:
            positions_df: 持仓 DataFrame (date, code, weight)
            returns_dict: {code: returns_series}
        
        Returns:
            DataFrame with columns: date, portfolio_return, turnover
        """
        if positions_df.empty:
            logger.warning("Empty positions, cannot calculate returns")
            return pd.DataFrame(columns=['date', 'portfolio_return', 'turnover'])
        
        # 获取所有交易日
        all_dates = set()
        for returns in returns_dict.values():
            all_dates.update(returns.index)
        all_dates = sorted(all_dates)
        
        # 按日期展开持仓（向前填充）
        positions_df = positions_df.copy()
        positions_df['date'] = pd.to_datetime(positions_df['date'])
        
        # 获取调仓日期
        rebalance_dates = sorted(positions_df['date'].unique())
        
        # 构建每日持仓
        daily_positions = []
        current_weights = {}
        
        for date in all_dates:
            # 检查是否调仓
            if date in rebalance_dates:
                # 更新持仓
                new_positions = positions_df[positions_df['date'] == date]
                current_weights = dict(zip(new_positions['code'], new_positions['weight']))
            
            # 记录当日持仓
            if current_weights:
                for code, weight in current_weights.items():
                    daily_positions.append({
                        'date': date,
                        'code': code,
                        'weight': weight,
                    })
        
        daily_positions_df = pd.DataFrame(daily_positions)
        
        if daily_positions_df.empty:
            return pd.DataFrame(columns=['date', 'portfolio_return', 'turnover'])
        
        # 计算每日组合收益率
        portfolio_returns = []
        prev_weights = {}
        
        for date in all_dates:
            day_positions = daily_positions_df[daily_positions_df['date'] == date]
            
            if day_positions.empty:
                portfolio_returns.append({
                    'date': date,
                    'portfolio_return': 0.0,
                    'turnover': 0.0,
                })
                continue
            
            # 计算组合收益率
            port_ret = 0.0
            current_weights = {}
            
            for _, row in day_positions.iterrows():
                code = row['code']
                weight = row['weight']
                current_weights[code] = weight
                
                if code in returns_dict:
                    ret = returns_dict[code].get(date, 0.0)
                    if pd.notna(ret):
                        port_ret += weight * ret
            
            # 计算换手率
            turnover = self._calculate_turnover(prev_weights, current_weights)
            
            portfolio_returns.append({
                'date': date,
                'portfolio_return': port_ret,
                'turnover': turnover,
            })
            
            prev_weights = current_weights
        
        result_df = pd.DataFrame(portfolio_returns)
        logger.info(f"Calculated portfolio returns: {len(result_df)} days")
        
        return result_df
    
    def _calculate_turnover(self, 
                           prev_weights: Dict[str, float],
                           current_weights: Dict[str, float]) -> float:
        """
        计算换手率
        
        Args:
            prev_weights: 前一期权重
            current_weights: 当前权重
        
        Returns:
            换手率 (0~2)
        """
        if not prev_weights:
            return sum(current_weights.values())
        
        all_codes = set(prev_weights.keys()) | set(current_weights.keys())
        turnover = 0.0
        
        for code in all_codes:
            prev_w = prev_weights.get(code, 0.0)
            curr_w = current_weights.get(code, 0.0)
            turnover += abs(curr_w - prev_w)
        
        return turnover
    
    def calculate_nav(self, 
                     portfolio_returns_df: pd.DataFrame) -> pd.DataFrame:
        """
        计算净值序列（扣除交易成本）
        
        Args:
            portfolio_returns_df: 组合收益率 DataFrame
        
        Returns:
            净值 DataFrame with columns: date, nav, nav_gross
        """
        if portfolio_returns_df.empty:
            return pd.DataFrame(columns=['date', 'nav', 'nav_gross'])
        
        df = portfolio_returns_df.copy()
        
        # 计算交易成本
        df['transaction_cost'] = df['turnover'] * (self.commission_rate + self.slippage_rate)
        
        # 净收益率 = 组合收益率 - 交易成本
        df['net_return'] = df['portfolio_return'] - df['transaction_cost']
        
        # 计算累计净值
        df['nav'] = (1 + df['net_return']).cumprod() * self.initial_capital
        df['nav_gross'] = (1 + df['portfolio_return']).cumprod() * self.initial_capital
        
        logger.info(f"Calculated NAV: final={df['nav'].iloc[-1]:.2f}")
        
        return df[['date', 'nav', 'nav_gross', 'net_return', 'portfolio_return', 'turnover', 'transaction_cost']]
    
    def calculate_metrics(self, nav_df: pd.DataFrame) -> Dict[str, float]:
        """
        计算绩效指标
        
        Args:
            nav_df: 净值 DataFrame
        
        Returns:
            指标字典
        """
        if nav_df.empty or len(nav_df) < 2:
            return {}
        
        returns = nav_df['net_return'].dropna()
        nav = nav_df['nav']
        
        # 年化收益率
        total_days = (nav_df['date'].iloc[-1] - nav_df['date'].iloc[0]).days
        total_return = (nav.iloc[-1] / nav.iloc[0]) - 1
        annual_return = (1 + total_return) ** (365 / total_days) - 1 if total_days > 0 else 0
        
        # 年化波动率
        annual_vol = returns.std() * np.sqrt(252)
        
        # 夏普比率（假设无风险利率 3%）
        risk_free_rate = 0.03
        sharpe = (annual_return - risk_free_rate) / annual_vol if annual_vol > 0 else 0
        
        # 最大回撤
        cummax = nav.cummax()
        drawdown = (nav - cummax) / cummax
        max_drawdown = drawdown.min()
        
        # Calmar 比率
        calmar = annual_return / abs(max_drawdown) if max_drawdown != 0 else 0
        
        # 胜率
        win_rate = (returns > 0).sum() / len(returns) if len(returns) > 0 else 0
        
        # 平均换手率
        avg_turnover = nav_df['turnover'].mean()
        
        metrics = {
            'total_return': total_return,
            'annual_return': annual_return,
            'annual_volatility': annual_vol,
            'sharpe_ratio': sharpe,
            'max_drawdown': max_drawdown,
            'calmar_ratio': calmar,
            'win_rate': win_rate,
            'avg_turnover': avg_turnover,
            'total_days': total_days,
            'final_nav': nav.iloc[-1],
        }
        
        logger.info(f"Metrics calculated: annual_return={annual_return:.2%}, sharpe={sharpe:.2f}, max_dd={max_drawdown:.2%}")
        
        return metrics
    
    def run_backtest(self,
                    positions_df: pd.DataFrame,
                    panel_dict: Dict[str, pd.DataFrame]) -> Tuple[pd.DataFrame, Dict]:
        """
        运行完整回测
        
        Args:
            positions_df: 持仓 DataFrame
            panel_dict: 面板数据
        
        Returns:
            (nav_df, metrics_dict)
        """
        logger.info("Starting backtest...")
        
        # 准备收益率
        returns_dict = self.prepare_returns(panel_dict)
        
        # 计算组合收益率
        portfolio_returns_df = self.calculate_portfolio_returns(positions_df, returns_dict)
        
        # 计算净值
        nav_df = self.calculate_nav(portfolio_returns_df)
        
        # 计算指标
        metrics = self.calculate_metrics(nav_df)
        
        logger.info("Backtest completed")
        
        return nav_df, metrics


def save_backtest_results(nav_df: pd.DataFrame, 
                          metrics: Dict,
                          output_dir: str = None):
    """
    保存回测结果
    
    Args:
        nav_df: 净值 DataFrame
        metrics: 指标字典
        output_dir: 输出目录
    """
    if output_dir is None:
        output_dir = config.OUTPUT_DIR
    
    # 保存净值序列
    nav_dir = os.path.join(output_dir, 'nav')
    os.makedirs(nav_dir, exist_ok=True)
    
    nav_file = os.path.join(nav_dir, 'nav.csv')
    nav_df.to_csv(nav_file, index=False, encoding='utf-8-sig')
    logger.info(f"Saved NAV to {nav_file}")
    
    # 保存指标
    metrics_dir = os.path.join(output_dir, 'metrics')
    os.makedirs(metrics_dir, exist_ok=True)
    
    metrics_file = os.path.join(metrics_dir, 'metrics.json')
    with open(metrics_file, 'w', encoding='utf-8') as f:
        json.dump(metrics, f, indent=2, ensure_ascii=False)
    logger.info(f"Saved metrics to {metrics_file}")


def plot_nav(nav_df: pd.DataFrame, output_dir: str = None):
    """
    绘制净值曲线
    
    Args:
        nav_df: 净值 DataFrame
        output_dir: 输出目录
    """
    try:
        import matplotlib.pyplot as plt
        import matplotlib
        matplotlib.use('Agg')  # 非交互式后端
        
        if output_dir is None:
            output_dir = config.OUTPUT_DIR
        
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8))
        
        # 净值曲线
        ax1.plot(nav_df['date'], nav_df['nav'], label='Net NAV', linewidth=2)
        ax1.plot(nav_df['date'], nav_df['nav_gross'], label='Gross NAV', linewidth=1, alpha=0.7)
        ax1.set_xlabel('Date')
        ax1.set_ylabel('NAV')
        ax1.set_title('Portfolio Net Asset Value')
        ax1.legend()
        ax1.grid(True, alpha=0.3)
        
        # 回撤
        cummax = nav_df['nav'].cummax()
        drawdown = (nav_df['nav'] - cummax) / cummax
        ax2.fill_between(nav_df['date'], drawdown, 0, alpha=0.3, color='red')
        ax2.set_xlabel('Date')
        ax2.set_ylabel('Drawdown')
        ax2.set_title('Portfolio Drawdown')
        ax2.grid(True, alpha=0.3)
        
        plt.tight_layout()
        
        plot_file = os.path.join(output_dir, 'nav_curve.png')
        plt.savefig(plot_file, dpi=150)
        plt.close()
        
        logger.info(f"Saved NAV plot to {plot_file}")
    
    except Exception as e:
        logger.warning(f"Failed to plot NAV: {e}")


if __name__ == "__main__":
    # 测试代码
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    # 创建测试数据
    dates = pd.date_range('2023-01-01', periods=250)
    
    test_panel = {
        'stock1': pd.DataFrame({
            'date': dates,
            'close': np.random.randn(250).cumsum() + 100,
        }),
        'stock2': pd.DataFrame({
            'date': dates,
            'close': np.random.randn(250).cumsum() + 100,
        }),
    }
    
    test_positions = pd.DataFrame({
        'date': [dates[0], dates[0], dates[60], dates[60]],
        'code': ['stock1', 'stock2', 'stock1', 'stock2'],
        'weight': [0.5, 0.5, 0.6, 0.4],
    })
    
    # 运行回测
    engine = BacktestEngine()
    nav_df, metrics = engine.run_backtest(test_positions, test_panel)
    
    print("\n=== Backtest Results ===")
    print(f"Annual Return: {metrics['annual_return']:.2%}")
    print(f"Sharpe Ratio: {metrics['sharpe_ratio']:.2f}")
    print(f"Max Drawdown: {metrics['max_drawdown']:.2%}")
    print(f"\nNAV tail:")
    print(nav_df.tail())
