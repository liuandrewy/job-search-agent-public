import { NextRequest, NextResponse } from 'next/server';
import { addStageChangeEvent } from '@/lib/crm-supabase';

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

type RouteContext = { params: Promise<{ id: string }> };

/**
 * POST /api/applications/[id]/stage-events
 * Manually log a stage change event (does not change current stage)
 * Body: { from_stage: string, to_stage: string, date?: string }
 */
export async function POST(
    request: NextRequest,
    { params }: RouteContext
) {
    try {
        const { id } = await params;

        if (!UUID_REGEX.test(id)) {
            return NextResponse.json(
                { error: 'Invalid application ID format' },
                { status: 400 }
            );
        }

        const body = await request.json() as Record<string, unknown>;

        if (!body.from_stage || typeof body.from_stage !== 'string') {
            return NextResponse.json(
                { error: 'from_stage is required' },
                { status: 400 }
            );
        }
        if (!body.to_stage || typeof body.to_stage !== 'string') {
            return NextResponse.json(
                { error: 'to_stage is required' },
                { status: 400 }
            );
        }

        const activity = await addStageChangeEvent(id, {
            from_stage: body.from_stage as string,
            to_stage: body.to_stage as string,
            date: typeof body.date === 'string' ? body.date : undefined,
        });

        return NextResponse.json({ activity }, { status: 201 });
    } catch (error) {
        console.error('POST /api/applications/[id]/stage-events error:', error);
        return NextResponse.json(
            { error: 'Failed to log stage change event' },
            { status: 500 }
        );
    }
}
