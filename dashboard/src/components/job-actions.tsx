'use client';

import { useState, useEffect } from 'react';
import { Check, X as XIcon, Bookmark, EyeOff, RotateCcw } from 'lucide-react';

interface JobActionsProps {
    jobId: string;
    applicationId: string | null;
    companyName: string;
    roleTitle: string;
    applyUrl: string | null;
    stage?: string | null;
    flaggedForRescore?: boolean;
    onTrack: (jobId: string, stage: string | null, appId: string | null) => void;
    onHide?: (jobId: string) => void;
    onRescore?: (jobId: string) => void;
}

/**
 * Job action buttons for the jobs list.
 * Shows bookmark (save), checkmark (applied), and X (rejected) icons.
 * Uses optimistic updates for instant feedback.
 */
export function JobActions({
    jobId,
    applicationId,
    companyName,
    roleTitle,
    applyUrl,
    stage,
    flaggedForRescore,
    onTrack,
    onHide,
    onRescore,
}: JobActionsProps) {
    // Local optimistic state - syncs with props but can be updated instantly
    const [localStage, setLocalStage] = useState<string | null>(stage || null);
    const [localAppId, setLocalAppId] = useState<string | null>(applicationId);
    const [localFlagged, setLocalFlagged] = useState(flaggedForRescore ?? false);
    const [error, setError] = useState<string | null>(null);

    // Sync with props when they change (e.g., after parent refetch)
    useEffect(() => {
        setLocalStage(stage || null);
        setLocalAppId(applicationId);
    }, [stage, applicationId]);

    useEffect(() => {
        setLocalFlagged(flaggedForRescore ?? false);
    }, [flaggedForRescore]);

    const isSaved = localStage === 'saved';
    const isAppliedExact = localStage === 'applied';
    // Treat screening, interview, offer as "applied" visually (they're all in-progress)
    const isAppliedVisual = isAppliedExact || ['screening', 'interview', 'offer'].includes(localStage || '');
    const isRejected = localStage === 'rejected_app' || localStage === 'rejected_interview';
    // Jobs in later pipeline stages can't be modified from here
    const isInLaterStage = ['screening', 'interview', 'offer'].includes(localStage || '');

    async function handleSave() {
        setError(null);
        const previousStage = localStage;
        const previousAppId = localAppId;

        if (isSaved) {
            // Undo - delete the application
            setLocalStage(null);
            setLocalAppId(null);

            try {
                const response = await fetch(`/api/applications/${previousAppId}`, {
                    method: 'DELETE',
                });
                if (!response.ok) throw new Error('Failed to undo');
                onTrack(jobId, null, null);
            } catch {
                setLocalStage(previousStage);
                setLocalAppId(previousAppId);
                setError('!');
            }
        } else if (localAppId) {
            // Update existing application to saved
            setLocalStage('saved');

            try {
                const response = await fetch(`/api/applications/${localAppId}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ stage: 'saved' }),
                });
                if (!response.ok) throw new Error('Failed to update');
                onTrack(jobId, 'saved', localAppId);
            } catch {
                setLocalStage(previousStage);
                setError('!');
            }
        } else {
            // Create new application with saved status
            setLocalStage('saved');

            try {
                const response = await fetch('/api/applications', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        job_id: jobId,
                        company_name: companyName,
                        role_title: roleTitle,
                        apply_url: applyUrl,
                        stage: 'saved',
                    }),
                });
                if (!response.ok) throw new Error('Failed to create');
                const data = await response.json();
                const newAppId = data.application?.id || null;
                setLocalAppId(newAppId);
                onTrack(jobId, 'saved', newAppId);
            } catch {
                setLocalStage(null);
                setError('!');
            }
        }
    }

    async function handleApplied() {
        // Don't allow changes if in a later pipeline stage
        if (isInLaterStage) return;

        setError(null);
        const previousStage = localStage;
        const previousAppId = localAppId;

        if (isAppliedExact) {
            // Undo - delete the application
            setLocalStage(null);
            setLocalAppId(null);

            try {
                const response = await fetch(`/api/applications/${previousAppId}`, {
                    method: 'DELETE',
                });
                if (!response.ok) throw new Error('Failed to undo');
                onTrack(jobId, null, null);
            } catch {
                setLocalStage(previousStage);
                setLocalAppId(previousAppId);
                setError('!');
            }
        } else if (localAppId) {
            // Update existing application to applied
            setLocalStage('applied');

            try {
                const response = await fetch(`/api/applications/${localAppId}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ stage: 'applied' }),
                });
                if (!response.ok) throw new Error('Failed to update');
                onTrack(jobId, 'applied', localAppId);
            } catch {
                setLocalStage(previousStage);
                setError('!');
            }
        } else {
            // Create new application with applied status
            setLocalStage('applied');

            try {
                const response = await fetch('/api/applications', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        job_id: jobId,
                        company_name: companyName,
                        role_title: roleTitle,
                        apply_url: applyUrl,
                        stage: 'applied',
                    }),
                });
                if (!response.ok) throw new Error('Failed to create');
                const data = await response.json();
                const newAppId = data.application?.id || null;
                setLocalAppId(newAppId);
                onTrack(jobId, 'applied', newAppId);
            } catch {
                setLocalStage(null);
                setError('!');
            }
        }
    }

    async function handleRejected() {
        setError(null);
        const previousStage = localStage;
        const previousAppId = localAppId;

        if (isRejected) {
            // Undo - delete the application
            setLocalStage(null);
            setLocalAppId(null);

            try {
                const response = await fetch(`/api/applications/${previousAppId}`, {
                    method: 'DELETE',
                });
                if (!response.ok) throw new Error('Failed to undo');
                onTrack(jobId, null, null);
            } catch {
                setLocalStage(previousStage);
                setLocalAppId(previousAppId);
                setError('!');
            }
        } else if (localAppId) {
            // Update existing application to rejected_app
            setLocalStage('rejected_app');

            try {
                const response = await fetch(`/api/applications/${localAppId}`, {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ stage: 'rejected_app' }),
                });
                if (!response.ok) throw new Error('Failed to update');
                onTrack(jobId, 'rejected_app', localAppId);
            } catch {
                setLocalStage(previousStage);
                setError('!');
            }
        } else {
            // Create new application with rejected_app status
            setLocalStage('rejected_app');

            try {
                const response = await fetch('/api/applications', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        job_id: jobId,
                        company_name: companyName,
                        role_title: roleTitle,
                        apply_url: applyUrl,
                        stage: 'rejected_app',
                    }),
                });
                if (!response.ok) throw new Error('Failed to create');
                const data = await response.json();
                const newAppId = data.application?.id || null;
                setLocalAppId(newAppId);
                onTrack(jobId, 'rejected_app', newAppId);
            } catch {
                setLocalStage(null);
                setError('!');
            }
        }
    }

    function handleHide() {
        setError(null);
        // Optimistic: remove from UI immediately, fire API in background
        onHide?.(jobId);
        fetch('/api/jobs/hide', {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ jobId, isHidden: true }),
        }).catch(() => {
            setError('!');
        });
    }

    async function handleRescore() {
        setError(null);
        setLocalFlagged(true);
        try {
            const response = await fetch('/api/jobs/rescore', {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ jobId }),
            });
            if (!response.ok) throw new Error('Failed to flag for rescore');
            onRescore?.(jobId);
        } catch {
            setLocalFlagged(false);
            setError('!');
        }
    }

    return (
        <div className="flex items-center gap-2">
            <button
                onClick={handleSave}
                className={`transition-colors ${
                    isSaved
                        ? 'text-blue-600'
                        : 'text-gray-400 hover:text-blue-600'
                }`}
                title={isSaved ? 'Click to unsave' : 'Save for later'}
            >
                <Bookmark size={18} fill={isSaved ? 'currentColor' : 'none'} />
            </button>
            <button
                onClick={handleApplied}
                disabled={isInLaterStage}
                className={`transition-colors ${
                    isAppliedVisual
                        ? 'text-green-600'
                        : 'text-gray-400 hover:text-green-600'
                } ${isInLaterStage ? 'cursor-default' : ''}`}
                title={isInLaterStage ? 'In pipeline' : isAppliedExact ? 'Click to undo' : 'Mark as applied'}
            >
                <Check size={18} />
            </button>
            <button
                onClick={handleRejected}
                className={`transition-colors ${
                    isRejected
                        ? 'text-red-600'
                        : 'text-gray-400 hover:text-red-600'
                }`}
                title={isRejected ? 'Click to undo' : 'Mark as rejected'}
            >
                <XIcon size={18} />
            </button>
            <button
                onClick={handleRescore}
                className={`transition-colors ${
                    localFlagged
                        ? 'text-amber-600'
                        : 'text-gray-400 hover:text-amber-600'
                }`}
                title={localFlagged ? 'Flagged for rescore' : 'Flag for rescore'}
            >
                <RotateCcw size={16} />
            </button>
            <button
                onClick={handleHide}
                className="text-gray-400 hover:text-gray-600 transition-colors"
                title="Hide job"
            >
                <EyeOff size={16} />
            </button>
            {error && (
                <span className="text-xs text-red-600" title="Action failed">
                    {error}
                </span>
            )}
        </div>
    );
}
