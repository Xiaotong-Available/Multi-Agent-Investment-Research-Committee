"""
真实联网搜索模块
支持多个搜索引擎API
"""
import logging
import requests
from typing import List, Dict, Any, Optional
import time
from datetime import datetime, timedelta
import json
import os

logger = logging.getLogger(__name__)


class SearchAPIError(Exception):
    """搜索API异常"""
    pass


class BaseSearchAPI:
    """搜索API基类"""
    
    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """
        执行搜索
        
        Args:
            query: 搜索查询
            max_results: 最大结果数
            
        Returns:
            搜索结果列表，每个结果包含 title, snippet, url
        """
        raise NotImplementedError
    
    def batch_search(self, queries: List[str], max_results: int = 3) -> Dict[str, List[Dict]]:
        """
        批量搜索
        
        Args:
            queries: 查询列表
            max_results: 每个查询的最大结果数
            
        Returns:
            {query: [results]}
        """
        results = {}
        for query in queries:
            try:
                results[query] = self.search(query, max_results)
                time.sleep(0.5)  # 避免速率限制
            except Exception as e:
                logger.error(f"Batch search failed for query '{query}': {e}")
                results[query] = []
        return results


class DuckDuckGoSearch(BaseSearchAPI):
    """
    DuckDuckGo搜索（使用duckduckgo_search库）
    
    优点：
    - 免费，无需注册
    - 支持中文搜索
    - 稳定可靠
    
    缺点：
    - 需要安装duckduckgo_search库
    """
    
    def __init__(self):
        try:
            from ddgs import DDGS
            self.ddgs = DDGS()
            self.available = True
        except ImportError:
            logger.warning("ddgs not installed. Install: pip install ddgs")
            self.available = False
    
    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """DuckDuckGo搜索"""
        if not self.available:
            logger.warning("DuckDuckGo search not available, install duckduckgo-search")
            return []
        
        try:
            results = []
            search_results = self.ddgs.text(query, max_results=max_results)
            
            for result in search_results:
                results.append({
                    'title': result.get('title', ''),
                    'snippet': result.get('body', ''),
                    'url': result.get('href', ''),
                    'source': 'duckduckgo'
                })
            
            logger.info(f"DuckDuckGo search returned {len(results)} results for '{query}'")
            return results
            
        except Exception as e:
            logger.error(f"DuckDuckGo search failed: {e}")
            return []


class SerperAPISearch(BaseSearchAPI):
    """
    Serper.dev API（Google搜索结果）
    
    优点：
    - Google搜索质量
    - 性价比高（2500次免费搜索）
    - 速度快
    
    缺点：
    - 需要API key
    - 有配额限制
    
    注册地址: https://serper.dev/
    """
    
    def __init__(self, api_key: str = None):
        self.api_key = api_key or os.getenv('SERPER_API_KEY', '')
        self.base_url = "https://google.serper.dev/search"
        
        if not self.api_key:
            logger.warning("Serper API key not set, this API will not work")
    
    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """使用Serper API搜索"""
        if not self.api_key:
            raise SearchAPIError("Serper API key not configured")
        
        try:
            headers = {
                'X-API-KEY': self.api_key,
                'Content-Type': 'application/json'
            }
            
            payload = {
                'q': query,
                'num': max_results,
                'gl': 'cn',  # 中国地区
                'hl': 'zh-cn'  # 中文
            }
            
            response = requests.post(
                self.base_url,
                headers=headers,
                json=payload,
                timeout=10
            )
            response.raise_for_status()
            data = response.json()
            
            results = []
            for item in data.get('organic', [])[:max_results]:
                results.append({
                    'title': item.get('title', ''),
                    'snippet': item.get('snippet', ''),
                    'url': item.get('link', ''),
                    'source': 'serper'
                })
            
            logger.info(f"Serper search returned {len(results)} results for '{query}'")
            return results
            
        except Exception as e:
            logger.error(f"Serper search failed: {e}")
            return []


class BaiduSearch(BaseSearchAPI):
    """
    百度搜索（中文搜索友好）
    
    注意：这是通过爬虫方式实现的简易版本
    生产环境建议使用百度官方API
    """
    
    def __init__(self):
        self.base_url = "https://www.baidu.com/s"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'text/html,application/xhtml+xml',
            'Accept-Language': 'zh-CN,zh;q=0.9'
        })
    
    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """
        百度搜索（简化版）
        
        注意：这只是示例实现，实际使用需要处理更多细节
        """
        try:
            params = {
                'wd': query,
                'rn': max_results
            }
            
            response = self.session.get(self.base_url, params=params, timeout=10)
            response.raise_for_status()
            
            # 简化版：返回查询信息（实际需要解析HTML）
            logger.warning("Baidu search is not fully implemented (requires HTML parsing)")
            return [{
                'title': f"百度搜索: {query}",
                'snippet': "需要完整实现HTML解析逻辑",
                'url': response.url,
                'source': 'baidu_placeholder'
            }]
            
        except Exception as e:
            logger.error(f"Baidu search failed: {e}")
            return []


class SearchCache:
    """搜索结果缓存"""
    
    def __init__(self, cache_file: str = None, ttl_hours: int = 24):
        self.cache_file = cache_file or "output/search_cache.json"
        self.ttl_hours = ttl_hours
        self.cache = self._load_cache()
    
    def _load_cache(self) -> Dict:
        """加载缓存"""
        if os.path.exists(self.cache_file):
            try:
                with open(self.cache_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Failed to load search cache: {e}")
        return {}
    
    def _save_cache(self):
        """保存缓存"""
        try:
            os.makedirs(os.path.dirname(self.cache_file), exist_ok=True)
            with open(self.cache_file, 'w', encoding='utf-8') as f:
                json.dump(self.cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Failed to save search cache: {e}")
    
    def get(self, query: str) -> Optional[List[Dict]]:
        """获取缓存结果"""
        if query in self.cache:
            entry = self.cache[query]
            # 检查是否过期
            cached_time = datetime.fromisoformat(entry['timestamp'])
            if datetime.now() - cached_time < timedelta(hours=self.ttl_hours):
                logger.info(f"Cache hit for query: {query}")
                return entry['results']
            else:
                logger.info(f"Cache expired for query: {query}")
                del self.cache[query]
        return None
    
    def set(self, query: str, results: List[Dict]):
        """设置缓存"""
        self.cache[query] = {
            'results': results,
            'timestamp': datetime.now().isoformat()
        }
        self._save_cache()


class UnifiedSearchAPI:
    """
    统一搜索接口
    
    支持多个搜索引擎，自动降级
    """
    
    def __init__(
        self,
        primary_api: str = 'duckduckgo',
        serper_api_key: str = None,
        enable_cache: bool = True,
        cache_ttl_hours: int = 24
    ):
        """
        初始化搜索API
        
        Args:
            primary_api: 主要使用的API ('duckduckgo', 'serper', 'baidu')
            serper_api_key: Serper API密钥（可选）
            enable_cache: 是否启用缓存
            cache_ttl_hours: 缓存有效期（小时）
        """
        self.primary_api = primary_api
        self.enable_cache = enable_cache
        
        # 初始化搜索引擎
        self.engines = {
            'duckduckgo': DuckDuckGoSearch(),
            'serper': SerperAPISearch(serper_api_key),
            'baidu': BaiduSearch()
        }
        
        # 初始化缓存
        self.cache = SearchCache(ttl_hours=cache_ttl_hours) if enable_cache else None
        
        logger.info(f"Initialized UnifiedSearchAPI with primary engine: {primary_api}")
    
    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """
        执行搜索（带缓存和降级）
        
        Args:
            query: 搜索查询
            max_results: 最大结果数
            
        Returns:
            搜索结果列表
        """
        # 检查缓存
        if self.cache:
            cached = self.cache.get(query)
            if cached:
                return cached[:max_results]
        
        # 尝试主引擎
        try:
            engine = self.engines.get(self.primary_api)
            if engine:
                results = engine.search(query, max_results)
                if results:
                    # 缓存结果
                    if self.cache:
                        self.cache.set(query, results)
                    return results
        except Exception as e:
            logger.error(f"Primary search engine '{self.primary_api}' failed: {e}")
        
        # 降级到备用引擎
        fallback_order = ['duckduckgo', 'serper', 'baidu']
        for engine_name in fallback_order:
            if engine_name != self.primary_api:
                try:
                    logger.warning(f"Falling back to {engine_name}")
                    engine = self.engines[engine_name]
                    results = engine.search(query, max_results)
                    if results:
                        if self.cache:
                            self.cache.set(query, results)
                        return results
                except Exception as e:
                    logger.error(f"Fallback engine '{engine_name}' also failed: {e}")
        
        # 所有引擎都失败
        logger.error(f"All search engines failed for query: {query}")
        return []
    
    def batch_search(self, queries: List[str], max_results: int = 3) -> Dict[str, List[Dict]]:
        """
        批量搜索
        
        Args:
            queries: 查询列表
            max_results: 每个查询的最大结果数
            
        Returns:
            {query: [results]}
        """
        results = {}
        for query in queries:
            results[query] = self.search(query, max_results)
            time.sleep(0.3)  # 避免过快请求
        return results
