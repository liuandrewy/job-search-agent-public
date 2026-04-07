import { NextRequest, NextResponse } from 'next/server';
import { addInterview } from '@/lib/crm-supabase';

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function isValidUUID(id: string): boolean {
    return UUID_REGEX.test(id);
}

type RouteContext = { params: Promise<{ id: string }> };

/**
 * POST /api/applications/[id]/interviews
 * Log an interview for an application
 * Body: { round: string, date?: string, interviewer?: string, notes?: string }
 */
export async function POST(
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

        if (!body.round || typeof body.round !== 'string' || body.round.trim() === '') {
            return NextResponse.json(
                { error: 'round is required (e.g., "Phone Screen", "Onsite Round 1")' },
                { status: 400 }
            );
        }

        const activity = await addInterview(id, {
            round: (body.round as string).trim(),
            date: typeof body.date === 'string' ? body.date.trim() : undefined,
            interviewer: typeof body.interviewer === 'string' ? body.interviewer.trim() : undefined,
            notes: typeof body.notes === 'string' ? body.notes.trim() : undefined,
        });

        return NextResponse.json({ activity }, { status: 201 });
    } catch (error) {
        console.error('POST /api/applications/[id]/interviews error:', error);

        if (error instanceof Error && error.message.includes('not found')) {
            return NextResponse.json(
                { error: 'Application not found' },
                { status: 404 }
            );
        }

        return NextResponse.json(
            { error: 'Failed to log interview' },
            { status: 500 }
        );
    }
}
