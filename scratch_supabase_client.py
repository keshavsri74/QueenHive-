import asyncpg
from typing import Dict, Any, List, Optional
from uuid import UUID
import logging
from datetime import datetime
import json
import re
import hashlib
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

from app.config import settings

logger = logging.getLogger(__name__)


def normalize_domain(url_or_domain: Optional[str]) -> Optional[str]:
    """
    Extracts and normalizes the root domain from a website URL or string:
    - Lowercases all characters
    - Strips http://, https://, and trailing slashes
    - Strips 'www.' prefix
    - Strips port numbers, paths, query params
    - Rejects invalid / non-domain strings
    """
    if not url_or_domain:
        return None
    val = url_or_domain.strip().lower()
    if not val.startswith(("http://", "https://")):
        val = f"https://{val}"
    try:
        parsed = urlparse(val)
        host = parsed.netloc.split(":")[0]  # Remove port
        domain = re.sub(r"^www\.", "", host)
        return domain if ("." in domain and not domain.endswith(".")) else None
    except Exception:
        return None


def normalize_url_for_dedup(url: Optional[str]) -> Optional[str]:
    """
    Normalizes a URL for deterministic deduplication:
    - Strips tracking query parameters (utm_*, ref, fbclid, gclid, etc.)
    - Lowercases scheme and netloc
    - Removes fragments and trailing slashes
    """
    if not url or not url.startswith(("http://", "https://")):
        return None
    try:
        parsed = urlparse(url.strip())
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        
        # Filter tracking parameters
        if parsed.query:
            params = parse_qs(parsed.query, keep_blank_values=False)
            filtered_params = {
                k: v for k, v in params.items()
                if not (k.startswith("utm_") or k in ["ref", "fbclid", "gclid", "source", "ref_src", "feature", "ved", "usqp"])
            }
            clean_query = urlencode(filtered_params, doseq=True)
        else:
            clean_query = ""

        clean_path = parsed.path.rstrip("/")
        normalized = urlunparse((parsed.scheme.lower(), netloc, clean_path, "", clean_query, ""))
        return normalized
    except Exception:
        return url.strip()


normalize_url = normalize_url_for_dedup


def generate_event_id(
    url: Optional[str],
    entity: Optional[str] = None,
    title: Optional[str] = None,
    date: Optional[str] = None
) -> str:
    """
    Generates a deterministic, stable SHA-256 hash event ID.
    Prefers canonicalized URL; falls back to entity + title + date.
    """
    clean_url = normalize_url_for_dedup(url)
    if clean_url:
        seed = f"url:{clean_url}"
    else:
        seed = f"meta:{entity or ''}|{title or ''}|{date or ''}".strip().lower()
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def classify_source_type(domain: Optional[str], url: Optional[str] = None) -> str:
    """
    Classifies the source type conservatively based on verified domain and url:
    - official_company: Verified company portals
    - major_news: Global and national news publications
    - financial_source: Financial registries, investor relations, SEC filings
    - industry_publication: Automotive and trade publications
    - search_result: General web search results
    - other: Fallback
    """
    if not domain and url:
        domain = normalize_domain(url)
    
    if not domain:
        return "other"
    
    d = domain.lower()

    # Major Financial Sources
    financial_domains = [
        "finance.yahoo.com", "bloomberg.com", "wsj.com", "ft.com", "marketwatch.com",
        "seekingalpha.com", "investing.com", "sec.gov", "bseindia.com", "nseindia.com",
        "moneycontrol.com", "economictimes.indiatimes.com", "livemint.com"
    ]
    if any(fd in d for fd in financial_domains):
        return "financial_source"

    # Major News Sources
    major_news_domains = [
        "reuters.com", "apnews.com", "forbes.com", "bbc.com", "bbc.co.uk", "cnbc.com",
        "nytimes.com", "theguardian.com", "theverge.com", "techcrunch.com", "cnn.com",
        "business-standard.com", "timesofindia.indiatimes.com", "ndtv.com", "hindustantimes.com"
    ]
    if any(nd in d for nd in major_news_domains):
        return "major_news"

    # Industry / Automotive Publications
    industry_domains = [
        "motor1.com", "caranddriver.com", "motortrend.com", "autoblog.com", "autocar.co.uk",
        "topgear.com", "automotivenews.com", "electrek.co", "insideevs.com", "carwow.co.uk",
        "roadandtrack.com", "evo.co.uk", "autocarindia.com", "overdrive.in"
    ]
    if any(idom in d for idom in industry_domains):
        return "industry_publication"

    # Official company domains
    official_company_domains = [
        "ferrari.com", "lamborghini.com", "bugatti.com", "rimac-automobili.com", "porsche.com",
        "mclaren.com", "astonmartin.com", "koenigsegg.com", "pagani.com", "tesla.com",
        "mercedes-benz.com", "bmw.com", "audi.com", "pistahouse.in"
    ]
    if any(cd in d for cd in official_company_domains):
        return "official_company"

    return "search_result"


def normalize_entity_name(name: str) -> str:
    """
    Deterministic name normalization for Tier-3 matching.
    Preserves all legitimate brand-name words (e.g. house, restaurant, hotel, food, court, bakery, cafe, diagnostics).
    ONLY strips clearly legal-entity corporate suffixes:
    - Pvt / Pvt Ltd / Private Limited
    - Ltd / Limited
    - LLP
    - Inc / Incorporated
    - Corp / Corporation
    """
    if not name:
        return ""
    cleaned = name.lower().strip()
    # Replace punctuation with single spaces
    cleaned = re.sub(r"[^\w\s]", " ", cleaned)
    # Strip only unambiguous legal-entity corporate suffixes
    legal_suffixes = [
        r"\bpvt\s+ltd\b",
        r"\bprivate\s+limited\b",
        r"\bpvt\b",
        r"\bltd\b",
        r"\blimited\b",
        r"\bllp\b",
        r"\bincorporated\b",
        r"\binc\b",
        r"\bcorp\b",
        r"\bcorporation\b"
    ]
    for pattern in legal_suffixes:
        cleaned = re.sub(pattern, " ", cleaned)
    # Collapse multiple whitespaces
    return " ".join(cleaned.split())


def merge_structured_claims(
    comp_data: Dict[str, Any],
    new_products: Optional[List[Dict[str, Any]]] = None,
    new_pricing: Optional[List[Dict[str, Any]]] = None
) -> Dict[str, Any]:
    """
    Non-destructively merges structured product and pricing claims into competitor_data.

    Strategy:
    - structured_products: deduplicated by (product_name, source_domain). Same-domain
      updates only happen when new claim has same/newer publication_date.
    - structured_pricing: conflict-preserving. Conflicting prices from DIFFERENT domains are
      always kept (both). Same source_domain + same product deduplication is only done
      when publication_date is the same or newer. Legacy 'products'/'pricing' arrays untouched.
    """
    merged = dict(comp_data)

    if new_products:
        existing_products: List[Dict[str, Any]] = list(merged.get("structured_products") or [])
        # Build index: (product_name_lower, source_domain) → index in existing list
        idx: Dict[tuple, int] = {}
        for i, p in enumerate(existing_products):
            key = (str(p.get("product_name", "")).lower().strip(), str(p.get("source_domain", "")))
            idx[key] = i

        for np in new_products:
            pname = str(np.get("product_name", "")).lower().strip()
            pdomain = str(np.get("source_domain", ""))
            key = (pname, pdomain)
            if key in idx:
                # Same domain same product: only update if same or newer date
                existing = existing_products[idx[key]]
                ex_date = existing.get("publication_date") or existing.get("extracted_at") or ""
                new_date = np.get("publication_date") or np.get("extracted_at") or ""
                if new_date >= ex_date:
                    existing_products[idx[key]] = np
            else:
                existing_products.append(np)
                idx[key] = len(existing_products) - 1

        merged["structured_products"] = existing_products

        # Legacy compatibility: populate/extend flat 'products' list from structured names
        existing_legacy_products = list(merged.get("products") or [])
        structured_names = {str(p.get("product_name", "")).strip() for p in existing_products}
        for name in structured_names:
            if name and name not in existing_legacy_products:
                existing_legacy_products.append(name)
        merged["products"] = existing_legacy_products

    if new_pricing:
        existing_pricing: List[Dict[str, Any]] = list(merged.get("structured_pricing") or [])

        for np in new_pricing:
            pname = str(np.get("product_name", "")).lower().strip()
            pdomain = str(np.get("source_domain", ""))
            new_date = np.get("publication_date") or np.get("extracted_at") or ""

            # Find same-domain same-product match
            same_domain_idx = None
            for i, ex in enumerate(existing_pricing):
                ex_pname = str(ex.get("product_name", "")).lower().strip()
                ex_domain = str(ex.get("source_domain", ""))
                if ex_pname == pname and ex_domain == pdomain:
                    same_domain_idx = i
                    break

            if same_domain_idx is not None:
                existing = existing_pricing[same_domain_idx]
                ex_date = existing.get("publication_date") or existing.get("extracted_at") or ""
                if new_date >= ex_date:
                    existing_pricing[same_domain_idx] = np
                # else: preserve older, higher-confidence existing entry
            else:
                # Different domain → preserve both (conflict preservation)
                existing_pricing.append(np)

        merged["structured_pricing"] = existing_pricing

    return merged


class SupabaseClient:
    """Client for interacting with Supabase PostgreSQL database using UUID entity identity"""

    def __init__(self):
        self.database_url = settings.DATABASE_URL
        self.pool: Optional[asyncpg.Pool] = None

    async def connect(self):
        """Create connection pool"""
        if not self.pool:
            self.pool = await asyncpg.create_pool(self.database_url, min_size=1, max_size=10)
            logger.info("Database connection pool created")

    async def close(self):
        """Close connection pool"""
        if self.pool:
            await self.pool.close()
            logger.info("Database connection pool closed")

    # ==================== USERS TABLE ====================

    async def get_user(self, user_id: UUID) -> Optional[Dict[str, Any]]:
        """Get user by UUID"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM users WHERE user_id = $1",
                user_id
            )
            return dict(row) if row else None

    async def create_user_if_not_exists(
        self,
        user_id: UUID,
        company_name: str,
        email: str,
        description: Optional[str] = None,
        phone_number: Optional[str] = None
    ) -> None:
        """
        Create user entry if doesn't exist (for first-time users).
        user_id comes from Supabase auth.users.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            existing = await conn.fetchrow(
                "SELECT user_id FROM users WHERE user_id = $1",
                user_id
            )

            if not existing:
                await conn.execute(
                    """
                    INSERT INTO users (user_id, company_name, email, description, phone_number, created_at)
                    VALUES ($1, $2, $3, $4, $5, $6)
                    """,
                    user_id,
                    company_name,
                    email,
                    description,
                    phone_number,
                    datetime.utcnow()
                )
                logger.info(f"Created new user: {user_id} ({company_name})")
            else:
                logger.info(f"User already exists: {user_id}")

    # ==================== COMPETITOR_PROFILE TABLE ====================

    async def upsert_competitor_profile(
        self,
        competitor_name: str,
        competitor_gst: Optional[str] = None,
        website: Optional[str] = None,
        location: Optional[str] = None,
        competitor_description: Optional[str] = None,
        competitor_data: Optional[Dict[str, Any]] = None
    ) -> UUID:
        """
        Create or update competitor profile using multi-tier deterministic entity resolution:
        Tier 1: Match on GSTIN (if verified and non-null)
        Tier 2: Match on canonical_domain (if website provided)
        Tier 3: Match on normalized_name + location (for unlisted local MSMEs)
        Tier 4: Insert new competitor entity with fresh gen_random_uuid()

        Never stores 'Unlisted', 'None', or placeholder strings as GSTIN.
        Returns the resolved competitor_id (UUID).
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        # Clean inputs
        clean_gst = competitor_gst.strip() if (competitor_gst and competitor_gst.strip().lower() not in ["unlisted", "none", "null", ""]) else None
        canonical_domain = normalize_domain(website)
        norm_name = normalize_entity_name(competitor_name)
        clean_loc = location.strip().lower() if location else None
        data_json = json.dumps(competitor_data) if competitor_data else None

        async with self.pool.acquire() as conn:
            existing_id: Optional[UUID] = None

            # Tier 1: Match on valid GSTIN
            if clean_gst:
                row = await conn.fetchrow(
                    "SELECT competitor_id FROM competitor_profile WHERE competitor_gst = $1",
                    clean_gst
                )
                if row:
                    existing_id = row['competitor_id']
                    logger.info(f"Tier-1 Resolution match for {competitor_name} via GSTIN: {clean_gst}")

            # Tier 2: Match on canonical domain
            if not existing_id and canonical_domain:
                row = await conn.fetchrow(
                    "SELECT competitor_id FROM competitor_profile WHERE canonical_domain = $1",
                    canonical_domain
                )
                if row:
                    existing_id = row['competitor_id']
                    logger.info(f"Tier-2 Resolution match for {competitor_name} via domain: {canonical_domain}")

            # Tier 3: Match on normalized_name + location
            if not existing_id and norm_name:
                if clean_loc:
                    row = await conn.fetchrow(
                        """
                        SELECT competitor_id FROM competitor_profile 
                        WHERE normalized_name = $1 AND (location ILIKE $2 OR location IS NULL)
                        LIMIT 1
                        """,
                        norm_name,
                        f"%{clean_loc}%"
                    )
                else:
                    row = await conn.fetchrow(
                        "SELECT competitor_id FROM competitor_profile WHERE normalized_name = $1 LIMIT 1",
                        norm_name
                    )
                if row:
                    existing_id = row['competitor_id']
                    logger.info(f"Tier-3 Resolution match for {competitor_name} via normalized name: '{norm_name}'")

            # Update existing or Insert new (Tier 4)
            if existing_id:
                await conn.execute(
                    """
                    UPDATE competitor_profile
                    SET competitor_name = $1,
                        normalized_name = $2,
                        location = COALESCE($3, location),
                        canonical_domain = COALESCE($4, canonical_domain),
                        competitor_gst = COALESCE($5, competitor_gst),
                        competitor_description = COALESCE($6, competitor_description),
                        competitor_data = COALESCE($7::jsonb, competitor_data),
                        last_updated = NOW()
                    WHERE competitor_id = $8
                    """,
                    competitor_name,
                    norm_name,
                    clean_loc,
                    canonical_domain,
                    clean_gst,
                    competitor_description,
                    data_json,
                    existing_id
                )
                logger.info(f"Updated competitor profile: {competitor_name} (ID: {existing_id})")
                return existing_id
            else:
                # Tier 4: Fresh Entity
                new_id = await conn.fetchval(
                    """
                    INSERT INTO competitor_profile (
                        competitor_id, competitor_name, normalized_name, location,
                        canonical_domain, competitor_gst, competitor_description,
                        competitor_data, last_updated
                    )
                    VALUES (gen_random_uuid(), $1, $2, $3, $4, $5, $6, $7::jsonb, NOW())
                    RETURNING competitor_id
                    """,
                    competitor_name,
                    norm_name,
                    clean_loc,
                    canonical_domain,
                    clean_gst,
                    competitor_description,
                    data_json
                )
                logger.info(f"Created new competitor profile: {competitor_name} (ID: {new_id}, GST: {clean_gst})")
                return new_id

    async def get_competitor_profile(
        self,
        competitor_id: Optional[UUID] = None,
        competitor_gst: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Get competitor profile by UUID or fallback GST"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            if competitor_id:
                row = await conn.fetchrow(
                    "SELECT * FROM competitor_profile WHERE competitor_id = $1",
                    competitor_id
                )
            elif competitor_gst:
                row = await conn.fetchrow(
                    "SELECT * FROM competitor_profile WHERE competitor_gst = $1",
                    competitor_gst
                )
            else:
                return None
            return dict(row) if row else None

    async def get_competitor_id_by_gst(self, competitor_gst: str) -> Optional[UUID]:
        """Lookup competitor_id by GST number for backward compatibility"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        clean_gst = competitor_gst.strip() if competitor_gst else None
        if not clean_gst:
            return None

        async with self.pool.acquire() as conn:
            val = await conn.fetchval(
                "SELECT competitor_id FROM competitor_profile WHERE competitor_gst = $1",
                clean_gst
            )
            return val

    async def resolve_existing_competitor_id(
        self,
        competitor_id: Optional[UUID] = None,
        canonical_domain: Optional[str] = None,
        name: Optional[str] = None,
        location: Optional[str] = None
    ) -> Optional[UUID]:
        """
        Resolves a competitor to an existing canonical competitor_id without creating new entities.
        Resolution Priority:
        1. Direct competitor_id verification
        2. Match on canonical_domain (if provided)
        3. Match on normalized_name + location
        4. Match on normalized_name alone
        5. Safe substring / ILIKE matching on competitor_name
        Returns UUID if found, None otherwise.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            # 1. Direct UUID check
            if competitor_id:
                row = await conn.fetchrow(
                    "SELECT competitor_id FROM competitor_profile WHERE competitor_id = $1",
                    competitor_id
                )
                if row:
                    return row["competitor_id"]

            # 2. Canonical domain match
            norm_dom = normalize_domain(canonical_domain)
            if norm_dom:
                row = await conn.fetchrow(
                    "SELECT competitor_id FROM competitor_profile WHERE canonical_domain = $1",
                    norm_dom
                )
                if row:
                    return row["competitor_id"]

            # 3. Normalized name (+ location) match
            if name:
                norm_name = normalize_entity_name(name)
                clean_loc = location.strip().lower() if location else None
                if norm_name:
                    if clean_loc:
                        row = await conn.fetchrow(
                            """
                            SELECT competitor_id FROM competitor_profile
                            WHERE normalized_name = $1 AND (location ILIKE $2 OR location IS NULL)
                            LIMIT 1
                            """,
                            norm_name,
                            f"%{clean_loc}%"
                        )
                        if row:
                            return row["competitor_id"]

                    row = await conn.fetchrow(
                        "SELECT competitor_id FROM competitor_profile WHERE normalized_name = $1 LIMIT 1",
                        norm_name
                    )
                    if row:
                        return row["competitor_id"]

                    # 4. Substring matching for brand names (e.g. "Ferrari" matching "Ferrari")
                    row = await conn.fetchrow(
                        "SELECT competitor_id FROM competitor_profile WHERE competitor_name ILIKE $1 OR normalized_name ILIKE $1 LIMIT 1",
                        f"%{name.strip()}%"
                    )
                    if row:
                        return row["competitor_id"]

        return None

    async def append_competitor_research(
        self,
        competitor_id: UUID,
        research_items: List[Dict[str, Any]]
    ) -> bool:
        """
        Safely merges verified fresh research items into competitor_data.fresh_intelligence.
        Preserves ALL existing competitor_data keys (revenue, pricing, products, SWOT, news, signals, etc.).
        Deduplicates events via deterministic SHA-256 event ID.
        Enforces 15-event cap sorted by publication_date / retrieved_at descending.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        if not research_items:
            return False

        async with self.pool.acquire() as conn:
            # 1. Fetch existing competitor_profile
            row = await conn.fetchrow(
                "SELECT competitor_data FROM competitor_profile WHERE competitor_id = $1",
                competitor_id
            )
            if not row:
                logger.warning(f"Cannot append research: competitor_id {competitor_id} not found in database.")
                return False

            raw_data = row["competitor_data"]
            if isinstance(raw_data, str):
                try:
                    comp_data = json.loads(raw_data)
                except Exception:
                    comp_data = {}
            elif isinstance(raw_data, dict):
                comp_data = dict(raw_data)
            else:
                comp_data = {}

            # 2. Extract existing fresh_intelligence
            fresh_intel = comp_data.get("fresh_intelligence") or {}
            if not isinstance(fresh_intel, dict):
                fresh_intel = {}
            
            existing_events = fresh_intel.get("recent_events") or []
            if not isinstance(existing_events, list):
                existing_events = []

            # 3. Build lookup by event ID for deduplication
            events_by_id = {}
            for ev in existing_events:
                if isinstance(ev, dict) and ev.get("id"):
                    events_by_id[ev["id"]] = ev

            now_iso = datetime.utcnow().isoformat()

            # 4. Merge new research items
            new_additions_count = 0
            for item in research_items:
                if not isinstance(item, dict):
                    continue
                url = item.get("url") or ""
                title = item.get("title") or ""
                snippet = item.get("snippet") or item.get("body") or ""
                date_val = item.get("date") or item.get("publication_date") or ""
                domain_val = item.get("domain") or normalize_domain(url) or ""
                entity_val = item.get("entity") or ""
                retrieved_ts = item.get("retrieved_at") or now_iso
                
                # Check minimum valid information
                if not title and not snippet and not url:
                    continue

                event_id = item.get("id") or generate_event_id(url=url, entity=entity_val, title=title, date=date_val)
                src_type = item.get("source_type") or classify_source_type(domain_val, url)

                event_record = {
                    "id": event_id,
                    "title": title.strip(),
                    "url": url.strip(),
                    "domain": domain_val.strip(),
                    "publication_date": date_val.strip() if date_val else None,
                    "snippet": snippet.strip()[:400],
                    "page_content": item.get("page_content", ""),
                    "extraction_status": item.get("extraction_status", "search_snippet_only"),
                    "retrieved_at": retrieved_ts,
                    "source_type": src_type,
                    "entity": entity_val.strip() if entity_val else None,
                    "category": item.get("category") or "general",
                    "dimension": item.get("dimension") or "Corporate Developments",
                    "confidence_score": round(float(item.get("confidence_score", 0.75)), 2) if item.get("confidence_score") is not None else 0.75,
                    "is_corroborated": bool(item.get("is_corroborated", False))
                }

                if event_id not in events_by_id:
                    new_additions_count += 1
                events_by_id[event_id] = event_record

            # 5. Sort events by date (publication_date or retrieved_at) descending
            def get_sort_key(ev: Dict[str, Any]) -> str:
                return ev.get("publication_date") or ev.get("retrieved_at") or ""

            sorted_events = sorted(events_by_id.values(), key=get_sort_key, reverse=True)

            # 6. Cap at latest 15 events
            capped_events = sorted_events[:15]

            # 7. Update fresh_intelligence payload
            fresh_intel["last_retrieved_at"] = now_iso
            fresh_intel["recent_events"] = capped_events

            # 8. Update competitor_data preserving all existing keys
            comp_data["fresh_intelligence"] = fresh_intel
            merged_json = json.dumps(comp_data)

            # 9. Persist update
            await conn.execute(
                """
                UPDATE competitor_profile
                SET competitor_data = $1::jsonb,
                    last_updated = NOW()
                WHERE competitor_id = $2
                """,
                merged_json,
                competitor_id
            )
            logger.info(f"Successfully appended {new_additions_count} new research events for competitor {competitor_id} (total events: {len(capped_events)})")
            return True

    async def persist_structured_claims(
        self,
        competitor_id: UUID,
        products: Optional[List[Dict[str, Any]]] = None,
        pricing: Optional[List[Dict[str, Any]]] = None
    ) -> bool:
        """
        Persists structured products and structured pricing into competitor_profile.competitor_data.
        Maintains legacy compatibility and preserves conflicting pricing evidence.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        if not products and not pricing:
            return False

        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT competitor_data FROM competitor_profile WHERE competitor_id = $1",
                competitor_id
            )
            if not row:
                logger.warning(f"Cannot persist structured claims: competitor_id {competitor_id} not found.")
                return False

            raw_data = row["competitor_data"]
            if isinstance(raw_data, str):
                try:
                    comp_data = json.loads(raw_data)
                except Exception:
                    comp_data = {}
            elif isinstance(raw_data, dict):
                comp_data = dict(raw_data)
            else:
                comp_data = {}

            merged_data = merge_structured_claims(comp_data, products, pricing)
            merged_json = json.dumps(merged_data)

            await conn.execute(
                """
                UPDATE competitor_profile
                SET competitor_data = $1::jsonb,
                    last_updated = NOW()
                WHERE competitor_id = $2
                """,
                merged_json,
                competitor_id
            )
            logger.info(
                f"Successfully persisted structured claims for competitor {competitor_id} "
                f"({len(products or [])} products, {len(pricing or [])} pricing items)"
            )
            return True


    # ==================== COMPETITOR_LIST TABLE ====================

    async def upsert_competitor_to_list(
        self,
        user_id: UUID,
        competitor_id: UUID,
        competitor_name: str,
        competitor_gst: Optional[str] = None
    ) -> int:
        """
        Add competitor entity to user's monitoring list using competitor_id.
        Returns competitor list ID.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        clean_gst = competitor_gst.strip() if (competitor_gst and competitor_gst.strip().lower() not in ["unlisted", "none", "null", ""]) else None

        async with self.pool.acquire() as conn:
            comp_list_id = await conn.fetchval(
                """
                INSERT INTO competitor_list (user_id, competitor_id, competitor_name, competitor_gst, created_at)
                VALUES ($1, $2, $3, $4, NOW())
                ON CONFLICT (user_id, competitor_id)
                DO UPDATE SET
                    competitor_name = EXCLUDED.competitor_name,
                    competitor_gst = COALESCE(EXCLUDED.competitor_gst, competitor_list.competitor_gst)
                RETURNING id
                """,
                user_id,
                competitor_id,
                competitor_name,
                clean_gst
            )
            logger.info(f"Upserted competitor in user list: {competitor_name} (ID: {competitor_id}, list_id: {comp_list_id})")
            return comp_list_id

    async def get_user_competitors(self, user_id: UUID) -> List[Dict[str, Any]]:
        """Get all competitors being monitored by a user"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM competitor_list WHERE user_id = $1 ORDER BY created_at DESC",
                user_id
            )
            return [dict(row) for row in rows]

    # ==================== USER_DASHBOARD TABLE ====================

    async def create_dashboard_entry(
        self,
        user_id: UUID,
        market_share: Optional[float],
        competitor_activity: str,
        sentiment_score: float,
        new_entrants: Optional[int],
        context: Optional[str],
        agent_intel: Optional[Dict[str, Any]],
        market_positioning: Optional[Dict[str, Any]] = None
    ) -> int:
        """
        Create a new dashboard entry for a user's analysis.
        Always creates new record (one per analysis run).
        Returns dashboard entry ID.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        # Validate competitor_activity
        if competitor_activity not in ['high', 'medium', 'low']:
            raise ValueError(f"competitor_activity must be 'high', 'medium', or 'low', got: {competitor_activity}")

        # Validate sentiment_score
        if not (0 <= sentiment_score <= 100):
            raise ValueError(f"sentiment_score must be between 0 and 100, got: {sentiment_score}")

        async with self.pool.acquire() as conn:
            intel_json = json.dumps(agent_intel) if agent_intel else None
            positioning_json = json.dumps(market_positioning) if market_positioning else None

            dashboard_id = await conn.fetchval(
                """
                INSERT INTO user_dashboard (
                    user_id, market_share, competitor_activity, sentiment_score,
                    new_entrants, context, agent_intel, market_positioning, created_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8::jsonb, $9)
                RETURNING id
                """,
                user_id,
                market_share,
                competitor_activity,
                sentiment_score,
                new_entrants,
                context,
                intel_json,
                positioning_json,
                datetime.utcnow()
            )
            logger.info(f"Created dashboard entry: {dashboard_id} for user: {user_id}")
            return dashboard_id

    async def get_latest_dashboard(self, user_id: UUID) -> Optional[Dict[str, Any]]:
        """Get the most recent dashboard entry for a user"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT * FROM user_dashboard
                WHERE user_id = $1
                ORDER BY created_at DESC
                LIMIT 1
                """,
                user_id
            )
            return dict(row) if row else None

    async def get_user_dashboard_history(self, user_id: UUID, limit: int = 10) -> List[Dict[str, Any]]:
        """Get dashboard history for a user (latest N entries)"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM user_dashboard
                WHERE user_id = $1
                ORDER BY created_at DESC
                LIMIT $2
                """,
                user_id,
                limit
            )
            return [dict(row) for row in rows]

    # ==================== COMPETITOR_WATCHLIST TABLE ====================

    async def get_user_competitor_profiles(self, user_id: UUID) -> List[Dict[str, Any]]:
        """
        Get competitor profiles for all competitors in user's competitor_list.
        Joined on competitor_id.
        Includes watchlist status if competitor is already being watched.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    cp.competitor_id,
                    cp.competitor_name,
                    cp.normalized_name,
                    cp.location,
                    cp.canonical_domain,
                    cp.competitor_gst,
                    cp.competitor_description,
                    cp.competitor_data,
                    cp.last_updated,
                    cl.competitor_name as list_name,
                    cl.created_at as added_at,
                    cw.id as watchlist_id,
                    cw.status as watchlist_status,
                    cw.priority as watchlist_priority,
                    cw.trigger_type,
                    cw.trigger_config,
                    cw.last_analyzed_at,
                    cw.next_run_at
                FROM competitor_list cl
                JOIN competitor_profile cp ON cl.competitor_id = cp.competitor_id
                LEFT JOIN competitor_watchlist cw ON (
                    cw.user_id = cl.user_id
                    AND cw.competitor_id = cl.competitor_id
                )
                WHERE cl.user_id = $1
                ORDER BY cl.created_at DESC
                """,
                user_id
            )
            return [dict(row) for row in rows]

    async def add_to_watchlist(
        self,
        user_id: UUID,
        competitor_id: UUID,
        competitor_gst: Optional[str] = None,
        priority: int = 3,
        trigger_type: str = "interval",
        trigger_config: Optional[Dict[str, Any]] = None,
        next_run_at: Optional[datetime] = None
    ) -> int:
        """
        Add a competitor to user's watchlist using competitor_id.
        Triggers the Postgres function to create an agent_job.
        Returns watchlist ID.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        # Validate trigger_type
        if trigger_type not in ['interval', 'cron', 'manual']:
            raise ValueError(f"trigger_type must be 'interval', 'cron', or 'manual', got: {trigger_type}")

        # Validate priority
        if priority not in [1, 2, 3, 4, 5]:
            raise ValueError(f"priority must be between 1-5, got: {priority}")

        clean_gst = competitor_gst.strip() if (competitor_gst and competitor_gst.strip().lower() not in ["unlisted", "none", "null", ""]) else None

        async with self.pool.acquire() as conn:
            config_json = json.dumps(trigger_config) if trigger_config else None

            watchlist_id = await conn.fetchval(
                """
                INSERT INTO competitor_watchlist (
                    user_id, competitor_id, competitor_gst, status, priority,
                    trigger_type, trigger_config, next_run_at, created_at, updated_at
                )
                VALUES ($1, $2, $3, 'active', $4, $5, $6::jsonb, $7, NOW(), NOW())
                ON CONFLICT (user_id, competitor_id)
                DO UPDATE SET
                    status = 'active',
                    priority = EXCLUDED.priority,
                    trigger_type = EXCLUDED.trigger_type,
                    trigger_config = EXCLUDED.trigger_config,
                    next_run_at = EXCLUDED.next_run_at,
                    updated_at = NOW()
                RETURNING id
                """,
                user_id,
                competitor_id,
                clean_gst,
                priority,
                trigger_type,
                config_json,
                next_run_at
            )
            logger.info(f"Added competitor {competitor_id} to watchlist for user {user_id} (id: {watchlist_id})")
            return watchlist_id

    async def get_user_watchlist(self, user_id: UUID) -> List[Dict[str, Any]]:
        """Get all watchlist entries for a user with competitor details"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT
                    cw.*,
                    cp.competitor_name,
                    cp.normalized_name,
                    cp.canonical_domain,
                    cp.location,
                    cp.competitor_description,
                    cp.last_updated as profile_last_updated
                FROM competitor_watchlist cw
                JOIN competitor_profile cp ON cw.competitor_id = cp.competitor_id
                WHERE cw.user_id = $1
                ORDER BY cw.priority ASC, cw.created_at DESC
                """,
                user_id
            )
            return [dict(row) for row in rows]

    async def update_watchlist_entry(
        self,
        watchlist_id: int,
        user_id: UUID,
        status: Optional[str] = None,
        priority: Optional[int] = None,
        trigger_type: Optional[str] = None,
        trigger_config: Optional[Dict[str, Any]] = None,
        next_run_at: Optional[datetime] = None
    ) -> None:
        """Update a watchlist entry"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        updates = []
        params = [watchlist_id, user_id]
        param_idx = 3

        if status is not None:
            if status not in ['active', 'analyzing', 'alert', 'paused']:
                raise ValueError(f"status must be 'active', 'analyzing', 'alert', or 'paused', got: {status}")
            updates.append(f"status = ${param_idx}")
            params.append(status)
            param_idx += 1

        if priority is not None:
            if priority not in [1, 2, 3, 4, 5]:
                raise ValueError(f"priority must be between 1-5, got: {priority}")
            updates.append(f"priority = ${param_idx}")
            params.append(priority)
            param_idx += 1

        if trigger_type is not None:
            if trigger_type not in ['interval', 'cron', 'manual']:
                raise ValueError(f"trigger_type must be 'interval', 'cron', or 'manual', got: {trigger_type}")
            updates.append(f"trigger_type = ${param_idx}")
            params.append(trigger_type)
            param_idx += 1

        if trigger_config is not None:
            updates.append(f"trigger_config = ${param_idx}::jsonb")
            params.append(json.dumps(trigger_config))
            param_idx += 1

        if next_run_at is not None:
            updates.append(f"next_run_at = ${param_idx}")
            params.append(next_run_at)
            param_idx += 1

        updates.append(f"updated_at = ${param_idx}")
        params.append(datetime.utcnow())

        if not updates:
            return

        async with self.pool.acquire() as conn:
            await conn.execute(
                f"""
                UPDATE competitor_watchlist
                SET {', '.join(updates)}
                WHERE id = $1 AND user_id = $2
                """,
                *params
            )
            logger.info(f"Updated watchlist entry {watchlist_id}")

    async def remove_from_watchlist(self, watchlist_id: int, user_id: UUID) -> None:
        """Remove a competitor from watchlist"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            await conn.execute(
                "DELETE FROM competitor_watchlist WHERE id = $1 AND user_id = $2",
                watchlist_id,
                user_id
            )
            logger.info(f"Removed watchlist entry {watchlist_id}")

    async def update_watchlist_analysis_time(self, watchlist_id: int, next_run_at: Optional[datetime] = None) -> None:
        """Update last_analyzed_at and optionally next_run_at for a watchlist entry"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE competitor_watchlist
                SET last_analyzed_at = $1, next_run_at = $2, updated_at = $1
                WHERE id = $3
                """,
                datetime.utcnow(),
                next_run_at,
                watchlist_id
            )

    # ==================== AGENT_JOBS TABLE ====================

    async def get_pending_jobs(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Get pending agent jobs ordered by priority and creation time"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM agent_jobs
                WHERE status = 'pending'
                ORDER BY priority ASC, created_at ASC
                LIMIT $1
                """,
                limit
            )
            return [dict(row) for row in rows]

    async def update_job_status(
        self,
        job_id: int,
        status: str,
        result: Optional[Dict[str, Any]] = None
    ) -> None:
        """Update agent job status"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        if status not in ['pending', 'running', 'completed', 'failed']:
            raise ValueError(f"status must be 'pending', 'running', 'completed', or 'failed', got: {status}")

        async with self.pool.acquire() as conn:
            await conn.execute(
                "UPDATE agent_jobs SET status = $1 WHERE id = $2",
                status,
                job_id
            )
            logger.info(f"Updated job {job_id} status to {status}")

    async def create_manual_job(
        self,
        user_id: UUID,
        job_type: str,
        payload: Dict[str, Any],
        priority: int = 3
    ) -> int:
        """Manually create an agent job (for testing or manual triggers)"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            payload_json = json.dumps(payload)

            job_id = await conn.fetchval(
                """
                INSERT INTO agent_jobs (user_id, job_type, payload, priority, created_at)
                VALUES ($1, $2, $3::jsonb, $4, $5)
                RETURNING id
                """,
                user_id,
                job_type,
                payload_json,
                priority,
                datetime.utcnow()
            )
            logger.info(f"Created manual job {job_id} of type {job_type}")
            return job_id

    async def upsert_user_profile(
        self,
        user_id: UUID,
        profile_data: Dict[str, Any],
        company_name: Optional[str] = None
    ) -> None:
        """
        Save or update target business profile for a user in the description field.
        Stores structured JSON context in description column of public.users table.
        No schema change — reuses existing description column.
        """
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        desc_json = json.dumps(profile_data)

        async with self.pool.acquire() as conn:
            existing = await conn.fetchrow(
                "SELECT user_id, company_name FROM users WHERE user_id = $1",
                user_id
            )

            if existing:
                if company_name:
                    await conn.execute(
                        """
                        UPDATE users
                        SET description = $1, company_name = $2
                        WHERE user_id = $3
                        """,
                        desc_json, company_name, user_id
                    )
                else:
                    await conn.execute(
                        """
                        UPDATE users
                        SET description = $1
                        WHERE user_id = $2
                        """,
                        desc_json, user_id
                    )
                logger.info(f"Updated user profile for: {user_id}")
            else:
                await conn.execute(
                    """
                    INSERT INTO users (user_id, company_name, email, description, created_at)
                    VALUES ($1, $2, $3, $4, $5)
                    """,
                    user_id,
                    company_name or "My Business",
                    "user@example.com",
                    desc_json,
                    datetime.utcnow()
                )
                logger.info(f"Created user with profile for: {user_id}")

    async def get_user_profile(self, user_id: UUID) -> Optional[Dict[str, Any]]:
        """Fetch user target business profile from users description column"""
        if not self.pool:
            raise RuntimeError("Database connection pool not initialized. Call connect() first.")

        async with self.pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT description, company_name, email FROM users WHERE user_id = $1",
                user_id
            )
            if not row or not row["description"]:
                return None

            try:
                profile = json.loads(row["description"])
                if isinstance(profile, dict):
                    profile["company_name"] = row["company_name"]
                    return profile
            except Exception:
                # If description was plain text before
                return {
                    "description": row["description"],
                    "company_name": row["company_name"]
                }
            return None


# Global instance
supabase_client = SupabaseClient()
