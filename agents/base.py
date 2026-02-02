"""
投资大师 Agent 基类
定义统一接口和抽象方法
"""
from abc import ABC, abstractmethod
from typing import Dict, Any
import logging

logger = logging.getLogger(__name__)


class BaseInvestorAgent(ABC):
    """投资大师 Agent 抽象基类"""
    
    def __init__(self, name: str, style_id: str, system_prompt: str):
        """
        初始化 Agent
        
        Args:
            name: 大师名称（展示用）
            style_id: 风格唯一标识
            system_prompt: 系统提示词模板
        """
        self.name = name
        self.style_id = style_id
        self.system_prompt = system_prompt
    
    @abstractmethod
    def build_prompt(self, evidence_pack: Dict[str, Any]) -> str:
        """
        构建分析提示词
        
        Args:
            evidence_pack: 证据包（包含股票信息、信号、指标）
        
        Returns:
            完整的 prompt 字符串
        """
        pass
    
    @abstractmethod
    def analyze(self, evidence_pack: Dict[str, Any], llm_client: Any = None) -> Dict[str, Any]:
        """
        分析股票并输出决策
        
        Args:
            evidence_pack: 证据包
            llm_client: LLM 客户端（可选，用于真实调用）
        
        Returns:
            {
                "agent": style_id,
                "decision": "BUY/HOLD/REJECT",
                "confidence": 0-1,
                "thesis": "投资逻辑",
                "evidence_cited": ["关键指标"],
                "trap_diagnosis": {...},
                "trade_plan": {...},
                "rank_score": 0-100
            }
        """
        pass
    
    def __repr__(self):
        return f"<{self.__class__.__name__}(name={self.name}, style={self.style_id})>"


class ConcreteInvestorAgent(BaseInvestorAgent):
    """具体的投资大师 Agent 实现"""
    
    def build_prompt(self, evidence_pack: Dict[str, Any]) -> str:
        """构建完整 prompt"""
        stock = evidence_pack.get('code', 'Unknown')
        asof = evidence_pack.get('asof_date', 'Unknown')
        key_metrics = evidence_pack.get('key_metrics', {})
        signals = evidence_pack.get('signals', {})
        risk_score = evidence_pack.get('overall_risk_score', 0.0)
        
        # 格式化指标
        metrics_str = "\n".join([f"  - {k}: {v}" for k, v in key_metrics.items()])
        
        # 格式化信号
        signals_str = ""
        for trap_type, trap_data in signals.items():
            if trap_data.get('triggered', False):
                evidence_list = trap_data.get('evidence', [])
                signals_str += f"\n【{trap_type}】触发:\n"
                for ev in evidence_list:
                    signals_str += f"  - {ev}\n"
        
        if not signals_str:
            signals_str = "未触发明显陷阱信号"
        
        # 获取公司商业信息
        company_info_text = evidence_pack.get('company_info_text', '')
        
        # 获取历史趋势特征（新增）
        trend_features_text = evidence_pack.get('trend_features_text', '')
        
        # 组合 prompt
        prompt = f"""{self.system_prompt}

===== 投研任务 =====
股票代码: {stock}
分析日期: {asof}
综合风险评分: {risk_score:.2f} (0=低风险, 1=高风险)

===== 公司商业信息 =====
{company_info_text}

===== 关键指标（当前时点快照） =====
{metrics_str}

===== 历史趋势分析（3-5年） =====
{trend_features_text if trend_features_text else '暂无历史趋势数据'}

注意：以上提供了多年历史趋势数据，请结合趋势判断股票质量：
- ROE/利润率趋势：判断护城河是否稳定
- 盈利增长趋势：判断增长是加速还是减速
- 估值趋势：判断当前估值在历史中的位置

===== 陷阱信号 =====
{signals_str}

===== 要求 =====
请基于你的投资哲学（{self.name}）对该股票进行全面评审，并严格按照以下 JSON 格式输出：

{{
  "agent": "{self.style_id}",
  "decision": "BUY/HOLD/REJECT",
  "confidence": 0.0-1.0,
  "thesis": "核心投资逻辑（必须引用具体指标）",
  "evidence_cited": ["指标1", "指标2", ...],
  "trap_diagnosis": {{
      "narrative_bubble": true/false,
      "financial_illusion": true/false,
      "valuation_consensus": true/false,
      "cycle_peak": true/false,
      "crowded_trade": true/false
  }},
  "trade_plan": {{
      "entry_conditions": ["条件1", "条件2"],
      "exit_conditions": ["条件1", "条件2"],
      "position_sizing": "轻/中/重",
      "stop_loss_pct": 0.0-1.0 或 null,
      "take_profit_pct": 0.0-1.0 或 null,
      "holding_horizon_days": 整数 或 null
  }},
  "rank_score": 0-100
}}

请确保输出严格符合 JSON 格式，不要包含任何其他文字。
"""
        return prompt
    
    def analyze(self, evidence_pack: Dict[str, Any], llm_client: Any = None) -> Dict[str, Any]:
        """执行分析（支持 LLM 或规则）"""
        prompt = self.build_prompt(evidence_pack)
        
        if llm_client is not None:
            # 检查是否需要切换模型
            recommended_model = evidence_pack.get('recommended_model')
            if recommended_model and hasattr(llm_client, 'model_name'):
                original_model = llm_client.model_name
                if recommended_model != original_model:
                    logger.info(f"Agent {self.style_id}: Switching model from {original_model} to {recommended_model}")
                    llm_client.model_name = recommended_model
                    model_switched = True
                else:
                    model_switched = False
            else:
                model_switched = False
            
            # 调用真实 LLM
            try:
                response = llm_client.call(prompt)
                result = llm_client.parse_json(response)
                logger.info(f"Agent {self.style_id} analyzed via LLM (model={llm_client.model_name})")
                
                # 恢复原始模型
                if model_switched:
                    llm_client.model_name = original_model
                
                return result
            except Exception as e:
                logger.error(f"LLM call failed for {self.style_id}: {e}")
                # 恢复原始模型
                if model_switched:
                    llm_client.model_name = original_model
                # 降级到规则
                return self._rule_based_analyze(evidence_pack)
        else:
            # 规则化分析（demo 模式）
            return self._rule_based_analyze(evidence_pack)
    
    def _rule_based_analyze(self, evidence_pack: Dict[str, Any]) -> Dict[str, Any]:
        """
        规则化分析（fallback）
        根据不同投资风格给出不同的决策倾向
        """
        key_metrics = evidence_pack.get('key_metrics', {})
        signals = evidence_pack.get('signals', {})
        risk_score = evidence_pack.get('overall_risk_score', 0.0)
        
        # 默认输出
        result = {
            "agent": self.style_id,
            "decision": "HOLD",
            "confidence": 0.5,
            "thesis": f"基于{self.name}投资哲学的分析",
            "evidence_cited": [],
            "trap_diagnosis": {
                "narrative_bubble": signals.get('narrative_bubble', {}).get('triggered', False),
                "financial_illusion": signals.get('financial_illusion', {}).get('triggered', False),
                "valuation_consensus": signals.get('valuation_consensus', {}).get('triggered', False),
                "cycle_peak": signals.get('cycle_peak', {}).get('triggered', False),
                "crowded_trade": signals.get('crowded_trade', {}).get('triggered', False),
                "bad_incentives": False,  # 默认添加，避免 Munger 字段缺失
            },
            "trade_plan": {
                "entry_conditions": ["等待确认"],
                "exit_conditions": ["达到目标或止损"],
                "position_sizing": "中",
                "stop_loss_pct": 0.15,
                "take_profit_pct": 0.30,
                "holding_horizon_days": 60,
            },
            "rank_score": 50,
        }
        
        # 根据风格调整决策
        if self.style_id == "buffett":
            # 巴菲特：重视护城河和安全边际
            if risk_score > 0.6:
                result["decision"] = "REJECT"
                result["confidence"] = 0.8
                result["thesis"] = "风险过高，不符合安全边际原则"
            else:
                result["decision"] = "BUY"
                result["confidence"] = 0.7
                result["rank_score"] = 70
        
        elif self.style_id == "munger":
            # 芒格：多学科思考，避免愚蠢
            if signals.get('financial_illusion', {}).get('triggered', False):
                result["decision"] = "REJECT"
                result["confidence"] = 0.85
                result["thesis"] = "财务质量存疑，违背常识"
            else:
                result["decision"] = "HOLD"
                result["confidence"] = 0.6
        
        elif self.style_id == "howard_marks":
            # 霍华德·马克斯：周期和风险意识
            if signals.get('cycle_peak', {}).get('triggered', False):
                result["decision"] = "REJECT"
                result["confidence"] = 0.8
                result["thesis"] = "处于周期顶部，风险溢价不足"
        
        elif self.style_id == "soros":
            # 索罗斯：反身性和拐点
            if signals.get('narrative_bubble', {}).get('triggered', False):
                result["decision"] = "REJECT"
                result["confidence"] = 0.75
                result["thesis"] = "叙事泡沫，反身性即将逆转"
        
        elif self.style_id == "behavior_finance":
            # 行为金融：捕捉错杀和拥挤
            if signals.get('crowded_trade', {}).get('triggered', False):
                result["decision"] = "REJECT"
                result["confidence"] = 0.8
                result["thesis"] = "交易拥挤，羊群效应明显"
        
        return result
