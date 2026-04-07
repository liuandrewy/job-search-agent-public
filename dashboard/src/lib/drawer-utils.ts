/**
 * Shared utility functions for the application drawer.
 *
 * Extracted from application-drawer.tsx so other components
 * (e.g. timeline, activity feed) can reuse them.
 */

import type { ActivityLogEntry, ActivityEventType } from './crm-types';

/**
 * Returns a human-readable relative time string (e.g. "3m ago", "2d ago").
 * Falls back to a locale date string for anything older than 7 days.
 */
export function timeAgo(dateString: string): string {
    const seconds = Math.floor((Date.now() - new Date(dateString).getTime()) / 1000);
    if (seconds < 60) return 'just now';
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
    if (seconds < 604800) return `${Math.floor(seconds / 86400)}d ago`;
    return new Date(dateString).toLocaleDateString();
}

/**
 * Formats a fractional day count into a compact human-readable duration.
 * Examples: "< 1h", "5h", "3.2d", "2w 1d"
 */
export function formatDuration(days: number): string {
    if (days < 1) {
        const hours = Math.floor(days * 24);
        if (hours < 1) return '< 1h';
        return `${hours}h`;
    }
    if (days < 7) {
        return `${Math.round(days * 10) / 10}d`;
    }
    const weeks = Math.floor(days / 7);
    const remainingDays = Math.round(days % 7);
    if (remainingDays === 0) return `${weeks}w`;
    return `${weeks}w ${remainingDays}d`;
}

/**
 * Maps an activity event type to the name of a Lucide icon component
 * and a Tailwind text-color class.
 *
 * Returns a plain descriptor object so the caller can render the icon
 * in JSX without this file needing to import React / Lucide.
 */
export function getActivityIcon(eventType: ActivityEventType): { icon: string; colorClass: string } {
    switch (eventType) {
        case 'stage_change':
            return { icon: 'ArrowRight', colorClass: 'text-blue-500' };
        case 'note':
            return { icon: 'Pencil', colorClass: 'text-gray-500' };
        case 'metadata_update':
        case 'interview_log':
            return { icon: 'Edit2', colorClass: 'text-slate-500' };
        default:
            return { icon: 'Pencil', colorClass: 'text-gray-400' };
    }
}

/**
 * Converts an activity log entry's metadata into a single-line
 * human-readable description string.
 */
export function formatActivityContent(activity: ActivityLogEntry): string {
    switch (activity.event_type) {
        case 'stage_change':
            return `Stage changed from ${activity.old_value} to ${activity.new_value}`;
        case 'metadata_update':
            return 'Updated application details';
        case 'interview_log':
            return 'Interview logged';
        default:
            return activity.event_type;
    }
}
