from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from typing import Dict, Any, Optional
from datetime import datetime
import logging
import uuid
import os
import httpx

from google.adk.sessions import InMemorySessionService

from app.config import settings
from app.orchestrator.queen import QueenOrchestrator
from app.models.api_models import (
    AnalyzeRequest,
    AnalyzeResponse,
    UserProfileRequest,
    UserProfileResponse,
    AddToWatchlistRequest,
    AddToWatchlistResponse,
    UpdateWatchlistRequest,
    WatchlistResponse,
    CompetitorProfilesResponse,
    ChatCompetitorRequest,
    ChatCompetitorResponse,
    ChatDashboardIntelRequest,
    ChatDashboardIntelResponse,
)
from app.services.supabase_client import supabase_client
from app.services.chat_context_service import chat_context_service
from app.agents.chat_agent import CompetitorChatRunner, DashboardIntelRunner

# Set Google API key as environment variable for Google GenAI SDK
os.environ["GOOGLE_API_KEY"] = settings.GOOGLE_GENAI_API_KEY

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title=settings.APP_NAME, version=settings.APP_VERSION)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

session_service: InMemorySessionService | None = None
queen: QueenOrchestrator | None = None


async def get_current_user_id(authorization: Optional[str] = Header(None)) -> str:
    """
    Validate Supabase Auth access token from Authorization header.
    Returns authenticated user ID (UUID string).
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")

    token = authorization.split("Bearer ")[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Bearer token is empty")

    headers = {
        "apikey": settings.SUPABASE_KEY,
        "Authorization": f"Bearer {token}",
    }

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{settings.SUPABASE_URL}/auth/v1/user",
                headers=headers,
                timeout=5.0
            )
            if resp.status_code != 200:
                raise HTTPException(status_code=401, detail="Invalid or expired access token")
            user_data = resp.json()
            user_id = user_data.get("id")
            if not user_id:
                raise HTTPException(status_code=401, detail="User identification failed")
            return user_id
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error during Supabase token verification: {e}")
        raise HTTPException(status_code=500, detail="Authentication verification error")


@app.on_event("startup")
async def startup() -> None:
    global session_service, queen

    # DEBUG: Log all registered routes
    logger.info("=" * 50)
    logger.info("REGISTERED ROUTES:")
    for route in app.routes:
        if hasattr(route, 'methods'):
            logger.info(f"  {route.methods} {route.path}")
    logger.info("=" * 50)

    # Initialize database connection pool (if enabled)
    if settings.ENABLE_DATABASE:
        try:
            logger.info(f"Attempting database connection to: {settings.DATABASE_URL}")
            await supabase_client.connect()
            logger.info("Database connection established successfully")
        except Exception as e:
            logger.error(f"Database connection failed: {type(e).__name__}: {e}")
            logger.warning("Continuing without database - data will not be persisted")
    else:
        logger.info("Database disabled in settings - data will not be persisted")

    # Initialize agentic system
    session_service = InMemorySessionService()
    queen = QueenOrchestrator(session_service=session_service)
    logger.info("Queen-Hive agentic system initialized")


@app.on_event("shutdown")
async def shutdown() -> None:
    # Close database connection pool
    if settings.ENABLE_DATABASE:
        await supabase_client.close()
        logger.info("Database connection closed")


@app.post("/users/{user_id}/profile", response_model=UserProfileResponse)
async def save_user_profile(
    user_id: str,
    req: UserProfileRequest,
    auth_user_id: str = Depends(get_current_user_id)
) -> UserProfileResponse:
    """
    Save or update user's target business profile context.
    Requires authenticated Supabase user matching user_id.
    """
    from uuid import UUID
    if auth_user_id != user_id:
        raise HTTPException(status_code=403, detail="Forbidden: You can only modify your own profile")

    try:
        user_uuid = UUID(user_id)
        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        profile_data = {
            "description": req.description,
            "industry": req.industry,
            "location": req.location,
            "audience": req.audience,
            "updated_at": datetime.utcnow().isoformat()
        }

        await supabase_client.upsert_user_profile(
            user_id=user_uuid,
            profile_data=profile_data,
            company_name=req.company_name
        )

        return UserProfileResponse(
            success=True,
            user_id=user_id,
            profile=profile_data
        )
    except ValueError:
        raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to save user profile: {e}")
        raise HTTPException(500, f"Failed to save user profile: {str(e)}")


@app.get("/users/{user_id}/profile")
async def get_user_profile(
    user_id: str,
    auth_user_id: str = Depends(get_current_user_id)
) -> Dict[str, Any]:
    """
    Get saved target business profile for user.
    Requires authenticated Supabase user matching user_id.
    """
    from uuid import UUID
    if auth_user_id != user_id:
        raise HTTPException(status_code=403, detail="Forbidden: You can only access your own profile")

    try:
        user_uuid = UUID(user_id)
        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        profile = await supabase_client.get_user_profile(user_uuid)
        if not profile:
            raise HTTPException(404, f"No user profile found for user: {user_id}")

        return {
            "success": True,
            "user_id": user_id,
            "profile": profile
        }
    except ValueError:
        raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch user profile: {e}")
        raise HTTPException(500, f"Failed to fetch user profile: {str(e)}")


@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze(req: AnalyzeRequest) -> AnalyzeResponse:
    if not queen:
        raise HTTPException(503, "Queen not initialized")

    if not req.message:
        raise HTTPException(400, "message is required")

    if not req.user_id:
        raise HTTPException(400, "user_id is required")

    request_id = f"req_{uuid.uuid4().hex[:10]}"

    # Run the analysis
    result = await queen.run_full_analysis(
        request_id=request_id,
        user_message=req.message,
        user_id=req.user_id,
        industry=req.industry,
        location=req.location,
        audience=req.audience,
    )

    # Save to database (if enabled)
    dashboard_id = None
    if settings.ENABLE_DATABASE:
        try:
            dashboard_id = await queen.save_to_database(
                user_id=req.user_id,
                analysis_result=result,
                company_name=req.company_name,
                email=req.email
            )
            logger.info(f"Analysis results saved to database for user_id: {req.user_id}, dashboard_id: {dashboard_id}")
        except Exception as e:
            logger.error(f"Failed to save to database: {e}")
            # Don't fail the request if DB save fails, just log it

    return AnalyzeResponse(
        request_id=request_id,
        created_at=datetime.utcnow().isoformat(),
        dashboard_metrics=result["dashboard_metrics"],
        agent_outputs=result["agent_outputs"],
        dashboard_id=dashboard_id
    )


@app.post("/register")
async def register_user(
    email: str,
    company_name: str,
    password: str = "test123456"  # Default test password
) -> Dict[str, Any]:
    """
    Register a new user via Supabase Auth and create user profile.
    Returns the user_id (UUID) to use in /analyze endpoint.

    This uses Supabase's Admin Auth API to create users directly.
    """
    import httpx

    try:
        # Step 1: Create user in Supabase Auth using Admin API
        auth_headers = {
            "apikey": settings.SUPABASE_KEY,
            "Authorization": f"Bearer {settings.SUPABASE_KEY}",
            "Content-Type": "application/json"
        }

        auth_payload = {
            "email": email,
            "password": password,
            "email_confirm": True  # Auto-confirm email for testing
        }

        async with httpx.AsyncClient() as client:
            auth_response = await client.post(
                f"{settings.SUPABASE_URL}/auth/v1/admin/users",
                headers=auth_headers,
                json=auth_payload,
                timeout=10.0
            )

            if auth_response.status_code != 200 and auth_response.status_code != 201:
                error_detail = auth_response.json() if auth_response.text else {}
                logger.error(f"Supabase Auth API error: {auth_response.status_code} - {error_detail}")
                raise HTTPException(
                    status_code=auth_response.status_code,
                    detail=f"Failed to create auth user: {error_detail}"
                )

            auth_data = auth_response.json()
            user_id = auth_data.get("id")

            if not user_id:
                raise HTTPException(500, "Failed to get user_id from Supabase Auth response")

            logger.info(f"Created Supabase Auth user: {user_id}")

        # Step 2: Create user profile in our users table
        if settings.ENABLE_DATABASE:
            from uuid import UUID
            await supabase_client.create_user_if_not_exists(
                user_id=UUID(user_id),
                company_name=company_name,
                email=email,
                description=None,
                phone_number=None
            )
            logger.info(f"Created user profile: {user_id}")

        return {
            "success": True,
            "user_id": user_id,
            "email": email,
            "company_name": company_name,
            "message": "User registered successfully. Use this user_id in /analyze endpoint."
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to register user: {e}")
        raise HTTPException(500, f"Registration failed: {str(e)}")


@app.get("/dashboard/{user_id}")
async def get_latest_dashboard(user_id: str) -> Dict[str, Any]:
    """
    Get the latest dashboard entry for a user.

    Args:
        user_id: The UUID of the user

    Returns:
        The most recent dashboard entry with all metrics
    """
    from uuid import UUID

    try:
        # Convert string to UUID
        user_uuid = UUID(user_id)

        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        # Fetch latest dashboard entry
        dashboard = await supabase_client.get_latest_dashboard(user_uuid)

        if not dashboard:
            raise HTTPException(404, f"No dashboard entries found for user: {user_id}")

        return {
            "success": True,
            "user_id": user_id,
            "dashboard": dashboard
        }

    except ValueError:
        raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch dashboard: {e}")
        raise HTTPException(500, f"Failed to fetch dashboard: {str(e)}")


@app.get("/competitors/profiles/{user_id}", response_model=CompetitorProfilesResponse)
@app.get("/competitors/{user_id}/profiles", response_model=CompetitorProfilesResponse)
async def get_competitor_profiles(user_id: str) -> CompetitorProfilesResponse:
    """
    Get all competitor profiles for a user's competitor list.
    Shows full details with watchlist status if already being monitored.

    Args:
        user_id: The UUID of the user

    Returns:
        List of competitor profiles with details and watchlist status
    """
    from uuid import UUID

    try:
        user_uuid = UUID(user_id)

        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        profiles = await supabase_client.get_user_competitor_profiles(user_uuid)

        return CompetitorProfilesResponse(profiles=profiles)

    except ValueError:
        raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch competitor profiles: {e}")
        raise HTTPException(500, f"Failed to fetch competitor profiles: {str(e)}")


@app.get("/competitor/profile/{competitor_id}")
async def get_single_competitor_profile(competitor_id: str) -> Dict[str, Any]:
    """
    Fetch a single competitor profile by UUID.
    """
    from uuid import UUID

    try:
        comp_uuid = UUID(competitor_id)

        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        profile = await supabase_client.get_competitor_profile(competitor_id=comp_uuid)
        if not profile:
            raise HTTPException(404, f"Competitor profile '{competitor_id}' not found")

        return {"profile": profile}

    except ValueError:
        raise HTTPException(400, f"Invalid competitor_id format. Expected UUID, got: {competitor_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch competitor profile: {e}")
        raise HTTPException(500, f"Failed to fetch competitor profile: {str(e)}")


@app.post("/watchlist/{user_id}", response_model=AddToWatchlistResponse)
async def add_to_watchlist(user_id: str, req: AddToWatchlistRequest) -> AddToWatchlistResponse:
    """
    Add a competitor to user's watchlist.
    This triggers the Postgres function which creates an agent_job automatically.

    Args:
        user_id: The UUID of the user
        req: Watchlist configuration (competitor_gst, priority, trigger settings)

    Returns:
        Watchlist ID and confirmation that job was created
    """
    from uuid import UUID

    try:
        user_uuid = UUID(user_id)

        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        # Parse next_run_at if provided
        next_run_at = None
        if req.next_run_at:
            from datetime import datetime as dt
            try:
                next_run_at = dt.fromisoformat(req.next_run_at.replace('Z', '+00:00'))
            except ValueError:
                raise HTTPException(400, "Invalid next_run_at format. Expected ISO datetime string")

        competitor_id = req.competitor_id
        if not competitor_id and req.competitor_gst:
            competitor_id = await supabase_client.get_competitor_id_by_gst(req.competitor_gst)

        if not competitor_id:
            raise HTTPException(400, "Must provide a valid competitor_id or recognized competitor_gst")

        trigger_type = req.trigger_type
        if trigger_type in ["periodic", "interval"]:
            trigger_type = "interval"
        elif trigger_type in ["event_driven", "manual"]:
            trigger_type = "manual"

        watchlist_id = await supabase_client.add_to_watchlist(
            user_id=user_uuid,
            competitor_id=competitor_id,
            competitor_gst=req.competitor_gst,
            priority=req.priority,
            trigger_type=trigger_type,
            trigger_config=req.trigger_config,
            next_run_at=next_run_at
        )

        return AddToWatchlistResponse(
            watchlist_id=watchlist_id,
            message=f"Competitor added to watchlist successfully",
            job_created=True  # Postgres trigger automatically creates the job
        )

    except ValueError as e:
        if "user_id" in str(e):
            raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
        raise HTTPException(400, str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to add to watchlist: {e}")
        raise HTTPException(500, f"Failed to add to watchlist: {str(e)}")


@app.get("/watchlist/{user_id}", response_model=WatchlistResponse)
async def get_watchlist(user_id: str) -> WatchlistResponse:
    """
    Get user's current watchlist with competitor details.

    Args:
        user_id: The UUID of the user

    Returns:
        List of watchlist entries with competitor info
    """
    from uuid import UUID

    try:
        user_uuid = UUID(user_id)

        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        watchlist = await supabase_client.get_user_watchlist(user_uuid)

        return WatchlistResponse(watchlist=watchlist)

    except ValueError:
        raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to fetch watchlist: {e}")
        raise HTTPException(500, f"Failed to fetch watchlist: {str(e)}")


@app.put("/watchlist/{user_id}/{watchlist_id}")
async def update_watchlist(user_id: str, watchlist_id: int, req: UpdateWatchlistRequest) -> Dict[str, Any]:
    """
    Update a watchlist entry (status, priority, trigger config, etc.)

    Args:
        user_id: The UUID of the user
        watchlist_id: The ID of the watchlist entry
        req: Fields to update

    Returns:
        Success message
    """
    from uuid import UUID

    try:
        user_uuid = UUID(user_id)

        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        # Parse next_run_at if provided
        next_run_at = None
        if req.next_run_at:
            from datetime import datetime as dt
            try:
                next_run_at = dt.fromisoformat(req.next_run_at.replace('Z', '+00:00'))
            except ValueError:
                raise HTTPException(400, f"Invalid next_run_at format. Expected ISO datetime string")

        await supabase_client.update_watchlist_entry(
            watchlist_id=watchlist_id,
            user_id=user_uuid,
            status=req.status,
            priority=req.priority,
            trigger_type=req.trigger_type,
            trigger_config=req.trigger_config,
            next_run_at=next_run_at
        )

        return {
            "success": True,
            "message": f"Watchlist entry {watchlist_id} updated successfully"
        }

    except ValueError as e:
        if "user_id" in str(e):
            raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
        raise HTTPException(400, str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update watchlist: {e}")
        raise HTTPException(500, f"Failed to update watchlist: {str(e)}")


@app.delete("/watchlist/{user_id}/{watchlist_id}")
async def delete_from_watchlist(user_id: str, watchlist_id: int) -> Dict[str, Any]:
    """
    Remove a competitor from watchlist.

    Args:
        user_id: The UUID of the user
        watchlist_id: The ID of the watchlist entry to remove

    Returns:
        Success message
    """
    from uuid import UUID

    try:
        user_uuid = UUID(user_id)

        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        await supabase_client.remove_from_watchlist(watchlist_id, user_uuid)

        return {
            "success": True,
            "message": f"Watchlist entry {watchlist_id} removed successfully"
        }

    except ValueError:
        raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to remove from watchlist: {e}")
        raise HTTPException(500, f"Failed to remove from watchlist: {str(e)}")


@app.post("/watchlist/{user_id}/{watchlist_id}/trigger")
async def manually_trigger_watchlist(user_id: str, watchlist_id: int) -> Dict[str, Any]:
    """
    Manually trigger analysis for a watchlist competitor.
    Creates an agent_job immediately regardless of schedule.

    Args:
        user_id: The UUID of the user
        watchlist_id: The ID of the watchlist entry

    Returns:
        Job ID and confirmation
    """
    from uuid import UUID

    try:
        user_uuid = UUID(user_id)

        if not settings.ENABLE_DATABASE:
            raise HTTPException(503, "Database is disabled")

        # Get watchlist entry to get competitor_gst
        watchlist = await supabase_client.get_user_watchlist(user_uuid)
        entry = next((w for w in watchlist if w['id'] == watchlist_id), None)

        if not entry:
            raise HTTPException(404, f"Watchlist entry {watchlist_id} not found")

        # Create manual job
        job_id = await supabase_client.create_manual_job(
            user_id=user_uuid,
            job_type='competitor_watch_agent',
            payload={
                'watchlist_id': watchlist_id,
                'competitor_id': str(entry['competitor_id']) if entry.get('competitor_id') else None,
                'competitor_gst': entry.get('competitor_gst')
            },
            priority=1  # High priority for manual triggers
        )

        return {
            "success": True,
            "job_id": job_id,
            "message": f"Analysis triggered for competitor {entry['competitor_name']}"
        }

    except ValueError:
        raise HTTPException(400, f"Invalid user_id format. Expected UUID, got: {user_id}")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to trigger watchlist: {e}")
        raise HTTPException(500, f"Failed to trigger watchlist: {str(e)}")


chat_runner: CompetitorChatRunner | None = None


@app.post("/chat/competitor", response_model=ChatCompetitorResponse)
async def chat_competitor(req: ChatCompetitorRequest) -> ChatCompetitorResponse:
    """
    Conversational competitive intelligence agent endpoint.
    Retrieves grounded context for a competitor and returns an evidence-backed answer.
    """
    global session_service, chat_runner

    if not req.message or not req.message.strip():
        raise HTTPException(400, "Message cannot be empty")

    if not settings.ENABLE_DATABASE:
        raise HTTPException(503, "Database is required for grounded competitor intelligence")

    # 1. Build tenant-isolated competitor context
    try:
        context = await chat_context_service.build_competitor_context(
            user_id=req.user_id,
            competitor_id=req.competitor_id,
            query_intent=req.message
        )
    except Exception as e:
        logger.error(f"Failed to assemble competitor context: {e}", exc_info=True)
        raise HTTPException(500, "Failed to retrieve competitor context")

    if not context or not context.get("competitor"):
        raise HTTPException(404, f"Competitor profile '{req.competitor_id}' not found")

    competitor_name = context["competitor"].get("name", "Competitor")

    # 2. Lazy init chat runner
    if not chat_runner:
        chat_runner = CompetitorChatRunner(session_service=session_service)

    # 3. Format history for agent
    history_dicts = []
    if req.history:
        for msg in req.history:
            history_dicts.append({"role": msg.role, "content": msg.content})

    # 4. Run grounded conversation
    try:
        result = await chat_runner.chat(
            user_id=str(req.user_id),
            competitor_context=context,
            user_message=req.message.strip(),
            conversation_history=history_dicts
        )
    except Exception as e:
        logger.error(f"Chat agent execution error: {e}", exc_info=True)
        raise HTTPException(500, "Competitor intelligence agent encountered an unexpected error")

    return ChatCompetitorResponse(
        competitor_id=req.competitor_id,
        competitor_name=competitor_name,
        reply=result["reply"],
        grounded_sources=result.get("grounded_sources") or [],
        fresh_data_retrieved=result.get("fresh_data_retrieved", False),
        created_at=datetime.utcnow().isoformat()
    )


dashboard_runner: DashboardIntelRunner | None = None


@app.post("/chat/intel", response_model=ChatDashboardIntelResponse)
async def chat_dashboard_intel(req: ChatDashboardIntelRequest) -> ChatDashboardIntelResponse:
    """
    Conversational competitive intelligence agent for the user's entire competitive landscape.
    Assembles all tracked/discovered competitors and returns a holistic, multi-competitor answer.
    """
    global session_service, dashboard_runner

    if not req.message or not req.message.strip():
        raise HTTPException(400, "Message cannot be empty")

    if not settings.ENABLE_DATABASE:
        raise HTTPException(503, "Database is required for landscape intelligence")

    # 1. Build tenant-isolated full-landscape dashboard context
    try:
        context = await chat_context_service.build_dashboard_intel_context(user_id=req.user_id)
    except Exception as e:
        logger.error(f"Failed to assemble dashboard intelligence context: {e}", exc_info=True)
        raise HTTPException(500, "Failed to retrieve landscape intelligence context")

    # 2. Lazy init dashboard runner
    if not dashboard_runner:
        dashboard_runner = DashboardIntelRunner(session_service=session_service)

    # 3. Format history for agent
    history_dicts = []
    if req.history:
        for msg in req.history:
            history_dicts.append({"role": msg.role, "content": msg.content})

    # 4. Run multi-competitor conversation
    try:
        result = await dashboard_runner.chat(
            user_id=str(req.user_id),
            dashboard_context=context,
            user_message=req.message.strip(),
            conversation_history=history_dicts
        )
    except Exception as e:
        logger.error(f"Dashboard intelligence agent execution error: {e}", exc_info=True)
        raise HTTPException(500, "Dashboard intelligence agent encountered an unexpected error")

    return ChatDashboardIntelResponse(
        user_id=req.user_id,
        reply=result["reply"],
        competitors_analyzed=result.get("competitors_analyzed") or [],
        grounded_sources=result.get("grounded_sources") or [],
        fresh_data_retrieved=result.get("fresh_data_retrieved", False),
        created_at=datetime.utcnow().isoformat()
    )


@app.get("/api/geocode")
async def geocode_endpoint(location: str) -> Dict[str, Any]:
    """
    Open cached geocoding endpoint for competitor geographic positioning.
    Returns real coordinates or honest 'unavailable' status without fake offsets.
    """
    from app.services.geocoding_service import geocoding_service
    return await geocoding_service.geocode_location(location)


@app.get("/health")
async def health() -> Dict[str, Any]:
    return {"status": "ok", "ts": datetime.utcnow().isoformat()}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)

