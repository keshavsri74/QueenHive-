from pydantic import BaseModel
from typing import Dict, Any, Optional, List
from uuid import UUID


class AnalyzeRequest(BaseModel):
    message: str
    user_id: UUID  # Required: UUID from Supabase auth.users identifying the Queen-Hive platform user
    company_name: Optional[str] = None  # Optional: User's company name (for first-time setup)
    email: Optional[str] = None  # Optional: User's email (for first-time setup)
    industry: Optional[str] = None   # Explicit industry from user profile (e.g. "Food & Beverage")
    location: Optional[str] = None   # Explicit location from user profile (e.g. "Hyderabad")
    audience: Optional[str] = None   # Explicit target audience from user profile


class UserProfileRequest(BaseModel):
    description: str
    industry: Optional[str] = None
    location: Optional[str] = None
    audience: Optional[str] = None
    company_name: Optional[str] = None


class UserProfileResponse(BaseModel):
    success: bool = True
    user_id: str
    profile: Dict[str, Any]


class AnalyzeResponse(BaseModel):
    request_id: str
    created_at: str
    dashboard_metrics: Dict[str, Any]
    agent_outputs: Dict[str, Any]
    dashboard_id: Optional[int] = None  # ID of the created dashboard entry


class AddToWatchlistRequest(BaseModel):
    competitor_id: Optional[UUID] = None  # Primary identifier
    competitor_gst: Optional[str] = None  # Optional fallback for backward compatibility
    priority: int = 3  # 1=high, 3=medium, 5=low
    trigger_type: str = "interval"  # 'interval', 'cron', 'manual'
    trigger_config: Optional[Dict[str, Any]] = None  # Configuration for scheduling
    next_run_at: Optional[str] = None  # ISO datetime string


class AddToWatchlistResponse(BaseModel):
    watchlist_id: int
    message: str
    job_created: bool  # Whether an agent job was automatically created


class UpdateWatchlistRequest(BaseModel):
    status: Optional[str] = None  # 'active', 'analyzing', 'alert', 'paused'
    priority: Optional[int] = None
    trigger_type: Optional[str] = None
    trigger_config: Optional[Dict[str, Any]] = None
    next_run_at: Optional[str] = None


class WatchlistResponse(BaseModel):
    watchlist: List[Dict[str, Any]]


class CompetitorProfilesResponse(BaseModel):
    profiles: List[Dict[str, Any]]


class ChatMessage(BaseModel):
    role: str  # 'user' | 'assistant' | 'system'
    content: str


class ChatCompetitorRequest(BaseModel):
    user_id: UUID
    competitor_id: UUID
    message: str
    history: Optional[List[ChatMessage]] = []


class ChatCompetitorResponse(BaseModel):
    competitor_id: UUID
    competitor_name: str
    reply: str
    grounded_sources: List[str] = []
    fresh_data_retrieved: bool = False
    created_at: str


class ChatDashboardIntelRequest(BaseModel):
    user_id: UUID
    message: str
    history: Optional[List[ChatMessage]] = []


class ChatDashboardIntelResponse(BaseModel):
    user_id: UUID
    reply: str
    competitors_analyzed: List[str] = []
    grounded_sources: List[str] = []
    fresh_data_retrieved: bool = False
    created_at: str


