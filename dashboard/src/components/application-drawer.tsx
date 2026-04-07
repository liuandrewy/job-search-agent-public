'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import type {
    Application,
    ActivityLogEntry,
    ApplicationStage,
    StageDurations,
} from '@/lib/crm-types';
import { ALL_STAGES, ACTIVE_STAGES } from '@/lib/crm-types';
import { STAGE_LABELS, STAGE_COLORS, STAGE_DOT_COLORS } from '@/lib/constants';
import { StageBadge } from './stage-badge';
import { ChevronStepper } from './crm/chevron-stepper';
import { timeAgo, formatDuration, formatActivityContent, getActivityIcon } from '@/lib/drawer-utils';
import {
    ExternalLink,
    X,
    ArrowRight,
    Pencil,
    Edit2,
    Clock,
    Trash2,
    Users,
    Plus,
    CalendarDays,
} from 'lucide-react';

// ============================================================================
// Types
// ============================================================================

interface ApplicationDrawerProps {
    applicationId: string | null; // null = closed
    onClose: () => void;
    onStageChange: (id: string, newStage: ApplicationStage) => void;
    onUpdate: () => void;
    onRemove?: (id: string) => void;
}

interface JudgeReview {
    verdict: 'strong_fit' | 'good_fit' | 'marginal' | 'poor_fit';
    confidence: 'high' | 'medium' | 'low';
    adjusted_coverage: number | null;
    narrative_fit: string;
    hiring_manager_reaction: string;
    strongest_signal: string | null;
    red_flag: string | null;
    one_liner: string;
    key_requirements: { text: string; importance: string }[];
    requirement_gaps: { text: string; severity: string; detail: string }[];
    industry_fit: 'strong' | 'moderate' | 'weak' | null;
    industry_reasoning: string | null;
    scored_at: string;
}

interface ApplicationDetail {
    application: Application;
    activities: ActivityLogEntry[];
    stage_durations: StageDurations;
    judge_review: JudgeReview | null;
}

type DrawerTab = 'overview' | 'timeline' | 'notes';

// ============================================================================
// Inline icon renderer (maps getActivityIcon descriptor to JSX)
// ============================================================================

function ActivityIcon({ eventType }: { eventType: string }) {
    if (eventType === 'interview_log') {
        return <CalendarDays size={14} className="text-white" />;
    }
    const { icon, colorClass } = getActivityIcon(eventType as import('@/lib/crm-types').ActivityEventType);
    switch (icon) {
        case 'ArrowRight':
            return <ArrowRight size={14} className={colorClass} />;
        case 'Edit2':
            return <Edit2 size={14} className={colorClass} />;
        case 'Pencil':
        default:
            return <Pencil size={14} className={colorClass} />;
    }
}

// ============================================================================
// EditableField sub-component (preserved from original)
// ============================================================================

interface EditableFieldProps {
    label: string;
    value: string | null;
    placeholder: string;
    onSave: (value: string) => Promise<void>;
}

function EditableField({ label, value, placeholder, onSave }: EditableFieldProps) {
    const [isEditing, setIsEditing] = useState(false);
    const [editValue, setEditValue] = useState(value || '');
    const [isSaving, setIsSaving] = useState(false);

    const handleSave = async () => {
        if (editValue !== (value || '')) {
            setIsSaving(true);
            try {
                await onSave(editValue);
            } finally {
                setIsSaving(false);
            }
        }
        setIsEditing(false);
    };

    const handleKeyDown = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter') {
            handleSave();
        } else if (e.key === 'Escape') {
            setEditValue(value || '');
            setIsEditing(false);
        }
    };

    // Sync local state when the value prop changes externally
    useEffect(() => {
        if (!isEditing) setEditValue(value || '');
    }, [value, isEditing]);

    return (
        <div className="flex items-center gap-2 py-1.5">
            <span className="text-sm text-gray-500 w-32 flex-shrink-0">{label}</span>
            {isEditing ? (
                <input
                    type="text"
                    value={editValue}
                    onChange={(e) => setEditValue(e.target.value)}
                    onBlur={handleSave}
                    onKeyDown={handleKeyDown}
                    disabled={isSaving}
                    autoFocus
                    className="flex-1 text-sm border rounded px-2 py-1 focus:outline-none focus:ring-1 focus:ring-blue-500"
                    placeholder={placeholder}
                />
            ) : (
                <button
                    onClick={() => setIsEditing(true)}
                    className="flex-1 text-left text-sm text-gray-900 hover:bg-gray-50 rounded px-2 py-1 -mx-2"
                >
                    {value || <span className="text-gray-400">{placeholder}</span>}
                </button>
            )}
        </div>
    );
}

// ============================================================================
// Timeline entry helpers
// ============================================================================

function getTimelineBadge(eventType: string) {
    switch (eventType) {
        case 'stage_change':
            return (
                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 bg-gray-100 text-gray-500 text-[10px] font-semibold rounded mb-1">
                    Stage change
                </span>
            );
        case 'note':
            return (
                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 bg-purple-50 text-purple-500 text-[10px] font-semibold rounded mb-1">
                    Note
                </span>
            );
        case 'interview_log':
            return (
                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 bg-indigo-50 text-indigo-500 text-[10px] font-semibold rounded mb-1">
                    Interview
                </span>
            );
        case 'metadata_update':
            return (
                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 bg-slate-50 text-slate-500 text-[10px] font-semibold rounded mb-1">
                    Metadata
                </span>
            );
        default:
            return (
                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 bg-blue-50 text-blue-500 text-[10px] font-semibold rounded mb-1">
                    {eventType.replace(/_/g, ' ')}
                </span>
            );
    }
}

/** Resolve a dot color for the timeline based on the activity */
function getTimelineDotColor(activity: ActivityLogEntry): string {
    if (activity.event_type === 'stage_change' && activity.new_value) {
        return STAGE_DOT_COLORS[activity.new_value as ApplicationStage] ?? '#6b7280';
    }
    if (activity.event_type === 'interview_log') return '#6366f1';
    if (activity.event_type === 'note') return '#8b5cf6';
    if (activity.event_type === 'metadata_update') return '#64748b';
    return '#6b7280';
}

// ============================================================================
// Judge Review section
// ============================================================================

const VERDICT_STYLES: Record<string, { bg: string; text: string; label: string }> = {
    strong_fit:  { bg: 'bg-emerald-50',  text: 'text-emerald-700', label: 'Strong Fit' },
    good_fit:    { bg: 'bg-green-50',    text: 'text-green-700',   label: 'Good Fit' },
    marginal:    { bg: 'bg-amber-50',    text: 'text-amber-700',   label: 'Marginal' },
    poor_fit:    { bg: 'bg-red-50',      text: 'text-red-700',     label: 'Poor Fit' },
};

const CONFIDENCE_STYLES: Record<string, string> = {
    high:   'text-emerald-600',
    medium: 'text-amber-600',
    low:    'text-red-500',
};

const SEVERITY_STYLES: Record<string, { dot: string }> = {
    critical: { dot: 'bg-red-500' },
    major:    { dot: 'bg-amber-500' },
    minor:    { dot: 'bg-gray-400' },
};

function JudgeReviewSection({ review }: { review: JudgeReview }) {
    const vs = VERDICT_STYLES[review.verdict] || VERDICT_STYLES.marginal;

    return (
        <div>
            <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                Judge Review
            </h4>

            {/* Verdict + Confidence + Coverage */}
            <div className="flex items-center gap-2 mb-2">
                <span className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold ${vs.bg} ${vs.text}`}>
                    {vs.label}
                </span>
                <span className={`text-[10px] font-medium ${CONFIDENCE_STYLES[review.confidence] || 'text-gray-500'}`}>
                    {review.confidence} confidence
                </span>
                {review.adjusted_coverage != null && (
                    <span className="text-[10px] text-gray-400">
                        {review.adjusted_coverage}% coverage
                    </span>
                )}
            </div>

            {/* One-liner */}
            <p className="text-xs text-gray-700 font-medium mb-2">
                {review.one_liner}
            </p>

            {/* Narrative fit */}
            <div className="mb-2">
                <p className="text-[10px] font-semibold text-gray-500 mb-0.5">Narrative Fit</p>
                <p className="text-[11px] text-gray-600 leading-relaxed">{review.narrative_fit}</p>
            </div>

            {/* Hiring Manager Reaction */}
            <div className="mb-2">
                <p className="text-[10px] font-semibold text-gray-500 mb-0.5">Hiring Manager Reaction</p>
                <p className="text-[11px] text-gray-600 leading-relaxed">{review.hiring_manager_reaction}</p>
            </div>

            {/* Strongest signal + Red flag */}
            <div className="flex gap-2 mb-2">
                {review.strongest_signal && (
                    <div className="flex-1 bg-emerald-50 rounded-md px-2 py-1.5">
                        <p className="text-[9px] font-semibold text-emerald-600 uppercase mb-0.5">Strongest Signal</p>
                        <p className="text-[10px] text-emerald-700">{review.strongest_signal}</p>
                    </div>
                )}
                {review.red_flag && (
                    <div className="flex-1 bg-red-50 rounded-md px-2 py-1.5">
                        <p className="text-[9px] font-semibold text-red-600 uppercase mb-0.5">Red Flag</p>
                        <p className="text-[10px] text-red-700">{review.red_flag}</p>
                    </div>
                )}
            </div>

            {/* Industry fit */}
            {review.industry_fit && (
                <div className="mb-2">
                    <p className="text-[10px] font-semibold text-gray-500 mb-0.5">
                        Industry Fit: <span className={
                            review.industry_fit === 'strong' ? 'text-emerald-600' :
                            review.industry_fit === 'moderate' ? 'text-amber-600' : 'text-red-500'
                        }>{review.industry_fit}</span>
                    </p>
                    {review.industry_reasoning && (
                        <p className="text-[10px] text-gray-500">{review.industry_reasoning}</p>
                    )}
                </div>
            )}

            {/* Requirement gaps */}
            {review.requirement_gaps.length > 0 && (
                <div className="mb-1">
                    <p className="text-[10px] font-semibold text-gray-500 mb-1">Requirement Gaps</p>
                    <div className="space-y-1">
                        {review.requirement_gaps.map((gap, i) => {
                            const sev = SEVERITY_STYLES[gap.severity] || SEVERITY_STYLES.minor;
                            return (
                                <div key={i} className="flex items-start gap-1.5">
                                    <div className={`w-1 h-1 rounded-full mt-1.5 flex-shrink-0 ${sev.dot}`} />
                                    <div>
                                        <span className="text-[10px] font-medium text-gray-700">{gap.text}</span>
                                        {gap.detail && (
                                            <p className="text-[10px] text-gray-400 mt-0.5">{gap.detail}</p>
                                        )}
                                    </div>
                                </div>
                            );
                        })}
                    </div>
                </div>
            )}
        </div>
    );
}

// ============================================================================
// Main component
// ============================================================================

export function ApplicationDrawer({
    applicationId,
    onClose,
    onStageChange,
    onUpdate,
    onRemove,
}: ApplicationDrawerProps) {
    const [data, setData] = useState<ApplicationDetail | null>(null);
    const [loading, setLoading] = useState(true);
    const [noteContent, setNoteContent] = useState('');
    const [isAddingNote, setIsAddingNote] = useState(false);
    const [activeTab, setActiveTab] = useState<DrawerTab>('timeline');
    const [showInterviewForm, setShowInterviewForm] = useState(false);
    const [interviewRound, setInterviewRound] = useState('');
    const [interviewDate, setInterviewDate] = useState('');
    const [interviewInterviewer, setInterviewInterviewer] = useState('');
    const [interviewNotes, setInterviewNotes] = useState('');
    const [isAddingInterview, setIsAddingInterview] = useState(false);
    const [showStageEventForm, setShowStageEventForm] = useState(false);
    const [stageEventFrom, setStageEventFrom] = useState('');
    const [stageEventTo, setStageEventTo] = useState('');
    const [stageEventDate, setStageEventDate] = useState('');
    const [isAddingStageEvent, setIsAddingStageEvent] = useState(false);
    const [showContacts, setShowContacts] = useState(false);
    const [showDetails, setShowDetails] = useState(false);

    // Derived
    const isOpen = applicationId !== null;

    // Debounce timer for parent refresh
    const refreshTimerRef = useRef<NodeJS.Timeout | null>(null);

    // ---- Data fetching ----

    const fetchApplication = useCallback(async () => {
        if (!applicationId) return;

        setLoading(true);
        try {
            const res = await fetch(`/api/applications/${applicationId}`);
            if (!res.ok) throw new Error('Failed to fetch application');
            const json = await res.json();
            setData(json);
        } catch (err) {
            console.error('Failed to fetch application:', err);
        } finally {
            setLoading(false);
        }
    }, [applicationId]);

    /** Stealth-refresh drawer data and debounce the parent list refresh */
    const refreshAll = useCallback(async () => {
        // Immediately refresh drawer data (no loading state change)
        if (!applicationId) return;
        try {
            const res = await fetch(`/api/applications/${applicationId}`);
            if (!res.ok) throw new Error('Failed to fetch');
            const json = await res.json();
            setData(json);
        } catch (err) {
            console.error('Failed to refresh:', err);
        }

        // Debounce the parent refresh (10s)
        if (refreshTimerRef.current) {
            clearTimeout(refreshTimerRef.current);
        }
        refreshTimerRef.current = setTimeout(() => {
            onUpdate();
            refreshTimerRef.current = null;
        }, 10000);
    }, [applicationId, onUpdate]);

    // Fetch whenever applicationId changes (including switching between cards)
    useEffect(() => {
        if (applicationId) {
            fetchApplication();
            // Reset state when opening a different card
            setActiveTab('timeline');
            setNoteContent('');
            setShowInterviewForm(false);
            setInterviewRound('');
            setInterviewDate('');
            setInterviewInterviewer('');
            setInterviewNotes('');
            setShowStageEventForm(false);
            setStageEventFrom('');
            setStageEventTo('');
            setStageEventDate('');
            setShowContacts(false);
            setShowDetails(false);
        } else {
            // Drawer closed — flush any pending parent refresh immediately
            if (refreshTimerRef.current) {
                clearTimeout(refreshTimerRef.current);
                refreshTimerRef.current = null;
                onUpdate();
            }
        }
    }, [applicationId, fetchApplication, onUpdate]);

    // Clean up timer on unmount
    useEffect(() => {
        return () => {
            if (refreshTimerRef.current) {
                clearTimeout(refreshTimerRef.current);
            }
        };
    }, []);

    // ---- Field save ----

    const handleFieldSave = async (field: string, value: string) => {
        try {
            const numericFields = ['salary_min', 'salary_max', 'bonus_pct'];
            let payload: unknown;
            if (numericFields.includes(field)) {
                payload = value === '' ? null : Number(value);
                if (payload !== null && isNaN(payload as number)) return;
            } else {
                payload = value || null;
            }
            const res = await fetch(`/api/applications/${applicationId}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ [field]: payload }),
            });
            if (!res.ok) throw new Error('Failed to update');
            await refreshAll();
        } catch (err) {
            console.error('Failed to update field:', err);
        }
    };

    // ---- Add note ----

    const handleAddNote = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!noteContent.trim()) return;

        setIsAddingNote(true);
        try {
            const res = await fetch(`/api/applications/${applicationId}/notes`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ content: noteContent.trim() }),
            });
            if (!res.ok) throw new Error('Failed to add note');
            setNoteContent('');
            await refreshAll();
        } catch (err) {
            console.error('Failed to add note:', err);
        } finally {
            setIsAddingNote(false);
        }
    };

    // ---- Add interview ----

    const handleAddInterview = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!interviewRound.trim()) return;

        setIsAddingInterview(true);
        try {
            const res = await fetch(`/api/applications/${applicationId}/interviews`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    round: interviewRound.trim(),
                    date: interviewDate || undefined,
                    interviewer: interviewInterviewer.trim() || undefined,
                    notes: interviewNotes.trim() || undefined,
                }),
            });
            if (!res.ok) throw new Error('Failed to log interview');
            setInterviewRound('');
            setInterviewDate('');
            setInterviewInterviewer('');
            setInterviewNotes('');
            setShowInterviewForm(false);
            await refreshAll();
        } catch (err) {
            console.error('Failed to add interview:', err);
        } finally {
            setIsAddingInterview(false);
        }
    };

    // ---- Add stage change event ----

    const handleAddStageEvent = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!stageEventFrom || !stageEventTo) return;

        setIsAddingStageEvent(true);
        try {
            const res = await fetch(`/api/applications/${applicationId}/stage-events`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    from_stage: stageEventFrom,
                    to_stage: stageEventTo,
                    date: stageEventDate || undefined,
                }),
            });
            if (!res.ok) throw new Error('Failed to log stage change');
            setStageEventFrom('');
            setStageEventTo('');
            setStageEventDate('');
            setShowStageEventForm(false);
            await refreshAll();
        } catch (err) {
            console.error('Failed to add stage event:', err);
        } finally {
            setIsAddingStageEvent(false);
        }
    };

    // ---- Delete activity ----

    const handleDeleteActivity = async (activityId: string) => {
        if (!applicationId) return;
        try {
            const res = await fetch(`/api/applications/${applicationId}/activities/${activityId}`, {
                method: 'DELETE',
            });
            if (!res.ok) throw new Error('Failed to delete');
            await refreshAll();
        } catch (err) {
            console.error('Failed to delete activity:', err);
        }
    };

    // ---- Convert note to interview ----

    const handleConvertToInterview = async (activity: ActivityLogEntry) => {
        if (!applicationId) return;
        try {
            // Create interview from note content
            const res = await fetch(`/api/applications/${applicationId}/interviews`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    round: 'Phone Screen',
                    notes: activity.content || '',
                }),
            });
            if (!res.ok) throw new Error('Failed to create interview');
            // Delete the original note
            await fetch(`/api/applications/${applicationId}/activities/${activity.id}`, {
                method: 'DELETE',
            });
            await refreshAll();
        } catch (err) {
            console.error('Failed to convert note:', err);
        }
    };

    // ---- Stage change via chevron stepper ----

    const handleStageChangeFromStepper = async (newStage: ApplicationStage) => {
        if (!applicationId || !data) return;
        if (newStage === data.application.stage) return;

        // Notify parent (optimistic update in the page)
        onStageChange(applicationId, newStage);

        // PATCH the change
        try {
            const res = await fetch(`/api/applications/${applicationId}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ stage: newStage }),
            });
            if (!res.ok) throw new Error('Failed to change stage');
            // Refetch to update the drawer in-place (drawer stays open)
            await refreshAll();
        } catch (err) {
            console.error('Failed to change stage via stepper:', err);
        }
    };

    // ---- Escape key handler ----

    useEffect(() => {
        if (!isOpen) return;
        const handleKeyDown = (e: KeyboardEvent) => {
            if (e.key === 'Escape') onClose();
        };
        document.addEventListener('keydown', handleKeyDown);
        return () => document.removeEventListener('keydown', handleKeyDown);
    }, [isOpen, onClose]);

    // ---- Don't render when closed ----

    if (!isOpen) return null;

    // ---- Derived data for the active application ----

    const noteActivities = data?.activities.filter((a) => a.event_type === 'note') ?? [];

    // ---- Tab bar ----

    const tabs: { key: DrawerTab; label: string }[] = [
        { key: 'timeline', label: 'Timeline' },
        { key: 'overview', label: 'Overview' },
        { key: 'notes', label: 'Notes' },
    ];

    return (
        <>
            {/* Backdrop overlay */}
            <div
                className="drawer-overlay visible-drawer fixed inset-0 z-50"
                onClick={onClose}
            >
                <div className="absolute inset-0 bg-gray-900/20" />

                {/* Drawer panel */}
                <div
                    className="drawer-panel absolute right-0 top-0 bottom-0 w-[420px] bg-white shadow-2xl flex flex-col border-l border-gray-200"
                    onClick={(e) => e.stopPropagation()}
                >
                    {loading ? (
                        <div className="flex items-center justify-center h-full">
                            <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600" />
                        </div>
                    ) : !data ? (
                        <div className="flex items-center justify-center h-full text-gray-500">
                            Application not found
                        </div>
                    ) : (
                        <>
                            {/* Chevron Stepper */}
                            <div className="px-3 pt-3 pb-2.5 border-b border-gray-100 bg-gray-50/80">
                                <ChevronStepper
                                    currentStage={data.application.stage}
                                    onStageChange={handleStageChangeFromStepper}
                                />
                            </div>

                            {/* Header */}
                            <div className="px-6 py-5 border-b border-gray-100 relative">
                                <button
                                    onClick={onClose}
                                    className="absolute top-4 right-4 w-8 h-8 rounded-lg hover:bg-gray-100 flex items-center justify-center transition-colors"
                                >
                                    <X size={16} className="text-gray-400" />
                                </button>
                                <h2 className="text-lg font-semibold text-gray-900 pr-10">
                                    {data.application.company_name}
                                </h2>
                                <p className="text-sm text-gray-500 mt-0.5">
                                    {data.application.role_title}
                                </p>
                                <div className="flex items-center gap-2 mt-3">
                                    <StageBadge stage={data.application.stage} size="sm" />
                                    {data.application.apply_url && (
                                        <a
                                            href={data.application.apply_url}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="text-gray-400 hover:text-blue-600 transition-colors"
                                            onClick={(e) => e.stopPropagation()}
                                        >
                                            <ExternalLink size={14} />
                                        </a>
                                    )}
                                </div>
                            </div>

                            {/* Tab bar */}
                            <div className="px-6 border-b border-gray-100 flex gap-6">
                                {tabs.map((tab) => (
                                    <button
                                        key={tab.key}
                                        onClick={() => setActiveTab(tab.key)}
                                        className={`tab-btn py-3 text-sm font-medium border-b-2 ${
                                            activeTab === tab.key
                                                ? 'text-blue-600 border-blue-600'
                                                : 'text-gray-400 border-transparent hover:text-gray-600'
                                        }`}
                                    >
                                        {tab.label}
                                    </button>
                                ))}
                            </div>

                            {/* Tab content */}
                            <div className="flex-1 overflow-y-auto">
                                {/* ==================== Overview Tab ==================== */}
                                {activeTab === 'overview' && (
                                    <div className="p-6 space-y-6">
                                        {/* Contacts Section (collapsible) */}
                                        <div>
                                            <button
                                                onClick={() => setShowContacts((p) => !p)}
                                                className="w-full flex items-center justify-between group"
                                            >
                                                <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider flex items-center gap-2">
                                                    <Users size={12} />
                                                    Contacts
                                                </h4>
                                                <svg
                                                    className={`w-3.5 h-3.5 text-gray-300 group-hover:text-gray-400 transition-transform ${showContacts ? 'rotate-180' : ''}`}
                                                    fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24"
                                                >
                                                    <path d="M6 9l6 6 6-6" />
                                                </svg>
                                            </button>
                                            {showContacts && (
                                                <div className="space-y-1 mt-3">
                                                    <EditableField
                                                        label="Hiring Manager"
                                                        value={data.application.hiring_manager_name}
                                                        placeholder="Add hiring manager"
                                                        onSave={(v) => handleFieldSave('hiring_manager_name', v)}
                                                    />
                                                    <EditableField
                                                        label="Recruiter Name"
                                                        value={data.application.recruiter_name}
                                                        placeholder="Add recruiter name"
                                                        onSave={(v) => handleFieldSave('recruiter_name', v)}
                                                    />
                                                    <EditableField
                                                        label="Recruiter Email"
                                                        value={data.application.recruiter_email}
                                                        placeholder="Add recruiter email"
                                                        onSave={(v) => handleFieldSave('recruiter_email', v)}
                                                    />
                                                </div>
                                            )}
                                        </div>

                                        {/* Details Section (collapsible) */}
                                        <div>
                                            <button
                                                onClick={() => setShowDetails((p) => !p)}
                                                className="w-full flex items-center justify-between group"
                                            >
                                                <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider">
                                                    Details
                                                </h4>
                                                <svg
                                                    className={`w-3.5 h-3.5 text-gray-300 group-hover:text-gray-400 transition-transform ${showDetails ? 'rotate-180' : ''}`}
                                                    fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24"
                                                >
                                                    <path d="M6 9l6 6 6-6" />
                                                </svg>
                                            </button>
                                            {showDetails && (
                                                <div className="space-y-1 mt-3">
                                                    <EditableField
                                                        label="Base Min"
                                                        value={data.application.salary_min != null ? String(data.application.salary_min) : null}
                                                        placeholder="e.g. 140000"
                                                        onSave={(v) => handleFieldSave('salary_min', v)}
                                                    />
                                                    <EditableField
                                                        label="Base Max"
                                                        value={data.application.salary_max != null ? String(data.application.salary_max) : null}
                                                        placeholder="e.g. 180000"
                                                        onSave={(v) => handleFieldSave('salary_max', v)}
                                                    />
                                                    <EditableField
                                                        label="Bonus %"
                                                        value={data.application.bonus_pct != null ? String(data.application.bonus_pct) : null}
                                                        placeholder="e.g. 15"
                                                        onSave={(v) => handleFieldSave('bonus_pct', v)}
                                                    />
                                                    <EditableField
                                                        label="Equity"
                                                        value={data.application.equity_notes}
                                                        placeholder="RSUs, options, etc."
                                                        onSave={(v) => handleFieldSave('equity_notes', v)}
                                                    />
                                                    <EditableField
                                                        label="Resume Version"
                                                        value={data.application.resume_version}
                                                        placeholder="Add resume version"
                                                        onSave={(v) => handleFieldSave('resume_version', v)}
                                                    />
                                                </div>
                                            )}
                                        </div>

                                        {/* Judge Review */}
                                        {data.judge_review && (
                                            <JudgeReviewSection review={data.judge_review} />
                                        )}
                                    </div>
                                )}

                                {/* ==================== Timeline Tab ==================== */}
                                {activeTab === 'timeline' && (
                                    <div className="p-6">
                                        {/* Stage Duration Bars */}
                                        {data.stage_durations &&
                                            Object.keys(data.stage_durations).length > 0 && (
                                                <div className="mb-6">
                                                    <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3 flex items-center gap-2">
                                                        <Clock size={12} />
                                                        Stage Duration
                                                    </h4>
                                                    <div className="space-y-3">
                                                        {ALL_STAGES.filter(
                                                            (stage) => data.stage_durations[stage] !== undefined
                                                        ).map((stage) => {
                                                            const days = data.stage_durations[stage] || 0;
                                                            const maxDays = Math.max(
                                                                ...Object.values(data.stage_durations).filter(
                                                                    (d): d is number => d !== undefined
                                                                ),
                                                                1
                                                            );
                                                            const pct = Math.min((days / maxDays) * 100, 100);
                                                            const isCurrent = stage === data.application.stage;
                                                            const dotColor = STAGE_DOT_COLORS[stage] ?? '#6b7280';

                                                            return (
                                                                <div key={stage}>
                                                                    <div className="flex items-center justify-between mb-1">
                                                                        <span
                                                                            className={`text-xs ${
                                                                                isCurrent
                                                                                    ? 'font-medium'
                                                                                    : 'text-gray-500'
                                                                            }`}
                                                                            style={isCurrent ? { color: dotColor } : undefined}
                                                                        >
                                                                            {STAGE_LABELS[stage]}
                                                                        </span>
                                                                        <span
                                                                            className={`text-xs ${
                                                                                isCurrent
                                                                                    ? 'font-medium'
                                                                                    : 'text-gray-400'
                                                                            }`}
                                                                            style={isCurrent ? { color: dotColor } : undefined}
                                                                        >
                                                                            {formatDuration(days)}
                                                                            {isCurrent ? ' (current)' : ''}
                                                                        </span>
                                                                    </div>
                                                                    <div className="w-full h-1.5 bg-gray-100 rounded-full overflow-hidden">
                                                                        <div
                                                                            className="duration-bar h-full rounded-full"
                                                                            style={{
                                                                                width: `${pct}%`,
                                                                                backgroundColor: dotColor,
                                                                                opacity: isCurrent ? 1 : 0.5,
                                                                            }}
                                                                        />
                                                                    </div>
                                                                </div>
                                                            );
                                                        })}
                                                    </div>
                                                </div>
                                            )}

                                        {/* Action buttons row */}
                                        <div className="flex gap-2 mb-5">
                                            {!showInterviewForm && !showStageEventForm && (
                                                <>
                                                    <button
                                                        onClick={() => setShowInterviewForm(true)}
                                                        className="flex items-center gap-1.5 text-sm font-medium text-indigo-600 hover:text-indigo-700 px-3 py-1.5 rounded-lg hover:bg-indigo-50 transition-colors"
                                                    >
                                                        <Plus size={14} />
                                                        Log Interview
                                                    </button>
                                                    <button
                                                        onClick={() => setShowStageEventForm(true)}
                                                        className="flex items-center gap-1.5 text-sm font-medium text-gray-500 hover:text-gray-700 px-3 py-1.5 rounded-lg hover:bg-gray-100 transition-colors"
                                                    >
                                                        <ArrowRight size={14} />
                                                        Log Stage Change
                                                    </button>
                                                </>
                                            )}
                                        </div>

                                        {/* Stage change event form */}
                                        {showStageEventForm && (
                                            <form onSubmit={handleAddStageEvent} className="mb-6 bg-gray-50 border border-gray-200 rounded-lg p-4 space-y-3">
                                                <div className="flex items-center justify-between mb-1">
                                                    <h4 className="text-xs font-semibold text-gray-600 uppercase tracking-wider flex items-center gap-1.5">
                                                        <ArrowRight size={12} />
                                                        Log Stage Change
                                                    </h4>
                                                    <button
                                                        type="button"
                                                        onClick={() => setShowStageEventForm(false)}
                                                        className="text-gray-400 hover:text-gray-600"
                                                    >
                                                        <X size={14} />
                                                    </button>
                                                </div>
                                                <div className="grid grid-cols-2 gap-2">
                                                    <div>
                                                        <label className="text-[10px] text-gray-400 uppercase mb-1 block">From</label>
                                                        <select
                                                            value={stageEventFrom}
                                                            onChange={(e) => setStageEventFrom(e.target.value)}
                                                            className="w-full text-sm border border-gray-200 rounded-md px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-gray-300/50 focus:border-gray-400 bg-white"
                                                        >
                                                            <option value="">Select...</option>
                                                            {ALL_STAGES.map((s) => (
                                                                <option key={s} value={s}>{STAGE_LABELS[s]}</option>
                                                            ))}
                                                        </select>
                                                    </div>
                                                    <div>
                                                        <label className="text-[10px] text-gray-400 uppercase mb-1 block">To</label>
                                                        <select
                                                            value={stageEventTo}
                                                            onChange={(e) => setStageEventTo(e.target.value)}
                                                            className="w-full text-sm border border-gray-200 rounded-md px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-gray-300/50 focus:border-gray-400 bg-white"
                                                        >
                                                            <option value="">Select...</option>
                                                            {ALL_STAGES.map((s) => (
                                                                <option key={s} value={s}>{STAGE_LABELS[s]}</option>
                                                            ))}
                                                        </select>
                                                    </div>
                                                </div>
                                                <input
                                                    type="date"
                                                    value={stageEventDate}
                                                    onChange={(e) => setStageEventDate(e.target.value)}
                                                    className="w-full text-sm border border-gray-200 rounded-md px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-gray-300/50 focus:border-gray-400"
                                                />
                                                <div className="flex justify-end">
                                                    <button
                                                        type="submit"
                                                        disabled={!stageEventFrom || !stageEventTo || isAddingStageEvent}
                                                        className="px-3 py-1.5 bg-gray-800 text-white text-xs font-medium rounded-lg hover:bg-gray-900 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                                                    >
                                                        {isAddingStageEvent ? 'Saving...' : 'Save'}
                                                    </button>
                                                </div>
                                            </form>
                                        )}

                                        {/* Add Interview form */}
                                        {showInterviewForm && (
                                            <form onSubmit={handleAddInterview} className="mb-6 bg-indigo-50/50 border border-indigo-100 rounded-lg p-4 space-y-3">
                                                <div className="flex items-center justify-between mb-1">
                                                    <h4 className="text-xs font-semibold text-indigo-600 uppercase tracking-wider flex items-center gap-1.5">
                                                        <CalendarDays size={12} />
                                                        Log Interview
                                                    </h4>
                                                    <button
                                                        type="button"
                                                        onClick={() => setShowInterviewForm(false)}
                                                        className="text-gray-400 hover:text-gray-600"
                                                    >
                                                        <X size={14} />
                                                    </button>
                                                </div>
                                                <select
                                                    value={interviewRound}
                                                    onChange={(e) => setInterviewRound(e.target.value)}
                                                    className="w-full text-sm border border-gray-200 rounded-md px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400 bg-white"
                                                    autoFocus
                                                >
                                                    <option value="">Select round...</option>
                                                    <option value="Recruiter Screen">Recruiter Screen</option>
                                                    <option value="Phone Screen">Phone Screen</option>
                                                    <option value="Hiring Manager Screen">Hiring Manager Screen</option>
                                                    <option value="Technical Interview">Technical Interview</option>
                                                    <option value="Case Study">Case Study</option>
                                                    <option value="Onsite">Onsite</option>
                                                    <option value="Final Round">Final Round</option>
                                                    <option value="Other">Other</option>
                                                </select>
                                                <div className="grid grid-cols-2 gap-2">
                                                    <input
                                                        type="date"
                                                        value={interviewDate}
                                                        onChange={(e) => setInterviewDate(e.target.value)}
                                                        className="text-sm border border-gray-200 rounded-md px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
                                                    />
                                                    <input
                                                        type="text"
                                                        value={interviewInterviewer}
                                                        onChange={(e) => setInterviewInterviewer(e.target.value)}
                                                        placeholder="Interviewer name"
                                                        className="text-sm border border-gray-200 rounded-md px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
                                                    />
                                                </div>
                                                <textarea
                                                    value={interviewNotes}
                                                    onChange={(e) => setInterviewNotes(e.target.value)}
                                                    placeholder="Notes (optional)"
                                                    rows={2}
                                                    className="w-full text-sm border border-gray-200 rounded-md px-3 py-1.5 resize-none focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-400"
                                                />
                                                <div className="flex justify-end">
                                                    <button
                                                        type="submit"
                                                        disabled={!interviewRound.trim() || isAddingInterview}
                                                        className="px-3 py-1.5 bg-indigo-600 text-white text-xs font-medium rounded-lg hover:bg-indigo-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                                                    >
                                                        {isAddingInterview ? 'Saving...' : 'Save Interview'}
                                                    </button>
                                                </div>
                                            </form>
                                        )}

                                        {data.activities.length === 0 ? (
                                            <p className="text-sm text-gray-500">No activity yet</p>
                                        ) : (
                                            <div>
                                                {[...data.activities].map((activity) => {
                                                    const dotColor = getTimelineDotColor(activity);
                                                    const meta = activity.metadata as Record<string, unknown> | null;

                                                    return (
                                                        <div
                                                            key={activity.id}
                                                            className="timeline-entry"
                                                        >
                                                            {/* Colored dot */}
                                                            <div
                                                                className="timeline-dot"
                                                                style={{ backgroundColor: dotColor }}
                                                            >
                                                                <ActivityIcon eventType={activity.event_type} />
                                                            </div>

                                                            {/* Content */}
                                                            <div className="min-w-0">
                                                                {getTimelineBadge(activity.event_type)}
                                                                <p className="text-sm font-medium text-gray-900">
                                                                    {activity.content || formatActivityContent(activity)}
                                                                </p>

                                                                {/* Interview metadata details */}
                                                                {activity.event_type === 'interview_log' && meta && (
                                                                    <div className="mt-1.5 space-y-0.5">
                                                                        {typeof meta.date === 'string' && meta.date && (
                                                                            <p className="text-xs text-gray-500 flex items-center gap-1">
                                                                                <CalendarDays size={10} className="text-gray-400" />
                                                                                {new Date(meta.date).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })}
                                                                            </p>
                                                                        )}
                                                                        {typeof meta.notes === 'string' && meta.notes && (
                                                                            <p className="text-xs text-gray-500 italic">
                                                                                {meta.notes}
                                                                            </p>
                                                                        )}
                                                                    </div>
                                                                )}

                                                                <div className="flex items-center flex-wrap gap-x-2 gap-y-0.5 mt-1.5">
                                                                    <input
                                                                        type="date"
                                                                        defaultValue={activity.created_at.split('T')[0]}
                                                                        onChange={async (e) => {
                                                                            const val = e.target.value;
                                                                            if (!val) return;
                                                                            try {
                                                                                await fetch(`/api/applications/${applicationId}/activities/${activity.id}`, {
                                                                                    method: 'PATCH',
                                                                                    headers: { 'Content-Type': 'application/json' },
                                                                                    body: JSON.stringify({ created_at: new Date(val + 'T12:00:00Z').toISOString() }),
                                                                                });
                                                                                await refreshAll();
                                                                            } catch (err) {
                                                                                console.error('Failed to update date:', err);
                                                                            }
                                                                        }}
                                                                        className="text-[11px] text-gray-400 bg-transparent border-none p-0 cursor-pointer hover:text-blue-500 focus:outline-none focus:text-blue-500"
                                                                    />
                                                                    <span className="text-[11px] text-gray-300">&middot;</span>
                                                                    <span className="text-[11px] text-gray-400">
                                                                        {timeAgo(activity.created_at)}
                                                                    </span>
                                                                    <span className="text-[11px] text-gray-300">&middot;</span>
                                                                    <button
                                                                        onClick={() => {
                                                                            if (confirm('Delete this activity entry?')) {
                                                                                handleDeleteActivity(activity.id);
                                                                            }
                                                                        }}
                                                                        className="text-[11px] text-gray-300 hover:text-red-500 transition-colors"
                                                                    >
                                                                        delete
                                                                    </button>
                                                                    {activity.event_type === 'note' && (
                                                                        <>
                                                                            <span className="text-[11px] text-gray-300">&middot;</span>
                                                                            <button
                                                                                onClick={() => handleConvertToInterview(activity)}
                                                                                className="text-[11px] text-gray-300 hover:text-indigo-500 transition-colors"
                                                                            >
                                                                                convert to screen
                                                                            </button>
                                                                        </>
                                                                    )}
                                                                </div>
                                                            </div>
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        )}
                                    </div>
                                )}

                                {/* ==================== Notes Tab ==================== */}
                                {activeTab === 'notes' && (
                                    <div className="p-6">
                                        {/* Existing notes */}
                                        {noteActivities.length === 0 ? (
                                            <p className="text-sm text-gray-500 mb-4">No notes yet</p>
                                        ) : (
                                            <div className="space-y-3 mb-4">
                                                {noteActivities.map((note) => (
                                                    <div key={note.id} className="bg-gray-50 rounded-lg p-3">
                                                        <p className="text-sm text-gray-700">
                                                            {note.content}
                                                        </p>
                                                        <p className="text-xs text-gray-400 mt-2">
                                                            {new Date(note.created_at).toLocaleDateString()}
                                                        </p>
                                                    </div>
                                                ))}
                                            </div>
                                        )}

                                        {/* Add note form */}
                                        <form onSubmit={handleAddNote}>
                                            <textarea
                                                value={noteContent}
                                                onChange={(e) => setNoteContent(e.target.value)}
                                                placeholder="Add a note..."
                                                rows={3}
                                                className="w-full border border-gray-200 rounded-lg px-3 py-2 text-sm text-gray-700 placeholder-gray-400 resize-none focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-400"
                                            />
                                            <div className="flex items-center justify-between mt-2">
                                                {onRemove && applicationId && (
                                                    <button
                                                        type="button"
                                                        onClick={() => {
                                                            if (confirm('Remove this application from the CRM?')) {
                                                                onRemove(applicationId);
                                                                onClose();
                                                            }
                                                        }}
                                                        className="flex items-center gap-1 px-3 py-1.5 text-sm text-red-600 hover:bg-red-50 rounded-md transition-colors"
                                                    >
                                                        <Trash2 size={14} />
                                                        Remove
                                                    </button>
                                                )}
                                                <button
                                                    type="submit"
                                                    disabled={!noteContent.trim() || isAddingNote}
                                                    className="ml-auto px-3 py-1.5 bg-gray-900 text-white text-xs font-medium rounded-lg hover:bg-gray-800 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                                                >
                                                    {isAddingNote ? 'Adding...' : 'Save Note'}
                                                </button>
                                            </div>
                                        </form>
                                    </div>
                                )}
                            </div>
                        </>
                    )}
                </div>
            </div>
        </>
    );
}
