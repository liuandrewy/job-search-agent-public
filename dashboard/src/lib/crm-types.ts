/**
 * CRM Types for Job Search Bot Dashboard
 *
 * Type definitions for the CRM pipeline layer including:
 * - Application stages and state machine
 * - Application records
 * - Activity log entries
 * - API payloads
 */

// ============================================================================
// STAGE TYPES
// ============================================================================

/** Active stages where the application is still in progress */
export const ACTIVE_STAGES = ['saved', 'applied', 'screening', 'interview', 'offer'] as const;

/** Terminal stages where the application has concluded */
export const TERMINAL_STAGES = ['accepted', 'declined', 'rejected_app', 'rejected_interview', 'withdrawn'] as const;

/** All possible application stages */
export const ALL_STAGES = [...ACTIVE_STAGES, ...TERMINAL_STAGES] as const;

/** Type for active (in-progress) stages */
export type ActiveStage = typeof ACTIVE_STAGES[number];

/** Type for terminal (concluded) stages */
export type TerminalStage = typeof TERMINAL_STAGES[number];

/** Type for any application stage */
export type ApplicationStage = typeof ALL_STAGES[number];

// ============================================================================
// APPLICATION TYPE
// ============================================================================

/** How the application was created */
export type ApplicationSource = 'manual' | 'agent';

/** A job application in the CRM pipeline */
export interface Application {
    id: string;
    job_id: string | null;
    company_name: string;
    role_title: string;
    apply_url: string | null;
    stage: ApplicationStage;
    source: ApplicationSource;
    resume_version: string | null;
    recruiter_name: string | null;
    recruiter_email: string | null;
    hiring_manager_name: string | null;
    salary_offer: string | null;
    salary_min: number | null;
    salary_max: number | null;
    bonus_pct: number | null;
    equity_notes: string | null;
    created_at: string;
    updated_at: string;
    applied_at: string | null;
    rejected_at: string | null;
    offer_at: string | null;
    closed_at: string | null;
    notes_summary: string | null;
}

// ============================================================================
// ACTIVITY LOG TYPES
// ============================================================================

/** Types of events that can be logged in the activity log */
export type ActivityEventType =
    | 'stage_change'
    | 'note'
    | 'interview_log'
    | 'metadata_update';

/** An entry in the application activity log */
export interface ActivityLogEntry {
    id: string;
    application_id: string;
    event_type: ActivityEventType;
    content: string | null;
    old_value: string | null;
    new_value: string | null;
    metadata: Record<string, unknown> | null;
    created_at: string;
}

// ============================================================================
// API PAYLOAD TYPES
// ============================================================================

/** Payload for creating a new application */
export interface CreateApplicationPayload {
    job_id?: string;
    company_name: string;
    role_title: string;
    apply_url?: string;
    stage?: ApplicationStage;
    notes?: string;
    source?: 'agent' | 'manual';
}

/** Payload for updating an existing application */
export interface UpdateApplicationPayload {
    stage?: ApplicationStage;
    recruiter_name?: string;
    recruiter_email?: string;
    hiring_manager_name?: string;
    salary_offer?: string;
    salary_min?: number | null;
    salary_max?: number | null;
    bonus_pct?: number | null;
    equity_notes?: string;
    resume_version?: string;
}

/** Payload for adding a note to an application */
export interface AddNotePayload {
    content: string;
}

// ============================================================================
// COMPUTED TYPES (FOR UI)
// ============================================================================

/** Duration spent in each stage */
export type StageDurations = Partial<Record<ApplicationStage, number>>;

/** Application with computed metadata for UI display */
export interface ApplicationWithMeta extends Application {
    /** Number of days the application has been in the current stage */
    days_in_stage: number;
    /** Content of the most recent activity log entry */
    latest_activity: string | null;
    /** Total number of activity log entries */
    activity_count: number;
    /** Previous stage (for revert functionality) */
    previous_stage: ApplicationStage | null;
    /** Days spent in each stage (including current) */
    stage_durations: StageDurations;
    /** Judge verdict (e.g., 'strong_fit', 'good_fit', 'marginal', 'poor_fit') */
    judge_verdict: string | null;
    /** Judge adjusted coverage score (0-100) */
    judge_coverage: number | null;
    /** Judge one-liner summary of the role */
    judge_one_liner: string | null;
}
