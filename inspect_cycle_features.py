"""
检查周期特征提取结果的脚本
"""
import pandas as pd
import os
import pickle

def inspect_cycle_features():
    """检查周期特征提取的结果"""
    
    print("="*60)
    print("周期特征提取结果检查工具")
    print("="*60)
    
    # 周期特征存储在 panel_dict 中，这是一个内存对象
    # 没有单独的输出文件，但可以从预处理后的数据中查看
    
    print("\n周期特征的存储位置：")
    print("  - 周期特征被添加到 panel_dict[code] 的 DataFrame 中")
    print("  - 包含以下列：")
    print("    * cycle_period: 主周期长度（天数）")
    print("    * cycle_phase: 当前相位（弧度）")
    print("    * cycle_strength: 周期强度（0-1）")
    print("    * cycle_regime: 市场状态（'bullish', 'bearish', 'neutral'）")
    
    print("\n如何查看周期特征：")
    print("  1. 在 main.py 中，step3_extract_cycle 返回的 panel_dict 包含周期特征")
    print("  2. 可以在 strategy.py 的 generate_evidence_pack 函数中访问这些特征")
    print("  3. 周期特征会被包含在传递给 LLM 的 evidence_pack 中")
    
    print("\n建议：添加周期特征导出功能")
    print("  - 修改 main.py，在 step3 后保存 panel_dict 到 pickle 文件")
    print("  - 或导出 CSV 格式供人工查看")
    
    # 检查是否有缓存的数据
    cache_dirs = [
        "data_cache/daily",
        "data_cache/financial",
        "output"
    ]
    
    print("\n当前数据文件：")
    for cache_dir in cache_dirs:
        if os.path.exists(cache_dir):
            files = os.listdir(cache_dir)
            if files:
                print(f"\n{cache_dir}:")
                for f in files[:5]:  # 只显示前5个
                    print(f"  - {f}")
                if len(files) > 5:
                    print(f"  ... 还有 {len(files)-5} 个文件")

if __name__ == "__main__":
    inspect_cycle_features()
