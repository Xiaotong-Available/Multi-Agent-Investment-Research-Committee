"""
深度数据源模块 — 结构化数据获取（解决搜索引擎搜不到的缺口）

三层数据源：
  L0 - AKShare（东方财富F10结构化数据，免费无需key）
       → 主营业务构成、十大股东、管理层、公司简介、财务指标
  L0 - Tushare Pro（已有token）
       → fina_mainbz(主营构成)、top10_holders(股东)、stk_managers(管理层)
  L1 - CNINFO 年报PDF下载 + pdfplumber 解析 + LLM 结构化
       → 深度兜底，适合获取KPI、业绩承诺等非标数据

用法：
    fetcher = DeepDataFetcher(code='sz.000973', company_name='佛塑科技')
    profile = fetcher.fetch_full_profile()
    # profile = {
    #     'revenue_segments': [...],
    #     'top_shareholders': [...],
    #     'management': [...],
    #     'company_intro': '...',
    #     'financial_highlights': {...},
    #     'annual_report_text': '...',  # PDF提取
    # }
"""
import os
import re
import logging
import time
import json
import hashlib
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime

import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)

# ── 缓存目录 ────────────────────────────────────────────
DEEP_CACHE_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'data_cache', 'deep'
)
os.makedirs(DEEP_CACHE_DIR, exist_ok=True)

PDF_CACHE_DIR = os.path.join(DEEP_CACHE_DIR, 'pdf')
os.makedirs(PDF_CACHE_DIR, exist_ok=True)


# ══════════════════════════════════════════════════════════
# AKShare 数据源
# ══════════════════════════════════════════════════════════

class AKShareSource:
    """
    东方财富 F10 结构化数据（通过 AKShare）。
    免费，无需 API key。
    """

    def __init__(self, stock_code: str, company_name: str = ''):
        self.numeric = stock_code.replace('sz.', '').replace('sh.', '')
        # stock_zygc_em 需要 'SZ000973' / 'SH601991' 格式
        prefix = 'SZ' if stock_code.startswith('sz.') or self.numeric.startswith(('0', '3')) else 'SH'
        self.symbol_prefixed = f"{prefix}{self.numeric}"
        self.company_name = company_name
        self._ak = None
        self._init_ak()

    def _init_ak(self):
        try:
            import akshare as ak
            self._ak = ak
        except ImportError:
            logger.warning("akshare not installed. Install: pip install akshare")

    def fetch_revenue_segments(self) -> List[Dict]:
        """获取主营业务构成（按产品/行业分拆收入）"""
        if self._ak is None:
            return []
        try:
            # 东方财富-主营业务构成 (stock_zygc_em 需要 'SZ000973' 格式)
            df = self._ak.stock_zygc_em(symbol=self.symbol_prefixed)
            if df is None or df.empty:
                return []
            # 取最近一期
            if '报告日期' in df.columns:
                latest_date = df['报告日期'].max()
                df = df[df['报告日期'] == latest_date]
            # 优先取"按产品分类"
            if '分类类型' in df.columns:
                prod_df = df[df['分类类型'] == '按产品分类']
                if not prod_df.empty:
                    df = prod_df
                else:
                    ind_df = df[df['分类类型'] == '按行业分类']
                    if not ind_df.empty:
                        df = ind_df

            segments = []
            for _, row in df.iterrows():
                rev_pct = row.get('收入比例')
                gm = row.get('毛利率')
                seg = {
                    'segment': str(row.get('主营构成', '')),
                    'revenue': float(row['主营收入']) if pd.notna(row.get('主营收入')) else None,
                    'cost': float(row['主营成本']) if pd.notna(row.get('主营成本')) else None,
                    'gross_margin': float(gm) * 100 if pd.notna(gm) else None,
                    'revenue_pct': float(rev_pct) * 100 if pd.notna(rev_pct) else None,
                }
                segments.append(seg)

            logger.info(f"[AKShare] Revenue segments for {self.symbol_prefixed}: {len(segments)} items")
            return segments
        except Exception as e:
            logger.warning(f"[AKShare] Revenue segments failed for {self.symbol_prefixed}: {e}")
            return []

    def fetch_top_shareholders(self) -> List[Dict]:
        """获取十大股东（使用 stock_main_stock_holder）"""
        if self._ak is None:
            return []
        try:
            df = self._ak.stock_main_stock_holder(stock=self.numeric)
            if df is None or df.empty:
                return []

            # 取最近一期
            if '截至日期' in df.columns:
                latest = df['截至日期'].max()
                df = df[df['截至日期'] == latest]

            holders = []
            for _, row in df.iterrows():
                holder = {
                    'name': str(row.get('股东名称', '')),
                    'shares': float(row['持股数量']) if pd.notna(row.get('持股数量')) else None,
                    'pct': float(row['持股比例']) if pd.notna(row.get('持股比例')) else None,
                    'nature': str(row.get('股本性质', '')),
                }
                holders.append(holder)

            logger.info(f"[AKShare] Top shareholders for {self.numeric}: {len(holders)}")
            return holders
        except Exception as e:
            logger.warning(f"[AKShare] Top shareholders failed for {self.numeric}: {e}")
            return []

    def fetch_company_profile(self) -> Dict[str, Any]:
        """获取公司简介（F10）"""
        if self._ak is None:
            return {}
        try:
            df = self._ak.stock_individual_info_em(symbol=self.numeric)
            if df is None or df.empty:
                return {}
            # 转为 dict
            profile = {}
            for _, row in df.iterrows():
                key = str(row.iloc[0]).strip()
                val = str(row.iloc[1]).strip() if len(row) > 1 else ''
                profile[key] = val

            logger.info(f"[AKShare] Company profile for {self.numeric}: {len(profile)} fields")
            return profile
        except Exception as e:
            logger.warning(f"[AKShare] Company profile failed for {self.numeric}: {e}")
            return {}

    def fetch_management(self) -> List[Dict]:
        """获取管理层信息（AKShare 无可用的个股管理层API，返回空由Tushare补充）"""
        return []

    def fetch_financial_summary(self) -> Dict[str, Any]:
        """获取关键财务指标摘要"""
        if self._ak is None:
            return {}
        try:
            df = self._ak.stock_financial_abstract_ths(symbol=self.numeric)
            if df is None or df.empty:
                return {}

            # 取最近几期
            result = {}
            for _, row in df.iterrows():
                item = str(row.iloc[0]) if len(row) > 0 else ''
                vals = [str(row.iloc[i]) for i in range(1, min(len(row), 5))]
                result[item] = vals

            logger.info(f"[AKShare] Financial summary for {self.numeric}: {len(result)} items")
            return result
        except Exception as e:
            logger.warning(f"[AKShare] Financial summary failed for {self.numeric}: {e}")
            return {}


# ══════════════════════════════════════════════════════════
# Tushare Pro 扩展数据源
# ══════════════════════════════════════════════════════════

class TushareDeepSource:
    """
    Tushare Pro 结构化数据（项目已有 token）。
    提供主营构成、股东、管理层等标准化数据。
    """

    def __init__(self, stock_code: str, company_name: str = ''):
        # Tushare 用代码如 '000973.SZ'
        numeric = stock_code.replace('sz.', '').replace('sh.', '')
        suffix = 'SZ' if stock_code.startswith('sz.') or numeric.startswith(('0', '3')) else 'SH'
        self.ts_code = f"{numeric}.{suffix}"
        self.company_name = company_name
        self._pro = None
        self._init_tushare()

    def _init_tushare(self):
        try:
            import tushare as ts
            from data_tushare import TUSHARE_TOKEN
            self._pro = ts.pro_api(TUSHARE_TOKEN)
        except Exception as e:
            logger.warning(f"Tushare init failed: {e}")

    def fetch_revenue_segments(self, period: str = '') -> List[Dict]:
        """获取主营业务构成 (fina_mainbz)"""
        if self._pro is None:
            return []
        try:
            if not period:
                # 猜测最近年报期
                now = datetime.now()
                year = now.year - 1 if now.month < 5 else now.year
                period = f"{year}1231"

            df = self._pro.fina_mainbz(ts_code=self.ts_code, period=period, type='P')
            if df is None or df.empty:
                # 尝试按行业分
                df = self._pro.fina_mainbz(ts_code=self.ts_code, period=period, type='I')
            if df is None or df.empty:
                return []

            segments = []
            for _, row in df.iterrows():
                seg = {
                    'segment': str(row.get('bz_item', '')),
                    'revenue': float(row['bz_sales']) if pd.notna(row.get('bz_sales')) else None,
                    'cost': float(row['bz_cost']) if pd.notna(row.get('bz_cost')) else None,
                    'gross_margin': float(row['bz_profit']) / float(row['bz_sales']) * 100
                        if pd.notna(row.get('bz_profit')) and pd.notna(row.get('bz_sales'))
                           and float(row.get('bz_sales', 0)) > 0 else None,
                }
                segments.append(seg)

            logger.info(f"[Tushare] Revenue segments for {self.ts_code}: {len(segments)} items")
            return segments
        except Exception as e:
            logger.warning(f"[Tushare] Revenue segments failed: {e}")
            return []

    def fetch_top_holders(self) -> List[Dict]:
        """获取十大股东 (top10_holders)"""
        if self._pro is None:
            return []
        try:
            df = self._pro.top10_holders(ts_code=self.ts_code)
            if df is None or df.empty:
                return []

            # 取最近一期
            if 'end_date' in df.columns:
                latest = df['end_date'].max()
                df = df[df['end_date'] == latest]

            holders = []
            for _, row in df.iterrows():
                holder = {
                    'name': str(row.get('holder_name', '')),
                    'pct': float(row['hold_ratio']) if pd.notna(row.get('hold_ratio')) else None,
                    'shares': float(row['hold_amount']) if pd.notna(row.get('hold_amount')) else None,
                }
                holders.append(holder)

            logger.info(f"[Tushare] Top holders for {self.ts_code}: {len(holders)}")
            return holders
        except Exception as e:
            logger.warning(f"[Tushare] Top holders failed: {e}")
            return []

    def fetch_managers(self) -> List[Dict]:
        """获取管理层 (stk_managers)"""
        if self._pro is None:
            return []
        try:
            df = self._pro.stk_managers(ts_code=self.ts_code)
            if df is None or df.empty:
                return []

            mgmt = []
            seen = set()
            for _, row in df.iterrows():
                name = str(row.get('name', ''))
                if name in seen:
                    continue
                seen.add(name)
                person = {
                    'name': name,
                    'position': str(row.get('title', '')),
                    'gender': str(row.get('gender', '')),
                    'education': str(row.get('edu', '')),
                    'resume': str(row.get('resume', ''))[:200],
                }
                mgmt.append(person)

            logger.info(f"[Tushare] Managers for {self.ts_code}: {len(mgmt)}")
            return mgmt[:20]
        except Exception as e:
            logger.warning(f"[Tushare] Managers failed: {e}")
            return []


# ══════════════════════════════════════════════════════════
# CNINFO 年报 PDF 下载 + 解析
# ══════════════════════════════════════════════════════════

class CninfoPDFSource:
    """
    巨潮资讯网年报 PDF 下载 → pdfplumber 文本提取 → 缓存。
    """

    def __init__(self, stock_code: str, company_name: str = ''):
        self.numeric_code = stock_code.replace('sz.', '').replace('sh.', '')
        self.company_name = company_name
        self._session = None

    def _get_session(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
            self._session.headers.update({
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
                'Accept': 'application/json',
            })
        return self._session

    def fetch_annual_report_text(self, year: int = 0, max_pages: int = 30) -> str:
        """
        下载最近年报 PDF 并提取关键页面文本。

        Args:
            year: 年报年份（0=自动推断最近一份）
            max_pages: 最多解析页数（年报通常200+页，只取前N页摘要部分）

        Returns:
            提取的文本内容
        """
        # 检查缓存
        cache_key = f"{self.numeric_code}_{year or 'latest'}"
        cache_path = os.path.join(PDF_CACHE_DIR, f"{cache_key}.txt")
        if os.path.exists(cache_path):
            age_hours = (time.time() - os.path.getmtime(cache_path)) / 3600
            if age_hours < 24 * 7:  # 7天缓存
                with open(cache_path, 'r', encoding='utf-8') as f:
                    text = f.read()
                logger.info(f"[CninfoPDF] Cache hit: {cache_key} ({len(text)} chars)")
                return text

        # 1. 从 CNINFO 搜索年报公告
        pdf_url = self._find_annual_report_url(year)
        if not pdf_url:
            logger.warning(f"[CninfoPDF] No annual report PDF found for {self.numeric_code}")
            return ''

        # 2. 下载 PDF
        pdf_path = os.path.join(PDF_CACHE_DIR, f"{cache_key}.pdf")
        if not self._download_pdf(pdf_url, pdf_path):
            return ''

        # 3. 提取文本
        text = self._extract_text(pdf_path, max_pages)

        # 4. 缓存
        if text:
            with open(cache_path, 'w', encoding='utf-8') as f:
                f.write(text)
            logger.info(f"[CninfoPDF] Extracted and cached: {cache_key} ({len(text)} chars)")

        return text

    def _find_annual_report_url(self, year: int = 0) -> str:
        """从 CNINFO 搜索年报 PDF URL"""
        try:
            from web_search import CninfoSearch
            cninfo = CninfoSearch()
            results = cninfo.search_announcements(
                stock_code=self.numeric_code,
                category='annual_report',
                max_results=5,
                company_name=self.company_name,
            )
            if not results:
                return ''

            # 找年报（排除摘要）
            for r in results:
                title = r.get('title', '')
                url = r.get('url', '')
                if '摘要' in title or '补充' in title or '更正' in title:
                    continue
                if '年度报告' in title or '年报' in title:
                    if year and str(year) not in title:
                        continue
                    logger.info(f"[CninfoPDF] Found: {title} → {url[:60]}")
                    return url

            # 回退：取第一个
            if results:
                return results[0].get('url', '')
            return ''
        except Exception as e:
            logger.warning(f"[CninfoPDF] Search failed: {e}")
            return ''

    def _download_pdf(self, url: str, save_path: str) -> bool:
        """下载 PDF 文件"""
        if os.path.exists(save_path):
            age_hours = (time.time() - os.path.getmtime(save_path)) / 3600
            if age_hours < 24 * 30:  # 30天缓存
                logger.info(f"[CninfoPDF] PDF cache hit: {save_path}")
                return True

        try:
            session = self._get_session()
            resp = session.get(url, timeout=60, stream=True)
            resp.raise_for_status()

            with open(save_path, 'wb') as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    f.write(chunk)

            size_mb = os.path.getsize(save_path) / 1024 / 1024
            logger.info(f"[CninfoPDF] Downloaded: {save_path} ({size_mb:.1f} MB)")
            return True
        except Exception as e:
            logger.warning(f"[CninfoPDF] Download failed: {e}")
            return False

    def _extract_text(self, pdf_path: str, max_pages: int = 30) -> str:
        """用 pdfplumber 提取 PDF 文本"""
        try:
            import pdfplumber

            texts = []
            with pdfplumber.open(pdf_path) as pdf:
                total = len(pdf.pages)
                pages_to_read = min(max_pages, total)
                logger.info(f"[CninfoPDF] Parsing {pages_to_read}/{total} pages")

                for i, page in enumerate(pdf.pages[:pages_to_read]):
                    text = page.extract_text()
                    if text:
                        texts.append(f"--- Page {i+1} ---\n{text}")

                    # 也提取表格
                    tables = page.extract_tables()
                    for t_idx, table in enumerate(tables):
                        if table:
                            table_text = self._format_table(table)
                            if table_text:
                                texts.append(f"[Table p{i+1}-{t_idx+1}]\n{table_text}")

            full_text = '\n\n'.join(texts)
            # 限制总长度（避免token爆炸）
            if len(full_text) > 50000:
                full_text = full_text[:50000] + '\n...(truncated)'

            return full_text
        except Exception as e:
            logger.warning(f"[CninfoPDF] Extract failed: {e}")
            return ''

    @staticmethod
    def _format_table(table: list) -> str:
        """格式化表格为文本"""
        if not table:
            return ''
        lines = []
        for row in table:
            if row:
                cells = [str(c or '').strip() for c in row]
                lines.append(' | '.join(cells))
        return '\n'.join(lines)


# ══════════════════════════════════════════════════════════
# 统一接口
# ══════════════════════════════════════════════════════════

class DeepDataFetcher:
    """
    统一深度数据获取接口。

    按优先级尝试多个数据源，合并结果。
    结果缓存到本地，避免重复请求。
    """

    def __init__(self, code: str, company_name: str = ''):
        self.code = code
        self.company_name = company_name
        self._akshare = AKShareSource(code, company_name)
        self._tushare = TushareDeepSource(code, company_name)
        self._cninfo_pdf = CninfoPDFSource(code, company_name)

    def fetch_full_profile(self) -> Dict[str, Any]:
        """
        获取完整的深度公司画像。

        Returns:
            {
                'revenue_segments': [...],
                'top_shareholders': [...],
                'management': [...],
                'company_intro': {...},
                'financial_summary': {...},
                'annual_report_text': '...',
                'data_sources': ['akshare', 'tushare', 'cninfo_pdf'],
            }
        """
        # 检查缓存
        cache_path = self._cache_path()
        cached = self._load_cache(cache_path)
        if cached:
            return cached

        result = {
            'revenue_segments': [],
            'top_shareholders': [],
            'management': [],
            'company_intro': {},
            'financial_summary': {},
            'annual_report_text': '',
            'data_sources': [],
        }

        # ── 1. 主营业务构成 ────────────────────────────
        segs = self._akshare.fetch_revenue_segments()
        if segs:
            result['revenue_segments'] = segs
            result['data_sources'].append('akshare:revenue')
        else:
            segs = self._tushare.fetch_revenue_segments()
            if segs:
                result['revenue_segments'] = segs
                result['data_sources'].append('tushare:revenue')

        # ── 2. 十大股东 ────────────────────────────────
        holders = self._akshare.fetch_top_shareholders()
        if holders:
            result['top_shareholders'] = holders
            result['data_sources'].append('akshare:shareholders')
        else:
            holders = self._tushare.fetch_top_holders()
            if holders:
                result['top_shareholders'] = holders
                result['data_sources'].append('tushare:shareholders')

        # ── 3. 公司简介 ────────────────────────────────
        profile = self._akshare.fetch_company_profile()
        if profile:
            result['company_intro'] = profile
            result['data_sources'].append('akshare:profile')

        # ── 4. 管理层 ─────────────────────────────────
        mgmt = self._akshare.fetch_management()
        if mgmt:
            result['management'] = mgmt
            result['data_sources'].append('akshare:management')
        else:
            mgmt = self._tushare.fetch_managers()
            if mgmt:
                result['management'] = mgmt
                result['data_sources'].append('tushare:management')

        # ── 5. 财务摘要 ────────────────────────────────
        fin = self._akshare.fetch_financial_summary()
        if fin:
            result['financial_summary'] = fin
            result['data_sources'].append('akshare:financial')

        # ── 6. 年报 PDF（始终下载，用于后续缺口回答）────
        try:
            pdf_text = self._cninfo_pdf.fetch_annual_report_text(max_pages=50)
            if pdf_text:
                result['annual_report_text'] = pdf_text
                result['data_sources'].append('cninfo_pdf')
                logger.info(f"[DeepData] Annual report PDF: {len(pdf_text)} chars extracted")
        except Exception as e:
            logger.warning(f"[DeepData] Annual report PDF fetch failed: {e}")

        # 保存缓存
        self._save_cache(cache_path, result)

        logger.info(
            f"[DeepData] Full profile for {self.code}: "
            f"segments={len(result['revenue_segments'])}, "
            f"holders={len(result['top_shareholders'])}, "
            f"mgmt={len(result['management'])}, "
            f"sources={result['data_sources']}"
        )
        return result

    def fetch_specific(self, data_type: str) -> Any:
        """
        获取特定类型的数据。

        Args:
            data_type: 'revenue_segments' | 'shareholders' | 'management' |
                       'company_intro' | 'financial_summary' | 'annual_report'
        """
        if data_type == 'revenue_segments':
            return self._akshare.fetch_revenue_segments() or self._tushare.fetch_revenue_segments()
        elif data_type == 'shareholders':
            return self._akshare.fetch_top_shareholders() or self._tushare.fetch_top_holders()
        elif data_type == 'management':
            return self._akshare.fetch_management() or self._tushare.fetch_managers()
        elif data_type == 'company_intro':
            return self._akshare.fetch_company_profile()
        elif data_type == 'financial_summary':
            return self._akshare.fetch_financial_summary()
        elif data_type == 'annual_report':
            return self._cninfo_pdf.fetch_annual_report_text()
        return None

    def extract_relevant_chunks(
        self, question: str, max_chunks: int = 5, chunk_chars: int = 1500,
    ) -> str:
        """
        从年报PDF文本中提取与问题相关的段落。

        使用关键词匹配 + 上下文窗口策略，返回最相关的文本块。

        Args:
            question: 缺口问题描述
            max_chunks: 最多返回几个文本块
            chunk_chars: 每个块的字符数

        Returns:
            拼接后的相关文本（供 LLM 阅读回答）
        """
        # 获取年报文本（优先从缓存）
        profile = self._load_cache(self._cache_path()) or {}
        pdf_text = profile.get('annual_report_text', '')
        if not pdf_text:
            # 尝试直接获取
            pdf_text = self._cninfo_pdf.fetch_annual_report_text(max_pages=50)
        if not pdf_text or len(pdf_text) < 100:
            return ''

        import re
        # 从问题中提取关键词
        stop = {'公司', '信息', '数据', '情况', '方面', '内容', '具体', '详细',
                '是否', '什么', '如何', '哪些', '以及', '包括', '等', '相关'}
        words = re.findall(r'[\u4e00-\u9fa5]{2,6}', question)
        keywords = [w for w in words if w not in stop][:8]

        if not keywords:
            return ''

        # 按段落分割（--- Page X --- 或双换行）
        paragraphs = re.split(r'(?:--- Page \d+ ---|\n\n+)', pdf_text)
        paragraphs = [p.strip() for p in paragraphs if len(p.strip()) > 30]

        # 对每个段落计算关键词命中得分
        scored = []
        for i, para in enumerate(paragraphs):
            hits = sum(1 for kw in keywords if kw in para)
            if hits > 0:
                scored.append((hits, i, para))

        # 按命中数降序排列
        scored.sort(key=lambda x: -x[0])

        # 取 top N 块，并包含上下文
        seen_indices = set()
        chunks = []
        for hits, idx, para in scored:
            if idx in seen_indices:
                continue
            # 取当前段落 + 前后各1段作为上下文
            context_parts = []
            for j in range(max(0, idx - 1), min(len(paragraphs), idx + 2)):
                if j not in seen_indices:
                    seen_indices.add(j)
                    text = paragraphs[j]
                    if len(text) > chunk_chars:
                        text = text[:chunk_chars] + '...'
                    context_parts.append(text)
            chunk = '\n'.join(context_parts)
            chunks.append(f"[年报段落 hits={hits}]\n{chunk}")

            if len(chunks) >= max_chunks:
                break

        result = '\n\n---\n\n'.join(chunks)
        total_len = len(result)
        # 限制总长度（避免token过多）
        if total_len > 8000:
            result = result[:8000] + '\n...(截断)'

        logger.info(
            f"[DeepData] PDF chunks for '{question[:30]}': "
            f"{len(chunks)} chunks, {len(keywords)} keywords matched, "
            f"{total_len} chars"
        )
        return result

    # ── 年报字段级抽取器（结构化财务数据）──────────────────

    # 两套匹配策略:
    #   A) 叙述体: "资产总额约3,335.27亿元" → 值=3335.27, 单位=亿(1e8)
    #   B) 表格体: "营业收入 121,255,419" 或 "营业收入 | 121,255,419"
    #      → 值=121255419, 单位=千元(报表默认单位)
    # 格式: (字段名, [(正则, 单位推断方法), ...])
    #   单位推断: 'auto'=从文本中找亿元/千元, 'kilo'=固定千元, 'raw'=原值

    _NARRATIVE_PATTERNS = [
        # ── 汇总段落提取（叙述体，带单位） ──
        ('total_assets',    r'资产总额约?([0-9,.]+)\s*亿元', 1e8),
        ('total_liabilities', r'负债总额约?(?:为)?([0-9,.]+)\s*亿元', 1e8),
        ('revenue_narrative', r'(?:实现)?(?:经营|营业)收入\n?约?([0-9,.]+)\s*亿元', 1e8),
        ('net_profit_narrative', r'(?:实现)?净利润约?([0-9,.]+)\s*亿元', 1e8),
        ('attr_net_profit',  r'归属于(?:母公司|上市公司).*?净利润.*?约?(?:为)?([0-9,.]+)\s*亿元', 1e8),
        ('asset_liability_ratio_text', r'资产负债率约?(?:为)?([0-9.]+)\s*%', 0.01),
        # ── 分红（叙述体） ──
        ('total_dividend',   r'(?:现金股利|分配现金红利)合计.*?约?([0-9,.]+)\s*千元', 1e3),
        ('total_dividend_wan', r'(?:现金股利|分配现金红利)合计.*?约?([0-9,.]+)\s*万元', 1e4),
        # ── 装机（行业特有） ──
        ('installed_capacity_mw', r'(?:装机容量|总装机|控股装机).*?约?([0-9,.]+)\s*万千瓦', 1e4),
        ('generation_kwh',  r'上网电量约?([0-9,.]+)\s*亿千瓦时', 1e8),
    ]

    _TABLE_PATTERNS = [
        # ── 表格体提取（单位=千元，年报标准格式） ──
        ('revenue',          r'营业收入[\s|]+([0-9,]+)', 1e3),
        ('operating_cost',   r'营业成本[\s|]+([0-9,]+)', 1e3),
        ('net_profit',       r'(?:^|\n)净利润[\s|]+([0-9,]+)', 1e3),
        ('attr_net_profit_table', r'归属于上市公司股东的净利润[\s|]+([0-9,]+)', 1e3),
        ('cfo',              r'经营活动产生的现金流量净额[\s|]+([0-9,]+)', 1e3),
        ('financial_expense', r'财务费用[\s|]+([0-9,]+)', 1e3),
        ('interest_expense', r'利息[支费]出[\s|]+([0-9,]+)', 1e3),
        ('short_term_borrowing', r'短期借款[\s|]+([0-9,]+)', 1e3),
        ('long_term_borrowing', r'长期借款[\s|]+([0-9,]+)', 1e3),
        ('bonds_payable',    r'应付债券[\s|]+([0-9,]+)', 1e3),
        ('long_term_payable', r'长期应付款[\s|]+([0-9,]+)', 1e3),
        ('cash_and_equivalents', r'货币资金[\s|]+([0-9,]+)', 1e3),
        ('accounts_receivable', r'应收[账帐]款[\s|]+([0-9,]+)', 1e3),
        ('inventory',        r'存货[\s|]+([0-9,]+)', 1e3),
        ('goodwill',         r'商誉[\s|]+([0-9,]+)', 1e3),
        # EPS
        ('eps',              r'基本每股收益.*?([0-9.]+)', 1),
    ]

    def extract_financial_fields(self) -> Dict[str, Any]:
        """
        从年报PDF文本中提取结构化财务字段。

        不依赖搜索引擎，直接从年报PDF中用正则匹配关键数值。
        返回字段及其值，供秘书团和专家使用。

        Returns:
            {
                'total_assets': 123456789.0,
                'total_liabilities': 98765432.0,
                'interest_bearing_debt': 50000000.0,  # 计算字段
                'asset_liability_ratio': 0.798,        # 计算字段
                'interest_coverage_ratio': 2.5,        # 计算字段
                ...
                '_extraction_notes': ['从年报第X页提取...'],
                '_raw_matches': {...},
            }
        """
        # 获取年报文本
        profile = self._load_cache(self._cache_path()) or {}
        pdf_text = profile.get('annual_report_text', '')
        if not pdf_text:
            pdf_text = self._cninfo_pdf.fetch_annual_report_text(max_pages=60)
        if not pdf_text or len(pdf_text) < 500:
            logger.warning(f"[DeepData] No PDF text for financial field extraction")
            return {}

        fields = {}
        raw_matches = {}
        notes = []

        def parse_number(s: str) -> Optional[float]:
            """解析中文财报数字（可能有逗号分隔）"""
            try:
                cleaned = s.replace(',', '').replace('，', '').strip()
                return float(cleaned)
            except (ValueError, TypeError):
                return None

        # Pass 1: 叙述体提取（优先级高，自带单位）
        for field_name, pattern, multiplier in self._NARRATIVE_PATTERNS:
            matches = re.findall(pattern, pdf_text)
            if matches:
                val = parse_number(matches[0])
                if val is not None:
                    fields[field_name] = val * multiplier
                    raw_matches[field_name] = matches[:3]

        # Pass 2: 表格体提取（补充Pass 1未获取的字段）
        for field_name, pattern, multiplier in self._TABLE_PATTERNS:
            if field_name in fields:
                continue  # 叙述体已提取，跳过
            matches = re.findall(pattern, pdf_text)
            if matches:
                val = parse_number(matches[0])
                if val is not None:
                    fields[field_name] = val * multiplier
                    raw_matches[field_name] = matches[:3]

        # 合并同义字段（叙述体 vs 表格体）
        if 'revenue_narrative' in fields and 'revenue' not in fields:
            fields['revenue'] = fields.pop('revenue_narrative')
        elif 'revenue_narrative' in fields:
            fields.pop('revenue_narrative')  # 表格体优先
        if 'net_profit_narrative' in fields and 'net_profit' not in fields:
            fields['net_profit'] = fields.pop('net_profit_narrative')
        elif 'net_profit_narrative' in fields:
            fields.pop('net_profit_narrative')
        if 'attr_net_profit_table' in fields:
            fields.setdefault('attr_net_profit', fields.pop('attr_net_profit_table'))
        if 'total_dividend_wan' in fields and 'total_dividend' not in fields:
            fields['total_dividend'] = fields.pop('total_dividend_wan')
        elif 'total_dividend_wan' in fields:
            fields.pop('total_dividend_wan')
        if 'asset_liability_ratio_text' in fields:
            fields['asset_liability_ratio'] = fields.pop('asset_liability_ratio_text')

        # ── 计算衍生字段 ──────────────────────────────────────
        ta = fields.get('total_assets')
        tl = fields.get('total_liabilities')
        alr = fields.get('asset_liability_ratio')

        # 如果有总资产和资产负债率但没有总负债，反推
        if ta and alr and not tl:
            tl = ta * alr
            fields['total_liabilities'] = tl
            notes.append(f'总负债={tl/1e8:.1f}亿 (由资产负债率{alr:.1%}×总资产{ta/1e8:.1f}亿反推)')

        if ta and tl:
            fields['asset_liability_ratio'] = round(tl / ta, 4)
            notes.append(f'资产负债率={tl/ta:.1%} (总负债{tl/1e8:.1f}亿/总资产{ta/1e8:.1f}亿)')

        if ta:
            notes.append(f'总资产={ta/1e8:.1f}亿元')

        # ── 全年净利润校准：优先用归母净利润或叙述体净利润 ──
        full_year_np = fields.get('attr_net_profit') or fields.get('net_profit')
        if full_year_np:
            notes.append(f'归母净利润={full_year_np/1e8:.2f}亿元')

        # 有息负债 = 短借 + 长借 + 应付债券 + 长期应付款
        ibd_components = [
            fields.get('short_term_borrowing', 0),
            fields.get('long_term_borrowing', 0),
            fields.get('bonds_payable', 0),
            fields.get('long_term_payable', 0),
        ]
        ibd = sum(c for c in ibd_components if c)
        if ibd > 0:
            fields['interest_bearing_debt'] = ibd
            cash = fields.get('cash_and_equivalents', 0)
            fields['net_interest_bearing_debt'] = ibd - cash
            if ta:
                fields['ibd_ratio'] = round(ibd / ta, 4)
            notes.append(f'有息负债={ibd/1e8:.1f}亿 (短借+长借+应付债券+长期应付)')

        # 利息保障倍数 = (全年净利润 + 财务费用) / 利息支出
        # 优先用归母净利润（全年），避免用到季度净利润
        np_for_icr = fields.get('attr_net_profit') or fields.get('net_profit')
        fin_exp = fields.get('financial_expense')
        int_exp = fields.get('interest_expense')
        if np_for_icr and int_exp and int_exp > 0:
            ebit_approx = np_for_icr + (fin_exp or 0)
            fields['interest_coverage_ratio'] = round(ebit_approx / int_exp, 2)
            notes.append(f'利息保障倍数≈{ebit_approx/int_exp:.2f} (全年净利润+财务费用/利息支出)')

        # NCAV = 流动资产 - 总负债
        ca = fields.get('current_assets')
        if ca and tl:
            fields['ncav'] = ca - tl
            notes.append(f'NCAV={ca/1e8:.1f}亿-{tl/1e8:.1f}亿={fields["ncav"]/1e8:.1f}亿')

        # 流动比率 = 流动资产 / 流动负债
        cl = fields.get('current_liabilities')
        if ca and cl and cl > 0:
            fields['current_ratio_pdf'] = round(ca / cl, 3)

        fields['_extraction_notes'] = notes
        fields['_raw_matches'] = raw_matches
        fields['_source'] = 'annual_report_pdf'
        fields['_fields_extracted'] = len([k for k in fields if not k.startswith('_')])

        logger.info(
            f"[DeepData] Financial fields extracted: {fields['_fields_extracted']} fields, "
            f"{len(notes)} notes"
        )
        return fields

    # ── 格式化为文本（供专家阅读）──────────────────────

    def format_deep_profile_text(self, profile: Dict[str, Any]) -> str:
        """将深度数据格式化为 LLM/专家可消费的文本"""
        lines = [f"## 📊 深度数据（结构化来源: {', '.join(profile.get('data_sources', []))}）", '']

        # 收入结构
        segs = profile.get('revenue_segments', [])
        if segs:
            lines.append("### 主营业务构成（按产品/行业）")
            for s in segs:
                name = s.get('segment', '?')
                rev = s.get('revenue')
                pct = s.get('revenue_pct')
                gm = s.get('gross_margin')
                parts = [f"**{name}**"]
                if rev is not None:
                    parts.append(f"收入 {rev/1e8:.2f}亿" if rev > 1e6 else f"收入 {rev:.0f}")
                if pct is not None:
                    parts.append(f"占比 {pct:.1f}%")
                if gm is not None:
                    parts.append(f"毛利率 {gm:.1f}%")
                lines.append(f"- {' | '.join(parts)}")
            lines.append('')

        # 股东
        holders = profile.get('top_shareholders', [])
        if holders:
            lines.append("### 十大股东")
            for h in holders[:10]:
                name = h.get('name', '?')
                pct = h.get('pct')
                pct_str = f" ({pct:.2f}%)" if pct else ''
                lines.append(f"- {name}{pct_str}")
            lines.append('')

        # 公司简介
        intro = profile.get('company_intro', {})
        if intro:
            lines.append("### 公司基本信息")
            key_fields = ['总市值', '流通市值', '行业', '上市时间', '总股本',
                          '机构名称', '注册资本', '办公地址', '公司介绍']
            for k in key_fields:
                if k in intro:
                    val = intro[k]
                    if len(str(val)) > 300:
                        val = str(val)[:300] + '...'
                    lines.append(f"- **{k}**: {val}")
            lines.append('')

        # 管理层
        mgmt = profile.get('management', [])
        if mgmt:
            lines.append("### 管理层")
            for m in mgmt[:10]:
                name = m.get('name', '?')
                pos = m.get('position', '')
                lines.append(f"- **{name}** — {pos}")
            lines.append('')

        # 年报文本摘要
        ar_text = profile.get('annual_report_text', '')
        if ar_text:
            # 截取前2000字作为摘要
            lines.append("### 年报文本摘要（PDF前30页提取）")
            lines.append(ar_text[:2000])
            if len(ar_text) > 2000:
                lines.append('...(更多内容已缓存)')
            lines.append('')

        if len(lines) <= 2:
            return ''

        return '\n'.join(lines)

    # ── 缓存 ─────────────────────────────────────────

    def _cache_path(self) -> str:
        numeric = self.code.replace('sz.', '').replace('sh.', '')
        return os.path.join(DEEP_CACHE_DIR, f"{numeric}_profile.json")

    def _load_cache(self, path: str) -> Optional[Dict]:
        if not os.path.exists(path):
            return None
        age_hours = (time.time() - os.path.getmtime(path)) / 3600
        if age_hours > 24 * 7:  # 7天过期
            return None
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            logger.info(f"[DeepData] Cache hit: {path}")
            return data
        except Exception:
            return None

    def _save_cache(self, path: str, data: Dict):
        try:
            # annual_report_text 太长，不存JSON（单独缓存）
            save_data = {k: v for k, v in data.items() if k != 'annual_report_text'}
            save_data['_cached_at'] = datetime.now().isoformat()
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(save_data, f, ensure_ascii=False, indent=2, default=str)
        except Exception as e:
            logger.warning(f"[DeepData] Cache save failed: {e}")
