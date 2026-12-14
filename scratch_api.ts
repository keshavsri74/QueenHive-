// Backend API Client for QueenHive

const API_BASE_URL = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8080';

export interface AnalyzeRequest {
  message: string;
  user_id: string;
  company_name?: string;
  email?: string;
  industry?: string;
  location?: string;
  audience?: string;
}

export interface DashboardMetrics {
  market_share?: number;
  competitor_activity: string;
  sentiment_score: number;
  new_entrants?: number;
  context?: string;
}

export interface AnalyzeResponse {
  request_id: string;
  created_at: string;
  dashboard_metrics: DashboardMetrics;
  agent_outputs: Record<string, unknown>;
  dashboard_id?: number;
}

export interface DashboardResponse {
  success: boolean;
  user_id: string;
  dashboard: {
    id: number;
    user_id: string;
    market_share?: number;
    competitor_activity: string;
    sentiment_score: number;
    new_entrants?: number;
    context?: string;
    agent_intel?: Record<string, unknown>;
    market_positioning?: Record<string, unknown>;
    created_at: string;
  };
}

// Watchlist interfaces
export interface CompetitorProfile {
  competitor_id: string;
  competitor_gst?: string | null;
  competitor_name: string;
  normalized_name?: string;
  location?: string;
  canonical_domain?: string | null;
  competitor_description?: string;
  competitor_data?: {
    website?: string;
    industry?: string;
    location?: string;
    revenue?: number;
    employee_count?: number;
    [key: string]: unknown;
  };
  last_updated?: string;
  is_watched?: boolean;
  watchlist_id?: number;
  // Joined fields
  list_name?: string;
  added_at?: string;
  watchlist_status?: string;
}

export interface CompetitorProfilesResponse {
  profiles: CompetitorProfile[];
}

export type WatchlistTriggerType = 'interval' | 'cron' | 'manual';

export function normalizeTriggerType(trigger?: string): WatchlistTriggerType {
  if (!trigger) return 'interval';
  const t = trigger.toLowerCase();
  if (t === 'periodic' || t === 'interval') return 'interval';
  if (t === 'cron') return 'cron';
  if (t === 'manual' || t === 'event_driven') return 'manual';
  return 'interval';
}

export interface AddToWatchlistRequest {
  competitor_id?: string;
  competitor_gst?: string | null;
  priority?: number;
  trigger_type?: WatchlistTriggerType | string;
  trigger_config?: Record<string, unknown>;
  next_run_at?: string;
}

export interface AddToWatchlistResponse {
  watchlist_id: number;
  message: string;
  job_created: boolean;
}

export interface WatchlistEntry {
  id: number;
  user_id: string;
  competitor_id?: string;
  competitor_gst?: string | null;
  priority: number;
  trigger_type: string;
  trigger_config?: Record<string, unknown>;
  next_run_at?: string;
  last_analyzed_at?: string;
  status: 'active' | 'analyzing' | 'alert' | 'paused' | string;
  created_at: string;
  updated_at: string;
  competitor_name?: string;
  normalized_name?: string;
  canonical_domain?: string | null;
  location?: string;
  competitor_description?: string;
  profile_last_updated?: string;
}

export interface WatchlistResponse {
  watchlist: WatchlistEntry[];
}

export interface UpdateWatchlistRequest {
  priority?: number;
  trigger_type?: string;
  trigger_config?: Record<string, unknown>;
  next_run_at?: string;
  status?: 'active' | 'analyzing' | 'alert' | 'paused' | string;
}

export interface TriggerAnalysisResponse {
  message: string;
  job_id?: number;
}

/**
 * Check if backend is healthy
 */
export async function checkHealth(): Promise<{ status: string; ts: string }> {
  const response = await fetch(`${API_BASE_URL}/health`);
  if (!response.ok) {
    throw new Error('Backend health check failed');
  }
  return response.json();
}

/**
 * Run competitor analysis
 */
export async function runAnalysis(data: AnalyzeRequest): Promise<AnalyzeResponse> {
  const response = await fetch(`${API_BASE_URL}/analyze`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(data),
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || 'Analysis failed');
  }

  return response.json();
}

/**
 * Get latest dashboard for a user
 */
export async function getLatestDashboard(userId: string): Promise<DashboardResponse> {
  const response = await fetch(`${API_BASE_URL}/dashboard/${userId}`);

  if (!response.ok) {
    if (response.status === 404) {
      throw new Error('No dashboard entries found');
    }
    const error = await response.json();
    throw new Error(error.detail || 'Failed to fetch dashboard');
  }

  return response.json();
}

// Watchlist API functions

/**
 * Get all competitor profiles with watchlist status
 */
export async function getCompetitorProfiles(userId: string): Promise<CompetitorProfilesResponse> {
  const response = await fetch(`${API_BASE_URL}/competitors/profiles/${userId}`);

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || 'Failed to fetch competitor profiles');
  }

  return response.json();
}

/**
 * Get single competitor profile by ID
 */
export async function getCompetitorProfileById(competitorId: string): Promise<{ profile: CompetitorProfile }> {
  const response = await fetch(`${API_BASE_URL}/competitor/profile/${competitorId}`);

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || 'Failed to fetch competitor profile');
  }

  return response.json();
}

/**
 * Add a competitor to watchlist
 */
export async function addToWatchlist(
  userId: string,
  data: AddToWatchlistRequest
): Promise<AddToWatchlistResponse> {
  const payload = {
    ...data,
    trigger_type: normalizeTriggerType(data.trigger_type),
  };

  const response = await fetch(`${API_BASE_URL}/watchlist/${userId}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || 'Failed to add to watchlist');
  }

  return response.json();
}

/**
 * Get user's watchlist
 */
export async function getUserWatchlist(userId: string): Promise<WatchlistResponse> {
  const response = await fetch(`${API_BASE_URL}/watchlist/${userId}`);

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || 'Failed to fetch watchlist');
  }

  return response.json();
}

/**
 * Update a watchlist entry
 */
export async function updateWatchlistEntry(
  userId: string,
  watchlistId: number,
  data: UpdateWatchlistRequest
): Promise<{ message: string }> {
  const payload = {
    ...data,
    trigger_type: data.trigger_type ? normalizeTriggerType(data.trigger_type) : undefined,
  };

  const response = await fetch(`${API_BASE_URL}/watchlist/${userId}/${watchlistId}`, {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || 'Failed to update watchlist entry');
  }

  return response.json();
}

/**
 * Remove a competitor from watchlist
 */
export async function removeFromWatchlist(
  userId: string,
  watchlistId: number
): Promise<{ message: string }> {
  const response = await fetch(`${API_BASE_URL}/watchlist/${userId}/${watchlistId}`, {
    method: 'DELETE',
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || 'Failed to remove from watchlist');
  }

  return response.json();
}

/**
 * Manually trigger analysis for a watchlist entry
 */
export async function triggerWatchlistAnalysis(
  userId: string,
  watchlistId: number
): Promise<TriggerAnalysisResponse> {
  const response = await fetch(`${API_BASE_URL}/watchlist/${userId}/${watchlistId}/trigger`, {
    method: 'POST',
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || 'Failed to trigger analysis');
  }

  return response.json();
}

// ==================== COMPETITOR CHAT AGENT API ====================

export interface ChatMessage {
  role: 'user' | 'assistant' | 'system';
  content: string;
}

export interface ChatCompetitorRequest {
  user_id: string;
  competitor_id: string;
  message: string;
  history?: ChatMessage[];
}

export interface ChatCompetitorResponse {
  competitor_id: string;
  competitor_name: string;
  reply: string;
  grounded_sources: string[];
  fresh_data_retrieved: boolean;
  created_at: string;
}

/**
 * Chat with the Queen-Hive Conversational Competitor Intelligence Agent
 */
export async function chatWithCompetitor(
  request: ChatCompetitorRequest
): Promise<ChatCompetitorResponse> {
  const response = await fetch(`${API_BASE_URL}/chat/competitor`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(request),
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || 'Failed to communicate with competitor intelligence agent');
  }

  return response.json();
}

// ==================== DASHBOARD INTEL AGENT API ====================

export interface ChatDashboardIntelRequest {
  user_id: string;
  message: string;
  history?: ChatMessage[];
}

export interface ChatDashboardIntelResponse {
  user_id: string;
  reply: string;
  competitors_analyzed: string[];
  grounded_sources: string[];
  fresh_data_retrieved: boolean;
  created_at: string;
}

/**
 * Chat with the Queen-Hive Autonomous Dashboard Conversational Intelligence Agent
 */
export async function chatWithDashboardIntel(
  request: ChatDashboardIntelRequest
): Promise<ChatDashboardIntelResponse> {
  const response = await fetch(`${API_BASE_URL}/chat/intel`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(request),
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || 'Failed to communicate with dashboard intelligence agent');
  }

  return response.json();
}


export interface UserProfileData {
  description: string;
  industry?: string;
  location?: string;
  audience?: string;
  company_name?: string;
  updated_at?: string;
}

export interface UserProfileResponse {
  success: boolean;
  user_id: string;
  profile: UserProfileData;
}

export async function saveUserProfile(
  userId: string,
  data: UserProfileData,
  token?: string
): Promise<UserProfileResponse> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE_URL}/users/${userId}/profile`, {
    method: "POST",
    headers,
    body: JSON.stringify(data),
  });

  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "Failed to save business profile");
  }

  return response.json();
}

export async function getUserProfile(userId: string, token?: string): Promise<UserProfileResponse> {
  const headers: Record<string, string> = {};
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE_URL}/users/${userId}/profile`, {
    headers,
  });

  if (!response.ok) {
    if (response.status === 404) {
      throw new Error("No saved profile found");
    }
    const error = await response.json().catch(() => ({}));
    throw new Error(error.detail || "Failed to fetch business profile");
  }

  return response.json();
}
