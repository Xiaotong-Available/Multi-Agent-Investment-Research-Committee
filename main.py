"""
主程序入口
端到端量化投研流程：数据下载 -> 预处理 -> 周期提取 -> LLM分析 -> 策略生成 -> 回测
"""
import logging
import argparse
from datetime import datetime
import pandas as pd
import config
from data_baostock import BaostockClient, get_stock_universe, batch_download
from preprocess import merge_price_financial_to_panel, calculate_percentile_features
from cycle import add_cycle_features
from strategy import StrategyGenerator, save_positions, save_signals_history
from backtest import BacktestEngine, save_backtest_results, plot_nav
from report import ReportGenerator
from llm_agent import MultiAgentRunner, DummyLLMClient, GLMLLMClient, DeepSeekLLMClient
from agents import AgentRegistry
import os

# 配置日志
logging.basicConfig(
    level=getattr(logging, config.LOG_CONFIG['level']),
    format=config.LOG_CONFIG['format'],
    handlers=[
        logging.FileHandler(config.LOG_CONFIG['file'], encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def parse_args():
    """解析命令行参数"""
    parser = argparse.ArgumentParser(description='Multi-Agent 量化投研系统')
    
    parser.add_argument('--start', type=str, default=config.DEFAULT_START_DATE,
                       help='开始日期 YYYY-MM-DD')
    parser.add_argument('--end', type=str, default=config.DEFAULT_END_DATE,
                       help='结束日期 YYYY-MM-DD')
    parser.add_argument('--universe', type=str, default=config.DEFAULT_UNIVERSE,
                       choices=['all', 'hs300', 'zz500', 'custom'],
                       help='股票池')
    parser.add_argument('--topn', type=int, default=config.STRATEGY_CONFIG['top_n'],
                       help='持仓数量')
    parser.add_argument('--demo', action='store_true',
                       help='Demo 模式（只运行小样本）')
    parser.add_argument('--skip-download', action='store_true',
                       help='跳过数据下载（使用缓存）')
    parser.add_argument('--llm', type=str, default='dummy',
                       choices=['dummy', 'deepseek', 'glm'],
                       help='LLM 类型')
    
    return parser.parse_args()


def step1_download_data(stock_list, start_date, end_date, skip_download=False):
    """步骤1: 下载数据"""
    logger.info("\n" + "="*60)
    logger.info("STEP 1: 数据下载")
    logger.info("="*60)
    
    if skip_download:
        logger.info("Skipping download, will use cached data")
        # 从缓存加载
        from data_baostock import load_cache
        data_dict = {}
        for code in stock_list:
            daily_df = load_cache(code, 'daily')
            financial_df = load_cache(code, 'financial')
            if daily_df is not None:
                data_dict[code] = {
                    'daily': daily_df,
                    'financial': financial_df,
                }
        return data_dict
    
    # 批量下载
    data_dict = batch_download(
        stock_list,
        start_date,
        end_date,
        data_types=['daily', 'financial']
    )
    
    logger.info(f"Downloaded data for {len(data_dict)} stocks")
    return data_dict


def step2_preprocess(data_dict):
    """步骤2: 预处理与特征工程"""
    logger.info("\n" + "="*60)
    logger.info("STEP 2: 预处理与特征工程")
    logger.info("="*60)
    
    # 分离价格和财务数据
    price_dict = {code: data.get('daily') for code, data in data_dict.items() if data.get('daily') is not None}
    financial_dict = {code: data.get('financial') for code, data in data_dict.items()}
    
    # 合并到 panel
    panel_dict = merge_price_financial_to_panel(price_dict, financial_dict)
    
    # 计算分位数特征
    percentile_cols = ['peTTM', 'pbMRQ', 'vol_20']
    panel_dict = calculate_percentile_features(panel_dict, percentile_cols)
    
    logger.info(f"Preprocessed {len(panel_dict)} stocks")
    
    return panel_dict


def step3_extract_cycle(panel_dict):
    """步骤3: 提取周期特征"""
    logger.info("\n" + "="*60)
    logger.info("STEP 3: 周期特征提取")
    logger.info("="*60)
    
    panel_dict = add_cycle_features(panel_dict)
    
    logger.info(f"Added cycle features for {len(panel_dict)} stocks")
    
    return panel_dict


def step4_generate_strategy(panel_dict, start_date, end_date, llm_client):
    """步骤4: 策略生成"""
    logger.info("\n" + "="*60)
    logger.info("STEP 4: 策略生成（Multi-Agent 决策）")
    logger.info("="*60)
    
    # 创建 Agent 注册器和运行器
    registry = AgentRegistry()
    runner = MultiAgentRunner(registry=registry, llm_client=llm_client)
    
    # 创建策略生成器
    generator = StrategyGenerator(runner=runner)
    
    # 运行完整策略
    positions_df, signals_history = generator.run_full_strategy(
        panel_dict,
        start_date,
        end_date
    )
    
    logger.info(f"Generated {len(positions_df)} position records")
    
    # 保存
    save_positions(positions_df)
    save_signals_history(signals_history)
    
    return positions_df, signals_history


def step5_backtest(positions_df, panel_dict):
    """步骤5: 回测"""
    logger.info("\n" + "="*60)
    logger.info("STEP 5: 回测与绩效评估")
    logger.info("="*60)
    
    engine = BacktestEngine()
    nav_df, metrics = engine.run_backtest(positions_df, panel_dict)
    
    # 保存
    save_backtest_results(nav_df, metrics)
    
    # 绘图
    plot_nav(nav_df)
    
    logger.info("Backtest completed")
    
    return nav_df, metrics


def step6_generate_reports(signals_history, metrics):
    """步骤6: 生成报告"""
    logger.info("\n" + "="*60)
    logger.info("STEP 6: 生成投研报告")
    logger.info("="*60)
    
    generator = ReportGenerator()
    
    # 生成股票报告
    generator.save_stock_reports(signals_history)
    
    # 生成委员会纪要
    generator.save_committee_minutes(signals_history, metrics)
    
    logger.info("Reports generated")


def main():
    """主流程"""
    args = parse_args()
    
    # 设置 demo 模式
    if args.demo:
        config.DEMO_MODE = True
        # Demo模式使用特定日期（sh.603214于2018-03-30上市）
        args.start = config.DEMO_START_DATE
        args.end = config.DEMO_END_DATE
        logger.info("Running in DEMO mode")
    
    logger.info("\n" + "="*60)
    logger.info("Multi-Agent 量化投研系统启动")
    logger.info("="*60)
    logger.info(f"日期范围: {args.start} - {args.end}")
    logger.info(f"股票池: {args.universe}")
    logger.info(f"持仓数量: {args.topn}")
    logger.info(f"LLM 类型: {args.llm}")
    
    try:
        # 获取股票列表
        with BaostockClient():
            if args.universe == 'custom' or config.DEMO_MODE:
                stock_list = config.DEMO_STOCK_LIST if config.DEMO_MODE else config.CUSTOM_STOCK_LIST
            else:
                stock_list = get_stock_universe(args.end, args.universe)
        
        if not stock_list:
            logger.error("No stocks found in universe")
            return
        
        logger.info(f"Stock list: {stock_list}")
        
        # Step 1: 下载数据
        data_dict = step1_download_data(stock_list, args.start, args.end, args.skip_download)
        
        if not data_dict:
            logger.error("No data downloaded")
            return
        
        # Step 2: 预处理
        panel_dict = step2_preprocess(data_dict)
        
        if not panel_dict:
            logger.error("Preprocessing failed")
            return
        
        # Step 3: 周期提取
        panel_dict = step3_extract_cycle(panel_dict)
        
        # 创建 LLM 客户端
        if args.llm == 'deepseek':
            api_key = os.getenv('DEEPSEEK_API_KEY') or config.LLM_CONFIG.get('api_key')
            if not api_key:
                logger.warning("DeepSeek API key not found, falling back to Dummy LLM")
                llm_client = DummyLLMClient()
            else:
                llm_client = DeepSeekLLMClient(api_key=api_key)
        elif args.llm == 'glm':
            api_key = os.getenv('GLM_API_KEY') or config.LLM_CONFIG.get('api_key')
            if not api_key:
                logger.warning("GLM API key not found, falling back to Dummy LLM")
                llm_client = DummyLLMClient()
            else:
                llm_client = GLMLLMClient(api_key=api_key)
        else:
            llm_client = DummyLLMClient()
        
        # Step 4: 策略生成
        positions_df, signals_history = step4_generate_strategy(
            panel_dict, 
            args.start, 
            args.end,
            llm_client
        )
        
        if positions_df.empty:
            logger.warning("No positions generated")
            # 仍然继续生成报告
        
        # Step 5: 回测
        if not positions_df.empty:
            nav_df, metrics = step5_backtest(positions_df, panel_dict)
        else:
            nav_df = pd.DataFrame()
            metrics = {}
        
        # Step 6: 生成报告
        if signals_history:
            step6_generate_reports(signals_history, metrics)
        
        # 打印摘要
        logger.info("\n" + "="*60)
        logger.info("任务完成摘要")
        logger.info("="*60)
        logger.info(f"调仓次数: {len(signals_history)}")
        logger.info(f"持仓记录数: {len(positions_df)}")
        
        if metrics:
            logger.info(f"\n回测绩效:")
            logger.info(f"  年化收益率: {metrics.get('annual_return', 0):.2%}")
            logger.info(f"  夏普比率: {metrics.get('sharpe_ratio', 0):.2f}")
            logger.info(f"  最大回撤: {metrics.get('max_drawdown', 0):.2%}")
        
        logger.info(f"\n输出目录: {config.OUTPUT_DIR}")
        logger.info("  - positions/: 持仓文件")
        logger.info("  - reports/: 投研报告")
        logger.info("  - nav/: 净值曲线")
        logger.info("  - metrics/: 绩效指标")
        
        logger.info("\n✅ 所有任务完成!")
    
    except Exception as e:
        logger.error(f"Pipeline failed: {e}", exc_info=True)
        raise


if __name__ == "__main__":
    main()
