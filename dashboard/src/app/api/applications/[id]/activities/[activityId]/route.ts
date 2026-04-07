import { NextRequest, NextResponse } from 'next/server';
import { deleteActivity, updateActivityDate } from '@/lib/crm-supabase';

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type RouteContext = { params: Promise<{ id: string; activityId: string }> };

/**
 * PATCH /api/applications/[id]/activities/[activityId]
 * Update an activity log entry's date
 * Body: { created_at: string (ISO date) }
 */
export async function PATCH(
    request: NextRequest,
    { params }: RouteContext
) {
    try {
        const { id, activityId } = await params;

        if (!UUID_REGEX.test(id) || !UUID_REGEX.test(activityId)) {
            return NextResponse.json(
                { error: 'Invalid ID format' },
                { status: 400 }
            );
        }

        const body = await request.json() as Record<string, unknown>;

        if (!body.created_at || typeof body.created_at !== 'string') {
            return NextResponse.json(
                { error: 'created_at is required (ISO date string)' },
                { status: 400 }
            );
        }

        await updateActivityDate(activityId, body.created_at);

        return NextResponse.json({ success: true });
    } catch (error) {
        console.error('PATCH /api/applications/[id]/activities/[activityId] error:', error);
        return NextResponse.json(
            { error: 'Failed to update activity' },
            { status: 500 }
        );
    }
}

/**
 * DELETE /api/applications/[id]/activities/[activityId]
 * Delete an activity log entry
 */
export async function DELETE(
    _request: NextRequest,
    { params }: RouteContext
) {
    try {
        const { id, activityId } = await params;

        if (!UUID_REGEX.test(id) || !UUID_REGEX.test(activityId)) {
            return NextResponse.json(
                { error: 'Invalid ID format' },
                { status: 400 }
            );
        }

        await deleteActivity(activityId);

        return NextResponse.json({ success: true });
    } catch (error) {
        console.error('DELETE /api/applications/[id]/activities/[activityId] error:', error);
        return NextResponse.json(
            { error: 'Failed to delete activity' },
            { status: 500 }
        );
    }
}
