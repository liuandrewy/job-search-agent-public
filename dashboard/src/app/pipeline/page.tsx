'use client';

import { useState, useEffect, useCallback, useMemo } from 'react';
import type { ApplicationStage, ApplicationWithMeta } from '@/lib/crm-types';
import type { Job } from '@/lib/types';
import { STAGE_LABELS } from '@/lib/constants';
import { supabase } from '@/lib/supabase';
import { CompanyCombobox } from '@/components/company-combobox';
import { SummaryStrip } from '@/components/crm/summary-strip';
import { MiniKanbanStrip } from '@/components/crm/mini-kanban-strip';
import { ExpandedStageDetail } from '@/components/crm/expanded-stage-detail';
import { PipelineSkeleton } from '@/components/skeletons/pipeline-skeleton';
import { FloatingActionBar } from '@/components/crm/floating-action-bar';
import { ApplicationDrawer } from '@/components/application-drawer';
import { AddApplicationModal } from '@/components/add-application-modal';
import { JobDetailModal } from '@/components/job-detail-modal';
import { toast } from '@/components/toast';
import { getCached, setCache, invalidate } from '@/lib/page-cache';

export default function PipelinePage() {
    const [applications, setApplications] = useState<ApplicationWithMeta[]>([]);
    const [loading, setLoading] = useState(true);
    const [selectedStage, setSelectedStage] = useState<ApplicationStage>('applied');
    const [selectedApplicationId, setSelectedApplicationId] = useState<string | null>(null);
    const [isModalOpen, setIsModalOpen] = useState(false);
    const [closedStagesOpen, setClosedStagesOpen] = useState(false);
    const [fadingCardId, setFadingCardId] = useState<string | null>(null);
    const [modalJob, setModalJob] = useState<Job | null>(null);
    const [selectedCompanies, setSelectedCompanies] = useState<string[]>([]);

    // ========================================================================
    // Data fetching
    // ========================================================================

    const fetchApplications = useCallback(async () => {
        try {
            const cached = getCached<ApplicationWithMeta[]>('pipeline:all', 15_000);
            if (cached) {
                setApplications(cached);
                setLoading(false);
            }

            const res = await fetch('/api/applications?status=all');
            if (!res.ok) throw new Error('Failed to fetch applications');
            const data = await res.json();
            setApplications(data.applications || []);
            setCache('pipeline:all', data.applications || []);
        } catch (err) {
            console.error('Failed to fetch applications:', err);
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        fetchApplications();
    }, [fetchApplications]);

    // ========================================================================
    // Derived state
    // ========================================================================

    const uniqueCompanies = useMemo(
        () => Array.from(new Set(applications.map((a) => a.company_name))).sort((a, b) => a.localeCompare(b)),
        [applications],
    );

    const stageApplications = useMemo(
        () =>
            applications
                .filter((a) => a.stage === selectedStage)
                .filter((a) => selectedCompanies.length === 0 || selectedCompanies.includes(a.company_name))
                .sort((a, b) => {
                    const isRejected = selectedStage === 'rejected_app' || selectedStage === 'rejected_interview';
                    const dateA = isRejected && a.rejected_at ? a.rejected_at : a.updated_at;
                    const dateB = isRejected && b.rejected_at ? b.rejected_at : b.updated_at;
                    return new Date(dateB).getTime() - new Date(dateA).getTime();
                }),
        [applications, selectedStage, selectedCompanies],
    );

    // ========================================================================
    // Handlers
    // ========================================================================

    const handleStageChange = useCallback(
        async (id: string, newStage: ApplicationStage) => {
            invalidate('pipeline');
            const app = applications.find((a) => a.id === id);
            const companyName = app?.company_name ?? 'Application';
            const previousApplications = [...applications];

            // 1. Trigger fade-out animation on the card
            setFadingCardId(id);

            // 2. After 300ms, perform optimistic update
            setTimeout(async () => {
                setApplications((apps) =>
                    apps.map((a) =>
                        a.id === id
                            ? {
                                  ...a,
                                  previous_stage: a.stage,
                                  stage: newStage,
                                  updated_at: new Date().toISOString(),
                                  days_in_stage: 0,
                              }
                            : a,
                    ),
                );

                setFadingCardId(null);

                // 3. Persist to server
                try {
                    const res = await fetch(`/api/applications/${id}`, {
                        method: 'PATCH',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ stage: newStage }),
                    });
                    if (!res.ok) {
                        const body = await res.json().catch(() => ({}));
                        throw new Error(body.error || `Failed to update stage (${res.status})`);
                    }

                    toast(`Moved ${companyName} to ${STAGE_LABELS[newStage]}`);
                } catch (err) {
                    console.error('Failed to update stage:', err);
                    // Revert optimistic update
                    setApplications(previousApplications);
                    const msg = err instanceof Error ? err.message : 'Failed to update stage';
                    toast(msg, { type: 'error' });
                }
            }, 300);
        },
        [applications],
    );

    const handleCardClick = useCallback(
        (application: ApplicationWithMeta) => {
            setSelectedApplicationId((prev) =>
                prev === application.id ? null : application.id,
            );
        },
        [],
    );

    const handleRemove = useCallback(
        async (id: string) => {
            invalidate('pipeline');
            const app = applications.find((a) => a.id === id);
            const companyName = app?.company_name ?? 'Application';

            // Optimistic remove
            setApplications((apps) => apps.filter((a) => a.id !== id));

            // Close drawer if the deleted app was selected
            if (selectedApplicationId === id) {
                setSelectedApplicationId(null);
            }

            try {
                const res = await fetch(`/api/applications/${id}`, { method: 'DELETE' });
                if (!res.ok) throw new Error('Failed to delete');
                toast(`Removed ${companyName} from CRM`);
            } catch (err) {
                console.error('Failed to remove application:', err);
                toast('Failed to remove application', { type: 'error' });
                fetchApplications(); // revert on error
            }
        },
        [applications, selectedApplicationId, fetchApplications],
    );

    const handleViewJob = useCallback(async (jobId: string) => {
        const { data, error } = await supabase
            .from('jobs')
            .select('*')
            .eq('id', jobId)
            .single();

        if (error || !data) {
            toast('Failed to load job details', { type: 'error' });
            return;
        }

        setModalJob(data as Job);
    }, []);

    // ========================================================================
    // Render
    // ========================================================================

    return (
        <div className="min-h-screen bg-gray-50">
            <SummaryStrip applications={applications} />

            <MiniKanbanStrip
                applications={applications}
                selectedStage={selectedStage}
                onStageSelect={setSelectedStage}
                closedOpen={closedStagesOpen}
                onClosedToggle={() => setClosedStagesOpen((prev) => !prev)}
            />

            {loading ? (
                <PipelineSkeleton />
            ) : (
                <ExpandedStageDetail
                    applications={stageApplications}
                    stage={selectedStage}
                    onCardClick={handleCardClick}
                    onStageChange={handleStageChange}
                    onRemove={handleRemove}
                    onViewJob={handleViewJob}
                    fadingCardId={fadingCardId}
                    companyFilter={
                        <CompanyCombobox
                            companies={uniqueCompanies}
                            selected={selectedCompanies}
                            onSelect={setSelectedCompanies}
                        />
                    }
                />
            )}

            <ApplicationDrawer
                applicationId={selectedApplicationId}
                onClose={() => setSelectedApplicationId(null)}
                onStageChange={handleStageChange}
                onUpdate={fetchApplications}
                onRemove={handleRemove}
            />

            <FloatingActionBar onAddApplication={() => setIsModalOpen(true)} />

            <AddApplicationModal
                isOpen={isModalOpen}
                onClose={() => setIsModalOpen(false)}
                onCreated={fetchApplications}
            />

            <JobDetailModal
                job={modalJob}
                isOpen={modalJob !== null}
                onClose={() => setModalJob(null)}
            />
        </div>
    );
}
