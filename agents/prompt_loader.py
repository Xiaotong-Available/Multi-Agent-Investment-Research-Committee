"""
Prompt 加载器 - 从文件读取所有专家的 prompt
"""
import os
from pathlib import Path

# Prompt 文件映射
PROMPT_FILES = {
    # 投研层
    "buffett": "prompt/buffett_prompt.md",
    "munger": "prompt/munger_prompt.md",
    "howard_marks": "prompt/howard_marks_prompt.md",
    "graham_deep_value": "prompt/Benjamin_prompt.md",
    "lynch": "prompt/Peter_prompt.md",
    # A股特色专家
    "ashare_market_expert": "prompt/ashare_market_expert_prompt.md",
    "industry_mechanism_expert": "prompt/industry_mechanism_expert_prompt.md",
    # 交易层
    "livermore": "prompt/livermore_prompt.md",
    "druckenmiller": "prompt/druckenmiller_prompt.md",
    "soros": "prompt/soros_prompt.md",
    "simons": "prompt/simons_prompt.md",
    "behavior_finance": "prompt/Behavioral_prompt.md",
}


def load_prompt(agent_id: str) -> str:
    """
    从文件加载 agent 的 system prompt
    
    Args:
        agent_id: Agent ID (如 'buffett', 'munger' 等)
    
    Returns:
        System prompt 字符串
    """
    if agent_id not in PROMPT_FILES:
        raise ValueError(f"Unknown agent_id: {agent_id}")
    
    # 获取项目根目录
    current_dir = Path(__file__).parent.parent
    prompt_path = current_dir / PROMPT_FILES[agent_id]
    
    if not prompt_path.exists():
        raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
    
    with open(prompt_path, 'r', encoding='utf-8') as f:
        return f.read().strip()


def load_all_prompts() -> dict:
    """
    加载所有专家的 prompts
    
    Returns:
        {agent_id: prompt_content}
    """
    prompts = {}
    for agent_id in PROMPT_FILES:
        try:
            prompts[agent_id] = load_prompt(agent_id)
        except Exception as e:
            print(f"Warning: Failed to load prompt for {agent_id}: {e}")
    
    return prompts
