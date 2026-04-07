/**
 * CRM Constants for Job Search Bot Dashboard
 *
 * Additional UI constants for application stages.
 * Note: STAGE_COLORS, STAGE_LABELS, and STAGE_TRANSITIONS are in constants.ts
 *
 * This file adds:
 * - STAGE_ORDER (for Kanban column ordering)
 * - STAGE_ICONS (emoji markers)
 *
 * Re-exports from constants.ts for convenience.
 */

import type { ApplicationStage } from './crm-types'
export { STAGE_COLORS, STAGE_LABELS, STAGE_TRANSITIONS } from './constants'

// ============================================================================
// STAGE DISPLAY ORDER
// ============================================================================

/** Order of stages for Kanban column display (lower = first) */
export const STAGE_ORDER: Record<ApplicationStage, number> = {
    saved: 0,
    applied: 1,
    screening: 2,
    interview: 3,
    offer: 4,
    accepted: 5,
    declined: 6,
    rejected_app: 7,
    rejected_interview: 8,
    withdrawn: 9,
}

// ============================================================================
// STAGE ICONS
// ============================================================================

/** Emoji icons for each stage */
export const STAGE_ICONS: Record<ApplicationStage, string> = {
    saved: '📌',
    applied: '📤',
    screening: '📋',
    interview: '🎤',
    offer: '🎉',
    accepted: '✅',
    declined: '⏸️',
    rejected_app: '❌',
    rejected_interview: '🚫',
    withdrawn: '🚪',
}
