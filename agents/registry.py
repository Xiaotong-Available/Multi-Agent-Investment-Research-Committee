"""
Agent 注册器
管理所有投资大师 Agent 的创建和获取
"""
from typing import List, Dict, Optional
import logging
from .base import ConcreteInvestorAgent
from .styles import get_style_prompt, list_available_styles
import config

logger = logging.getLogger(__name__)


class AgentRegistry:
    """Agent 注册和管理器"""
    
    def __init__(self, enabled_styles: Optional[List[str]] = None):
        """
        初始化注册器
        
        Args:
            enabled_styles: 启用的风格列表，None则使用配置文件
        """
        if enabled_styles is None:
            enabled_styles = config.AGENT_CONFIG.get('enabled_styles', [])
        
        self.enabled_styles = enabled_styles
        self.agents: Dict[str, ConcreteInvestorAgent] = {}
        self._build_agents()
    
    def _build_agents(self):
        """构建所有启用的 Agent"""
        available_styles = list_available_styles()
        
        for style_id in self.enabled_styles:
            if style_id not in available_styles:
                logger.warning(f"Style {style_id} not found in available styles")
                continue
            
            style_config = get_style_prompt(style_id)
            agent = ConcreteInvestorAgent(
                name=style_config['name'],
                style_id=style_id,
                system_prompt=style_config['system_prompt']
            )
            self.agents[style_id] = agent
            logger.info(f"Registered agent: {agent.name}")
    
    def get_agent(self, style_id: str) -> Optional[ConcreteInvestorAgent]:
        """
        获取指定风格的 Agent
        
        Args:
            style_id: 风格ID
        
        Returns:
            Agent 实例或 None
        """
        return self.agents.get(style_id)
    
    def list_agents(self) -> List[ConcreteInvestorAgent]:
        """
        列出所有已注册的 Agent
        
        Returns:
            Agent 列表
        """
        return list(self.agents.values())
    
    def get_agent_names(self) -> List[str]:
        """获取所有 Agent 的名称"""
        return [agent.name for agent in self.agents.values()]
    
    def __len__(self):
        return len(self.agents)
    
    def __repr__(self):
        return f"<AgentRegistry: {len(self.agents)} agents>"


if __name__ == "__main__":
    # 测试代码
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    registry = AgentRegistry()
    print(f"\n{registry}")
    print(f"Agents: {registry.get_agent_names()}")
    
    # 测试获取单个 agent
    buffett = registry.get_agent("buffett")
    if buffett:
        print(f"\nBuffett agent: {buffett}")
