/**
 * CRM Supabase Client Functions
 *
 * Database operations for the CRM pipeline layer including:
 * - Application CRUD operations
 * - Activity log management
 * - Job linkage
 */

import { supabase } from './supabase'
import type {
    Application,
    ApplicationWithMeta,
    ActivityLogEntry,
    ActivityEventType,
    CreateApplicationPayload,
    UpdateApplicationPayload,
    ApplicationStage,
    StageDurations,
} from './crm-types'
import { ACTIVE_STAGES, TERMINAL_STAGES } from './crm-types'

// ============================================================================
// APPLICATIONS CRUD
// ============================================================================

/**
 * Fetch all applications with computed metadata fields.
 * Joins latest activity_log entry for each application.
 * Computes days_in_stage from updated_at.
 *
 * @param filter - Filter by 'active' (in-progress), 'closed' (terminal), or 'all'
 * @returns Array of applications with computed metadata
 */
export async function getApplications(
    filter: 'active' | 'closed' | 'all' = 'all'
): Promise<ApplicationWithMeta[]> {
    // Build the base query
    let query = supabase
        .from('applications')
        .select('*')
        .order('updated_at', { ascending: false })

    // Apply stage filter
    if (filter === 'active') {
        query = query.in('stage', ACTIVE_STAGES as unknown as string[])
    } else if (filter === 'closed') {
        query = query.in('stage', TERMINAL_STAGES as unknown as string[])
    }

    const { data: applications, error } = await query

    if (error) {
        console.error('Error fetching applications:', error)
        throw error
    }

    if (!applications || applications.length === 0) {
        return []
    }

    // Get activity counts, latest activity, and previous stage for each application
    const applicationIds = applications.map(a => a.id)

    const { data: activityData, error: activityError } = await supabase
        .from('activity_log')
        .select('application_id, content, event_type, old_value, new_value, created_at')
        .in('application_id', applicationIds)
        .order('created_at', { ascending: false })

    if (activityError) {
        console.error('Error fetching activity data:', activityError)
    }

    // Build lookup maps for activity data
    const activityCounts: Record<string, number> = {}
    const latestActivity: Record<string, string | null> = {}
    const previousStage: Record<string, string | null> = {}
    // Store stage_change events per application for duration computation
    const stageChangesByApp: Record<string, Array<{ new_value: string; created_at: string }>> = {}

    for (const activity of activityData || []) {
        const appId = activity.application_id
        activityCounts[appId] = (activityCounts[appId] || 0) + 1
        if (!(appId in latestActivity)) {
            latestActivity[appId] = activity.content
        }
        // Get the previous stage from the most recent stage_change event
        if (!(appId in previousStage) && activity.event_type === 'stage_change' && activity.old_value) {
            previousStage[appId] = activity.old_value
        }
        // Collect stage_change events for duration computation
        if (activity.event_type === 'stage_change' && activity.new_value) {
            if (!stageChangesByApp[appId]) {
                stageChangesByApp[appId] = []
            }
            stageChangesByApp[appId].push({
                new_value: activity.new_value,
                created_at: activity.created_at,
            })
        }
    }

    // Compute stage durations for each application
    const stageDurationsByApp: Record<string, StageDurations> = {}
    const now = Date.now()
    const msPerDay = 1000 * 60 * 60 * 24

    for (const appId of applicationIds) {
        const events = stageChangesByApp[appId] || []
        // Events are in DESC order, reverse to get chronological order
        events.reverse()

        const durations: StageDurations = {}

        for (let i = 0; i < events.length; i++) {
            const stage = events[i].new_value as ApplicationStage
            const stageStart = new Date(events[i].created_at).getTime()
            // End time is either the next stage change or now
            const stageEnd = i < events.length - 1
                ? new Date(events[i + 1].created_at).getTime()
                : now

            const daysInStage = (stageEnd - stageStart) / msPerDay
            // Accumulate days (in case stage was revisited)
            durations[stage] = (durations[stage] || 0) + daysInStage
        }

        stageDurationsByApp[appId] = durations
    }

    // Batch-fetch judge reviews for applications that have a job_id
    const jobIds = applications
        .map(a => a.job_id)
        .filter((id): id is string => id !== null)
    const judgeByJobId: Record<string, { verdict: string; adjusted_coverage: number | null; one_liner: string }> = {}

    if (jobIds.length > 0) {
        const { data: judgeData, error: judgeError } = await supabase
            .from('judge_reviews')
            .select('job_id, verdict, adjusted_coverage, one_liner')
            .in('job_id', jobIds)

        if (judgeError) {
            console.error('Error fetching judge reviews:', judgeError)
        }

        for (const jr of judgeData || []) {
            // If multiple reviews per job_id, last one wins (table has UNIQUE(job_id, model))
            judgeByJobId[jr.job_id] = jr
        }
    }

    // Compute metadata for each application
    return applications.map(app => {
        const judge = app.job_id ? judgeByJobId[app.job_id] : null
        return {
            ...app,
            days_in_stage: Math.floor(
                (now - new Date(app.updated_at).getTime()) / msPerDay
            ),
            latest_activity: latestActivity[app.id] || null,
            activity_count: activityCounts[app.id] || 0,
            previous_stage: (previousStage[app.id] as ApplicationStage) || null,
            stage_durations: stageDurationsByApp[app.id] || {},
            judge_verdict: judge?.verdict ?? null,
            judge_coverage: judge?.adjusted_coverage ?? null,
            judge_one_liner: judge?.one_liner ?? null,
        }
    }) as ApplicationWithMeta[]
}

/**
 * Fetch a single application with its full activity log.
 *
 * @param id - The application ID
 * @returns The application and its activity log entries
 */
export async function getApplication(
    id: string
): Promise<{ application: Application; activities: ActivityLogEntry[] }> {
    const [appResult, activitiesResult] = await Promise.all([
        supabase
            .from('applications')
            .select('*')
            .eq('id', id)
            .single(),
        supabase
            .from('activity_log')
            .select('*')
            .eq('application_id', id)
            .order('created_at', { ascending: false }),
    ])

    if (appResult.error) {
        console.error('Error fetching application:', appResult.error)
        throw appResult.error
    }

    if (activitiesResult.error) {
        console.error('Error fetching activities:', activitiesResult.error)
        throw activitiesResult.error
    }

    return {
        application: appResult.data as Application,
        activities: (activitiesResult.data || []) as ActivityLogEntry[],
    }
}

/**
 * Create a new application with an initial activity log entry.
 * If notes are provided, also logs a 'note' event.
 * If stage is 'applied', sets applied_at timestamp.
 * If job_id is provided, links the job to this application.
 *
 * @param payload - The application creation payload
 * @returns The created application
 */
export async function createApplication(
    payload: CreateApplicationPayload
): Promise<Application> {
    const stage = payload.stage || 'saved'
    const now = new Date().toISOString()

    // Build the insert data
    const insertData: Record<string, unknown> = {
        company_name: payload.company_name,
        role_title: payload.role_title,
        stage,
        created_at: now,
        updated_at: now,
    }

    if (payload.job_id) {
        insertData.job_id = payload.job_id
    }
    if (payload.apply_url) {
        insertData.apply_url = payload.apply_url
    }
    if (stage === 'applied') {
        insertData.applied_at = now
    }
    if (payload.notes) {
        insertData.notes_summary = payload.notes
    }
    if (payload.source) {
        insertData.source = payload.source
    }

    // Create the application
    const { data: application, error } = await supabase
        .from('applications')
        .insert(insertData)
        .select()
        .single()

    if (error) {
        console.error('Error creating application:', error)
        throw error
    }

    // Log the creation event
    await logActivity(application.id, 'stage_change', {
        content: `Application created with stage: ${stage}`,
        new_value: stage,
    })

    // Log notes if provided
    if (payload.notes) {
        await logActivity(application.id, 'note', {
            content: payload.notes,
        })
    }

    // Link job to application if job_id provided
    if (payload.job_id) {
        await linkJobToApplication(payload.job_id, application.id)
    }

    return application as Application
}

/**
 * Update an application's fields.
 * Automatically logs stage changes to activity_log with old and new values.
 * Automatically sets timestamps based on stage transitions.
 *
 * @param id - The application ID
 * @param payload - The fields to update
 * @returns The updated application
 */
export async function updateApplication(
    id: string,
    payload: UpdateApplicationPayload
): Promise<Application> {
    // If stage is changing, fetch current stage first
    let oldStage: string | null = null
    if (payload.stage) {
        const { data: current, error: fetchError } = await supabase
            .from('applications')
            .select('stage')
            .eq('id', id)
            .single()

        if (fetchError) {
            console.error('Error fetching current application:', fetchError)
            throw fetchError
        }
        oldStage = current.stage
    }

    // Build update data
    const updateData: Record<string, unknown> = {
        updated_at: new Date().toISOString(),
    }

    // Copy allowed fields
    if (payload.stage !== undefined) updateData.stage = payload.stage
    if (payload.recruiter_name !== undefined) updateData.recruiter_name = payload.recruiter_name
    if (payload.recruiter_email !== undefined) updateData.recruiter_email = payload.recruiter_email
    if (payload.hiring_manager_name !== undefined) updateData.hiring_manager_name = payload.hiring_manager_name
    if (payload.salary_offer !== undefined) updateData.salary_offer = payload.salary_offer
    if (payload.salary_min !== undefined) updateData.salary_min = payload.salary_min
    if (payload.salary_max !== undefined) updateData.salary_max = payload.salary_max
    if (payload.bonus_pct !== undefined) updateData.bonus_pct = payload.bonus_pct
    if (payload.equity_notes !== undefined) updateData.equity_notes = payload.equity_notes
    if (payload.resume_version !== undefined) updateData.resume_version = payload.resume_version

    // Set stage-specific timestamps
    if (payload.stage) {
        const now = new Date().toISOString()
        switch (payload.stage) {
            case 'applied':
                updateData.applied_at = now
                break
            case 'rejected_app':
            case 'rejected_interview':
                updateData.rejected_at = now
                updateData.closed_at = now
                break
            case 'offer':
                updateData.offer_at = now
                break
            case 'accepted':
            case 'declined':
            case 'withdrawn':
                updateData.closed_at = now
                break
        }
    }

    // Perform the update
    const { data: application, error } = await supabase
        .from('applications')
        .update(updateData)
        .eq('id', id)
        .select()
        .single()

    if (error) {
        console.error('Error updating application:', error)
        throw error
    }

    // Log stage change if applicable
    if (payload.stage && oldStage && oldStage !== payload.stage) {
        await logActivity(id, 'stage_change', {
            content: `Stage changed from ${oldStage} to ${payload.stage}`,
            old_value: oldStage,
            new_value: payload.stage,
        })
    }

    // Log metadata updates for other fields
    const metadataFields = ['recruiter_name', 'recruiter_email', 'hiring_manager_name', 'salary_offer', 'salary_min', 'salary_max', 'bonus_pct', 'equity_notes', 'resume_version']
    const updatedMetadata = metadataFields.filter(
        f => payload[f as keyof UpdateApplicationPayload] !== undefined
    )
    if (updatedMetadata.length > 0 && !payload.stage) {
        await logActivity(id, 'metadata_update', {
            content: `Updated: ${updatedMetadata.join(', ')}`,
            metadata: Object.fromEntries(
                updatedMetadata.map(f => [f, payload[f as keyof UpdateApplicationPayload]])
            ),
        })
    }

    return application as Application
}

/**
 * Add a note to an application.
 * Logs the note to activity_log and updates notes_summary on the application.
 *
 * @param applicationId - The application ID
 * @param content - The note content
 * @returns The created activity log entry
 */
export async function addNote(
    applicationId: string,
    content: string
): Promise<ActivityLogEntry> {
    // Update the notes_summary on the application
    const { error: updateError } = await supabase
        .from('applications')
        .update({
            notes_summary: content,
            updated_at: new Date().toISOString(),
        })
        .eq('id', applicationId)

    if (updateError) {
        console.error('Error updating notes_summary:', updateError)
        throw updateError
    }

    // Log the note
    return logActivity(applicationId, 'note', { content })
}

// ============================================================================
// ACTIVITY LOG
// ============================================================================

/**
 * Fetch the activity log for an application, ordered by created_at DESC.
 *
 * @param applicationId - The application ID
 * @returns Array of activity log entries
 */
export async function getActivityLog(
    applicationId: string
): Promise<ActivityLogEntry[]> {
    const { data, error } = await supabase
        .from('activity_log')
        .select('*')
        .eq('application_id', applicationId)
        .order('created_at', { ascending: false })

    if (error) {
        console.error('Error fetching activity log:', error)
        throw error
    }

    return (data || []) as ActivityLogEntry[]
}

/**
 * Internal helper to log an activity entry.
 */
async function logActivity(
    applicationId: string,
    eventType: ActivityEventType,
    data: {
        content?: string
        old_value?: string
        new_value?: string
        metadata?: Record<string, unknown>
        created_at?: string
    }
): Promise<ActivityLogEntry> {
    const { data: entry, error } = await supabase
        .from('activity_log')
        .insert({
            application_id: applicationId,
            event_type: eventType,
            content: data.content || null,
            old_value: data.old_value || null,
            new_value: data.new_value || null,
            metadata: data.metadata || null,
            created_at: data.created_at || new Date().toISOString(),
        })
        .select()
        .single()

    if (error) {
        console.error('Error logging activity:', error)
        throw error
    }

    return entry as ActivityLogEntry
}

/**
 * Add an interview log entry to an application.
 *
 * @param applicationId - The application ID
 * @param data - Interview details (round, date, interviewer, notes)
 * @returns The created activity log entry
 */
export async function addInterview(
    applicationId: string,
    data: {
        round: string
        date?: string
        interviewer?: string
        notes?: string
    }
): Promise<ActivityLogEntry> {
    const parts = [data.round]
    if (data.interviewer) parts.push(`with ${data.interviewer}`)
    const content = parts.join(' ')

    return logActivity(applicationId, 'interview_log', {
        content,
        metadata: {
            round: data.round,
            date: data.date || null,
            interviewer: data.interviewer || null,
            notes: data.notes || null,
        },
        created_at: data.date ? new Date(data.date + 'T12:00:00Z').toISOString() : undefined,
    })
}

/**
 * Manually log a stage change event with an optional custom date.
 * Does NOT change the application's current stage — only adds a timeline entry
 * so stage duration bars reflect reality.
 */
export async function addStageChangeEvent(
    applicationId: string,
    data: {
        from_stage: string
        to_stage: string
        date?: string
    }
): Promise<ActivityLogEntry> {
    const timestamp = data.date ? new Date(data.date + 'T12:00:00Z').toISOString() : undefined

    return logActivity(applicationId, 'stage_change', {
        content: `Stage changed from ${data.from_stage} to ${data.to_stage}`,
        old_value: data.from_stage,
        new_value: data.to_stage,
        created_at: timestamp,
    })
}

// ============================================================================
/**
 * Update an activity log entry's created_at timestamp.
 */
export async function updateActivityDate(activityId: string, createdAt: string): Promise<void> {
    const { error } = await supabase
        .from('activity_log')
        .update({ created_at: createdAt })
        .eq('id', activityId)

    if (error) {
        console.error('Error updating activity date:', error)
        throw error
    }
}

/**
 * Delete an activity log entry.
 */
export async function deleteActivity(activityId: string): Promise<void> {
    const { error } = await supabase
        .from('activity_log')
        .delete()
        .eq('id', activityId)

    if (error) {
        console.error('Error deleting activity:', error)
        throw error
    }
}

// JOBS LINKAGE
// ============================================================================

/**
 * Link a job to an application by setting jobs.application_id.
 *
 * @param jobId - The job ID
 * @param applicationId - The application ID
 */
export async function linkJobToApplication(
    jobId: string,
    applicationId: string
): Promise<void> {
    const { error } = await supabase
        .from('jobs')
        .update({ application_id: applicationId })
        .eq('id', jobId)

    if (error) {
        console.error('Error linking job to application:', error)
        throw error
    }
}

/**
 * Delete an application and unlink any associated job.
 *
 * @param applicationId - The application ID to delete
 */
export async function deleteApplication(applicationId: string): Promise<void> {
    // First, get the application to find the linked job_id
    const { data: app, error: fetchError } = await supabase
        .from('applications')
        .select('job_id')
        .eq('id', applicationId)
        .single()

    if (fetchError) {
        console.error('Error fetching application for deletion:', fetchError)
        throw fetchError
    }

    // Unlink ALL jobs pointing to this application (FK is NO ACTION, must clear before delete)
    const { error: unlinkError } = await supabase
        .from('jobs')
        .update({ application_id: null })
        .eq('application_id', applicationId)

    if (unlinkError) {
        console.error('Error unlinking jobs from application:', unlinkError)
        throw unlinkError
    }

    // Delete activity log entries first (foreign key constraint)
    const { error: activityError } = await supabase
        .from('activity_log')
        .delete()
        .eq('application_id', applicationId)

    if (activityError) {
        console.error('Error deleting activity log:', activityError)
        throw activityError
    }

    // Delete the application
    const { error: deleteError } = await supabase
        .from('applications')
        .delete()
        .eq('id', applicationId)

    if (deleteError) {
        console.error('Error deleting application:', deleteError)
        throw deleteError
    }
}
