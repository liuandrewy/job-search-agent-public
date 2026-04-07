/**
 * CRM Constants for Job Search Bot Dashboard
 */

import type { ApplicationStage } from './crm-types';

// ============================================================================
// STAGE COLORS (Tailwind classes)
// ============================================================================

export const STAGE_COLORS: Record<ApplicationStage, { bg: string; text: string; border: string }> = {
    saved: { bg: 'bg-gray-100', text: 'text-gray-700', border: 'border-gray-400' },
    applied: { bg: 'bg-blue-100', text: 'text-blue-700', border: 'border-blue-400' },
    screening: { bg: 'bg-amber-100', text: 'text-amber-700', border: 'border-amber-400' },
    interview: { bg: 'bg-purple-100', text: 'text-purple-700', border: 'border-purple-400' },
    offer: { bg: 'bg-green-100', text: 'text-green-700', border: 'border-green-400' },
    accepted: { bg: 'bg-emerald-100', text: 'text-emerald-700', border: 'border-emerald-400' },
    declined: { bg: 'bg-slate-100', text: 'text-slate-600', border: 'border-slate-400' },
    rejected_app: { bg: 'bg-red-100', text: 'text-red-700', border: 'border-red-400' },
    rejected_interview: { bg: 'bg-orange-100', text: 'text-orange-700', border: 'border-orange-400' },
    withdrawn: { bg: 'bg-slate-100', text: 'text-slate-600', border: 'border-slate-400' },
};

// ============================================================================
// STAGE LABELS
// ============================================================================

export const STAGE_LABELS: Record<ApplicationStage, string> = {
    saved: 'Saved',
    applied: 'Applied',
    screening: 'Screening',
    interview: 'Interview',
    offer: 'Offer',
    accepted: 'Accepted',
    declined: 'Declined',
    rejected_app: 'Rejected (App)',
    rejected_interview: 'Rejected (INT)',
    withdrawn: 'Withdrawn',
};

// ============================================================================
// STAGE TRANSITIONS (valid next stages for each stage)
// ============================================================================

export const STAGE_TRANSITIONS: Record<ApplicationStage, ApplicationStage[]> = {
    saved: ['applied', 'rejected_app', 'withdrawn'],
    applied: ['screening', 'interview', 'rejected_app', 'withdrawn'],
    screening: ['interview', 'rejected_interview', 'withdrawn'],
    interview: ['offer', 'rejected_interview', 'withdrawn'],
    offer: ['accepted', 'declined'],
    // Allow reactivating from terminal states
    accepted: ['withdrawn'],
    declined: ['saved', 'applied', 'screening', 'interview'],
    rejected_app: ['saved', 'applied', 'screening', 'interview'],
    rejected_interview: ['saved', 'applied', 'screening', 'interview'],
    withdrawn: ['saved', 'applied', 'screening', 'interview'],
};

// ============================================================================
// MINI-KANBAN COLORS (Tailwind classes for the kanban strip columns)
// ============================================================================

export const MINI_KANBAN_COLORS: Record<ApplicationStage, {
    headerBg: string;
    headerBorder: string;
    label: string;
    countBg: string;
    countText: string;
    initialBg: string;
    initialText: string;
    activeBorder: string;
}> = {
    saved: {
        headerBg: 'bg-gray-400',
        headerBorder: 'border-gray-400',
        label: 'text-gray-600',
        countBg: 'bg-gray-100',
        countText: 'text-gray-500',
        initialBg: 'bg-gray-100',
        initialText: 'text-gray-500',
        activeBorder: 'border-gray-500',
    },
    applied: {
        headerBg: 'bg-blue-500',
        headerBorder: 'border-blue-500',
        label: 'text-blue-600',
        countBg: 'bg-blue-50',
        countText: 'text-blue-600',
        initialBg: 'bg-blue-50',
        initialText: 'text-blue-600',
        activeBorder: 'border-blue-400',
    },
    screening: {
        headerBg: 'bg-amber-500',
        headerBorder: 'border-amber-500',
        label: 'text-amber-600',
        countBg: 'bg-amber-50',
        countText: 'text-amber-600',
        initialBg: 'bg-amber-50',
        initialText: 'text-amber-600',
        activeBorder: 'border-amber-400',
    },
    interview: {
        headerBg: 'bg-purple-500',
        headerBorder: 'border-purple-500',
        label: 'text-purple-600',
        countBg: 'bg-purple-50',
        countText: 'text-purple-600',
        initialBg: 'bg-purple-50',
        initialText: 'text-purple-600',
        activeBorder: 'border-purple-400',
    },
    offer: {
        headerBg: 'bg-green-500',
        headerBorder: 'border-green-500',
        label: 'text-green-600',
        countBg: 'bg-green-50',
        countText: 'text-green-600',
        initialBg: 'bg-green-50',
        initialText: 'text-green-600',
        activeBorder: 'border-green-400',
    },
    accepted: {
        headerBg: 'bg-emerald-500',
        headerBorder: 'border-emerald-500',
        label: 'text-emerald-600',
        countBg: 'bg-emerald-50',
        countText: 'text-emerald-600',
        initialBg: 'bg-emerald-50',
        initialText: 'text-emerald-500',
        activeBorder: 'border-emerald-400',
    },
    declined: {
        headerBg: 'bg-slate-400',
        headerBorder: 'border-slate-400',
        label: 'text-slate-500',
        countBg: 'bg-slate-100',
        countText: 'text-slate-500',
        initialBg: 'bg-slate-100',
        initialText: 'text-slate-400',
        activeBorder: 'border-slate-400',
    },
    rejected_app: {
        headerBg: 'bg-red-400',
        headerBorder: 'border-red-400',
        label: 'text-red-500',
        countBg: 'bg-red-50',
        countText: 'text-red-500',
        initialBg: 'bg-red-50',
        initialText: 'text-red-400',
        activeBorder: 'border-red-400',
    },
    rejected_interview: {
        headerBg: 'bg-orange-400',
        headerBorder: 'border-orange-400',
        label: 'text-orange-500',
        countBg: 'bg-orange-50',
        countText: 'text-orange-500',
        initialBg: 'bg-orange-50',
        initialText: 'text-orange-400',
        activeBorder: 'border-orange-400',
    },
    withdrawn: {
        headerBg: 'bg-slate-300',
        headerBorder: 'border-slate-300',
        label: 'text-slate-400',
        countBg: 'bg-slate-100',
        countText: 'text-slate-400',
        initialBg: 'bg-slate-100',
        initialText: 'text-slate-400',
        activeBorder: 'border-slate-400',
    },
};

// ============================================================================
// CHEVRON COLORS (HEX values for inline styles on clip-path elements)
// ============================================================================

export const CHEVRON_COLORS: Record<ApplicationStage, {
    current: string;
    currentText: string;
    past: string;
    pastText: string;
    future: string;
    futureText: string;
    hover: string;
}> = {
    saved: {
        current: '#9ca3af',
        currentText: '#ffffff',
        past: '#e5e7eb',
        pastText: '#9ca3af',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#d1d5db',
    },
    applied: {
        current: '#60a5fa',
        currentText: '#ffffff',
        past: '#dbeafe',
        pastText: '#7eaee8',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#bfdbfe',
    },
    screening: {
        current: '#fbbf24',
        currentText: '#ffffff',
        past: '#fef3c7',
        pastText: '#c09327',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#fde68a',
    },
    interview: {
        current: '#a78bfa',
        currentText: '#ffffff',
        past: '#ede9fe',
        pastText: '#9a80e0',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#ddd6fe',
    },
    offer: {
        current: '#4ade80',
        currentText: '#ffffff',
        past: '#dcfce7',
        pastText: '#5ab873',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#bbf7d0',
    },
    accepted: {
        current: '#34d399',
        currentText: '#ffffff',
        past: '#d1fae5',
        pastText: '#4fba8a',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#a7f3d0',
    },
    declined: {
        current: '#94a3b8',
        currentText: '#ffffff',
        past: '#e2e8f0',
        pastText: '#8593a5',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#cbd5e1',
    },
    rejected_app: {
        current: '#ef4444',
        currentText: '#ffffff',
        past: '#fee2e2',
        pastText: '#d4706e',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#fecaca',
    },
    rejected_interview: {
        current: '#f97316',
        currentText: '#ffffff',
        past: '#ffedd5',
        pastText: '#c2410c',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#fed7aa',
    },
    withdrawn: {
        current: '#94a3b8',
        currentText: '#ffffff',
        past: '#e2e8f0',
        pastText: '#8593a5',
        future: '#f3f4f6',
        futureText: '#c0c5cc',
        hover: '#cbd5e1',
    },
};

// ============================================================================
// STAGE DOT COLORS (HEX values for dropdown dots and timeline dots)
// ============================================================================

export const STAGE_DOT_COLORS: Record<ApplicationStage, string> = {
    saved: '#6b7280',
    applied: '#3b82f6',
    screening: '#f59e0b',
    interview: '#8b5cf6',
    offer: '#22c55e',
    accepted: '#10b981',
    declined: '#64748b',
    rejected_app: '#ef4444',
    rejected_interview: '#f97316',
    withdrawn: '#9ca3af',
};
