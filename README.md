# 🤖 Multi-Agent 量化投研系统

<div align="center">

![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)
![Version](https://img.shields.io/badge/version-1.0.0-orange.svg)

**端到端的量化投资研究框架，基于多投资大师人格的 LLM Agent 委员会决策机制**

[English Documentation](README_EN.md) | [更新日志](CHANGELOG.md) | [常见问题](#faq)

</div>

---

## 📋 目录

- [项目简介](#项目简介)
- [核心特性](#核心特性)
- [投资大师人格](#投资大师人格)
- [系统架构](#系统架构)
- [快速开始](#快速开始)
- [详细用法](#详细用法)
- [配置说明](#配置说明)
- [扩展开发](#扩展开发)
- [输出说明](#输出说明)
- [注意事项](#注意事项)
- [FAQ](#faq)
- [未来规划](#未来规划)

---

## 项目简介

本系统是一个**端到端量化投研框架**，创新性地将 **10 位投资大师的投资哲学** 编码为 AI Agent，通过 LLM 的推理能力实现：

- 🎯 **智能选股**：融合价值投资、成长投资、趋势交易等多维度分析
- 🛡️ **陷阱识别**：系统性识别 5 大经典投资陷阱
- 📊 **周期定位**：基于信号处理技术的市场周期分析
- 📈 **风险控制**：多层次风险评估与仓位管理

> **核心理念**：让 AI 像资深投资大师一样思考，而非简单地拟合历史数据

---

## 核心特性

### 数据层
| 功能 | 描述 |
|------|------|
| 📥 数据获取 | 基于 baostock 获取 A 股日线、财务、估值数据 |
| 💾 本地缓存 | 自动缓存，支持增量更新 |
| 🔄 数据清洗 | 停牌处理、缺失值填充、数据对齐 |

### 特征工程
| 功能 | 描述 |
|------|------|
| 📈 价格指标 | MA、波动率、回撤、流动性、动量 |
| 📉 财务指标 | CFO 质量、杠杆率、杜邦分析 |
| 🎯 技术指标 | RSI、MACD、布林带 |
| 📊 估值分位 | PE/PB 相对历史分位数 |

### 核心算法
| 功能 | 描述 |
|------|------|
| 🔄 周期提取 | FFT/HP 滤波提取价格周期、相位、强度 |
| 🚨 陷阱检测 | 5 大投资陷阱识别（财务幻象、周期顶部、拥挤交易、估值共识、叙事泡沫） |
| 🏛️ 委员会决策 | 投票机制、否决权、共识/分歧识别 |
| 📋 策略生成 | 基于多 Agent 评审的选股与调仓 |

### LLM 集成
| 功能 | 描述 |
|------|------|
| 🤖 多 Agent 架构 | 10 种投资大师人格协同评审 |
| 🔌 多模型支持 | DeepSeek、GLM-4、Dummy（本地测试） |
| 💾 响应缓存 | 避免重复调用，降低成本 |
| 🔍 联网搜索 | 实时获取公司信息（可选） |

---

## 投资大师人格

系统采用**两层委员会架构**，确保投研与交易分离：

### Layer A：投研层（年尺度）
| 风格 | 大师 | 关注点 | 决策周期 |
|------|------|--------|----------|
| `buffett` | 沃伦·巴菲特 | 护城河、安全边际、所有者收益 | 多年 |
| `munger` | 查理·芒格 | 多学科思维、激励机制、逆向思考 | 多年 |
| `howard_marks` | 霍华德·马克斯 | 周期意识、风险溢价、逆向投资 | 周期 |
| `graham_deep_value` | 本杰明·格雷厄姆 | 清算价值、深度价值、安全边际 | 多年 |
| `lynch` | 彼得·林奇 | 常识成长、PEG、十倍股识别 | 年度 |

### Layer B：交易层（日周尺度）
| 风格 | 大师 | 关注点 | 决策周期 |
|------|------|--------|----------|
| `livermore` | 杰西·利弗莫尔 | 趋势跟踪、情绪识别、关键点位 | 日 |
| `druckenmiller` | 德鲁肯米勒 | 集中持仓、趋势成长、快速纠错 | 周 |
| `soros` | 乔治·索罗斯 | 反身性、叙事循环、拐点交易 | 周 |
| `simons` | 詹姆斯·西蒙斯 | 量化信号、统计套利 | 日 |
| `behavior_finance` | 行为金融专家 | 羊群效应、认知偏差、错杀机会 | 周 |

---

## 系统架构

```
┌─────────────────────────────────────────────────────────────────┐
│                         主流程 (main.py)                         │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐      │
│  │  Step 1 │ →  │  Step 2 │ →  │  Step 3 │ →  │  Step 4 │      │
│  │数据下载  │    │ 预处理   │    │周期提取  │    │策略生成  │      │
│  └─────────┘    └─────────┘    └─────────┘    └─────────┘      │
│       ↓              ↓              ↓              ↓            │
│  data_baostock   preprocess.py     cycle.py    strategy.py      │
│                                                    ↓            │
│  ┌─────────┐    ┌─────────┐    ┌─────────────────────────┐    │
│  │  Step 5 │ ←  │  Step 6 │    │     Multi-Agent 引擎     │    │
│  │  回测   │    │ 生成报告 │    │  ┌───────────────────┐   │    │
│  └─────────┘    └─────────┘    │  │ Layer A: 投研层    │   │    │
│       ↓                         │  │ (5位大师协同评审)  │   │    │
│  backtest.py                    │  └───────────────────┘   │    │
│                                  │  ┌───────────────────┐   │    │
│                                  │  │ Layer B: 交易层    │   │    │
│                                  │  │ (5位大师协同评审)  │   │    │
│                                  │  └───────────────────┘   │    │
│                                  │    agents/styles.py      │    │
│                                  │    llm_agent.py          │    │
│                                  └─────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

### 核心模块说明

```
expert_team/
├── main.py                    # 主程序入口
├── config.py                  # 全局配置中心
│
├── data_baostock.py           # 数据下载与缓存
├── preprocess.py              # 预处理与特征工程
├── cycle.py                   # 周期提取模块
├── trap_signals.py            # 陷阱信号检测
├── llm_agent.py               # LLM 客户端与委员会决策
├── strategy.py                # 策略生成
├── backtest.py                # 回测引擎
├── report.py                  # 报告生成
│
├── agents/                    # Multi-Agent 架构
│   ├── __init__.py
│   ├── base.py               # Agent 基类
│   ├── styles.py             # 投资风格定义
│   ├── registry.py           # Agent 注册器
│   └── experience/           # 经验记忆系统
│       ├── principles.yaml   # 投资原则
│       ├── cases.jsonl       # 案例库
│       └── memory.py         # 记忆管理
│
├── prompt/                    # 投资大师 Prompt 模板
│   ├── buffett_prompt.md     # 巴菲特风格
│   ├── munger_prompt.md      # 芒格风格
│   ├── howard_marks_prompt.md # 马克斯风格
│   └── ...                   # 其他大师
│
├── data_cache/               # 数据缓存目录
│   ├── daily/               # 日线数据
│   ├── financial/           # 财务数据
│   └── valuation/           # 估值数据
│
└── output/                   # 输出目录
    ├── positions/           # 持仓文件
    ├── reports/             # 投研报告
    ├── nav/                 # 净值曲线
    ├── metrics/             # 绩效指标
    └── llm_cache.jsonl      # LLM 缓存
```

---

## 快速开始

### 1. 环境准备

```bash
# 克隆项目
git clone https://github.com/your-repo/expert_team.git
cd expert_team

# 创建虚拟环境（推荐）
python -m venv venv
# Windows
venv\Scripts\activate
# Linux/Mac
source venv/bin/activate

# 安装依赖
pip install -r requirements.txt
```

### 2. 配置 API Key（可选）

**使用 DeepSeek（推荐）：**
```powershell
# Windows PowerShell
$env:DEEPSEEK_API_KEY = "your_api_key_here"
```

**使用 GLM-4：**
```powershell
# Windows PowerShell
$env:GLM_API_KEY = "your_api_key_here"
```

> 💡 不配置 API Key 也可以运行，系统会使用 Dummy LLM 模式（模拟响应）

### 3. 首次运行（Demo 模式）

```bash
python main.py --demo
```

Demo 模式特点：
- ✅ 无需 API Key（使用模拟 LLM）
- ⚡ 快速验证流程完整性
- 📊 分析 5 只代表性股票
- 📝 生成完整投研报告

---

## 详细用法

### 命令行参数

| 参数 | 说明 | 默认值 | 示例 |
|------|------|--------|------|
| `--start` | 开始日期 (YYYY-MM-DD) | 2015-01-01 | `--start 2023-01-01` |
| `--end` | 结束日期 (YYYY-MM-DD) | 2025-12-31 | `--end 2024-12-31` |
| `--universe` | 股票池 | hs300 | `--universe zz500` |
| `--topn` | 持仓数量 | 20 | `--topn 30` |
| `--demo` | Demo 模式 | False | `--demo` |
| `--skip-download` | 跳过下载，使用缓存 | False | `--skip-download` |
| `--llm` | LLM 类型 | dummy | `--llm deepseek` |

### 使用示例

**示例 1：完整回测（使用 DeepSeek）**
```bash
python main.py --start 2020-01-01 --end 2024-12-31 --universe hs300 --topn 20 --llm deepseek
```

**示例 2：使用缓存数据快速测试**
```bash
python main.py --start 2023-01-01 --end 2024-06-30 --skip-download
```

**示例 3：创业板选股**
```bash
python main.py --start 2022-01-01 --end 2024-12-31 --universe zz500 --topn 15 --llm glm
```

**示例 4：自定义股票池**
```python
# 在 config.py 中设置
CUSTOM_STOCK_LIST = [
    "sh.600519",  # 贵州茅台
    "sz.000858",  # 五粮液
    "sh.601318",  # 中国平安
]

# 运行
python main.py --universe custom
```

---

## 配置说明

所有参数集中在 `config.py`，以下是主要配置项：

### 数据配置
```python
DEFAULT_START_DATE = "2015-01-01"
DEFAULT_END_DATE = "2025-12-31"
DEFAULT_UNIVERSE = "hs300"
```

### 周期参数
```python
CYCLE_PARAMS = {
    "method": "fft",           # fft / hp_filter / stl
    "window": 252,             # 分析窗口（交易日）
    "min_period": 20,          # 最小周期
    "max_period": 120,         # 最大周期
}
```

### 陷阱阈值
```python
TRAP_THRESHOLDS = {
    "cfo_quality_low": 0.7,     # CFO/净利润 < 0.7 触发财务幻象
    "cycle_strength_high": 0.7, # 周期强度 > 0.7
    "pe_high": 0.9,            # PE 历史分位 > 90%
    "turnover_high": 0.9,      # 换手率分位 > 90%
    # ...更多阈值
}
```

### LLM 配置
```python
LLM_CONFIG = {
    "provider": "deepseek",           # deepseek / glm / dummy
    "model_name": "deepseek-chat",    # 模型名称
    "api_key": "",                    # API Key
    "cache_enabled": True,            # 是否缓存响应
    "temperature": 0.3,              # 温度参数
}
```

### 策略参数
```python
STRATEGY_CONFIG = {
    "rebalance_freq": "M",   # M=月度, W=周度, Q=季度
    "top_n": 20,             # 持仓数量
    "candidate_pool_size": 100,  # 候选池大小（控制成本）
}
```

### 回测参数
```python
BACKTEST_CONFIG = {
    "initial_capital": 1_000_000,  # 初始资金
    "commission_rate": 0.0003,     # 双边手续费 0.03%
    "slippage_rate": 0.001,        # 滑点 0.1%
    "benchmark": "hs300",          # 基准指数
}
```

---

## 扩展开发

### 添加新的投资大师

1. **创建 Prompt 文件** (`prompt/your_name_prompt.md`)
```markdown
你是 XXX 风格的投资经理...
你的投资哲学是：
1. ...
2. ...

请输出 JSON 格式：
{
  "decision": "BUY/HOLD/REJECT",
  "confidence": 0.0-1.0,
  ...
}
```

2. **注册新风格** (`agents/styles.py`)
```python
AGENT_CONFIG['your_style'] = {
    'name': 'Your Name',
    'layer': 'research',  # 或 'trading'
    'horizon': 'yearly',
}
```

3. **启用风格** (`config.py`)
```python
AGENT_CONFIG['enabled_styles'].append('your_style')
```

### 接入其他 LLM

在 `llm_agent.py` 中继承 `BaseLLMClient`：

```python
class CustomLLMClient(BaseLLMClient):
    def __init__(self, api_key: str = None):
        self.api_key = api_key
    
    def call(self, prompt: str) -> str:
        # 调用你的 LLM API
        response = your_api_call(prompt)
        return response
```

### 添加新的陷阱信号

在 `trap_signals.py` 中添加检测函数：

```python
def detect_your_trap(row: pd.Series, thresholds: Dict) -> Dict:
    """检测你的陷阱"""
    # 实现检测逻辑
    return {
        'triggered': triggered,
        'signals': signals,
        'evidence': evidence,
        'severity': severity,
    }
```

然后在 `generate_evidence_pack()` 中调用。

---

## 输出说明

### 目录结构

```
output/
├── positions/
│   ├── positions_all.csv      # 全部持仓记录
│   └── positions_YYYYMMDD.csv # 按调仓日分割
│
├── reports/
│   ├── YYYYMMDD_CODE_BUY.md       # 买入报告
│   ├── YYYYMMDD_CODE_REJECT.md    # 拒绝报告
│   ├── committee_minutes_*.md     # 委员会纪要
│   └── backtest_CODE_*.md         # 回测分析
│
├── nav/
│   └── nav.csv                # 净值序列
│
├── metrics/
│   └── metrics.json           # 绩效指标
│
├── nav_curve.png              # 净值曲线图
├── pipeline.log               # 运行日志
├── llm_cache.jsonl            # LLM 响应缓存
└── signals_history.jsonl      # 信号历史
```

### 绩效指标

```json
{
  "total_return": 0.25,          # 总收益率
  "annual_return": 0.15,         # 年化收益率
  "annual_volatility": 0.20,     # 年化波动率
  "sharpe_ratio": 0.6,           # 夏普比率
  "max_drawdown": -0.12,         # 最大回撤
  "calmar_ratio": 1.25,          # 卡玛比率
  "win_rate": 0.55,              # 胜率
  "avg_turnover": 0.05,          # 平均换手率
  "final_nav": 1250000           # 最终净值
}
```

---

## 注意事项

1. **数据源**
   - baostock 数据可能存在缺失，建议先运行 demo 模式检查数据质量
   - 复权数据可能不准确，建议使用不复权数据（adjustflag=3）

2. **LLM 成本**
   - 启用真实 LLM 时注意控制候选池大小
   - 建议启用缓存功能（`cache_enabled: True`）

3. **回测局限**
   - 未考虑停牌、涨跌停等极端情况
   - 实盘需谨慎，建议先用小资金验证

4. **未来函数**
   - 财务数据使用 `pubDate` 对齐，确保不引入未来信息

5. **系统要求**
   - 内存建议 8GB 以上（大量股票分析时）
   - 首次运行需下载数据，预计 10-30 分钟

---

## FAQ

### Q1: 运行速度慢怎么办？

1. 使用 Demo 模式快速验证：`python main.py --demo`
2. 减小候选池大小：`STRATEGY_CONFIG['candidate_pool_size'] = 50`
3. 启用缓存：`LLM_CONFIG['cache_enabled'] = True`
4. 跳过数据下载：`python main.py --skip-download`

### Q2: API 调用失败？

1. 检查 API Key 是否正确设置
2. 查看 `pipeline.log` 中的错误信息
3. 确认网络连接正常
4. 使用 Dummy 模式降级运行

### Q3: 如何只分析特定股票？

在 `config.py` 中修改：
```python
CUSTOM_STOCK_LIST = ["sh.600519", "sz.000858", ...]
DEFAULT_UNIVERSE = "custom"
```

### Q4: 如何调整持仓数量？

```bash
python main.py --topn 30  # 持仓30只
```

或在 `config.py` 中修改：
```python
STRATEGY_CONFIG['top_n'] = 30
```

### Q5: 生成的报告在哪里？

报告保存在 `output/reports/` 目录下，按股票和日期命名。

### Q6: 如何启用联网搜索？

在 `config.py` 中：
```python
LLM_CONFIG['search_config']['enable_real_search'] = True
```

---

## 未来规划

- [ ] 接入新闻/舆情数据
- [ ] 接入一致预期数据
- [ ] 实现经验记忆系统（Principles + Cases + Reflection）
- [ ] 支持多因子模型集成
- [ ] 实时交易接口
- [ ] 更多投资大师人格（达里奥、格林布拉特等）
- [ ] 强化学习优化委员会权重
- [ ] 支持港股/美股市场

---

## 贡献指南

欢迎提交 Issue 和 PR！

1. Fork 本项目
2. 创建分支 (`git checkout -b feature/AmazingFeature`)
3. 提交更改 (`git commit -m 'Add some AmazingFeature'`)
4. 推送到分支 (`git push origin feature/AmazingFeature`)
5. 提交 Pull Request

---

## 许可证

MIT License - 详见 [LICENSE](LICENSE)

---

## 联系

- 项目维护者：[@yourname](https://github.com/yourname)
- 邮箱：your.email@example.com
- 问题反馈：[GitHub Issues](https://github.com/your-repo/expert_team/issues)

---

<div align="center">

**如果本项目对你有帮助，欢迎 star ⭐ 支持！**

</div>
