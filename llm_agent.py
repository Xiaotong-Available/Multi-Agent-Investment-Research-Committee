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
        
        if not self.api_key:
            logger.warning("DeepSeek API key not set, will not be able to make real LLM calls")
    
    def call(self, prompt: str) -> str:
        """调用 DeepSeek API"""
        if not self.api_key:
            raise ValueError("DeepSeek API key not set")
        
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
                    logger.info(f"DeepSeek API call successful")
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
    
    def _aggregate_research_layer(self, opinions: Dict[str, Dict]) -> Dict[str, Any]:
        """投研层决策聚合（年尺度，关注估值/商业模式/护城河）"""
        if not opinions:
            return {
                'action': 'HOLD',
                'confidence': 0.0,
                'rank_score': 0,
                'valuation_range': None,
                'core_risks': [],
                'data_gaps': [],
            }
        
        # 统计投票
        votes = {'BUY': 0, 'HOLD': 0, 'REJECT': 0}
        confidences = []
        scores = []
        valuation_ranges = []
        core_risks = []
        data_gaps = []
        
        for opinion in opinions.values():
            decision = opinion.get('decision', 'HOLD')
            votes[decision] = votes.get(decision, 0) + 1
            confidences.append(opinion.get('confidence', 0.5))
            scores.append(opinion.get('rank_score', 50))
            
            # 收集估值区间（如果有）
            if 'valuation_range' in opinion:
                valuation_ranges.append(opinion['valuation_range'])
            
            # 收集风险和数据缺口
            if 'core_risks' in opinion:
                core_risks.extend(opinion['core_risks'])
            if 'data_gaps' in opinion:
                data_gaps.extend(opinion['data_gaps'])
        
        total_agents = len(opinions)
        buy_votes = votes['BUY']
        reject_votes = votes['REJECT']
        avg_confidence = sum(confidences) / len(confidences) if confidences else 0
        avg_score = sum(scores) / len(scores) if scores else 0
        
        # 投研层决策规则：基于评分，更平衡
        # 只有超过60%专家明确REJECT才拒绝，否则看综合评分
        if reject_votes >= total_agents * 0.6:  # 至少3/5专家REJECT
            action = 'REJECT'
        elif avg_score >= 55:  # 平均分≥55 → BUY（较大仓位）
            action = 'BUY'
        elif avg_score >= 45:  # 平均分≥45 → HOLD（较小仓位）
            action = 'HOLD'
        else:
            action = 'REJECT'
        
        return {
            'action': action,
            'confidence': avg_confidence,
            'rank_score': avg_score,
            'votes': votes,
            'valuation_range': valuation_ranges[0] if valuation_ranges else None,
            'core_risks': list(set(core_risks)),
            'data_gaps': list(set(data_gaps)),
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
