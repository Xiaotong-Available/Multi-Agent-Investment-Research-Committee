"""
公司画像合成模块

在专家分析前，执行聚焦的公司基本面搜索，
并用 LLM 合成结构化公司画像，供所有专家共享——
这是"共享事实底座"的核心组件。
"""
import logging
import json
from typing import Dict, Any, List, Optional

logger = logging.getLogger(__name__)

# ── 聚焦搜索模板 ────────────────────────────────────────────
PROFILE_SEARCH_QUERIES = [
    '{company_name} 主营业务 收入结构 产品',
    '{company_name} 竞争格局 市场地位 同行对比',
    '{company_name} 控股股东 治理 管理层 资本配置',
    '{company_name} 下游客户 需求驱动 应用领域',
    '{company_name} 发展战略 业务转型 新业务 并购',
    '{company_name} 年报 利润来源 业绩拆分',
]

# ── LLM 合成提示词 ──────────────────────────────────────────
SYNTHESIS_PROMPT = """你是一位资深行业研究员。请根据以下搜索结果，为{company_name}（{code}）合成一份结构化公司画像。

【搜索结果】
{search_results_text}

【已有基础信息】
{existing_info}

请输出JSON，严格按以下格式。每个字段都必须填写。
如果搜索结果中无相关信息，写"搜索结果未覆盖，需进一步调研"——不要编造。

{{
  "business_model": "公司靠什么赚钱？商业模式的核心（2-3句话）",
  "revenue_segments": [
    {{"segment": "业务板块名", "description": "做什么、占收入大致比例", "importance": "核心/重要/边缘"}}
  ],
  "key_products": "主要产品/服务列表，及各自在行业中的地位",
  "customers_and_demand": "主要客户群体是谁？下游需求受什么驱动？",
  "competitive_position": "行业地位（龙头/二线/边缘），竞争优势或劣势来源",
  "governance_and_shareholders": "控股股东背景、管理层风格、资本配置倾向（激进/保守/不明）",
  "recent_strategy": "近1-2年战略动向（新业务、并购、产能扩张、剥离等）",
  "earnings_drivers": "决定公司盈利波动的核心变量（原材料价格/下游需求/产品结构/政策等）",
  "key_risks": "当前最需关注的2-3个风险点",
  "profile_confidence": "high/medium/low — 基于搜索结果覆盖度自评"
}}"""


# ── 公开接口 ────────────────────────────────────────────────

def build_company_profile(
    code: str,
    company_name: str,
    industry: str,
    llm_client=None,
    existing_company_info: Dict[str, Any] = None,
) -> Dict[str, Any]:
    """
    构建结构化公司画像。

    流程：聚焦搜索 → LLM 合成（若有 client）→ 回退到模板拼接
    """
    search_results = _search_company_fundamentals(code, company_name, industry)

    if not search_results and not existing_company_info:
        logger.warning(f"No search results for company profile: {code}")
        return _empty_profile(company_name)

    if llm_client is None:
        return _build_profile_from_search(search_results, existing_company_info, company_name)

    return _synthesize_with_llm(
        code, company_name, industry,
        search_results, existing_company_info, llm_client,
    )


def format_company_profile_for_llm(profile: Dict[str, Any], company_name: str = '') -> str:
    """将公司画像格式化为 LLM 友好文本（所有专家共享）"""
    if not profile:
        return "（公司画像不可用）"

    lines = [f"【{company_name} 公司画像 — 共享事实底座】"]

    field_map = {
        'business_model': '商业模式',
        'revenue_segments': '收入结构',
        'key_products': '核心产品/服务',
        'customers_and_demand': '客户与需求驱动',
        'competitive_position': '竞争地位',
        'governance_and_shareholders': '股东与治理',
        'recent_strategy': '近期战略动向',
        'earnings_drivers': '盈利波动驱动因素',
        'key_risks': '关键风险',
    }

    for field, label in field_map.items():
        val = profile.get(field)
        if val is None:
            continue
        if isinstance(val, list):
            lines.append(f"**{label}**:")
            for item in val:
                if isinstance(item, dict):
                    seg = item.get('segment', '')
                    desc = item.get('description', '')
                    imp = item.get('importance', '')
                    lines.append(f"  - {seg}（{imp}）: {desc}")
                else:
                    lines.append(f"  - {item}")
        else:
            lines.append(f"**{label}**: {val}")

    conf = profile.get('profile_confidence', 'low')
    lines.append(f"\n⚠️ 画像置信度: {conf}")
    if conf in ('low', 'medium'):
        lines.append(
            "   以上画像基于有限搜索结果合成，可能不完整。"
            "专家在分析中如引用画像信息，请注明是否已独立验证。"
        )

    return "\n".join(lines)


# ── 内部实现 ────────────────────────────────────────────────

def _search_company_fundamentals(
    code: str, company_name: str, industry: str
) -> List[Dict]:
    """执行公司基本面聚焦搜索"""
    try:
        from search_tool import web_search
    except ImportError:
        logger.warning("search_tool not available for company profile")
        return []

    all_results: List[Dict] = []
    queries = [
        q.format(company_name=company_name, industry=industry)
        for q in PROFILE_SEARCH_QUERIES
    ]

    for query in queries:
        try:
            results = web_search(query, max_results=3)
            if results:
                all_results.extend(results)
                logger.info(f"  [Profile] '{query}': {len(results)} results")
        except Exception as e:
            logger.warning(f"  [Profile] search failed: '{query}': {e}")

    logger.info(
        f"[Profile] Collected {len(all_results)} results for {company_name}"
    )
    return all_results


def _synthesize_with_llm(
    code, company_name, industry,
    search_results, existing_info, llm_client,
) -> Dict[str, Any]:
    """用 LLM 合成公司画像"""
    # 格式化搜索结果（限 15 条防 token 过多）
    sr_lines = []
    for i, r in enumerate(search_results[:15], 1):
        title = r.get('title', '')
        snippet = r.get('snippet', '')
        sr_lines.append(f"[{i}] {title}\n    {snippet}")
    sr_text = "\n\n".join(sr_lines) if sr_lines else "（无搜索结果）"

    # 格式化已有信息
    existing_text_parts = []
    if existing_info:
        for k, v in existing_info.items():
            if v and str(v) not in (
                '未知', '信息不足', '信息不足，请以实际搜索结果为准',
            ):
                existing_text_parts.append(f"  {k}: {v}")
    existing_text = "\n".join(existing_text_parts) if existing_text_parts else "（无已有信息）"

    prompt = SYNTHESIS_PROMPT.format(
        company_name=company_name,
        code=code,
        search_results_text=sr_text,
        existing_info=existing_text,
    )

    # 用 deepseek-chat（非 reasoner）控制成本
    original_model = None
    if hasattr(llm_client, 'model_name'):
        original_model = llm_client.model_name
        llm_client.model_name = 'deepseek-chat'

    try:
        raw = llm_client.call(prompt)
        profile = llm_client.parse_json(raw)
        if profile and 'business_model' in profile:
            logger.info(
                f"[Profile] Synthesized for {company_name} "
                f"(confidence={profile.get('profile_confidence', '?')})"
            )
            return profile
        else:
            logger.warning(f"[Profile] LLM returned invalid profile for {company_name}")
            return _build_profile_from_search(search_results, existing_info, company_name)
    except Exception as e:
        logger.error(f"[Profile] LLM synthesis failed: {e}")
        return _build_profile_from_search(search_results, existing_info, company_name)
    finally:
        if original_model and hasattr(llm_client, 'model_name'):
            llm_client.model_name = original_model


def _build_profile_from_search(search_results, existing_info, company_name):
    """无 LLM 回退：从已有信息 + 搜索片段拼接简单画像"""
    ei = existing_info or {}
    profile = {
        'business_model': ei.get('business_model', '信息不足'),
        'key_products': ei.get('core_products', '未知'),
        'competitive_position': ei.get('industry_position', '未知'),
        'governance_and_shareholders': '搜索结果未覆盖，需进一步调研',
        'customers_and_demand': '搜索结果未覆盖，需进一步调研',
        'recent_strategy': '搜索结果未覆盖，需进一步调研',
        'earnings_drivers': '搜索结果未覆盖，需进一步调研',
        'key_risks': ei.get('risk_factors', '未知'),
        'profile_confidence': 'low',
    }
    if search_results:
        snippets = [
            r.get('snippet', '') for r in search_results[:8]
            if r.get('snippet')
        ]
        if snippets:
            profile['_raw_search_snippets'] = snippets
    return profile


def _empty_profile(company_name):
    return {
        'business_model': '信息不足',
        'key_products': '未知',
        'competitive_position': '未知',
        'governance_and_shareholders': '未知',
        'customers_and_demand': '未知',
        'recent_strategy': '未知',
        'earnings_drivers': '未知',
        'key_risks': '未知',
        'profile_confidence': 'low',
    }
