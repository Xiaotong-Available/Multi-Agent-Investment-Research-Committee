"""
批量更新 agents/styles.py 中的专家 prompt
"""
import re

# 读取 styles.py
with open('agents/styles.py', 'r', encoding='utf-8') as f:
    content = f.read()

# 定义需要更新的专家及其对应的 prompt 文件
prompt_mappings = {
    'howard_marks': 'prompt/howard_marks_prompt.md',
    'soros': 'prompt/soros_prompt.md',
    'graham_deep_value': 'prompt/Benjamin_prompt.md',
    'lynch': 'prompt/Peter_prompt.md',
    'behavior_finance': 'prompt/Behavioral_prompt.md',
}

# 对每个专家，读取新 prompt 并替换
for agent_key, prompt_file in prompt_mappings.items():
    print(f"Updating {agent_key}...")
    
    # 读取新 prompt
    try:
        with open(prompt_file, 'r', encoding='utf-8') as f:
            new_prompt = f.read().strip()
    except FileNotFoundError:
        print(f"  Warning: {prompt_file} not found, skipping")
        continue
    
    # 构建正则表达式来匹配该 agent 的整个定义
    # 模式：匹配从 "agent_key": { 到下一个 }, 或文件末尾
    pattern = rf'("{agent_key}":\s*{{\s*"name":\s*"[^"]+",\s*"system_prompt":\s*""")(.*?)("""\s*}})'
    
    # 替换
    replacement = rf'\1{new_prompt}\3'
    new_content = re.sub(pattern, replacement, content, flags=re.DOTALL)
    
    if new_content != content:
        content = new_content
        print(f"  ✓ Updated {agent_key}")
    else:
        print(f"  × Pattern not found for {agent_key}")

# 写回文件
with open('agents/styles.py', 'w', encoding='utf-8') as f:
    f.write(content)

print("\n✅ All prompts updated!")
