"""
股票分析专家系统后端API服务
解析新格式「投研委员会决策卡」报告
支持实时分析新股票
"""
import os
import sys
import re
import json
import glob
import time
import threading
from datetime import datetime

# 修复Windows控制台中文乱码
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

from flask import Flask, request, jsonify, send_from_directory, Response
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

# 配置
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_DIR = os.path.join(BASE_DIR, 'output')
REPORTS_DIR = os.path.join(OUTPUT_DIR, 'reports')
TRACES_DIR = os.path.join(OUTPUT_DIR, 'traces')

# 专家列表
EXPERTS = [
    {"id": "BUFFETT", "name": "沃伦·巴菲特", "avatar": "👨‍💼", "style": "价值投资"},
    {"id": "MUNGER", "name": "查理·芒格", "avatar": "🧠", "style": "多元思维"},
    {"id": "HOWARD_MARKS", "name": "霍华德·马克斯", "avatar": "📊", "style": "周期投资"},
    {"id": "GRAHAM_DEEP_VALUE", "name": "本杰明·格雷厄姆", "avatar": "📈", "style": "深度价值"},
    {"id": "LYNCH", "name": "彼得·林奇", "avatar": "💡", "style": "成长投资"},
    {"id": "DALIO", "name": "瑞·达利欧", "avatar": "🔄", "style": "桥水对冲"},
    {"id": "SIMON", "name": "威廉·欧奈尔", "avatar": "🎯", "style": "CANSLIM"},
    {"id": "FISCHER", "name": "肯·费雪", "avatar": "💰", "style": "市值策略"},
    {"id": "Klarman", "name": "塞思·卡拉曼", "avatar": "🛡️", "style": "安全边际"},
    {"id": "Greenblatt", "name": "乔尔·格林布拉特", "avatar": "🎲", "style": "神奇公式"},
    {"id": "ashare_market_expert", "name": "A股市场专家", "avatar": "🇨🇳", "style": "A股策略"},
    {"id": "industry_mechanism_expert", "name": "行业机制专家", "avatar": "🏭", "style": "行业分析"},
]

# 过滤规则配置
FILTER_CONFIG = {
    "show_confidence_threshold": 0.3,
    "max_expert_opinions": 10,
    "highlight_conflicting": True
}

# 股票名称映射（仅用于显示友好名称，不限制输入）
STOCK_NAMES = {
    # 已有报告的股票
    "sh.600519": "贵州茅台",
    "sz.300750": "宁德时代",
    "sh.601318": "中国平安",
    "sz.000973": "佛塑科技",
    "sh.600570": "恒生电子",
    "sh.601991": "大唐发电",
    "sz.002230": "科大讯飞",
    
    # A股热门股票（辅助显示）
    "sh.600036": "招商银行", "sh.601398": "工商银行", "sh.601288": "农业银行",
    "sh.600000": "浦发银行", "sh.601166": "兴业银行", "sh.600016": "民生银行",
    "sh.601988": "中国银行", "sh.601328": "交通银行",
    "sh.600031": "三一重工", "sh.600104": "上汽集团", "sh.600276": "恒瑞医药",
    "sh.600309": "万华化学", "sh.600436": "片仔癀", "sh.600585": "海螺水泥",
    "sh.600690": "海尔智家", "sh.600809": "山西汾酒", "sh.600887": "伊利股份",
    "sh.600900": "长江电力", "sh.601012": "隆基绿能", "sh.601088": "中国神华",
    "sh.601111": "北方稀土", "sh.601225": "陕西煤业", "sh.601668": "中国建筑",
    "sh.601888": "中金公司", "sh.601985": "中国核电", "sh.603259": "药明康德",
    "sh.603288": "海天味业", "sh.603501": "韦尔股份", "sh.603986": "兆易创新",
    "sz.000001": "平安银行", "sz.000002": "万科A", "sz.000333": "美的集团",
    "sz.000338": "潍柴动力", "sz.000425": "徐工机械", "sz.000538": "云南白药",
    "sz.000568": "泸州老窖", "sz.000651": "格力电器", "sz.000725": "京东方A",
    "sz.000776": "广发证券", "sz.000858": "五粮液", "sz.000938": "紫光股份",
    "sz.002008": "大族激光", "sz.002049": "紫光国微", "sz.002120": "韵达股份",
    "sz.002142": "宁波银行", "sz.002230": "科大讯飞", "sz.002236": "大华股份",
    "sz.002241": "歌尔股份", "sz.002304": "洋河股份", "sz.002352": "顺丰控股",
    "sz.002371": "北方华创", "sz.002415": "海康威视", "sz.002456": "欧菲光",
    "sz.002493": "荣盛石化", "sz.002594": "比亚迪", "sz.002709": "天赐材料",
    "sz.002714": "牧原股份", "sz.300003": "乐普医疗", "sz.300014": "亿纬锂能",
    "sz.300015": "爱尔眼科", "sz.300059": "东方财富", "sz.300124": "汇川技术",
    "sz.300142": "沃森生物", "sz.300274": "阳光电源", "sz.300347": "泰格医药",
    "sz.300408": "三环集团", "sz.300418": "昆仑万维", "sz.300433": "蓝思科技",
    "sz.300474": "景嘉微", "sz.300496": "中科创达", "sz.300750": "宁德时代",
    "sz.300760": "迈瑞医疗", "sz.300782": "卓胜微", "sz.300832": "新产业",
    "sz.300896": "爱美客", "sz.300999": "金龙鱼", "sz.301269": "华大九天",
}

# 反向映射：名称 -> 代码
NAME_TO_CODE = {v: k for k, v in STOCK_NAMES.items()}


def identify_stock(input_text):
    """
    智能识别股票代码/名称
    
    核心原则：**接受任意有效的A股代码格式**
    
    支持格式:
    - 完整代码: sh.600519, sz.300750 → 直接使用
    - 纯数字代码: 600519, 300750, 002594 → 自动补全市场前缀
    - 中文名称: 贵州茅台, 平安, 比亚迪 → 查找映射表
    - 模糊匹配: 茅台, 宁德, 招行 → 查找映射表
    
    重要：**即使是不在映射表中的全新股票，只要格式正确也会被接受**
    
    返回: (stock_code, display_name, confidence)
           stock_code: 标准化的代码 (如 sh.600519)
           display_name: 用于显示的名称 (已知则显示名称，未知则显示代码)
           confidence: high/medium/low/new(新股票)/invalid
    """
    if not input_text:
        return None, None, 'invalid'
    
    text = input_text.strip()
    
    # ========== 格式1: 完整代码 (sh.600519 或 SZ.300750) ==========
    full_code_match = re.match(r'^([a-zA-Z]{2})\.(\d{6})$', text)
    if full_code_match:
        market = full_code_match.group(1).lower()
        code_num = full_code_match.group(2)
        standard_code = f'{market}.{code_num}'
        
        # 验证市场前缀合法性
        if market in ('sh', 'sz'):
            name = STOCK_NAMES.get(standard_code, f'股票{code_num}')
            return standard_code, name, 'high' if standard_code in STOCK_NAMES else 'new'
        
        return None, None, 'invalid'
    
    # ========== 格式2: 纯数字代码 (6位数字) ==========
    if re.match(r'^\d{6}$', text):
        # A股规则：6开头=上海，其他=深圳
        market = 'sh' if text.startswith('6') else 'sz'
        standard_code = f'{market}.{text}'
        name = STOCK_NAMES.get(standard_code, f'股票{text}')
        return standard_code, name, 'high' if standard_code in STOCK_NAMES else 'new'
    
    # ========== 格式3: 中文名称（查找映射表）==========
    if text in NAME_TO_CODE:
        code = NAME_TO_CODE[text]
        return code, STOCK_NAMES[code], 'high'
    
    # ========== 格式4: 模糊匹配名称 ==========
    matches = []
    for code, name in STOCK_NAMES.items():
        if text in name or name.startswith(text) or name.endswith(text):
            matches.append((code, name))
        # 简称匹配（前2-3字）
        if len(text) >= 2 and len(name) >= 2:
            short_name = name[:min(len(text) + 1, len(name))]
            if text == short_name or text in short_name:
                matches.append((code, name))
    
    # 去重
    seen = set()
    unique_matches = []
    for m in matches:
        if m[0] not in seen:
            seen.add(m[0])
            unique_matches.append(m)
    
    if len(unique_matches) == 1:
        return unique_matches[0][0], unique_matches[0][1], 'medium'
    elif len(unique_matches) > 1:
        # 多个匹配，返回最精确的
        exact = [m for m in unique_matches if text == m[1] or text in m[1]]
        if exact:
            return exact[0][0], exact[0][1], 'medium'
        return unique_matches[0][0], unique_matches[0][1], f'low ({len(unique_matches)}候选)'
    
    # ========== 无法识别 ==========
    return None, None, 'invalid'


@app.route('/api/search/<keyword>', methods=['GET'])
def search_stocks(keyword):
    """
    搜索股票（支持模糊匹配 + 新股票提示）
    GET /api/search/茅台
    GET /api/search/600519
    GET /api/search/601234  ← 新股票也能搜索到！
    """
    if not keyword or len(keyword) < 1:
        return jsonify({"results": []})
    
    results = []
    
    # 1. 先检查是否是有效的股票代码格式
    code_match = re.match(r'^(\d{4,6})$', keyword)
    is_potential_code = bool(code_match)
    
    # 2. 在已知股票中搜索
    for code, name in STOCK_NAMES.items():
        code_num = code.split('.')[1]  # 提取纯数字部分
        
        if (keyword.lower() in code.lower() or 
            keyword in name or 
            keyword.lower() in name.lower() or
            name.startswith(keyword) or
            (is_potential_code and keyword in code_num)):
            
            score = 100
            match_type = 'exact'
            if keyword == name:
                score, match_type = 100, 'name_exact'
            elif keyword in name:
                score, match_type = 90, 'name_partial'
            elif name.startswith(keyword):
                score, match_type = 85, 'name_prefix'
            elif keyword.lower() == code.lower():
                score, match_type = 100, 'code_exact'
            elif keyword in code.lower():
                score, match_type = 80, 'code_partial'
            elif is_potential_code and keyword in code_num:
                score, match_type = 75, 'code_prefix'
            
            results.append({
                "code": code,
                "name": name,
                "score": score,
                "match_type": match_type
            })
    
    # 3. 如果输入的是6位数字且没找到，作为"新股票"返回
    if is_potential_code and len(keyword) == 6 and not any(r['score'] == 100 for r in results):
        market = 'sh' if keyword.startswith('6') else 'sz'
        new_code = f'{market}.{keyword}'
        results.insert(0, {
            "code": new_code,
            "name": f"🆕 新股票 {keyword}",
            "score": 95,
            "match_type": "new_stock"
        })
    
    # 4. 排序并限制数量
    results.sort(key=lambda x: (-x['score'], x['code']))
    
    return jsonify({"results": results[:10]})




def parse_decision_card(filepath):
    """解析新格式「投研委员会决策卡」MD文件"""
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

    report = {
        "stock_code": "",
        "stock_name": "",
        "analysis_date": "",
        "report_time": "",
        "decision": {
            "action": "", "action_label": "",
            "confidence": 0, "score": 0, "votes": {}
        },
        "evidence": [],
        "failure_path": "",
        "watch_conditions": [],
        "rejection_factors": [],
        "evidence_gaps": [],
        "trading": {
            "has_signal": False,
            "entry_price": None, "stop_loss": None,
            "position": None, "reason": ""
        },
        "experts": [],
        "key_agreements": [],
        "key_disagreements": [],
        "dominant_risks": []
    }

    lines = content.split('\n')
    section = None

    for i, line in enumerate(lines):
        # 标题行：# 投研委员会决策卡 — sh.600519
        if line.startswith('# 投研委员会决策卡'):
            code = line.split('—')[-1].strip() if '—' in line else ''
            report["stock_code"] = code
            report["stock_name"] = STOCK_NAMES.get(code, code)

        # 分析日期 / 生成时间
        elif line.startswith('**分析日期**'):
            m = re.search(r'(\d{4}-\d{2}-\d{2})', line)
            if m:
                report["analysis_date"] = m.group(1)
            m2 = re.search(r'生成时间.*?(\d{4}-\d{2}-\d{2}\s*\d{2}:\d{2})', line)
            if m2:
                report["report_time"] = m2.group(1)

        # 委员会决策 section
        elif line.startswith('## 委员会决策'):
            section = 'decision'

        # 三条主证据
        elif line.startswith('## 三条主证据'):
            section = 'evidence'

        # 核心失败路径
        elif line.startswith('## 核心失败路径'):
            section = 'failure'

        # 进阶触发条件
        elif line.startswith('## 进阶触发条件'):
            section = 'watch'

        # 主拒绝因子分析
        elif line.startswith('## 主拒绝因子分析'):
            section = 'rejection'

        # 交易信号
        elif line.startswith('## 交易信号'):
            section = 'trading'
            report["trading"]["has_signal"] = True

        # 交易层（非BUY）
        elif line.startswith('## 交易层'):
            section = 'trading_skip'

        # 专家简报
        elif line.startswith('## 专家简报'):
            section = 'experts'

        # --- 分隔线，重置 section
        elif line.startswith('---'):
            if section == 'experts':
                section = None

        # 解析决策表
        elif section == 'decision':
            if '决策' in line and '|' in line:
                # 提取决策标签，如 "✅ BUY — 全条件满足，路由交易层" 或 "👁 WATCH（兼容）"
                cells = [c.strip() for c in line.split('|')]
                # 找到包含决策值的单元格（通常是倒数第二个）
                value_cell = ''
                for cell in cells:
                    if '**' in cell and '决策' not in cell and '字段' not in cell:
                        value_cell = cell
                        break
                if not value_cell and len(cells) > 2:
                    value_cell = cells[-2] if cells[-1] == '' else cells[-1]

                action_match = re.search(r'\*\*(.+?)\*\*', value_cell)
                if action_match:
                    raw = action_match.group(1).strip()
                    # 提取动作关键词
                    for act in ['BUY', 'SETUP', 'WATCH', 'REJECT', 'HOLD']:
                        if act in raw.upper():
                            report["decision"]["action"] = act
                            break
                    report["decision"]["action_label"] = raw
            elif '置信度' in line and '|' in line:
                cells = [c.strip() for c in line.split('|')]
                val = cells[-2] if cells[-1] == '' else cells[-1]
                val = val.replace('%', '')
                try:
                    report["decision"]["confidence"] = float(val) / 100 if float(val) > 1 else float(val)
                except:
                    pass
            elif '综合评分' in line and '|' in line:
                cells = [c.strip() for c in line.split('|')]
                val = cells[-2] if cells[-1] == '' else cells[-1]
                m = re.search(r'(\d+)', val)
                if m:
                    report["decision"]["score"] = int(m.group(1))
            elif '投票分布' in line and '|' in line:
                cells = [c.strip() for c in line.split('|')]
                val = cells[-2] if cells[-1] == '' else cells[-1]
                votes = {}
                for part in val.split('/'):
                    part = part.strip()
                    m = re.match(r'(\w+)=(\d+)', part)
                    if m:
                        votes[m.group(1)] = int(m.group(2))
                report["decision"]["votes"] = votes

        # 解析证据
        elif section == 'evidence':
            m = re.match(r'^\d+\.\s*(.+)', line.strip())
            if m:
                report["evidence"].append(m.group(1))

        # 解析失败路径
        elif section == 'failure' and line.startswith('>'):
            report["failure_path"] = line[1:].strip()

        # 解析触发条件
        elif section == 'watch' and line.startswith('- '):
            report["watch_conditions"].append(line[2:].strip())

        # 解析拒绝因子
        elif section == 'rejection':
            if line.startswith('- '):
                report["rejection_factors"].append(line[2:].strip())
            elif line.startswith('  * '):
                report["evidence_gaps"].append(line[3:].strip())

        # 解析交易信号表
        elif section == 'trading' and '|' in line:
            cells = [c.strip() for c in line.split('|')]
            val = cells[-2] if cells[-1] == '' else cells[-1]
            if '入场价' in line:
                val = val.replace('元', '').replace(',', '')
                m = re.search(r'[\d.]+', val)
                if m:
                    report["trading"]["entry_price"] = float(m.group())
            elif '止损价' in line:
                val = val.replace('元', '').replace(',', '')
                m = re.search(r'[\d.]+', val)
                if m:
                    report["trading"]["stop_loss"] = float(m.group())
            elif '仓位' in line:
                val = val.replace('%', '')
                m = re.search(r'[\d.]+', val)
                if m:
                    report["trading"]["position"] = float(m.group())

        # 解析交易层跳过
        elif section == 'trading_skip' and '⏸' in line:
            report["trading"]["reason"] = line.replace('⏸', '').strip()

        # 解析专家简报表格
        elif section == 'experts' and '|' in line and not line.startswith('| 专家') and not line.startswith('|---'):
            cells = [c.strip() for c in line.split('|')[1:-1]]
            if len(cells) >= 5:
                expert_id = cells[0]
                decision = cells[1]
                conf_str = cells[2].replace('%', '')
                thesis = cells[3].rstrip('…')
                evidence = cells[4]

                try:
                    confidence = float(conf_str) / 100 if float(conf_str) > 1 else float(conf_str)
                except:
                    confidence = 0

                expert_info = get_expert_info(expert_id)
                report["experts"].append({
                    "id": expert_id,
                    "name": expert_info["name"],
                    "avatar": expert_info["avatar"],
                    "style": expert_info["style"],
                    "decision": decision,
                    "confidence": confidence,
                    "thesis": thesis,
                    "evidence": evidence
                })

    return report


def get_expert_info(expert_id):
    """获取专家信息"""
    # 先精确匹配
    expert = next((e for e in EXPERTS if e["id"].lower() == expert_id.lower()), None)
    if expert:
        return expert
    # 再模糊匹配
    expert = next((e for e in EXPERTS if e["id"].lower() in expert_id.lower() or expert_id.lower() in e["id"].lower()), None)
    if expert:
        return expert
    return {"id": expert_id, "name": expert_id, "avatar": "👤", "style": ""}


def apply_filters(report):
    """应用过滤规则"""
    experts = report["experts"]

    # 过滤低置信度
    experts = [e for e in experts if e["confidence"] >= FILTER_CONFIG["show_confidence_threshold"]]

    # 按置信度排序
    experts = sorted(experts, key=lambda x: x["confidence"], reverse=True)

    # 限制数量
    experts = experts[:FILTER_CONFIG["max_expert_opinions"]]

    # 标记冲突观点
    if FILTER_CONFIG["highlight_conflicting"] and len(experts) >= 2:
        decisions = [e["decision"] for e in experts]
        unique_decisions = set(decisions)
        for e in experts:
            e["is_minority"] = decisions.count(e["decision"]) < len(decisions) / 2

    report["experts"] = experts
    return report


def parse_trace_debate(filepath):
    """从 trace .md 文件解析辩论详情"""
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

    result = {
        "independent_analyses": [],
        "debate_rounds": [],
        "position_changes": [],
        "final_decision": {}
    }

    lines = content.split('\n')
    section = None
    current_expert = None

    for i, line in enumerate(lines):
        # 独立分析阶段
        if line.startswith('## 独立分析阶段'):
            section = 'independent'
        elif line.startswith('## 辩论轨迹'):
            section = 'debate'
        elif line.startswith('## 最终委员会决策'):
            section = 'final'

        # 解析独立分析 - 专家标题行
        elif section == 'independent' and line.startswith('### '):
            expert_id = line[4:].split('（')[0].strip()
            current_expert = {"id": expert_id, "name": "", "decision": "", "confidence": 0, "reasoning": "", "thesis": ""}
            expert_info = get_expert_info(expert_id)
            current_expert["name"] = expert_info["name"]
            current_expert["avatar"] = expert_info["avatar"]
            current_expert["style"] = expert_info["style"]

        # 解析独立分析 - 专家属性和思维链
        elif section == 'independent' and current_expert:
            if '**决策**' in line:
                m = re.search(r'\*\*决策\*\*:\s*(\w+)', line)
                if m:
                    current_expert["decision"] = m.group(1)
                # 置信度可能在同一行
                m2 = re.search(r'\*\*置信度\*\*:\s*(\d+)%', line)
                if m2:
                    current_expert["confidence"] = int(m2.group(1)) / 100
            elif '**置信度**' in line:
                m = re.search(r'(\d+)%', line)
                if m:
                    current_expert["confidence"] = int(m.group(1)) / 100
            elif line.startswith('**核心论点**:') or line.startswith('**核心论点**: '):
                thesis_text = line.split('**核心论点**:', 1)[1].strip() if '**核心论点**:' in line else ''
                # 核心论点可能跨多行，收集到下一个空行或标签
                if thesis_text:
                    current_expert["thesis"] = thesis_text
                else:
                    # 下一行可能是论点内容
                    pass
            elif '思维链' in line and '<summary>' in line:
                # 收集思维链内容直到 </details>
                reasoning_lines = []
                j = i + 1
                while j < len(lines) and '</details>' not in lines[j]:
                    if not lines[j].startswith('```'):
                        reasoning_lines.append(lines[j])
                    j += 1
                current_expert["reasoning"] = '\n'.join(reasoning_lines).strip()
                result["independent_analyses"].append(current_expert)
                current_expert = None

        # 解析辩论轮次
        elif section == 'debate' and line.startswith('### Round '):
            round_num = line.replace('### Round ', '').strip()
            current_round = {"round": round_num, "responses": [], "position_changes": []}
            result["debate_rounds"].append(current_round)
            current_expert = None

        elif section == 'debate' and line.startswith('**⚡ 立场变化**'):
            # 后续行是立场变化
            pass

        elif section == 'debate' and line.startswith('- **') and '→' in line:
            # 立场变化行: - **munger**: HOLD → REJECT  （被说服）
            m = re.match(r'- \*\*(\w+)\*\*:\s*(\w+)\s*→\s*(\w+)', line)
            if m:
                result["position_changes"].append({
                    "expert": m.group(1),
                    "from": m.group(2),
                    "to": m.group(3)
                })

        # 解析辩论中的专家回应
        elif section == 'debate' and line.startswith('#### ') and result["debate_rounds"]:
            expert_id = line[4:].split(':')[0].strip()
            current_expert = {"id": expert_id, "decision": "", "reasoning": ""}
            expert_info = get_expert_info(expert_id)
            current_expert["name"] = expert_info["name"]
            current_expert["avatar"] = expert_info["avatar"]
            # 决策在行中: "#### buffett: HOLD"
            if ':' in line[4:]:
                dec = line[4:].split(':')[1].strip()
                current_expert["decision"] = dec

        elif section == 'debate' and current_expert:
            if '思维链' in line and '<summary>' in line:
                reasoning_lines = []
                j = i + 1
                while j < len(lines) and '</details>' not in lines[j]:
                    if not lines[j].startswith('```'):
                        reasoning_lines.append(lines[j])
                    j += 1
                current_expert["reasoning"] = '\n'.join(reasoning_lines).strip()
                if result["debate_rounds"]:
                    result["debate_rounds"][-1]["responses"].append(current_expert)
                current_expert = None

        # 解析最终决策
        elif section == 'final' and '|' in line:
            if '最终决策' in line:
                m = re.search(r'\*\*(\w+)\*\*', line.split('|')[-1] if '|' in line else line)
                if m:
                    result["final_decision"]["action"] = m.group(1)
            elif '综合评分' in line:
                cells = [c.strip() for c in line.split('|')]
                val = cells[-2] if cells[-1] == '' else cells[-1]
                m = re.search(r'(\d+)', val)
                if m:
                    result["final_decision"]["score"] = int(m.group(1))

    return result


def find_trace_for_stock(stock_code):
    """查找股票对应的最新 trace 文件"""
    if '.' in stock_code:
        market, code = stock_code.split('.')
    else:
        market, code = 'sh', stock_code

    # trace 文件名格式: sh_601318_2025-12-31_095451.md
    pattern = os.path.join(TRACES_DIR, f'{market}_{code}_*.md')
    traces = glob.glob(pattern)
    if not traces:
        return None
    return max(traces, key=os.path.getmtime)


@app.route('/api/stocks', methods=['GET'])
def get_stocks():
    """获取可用股票列表"""
    reports = glob.glob(os.path.join(REPORTS_DIR, '*.md'))
    stocks = {}

    for rp in reports:
        filename = os.path.basename(rp)
        # 匹配格式: 20240731_sh_600519_HOLD.md
        parts = filename.replace('.md', '').split('_')
        if len(parts) >= 4:
            date_str = parts[0]
            market = parts[1]
            code = parts[2]
            action = parts[3]
            stock_code = f"{market}.{code}"
            if stock_code not in stocks:
                stocks[stock_code] = {
                    "code": stock_code,
                    "name": STOCK_NAMES.get(stock_code, stock_code),
                    "dates": [],
                    "actions": []
                }
            stocks[stock_code]["dates"].append(f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}")
            stocks[stock_code]["actions"].append(action)

    stock_list = sorted(stocks.values(), key=lambda x: x["code"])
    return jsonify({"stocks": stock_list})


@app.route('/api/report/<stock_code>', methods=['GET'])
def get_report(stock_code):
    """获取股票分析报告"""
    if '.' in stock_code:
        market, code = stock_code.split('.')
    else:
        market, code = 'sh', stock_code

    # 查找报告文件
    reports = glob.glob(os.path.join(REPORTS_DIR, f'*_{market}_{code}_*.md'))
    if not reports:
        return jsonify({"error": f"未找到股票 {stock_code} 的分析报告"}), 404

    # 选择最新的报告
    latest_report = max(reports, key=os.path.getmtime)
    report = parse_decision_card(latest_report)
    report = apply_filters(report)

    return jsonify(report)


@app.route('/api/debate/<stock_code>', methods=['GET'])
def get_debate(stock_code):
    """获取股票辩论详情（思维链+辩论过程+立场变化）"""
    trace_file = find_trace_for_stock(stock_code)
    if not trace_file:
        return jsonify({"error": f"未找到股票 {stock_code} 的辩论记录"}), 404

    try:
        debate_data = parse_trace_debate(trace_file)
        debate_data["trace_file"] = os.path.basename(trace_file)
        return jsonify(debate_data)
    except Exception as e:
        return jsonify({"error": f"解析辩论记录失败: {str(e)}"}), 500


@app.route('/api/experts', methods=['GET'])
def get_experts():
    """获取专家列表"""
    return jsonify({"experts": EXPERTS})


@app.route('/api/filter/config', methods=['GET'])
def get_filter_config():
    """获取过滤规则配置"""
    return jsonify(FILTER_CONFIG)


@app.route('/api/filter/config', methods=['POST'])
def update_filter_config():
    """更新过滤规则配置"""
    data = request.get_json()
    global FILTER_CONFIG
    FILTER_CONFIG.update(data)
    return jsonify(FILTER_CONFIG)


# 实时分析状态存储
analysis_tasks = {}

# 添加项目根目录到 Python 路径
import sys
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if project_root not in sys.path:
    sys.path.insert(0, project_root)


@app.route('/api/analyze/<stock_code>', methods=['GET'])
def start_analysis(stock_code):
    """
    开始实时分析股票（支持SSE进度流）
    GET /api/analyze/sh.600519
    GET /api/analyze/茅台
    GET /api/analyze/600519
    
    返回: text/event-stream (SSE格式)
    事件格式: data: {"step": "...", "progress": 50, "message": "..."}
    """
    # 智能识别股票
    identified_code, identified_name, confidence = identify_stock(stock_code)
    
    if not identified_code:
        def generate():
            yield f"data: {json.dumps({'step': '错误', 'progress': -1, 'message': f'无法识别股票: {stock_code}，请输入正确的代码或名称'}, ensure_ascii=False)}\n\n"
        return Response(generate(), mimetype='text/event-stream')
    
    stock_code = identified_code
    stock_name = identified_name or stock_code
    
    task_id = f"{stock_code}_{int(time.time())}"
    
    def generate():
        # 进度回调函数
        progress_data = {
            'step': '',
            'progress': 0,
            'message': '',
            'details': {}
        }
        
        def update_progress(step, progress, message, details=None):
            progress_data['step'] = step
            progress_data['progress'] = progress
            progress_data['message'] = message
            progress_data['details'] = details or {}
            yield f"data: {json.dumps(progress_data, ensure_ascii=False)}\n\n"
        
        try:
            # Step 0: 显示识别结果
            if confidence != 'high':
                yield from update_progress('识别', 5, f'已识别: {stock_name} ({stock_code}) [{confidence}]')
            
            # Step 1: 准备数据
            yield from update_progress('数据准备', 10, f'正在准备 {stock_name} ({stock_code}) 的数据...')
            import pandas as pd
            import baostock as bs
            
            asof_date = datetime.now().strftime('%Y-%m-%d')
            panel_dict = prepare_panel_data(stock_code, asof_date)
            
            if not panel_dict:
                yield from update_progress('错误', -1, f'无法获取 {stock_code} 的数据', {'error': '数据准备失败'})
                return
            
            yield from update_progress('数据准备', 30, '数据准备完成，开始生成证据包...')
            
            # Step 2: 生成证据包
            from trap_signals import generate_evidence_pack
            asof_ts = pd.Timestamp(asof_date)
            evidence_pack = generate_evidence_pack(stock_code, asof_ts, panel_dict[stock_code])
            evidence_pack['_panel_df'] = panel_dict[stock_code]
            
            yield from update_progress('证据包', 40, '证据包生成完成，开始多专家分析...')
            
            # Step 3: 多专家辩论分析
            from llm_agent import MultiAgentRunner, DeepSeekLLMClient
            from agents import AgentRegistry
            from trace_recorder import TraceRecorder
            import config
            
            # 初始化
            registry = AgentRegistry()
            recorder = TraceRecorder(stock=stock_code, asof=asof_date, output_dir=TRACES_DIR)
            api_key = config.LLM_CONFIG.get('api_key')
            llm_client = DeepSeekLLMClient(api_key=api_key) if api_key else None
            runner = MultiAgentRunner(registry=registry, llm_client=llm_client)
            runner.recorder = recorder
            
            yield from update_progress('专家分析', 50, f'开始 {len(registry.list_agents())} 位专家独立分析...')
            
            # 运行辩论委员会
            result = runner.run_committee_with_debate(
                evidence_pack,
                debate_rounds=2,
                enable_devil_advocate=True,
            )
            
            yield from update_progress('辩论完成', 80, '专家辩论完成，正在生成报告...')
            
            # Step 4: 生成报告
            from report import ReportGenerator
            report_gen = ReportGenerator(REPORTS_DIR)
            report_md = report_gen.generate_stock_report(stock_code, result, asof_date)
            
            # 保存报告文件
            date_str = asof_date.replace('-', '')
            code_clean = stock_code.replace('.', '_')
            action = result.get('committee_decision', {}).get('action', 'N/A')
            filename = f"{date_str}_{code_clean}_{action}.md"
            filepath = os.path.join(REPORTS_DIR, filename)
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(report_md)
            
            yield from update_progress('报告生成', 95, f'报告已保存: {filename}', {
                'report_path': filename,
                'decision': action,
                'confidence': result.get('committee_decision', {}).get('confidence', 0)
            })
            
            yield from update_progress('完成', 100, '✅ 分析完成！请点击"查看报告"', {
                'report_path': filename
            })
            
        except GeneratorExit:
            # 客户端断开连接
            print(f"[{stock_code}] 客户端断开连接")
        except Exception as e:
            import traceback
            error_msg = f'分析出错: {str(e)}'
            try:
                yield from update_progress('错误', -1, error_msg, {
                    'error': str(e),
                    'trace': traceback.format_exc()
                })
            except:
                pass
    
    try:
        return Response(generate(), mimetype='text/event-stream')
    except Exception as e:
        print(f"[{stock_code}] SSE响应创建失败: {e}")
        return Response(f"data: {json.dumps({'step': '错误', 'progress': -1, 'message': f'启动分析失败: {str(e)}'}, ensure_ascii=False)}\n\n", 
                       mimetype='text/event-stream')


def prepare_panel_data(stock_code, asof_date):
    """准备面板数据"""
    import pandas as pd
    import baostock as bs
    from data.data_baostock import load_cache, batch_download
    from data.preprocess import merge_price_financial_to_panel, calculate_percentile_features
    from signals.cycle import add_cycle_features
    
    start_date = '2015-01-01'
    asof_ts = pd.Timestamp(asof_date)
    
    bs.login()
    try:
        daily = load_cache(stock_code, 'daily')
        fin = load_cache(stock_code, 'financial')
        
        need_refresh = daily is None or len(daily) < 200
        if not need_refresh and 'date' in daily.columns:
            max_cached_date = pd.to_datetime(daily['date']).max()
            if pd.isna(max_cached_date) or max_cached_date < asof_ts:
                need_refresh = True
        
        if need_refresh:
            d = batch_download([stock_code], start_date, asof_date, data_types=['daily', 'financial'])
            daily = d.get(stock_code, {}).get('daily')
            fin = d.get(stock_code, {}).get('financial')
    finally:
        bs.logout()
    
    if daily is None:
        return None
    
    price_dict = {stock_code: daily}
    financial_dict = {stock_code: fin}
    panel_dict = merge_price_financial_to_panel(price_dict, financial_dict)
    panel_dict = calculate_percentile_features(panel_dict, ['peTTM', 'pbMRQ', 'vol_20'])
    panel_dict = add_cycle_features(panel_dict)
    
    return panel_dict


@app.route('/')
def index():
    """返回前端页面"""
    return send_from_directory('static', 'index.html')


if __name__ == '__main__':
    os.makedirs(os.path.join(os.path.dirname(__file__), 'static'), exist_ok=True)
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
