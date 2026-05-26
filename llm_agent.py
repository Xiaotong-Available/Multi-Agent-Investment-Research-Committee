"""
LLM 客户端与多 Agent 委员会决策模块
支持真实 LLM 调用和 Dummy 模式
"""
import json
import logging
import time
import os
from typing import Dict, Any, List, Optional
from datetime import datetime
import numpy as np
import pandas as pd
import requests
import config
from agents import AgentRegistry

logger = logging.getLogger(__name__)


class BaseLLMClient:
    """LLM 客户端基类"""
    
    def call(self, prompt: str) -> str:
        """调用 LLM"""
        raise NotImplementedError
    
    def parse_json(self, response: str) -> Dict[str, Any]:
        """解析 JSON 响应（增强容错性）"""
        # 处理空响应
        if not response or len(response.strip()) == 0:
            logger.error("Empty response from LLM")
            return {}
        
        try:
            # 尝试提取 JSON（可能包含在 markdown 代码块中）
            if "```json" in response:
                start = response.find("```json") + 7
                end = response.find("```", start)
                if end == -1:  # 没有结束标记，可能被截断
                    json_str = response[start:].strip()
                else:
                    json_str = response[start:end].strip()
            elif "```" in response:
                start = response.find("```") + 3
                end = response.find("```", start)
                if end == -1:
                    json_str = response[start:].strip()
                else:
                    json_str = response[start:end].strip()
            else:
                json_str = response.strip()
            
            # 尝试解析
            return json.loads(json_str)
            
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse JSON: {e}")
            logger.error(f"Full response length: {len(response)} chars")
            logger.error(f"Response preview (first 1000 chars): {response[:1000]}")
            if len(response) > 1000:
                logger.error(f"Response preview (last 500 chars): {response[-500:]}")
            
            # 尝试修复常见的截断问题
            try:
                # 如果响应似乎被截断（没有结束}），尝试找到最后一个完整的字段
                if json_str and not json_str.rstrip().endswith('}'):
                    logger.warning("Attempting to fix truncated JSON...")
                    # 找到最后一个完整的字段结束位置
                    last_comma = json_str.rfind(',')
                    last_brace = json_str.rfind('}')
                    last_bracket = json_str.rfind(']')
                    
                    # 取最后一个有效位置
                    cutoff = max(last_comma, last_brace, last_bracket)
                    if cutoff > 0:
                        fixed_json = json_str[:cutoff].rstrip(',') + '\n}'
                        result = json.loads(fixed_json)
                        logger.warning("Successfully recovered from truncated JSON")
                        return result
            except Exception as fix_error:
                logger.error(f"Failed to fix truncated JSON: {fix_error}")
            
            # 返回空字典，触发降级到规则分析
            return {}
        except Exception as e:
            logger.error(f"Unexpected error parsing JSON: {e}")
            return {}


class DeepSeekLLMClient(BaseLLMClient):
    """DeepSeek LLM 客户端"""
    
    def __init__(self, api_key: str = None, model_name: str = None):
        self.api_key = api_key or config.LLM_CONFIG.get('api_key') or os.getenv('DEEPSEEK_API_KEY', '')
        self.model_name = model_name or config.LLM_CONFIG.get('model_name', 'deepseek-chat')
        self.api_base = config.LLM_CONFIG.get('api_base')
        self.max_tokens = config.LLM_CONFIG.get('max_tokens', 2048)
        self.temperature = config.LLM_CONFIG.get('temperature', 0.3)
        self.timeout = config.LLM_CONFIG.get('timeout', 60)
        # TraceRecorder 注入点（可选）
        self.recorder = None
        # 最近一次调用的思维链（供外部读取）
        self.last_reasoning_content: str = ''
        self.last_prompt: str = ''
        self.last_raw_response: str = ''
        self._current_agent_id: str = ''   # 由外部在调用前设置
        self._current_phase: str = ''
        
        if not self.api_key:
            logger.warning("DeepSeek API key not set, will not be able to make real LLM calls")
    
    def call(self, prompt: str) -> str:
        """调用 DeepSeek API，同时捕获 reasoning_content（思维链）"""
        if not self.api_key:
            raise ValueError("DeepSeek API key not set")
        
        self.last_prompt = prompt
        self.last_reasoning_content = ''
        self.last_raw_response = ''
        
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        }
        
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        
        retry_times = config.LLM_CONFIG.get('retry_times', 3)
        retry_delay = config.LLM_CONFIG.get('retry_delay', 2)
        t0 = time.time()
        
        for attempt in range(retry_times):
            try:
                response = requests.post(
                    self.api_base,
                    headers=headers,
                    json=payload,
                    timeout=self.timeout
                )
                
                if response.status_code == 200:
                    result = response.json()
                    msg = result['choices'][0]['message']
                    content = msg.get('content', '')
                    # deepseek-reasoner 返回 reasoning_content（思维链）
                    reasoning = msg.get('reasoning_content', '')
                    self.last_reasoning_content = reasoning or ''
                    self.last_raw_response = content
                    elapsed = time.time() - t0
                    logger.info(f"DeepSeek API call successful (model={self.model_name}, "
                                f"reasoning={len(self.last_reasoning_content)}chars, elapsed={elapsed:.1f}s)")
                    return content
                else:
                    logger.error(f"DeepSeek API error: {response.status_code} - {response.text}")
                    if attempt < retry_times - 1:
                        time.sleep(retry_delay)
                    else:
                        raise Exception(f"DeepSeek API failed after {retry_times} attempts")
            
            except Exception as e:
                logger.error(f"DeepSeek API call exception (attempt {attempt+1}): {e}")
                if attempt < retry_times - 1:
                    time.sleep(retry_delay)
                else:
                    raise
        
        raise Exception("DeepSeek API call failed")


class GLMLLMClient(BaseLLMClient):
    """智谱 GLM LLM 客户端"""
    
    def __init__(self, api_key: str = None, model_name: str = None):
        self.api_key = api_key or config.LLM_CONFIG.get('api_key') or os.getenv('GLM_API_KEY', '')
        self.model_name = model_name or config.LLM_CONFIG.get('model_name', 'glm-4-flash')
        self.api_base = config.LLM_CONFIG.get('api_base')
        self.max_tokens = config.LLM_CONFIG.get('max_tokens', 2048)
        self.temperature = config.LLM_CONFIG.get('temperature', 0.3)
        self.timeout = config.LLM_CONFIG.get('timeout', 60)
        
        if not self.api_key:
            logger.warning("GLM API key not set, will not be able to make real LLM calls")
    
    def call(self, prompt: str) -> str:
        """调用 GLM API"""
        if not self.api_key:
            raise ValueError("GLM API key not set")
        
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        }
        
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "user", "content": prompt}
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        
        retry_times = config.LLM_CONFIG.get('retry_times', 3)
        retry_delay = config.LLM_CONFIG.get('retry_delay', 2)
        
        for attempt in range(retry_times):
            try:
                response = requests.post(
                    self.api_base,
                    headers=headers,
                    json=payload,
                    timeout=self.timeout
                )
                
                if response.status_code == 200:
                    result = response.json()
                    content = result['choices'][0]['message']['content']
                    logger.info(f"GLM API call successful")
                    return content
                else:
                    logger.error(f"GLM API error: {response.status_code} - {response.text}")
                    if attempt < retry_times - 1:
                        time.sleep(retry_delay)
                    else:
                        raise Exception(f"GLM API failed after {retry_times} attempts")
            
            except Exception as e:
                logger.error(f"GLM API call exception (attempt {attempt+1}): {e}")
                if attempt < retry_times - 1:
                    time.sleep(retry_delay)
                else:
                    raise
        
        raise Exception("GLM API call failed")


class DummyLLMClient(BaseLLMClient):
    """Dummy LLM 客户端（用于 demo 模式）"""
    
    def call(self, prompt: str) -> str:
        """返回模拟响应（不调用真实 LLM）"""
        logger.info("Using Dummy LLM client (no real API call)")
        
        # 从 prompt 中提取关键信息
        if "buffett" in prompt.lower():
            return self._buffett_response()
        elif "munger" in prompt.lower():
            return self._munger_response()
        elif "howard_marks" in prompt.lower():
            return self._marks_response()
        else:
            return self._default_response()
    
    def _buffett_response(self) -> str:
        return json.dumps({
            "agent": "buffett",
            "decision": "BUY",
            "confidence": 0.75,
            "thesis": "公司具有持久竞争优势，ROE稳定在15%以上，现金流充沛，当前估值提供安全边际",
            "evidence_cited": ["ROE", "自由现金流", "PE", "护城河"],
            "trap_spec": {
                "primary_failure_path": "买贵导致复利失效",
                "mechanism": "高估值买入→盈利增长不及预期→估值杀跌→永久性资本损失",
                "necessary_conditions": ["估值透支未来增长", "护城河被侵蚀"],
                "early_warning_indicators": ["ROE连续下滑", "自由现金流/净利润持续<0.7"],
                "market_misbelief": "市场相信护城河永续，忽视竞争威胁",
                "damage_type": "permanent_loss",
                "severity": "medium"
            },
            "trade_plan": {
                "entry_conditions": ["PE < 15", "ROE > 15%"],
                "exit_conditions": ["基本面恶化", "估值过高"],
                "position_sizing": "中",
                "stop_loss_pct": 0.20,
                "take_profit_pct": None,
                "holding_horizon_days": 365
            },
            "rank_score": 75
        }, ensure_ascii=False)
    
    def _munger_response(self) -> str:
        return json.dumps({
            "agent": "munger",
            "decision": "HOLD",
            "confidence": 0.65,
            "thesis": "从多学科角度看，公司管理层激励机制合理，但需要观察应收账款质量",
            "evidence_cited": ["管理层激励", "应收账款", "现金流质量"],
            "trap_spec": {
                "primary_failure_path": "激励扭曲导致财务爆雷",
                "mechanism": "管理层激励错位→短期行为→财务操纵→真相暴露→股价崩溃",
                "necessary_conditions": ["管理层股权激励过度依赖短期业绩", "会计政策激进"],
                "early_warning_indicators": ["应收账款/收入比例激增", "CFO/NetProfit连续<0.7"],
                "market_misbelief": "市场只看利润表，忽视现金流质量",
                "damage_type": "permanent_loss",
                "severity": "high"
            },
            "trade_plan": {
                "entry_conditions": ["财务质量改善", "CFO/NP > 0.8"],
                "exit_conditions": ["管理层变更", "财务恶化"],
                "position_sizing": "轻",
                "stop_loss_pct": 0.15,
                "take_profit_pct": 0.30,
                "holding_horizon_days": 90
            },
            "rank_score": 60
        }, ensure_ascii=False)
    
    def _marks_response(self) -> str:
        return json.dumps({
            "agent": "howard_marks",
            "decision": "REJECT",
            "confidence": 0.80,
            "thesis": "当前处于周期顶部，风险溢价不足，不符合逆向投资原则",
            "evidence_cited": ["周期位置", "估值分位", "市场情绪"],
            "trap_spec": {
                "primary_failure_path": "周期顶部买入导致重大回撤",
                "mechanism": "市场情绪亢奋→风险溢价压缩→周期反转→估值回归→踩踏",
                "necessary_conditions": ["估值处于历史高位，风险溢价不足", "市场共识过度乐观"],
                "early_warning_indicators": ["盈利增速见顶回落", "换手率/波动率激增"],
                "market_misbelief": "市场相信周期永续，忽视均值回归",
                "damage_type": "drawdown",
                "severity": "high"
            },
            "trade_plan": {
                "entry_conditions": ["周期下行", "估值回落到历史中位数"],
                "exit_conditions": [],
                "position_sizing": "无",
                "stop_loss_pct": None,
                "take_profit_pct": None,
                "holding_horizon_days": None
            },
            "rank_score": 20
        }, ensure_ascii=False)
    
    def _default_response(self) -> str:
        return json.dumps({
            "agent": "unknown",
            "decision": "HOLD",
            "confidence": 0.50,
            "thesis": "需要更多信息才能做出判断",
            "evidence_cited": [],
            "trap_spec": {
                "primary_failure_path": "信息不足导致判断失误",
                "mechanism": "数据缺失→盲目决策→未知风险暴露",
                "necessary_conditions": ["关键数据缺失"],
                "early_warning_indicators": ["无法验证"],
                "market_misbelief": "未知",
                "damage_type": "drawdown",
                "severity": "medium"
            },
            "trade_plan": {
                "entry_conditions": ["待定"],
                "exit_conditions": ["待定"],
                "position_sizing": "轻",
                "stop_loss_pct": 0.15,
                "take_profit_pct": 0.30,
                "holding_horizon_days": 60
            },
            "rank_score": 50
        }, ensure_ascii=False)


class LLMCache:
    """LLM 响应缓存"""
    
    def __init__(self, cache_file: str = None):
        self.cache_file = cache_file or config.LLM_CONFIG.get('cache_file')
        self.cache: Dict[str, Dict] = {}
        self._load_cache()
    
    def _load_cache(self):
        """加载缓存"""
        if not self.cache_file or not os.path.exists(self.cache_file):
            return
        
        try:
            with open(self.cache_file, 'r', encoding='utf-8') as f:
                for line in f:
                    if line.strip():
                        entry = json.loads(line)
                        key = self._make_key(
                            entry['asof_date'], 
                            entry['code'], 
                            entry['style_id']
                        )
                        self.cache[key] = entry['response']
            logger.info(f"Loaded {len(self.cache)} cached LLM responses")
        except Exception as e:
            logger.error(f"Failed to load LLM cache: {e}")
    
    def _make_key(self, asof: str, code: str, style_id: str) -> str:
        """生成缓存键"""
        return f"{asof}|{code}|{style_id}"
    
    def get(self, asof: str, code: str, style_id: str) -> Optional[Dict]:
        """获取缓存"""
        key = self._make_key(asof, code, style_id)
        return self.cache.get(key)
    
    def set(self, asof: str, code: str, style_id: str, response: Dict):
        """设置缓存"""
        key = self._make_key(asof, code, style_id)
        self.cache[key] = response
        
        # 追加写入文件
        if self.cache_file:
            try:
                os.makedirs(os.path.dirname(self.cache_file), exist_ok=True)
                with open(self.cache_file, 'a', encoding='utf-8') as f:
                    entry = {
                        'asof': asof,
                        'code': code,
                        'style_id': style_id,
                        'response': response,
                        'timestamp': datetime.now().isoformat()
                    }
                    f.write(json.dumps(entry, ensure_ascii=False) + '\n')
            except Exception as e:
                logger.error(f"Failed to write LLM cache: {e}")


class MultiAgentRunner:
    """多 Agent 委员会决策运行器"""
    
    def __init__(self, registry: AgentRegistry = None, llm_client: BaseLLMClient = None):
        self.registry = registry or AgentRegistry()
        self.llm_client = llm_client
        self.cache = LLMCache() if config.LLM_CONFIG.get('cache_enabled', True) else None
    
    def run_committee(self, evidence_pack: Dict[str, Any], 
                     agents: Optional[List] = None) -> Dict[str, Any]:
        """
        运行两层委员会决策
        Layer A (投研层): Buffett/Munger/Marks/Graham/Lynch -> BUY/HOLD/REJECT + 估值区间
        Layer B (交易层): Livermore/Druckenmiller/Soros/Simons/Behavioral -> 仅在投研层通过时给交易建议
        
        Args:
            evidence_pack: 证据包
            agents: Agent 列表（None 则使用全部）
        
        Returns:
            委员会报告（包含两层决策）
        """
        if agents is None:
            agents = self.registry.list_agents()
        
        asof = evidence_pack['asof_date']
        code = evidence_pack['code']
        
        # 根据配置决定使用LLM的agent数量
        use_real_llm = config.AGENT_CONFIG.get('use_real_llm', False)
        llm_agent_count = config.AGENT_CONFIG.get('llm_agent_count', 2)
        
        # === Layer A: 投研层决策 ===
        from agents.styles import AGENT_CONFIG as STYLE_CONFIG
        research_agents = [a for a in agents if STYLE_CONFIG.get(a.style_id, {}).get('layer') == 'research']
        trading_agents = [a for a in agents if STYLE_CONFIG.get(a.style_id, {}).get('layer') == 'trading']
        
        logger.info(f"=== Layer A: 投研层决策 ({len(research_agents)} experts) ===")
        research_opinions = {}
        
        for idx, agent in enumerate(research_agents):
            logger.info(f"Running research agent: {agent.name} for {code}")
            
            # 检查缓存
            cached = None
            if self.cache:
                cached = self.cache.get(asof, code, agent.style_id)
            
            if cached:
                logger.info(f"Using cached response for {agent.style_id}")
                opinion = cached
            else:
                # 为该专家生成个性化证据包
                evidence_pack_personalized = self._create_personalized_evidence_pack(
                    agent.style_id, 
                    evidence_pack, 
                    code
                )
                
                # 决定是否使用真实LLM
                if use_real_llm or (idx < llm_agent_count):
                    logger.info(f"Agent {agent.style_id} using REAL LLM")
                    opinion = agent.analyze(evidence_pack_personalized, self.llm_client)
                else:
                    logger.info(f"Agent {agent.style_id} using RULE-based fallback")
                    opinion = agent.analyze(evidence_pack_personalized, llm_client=None)
                
                # 缓存
                if self.cache:
                    self.cache.set(asof, code, agent.style_id, opinion)
            
            research_opinions[agent.style_id] = opinion
        
        # 投研层决策聚合
        research_decision = self._aggregate_research_layer(research_opinions)
        logger.info(f"Research layer decision: {research_decision['action']} (score={research_decision['rank_score']:.1f})")
        
        # === Layer B: 交易层决策（仅在投研层通过时运行）===
        trading_opinions = {}
        trading_decision = None
        
        if research_decision['action'] in ['BUY', 'HOLD'] and research_decision['rank_score'] >= 50:
            logger.info(f"=== Layer B: 交易层决策 ({len(trading_agents)} experts) ===")
            
            # 给交易层传递投研层的结论
            evidence_with_research = evidence_pack.copy()
            evidence_with_research['research_decision'] = research_decision
            
            for idx, agent in enumerate(trading_agents):
                logger.info(f"Running trading agent: {agent.name} for {code}")
                
                cached = None
                if self.cache:
                    cached = self.cache.get(asof, code, agent.style_id)
                
                if cached:
                    logger.info(f"Using cached response for {agent.style_id}")
                    opinion = cached
                else:
                    if use_real_llm or (idx + len(research_agents) < llm_agent_count):
                        logger.info(f"Agent {agent.style_id} using REAL LLM")
                        opinion = agent.analyze(evidence_with_research, self.llm_client)
                    else:
                        logger.info(f"Agent {agent.style_id} using RULE-based fallback")
                        opinion = agent.analyze(evidence_with_research, llm_client=None)
                    
                    if self.cache:
                        self.cache.set(asof, code, agent.style_id, opinion)
                
                trading_opinions[agent.style_id] = opinion
            
            # 交易层决策聚合（需要传入当前价格用于计算止损止盈）
            current_price = evidence_pack.get('key_metrics', {}).get('close', None)
            trading_decision = self._aggregate_trading_layer(trading_opinions, research_decision, current_price)
        else:
            logger.info(f"=== Layer B: 交易层跳过（投研层未通过或评分过低）===")
            trading_decision = {
                'action': 'SKIP',
                'reason': f"投研层{research_decision['action']}, 评分{research_decision['rank_score']:.1f}",
            }
        
        # 最终委员会决策
        final_action = research_decision['action'] if research_decision['action'] == 'REJECT' else trading_decision.get('action', 'HOLD')
        
        return {
            'stock': code,
            'asof': asof,
            'research_opinions': research_opinions,
            'research_decision': research_decision,
            'trading_opinions': trading_opinions,
            'trading_decision': trading_decision,
            'committee_decision': {
                'action': final_action,
                'confidence': research_decision.get('confidence', 0.5),
                'rank_score': research_decision.get('rank_score', 50),
            },
            # 向后兼容
            'member_opinions': {**research_opinions, **trading_opinions},
        }
    
    def run_committee_with_debate(
        self,
        evidence_pack: Dict[str, Any],
        agents: Optional[List] = None,
        debate_rounds: int = 2,
        enable_devil_advocate: bool = True,
    ) -> Dict[str, Any]:
        """
        运行带辩论机制的委员会决策。

        流程:
          Phase 1 - 独立分析: 每位研究层专家独立给出初始立场
          Phase 2 - 专家辩论: 研究层专家互相质疑、驳斥，立场可能演变
          Phase 3 - 交易层:   基于辩论后的共识，交易层给出执行策略
          Phase 4 - 最终决策: 汇总所有层的结果

        Args:
            evidence_pack: 股票证据包
            agents: Agent列表（None则使用全部）
            debate_rounds: 辩论轮次（默认2轮）
            enable_devil_advocate: 是否启用魔鬼代言人机制

        Returns:
            包含辩论记录和最终决策的完整委员会报告
        """
        from agents.debate import DebateSession
        from agents.styles import AGENT_CONFIG as STYLE_CONFIG

        if agents is None:
            agents = self.registry.list_agents()

        asof = evidence_pack['asof_date']
        code = evidence_pack['code']
        use_real_llm = config.AGENT_CONFIG.get('use_real_llm', False)

        research_agents = [a for a in agents if STYLE_CONFIG.get(a.style_id, {}).get('layer') == 'research']
        trading_agents  = [a for a in agents if STYLE_CONFIG.get(a.style_id, {}).get('layer') == 'trading']

        # ============================================================
        # Phase INIT: 状态机 + 案例标签 + 记忆检索 + 模式路由
        # ============================================================
        _case_ctx = None
        _case_memory = None
        _belief_updater = None
        _case_tags = []
        try:
            from learning.case_state_machine import CaseContext, CaseState
            from learning.case_memory import CaseMemoryManager
            from strategy.policy_router import auto_tag_case

            case_id = f"{code.replace('.', '_')}_{asof}"
            _case_ctx = CaseContext(case_id=case_id, ticker=code, asof_date=str(asof))
            _case_memory = CaseMemoryManager()

            # 自动打标签（此时 evidence_pack 还不完整，后面会补充）
            _case_tags = auto_tag_case(evidence_pack, code)

            # 检索历史记忆
            memory_context = _case_memory.format_memory_context(_case_tags)
            if memory_context:
                evidence_pack['memory_context_text'] = memory_context
                logger.info(f"=== [Self-Evolve] 检索到历史记忆 (tags={_case_tags}) ===")

            # 获取活跃策略
            active_policies = _case_memory.get_active_policies(_case_tags)
            if active_policies:
                logger.info(f"  活跃策略: {[p.get('policy_id','') for p in active_policies]}")

            logger.info(f"=== [Self-Evolve] Case INIT: {case_id}, tags={_case_tags} ===")
        except Exception as e:
            logger.warning(f"Self-evolve init failed (non-fatal): {e}")

        # ============================================================
        # Phase 0.1: 深度结构化数据获取（AKShare + Tushare + CNINFO PDF）
        # ============================================================
        _deep_profile = {}
        _deep_fetcher = None
        try:
            from data_deep_source import DeepDataFetcher
            company_info = evidence_pack.get('company_info', {})
            company_name = company_info.get('company_name', code)
            logger.info(f"=== [Debate Committee] Phase 0.1: 深度数据获取 ({company_name}) ===")
            _deep_fetcher = DeepDataFetcher(code=code, company_name=company_name)
            _deep_profile = _deep_fetcher.fetch_full_profile()
            if _deep_profile.get('data_sources'):
                deep_text = _deep_fetcher.format_deep_profile_text(_deep_profile)
                evidence_pack['deep_profile'] = _deep_profile
                evidence_pack['deep_profile_text'] = deep_text
                logger.info(
                    f"  深度数据: segments={len(_deep_profile.get('revenue_segments', []))}, "
                    f"holders={len(_deep_profile.get('top_shareholders', []))}, "
                    f"mgmt={len(_deep_profile.get('management', []))}, "
                    f"sources={_deep_profile.get('data_sources', [])}"
                )
            else:
                logger.info("  深度数据: 无可用数据源")

            # Phase 0.15: 年报字段级抽取（结构化财务数据）
            try:
                fin_fields = _deep_fetcher.extract_financial_fields()
                if fin_fields and fin_fields.get('_fields_extracted', 0) > 0:
                    evidence_pack['pdf_financial_fields'] = fin_fields
                    # 格式化为文本注入专家prompt
                    ff_lines = ["## 📋 年报结构化财务数据（PDF直接提取）"]
                    notes = fin_fields.get('_extraction_notes', [])
                    for n in notes:
                        ff_lines.append(f"- {n}")
                    key_fields = [
                        ('total_assets', '总资产'),
                        ('total_liabilities', '总负债'),
                        ('asset_liability_ratio', '资产负债率'),
                        ('interest_bearing_debt', '有息负债'),
                        ('net_interest_bearing_debt', '净有息负债'),
                        ('interest_coverage_ratio', '利息保障倍数'),
                        ('ncav', 'NCAV(净流动资产)'),
                        ('current_ratio_pdf', '流动比率(年报)'),
                        ('cash_and_equivalents', '货币资金'),
                        ('dividend_per_share', '每股股利'),
                        ('total_dividend', '现金分红总额'),
                    ]
                    for k, label in key_fields:
                        v = fin_fields.get(k)
                        if v is not None:
                            if abs(v) > 1e6:
                                ff_lines.append(f"- **{label}**: {v/1e8:.2f} 亿元")
                            else:
                                ff_lines.append(f"- **{label}**: {v}")
                    evidence_pack['pdf_financial_text'] = '\n'.join(ff_lines)
                    logger.info(
                        f"  年报字段抽取: {fin_fields['_fields_extracted']} 字段, "
                        f"{len(notes)} 衍生指标"
                    )
            except Exception as e:
                logger.warning(f"Financial field extraction failed (non-fatal): {e}")
        except Exception as e:
            logger.warning(f"Deep data fetch failed (non-fatal): {e}")

        # ============================================================
        # Phase 0: 公司画像合成（共享事实底座）
        # ============================================================
        try:
            from company_profile import build_company_profile, format_company_profile_for_llm
            company_info = evidence_pack.get('company_info', {})
            company_name = company_info.get('company_name', code)
            industry = company_info.get('industry', '未知')
            logger.info(f"=== [Debate Committee] Phase 0: 公司画像合成 ({company_name}) ===")

            # 将深度数据注入 existing_company_info 供画像合成参考
            enriched_info = dict(company_info)
            if _deep_profile.get('revenue_segments'):
                seg_text = '; '.join(
                    f"{s.get('segment','?')}(占比{s.get('revenue_pct','?')}%)"
                    for s in _deep_profile['revenue_segments'] if s.get('segment')
                )
                enriched_info['revenue_structure'] = seg_text
            if _deep_profile.get('top_shareholders'):
                top = _deep_profile['top_shareholders'][0] if _deep_profile['top_shareholders'] else {}
                enriched_info['controlling_shareholder'] = top.get('name', '')

            profile = build_company_profile(
                code, company_name, industry,
                llm_client=self.llm_client if use_real_llm else None,
                existing_company_info=enriched_info,
            )
            evidence_pack['company_profile'] = profile
            evidence_pack['company_profile_text'] = format_company_profile_for_llm(profile, company_name)
            logger.info(f"  公司画像置信度: {profile.get('profile_confidence', '?')}")
        except Exception as e:
            logger.warning(f"Company profile synthesis failed: {e}")
            evidence_pack['company_profile'] = {}
            evidence_pack['company_profile_text'] = ''

        # ============================================================
        # Phase 0.5: 研究员构建共享研究简报
        # ============================================================
        try:
            from research_agent import ResearchAgent
            company_info = evidence_pack.get('company_info', {})
            company_name = company_info.get('company_name', code)
            industry = company_info.get('industry', '未知')
            logger.info(f"=== [Debate Committee] Phase 0.5: 研究员构建研究简报 ({company_name}) ===")

            research_agent = ResearchAgent(
                llm_client=self.llm_client if use_real_llm else None,
                search_api=self._get_search_api_instance(),
            )
            full_brief = research_agent.build_full_research_brief(
                code, company_name, industry,
            )
            evidence_pack['research_brief'] = full_brief
            evidence_pack['research_brief_text'] = research_agent.format_brief_for_experts(full_brief)
            src_dist = full_brief.get('source_distribution', {})
            logger.info(
                f"  研究简报完成: {full_brief.get('total_raw_results', 0)}条原始结果, "
                f"来源分布 L1={src_dist.get('L1',0)} L2={src_dist.get('L2',0)} L3={src_dist.get('L3',0)}"
            )
            # 保存 research_agent 实例供 Phase 1.5 使用
            _research_agent = research_agent
        except Exception as e:
            logger.warning(f"Research brief construction failed: {e}")
            evidence_pack['research_brief'] = {}
            evidence_pack['research_brief_text'] = ''
            _research_agent = None

        # ============================================================
        # Phase 0.6: 研究简报缺口定向追搜
        # ============================================================
        try:
            full_brief = evidence_pack.get('research_brief', {})
            if _research_agent and full_brief and full_brief.get('task_briefs'):
                # 检查是否有缺口
                total_gaps = sum(
                    len(b.get('unknowns', []))
                    for b in full_brief.get('task_briefs', {}).values()
                )
                if total_gaps > 0:
                    company_info = evidence_pack.get('company_info', {})
                    company_name = company_info.get('company_name', code)
                    industry = company_info.get('industry', '未知')
                    logger.info(
                        f"=== [Debate Committee] Phase 0.6: 缺口定向追搜 "
                        f"({total_gaps} 个缺口) ==="
                    )
                    gap_result = _research_agent.fulfill_brief_gaps(
                        full_brief, code, company_name, industry,
                        deep_fetcher=_deep_fetcher,
                    )
                    if gap_result.get('filled_count', 0) > 0:
                        # 更新研究简报文本（brief 已被原地修改）
                        evidence_pack['research_brief_text'] = (
                            _research_agent.format_brief_for_experts(full_brief)
                        )
                        # 注入补充报告
                        supplement_text = gap_result.get('supplement_text', '')
                        if supplement_text:
                            evidence_pack['gap_supplement_text'] = supplement_text
                        logger.info(
                            f"  缺口追搜完成: 填补 {gap_result['filled_count']} 个缺口"
                        )
                    else:
                        logger.info("  缺口追搜: 未找到新信息")
        except Exception as e:
            logger.warning(f"Gap follow-up search failed (non-fatal): {e}")

        # ============================================================
        # Phase 0.8: 秘书团基础数据分析（本地数据，不联网）
        # ============================================================
        _secretary_orch = None
        try:
            from secretary.secretary_orchestrator import SecretaryOrchestrator, _load_benchmark
            company_info = evidence_pack.get('company_info', {})
            logger.info(f"=== [Debate Committee] Phase 0.8: 秘书团基础数据分析 ===")
            _secretary_orch = SecretaryOrchestrator(
                panel_df=self._get_panel_df_for_code(code, evidence_pack),
                asof_date=asof,
                code=code,
                industry_context=evidence_pack.get('industry_context', {}),
                benchmark_df=_load_benchmark(asof),
            )
            # 注入年报PDF结构化字段，供Solver做代理变量/近似求解
            pdf_ff = evidence_pack.get('pdf_financial_fields')
            if pdf_ff:
                _secretary_orch.inject_pdf_financial_fields(pdf_ff)
            _secretary_orch.run_baseline(evidence_pack)
            # 注入秘书团实例供辩论阶段使用（专家主动任务）
            evidence_pack['_secretary_orch'] = _secretary_orch
            logger.info(f"  秘书团基础分析完成")
        except Exception as e:
            logger.warning(f"Secretary orchestrator baseline failed: {e}")
            evidence_pack.setdefault('secretary_brief_text', '')

        # ============================================================
        # Phase 0.85: A股信号层（ashare_market_expert独立证据增量）
        # ============================================================
        try:
            from ashare_signal_layer import AShareSignalLayer
            ashare_layer = AShareSignalLayer(
                panel_df=self._get_panel_df_for_code(code, evidence_pack),
                asof_date=asof,
                code=code,
                pdf_financial_fields=evidence_pack.get('pdf_financial_fields'),
                industry_context=evidence_pack.get('industry_context', {}),
                company_info=evidence_pack.get('company_info', {}),
            )
            ashare_signals = ashare_layer.compute_all()
            evidence_pack['ashare_signals'] = ashare_signals
            ashare_text = ashare_layer.format_as_text(ashare_signals)
            if ashare_text:
                evidence_pack['ashare_signal_text'] = ashare_text
            tags = [t.get('label', '?') for t in ashare_signals.get('style_tags', [])]
            logger.info(f"  A股信号层: 风格标签={tags}, 催化剂={len(ashare_signals.get('event_catalysts', []))}个")
        except Exception as e:
            logger.warning(f"AShare signal layer failed (non-fatal): {e}")

        # ============================================================
        # Phase 0.9: 推演层（Inference / Simulation Layer）
        # ============================================================
        _inference_orch = None
        try:
            from inference.inference_orchestrator import InferenceOrchestrator
            from memory.mechanism_library import MechanismLibrary
            from memory.pattern_memory_manager import PatternMemoryManager

            _mech_lib = MechanismLibrary()
            _pattern_mem = PatternMemoryManager()
            _inference_orch = InferenceOrchestrator(
                case_memory=_case_memory,
                pattern_memory=_pattern_mem,
                mechanism_library=_mech_lib,
            )
            logger.info("=== [Debate Committee] Phase 0.9: 推演层 ===")
            inference_pack = _inference_orch.run(evidence_pack)
            evidence_pack['inference_pack'] = inference_pack
            inference_text = _inference_orch.format_for_experts(inference_pack)
            if inference_text:
                evidence_pack['inference_text'] = inference_text
            logger.info(
                f"  推演层: {len(inference_pack.get('dominant_variables',[]))} 主导变量, "
                f"{len(inference_pack.get('similar_cases',[]))} 历史类比, "
                f"{len(inference_pack.get('mechanisms',[]))} 机制链, "
                f"{len(inference_pack.get('scenarios',[]))} 情景路径"
            )
        except Exception as e:
            logger.warning(f"Inference layer failed (non-fatal): {e}")
            evidence_pack.setdefault('inference_pack', {})
            evidence_pack.setdefault('inference_text', '')

        # ============================================================
        # Phase 0.95: 数据来源等级标注（Source Level Tags）
        # ============================================================
        try:
            from source_tag import tag_evidence_pack
            tag_evidence_pack(evidence_pack)
            logger.info("=== [SourceTag] Phase 0.95: 数据来源标注完成 ===")
        except Exception as e:
            logger.warning(f"Source tagging failed (non-fatal): {e}")

        # ============================================================
        # Phase 1: 独立分析 → 获取初始立场
        # ============================================================
        logger.info(f"=== [Debate Committee] Phase 1: 独立分析 ({len(research_agents)} 位研究专家) ===")
        initial_opinions: Dict[str, Dict] = {}

        recorder = getattr(self, 'recorder', None)

        for idx, agent in enumerate(research_agents):
            logger.info(f"  独立分析: {agent.name}")
            cached = self.cache.get(asof, code, agent.style_id) if self.cache else None

            if cached:
                logger.info(f"  使用缓存: {agent.style_id}")
                opinion = cached
                # 缓存命中时无法重新获取 reasoning，记录为空
                if recorder:
                    recorder.record_expert_analysis(
                        agent_id=agent.style_id, phase='independent(cached)',
                        prompt='(from cache)', raw_response='', reasoning_content='',
                        parsed=opinion, model='cached',
                    )
            else:
                ep = self._create_personalized_evidence_pack(agent.style_id, evidence_pack, code)
                t0 = time.time()
                llm = self.llm_client if use_real_llm else None
                opinion = agent.analyze(ep, llm)
                elapsed = time.time() - t0
                if self.cache:
                    self.cache.set(asof, code, agent.style_id, opinion)
                # 记录专家分析轨迹
                if recorder and use_real_llm and llm:
                    recorder.record_expert_analysis(
                        agent_id=agent.style_id, phase='independent',
                        prompt=getattr(llm, 'last_prompt', ''),
                        raw_response=getattr(llm, 'last_raw_response', ''),
                        reasoning_content=getattr(llm, 'last_reasoning_content', ''),
                        parsed=opinion,
                        model=getattr(llm, 'model_name', ''),
                        elapsed_s=elapsed,
                    )

            initial_opinions[agent.style_id] = opinion

        logger.info("  初始立场: " + ", ".join(
            f"{k}={v.get('decision','?')}" for k, v in initial_opinions.items()
        ))

        # ============================================================
        # Phase 1.1: 专家输出完整性校验（Integrity Gate）
        # ============================================================
        _integrity_flags = {}
        try:
            from eval.integrity_gate import IntegrityGate
            has_inference = bool(evidence_pack.get('inference_text', '').strip())
            gate = IntegrityGate(has_inference=has_inference)
            initial_opinions, _integrity_flags = gate.check_all(
                initial_opinions,
                llm_client=self.llm_client if use_real_llm else None,
                agents_map={a.style_id: a for a in research_agents},
                evidence_pack=evidence_pack,
                max_retries=1,
            )
            evidence_pack['integrity_flags'] = _integrity_flags
            evidence_pack['integrity_report_text'] = gate.format_report(_integrity_flags)
            logger.info(f"=== [Integrity Gate] Phase 1.1: 完整性校验完成 ===")
        except Exception as e:
            logger.warning(f"IntegrityGate failed (non-fatal): {e}")

        # ============================================================
        # Phase 1.5: 收集证据缺口 → 研究员补充
        # ============================================================
        if _research_agent and use_real_llm:
            evidence_requests = self._collect_evidence_requests(initial_opinions)
            if evidence_requests:
                logger.info(f"=== [Debate Committee] Phase 1.5: 研究员补充调研 ({len(evidence_requests)}个请求) ===")
                fulfilled = _research_agent.fulfill_evidence_requests(
                    evidence_requests, code, company_name, industry,
                )
                if fulfilled:
                    supplemental_text = _research_agent.format_fulfilled_requests(fulfilled)
                    evidence_pack['research_supplement'] = fulfilled
                    evidence_pack['research_supplement_text'] = supplemental_text
                    logger.info(f"  研究员补充了 {len(fulfilled)} 条回复")
            else:
                logger.info("  Phase 1.5: 无额外证据请求")

        # ============================================================
        # Phase 1.6: 执行专家初始分析中的数据请求
        # ============================================================
        if _secretary_orch:
            try:
                expert_data_reqs = self._collect_data_requests(initial_opinions)
                if expert_data_reqs:
                    logger.info(f"=== [Debate Committee] Phase 1.6: 执行专家数据请求 ({len(expert_data_reqs)}个) ===")
                    _secretary_orch.execute_expert_tasks(expert_data_reqs, evidence_pack)
                    logger.info(f"  专家数据请求已执行并回注")
            except Exception as e:
                logger.warning(f"Expert data request execution failed: {e}")

        # ============================================================
        # Phase 1.8: Gap Hunter → 秘书团缺口驱动补充
        # ============================================================
        if _secretary_orch:
            try:
                logger.info("=== [Debate Committee] Phase 1.8: Gap Hunter 缺口驱动分析 ===")
                _secretary_orch.run_gap_driven(initial_opinions, evidence_pack)
                gap_count = len(evidence_pack.get('gap_report', []))
                logger.info(f"  Gap Hunter: {gap_count} 个证据缺口识别并补充")
            except Exception as e:
                logger.warning(f"Gap Hunter failed: {e}")

        # ============================================================
        # Phase 2: 专家辩论
        # ============================================================
        logger.info(f"=== [Debate Committee] Phase 2: 专家辩论 (最多{debate_rounds}轮) ===")

        session = DebateSession(
            evidence_pack=evidence_pack,
            llm_client=self.llm_client if use_real_llm else None,
            max_rounds=debate_rounds,
            enable_devil_advocate=enable_devil_advocate,
            recorder=recorder,
        )
        session.load_initial_opinions(initial_opinions)

        # 构建 agents_map 供辩论使用
        agents_map = {a.style_id: a for a in research_agents}
        final_research_opinions = session.run(agents_map)

        debate_summary = session.to_summary_dict()
        debate_transcript = session.get_transcript()
        position_changes = session.get_position_changes()

        logger.info(
            f"  辩论完成: {len(position_changes)} 位专家改变立场, "
            f"最终投票 {session.get_final_vote_distribution()}"
        )

        # ============================================================
        # Phase 2.5: 信念更新（BeliefUpdater 规则化约束）
        # ============================================================
        _belief_update_report = []
        try:
            from learning.belief_system import BeliefUpdater
            logger.info("=== [Self-Evolve] Phase 2.5: 规则化信念更新 ===")
            _belief_updater = BeliefUpdater(evidence_pack)
            belief_states = _belief_updater.convert_opinions(final_research_opinions)
            belief_states, _belief_update_report = _belief_updater.apply_all_rules(belief_states)
            final_research_opinions = _belief_updater.merge_back_to_opinions(
                belief_states, final_research_opinions,
            )
            # 将信念更新报告注入 evidence_pack
            belief_update_text = _belief_updater.format_update_report(_belief_update_report)
            evidence_pack['belief_update_text'] = belief_update_text
            evidence_pack['belief_update_report'] = _belief_update_report
            evidence_pack['belief_states'] = {
                eid: bs.to_dict() for eid, bs in belief_states.items()
            }
            if _belief_update_report:
                logger.info(
                    f"  信念更新: {len(_belief_update_report)} 条规则触发, "
                    f"涉及规则: {set(t.get('rule','') for t in _belief_update_report)}"
                )
            else:
                logger.info("  信念更新: 无规则触发")
        except Exception as e:
            logger.warning(f"BeliefUpdater failed (non-fatal): {e}")

        # ============================================================
        # Phase 3: 基于辩论后立场聚合研究层决策
        # ============================================================
        research_decision = self._aggregate_research_layer(final_research_opinions, evidence_pack=evidence_pack)
        research_decision['debate_summary'] = debate_summary
        research_decision['position_changes'] = position_changes

        logger.info(
            f"=== [Debate Committee] 研究层决策: {research_decision['action']} "
            f"(score={research_decision['rank_score']:.1f}) ==="
        )

        # ============================================================
        # Phase 4: 交易层决策
        # ============================================================
        trading_opinions: Dict[str, Dict] = {}
        trading_decision: Dict[str, Any] = {}

        # 交易层入口由positioning_verdict决定（而非仅由fundamental决定）
        pos_v = research_decision.get('positioning_verdict', research_decision.get('action', 'WATCH'))
        if pos_v == 'BUY' or research_decision.get('action') == 'BUY':
            logger.info(f"=== [Debate Committee] Phase 4: 交易层决策-BUY ({len(trading_agents)} 位交易专家) ===")
            ep_with_research = evidence_pack.copy()
            ep_with_research['research_decision'] = research_decision
            ep_with_research['debate_transcript'] = debate_transcript

            for idx, agent in enumerate(trading_agents):
                cached = self.cache.get(asof, code, agent.style_id) if self.cache else None
                if cached:
                    opinion = cached
                else:
                    opinion = agent.analyze(ep_with_research, self.llm_client if use_real_llm else None)
                    if self.cache:
                        self.cache.set(asof, code, agent.style_id, opinion)
                trading_opinions[agent.style_id] = opinion

            current_price = evidence_pack.get('key_metrics', {}).get('close', None)
            trading_decision = self._aggregate_trading_layer(trading_opinions, research_decision, current_price)
        elif pos_v in ('SETUP', 'WATCH'):
            wc = research_decision.get('watch_conditions', [])
            wc_str = '; '.join(wc[:3]) if wc else '待补证据'
            fund_v = research_decision.get('fundamental_verdict', '?')
            logger.info(f"=== [Debate Committee] Phase 4: 交易层跳过（positioning={pos_v}, fundamental={fund_v}）===")
            trading_decision = {
                'action': 'SKIP',
                'reason': f"中期配置{pos_v}，长期{fund_v}，等待触发条件: {wc_str}",
                'watch_conditions': wc,
            }
        else:
            fund_v = research_decision.get('fundamental_verdict', '?')
            logger.info(f"=== [Debate Committee] Phase 4: 交易层跳过（positioning={pos_v}, fundamental={fund_v}）===")
            trading_decision = {
                'action': 'SKIP',
                'reason': f"中期配置{pos_v}，长期{fund_v}，评分{research_decision['rank_score']:.1f}",
            }

        # ── 三层verdict状态机 ──────────────────────────────────
        fundamental_v = research_decision.get('fundamental_verdict', research_decision.get('action', 'WATCH'))
        positioning_v = research_decision.get('positioning_verdict', 'WATCH')
        trading_v     = research_decision.get('trading_verdict', 'WATCH')
        # legacy action = 取三层中最积极的verdict
        research_action = research_decision.get('action', 'WATCH')
        final_action = research_action

        # ── TraceRecorder：记录最终决策 ──────────────────────────
        if recorder:
            recorder.record_committee_final(
                research_action=fundamental_v,
                hold_sub=research_decision.get('hold_sub_state') or '',
                final_action=final_action,
                votes=research_decision.get('votes', {}),
                rank_score=research_decision.get('rank_score', 0),
                confidence=research_decision.get('confidence', 0),
                debate_influenced=len(position_changes) > 0,
            )

        # ============================================================
        # Phase 5: 元评价（MetaEvaluator）
        # ============================================================
        _meta_eval_result = {}
        try:
            from eval.meta_evaluator import MetaEvaluator
            _case_id = f"{code.replace('.', '_')}_{asof}"
            logger.info(f"=== [Self-Evolve] Phase 5: 元评价 ===")
            evaluator = MetaEvaluator(_case_id, evidence_pack)
            _meta_eval_result = evaluator.evaluate(
                initial_opinions=initial_opinions,
                final_opinions=final_research_opinions,
                belief_update_report=_belief_update_report,
                debate_summary=debate_summary,
                position_changes=position_changes,
            )
            evidence_pack['meta_eval_result'] = _meta_eval_result
            evidence_pack['meta_eval_text'] = evaluator.format_report(_meta_eval_result)
            logger.info(
                f"  元评价: process_score={_meta_eval_result.get('process_score', 0):.0%}, "
                f"{len(_meta_eval_result.get('major_failures', []))} failures, "
                f"{len(_meta_eval_result.get('lessons', []))} lessons"
            )
        except Exception as e:
            logger.warning(f"MetaEvaluator failed (non-fatal): {e}")

        # ============================================================
        # Phase 6: 案例记忆写入（CaseMemoryManager）
        # ============================================================
        try:
            if _case_memory and _meta_eval_result:
                from strategy.policy_router import auto_tag_case
                # 此时 evidence_pack 已完整，重新打标签
                _case_tags = auto_tag_case(evidence_pack, code)
                _case_id = f"{code.replace('.', '_')}_{asof}"
                logger.info(f"=== [Self-Evolve] Phase 6: 案例记忆写入 (tags={_case_tags}) ===")
                _case_memory.write_case(
                    case_id=_case_id,
                    meta_eval_result=_meta_eval_result,
                    case_tags=_case_tags,
                    belief_states=evidence_pack.get('belief_states', {}),
                    core_disputes=getattr(session, 'core_disputes', []),
                    final_action=final_action,
                )
                logger.info(f"  记忆写入完成")
        except Exception as e:
            logger.warning(f"CaseMemory writeback failed (non-fatal): {e}")

        # ============================================================
        # Phase 6.5: 推演层记忆写回（pattern_memory + mechanism_library）
        # ============================================================
        try:
            if _inference_orch and evidence_pack.get('inference_pack'):
                _case_id = f"{code.replace('.', '_')}_{asof}"
                logger.info(f"=== [Self-Evolve] Phase 6.5: 推演层记忆写回 ===")
                _inference_orch.writeback(
                    case_id=_case_id,
                    inference_pack=evidence_pack['inference_pack'],
                    final_opinions=final_research_opinions,
                    meta_eval_result=_meta_eval_result,
                )
                logger.info(f"  推演层记忆写回完成")
        except Exception as e:
            logger.warning(f"Inference writeback failed (non-fatal): {e}")

        return {
            'stock': code,
            'asof': asof,
            'mode': 'debate',
            # 辩论相关
            'initial_opinions': initial_opinions,
            'debate_summary': debate_summary,
            'debate_transcript': debate_transcript,
            'position_changes': position_changes,
            # 分层结果
            'research_opinions': final_research_opinions,
            'research_decision': research_decision,
            'trading_opinions': trading_opinions,
            'trading_decision': trading_decision,
            # 最终决策（三层verdict为主输出）
            'committee_decision': {
                # 三层独立verdict（主输出）
                'fundamental_verdict': fundamental_v,
                'positioning_verdict': positioning_v,
                'trading_verdict': trading_v,
                # legacy字段（向后兼容）
                'action': final_action,
                'hold_sub_state': research_decision.get('hold_sub_state'),
                'confidence': research_decision.get('confidence', 0.5),
                'rank_score': research_decision.get('rank_score', 50),
                'research_votes': research_decision.get('votes', {}),
                'debate_influenced': len(position_changes) > 0,
                'debate_rounds': len(session.debate_rounds),
            },
            # 自进化层
            'belief_update_report': _belief_update_report,
            'meta_eval': _meta_eval_result,
            'case_tags': _case_tags,
            # 向后兼容
            'member_opinions': {**final_research_opinions, **trading_opinions},
        }

    def _get_panel_df_for_code(self, code: str, evidence_pack: Dict[str, Any]) -> pd.DataFrame:
        """
        获取股票的 panel DataFrame（供秘书团使用）。

        优先从 evidence_pack 中获取（如果调用方已注入），
        否则从本地缓存重建。
        """
        # 1. 检查 evidence_pack 中是否已注入
        panel_df = evidence_pack.get('_panel_df')
        if panel_df is not None and not panel_df.empty:
            return panel_df

        # 2. 从缓存重建
        try:
            import os
            daily_path = os.path.join(config.DATA_CACHE_DIR, 'daily', f"{code.replace('.', '_')}.csv")
            fin_path = os.path.join(config.DATA_CACHE_DIR, 'financial', f"{code.replace('.', '_')}.csv")
            if os.path.exists(daily_path):
                daily_df = pd.read_csv(daily_path)
                fin_df = pd.read_csv(fin_path) if os.path.exists(fin_path) else None
                from preprocess import merge_price_financial_to_panel, calculate_percentile_features
                panel_dict = merge_price_financial_to_panel({code: daily_df}, {code: fin_df})
                panel_dict = calculate_percentile_features(panel_dict, ['peTTM', 'pbMRQ', 'vol_20'])
                if code in panel_dict:
                    return panel_dict[code]
        except Exception as e:
            logger.warning(f"Failed to reconstruct panel for {code}: {e}")

        # 3. 返回空 DataFrame
        return pd.DataFrame()

    def _get_search_api_instance(self):
        """获取或创建 UnifiedSearchAPI 实例（供 ResearchAgent 使用）"""
        try:
            from search_tool import get_search_api
            api = get_search_api()
            if api is not None:
                return api
        except Exception:
            pass
        # 回退：尝试直接创建
        try:
            from web_search import UnifiedSearchAPI
            search_config = config.LLM_CONFIG.get('search_config', {})
            return UnifiedSearchAPI(
                primary_api=search_config.get('primary_engine', 'duckduckgo'),
                serper_api_key=search_config.get('serper_api_key', ''),
                enable_cache=search_config.get('enable_cache', True),
            )
        except Exception:
            return None

    def _collect_evidence_requests(self, opinions: Dict[str, Dict]) -> List[Dict[str, str]]:
        """
        从专家初始意见中收集证据缺口，转化为研究员可执行的信息请求。

        提取来源：
          - evidence_gaps（辩论中的证据缺口）
          - unknowns（专家标注的未知项）
          - debate_response.evidence_gaps
        """
        requests_list: List[Dict[str, str]] = []
        seen_questions = set()

        for eid, op in opinions.items():
            # 从 unknowns 提取
            unknowns = op.get('unknowns', [])
            if isinstance(unknowns, list):
                for u in unknowns[:2]:
                    q = str(u).strip()
                    if q and len(q) > 5 and q not in seen_questions:
                        requests_list.append({'expert_id': eid, 'question': q})
                        seen_questions.add(q)

            # 从 debate_response.evidence_gaps 提取
            dr = op.get('debate_response', {})
            if isinstance(dr, dict):
                gaps = dr.get('evidence_gaps', [])
                if isinstance(gaps, list):
                    for g in gaps[:2]:
                        q = str(g).strip()
                        if q and len(q) > 5 and q not in seen_questions:
                            requests_list.append({'expert_id': eid, 'question': q})
                            seen_questions.add(q)

        # 限制总请求数（避免过多 API 调用）
        return requests_list[:6]

    def _collect_data_requests(self, opinions: Dict[str, Dict]) -> List[Dict[str, Any]]:
        """
        从专家意见中收集 data_requests（秘书团可执行的数据任务）。

        专家在输出 JSON 中包含：
          "data_requests": [{"task_type": "leverage", "question": "...", "params": {}}]
        """
        all_requests = []
        for eid, op in opinions.items():
            reqs = op.get('data_requests', [])
            if not isinstance(reqs, list):
                continue
            for req in reqs:
                if not isinstance(req, dict) or 'task_type' not in req:
                    continue
                all_requests.append({
                    'expert_id': eid,
                    'task_type': req.get('task_type', 'custom'),
                    'params': req.get('params', {}),
                    'question': req.get('question', ''),
                })
        return all_requests[:12]  # 限制总数

    def _create_personalized_evidence_pack(
        self, 
        expert_id: str, 
        base_evidence: Dict[str, Any], 
        code: str
    ) -> Dict[str, Any]:
        """
        为特定专家创建个性化证据包
        
        Args:
            expert_id: 专家ID
            base_evidence: 基础证据包
            code: 股票代码
        
        Returns:
            个性化证据包
        """
        try:
            from search_strategy import (
                get_personalized_search_queries,
                format_personalized_context,
                EXPERT_SEARCH_STRATEGIES
            )
            
            # 获取公司信息
            company_info = base_evidence.get('company_info', {})
            company_name = company_info.get('company_name', code)
            industry = company_info.get('industry', '未知')
            
            # 生成专家个性化搜索查询
            queries = get_personalized_search_queries(
                expert_id, 
                code, 
                company_name, 
                industry
            )
            
            # 执行真实搜索或使用模拟数据
            search_config = config.LLM_CONFIG.get('search_config', {})
            enable_real_search = search_config.get('enable_real_search', False)
            
            if enable_real_search:
                search_results = self._execute_real_search(expert_id, queries, company_info)
            else:
                logger.info(f"Real search disabled, using mock data for {expert_id}")
                search_results = self._mock_search_results(expert_id, queries, company_info)
            
            # 格式化为专家上下文
            personalized_context = format_personalized_context(expert_id, search_results)
            
            # 复制基础证据包并注入个性化信息
            personalized_evidence = base_evidence.copy()
            personalized_evidence['personalized_context'] = personalized_context
            personalized_evidence['expert_search_results'] = search_results
            personalized_evidence['expert_focus'] = EXPERT_SEARCH_STRATEGIES.get(expert_id, {}).get('search_focus', [])
            
            # 推荐模型（基于专家特点）
            personalized_evidence['recommended_model'] = self._get_recommended_model(expert_id)
            
            logger.info(f"Created personalized evidence pack for {expert_id} with {len(queries)} queries")
            
            return personalized_evidence
            
        except ImportError:
            logger.warning("search_strategy module not found, using base evidence")
            return base_evidence
        except Exception as e:
            logger.error(f"Error creating personalized evidence for {expert_id}: {e}")
            return base_evidence
    
    def _get_recommended_model(self, expert_id: str) -> str:
        """
        根据专家特点推荐使用的模型
        
        所有专家都使用reasoner（用户要求深度分析）
        """
        # 所有专家都使用reasoner模型，确保分析深度
        return 'deepseek-reasoner'
    
    def _execute_real_search(
        self, 
        expert_id: str, 
        queries: List[str], 
        company_info: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        执行真实联网搜索
        
        Args:
            expert_id: 专家ID
            queries: 搜索查询列表
            company_info: 公司基础信息
        
        Returns:
            结构化的搜索结果
        """
        try:
            from search_tool import web_search
            from search_strategy import EXPERT_SEARCH_STRATEGIES
            
            # 获取搜索配置
            search_config = config.LLM_CONFIG.get('search_config', {})
            max_results = search_config.get('max_results_per_query', 3)
            
            # 限制查询数量（避免过多请求）
            max_queries = 5  # 每个专家最多5个查询
            selected_queries = queries[:max_queries]
            
            logger.info(f"Executing {len(selected_queries)} real searches for {expert_id}")
            
            # 执行搜索并聚合结果
            all_results = []
            for query in selected_queries:
                try:
                    results = web_search(query, max_results)
                    if results:
                        all_results.extend(results)
                        logger.info(f"  '{query}': {len(results)} results")
                except Exception as e:
                    logger.error(f"  Search failed for '{query}': {e}")
            
            # 提取关键信息并结构化
            strategy = EXPERT_SEARCH_STRATEGIES.get(expert_id, {})
            priority_fields = strategy.get('information_priority', [])
            
            # 构建结构化结果
            structured_results = {}
            
            # 根据专家关注点组织结果
            for field in priority_fields:
                # 简单的关键词匹配（实际可以用更复杂的NLP）
                relevant_results = []
                for result in all_results:
                    snippet = result.get('snippet', '').lower()
                    title = result.get('title', '').lower()
                    
                    # 简单匹配逻辑
                    if any(keyword in snippet or keyword in title 
                           for keyword in self._get_field_keywords(field)):
                        relevant_results.append({
                            'source': result.get('title', ''),
                            'content': result.get('snippet', ''),
                            'url': result.get('url', '')
                        })
                
                if relevant_results:
                    # 取前2条最相关的
                    structured_results[field] = self._summarize_results(relevant_results[:2])
            
            # 如果没有匹配到任何结果，回退到公司基础信息
            if not structured_results:
                logger.warning(f"No relevant search results for {expert_id}, using company info")
                return self._mock_search_results(expert_id, queries, company_info)
            
            logger.info(f"Structured {len(structured_results)} fields for {expert_id}")
            return structured_results
            
        except ImportError as e:
            logger.error(f"Search module not available: {e}")
            return self._mock_search_results(expert_id, queries, company_info)
        except Exception as e:
            logger.error(f"Real search execution failed for {expert_id}: {e}")
            return self._mock_search_results(expert_id, queries, company_info)
    
    def _get_field_keywords(self, field: str) -> List[str]:
        """获取字段相关的关键词（用于搜索结果匹配）"""
        keyword_map = {
            'moat_durability': ['护城河', '竞争优势', '壁垒', 'moat', 'competitive advantage'],
            'management': ['管理层', '董事长', 'CEO', '高管', 'management'],
            'business_model': ['商业模式', '盈利模式', 'business model', '收入来源'],
            'incentive_red_flags': ['激励', '薪酬', '股权', 'incentive', '关联交易'],
            'acquisition_track_record': ['并购', '收购', 'M&A', 'acquisition', '商誉'],
            'capital_discipline': ['分红', '资本配置', '再融资', 'dividend', 'capital allocation'],
            'cycle_position': ['行业周期', '景气度', '周期', 'cycle', '供需'],
            'market_mood': ['市场情绪', '投资者', '机构', 'sentiment', '关注度'],
            'consensus_view': ['一致预期', '分析师', '研报', 'consensus', '预测'],
            'asset_quality': ['资产', '应收', '存货', 'asset quality', '减值'],
            'debt_structure': ['债务', '负债', '融资', 'debt', 'liability'],
            'growth_drivers': ['增长', '驱动力', '市场空间', 'growth driver', '扩张'],
            'product_pipeline': ['产品', '研发', '管线', 'pipeline', 'R&D'],
            'market_opportunity': ['市场规模', '渗透率', '空间', 'market size', 'TAM'],
        }
        return keyword_map.get(field, [field])
    
    def _summarize_results(self, results: List[Dict]) -> str:
        """将搜索结果摘要为简洁文本"""
        if not results:
            return "无相关信息"
        
        summary_parts = []
        for i, result in enumerate(results[:2], 1):
            content = result.get('content', '').strip()
            if content:
                summary_parts.append(f"[{i}] {content[:150]}")
        
        return " | ".join(summary_parts) if summary_parts else "无相关信息"
    
    def _mock_search_results(
        self, 
        expert_id: str, 
        queries: List[str], 
        company_info: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        模拟搜索结果（在真实API集成前使用）
        
        Args:
            expert_id: 专家ID
            queries: 搜索查询列表
            company_info: 公司基础信息
        
        Returns:
            模拟搜索结果
        """
        # 根据专家类型返回相关的模拟信息
        mock_results = {
            'buffett': {
                'moat_durability': f"{company_info.get('competitive_advantage', '未知')}",
                'management': '管理层稳定，无重大治理问题',
                'business_model': company_info.get('business_model', '信息不足'),
            },
            'munger': {
                'incentive_red_flags': '未发现明显激励扭曲',
                'acquisition_track_record': '过去3年无重大并购',
                'capital_discipline': '分红稳定，资本支出合理',
            },
            'howard_marks': {
                'cycle_position': '行业处于中性周期阶段',
                'market_mood': '市场关注度中等，无明显亢奋或恐慌',
                'consensus_view': '机构普遍持中性偏谨慎态度',
                'risk_premium': '当前风险溢价中等',
            },
            'graham_deep_value': {
                'asset_quality': '资产以实体资产为主，应收账款占比合理',
                'debt_structure': '负债结构稳健，无短期偿债压力',
                'liquidation_buffer': '净资产覆盖市值倍数较低',
            },
            'lynch': {
                'growth_drivers': company_info.get('growth_drivers', '未知'),
                'product_pipeline': '产品线丰富，研发投入持续',
                'market_opportunity': '市场空间广阔，渗透率提升潜力大',
                'competitive_position': company_info.get('industry_position', '未知'),
            },
        }
        
        return mock_results.get(expert_id, {
            'general_info': f"关于{company_info.get('company_name', '该公司')}的相关信息",
            'risk_factors': company_info.get('risk_factors', '未知'),
        })
    
    def _aggregate_opinions(self, opinions: Dict[str, Dict]) -> Dict[str, Any]:
        """聚合意见生成委员会决策"""
        if not opinions:
            return {
                'action': 'HOLD',
                'confidence': 0.0,
                'rank_score': 0,
                'key_agreements': [],
                'key_disagreements': [],
                'dominant_risks': [],
            }
        
        # 统计投票
        votes = {'BUY': 0, 'HOLD': 0, 'REJECT': 0}
        confidences = []
        scores = []
        # 初始化所有可能的 trap 类型，避免 KeyError
        from collections import defaultdict
        trap_counts = defaultdict(int, {
            'narrative_bubble': 0,
            'financial_illusion': 0,
            'valuation_consensus': 0,
            'cycle_peak': 0,
            'crowded_trade': 0,
            'bad_incentives': 0,
            'complexity_trap': 0,
        })
        
        import logging
        logger = logging.getLogger(__name__)
        
        for style_id, opinion in opinions.items():
            decision = opinion.get('decision', 'HOLD')
            votes[decision] = votes.get(decision, 0) + 1
            
            confidences.append(opinion.get('confidence', 0.5))
            scores.append(opinion.get('rank_score', 50))
            
            # 收集专家生成的失败模式（trap_spec）
            trap_spec = opinion.get('trap_spec', {})
            logger.info(f"Expert {style_id}: trap_spec={bool(trap_spec)}, has_path={bool(trap_spec.get('primary_failure_path') if trap_spec else False)}")
            
            if trap_spec and trap_spec.get('primary_failure_path'):
                failure_path = trap_spec.get('primary_failure_path', '')
                severity = trap_spec.get('severity', 'medium')
                
                logger.info(f"Collecting failure path from {style_id}: {failure_path[:50]}...")
                
                # 如果是新的失败路径，初始化
                if failure_path not in trap_counts or not isinstance(trap_counts[failure_path], dict):
                    trap_counts[failure_path] = {
                        'count': 0,
                        'severity': severity,
                        'mechanism': trap_spec.get('mechanism', ''),
                        'early_warnings': trap_spec.get('early_warning_indicators', []),
                        'experts': []
                    }
                
                # 累加计数和专家列表
                trap_counts[failure_path]['count'] += 1
                trap_counts[failure_path]['experts'].append(style_id.upper())
        
        # 决策规则
        total_agents = len(opinions)
        buy_votes = votes['BUY']
        reject_votes = votes['REJECT']
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0
        avg_score = sum(scores) / len(scores) if scores else 0
        
        rules = config.AGENT_CONFIG.get('committee_rules', {})
        min_buy_votes = rules.get('min_buy_votes', 5)
        min_confidence = rules.get('min_confidence', 0.6)
        
        # 判断行动
        if reject_votes >= total_agents * 0.5:
            action = 'REJECT'
        elif buy_votes >= min_buy_votes and avg_confidence >= min_confidence:
            action = 'BUY'
        else:
            action = 'HOLD'
        
        # 识别共识和分歧
        agreements = []
        disagreements = []
        
        if buy_votes == total_agents:
            agreements.append(f"全体一致看多（{buy_votes}票）")
        elif reject_votes == total_agents:
            agreements.append(f"全体一致看空（{reject_votes}票）")
        else:
            disagreements.append(f"投票分歧：BUY={buy_votes}, HOLD={votes['HOLD']}, REJECT={reject_votes}")
        
        # 聚合Top-3 Failure Paths（最可能爆雷路径）
        failure_paths = []
        for path, info in trap_counts.items():
            if isinstance(info, dict) and info.get('count', 0) > 0:
                severity_score = {'low': 1, 'medium': 2, 'high': 3}.get(info.get('severity', 'medium'), 2)
                failure_paths.append({
                    'path': path,
                    'mentioned_by': info.get('count', 0),
                    'experts': info.get('experts', []),
                    'severity': info.get('severity', 'medium'),
                    'mechanism': info.get('mechanism', ''),
                    'early_warnings': info.get('early_warnings', []),
                    'priority_score': info.get('count', 0) * severity_score  # 提及次数 × 严重程度
                })
        
        # 按优先级排序，取Top-3
        failure_paths.sort(key=lambda x: x['priority_score'], reverse=True)
        top_failure_paths = failure_paths[:3]
        
        # 调试日志
        import logging
        logger = logging.getLogger(__name__)
        logger.info(f"Aggregated {len(failure_paths)} failure paths, Top-3: {[p['path'] for p in top_failure_paths]}")
        
        return {
            'action': action,
            'confidence': avg_confidence,
            'rank_score': avg_score,
            'votes': votes,
            'key_agreements': agreements,
            'key_disagreements': disagreements,
            'top_failure_paths': top_failure_paths,  # 替换dominant_risks
            'trade_plan': self._merge_trade_plans(opinions),
        }
    
    def _merge_trade_plans(self, opinions: Dict[str, Dict]) -> Dict[str, Any]:
        """合并交易计划"""
        # 简化：取中位数或众数
        stop_losses = []
        take_profits = []
        holding_days = []
        
        for opinion in opinions.values():
            plan = opinion.get('trade_plan', {})
            if plan.get('stop_loss_pct'):
                stop_losses.append(plan['stop_loss_pct'])
            if plan.get('take_profit_pct'):
                take_profits.append(plan['take_profit_pct'])
            if plan.get('holding_horizon_days'):
                holding_days.append(plan['holding_horizon_days'])
        
        return {
            'stop_loss_pct': np.median(stop_losses) if stop_losses else None,
            'take_profit_pct': np.median(take_profits) if take_profits else None,
            'holding_horizon_days': int(np.median(holding_days)) if holding_days else None,
        }
    
    def _check_veto(self, opinions: Dict[str, Dict]) -> Dict[str, Any]:
        """检查否决权"""
        veto_rules = config.AGENT_CONFIG.get('veto_rules', [])
        
        for rule in veto_rules:
            agent_id = rule['agent']
            condition = rule['condition']
            threshold = rule['confidence_threshold']
            
            opinion = opinions.get(agent_id)
            if not opinion:
                continue
            
            confidence = opinion.get('confidence', 0)
            trap_diag = opinion.get('trap_diagnosis', {})
            
            if confidence >= threshold and trap_diag.get(condition, False):
                return {
                    'vetoed': True,
                    'agent': agent_id,
                    'condition': condition,
                    'reason': f"{agent_id} 行使否决权：{condition} 触发且置信度 {confidence:.2f}"
                }
        
        return {'vetoed': False}
    
    def _aggregate_research_layer(self, opinions: Dict[str, Any], evidence_pack: Dict = None) -> Dict[str, Any]:
        """
        投研层决策聚合 — 三维度输出。

        核心改进：不再把所有维度压缩成单一 action。
        输出三层独立verdict：
          fundamental_verdict  = 长期投资价值 (2-3年，基本面主导)
          positioning_verdict  = 中期配置价值 (3-6月，A股定价+风格主导)
          trading_verdict      = 短期交易价值 (1-4周，催化剂+资金主导)

        关键原则：
          "长期不看好" ≠ "中期不能配"
          传统价值专家的REJECT仅影响fundamental，不传导到positioning
        """
        from agents.styles import (
            EXPERT_HORIZON_WEIGHTS,
            DECISION_TO_POSITIONING_MAP,
            DECISION_TO_TRADING_MAP,
        )

        if not opinions:
            return {
                'action': 'WATCH',
                'fundamental_verdict': 'WATCH',
                'positioning_verdict': 'WATCH',
                'trading_verdict': 'WATCH',
                'confidence': 0.0,
                'rank_score': 0,
                'votes': {'BUY': 0, 'SETUP': 0, 'WATCH': 0, 'REJECT': 0},
                'watch_conditions': [],
                'rejection_axis': {},
                'multi_horizon_verdict': {},
            }

        # ── 基础统计（向后兼容用）─────────────────────────────────
        votes = {'BUY': 0, 'SETUP': 0, 'WATCH': 0, 'REJECT': 0}
        confidences = []
        scores = []
        watch_conditions: List[str] = []
        failure_paths: List[str] = []

        for eid, opinion in opinions.items():
            raw_dec = opinion.get('decision', 'WATCH')
            if raw_dec == 'HOLD':
                raw_dec = 'WATCH'
            if raw_dec not in votes:
                raw_dec = 'WATCH'
            votes[raw_dec] += 1
            confidences.append(opinion.get('confidence', 0.5))
            scores.append(opinion.get('rank_score', 50) or 50)

            wc = opinion.get('watch_conditions') or []
            if isinstance(wc, list):
                watch_conditions.extend([c for c in wc if c])
            elif wc:
                watch_conditions.append(str(wc))

            pfp = opinion.get('primary_failure_path', '')
            if pfp:
                failure_paths.append(f"[{eid}] {pfp[:80]}")

        total = len(opinions)
        avg_conf  = sum(confidences) / total
        avg_score = sum(scores) / total

        # ══════════════════════════════════════════════════════════
        # 三维度加权聚合
        # ══════════════════════════════════════════════════════════
        VERDICT_SCORE = {'BUY': 4, 'SETUP': 3, 'WATCH': 2, 'REJECT': 1}
        horizon_keys = ('fundamental', 'positioning', 'trading')
        weighted_scores = {h: 0.0 for h in horizon_keys}
        weight_sums     = {h: 0.0 for h in horizon_keys}
        horizon_votes   = {h: {'BUY': 0, 'SETUP': 0, 'WATCH': 0, 'REJECT': 0} for h in horizon_keys}
        horizon_details = {h: [] for h in horizon_keys}

        # ── 完整性校验权重惩罚 ────────────────────────────────
        # 从 evidence_pack 读取 integrity_flags，对未通过的专家降权
        integrity_flags = (evidence_pack or {}).get('integrity_flags', {})
        _integrity_penalties = {}
        for _eid, _flags in integrity_flags.items():
            if not _flags:
                continue
            n_critical = sum(1 for f in _flags if f.get('level') == 'critical')
            n_warning  = sum(1 for f in _flags if f.get('level') == 'warning')
            if n_critical >= 3:
                _integrity_penalties[_eid] = 0.3  # 严重不完整 → 权重打3折
            elif n_critical >= 1:
                _integrity_penalties[_eid] = 0.5  # 有关键缺失 → 权重打5折
            elif n_warning >= 3:
                _integrity_penalties[_eid] = 0.7  # 多处警告 → 权重打7折
        if _integrity_penalties:
            logger.info(
                f"[Aggregation] Integrity penalties: "
                + ", ".join(f"{k}={v:.0%}" for k, v in _integrity_penalties.items())
            )

        for eid, opinion in opinions.items():
            raw_dec = opinion.get('decision', 'WATCH')
            if raw_dec == 'HOLD':
                raw_dec = 'WATCH'
            if raw_dec not in VERDICT_SCORE:
                raw_dec = 'WATCH'

            weights = EXPERT_HORIZON_WEIGHTS.get(eid, {'fundamental': 1.0, 'positioning': 1.0, 'trading': 1.0})
            # 应用完整性惩罚
            integrity_mult = _integrity_penalties.get(eid, 1.0)
            tlv = opinion.get('triple_layer_verdict', {})

            for h in horizon_keys:
                w = weights.get(h, 1.0) * integrity_mult

                if h == 'fundamental':
                    # 基本面层：直接用专家原始decision
                    verdict = raw_dec
                    reason = opinion.get('thesis', '')[:80]
                elif h == 'positioning':
                    # 中期配置层：优先用triple_layer_verdict.medium_term
                    mt = tlv.get('medium_term', {})
                    if mt and mt.get('verdict'):
                        verdict = mt['verdict']
                        reason = mt.get('reason', '')[:80]
                    else:
                        # 传统专家映射：REJECT→WATCH（不传导）
                        verdict = DECISION_TO_POSITIONING_MAP.get(raw_dec, 'WATCH')
                        reason = f"[mapped from {raw_dec}]"
                else:  # trading
                    st = tlv.get('short_term', {})
                    if st and st.get('verdict'):
                        verdict = st['verdict']
                        reason = st.get('reason', '')[:80]
                    else:
                        verdict = DECISION_TO_TRADING_MAP.get(raw_dec, 'WATCH')
                        reason = f"[mapped from {raw_dec}]"

                if verdict not in VERDICT_SCORE:
                    verdict = 'WATCH'

                weighted_scores[h] += VERDICT_SCORE[verdict] * w
                weight_sums[h] += w
                horizon_votes[h][verdict] += 1
                horizon_details[h].append({
                    'expert': eid,
                    'verdict': verdict,
                    'weight': w,
                    'reason': reason,
                })

        # ── 把加权分映射回verdict ────────────────────────────────
        # 不同维度使用不同阈值：
        #   fundamental = 传统阈值（基本面主导，保守）
        #   positioning/trading = 较低SETUP阈值，让A股专家有实际影响力
        HORIZON_THRESHOLDS = {
            'fundamental': {'BUY': 3.5, 'SETUP': 2.8, 'WATCH': 1.6},
            'positioning': {'BUY': 3.3, 'SETUP': 2.25, 'WATCH': 1.5},
            'trading':     {'BUY': 3.3, 'SETUP': 2.25, 'WATCH': 1.5},
        }

        def score_to_verdict(ws: float, wsum: float, horizon: str) -> str:
            if wsum == 0:
                return 'WATCH'
            avg = ws / wsum
            th = HORIZON_THRESHOLDS.get(horizon, HORIZON_THRESHOLDS['fundamental'])
            if avg >= th['BUY']:
                return 'BUY'
            elif avg >= th['SETUP']:
                return 'SETUP'
            elif avg >= th['WATCH']:
                return 'WATCH'
            else:
                return 'REJECT'

        verdicts = {}
        multi_horizon_verdict = {}
        for h in horizon_keys:
            v = score_to_verdict(weighted_scores[h], weight_sums[h], h)
            verdicts[h] = v
            multi_horizon_verdict[h] = {
                'consensus': v,
                'weighted_score': round(weighted_scores[h] / max(weight_sums[h], 0.01), 2),
                'vote_distribution': horizon_votes[h],
                'details': horizon_details[h],
            }

        # ── legacy action（向后兼容）────────────────────────────
        # 取三层中"最积极"的作为legacy action，避免被长期REJECT淹没
        verdict_rank = {'BUY': 4, 'SETUP': 3, 'WATCH': 2, 'REJECT': 1}
        best_verdict = max(verdicts.values(), key=lambda v: verdict_rank.get(v, 0))
        action = best_verdict

        # ── 主拒绝因子压缩（fundamental=REJECT/WATCH 时）────────
        rejection_axis: Dict[str, Any] = {}
        if verdicts['fundamental'] in ('REJECT', 'WATCH') and evidence_pack:
            da = evidence_pack.get('divergence_axis', {})
            rejection_axis = {
                'primary_factors':   da.get('primary_factors', failure_paths[:3]),
                'evidence_gaps':     da.get('evidence_gaps', [c for c in watch_conditions[:3] if c]),
            }
        elif verdicts['fundamental'] in ('REJECT', 'WATCH'):
            rejection_axis = {
                'primary_factors': failure_paths[:3],
                'evidence_gaps':   list(dict.fromkeys(watch_conditions))[:3],
            }

        return {
            # ── 三层verdict（主输出）──────────────────────────────
            'fundamental_verdict': verdicts['fundamental'],
            'positioning_verdict': verdicts['positioning'],
            'trading_verdict': verdicts['trading'],
            # ── legacy字段（向后兼容）─────────────────────────────
            'action': action,
            'hold_sub_state': None,
            'confidence': avg_conf,
            'rank_score': avg_score,
            'votes': votes,
            'watch_conditions': list(dict.fromkeys(watch_conditions))[:5],
            'rejection_axis': rejection_axis,
            'multi_horizon_verdict': multi_horizon_verdict,
        }
    
    def _aggregate_trading_layer(self, opinions: Dict[str, Dict], research_decision: Dict, current_price: float = None) -> Dict[str, Any]:
        """交易层决策聚合（日周尺度，关注entry/exit/position sizing）"""
        if not opinions:
            return {
                'action': 'HOLD',
                'entry_price': None,
                'stop_loss': None,
                'take_profit': None,
                'position_size': 0.0,
            }
        
        # 交易层建议
        entry_prices = []
        stop_losses = []
        take_profits = []
        position_sizes = []
        stop_loss_pcts = []
        take_profit_pcts = []
        
        for opinion in opinions.values():
            # 支持绝对价格格式（旧格式）
            if 'entry_price' in opinion and opinion['entry_price']:
                entry_prices.append(opinion['entry_price'])
            if 'stop_loss' in opinion and opinion['stop_loss']:
                stop_losses.append(opinion['stop_loss'])
            if 'take_profit' in opinion and opinion['take_profit']:
                take_profits.append(opinion['take_profit'])
            
            # 支持百分比格式（新格式）- 从trade_plan中提取
            trade_plan = opinion.get('trade_plan', {})
            if trade_plan:
                if 'stop_loss_pct' in trade_plan and trade_plan['stop_loss_pct'] is not None:
                    stop_loss_pcts.append(trade_plan['stop_loss_pct'])
                if 'take_profit_pct' in trade_plan and trade_plan['take_profit_pct'] is not None:
                    take_profit_pcts.append(trade_plan['take_profit_pct'])
            
            if 'position_size' in opinion:
                position_sizes.append(opinion['position_size'])
        
        # 根据投研层评分调整仓位
        research_score = research_decision.get('rank_score', 50)
        base_position = 0.1  # 基础仓位10%
        if research_score >= 80:
            position_multiplier = 1.5
        elif research_score >= 70:
            position_multiplier = 1.2
        elif research_score >= 60:
            position_multiplier = 1.0
        else:
            position_multiplier = 0.5
        
        avg_position = sum(position_sizes) / len(position_sizes) if position_sizes else base_position
        final_position = min(avg_position * position_multiplier, 0.2)  # 最多20%
        
        # ============ 新策略：放宽止损 + 移动止盈 ============
        # 基于回测分析结果，委员会认可的BUY股票应给予更多空间
        
        # 1. 止损策略：统一-20%（信任委员会判断，给予足够波动空间）
        avg_stop_loss = None
        if current_price:
            avg_stop_loss = current_price * 0.80  # 统一-20%止损
        
        # 2. 止盈策略：移动止盈（核心改进）
        # 根据研究层评分判断股票类型
        research_score = research_decision.get('rank_score', 50)
        
        # 高分股票使用更宽松的移动止盈（给予更多上涨空间）
        if research_score >= 60:
            trailing_stop_pct = 0.10  # 回撤10%
            take_profit_note = "移动止盈(回撤10%)"
        else:
            trailing_stop_pct = 0.08  # 回撤8%
            take_profit_note = "移动止盈(回撤8%)"
        
        # 返回策略信息（移动止盈需要在持仓期间动态执行）
        return {
            'action': 'BUY' if research_decision['action'] == 'BUY' else 'HOLD',
            'entry_price': current_price if current_price else (sum(entry_prices) / len(entry_prices) if entry_prices else None),
            'stop_loss': avg_stop_loss,
            'take_profit': None,  # 移动止盈无固定目标价
            'take_profit_strategy': 'trailing_stop',  # 策略类型
            'trailing_stop_pct': trailing_stop_pct,  # 回撤比例
            'initial_profit_trigger': 0.05,  # 盈利5%后启动追踪
            'take_profit_note': take_profit_note,
            'position_size': final_position,
            'confidence': research_decision.get('confidence', 0.5),
        }


if __name__ == "__main__":
    # 测试代码
    import numpy as np
    logging.basicConfig(level=logging.INFO, format=config.LOG_CONFIG["format"])
    
    # 创建测试证据包
    test_evidence = {
        'stock': 'sh.603214',
        'asof': '2024-12-31',
        'signals': {},
        'key_metrics': {
            'close': 50.0,
            'peTTM': 25.0,
            'return_20d': 0.05,
        },
        'overall_risk_score': 0.3,
    }
    
    # 测试 Dummy LLM
    dummy_client = DummyLLMClient()
    registry = AgentRegistry(enabled_styles=['buffett', 'munger', 'howard_marks'])
    
    runner = MultiAgentRunner(registry=registry, llm_client=dummy_client)
    result = runner.run_committee(test_evidence)
    
    print("\n=== Committee Report ===")
    print(f"Action: {result['committee_decision']['action']}")
    print(f"Confidence: {result['committee_decision']['confidence']:.2f}")
    print(f"Votes: {result['committee_decision']['votes']}")
    print(f"Dominant Risks: {result['committee_decision']['dominant_risks']}")
