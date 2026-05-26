"""
真实联网搜索模块
支持多个搜索引擎API，按来源质量分级。

Source Quality Levels:
  L1 - 一手披露：公司公告、年报、交易所问询函（巨潮资讯）
  L2 - 高质量二手：券商研报摘要、专业财经媒体深度稿（东方财富等）
  L3 - 通用网页：维基百科、百科、一般搜索结果（DuckDuckGo/Serper）
"""
import logging
import requests
import re
import urllib.parse
from typing import List, Dict, Any, Optional
import time
from datetime import datetime, timedelta
import json
import os

logger = logging.getLogger(__name__)

# ── 来源质量等级 ─────────────────────────────────────────────
SOURCE_LEVEL_L1 = 'L1'  # 一手披露
SOURCE_LEVEL_L2 = 'L2'  # 高质量二手
SOURCE_LEVEL_L3 = 'L3'  # 通用网页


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
    """百度搜索（占位，未完整实现）"""
    
    def __init__(self):
        self.base_url = "https://www.baidu.com/s"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'text/html,application/xhtml+xml',
            'Accept-Language': 'zh-CN,zh;q=0.9'
        })
    
    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        try:
            params = {'wd': query, 'rn': max_results}
            response = self.session.get(self.base_url, params=params, timeout=10)
            response.raise_for_status()
            logger.warning("Baidu search is not fully implemented (requires HTML parsing)")
            return [{
                'title': f"百度搜索: {query}",
                'snippet': "需要完整实现HTML解析逻辑",
                'url': response.url,
                'source': 'baidu_placeholder',
                'source_level': SOURCE_LEVEL_L3,
            }]
        except Exception as e:
            logger.error(f"Baidu search failed: {e}")
            return []


class CninfoSearch(BaseSearchAPI):
    """
    巨潮资讯网搜索（L1 一手披露源）
    
    数据来源: http://www.cninfo.com.cn/
    提供: 公司公告、年报、问询函、定期报告等一手信息
    """

    BASE_URL = 'http://www.cninfo.com.cn/new/hisAnnouncement/query'
    FULL_TEXT_URL = 'http://www.cninfo.com.cn/new/fulltextSearch/full'

    # 公告分类代码
    CATEGORY_MAP = {
        'annual_report':   'category_ndbg_szsh',   # 年报
        'semi_annual':     'category_bndbg_szsh',  # 半年报
        'quarterly':       'category_sjdbg_szsh',  # 季报
        'ipo':             'category_sf_szsh',      # 首发
        'bond':            'category_zq_szsh',      # 债券
        'governance':      'category_cqdq_szsh',    # 治理
        'exchange_letter': 'category_jy_szsh',      # 交易所问询函
    }

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
            'Accept': 'application/json',
            'Content-Type': 'application/x-www-form-urlencoded',
            'Referer': 'http://www.cninfo.com.cn/',
        })

    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """通用全文搜索"""
        return self._fulltext_search(query, max_results)

    def search_announcements(
        self,
        stock_code: str,
        category: str = '',
        max_results: int = 10,
        company_name: str = '',
    ) -> List[Dict[str, Any]]:
        """
        按公司名称/股票代码搜索公司公告
        
        Args:
            stock_code: 6位数字代码，如 '601318'（作为备用）
            category: 公告分类 (annual_report/semi_annual/quarterly/governance/exchange_letter)
            max_results: 最大结果数
            company_name: 公司名称（优先用 searchkey 搜索）
        """
        # 使用 searchkey（公司名称）搜索，因为 stock 参数需要 cninfo 内部格式
        cat_code = self.CATEGORY_MAP.get(category, '')
        search_key = company_name or stock_code

        # 如果有分类关键词，拼入 searchkey 以缩小范围
        category_hint = {
            'annual_report': '年报',
            'semi_annual': '半年报',
            'quarterly': '季报',
            'governance': '治理',
            'exchange_letter': '问询函',
        }.get(category, '')
        if category_hint and company_name:
            search_key = f"{company_name} {category_hint}"

        payload = {
            'stock': '',
            'tabName': 'fulltext',
            'pageSize': max_results,
            'pageNum': 1,
            'column': 'szse' if stock_code.startswith(('0', '3')) else 'sse',
            'category': cat_code,
            'plate': '',
            'seDate': '',
            'searchkey': search_key,
            'secid': '',
            'sortName': '',
            'sortType': '',
            'isHLtitle': 'true',
        }

        try:
            resp = self.session.post(self.BASE_URL, data=payload, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            announcements = data.get('announcements', []) or []

            results = []
            for ann in announcements[:max_results]:
                title = ann.get('announcementTitle', '').replace('<em>', '').replace('</em>', '')
                adj_url = ann.get('adjunctUrl', '')
                pdf_url = f"http://static.cninfo.com.cn/{adj_url}" if adj_url else ''
                pub_date = ''
                ts = ann.get('announcementTime')
                if ts:
                    try:
                        pub_date = datetime.fromtimestamp(ts / 1000).strftime('%Y-%m-%d')
                    except Exception:
                        pass

                results.append({
                    'title': title,
                    'snippet': f"[{pub_date}] {ann.get('announcementTypeName', '')} — {title}",
                    'url': pdf_url,
                    'source': 'cninfo',
                    'source_level': SOURCE_LEVEL_L1,
                    'pub_date': pub_date,
                    'category': category or 'general',
                })

            logger.info(f"CninfoSearch announcements returned {len(results)} for '{search_key}' ({category})")
            return results

        except Exception as e:
            logger.error(f"CninfoSearch announcements failed for '{search_key}': {e}")
            return []

    def _fulltext_search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """巨潮全文检索（注意：cninfo 全文搜索仅支持简单关键词，自动简化）"""
        # cninfo 对多关键词查询返回 0 结果，仅保留第一个词（通常是公司名）
        words = query.strip().split()
        if len(words) > 1:
            simplified = words[0]
            logger.debug(f"CninfoSearch: simplified '{query}' → '{simplified}'")
            query = simplified
        payload = {
            'searchkey': query,
            'sdate': '',
            'edate': '',
            'isfulltext': 'false',
            'sortName': 'pubdate',
            'sortType': 'desc',
            'pageNum': 1,
            'pageSize': max_results,
        }

        try:
            resp = self.session.post(self.FULL_TEXT_URL, data=payload, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            total_ann = data.get('totalAnnouncement', 0)
            announcements = data.get('announcements', []) or []

            results = []
            for ann in announcements[:max_results]:
                title = ann.get('announcementTitle', '').replace('<em>', '').replace('</em>', '')
                adj_url = ann.get('adjunctUrl', '')
                pdf_url = f"http://static.cninfo.com.cn/{adj_url}" if adj_url else ''
                pub_date = ''
                ts = ann.get('announcementTime')
                if ts:
                    try:
                        pub_date = datetime.fromtimestamp(ts / 1000).strftime('%Y-%m-%d')
                    except Exception:
                        pass
                snippet_text = ann.get('announcementContent', '') or title
                # 清理HTML
                snippet_text = re.sub(r'<[^>]+>', '', snippet_text)[:300]

                results.append({
                    'title': title,
                    'snippet': f"[{pub_date}] {snippet_text}",
                    'url': pdf_url,
                    'source': 'cninfo',
                    'source_level': SOURCE_LEVEL_L1,
                    'pub_date': pub_date,
                })

            logger.info(f"CninfoSearch fulltext returned {len(results)} (total={total_ann}) for '{query}'")
            return results

        except Exception as e:
            logger.error(f"CninfoSearch fulltext failed for '{query}': {e}")
            return []


class EastMoneySearch(BaseSearchAPI):
    """
    东方财富搜索（L2 高质量二手源）
    
    提供: 财经新闻、研报摘要、公司资讯等
    """

    SEARCH_URL = 'https://search-api-web.eastmoney.com/search/jsonp'

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
            'Referer': 'https://so.eastmoney.com/',
        })

    def search(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """东方财富搜索（财经新闻 + 研报）"""
        results = []
        # 搜新闻
        news = self._search_news(query, max_results)
        results.extend(news)
        # 搜研报标题
        reports = self._search_reports(query, max(2, max_results // 2))
        results.extend(reports)
        return results[:max_results]

    def _search_news(self, query: str, max_results: int = 5) -> List[Dict[str, Any]]:
        """搜财经新闻"""
        params = {
            'cb': 'jQuery_cb',
            'param': json.dumps({
                'uid': '',
                'keyword': query,
                'type': ['cmsArticleWebOld'],
                'client': 'web',
                'clientType': 'web',
                'clientVersion': 'curr',
                'param': {
                    'cmsArticleWebOld': {
                        'searchScope': 'default',
                        'sort': 'default',
                        'pageIndex': 1,
                        'pageSize': max_results,
                        'preTag': '',
                        'postTag': '',
                    }
                }
            }, ensure_ascii=False),
        }
        try:
            resp = self.session.get(self.SEARCH_URL, params=params, timeout=10)
            text = resp.text
            # Strip JSONP wrapper
            json_str = text[text.index('(') + 1: text.rindex(')')]
            data = json.loads(json_str)
            # API 返回结构可能是 dict 或 list，需要容错
            cms_raw = data.get('result', {}).get('cmsArticleWebOld', {})
            if isinstance(cms_raw, dict):
                articles = cms_raw.get('list', [])
            elif isinstance(cms_raw, list):
                articles = cms_raw
            else:
                articles = []
            results = []
            for art in articles[:max_results]:
                if not isinstance(art, dict):
                    continue
                title = art.get('title', '').replace('<em>', '').replace('</em>', '')
                content = art.get('content', '')[:200]
                content = re.sub(r'<[^>]+>', '', content)
                url = art.get('url', '')
                date = art.get('date', '')
                results.append({
                    'title': title,
                    'snippet': f"[{date}] {content}",
                    'url': url,
                    'source': 'eastmoney_news',
                    'source_level': SOURCE_LEVEL_L2,
                    'pub_date': date,
                })
            logger.info(f"EastMoney news returned {len(results)} for '{query}'")
            return results
        except Exception as e:
            logger.error(f"EastMoney news search failed for '{query}': {e}")
            return []

    def _search_reports(self, query: str, max_results: int = 3) -> List[Dict[str, Any]]:
        """搜券商研报标题"""
        params = {
            'cb': 'jQuery_cb',
            'param': json.dumps({
                'uid': '',
                'keyword': query,
                'type': ['cmsArticleWebOld'],
                'client': 'web',
                'clientType': 'web',
                'clientVersion': 'curr',
                'param': {
                    'cmsArticleWebOld': {
                        'searchScope': 'default',
                        'sort': 'default',
                        'pageIndex': 1,
                        'pageSize': max_results,
                        'preTag': '',
                        'postTag': '',
                    }
                }
            }, ensure_ascii=False),
        }
        try:
            resp = self.session.get(self.SEARCH_URL, params=params, timeout=10)
            text = resp.text
            json_str = text[text.index('(') + 1: text.rindex(')')]
            data = json.loads(json_str)
            cms_raw = data.get('result', {}).get('cmsArticleWebOld', {})
            if isinstance(cms_raw, dict):
                articles = cms_raw.get('list', [])
            elif isinstance(cms_raw, list):
                articles = cms_raw
            else:
                articles = []
            results = []
            for art in articles[:max_results]:
                if not isinstance(art, dict):
                    continue
                title = art.get('title', '').replace('<em>', '').replace('</em>', '')
                content = art.get('content', '')[:200]
                content = re.sub(r'<[^>]+>', '', content)
                url = art.get('url', '')
                results.append({
                    'title': f"[研报] {title}",
                    'snippet': content,
                    'url': url,
                    'source': 'eastmoney_report',
                    'source_level': SOURCE_LEVEL_L2,
                })
            logger.info(f"EastMoney reports returned {len(results)} for '{query}'")
            return results
        except Exception as e:
            logger.error(f"EastMoney report search failed for '{query}': {e}")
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
    统一搜索接口（带来源分级与查询路由）

    支持多个搜索引擎，按来源质量分级，自动降级。
    新增: cninfo (L1), eastmoney (L2) 作为高质量信息源。
    """
    
    def __init__(
        self,
        primary_api: str = 'duckduckgo',
        serper_api_key: str = None,
        enable_cache: bool = True,
        cache_ttl_hours: int = 24
    ):
        self.primary_api = primary_api
        self.enable_cache = enable_cache
        
        # 初始化搜索引擎（按质量分层）
        self.engines = {
            # L1 - 一手披露
            'cninfo': CninfoSearch(),
            # L2 - 高质量二手
            'eastmoney': EastMoneySearch(),
            # L3 - 通用网页
            'duckduckgo': DuckDuckGoSearch(),
            'serper': SerperAPISearch(serper_api_key),
            'baidu': BaiduSearch(),
        }
        
        # 初始化缓存
        self.cache = SearchCache(ttl_hours=cache_ttl_hours) if enable_cache else None
        
        logger.info(f"Initialized UnifiedSearchAPI with primary engine: {primary_api}, "
                    f"sources: cninfo(L1), eastmoney(L2), {primary_api}(L3)")
    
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
        """批量搜索"""
        results = {}
        for query in queries:
            results[query] = self.search(query, max_results)
            time.sleep(0.3)
        return results

    # ── 任务化检索接口 ──────────────────────────────────────

    def search_company_announcements(
        self, stock_code: str, category: str = '', max_results: int = 10,
        company_name: str = '',
    ) -> List[Dict[str, Any]]:
        """搜索公司公告（L1 一手披露）"""
        cninfo: CninfoSearch = self.engines.get('cninfo')
        if cninfo:
            results = cninfo.search_announcements(stock_code, category, max_results, company_name=company_name)
            if self.cache and results:
                cache_key = f"ann:{stock_code}:{category}"
                self.cache.set(cache_key, results)
            return results
        return []

    def search_financial_news(
        self, query: str, max_results: int = 5,
    ) -> List[Dict[str, Any]]:
        """搜索财经新闻（L2 高质量二手）"""
        em: EastMoneySearch = self.engines.get('eastmoney')
        if em:
            results = em.search(query, max_results)
            if self.cache and results:
                self.cache.set(f"news:{query}", results)
            return results
        return []

    def multi_source_search(
        self,
        query: str,
        stock_code: str = '',
        max_per_source: int = 3,
    ) -> List[Dict[str, Any]]:
        """
        多源聚合搜索：同时查 L1(cninfo) + L2(eastmoney) + L3(web)，
        结果按来源质量排序返回。
        """
        all_results: List[Dict] = []

        # L1: cninfo 全文搜索
        try:
            cninfo: CninfoSearch = self.engines.get('cninfo')
            if cninfo:
                l1 = cninfo._fulltext_search(query, max_per_source)
                all_results.extend(l1)
        except Exception as e:
            logger.warning(f"L1 cninfo search failed: {e}")

        # L2: eastmoney
        try:
            em: EastMoneySearch = self.engines.get('eastmoney')
            if em:
                l2 = em.search(query, max_per_source)
                all_results.extend(l2)
        except Exception as e:
            logger.warning(f"L2 eastmoney search failed: {e}")

        # L3: 通用搜索
        try:
            l3 = self._search_l3(query, max_per_source)
            all_results.extend(l3)
        except Exception as e:
            logger.warning(f"L3 web search failed: {e}")

        # 按来源质量排序: L1 > L2 > L3
        level_order = {SOURCE_LEVEL_L1: 0, SOURCE_LEVEL_L2: 1, SOURCE_LEVEL_L3: 2}
        all_results.sort(key=lambda r: level_order.get(r.get('source_level', SOURCE_LEVEL_L3), 3))

        return all_results

    def _search_l3(self, query: str, max_results: int = 3) -> List[Dict[str, Any]]:
        """L3 通用网页搜索（带 source_level 标签）"""
        results = []
        try:
            engine = self.engines.get(self.primary_api)
            if engine:
                results = engine.search(query, max_results)
        except Exception:
            pass
        if not results:
            fallback_order = ['duckduckgo', 'serper']
            for name in fallback_order:
                if name != self.primary_api:
                    try:
                        results = self.engines[name].search(query, max_results)
                        if results:
                            break
                    except Exception:
                        pass
        # 标注来源等级
        for r in results:
            r.setdefault('source_level', SOURCE_LEVEL_L3)
        return results
