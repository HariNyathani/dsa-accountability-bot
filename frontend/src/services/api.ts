import { readJson } from "./read";
/* ──────────────────────────────────────────────────────────────────────────
   Centralized API client — single point of contact with FastAPI backend.
   In dev, Vite proxies /api → http://localhost:8000.
   In production, set VITE_API_BASE_URL to the deployed API URL.
   ────────────────────────────────────────────────────────────────────────── */

const BASE = import.meta.env.VITE_API_BASE_URL ?? "/api";

class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

/**
 * FastAPI returns `detail` either as a string (plain errors) or as an object
 * `{ code, message }` (e.g. the SRS_NOT_ENROLLED 403). Normalize both into a
 * throwable ApiError that carries an optional machine-readable `code`.
 */
function toApiError(body: any, res: Response): ApiError {
  const detail = body?.detail;
  if (detail && typeof detail === "object") {
    const code: string | undefined = detail.code;
    const message: string = detail.message ?? detail.code ?? res.statusText;
    return new ApiError(message, res.status, code);
  }
  return new ApiError(detail ?? body?.error ?? res.statusText, res.status);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${BASE}${path}`;
  if (!init?.method || init.method.toUpperCase() === "GET") {
    const { response, body } = await readJson(url, init);
    if (!response.ok) throw toApiError(body, response);
    return body;
  }
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...init?.headers },
    credentials: "include",
    ...init,
  });

  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw toApiError(body, res);
  }

  return res.json();
}

// Read-only data endpoints, including owner-only progress.
async function dataRequest<T>(path: string, init?: RequestInit): Promise<{ data: T }> {
  const { response, body } = await readJson(BASE + path, init);
  if (!response.ok) throw toApiError(body, response);
  if (body?.data == null) throw new Error("Missing response data");
  return body;
}

// ── Typed endpoint helpers ──────────────────────────────────────────────────

import type {
  APIResponse,
  PaginatedResponse,
  HealthCheck,
  SystemStatus,
  UserBase,
  UserDetail,
  UserStats,
  UserStreak,
  UserTopics,
  UserActivityResponse,
  UserDifficulty,
  DashboardAggregateResponse,
  LeaderboardResponse,
  PlatformOverview,
  TopicAnalytics,
  ActivityAnalytics,
  SummaryHistory,
  WeeklyReport,
  ReminderSchedule,
  HeatmapResponse,
} from "../types";

export const api = {
  // Health
  health: (init?: RequestInit) => request<APIResponse<HealthCheck>>("/health", init),
  status: (init?: RequestInit) => request<APIResponse<SystemStatus>>("/status", init),

  // User profile and progress
  users: (page = 1, perPage = 50, init?: RequestInit) =>
    request<PaginatedResponse<UserBase>>(`/users?page=${page}&per_page=${perPage}`, init),
  user: (id: string, init?: RequestInit) => dataRequest<UserDetail>(`/users/${id}`, init),
  userStats: (id: string, init?: RequestInit) => dataRequest<UserStats>(`/users/${id}/stats`, init),
  userStreak: (id: string, init?: RequestInit) => dataRequest<UserStreak>(`/users/${id}/streak`, init),
  userTopics: (id: string, init?: RequestInit) => dataRequest<UserTopics>(`/users/${id}/topics`, init),
  userDifficulty: (id: string, init?: RequestInit) => dataRequest<UserDifficulty>(`/users/${id}/difficulty`, init),
  userActivity: (id: string, init?: RequestInit) => dataRequest<UserActivityResponse>(`/users/${id}/activity`, init),
  heatmap: (id: string, init?: RequestInit) => dataRequest<HeatmapResponse>(`/users/${id}/heatmap`, init),
  dashboardAggregate: (id: string, init?: RequestInit) => dataRequest<DashboardAggregateResponse>(`/users/${id}/dashboard-aggregate`, init),

  // Username (vanity handle)
  checkUsername: (username: string, init?: RequestInit) =>
    request<APIResponse<{ available: boolean; reason?: string }>>(`/users/check-username/${username}`, init),
  updateUsername: (userId: string, username: string, init?: RequestInit) =>
    request<APIResponse<UserDetail>>(`/users/settings/username`, {
      method: "PUT",
      body: JSON.stringify({ user_id: userId, username }),
      ...init,
    }),

  // Leaderboard
  leaderboard: (sortBy = "streak", limit = 25, init?: RequestInit) =>
    request<APIResponse<LeaderboardResponse>>(
      `/leaderboard?sort_by=${sortBy}&limit=${limit}`,
      init
    ),

  // Analytics
  overview: (init?: RequestInit) => request<APIResponse<PlatformOverview>>("/analytics/overview", init),
  topics: (limit = 20, init?: RequestInit) =>
    request<APIResponse<TopicAnalytics>>(`/analytics/topics?limit=${limit}`, init),
  activity: (period = "30d", init?: RequestInit) =>
    request<APIResponse<ActivityAnalytics>>(`/analytics/activity?period=${period}`, init),

  // Summaries
  summaries: (userId: string, init?: RequestInit) =>
    request<APIResponse<SummaryHistory>>(`/summaries/${userId}`, init),
  weeklyReport: (userId: string, week = "last", init?: RequestInit) =>
    request<APIResponse<WeeklyReport>>(`/weekly-report/${userId}?week=${week}`, init),

  // Reminders
  reminders: (userId: string, init?: RequestInit) =>
    request<APIResponse<ReminderSchedule>>(`/reminders/${userId}`, init),

  updateEmail: (userId: string, email: string, init?: RequestInit) =>
    request<APIResponse<UserDetail>>(`/users/${userId}/email`, { method: "PUT", body: JSON.stringify({ email }), ...init }),

  updateTimezone: (userId: string, timezone: string, init?: RequestInit) =>
    request<APIResponse<UserDetail>>(`/users/${userId}/timezone`, { method: "PUT", body: JSON.stringify({ timezone }), ...init }),

  // User self-toggle — PATCH /users/{userId}/settings/srs
  updateSrsEnrollment: (userId: string, enrolled: boolean, init?: RequestInit) =>
    request<APIResponse<UserDetail>>(`/users/${userId}/settings/srs`, {
      method: "PATCH",
      body: JSON.stringify({ enrolled }),
      ...init,
    }),

  getExportUrl: (userId: string) => `${BASE}/users/${userId}/export`,

  // Revision Bank
  getDueRevisionItems: (init?: RequestInit) => request<any>("/progress/revision/due", init),
  getAllRevisionItems: (page = 1, limit = 10, init?: RequestInit) =>
    request<any>(`/progress/revision/all?page=${page}&limit=${limit}`, init),
  // Admin Panel — protected by require_admin on the backend
  adminUsers: (init?: RequestInit) => request<APIResponse<{ users: any[]; total: number }>>("/admin/users", init),

  // Admin SRS controls — POST /admin/users/{userId}/srs-enroll|srs-unenroll
  adminSrsEnroll: (userId: string, init?: RequestInit) =>
    request<APIResponse<{ status: string; message: string; user_id?: string }>>(
      `/admin/users/${userId}/srs-enroll`,
      { method: "POST", ...init }
    ),
  adminSrsUnenroll: (userId: string, init?: RequestInit) =>
    request<APIResponse<{ status: string; message: string; user_id?: string }>>(
      `/admin/users/${userId}/srs-unenroll`,
      { method: "POST", ...init }
    ),
  adminMissedToday: (init?: RequestInit) => request<APIResponse<{ users: any[]; total: number }>>("/admin/missed-today", init),
  adminSudoLog: (data: { user_id: string; topic: string; count: number; difficulty: string; target_date?: string }, init?: RequestInit) =>
    request<APIResponse<{ status: string; message: string; user_id?: string }>>("/admin/sudo-log", {
      method: "POST", body: JSON.stringify(data),
      ...init,
    }),
  adminSudoRestDay: (userId: string, targetDate?: string, init?: RequestInit) =>
    request<APIResponse<{ status: string; message: string; user_id?: string }>>("/admin/sudo-rest", {
      method: "POST",
      body: JSON.stringify({ user_id: userId, ...(targetDate ? { target_date: targetDate } : {}) }),
      ...init,
    }),
  adminUndo: (userId: string, init?: RequestInit) =>
    request<APIResponse<{ status: string; message: string; user_id?: string }>>("/admin/undo", {
      method: "POST", body: JSON.stringify({ user_id: userId }),
      ...init,
    }),
  adminForceSummary: (broadcastToDiscord = false, init?: RequestInit) =>
    request<APIResponse<{ status: string; message: string }>>("/admin/force-summary", {
      method: "POST", body: JSON.stringify({ broadcast_to_discord: broadcastToDiscord }),
      ...init,
    }),
};

// One instance per mounted form. Acknowledged saves always end the action.
export function createSubmissionClient() {
  const pending = new Map<string, { body: string; id: string }>();
  async function submit(path: string, body: string) {
    const previous = pending.get(path);
    const action = previous?.body === body ? previous : { body, id: crypto.randomUUID() };
    pending.set(path, action);
    const finish = () => {
      if (pending.get(path) === action) pending.delete(path);
    };
    try {
      const response = await request<APIResponse<any>>(path, {
        method: "POST", body,
        headers: { "Content-Type": "application/json", "Idempotency-Key": action.id },
      });
      finish();
      return response;
    } catch (error) {
      if (error instanceof ApiError && error.status >= 400 && error.status < 500 &&
          ![408, 429].includes(error.status)) finish();
      throw error;
    }
  }

  return {
    // Progress
    logProgress: (data: { intent_type: string, topics: { canonical_topic: string, question_count: number, difficulty?: string }[], note?: string, target_date?: string }) =>
      submit("/progress", JSON.stringify(data)),

    logRestDay: () =>
      submit("/progress/rest", JSON.stringify({})),

    logPlatformProblem: (data: { platform: string; problem_identifier: string; confidence?: number | null }) =>
      submit("/progress/platform", JSON.stringify(data)),

    submitRevisionReview: (data: { problem_id: number; confidence: number }) =>
      submit("/progress/revision/review", JSON.stringify(data)),
  };
}
