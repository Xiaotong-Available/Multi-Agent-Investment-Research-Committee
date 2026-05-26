"""
Multi-Agent 投资大师架构
"""
from .base import BaseInvestorAgent
from .registry import AgentRegistry
from .debate import DebateSession

__all__ = ['BaseInvestorAgent', 'AgentRegistry', 'DebateSession']
