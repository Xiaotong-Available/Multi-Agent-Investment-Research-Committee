# 🤖 AI投研委员会 - 多专家辩论决策系统

<div align="center">

![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)
![License](https://img.shields.io/badge/version-2.0-red.svg)

**🚀 创新的AI量化投研系统，让12位投资大师为你辩论**

[快速开始](#快速开始) | [功能演示](#功能演示) | [配置说明](#配置说明) | [API文档](#api接口)

</div>

---

## 🎯 项目简介

AI投研委员会是一个**创新的智能股票分析系统**，模拟真实的投资委员会决策流程：

> 多位投资风格迥异的AI专家同时分析股票 → 识别核心争议点 → 展开辩论互相驳斥 → 最终形成委员会决策

### 核心亮点

| 特性 | 说明 |
|------|------|
| 🧠 **思维链可视化** | 展示每位专家的完整推理过程 |
| ⚔️ **专家辩论** | 观看专家们如何互相驳斥、挑战彼此观点 |
| 🔄 **立场变化追踪** | 记录辩论过程中专家立场的演变 |
| 📊 **实时分析** | 输入任意股票代码，实时观看分析进度 |
| 🌐 **中英文支持** | 支持股票代码或中文名称输入 |

---

## 📸 功能演示

### 主界面
![主界面](screenshots/main.png)

### 实时分析进度
![实时分析](screenshots/realtime.png)

### 思维链展示
![思维链](screenshots/thinking.png)

### 专家辩论详情
![辩论过程](screenshots/debate.png)

### 专家立场变化和最后立场
![立场变化](screenshots/change.png)
![最终立场](screenshots/expert_opinion.png)

---

## 🎓 投资大师阵容

系统内置 **12位投资风格迥异的AI专家**：

| 专家 | 风格 | 核心理念 |
|------|------|----------|
| 👨‍💼 巴菲特 | 价值投资 | 好公司+好价格+长期持有 |
| 🧠 芒格 | 价值投资 | 栅格思维、多元模型 |
| 📊 霍华德·马克斯 | 逆向投资 | 市场周期、风险控制 |
| 📈 格雷厄姆 | 低估值投资 | 安全边际、清算价值 |
| 💡 彼得·林奇 | 成长投资 | 十倍股、PEG估值 |
| 🔄 达利欧 | 全天候 | 风险平价、经济机器 |
| 🎯 威廉·欧奈尔 | CAN SLIM | 业绩增长、技术突破 |
| 💰 费雪 | 成长股 | 闲聊法、研发投入 |
| 🛡️ 卡拉曼 | 困境投资 | 深度价值、催化剂 |
| 🎲 格林布拉特 | 价值套利 | 神奇公式、低估值+高盈利 |
| 🇨🇳 A股专家 | A股特色 | 政策市、题材炒作 |
| 🏭 行业专家 | 产业研究 | 产业链、竞争格局 |

---

## 🚀 快速开始

### 1. 环境要求

- Python 3.8+
- Windows / Linux / macOS
- DeepSeek API Key（或兼容OpenAI格式的API）

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置API Key

编辑 `config.py` 文件，找到 `LLM_CONFIG` 配置项：

```python
LLM_CONFIG = {
    "provider": "deepseek",
    "model_name": "deepseek-chat",
    "api_key": "你的API Key",  # 👈 在这里填入你的DeepSeek API Key
    "api_base": "https://api.deepseek.com/v1/chat/completions",
    ...
}
```

**获取API Key**: [DeepSeek API开放平台](https://platform.deepseek.com/)

### 4. 启动服务

```bash
cd api
python app.py
```

### 5. 访问系统

打开浏览器访问: **http://127.0.0.1:5000**

---

## 📖 使用指南

### 基本操作

1. **输入股票**: 在搜索框输入股票代码（如 `600519`）或名称（如 `贵州茅台`）
2. **查看报告**: 点击「查看报告」按钮加载已有分析
3. **实时分析**: 点击「🚀 实时分析」按钮从头开始分析

### 支持的输入格式

| 输入类型 | 示例 | 说明 |
|----------|------|------|
| 纯数字代码 | `600519` | 自动识别上海/深圳 |
| 带市场前缀 | `sh.600519` | 明确指定市场 |
| 中文名称 | `贵州茅台` | 智能匹配股票 |
| 模糊搜索 | `茅台` | 自动补全 |

### 实时分析流程

```
📊 数据准备 → 📋 证据包 → 🤖 专家分析 → ⚔️ 辩论 → 📝 报告生成
```

分析过程中：
- 实时显示每一步进度
- 可查看实时日志输出
- 支持中途取消

---

## ⚙️ 配置说明

### 主要配置项

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `api_key` | LLM API密钥 | 必填 |
| `model_name` | 模型名称 | `deepseek-chat` |
| `debate_rounds` | 辩论轮数 | 2 |
| `enable_devil_advocate` | 魔鬼代言人 | `True` |
| `cache_enabled` | LLM结果缓存 | `True` |

### 数据配置

```python
# 数据缓存目录
DATA_CACHE_DIR = "data_cache"

# 股票池配置
DEFAULT_UNIVERSE = "hs300"  # 可选: all, hs300, zz500, custom

# Demo模式
DEMO_MODE = True  # 开启后使用预定义股票池
```

---

## 🔌 API接口

### REST API

| 接口 | 方法 | 说明 |
|------|------|------|
| `GET /` | GET | 前端页面 |
| `GET /api/stocks` | GET | 获取已分析股票列表 |
| `GET /api/report/<code>` | GET | 获取分析报告 |
| `GET /api/debate/<code>` | GET | 获取辩论详情 |
| `GET /api/search/<keyword>` | GET | 搜索股票 |
| `GET /api/analyze/<code>` | GET | **SSE实时分析流** |

### SSE实时分析

```javascript
// 前端示例
const source = new EventSource('/api/analyze/sh.600519');
source.onmessage = function(e) {
    const data = JSON.parse(e.data);
    console.log(data.step, data.progress, data.message);
};
```

---

## 📁 项目结构

```
expert_team/
├── api/
│   ├── app.py              # Flask API服务
│   └── static/
│       └── index.html      # 前端界面
├── agents/                 # Agent定义
│   ├── debate.py           # 辩论逻辑
│   ├── moderator.py         # 主持人
│   └── registry.py         # Agent注册
├── inference/              # 推理引擎
├── memory/                 # 记忆系统
├── output/
│   ├── reports/            # 分析报告
│   ├── traces/             # 辩论轨迹
│   └── memory/             # 经验积累
├── config.py               # 配置文件
├── llm_agent.py           # LLM客户端
└── report.py              # 报告生成
```

---

## 🧪 运行测试

```bash
# 测试单只股票完整流程
python run_trace_test.py

# 运行单元测试
pytest tests/ -v
```

---

## ❓ 常见问题

**Q: API调用失败？**
> 检查 `config.py` 中的 `api_key` 是否正确，以及网络连接。

**Q: 分析时间过长？**
> 首次分析需要下载数据和调用多次LLM，预计3-5分钟。后续有缓存会更快。

**Q: 支持哪些股票？**
> 支持所有A股股票，包括沪深主板、创业板、科创板。

---

## 📄 许可证

MIT License

---

## 🙏 致谢

- [DeepSeek](https://deepseek.com/) - LLM模型支持
- [Baostock](http://baostock.com/) - A股数据支持
- [Chart.js](https://www.chartjs.org/) - 图表渲染

---

<div align="center">

**如果这个项目对你有帮助，请给个 ⭐ Star！**

</div>
