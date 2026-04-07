import { NextRequest, NextResponse } from 'next/server';
import { getApplication, updateApplication, deleteApplication } from '@/lib/crm-supabase';
import { supabase } from '@/lib/supabase';
import { ALL_STAGES, UpdateApplicationPayload, ApplicationStage, StageDurations, ActivityLogEntry } from '@/lib/crm-types';

/**
 * Compute stage durations from activity log entries
 */
function computeStageDurations(activities: ActivityLogEntry[]): StageDurations {
    // Filter to stage_change events and sort chronologically (oldest first)
    const stageChanges = activities
        .filter(a => a.event_type === 'stage_change' && a.new_value)
        .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime());

    const durations: StageDurations = {};
    const now = Date.now();
    const msPerDay = 1000 * 60 * 60 * 24;

    for (let i = 0; i < stageChanges.length; i++) {
        const stage = stageChanges[i].new_value as ApplicationStage;
        const stageStart = new Date(stageChanges[i].created_at).getTime();
        // End time is either the next stage change or now
        const stageEnd = i < stageChanges.length - 1
            ? new Date(stageChanges[i + 1].created_at).getTime()
            : now;

        const daysInStage = (stageEnd - stageStart) / msPerDay;
        // Accumulate days (in case stage was revisited)
        durations[stage] = (durations[stage] || 0) + daysInStage;
    }

    return durations;
}

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function isValidUUID(id: string): boolean {
    return UUID_REGEX.test(id);
}

function isValidStage(stage: unknown): stage is ApplicationStage {
    return typeof stage === 'string' && ALL_STAGES.includes(stage as ApplicationStage);
}

type RouteContext = { params: Promise<{ id: string }> };

/**
 * GET /api/applications/[id]
 * Fetch a single application with its activity log
 */
export async function GET(
    request: NextRequest,
    { params }: RouteContext
) {
    try {
        const { id } = await params;

        if (!isValidUUID(id)) {
            return NextResponse.json(
                { error: 'Invalid application ID format' },
                { status: 400 }
            );
        }

        const result = await getApplication(id);

        if (!result.application) {
            return NextResponse.json(
                { error: 'Application not found' },
                { status: 404 }
            );
        }

        // Compute stage durations from activity log
        const stage_durations = computeStageDurations(result.activities);

        // Fetch judge review for this application's job
        let judge_review = null;
        if (result.application.job_id) {
            const { data: jr } = await supabase
                .from('judge_reviews')
                .select('verdict, confidence, adjusted_coverage, narrative_fit, hiring_manager_reaction, strongest_signal, red_flag, one_liner, key_requirements, requirement_gaps, industry_fit, industry_reasoning, scored_at')
                .eq('job_id', result.application.job_id)
                .order('scored_at', { ascending: false })
                .limit(1)
                .maybeSingle();
            judge_review = jr;
        }

        return NextResponse.json(
            {
                application: result.application,
                activities: result.activities,
                stage_durations,
                judge_review,
            },
            { status: 200 }
        );
    } catch (error) {
        console.error('GET /api/applications/[id] error:', error);
        return NextResponse.json(
            { error: 'Failed to fetch application' },
            { status: 500 }
        );
    }
}

/**
 * PATCH /api/applications/[id]
 * Update an application
 * Body: { stage?, recruiter_name?, recruiter_email?, hiring_manager_name?, salary_offer?, resume_version? }
 */
export async function PATCH(
    request: NextRequest,
    { params }: RouteContext
) {
    try {
        const { id } = await params;

        if (!isValidUUID(id)) {
            return NextResponse.json(
                { error: 'Invalid application ID format' },
                { status: 400 }
            );
        }

        const body = await request.json() as Record<string, unknown>;

        // Build the update payload from valid fields
        const payload: UpdateApplicationPayload = {};
        const stringFields: (keyof UpdateApplicationPayload)[] = [
            'stage',
            'recruiter_name',
            'recruiter_email',
            'hiring_manager_name',
            'salary_offer',
            'equity_notes',
            'resume_version',
        ];
        const numericFields: (keyof UpdateApplicationPayload)[] = [
            'salary_min',
            'salary_max',
            'bonus_pct',
        ];

        for (const field of stringFields) {
            if (body[field] !== undefined) {
                if (field === 'stage') {
                    if (!isValidStage(body[field])) {
                        return NextResponse.json(
                            { error: 'Invalid stage' },
                            { status: 400 }
                        );
                    }
                    payload.stage = body[field] as ApplicationStage;
                } else if (typeof body[field] === 'string') {
                    (payload as Record<string, unknown>)[field] = body[field] as string;
                }
            }
        }
        for (const field of numericFields) {
            if (body[field] !== undefined) {
                // Allow null to clear the field
                if (body[field] === null) {
                    (payload as Record<string, unknown>)[field] = null;
                } else if (typeof body[field] === 'number') {
                    (payload as Record<string, unknown>)[field] = body[field];
                }
            }
        }

        // Handle applied_at date directly (not in UpdateApplicationPayload)
        let extraUpdates: Record<string, unknown> = {};
        if (body.applied_at !== undefined) {
            extraUpdates.applied_at = body.applied_at;
        }

        // Check at least one field is being updated
        if (Object.keys(payload).length === 0 && Object.keys(extraUpdates).length === 0) {
            return NextResponse.json(
                { error: 'No fields to update' },
                { status: 400 }
            );
        }

        // If only extra updates (applied_at), do a direct supabase update
        if (Object.keys(payload).length === 0 && Object.keys(extraUpdates).length > 0) {
            const { data: updated, error } = await supabase
                .from('applications')
                .update({ ...extraUpdates, updated_at: new Date().toISOString() })
                .eq('id', id)
                .select()
                .single();
            if (error) throw error;
            return NextResponse.json({ application: updated }, { status: 200 });
        }

        const application = await updateApplication(id, payload);

        // Apply extra updates if any
        if (Object.keys(extraUpdates).length > 0 && application) {
            await supabase
                .from('applications')
                .update(extraUpdates)
                .eq('id', id);
        }

        if (!application) {
            return NextResponse.json(
                { error: 'Application not found' },
                { status: 404 }
            );
        }

        return NextResponse.json({ application }, { status: 200 });
    } catch (error: unknown) {
        console.error('PATCH /api/applications/[id] error:', error);

        // Supabase errors are plain objects with {code, message, details}
        const errMsg = error instanceof Error
            ? error.message
            : (error as Record<string, unknown>)?.message ?? JSON.stringify(error);

        // Check for not found error from supabase
        if (typeof errMsg === 'string' && errMsg.includes('not found')) {
            return NextResponse.json(
                { error: 'Application not found' },
                { status: 404 }
            );
        }

        return NextResponse.json(
            { error: `Failed to update application: ${errMsg}` },
            { status: 500 }
        );
    }
}

/**
 * DELETE /api/applications/[id]
 * Delete an application and unlink it from any associated job
 */
export async function DELETE(
    request: NextRequest,
    { params }: RouteContext
) {
    try {
        const { id } = await params;

        if (!isValidUUID(id)) {
            return NextResponse.json(
                { error: 'Invalid application ID format' },
                { status: 400 }
            );
        }

        await deleteApplication(id);

        return NextResponse.json({ success: true }, { status: 200 });
    } catch (error) {
        console.error('DELETE /api/applications/[id] error:', error);

        if (error instanceof Error && error.message.includes('not found')) {
            return NextResponse.json(
                { error: 'Application not found' },
                { status: 404 }
            );
        }

        return NextResponse.json(
            { error: 'Failed to delete application' },
            { status: 500 }
        );
    }
}
