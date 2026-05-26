"""
研究员 Agent（Research Agent）

独立于投资专家的信息采集与整理层。
投资专家不再自己搜索，而是：
  1. 使用研究员预先构建的"共享研究简报"
  2. 在辩论中提出结构化"信息请求"，由研究员补充

研究员职责：
  - 接收结构化研究任务（而非模糊 query）
  - 按任务类型路由到合适信息源（L1/L2/L3）
  - 用 LLM 从原始搜索结果中抽取结构化事实
  - 生成标准化研究简报（所有专家共享）
  - 标注来源可信度和信息缺口

信息源优先级：
  L1 - 一手披露（巨潮公告、年报、问询函）
  L2 - 高质量二手（东方财富新闻、券商研报摘要）
  L3 - 通用网页（DuckDuckGo/Serper）
"""
import logging
import json
import time
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)


# ── 研究任务类型 ─────────────────────────────────────────────────
RESEARCH_TASKS = {
    'business_overview': {
        'label': '业务概览',
        'description': '主营业务、收入结构、主要产品/服务、商业模式',
        'search_templates': [
            '{company_name} 主营业务 收入结构',
            '{company_name} 产品 服务 业务板块',
            '{company_name} 商业模式 盈利来源',
        ],
        'announcement_categories': ['annual_report'],
        'extraction_prompt': (
            '从以下信息中提取公司的业务概览：\n'
            '1. 主营业务是什么？靠什么赚钱？\n'
            '2. 收入结构（各业务板块占比）\n'
            '3. 主要产品/服务及其在行业中的地位\n'
            '4. 商业模式的核心（轻资产/重资产，平台/产品，to B/to C）'
        ),
    },
    'competition': {
        'label': '竞争格局',
        'description': '竞争对手、市场地位、行业壁垒、可比公司',
        'search_templates': [
            '{company_name} 竞争格局 市场份额 行业地位',
            '{company_name} 竞争对手 同行对比',
            '{industry} 行业壁垒 龙头 格局',
        ],
        'announcement_categories': [],
        'extraction_prompt': (
            '从以下信息中提取竞争格局：\n'
            '1. 公司在行业中的位置（龙头/二线/边缘）\n'
            '2. 主要竞争对手是谁\n'
            '3. 竞争优势/劣势来源（品牌、技术、规模、渠道、成本）\n'
            '4. 行业进入壁垒高低'
        ),
    },
    'governance': {
        'label': '治理与股东',
        'description': '控股股东、管理层、资本配置、治理争议',
        'search_templates': [
            '{company_name} 控股股东 实际控制人',
            '{company_name} 管理层 高管 薪酬 激励',
            '{company_name} 分红 回购 资本配置',
            '{company_name} 治理 关联交易 违规',
        ],
        'announcement_categories': ['governance', 'exchange_letter'],
        'extraction_prompt': (
            '从以下信息中提取治理与股东结构：\n'
            '1. 控股股东/实际控制人是谁？背景？\n'
            '2. 管理层风格（激进/保守/平衡）\n'
            '3. 资本配置倾向（并购扩张/分红回购/研发投入）\n'
            '4. 是否存在治理争议（关联交易、违规、问询函）'
        ),
    },
    'strategy_and_risks': {
        'label': '战略与风险',
        'description': '近期战略、转型重点、关键风险、并购动向',
        'search_templates': [
            '{company_name} 发展战略 转型 新业务',
            '{company_name} 并购 重大投资 产能扩张',
            '{company_name} 风险 挑战 问题',
        ],
        'announcement_categories': [],
        'extraction_prompt': (
            '从以下信息中提取战略方向与关键风险：\n'
            '1. 近1-2年主要战略方向是什么？\n'
            '2. 是否有重大业务调整/并购/剥离\n'
            '3. 管理层对外表述的核心关切\n'
            '4. 当前最需关注的2-3个风险点'
        ),
    },
    'operating_kpis': {
        'label': '经营指标',
        'description': '行业特定KPI（保险：NBV/EV，银行：NIM/不良率，制造：产能利用率等）',
        'search_templates': [
            '{company_name} 经营数据 KPI 关键指标',
            '{company_name} {industry_kpi_keyword}',
        ],
        'announcement_categories': ['quarterly', 'semi_annual'],
        'extraction_prompt': (
            '从以下信息中提取关键经营指标（KPI）：\n'
            '1. 该公司所在行业最重要的经营指标是哪些？\n'
            '2. 这些指标近期的趋势如何？\n'
            '3. 与同行比处于什么水平？\n'
            '（如保险看NBV/EV/代理人数，银行看NIM/不良率/拨备，制造看产能利用率/ASP/订单等）'
        ),
    },
    'recent_events': {
        'label': '近期事件',
        'description': '最近半年的重要公告、新闻、市场事件',
        'search_templates': [
            '{company_name} 最新 公告 事件',
            '{company_name} 近期 新闻 动态',
        ],
        'announcement_categories': [],
        'extraction_prompt': (
            '从以下信息中提取近期重要事件：\n'
            '1. 最近半年有哪些重大事件（业绩、并购、政策、诉讼等）？\n'
            '2. 这些事件对公司基本面的影响是什么？\n'
            '3. 市场对这些事件的反应和关注点'
        ),
    },
}

# 行业特定 KPI 关键词
INDUSTRY_KPI_KEYWORDS = {
    '保险': 'NBV EV 新业务价值 内含价值 代理人 保费',
    '银行': 'NIM 净息差 不良率 拨备覆盖 贷款',
    '证券': '经纪收入 投行收入 自营收益 资管规模',
    '地产': '销售额 土地储备 回款率 去化率',
    '制造': '产能利用率 ASP 订单 开工率',
    '医药': '研发管线 临床进展 获批产品 集采',
    '科技': '用户数 ARPU 研发费用率 续费率',
    '消费': '同店增长 渠道数 市占率 提价',
    '新能源': '装机量 出货量 产能 技术路线',
    '综合金融': 'NBV EV 净息差 不良率 投资收益率 综合成本率',
}


# ── 研究简报格式 ─────────────────────────────────────────────────

def _empty_brief(task_type: str) -> Dict[str, Any]:
    """空研究简报"""
    task_info = RESEARCH_TASKS.get(task_type, {})
    return {
        'task_type': task_type,
        'label': task_info.get('label', task_type),
        'answer_summary': [],
        'supporting_facts': [],
        'unknowns': [f'未能获取{task_info.get("label", task_type)}相关信息'],
        'source_quality': 'none',
        'raw_result_count': 0,
    }


# ── 研究员 Agent 主类 ────────────────────────────────────────────

class ResearchAgent:
    """
    研究员 Agent：负责信息采集、整理、结构化。

    与投资专家（Buffett/Munger/...）完全分离。
    投资专家只消费研究简报，不直接搜索。
    """

    def __init__(self, llm_client=None, search_api=None):
        """
        Args:
            llm_client: LLM 客户端（用于从搜索结果中抽取结构化事实）
            search_api: UnifiedSearchAPI 实例（多源搜索）
        """
        self.llm_client = llm_client
        self.search_api = search_api
        self._init_search_api()

    def _init_search_api(self):
        """延迟初始化搜索 API"""
        if self.search_api is not None:
            return
        try:
            from search_tool import get_search_api
            self.search_api = get_search_api()
        except Exception:
            logger.warning("ResearchAgent: search API not available")

    # ── 公开接口 ──────────────────────────────────────────────

    def build_full_research_brief(
        self,
        code: str,
        company_name: str,
        industry: str,
        task_types: List[str] = None,
    ) -> Dict[str, Any]:
        """
        构建完整研究简报（Phase 0.5：在专家分析前执行）。

        默认执行所有研究任务，生成一份所有专家共享的研究简报。

        Args:
            code: 股票代码（如 'sh.601318'）
            company_name: 公司名称
            industry: 行业
            task_types: 指定执行哪些研究任务（None=全部）

        Returns:
            完整研究简报字典
        """
        if task_types is None:
            task_types = list(RESEARCH_TASKS.keys())

        # 提取纯数字股票代码（用于 cninfo 查询）
        numeric_code = code.replace('sh.', '').replace('sz.', '')

        # 行业 KPI 关键词
        industry_kpi = self._get_industry_kpi_keyword(industry)

        logger.info(f"[ResearchAgent] Building full brief for {company_name} ({code}), "
                    f"tasks: {task_types}")

        briefs: Dict[str, Dict] = {}
        all_raw_results: List[Dict] = []

        for task_type in task_types:
            task_info = RESEARCH_TASKS.get(task_type)
            if not task_info:
                continue

            t0 = time.time()
            raw_results = self._collect_raw_results(
                task_type, task_info, numeric_code, company_name, industry, industry_kpi,
            )
            all_raw_results.extend(raw_results)

            brief = self._synthesize_brief(task_type, task_info, raw_results, company_name)
            elapsed = time.time() - t0

            briefs[task_type] = brief
            logger.info(
                f"  [{task_type}] {len(raw_results)} raw results → "
                f"{len(brief.get('supporting_facts', []))} facts, "
                f"{len(brief.get('unknowns', []))} unknowns ({elapsed:.1f}s)"
            )

        # 汇总
        full_brief = {
            'company_name': company_name,
            'code': code,
            'industry': industry,
            'task_briefs': briefs,
            'total_raw_results': len(all_raw_results),
            'source_distribution': self._count_source_levels(all_raw_results),
            'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
        }

        logger.info(
            f"[ResearchAgent] Full brief complete: "
            f"{len(briefs)} tasks, {len(all_raw_results)} total results, "
            f"sources: {full_brief['source_distribution']}"
        )

        return full_brief

    def fulfill_brief_gaps(
        self,
        full_brief: Dict[str, Any],
        code: str,
        company_name: str,
        industry: str,
        deep_fetcher=None,
    ) -> Dict[str, Any]:
        """
        Phase 0.6: 针对研究简报中的 ⚠️ 缺口 执行定向补充搜索。

        策略（v3 — 增加年报PDF兜底）：
          1. 提取每个 task_brief 中的 unknowns
          2. 用 LLM 将冗长缺口描述压缩为 2-4 关键词
          3. 按缺口类型路由到不同搜索策略：
             - 财务数据缺口 → CNINFO 年报公告 + 东方财富
             - 竞争/行业缺口 → DuckDuckGo 行业报告
             - 治理/股东缺口 → CNINFO 治理公告 + 东方财富
          4. 过滤无关结果（治理类噪音）后再用 LLM 提取
          5. ★ 网搜失败时，从年报PDF提取相关段落，用LLM回答（L0兜底）
          6. 只在 LLM 确认找到新信息时才合并回 brief

        Args:
            deep_fetcher: DeepDataFetcher 实例（可选，用于年报PDF兜底）

        Returns:
            {'filled_count': int, 'supplements': [...], 'supplement_text': str}
        """
        numeric_code = code.replace('sh.', '').replace('sz.', '')
        supplements = []
        total_new_facts = 0

        task_briefs = full_brief.get('task_briefs', {})
        for task_type, brief in task_briefs.items():
            unknowns = brief.get('unknowns', [])
            if not unknowns:
                continue

            for unknown in unknowns[:2]:
                gap_text = str(unknown).strip()
                if len(gap_text) < 8:
                    continue

                # ── 策略A: 定向网搜（按缺口类型路由）──────────
                raw_results = self._search_for_gap(
                    gap_text, task_type, numeric_code, company_name, industry,
                )

                # 过滤治理/程序性噪音
                raw_results = self._filter_noise(raw_results, gap_text)

                answer = None
                if raw_results:
                    # LLM 提取（带严格判断指令）
                    answer = self._extract_gap_answer(gap_text, raw_results, company_name)
                    actually_found = answer.get('actually_found', False)
                    summaries = answer.get('answer_summary', [])
                    if not (actually_found and summaries and any(len(s) > 10 for s in summaries)):
                        answer = None  # 网搜未找到有效信息

                # ── 策略B: 年报PDF兜底（L0最高权威）──────────
                if answer is None and deep_fetcher is not None:
                    pdf_answer = self._answer_from_pdf(
                        gap_text, deep_fetcher, company_name, task_type,
                    )
                    if pdf_answer:
                        answer = pdf_answer

                # ── 合并结果 ──────────────────────────────
                if answer:
                    summaries = answer.get('answer_summary', [])
                    if summaries and any(len(s) > 10 for s in summaries):
                        supplement = {
                            'task_type': task_type,
                            'gap': gap_text[:100],
                            'answer_summary': summaries,
                            'supporting_facts': answer.get('supporting_facts', []),
                            'source_quality': answer.get('source_quality', 'low'),
                        }
                        supplements.append(supplement)
                        total_new_facts += len(answer.get('supporting_facts', []))

                        # 合并回原 brief
                        existing_summaries = brief.get('answer_summary', [])
                        for s in summaries[:2]:
                            if s not in existing_summaries:
                                existing_summaries.append(f"[补充] {s}")
                        brief['answer_summary'] = existing_summaries

                        remaining = [u for u in brief.get('unknowns', [])
                                     if str(u).strip() != gap_text]
                        brief['unknowns'] = remaining

                        logger.info(
                            f"[GapSearch] ✓ Filled gap for {task_type}: "
                            f"{gap_text[:50]}... → {len(summaries)} answers"
                        )
                        continue

                logger.info(
                    f"[GapSearch] ✗ No new info for {task_type}: {gap_text[:50]}"
                )

        # 格式化补充报告
        supplement_text = ''
        if supplements:
            lines = ['## 研究简报缺口补充（Phase 0.6 定向追搜）', '']
            for s in supplements:
                label = RESEARCH_TASKS.get(s['task_type'], {}).get('label', s['task_type'])
                lines.append(f"### {label}")
                lines.append(f"**原缺口**: {s['gap']}")
                for ans in s['answer_summary'][:3]:
                    lines.append(f"  - {ans}")
                lines.append(f"  来源质量: {s['source_quality']}")
                lines.append('')
            supplement_text = '\n'.join(lines)

        logger.info(
            f"[GapSearch] Phase 0.6 done: {len(supplements)} gaps filled, "
            f"{total_new_facts} new facts"
        )
        return {
            'filled_count': len(supplements),
            'supplements': supplements,
            'supplement_text': supplement_text,
        }

    # ── 年报PDF兜底回答 ─────────────────────────────────────────

    def _answer_from_pdf(
        self,
        gap_text: str,
        deep_fetcher,
        company_name: str,
        task_type: str,
    ) -> Optional[Dict[str, Any]]:
        """
        从年报PDF中提取相关段落，用LLM回答缺口问题。
        这是最后的兜底策略（L0 — 一手年报原文）。
        """
        if self.llm_client is None:
            return None

        try:
            chunks = deep_fetcher.extract_relevant_chunks(gap_text, max_chunks=5)
            if not chunks or len(chunks) < 50:
                logger.info(f"[GapSearch-PDF] No relevant PDF chunks for: {gap_text[:40]}")
                return None

            prompt = f"""你是研究员助理。请从以下年报原文段落中，提取与缺口问题直接相关的信息。

【缺口问题】{gap_text}

【年报原文段落】
{chunks}

重要规则：
1. 只提取年报中明确写出的事实，不要推测或编造
2. 如果段落中确实包含回答缺口问题的信息，设 actually_found=true
3. 如果段落与缺口问题无关或信息不足，设 actually_found=false
4. 数字、比例、金额等定量信息优先提取

输出JSON：
{{
  "actually_found": true/false,
  "answer_summary": ["从年报中提取的要点1", "要点2"],
  "supporting_facts": [
    {{"fact": "具体事实", "source": "年报原文", "source_level": "L0", "confidence": "high"}}
  ],
  "source_quality": "high"
}}"""

            original_model = None
            if hasattr(self.llm_client, 'model_name'):
                original_model = self.llm_client.model_name
                self.llm_client.model_name = 'deepseek-chat'

            try:
                raw = self.llm_client.call(prompt)
                result = self.llm_client.parse_json(raw)
                if result and result.get('actually_found'):
                    summaries = result.get('answer_summary', [])
                    # 标注来源为年报
                    result['answer_summary'] = [
                        f"[年报L0] {s}" for s in summaries
                    ]
                    logger.info(
                        f"[GapSearch-PDF] ✓ Found answer from annual report for {task_type}: "
                        f"{gap_text[:40]}... → {len(summaries)} answers"
                    )
                    return result
                else:
                    logger.info(f"[GapSearch-PDF] ✗ PDF no answer for: {gap_text[:40]}")
                    return None
            finally:
                if original_model and hasattr(self.llm_client, 'model_name'):
                    self.llm_client.model_name = original_model

        except Exception as e:
            logger.warning(f"[GapSearch-PDF] Failed: {e}")
            return None

    # ── 缺口搜索引擎 ──────────────────────────────────────────

    # 缺口类型 → 搜索策略路由
    _GAP_TYPE_MAP = {
        'business_overview':    'financial',   # 收入/产品 → 年报
        'earnings_and_drivers': 'financial',
        'operating_kpi':        'financial',
        'competition':          'industry',    # 竞争/行业 → 行业报告
        'governance':           'governance',  # 治理/股东 → 治理公告
        'strategy_and_risk':    'mixed',       # 战略/风险 → 混合
        'recent_events':        'news',        # 近期事件 → 新闻
    }

    def _search_for_gap(
        self,
        gap_text: str,
        task_type: str,
        numeric_code: str,
        company_name: str,
        industry: str,
    ) -> List[Dict]:
        """
        按缺口类型路由到不同搜索策略（不走 CNINFO 全文检索）。
        """
        if self.search_api is None:
            return []

        # 用 LLM 压缩缺口为搜索关键词
        keywords = self._gap_to_keywords(gap_text, company_name)
        gap_type = self._GAP_TYPE_MAP.get(task_type, 'mixed')
        raw_results = []

        # 策略 1: 财务数据缺口 → CNINFO 年报公告（不是全文搜索！）
        if gap_type in ('financial', 'mixed'):
            try:
                if hasattr(self.search_api, 'search_company_announcements'):
                    ann_results = self.search_api.search_company_announcements(
                        stock_code=numeric_code,
                        category='annual_report',
                        max_results=5,
                        company_name=company_name,
                    )
                    raw_results.extend(ann_results)
                    logger.info(
                        f"[GapSearch] CNINFO annual_report: {len(ann_results)} results"
                    )
            except Exception as e:
                logger.warning(f"[GapSearch] CNINFO annual_report failed: {e}")

        # 策略 2: 治理缺口 → CNINFO 治理公告
        if gap_type == 'governance':
            try:
                if hasattr(self.search_api, 'search_company_announcements'):
                    gov_results = self.search_api.search_company_announcements(
                        stock_code=numeric_code,
                        category='governance',
                        max_results=5,
                        company_name=company_name,
                    )
                    raw_results.extend(gov_results)
            except Exception as e:
                logger.warning(f"[GapSearch] CNINFO governance failed: {e}")

        # 策略 3: 东方财富新闻搜索（L2）— 用简短关键词
        if gap_type in ('news', 'mixed', 'industry', 'financial'):
            try:
                if hasattr(self.search_api, 'search_financial_news'):
                    news_q = f"{company_name} {keywords}"
                    news_results = self.search_api.search_financial_news(
                        news_q, max_results=5,
                    )
                    raw_results.extend(news_results)
                    logger.info(
                        f"[GapSearch] EastMoney '{news_q[:30]}': {len(news_results)}"
                    )
            except Exception as e:
                logger.warning(f"[GapSearch] EastMoney failed: {e}")

        # 策略 4: DuckDuckGo 通用搜索 — 用精炼的短查询
        short_queries = self._gap_to_targeted_queries(
            gap_text, company_name, industry, task_type, keywords,
        )
        for q in short_queries[:2]:
            try:
                duckduckgo = self.search_api.engines.get('duckduckgo') \
                    if hasattr(self.search_api, 'engines') else None
                if duckduckgo:
                    web_results = duckduckgo.search(q, max_results=5)
                    for r in web_results:
                        r.setdefault('source_level', 'L3')
                    raw_results.extend(web_results)
                    logger.info(
                        f"[GapSearch] DuckDuckGo '{q[:40]}': {len(web_results)}"
                    )
                else:
                    web_results = self.search_api.search(q, max_results=5)
                    raw_results.extend(web_results)
            except Exception as e:
                logger.warning(f"[GapSearch] DuckDuckGo '{q[:30]}' failed: {e}")

        return raw_results

    def _gap_to_keywords(self, gap_text: str, company_name: str) -> str:
        """
        用 LLM 将冗长缺口描述压缩为 2-4 个搜索关键词。
        无 LLM 时用规则提取。
        """
        if self.llm_client:
            try:
                prompt = (
                    f"将以下信息缺口描述压缩为 2-4 个最核心的中文搜索关键词（不含公司名，用空格分隔）。"
                    f"只输出关键词，不要解释。\n\n"
                    f"缺口: {gap_text[:200]}\n"
                    f"关键词:"
                )
                original_model = None
                if hasattr(self.llm_client, 'model_name'):
                    original_model = self.llm_client.model_name
                    self.llm_client.model_name = 'deepseek-chat'
                try:
                    raw = self.llm_client.call(prompt)
                    kw = raw.strip().replace('，', ' ').replace(',', ' ')
                    # 取前4个词
                    kw = ' '.join(kw.split()[:4])
                    if len(kw) > 3:
                        logger.info(f"[GapSearch] LLM keywords: '{gap_text[:30]}' → '{kw}'")
                        return kw
                finally:
                    if original_model and hasattr(self.llm_client, 'model_name'):
                        self.llm_client.model_name = original_model
            except Exception as e:
                logger.warning(f"[GapSearch] LLM keyword extraction failed: {e}")

        # 规则回退：提取名词性关键词
        import re
        # 去掉噪音短语
        text = gap_text
        for noise in ['搜索结果未覆盖', '需进一步调研', '在提供的搜索结果中', '搜索结果未提及',
                       '未明确说明', '无明确信息', '无直接描述', '缺乏', '未找到', '缺少',
                       '具体的', '详细的', '明确的', '确切的']:
            text = text.replace(noise, '')
        # 提取中文词组（2-6字）
        phrases = re.findall(r'[\u4e00-\u9fa5]{2,6}', text)
        # 去掉太通用的词
        stop_words = {'公司', '信息', '数据', '情况', '方面', '内容', '结果', '描述',
                       '直接', '是否', '来源', '细节', '问题', '相关', '领域'}
        keywords = [p for p in phrases if p not in stop_words and p != company_name]
        return ' '.join(keywords[:4])

    def _gap_to_targeted_queries(
        self,
        gap_text: str,
        company_name: str,
        industry: str,
        task_type: str,
        keywords: str = '',
    ) -> List[str]:
        """生成简短精准的搜索查询（每个不超过 30 字）"""
        queries = []
        kw = keywords or ''

        # 按 task_type 生成针对性查询
        if task_type in ('business_overview', 'earnings_and_drivers'):
            queries.append(f"{company_name} 年报 业务收入构成")
            if kw:
                queries.append(f"{company_name} {kw}")
            queries.append(f"{company_name} 主营业务 分产品收入")
        elif task_type == 'competition':
            queries.append(f"{company_name} {industry} 市场份额 排名")
            if kw:
                queries.append(f"{company_name} {kw}")
        elif task_type == 'governance':
            queries.append(f"{company_name} 实际控制人 股权结构")
            if kw:
                queries.append(f"{company_name} {kw}")
        elif task_type == 'operating_kpi':
            queries.append(f"{company_name} 产能利用率 产销量")
            if kw:
                queries.append(f"{company_name} {kw}")
        elif task_type == 'strategy_and_risk':
            queries.append(f"{company_name} 战略规划 业务调整")
            if kw:
                queries.append(f"{company_name} {kw}")
        elif task_type == 'recent_events':
            if kw:
                queries.append(f"{company_name} {kw}")
            queries.append(f"{company_name} 最新公告 重大事项")
        else:
            if kw:
                queries.append(f"{company_name} {kw}")
            queries.append(f"{company_name} 年报摘要")

        return queries[:3]

    def _filter_noise(self, results: List[Dict], gap_text: str) -> List[Dict]:
        """
        过滤与缺口无关的噪音结果（治理程序文件、股东会决议等）。
        """
        # 治理类噪音关键词（当缺口不是治理类时应过滤）
        governance_noise = ['股东大会决议', '董事会决议', '独立董事意见', '法律意见书',
                            '内部控制', '薪酬管理', '议事规则', '公司章程']
        # 如果缺口本身是治理类，不过滤
        is_governance_gap = any(kw in gap_text for kw in ['股东', '治理', '管理层', '董事', '控制人'])

        filtered = []
        for r in results:
            title = r.get('title', '') + r.get('snippet', '')
            # 如果不是治理类缺口，过滤治理噪音
            if not is_governance_gap:
                if any(noise in title for noise in governance_noise):
                    continue
            filtered.append(r)

        if len(filtered) < len(results):
            logger.info(
                f"[GapSearch] Filtered {len(results) - len(filtered)} noise results "
                f"({len(filtered)} remaining)"
            )
        return filtered

    def _extract_gap_answer(
        self, gap_text: str, raw_results: List[Dict], company_name: str,
    ) -> Dict[str, Any]:
        """
        从搜索结果中提取缺口答案（带严格判断：是否真的找到了新信息）。
        """
        if not raw_results:
            return {'answer_summary': [], 'actually_found': False, 'source_quality': 'none'}

        if self.llm_client is None:
            return self._extract_answer(gap_text, raw_results, company_name)

        sr_lines = []
        for i, r in enumerate(raw_results[:12], 1):
            title = r.get('title', '')
            snippet = r.get('snippet', '')
            level = r.get('source_level', 'L3')
            sr_lines.append(f"[{i}] [{level}] {title}: {snippet}")
        sr_text = "\n".join(sr_lines)

        prompt = f"""你是研究员助理。请判断以下搜索结果是否能回答关于{company_name}的缺口问题。

【缺口问题】{gap_text}

【搜索结果】
{sr_text}

重要：如果搜索结果中没有直接相关的新信息（只有公司治理文件、股东会决议等程序性文件），
请在 actually_found 中填 false。不要编造或推测。

输出JSON：
{{
  "actually_found": true/false,
  "answer_summary": ["要点1", "要点2"],
  "supporting_facts": [
    {{"fact": "具体事实", "source": "来源", "source_level": "L1/L2/L3", "confidence": "high/medium/low"}}
  ],
  "source_quality": "high/medium/low/none"
}}"""

        original_model = None
        if hasattr(self.llm_client, 'model_name'):
            original_model = self.llm_client.model_name
            self.llm_client.model_name = 'deepseek-chat'

        try:
            raw = self.llm_client.call(prompt)
            result = self.llm_client.parse_json(raw)
            if result and 'actually_found' in result:
                return result
            # 回退
            return self._extract_answer(gap_text, raw_results, company_name)
        except Exception as e:
            logger.warning(f"[GapSearch] LLM gap extraction failed: {e}")
            return self._extract_answer(gap_text, raw_results, company_name)
        finally:
            if original_model and hasattr(self.llm_client, 'model_name'):
                self.llm_client.model_name = original_model

    def fulfill_evidence_requests(
        self,
        requests_list: List[Dict[str, str]],
        code: str,
        company_name: str,
        industry: str,
    ) -> List[Dict[str, Any]]:
        """
        满足专家的信息请求（Phase 1.5：在初始分析后、辩论前/中执行）。

        Args:
            requests_list: 专家信息请求列表
                [{"expert_id": "buffett", "question": "管理层资本配置记录"}]
            code: 股票代码
            company_name: 公司名称
            industry: 行业

        Returns:
            研究回复列表
        """
        numeric_code = code.replace('sh.', '').replace('sz.', '')
        responses: List[Dict] = []

        for req in requests_list:
            expert_id = req.get('expert_id', '?')
            question = req.get('question', '')
            if not question:
                continue

            logger.info(f"[ResearchAgent] Fulfilling request from {expert_id}: {question[:60]}")

            # 多源搜索
            raw_results = self._search_for_question(question, numeric_code, company_name)

            # LLM 抽取
            response = self._extract_answer(question, raw_results, company_name)
            response['requested_by'] = expert_id
            response['original_question'] = question
            responses.append(response)

        logger.info(f"[ResearchAgent] Fulfilled {len(responses)}/{len(requests_list)} requests")
        return responses

    # ── 格式化输出 ────────────────────────────────────────────

    def format_brief_for_experts(self, full_brief: Dict[str, Any]) -> str:
        """
        将完整研究简报格式化为专家可消费的双层结构文本。

        第一层：已确认事实（优先用结构化/L1数据）
        第二层：待补充信息（需要搜索或附注追搜）
        """
        if not full_brief:
            return '（研究简报不可用）'

        company = full_brief.get('company_name', '?')
        src_dist = full_brief.get('source_distribution', {})
        lines = [
            f"【{company} 研究简报 — 共享事实底座】",
            f"信息来源: L1(一手披露)={src_dist.get('L1', 0)}条, "
            f"L2(财经媒体)={src_dist.get('L2', 0)}条, "
            f"L3(通用搜索)={src_dist.get('L3', 0)}条",
            "",
        ]

        # ── 第一层：已确认事实 ────────────────────────────────
        lines.append("# 第一层：已确认事实（结构化数据 + L1一手信息）")
        lines.append("")
        has_confirmed = False

        for task_type, brief in full_brief.get('task_briefs', {}).items():
            label = brief.get('label', task_type)
            quality = brief.get('source_quality', 'none')

            # 筛选高置信度事实（L1/L2 + high/medium confidence）
            facts = brief.get('supporting_facts', [])
            confirmed_facts = [
                f for f in facts
                if isinstance(f, dict) and (
                    f.get('source_level') in ('L1', 'L2')
                    or f.get('confidence') == 'high'
                )
            ]
            confirmed_summaries = [
                s for s in brief.get('answer_summary', [])
                if not s.startswith('[补充]')
            ]

            if confirmed_facts or (confirmed_summaries and quality in ('high', 'medium')):
                has_confirmed = True
                lines.append(f"## {label} [来源质量: {quality}]")
                for s in confirmed_summaries[:3]:
                    lines.append(f"  - {s}")
                if confirmed_facts:
                    lines.append(f"  **确认事实** ({len(confirmed_facts)}条):")
                    for f in confirmed_facts[:5]:
                        fact_text = f.get('fact', '')[:200]
                        src = f.get('source', '')
                        level = f.get('source_level', '')
                        src_tag = f" [{level}:{src}]" if src else ''
                        lines.append(f"    ✅ {fact_text}{src_tag}")
                lines.append("")

        if not has_confirmed:
            lines.append("（暂无高置信度确认事实）")
            lines.append("")

        # ── 第二层：待补充信息 ────────────────────────────────
        lines.append("# 第二层：待补充信息（需搜索/低置信度/存疑）")
        lines.append("")
        has_pending = False

        for task_type, brief in full_brief.get('task_briefs', {}).items():
            label = brief.get('label', task_type)
            quality = brief.get('source_quality', 'none')

            # 低置信度事实
            facts = brief.get('supporting_facts', [])
            pending_facts = [
                f for f in facts
                if isinstance(f, dict) and (
                    f.get('source_level') == 'L3'
                    or f.get('confidence') == 'low'
                )
            ]
            # 补充类摘要
            supplement_summaries = [
                s for s in brief.get('answer_summary', [])
                if s.startswith('[补充]')
            ]
            unknowns = brief.get('unknowns', [])

            if pending_facts or unknowns or supplement_summaries or quality in ('low', 'minimal', 'none'):
                has_pending = True
                lines.append(f"## {label} [来源质量: {quality}]")

                # 低置信度事实
                if pending_facts:
                    for f in pending_facts[:3]:
                        fact_text = f.get('fact', '')[:200]
                        src = f.get('source', '')
                        lines.append(f"  - ⚡ {fact_text} [{src}]")

                # 补充类摘要
                for s in supplement_summaries[:2]:
                    lines.append(f"  - {s}")

                # 无信息任务
                if not pending_facts and not supplement_summaries:
                    summaries = brief.get('answer_summary', [])
                    if summaries:
                        for s in summaries[:2]:
                            lines.append(f"  - {s}")
                    else:
                        lines.append("  （无信息）")

                # 信息缺口
                if unknowns:
                    lines.append(f"  ⚠️ 待补充: {'; '.join(str(u)[:80] for u in unknowns[:3])}")

                lines.append("")

        if not has_pending:
            lines.append("（无待补充信息）")
            lines.append("")

        return "\n".join(lines)

    def format_fulfilled_requests(self, responses: List[Dict]) -> str:
        """将信息请求回复格式化为文本"""
        if not responses:
            return ''

        lines = ["## 研究员补充调研结果"]
        for resp in responses:
            expert = resp.get('requested_by', '?')
            question = resp.get('original_question', '')
            lines.append(f"\n### 来自 {expert} 的问题: {question}")

            summaries = resp.get('answer_summary', [])
            if summaries:
                for s in summaries:
                    lines.append(f"  - {s}")

            facts = resp.get('supporting_facts', [])
            if facts:
                for f in facts[:3]:
                    fact_text = f.get('fact', '') if isinstance(f, dict) else str(f)
                    src = f.get('source', '') if isinstance(f, dict) else ''
                    lines.append(f"  • {fact_text[:150]} [{src}]")

            unknowns = resp.get('unknowns', [])
            if unknowns:
                lines.append(f"  ⚠️ 仍缺: {'; '.join(str(u)[:60] for u in unknowns[:2])}")

        return "\n".join(lines)

    # ── 内部方法 ──────────────────────────────────────────────

    def _collect_raw_results(
        self, task_type, task_info, numeric_code, company_name, industry, industry_kpi,
    ) -> List[Dict]:
        """按研究任务收集原始搜索结果"""
        if self.search_api is None:
            return []

        raw_results: List[Dict] = []

        # 1) L1: cninfo 公告（如果任务需要）
        ann_cats = task_info.get('announcement_categories', [])
        for cat in ann_cats:
            try:
                if hasattr(self.search_api, 'search_company_announcements'):
                    anns = self.search_api.search_company_announcements(
                        numeric_code, category=cat, max_results=5,
                        company_name=company_name,
                    )
                    raw_results.extend(anns)
                    time.sleep(0.3)
            except Exception as e:
                logger.warning(f"  L1 announcement fetch failed ({cat}): {e}")

        # 2) 多源搜索（L1+L2+L3 聚合）
        queries = task_info.get('search_templates', [])
        for template in queries:
            query = template.format(
                company_name=company_name,
                industry=industry,
                industry_kpi_keyword=industry_kpi,
            )
            try:
                if hasattr(self.search_api, 'multi_source_search'):
                    results = self.search_api.multi_source_search(
                        query, stock_code=numeric_code, max_per_source=2,
                    )
                    raw_results.extend(results)
                else:
                    results = self.search_api.search(query, max_results=3)
                    raw_results.extend(results)
                time.sleep(0.3)
            except Exception as e:
                logger.warning(f"  Search failed for '{query[:40]}': {e}")

        return raw_results

    def _synthesize_brief(
        self, task_type, task_info, raw_results, company_name,
    ) -> Dict[str, Any]:
        """用 LLM 从原始结果合成结构化研究简报"""
        if not raw_results:
            return _empty_brief(task_type)

        # 如果没有 LLM，做简单拼接
        if self.llm_client is None:
            return self._heuristic_brief(task_type, task_info, raw_results)

        # 格式化搜索结果供 LLM 消费
        sr_lines = []
        for i, r in enumerate(raw_results[:20], 1):
            title = r.get('title', '')
            snippet = r.get('snippet', '')
            level = r.get('source_level', 'L3')
            source = r.get('source', '')
            sr_lines.append(f"[{i}] [{level}|{source}] {title}\n    {snippet}")
        sr_text = "\n\n".join(sr_lines)

        extraction_prompt = task_info.get('extraction_prompt', '')

        prompt = f"""你是一位资深行业研究员助理。请根据以下搜索结果，为{company_name}提取结构化信息。

【研究任务】{task_info.get('label', task_type)} — {task_info.get('description', '')}

【提取要求】
{extraction_prompt}

【搜索结果】
{sr_text}

请输出JSON（严格遵守格式，不要编造搜索结果中没有的信息）：
{{
  "answer_summary": ["摘要1（一句话）", "摘要2", "摘要3"],
  "supporting_facts": [
    {{"fact": "具体事实", "source": "信息来源", "source_level": "L1/L2/L3", "confidence": "high/medium/low"}},
    {{"fact": "具体事实2", "source": "信息来源2", "source_level": "L1/L2/L3", "confidence": "high/medium/low"}}
  ],
  "unknowns": ["搜索结果中缺失但对分析重要的信息1", "缺失信息2"]
}}"""

        # 用 deepseek-chat 控制成本
        original_model = None
        if hasattr(self.llm_client, 'model_name'):
            original_model = self.llm_client.model_name
            self.llm_client.model_name = 'deepseek-chat'

        try:
            raw = self.llm_client.call(prompt)
            parsed = self.llm_client.parse_json(raw)

            if parsed and 'answer_summary' in parsed:
                parsed['task_type'] = task_type
                parsed['label'] = task_info.get('label', task_type)
                parsed['source_quality'] = self._assess_source_quality(raw_results)
                parsed['raw_result_count'] = len(raw_results)
                return parsed
            else:
                logger.warning(f"  LLM returned invalid brief for {task_type}")
                return self._heuristic_brief(task_type, task_info, raw_results)
        except Exception as e:
            logger.error(f"  LLM synthesis failed for {task_type}: {e}")
            return self._heuristic_brief(task_type, task_info, raw_results)
        finally:
            if original_model and hasattr(self.llm_client, 'model_name'):
                self.llm_client.model_name = original_model

    def _heuristic_brief(self, task_type, task_info, raw_results) -> Dict[str, Any]:
        """无 LLM 回退：从搜索结果直接拼接"""
        facts = []
        for r in raw_results[:8]:
            snippet = r.get('snippet', '')
            if snippet and len(snippet) > 20:
                facts.append({
                    'fact': snippet[:200],
                    'source': r.get('source', ''),
                    'source_level': r.get('source_level', 'L3'),
                    'confidence': 'low',
                })

        return {
            'task_type': task_type,
            'label': task_info.get('label', task_type),
            'answer_summary': [f.get('fact', '')[:100] for f in facts[:3]],
            'supporting_facts': facts,
            'unknowns': ['未使用LLM整理，信息为原始片段'],
            'source_quality': self._assess_source_quality(raw_results),
            'raw_result_count': len(raw_results),
        }

    def _search_for_question(
        self, question: str, numeric_code: str, company_name: str,
    ) -> List[Dict]:
        """为专家的具体问题执行多源搜索"""
        if self.search_api is None:
            return []

        raw_results = []

        # 先搜 cninfo（一手信息优先）
        try:
            if hasattr(self.search_api, 'multi_source_search'):
                results = self.search_api.multi_source_search(
                    f"{company_name} {question}",
                    stock_code=numeric_code,
                    max_per_source=3,
                )
                raw_results.extend(results)
        except Exception as e:
            logger.warning(f"Multi-source search failed for question: {e}")

        # 补充通用搜索
        if len(raw_results) < 3:
            try:
                results = self.search_api.search(f"{company_name} {question}", max_results=5)
                raw_results.extend(results)
            except Exception:
                pass

        return raw_results

    def _extract_answer(
        self, question: str, raw_results: List[Dict], company_name: str,
    ) -> Dict[str, Any]:
        """从搜索结果中抽取问题的答案"""
        if not raw_results:
            return {
                'answer_summary': [],
                'supporting_facts': [],
                'unknowns': [f'未找到关于"{question}"的相关信息'],
                'source_quality': 'none',
            }

        if self.llm_client is None:
            # 无 LLM 回退
            facts = []
            for r in raw_results[:5]:
                snippet = r.get('snippet', '')
                if snippet:
                    facts.append({
                        'fact': snippet[:200],
                        'source': r.get('source', ''),
                        'source_level': r.get('source_level', 'L3'),
                        'confidence': 'low',
                    })
            return {
                'answer_summary': [f.get('fact', '')[:100] for f in facts[:2]],
                'supporting_facts': facts,
                'unknowns': ['未使用LLM整理'],
                'source_quality': self._assess_source_quality(raw_results),
            }

        # LLM 抽取
        sr_lines = []
        for i, r in enumerate(raw_results[:15], 1):
            title = r.get('title', '')
            snippet = r.get('snippet', '')
            level = r.get('source_level', 'L3')
            sr_lines.append(f"[{i}] [{level}] {title}: {snippet}")
        sr_text = "\n".join(sr_lines)

        prompt = f"""你是研究员助理。请回答关于{company_name}的以下问题：

【问题】{question}

【搜索结果】
{sr_text}

输出JSON：
{{
  "answer_summary": ["回答摘要1", "回答摘要2"],
  "supporting_facts": [
    {{"fact": "事实", "source": "来源", "source_level": "L1/L2/L3", "confidence": "high/medium/low"}}
  ],
  "unknowns": ["仍缺信息1"]
}}"""

        original_model = None
        if hasattr(self.llm_client, 'model_name'):
            original_model = self.llm_client.model_name
            self.llm_client.model_name = 'deepseek-chat'

        try:
            raw = self.llm_client.call(prompt)
            parsed = self.llm_client.parse_json(raw)
            if parsed and 'answer_summary' in parsed:
                parsed['source_quality'] = self._assess_source_quality(raw_results)
                return parsed
        except Exception as e:
            logger.error(f"LLM extraction failed: {e}")
        finally:
            if original_model and hasattr(self.llm_client, 'model_name'):
                self.llm_client.model_name = original_model

        return {
            'answer_summary': [],
            'supporting_facts': [],
            'unknowns': [f'LLM抽取失败'],
            'source_quality': 'low',
        }

    # ── 工具方法 ──────────────────────────────────────────────

    def _get_industry_kpi_keyword(self, industry: str) -> str:
        """根据行业获取 KPI 搜索关键词"""
        for key, val in INDUSTRY_KPI_KEYWORDS.items():
            if key in industry:
                return val
        return '经营指标 KPI 运营数据'

    @staticmethod
    def _assess_source_quality(raw_results: List[Dict]) -> str:
        """评估搜索结果整体来源质量"""
        if not raw_results:
            return 'none'
        l1 = sum(1 for r in raw_results if r.get('source_level') == 'L1')
        l2 = sum(1 for r in raw_results if r.get('source_level') == 'L2')
        total = len(raw_results)
        if l1 >= 3:
            return 'high'
        elif l1 >= 1 or l2 >= 3:
            return 'medium'
        elif l2 >= 1:
            return 'low'
        else:
            return 'minimal'

    @staticmethod
    def _count_source_levels(raw_results: List[Dict]) -> Dict[str, int]:
        """统计来源分布"""
        counts = {'L1': 0, 'L2': 0, 'L3': 0}
        for r in raw_results:
            level = r.get('source_level', 'L3')
            counts[level] = counts.get(level, 0) + 1
        return counts
