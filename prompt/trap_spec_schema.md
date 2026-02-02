# 专家陷阱生成协议（Trap Spec Schema）

**核心理念**：陷阱不是前置标签，而是专家推理的产物。

## 统一输出格式

每位专家必须在输出中包含 `trap_spec` 字段：

```json
{
  "trap_spec": {
    "primary_failure_path": "一句话描述最大风险（例如：集采降价导致盈利预期崩塌）",
    "mechanism": "风险如何发生的因果链（例如：政策冲击→毛利率压缩→盈利下滑→估值杀跌）",
    "necessary_conditions": [
      "风险发生必须满足什么条件？",
      "例如：医保控费政策持续加码",
      "例如：研发管线无重磅产品上市"
    ],
    "early_warning_indicators": [
      "哪些指标最早变坏？",
      "例如：毛利率连续2季度下滑>5%",
      "例如：应收账款周转天数激增"
    ],
    "market_misbelief": "市场当前最大的误判是什么？（例如：市场相信创新药溢价永续，忽视集采风险）",
    "damage_type": "permanent_loss / drawdown / valuation_compression",
    "severity": "low / medium / high"
  }
}
```

## 专家角色自然分化

不同投资风格会自然输出不同陷阱：

- **Buffett**：买贵导致复利失效（估值压缩陷阱）
- **Munger**：激励扭曲导致爆雷（治理陷阱）
- **Marks**：周期顶部风险溢价不足（周期陷阱）
- **Graham**：估值共识崩塌（安全边际消失陷阱）
- **Lynch**：成长故事破灭（PEG失效陷阱）
- **Soros**：反身性拐点踩踏（叙事陷阱）
- **Druckenmiller**：宏观拐点错位（趋势反转陷阱）
- **Simons**：统计关系漂移（模型陷阱）
- **Livermore**：技术形态破坏（动能消失陷阱）
- **Hetty Green**：危机现金流断裂（生存陷阱）

## 委员会聚合逻辑

委员会最终输出 **Top-3 Failure Paths**（最可能爆雷路径），基于：
- 专家提及频率
- 风险严重程度
- 早期预警信号的可检测性
