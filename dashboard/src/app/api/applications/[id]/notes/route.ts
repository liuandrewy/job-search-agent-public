import { NextRequest, NextResponse } from 'next/server';
import { addNote } from '@/lib/crm-supabase';

const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const MAX_NOTE_LENGTH = 5000;

function isValidUUID(id: string): boolean {
    return UUID_REGEX.test(id);
}

type RouteContext = { params: Promise<{ id: string }> };

/**
 * POST /api/applications/[id]/notes
 * Add a note to an application
 * Body: { content: string }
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

        // Validate content
        if (!body.content || typeof body.content !== 'string') {
            return NextResponse.json(
                { error: 'content is required' },
                { status: 400 }
            );
        }

        const content = body.content.trim();

        if (content === '') {
            return NextResponse.json(
                { error: 'content is required' },
                { status: 400 }
            );
        }

        if (content.length > MAX_NOTE_LENGTH) {
            return NextResponse.json(
                { error: `content exceeds maximum length of ${MAX_NOTE_LENGTH} characters` },
                { status: 400 }
            );
        }

        const activity = await addNote(id, content);

        return NextResponse.json({ activity }, { status: 201 });
    } catch (error) {
        console.error('POST /api/applications/[id]/notes error:', error);

        // Check for not found error from supabase
        if (error instanceof Error && error.message.includes('not found')) {
            return NextResponse.json(
                { error: 'Application not found' },
                { status: 404 }
            );
        }

        return NextResponse.json(
            { error: 'Failed to add note' },
            { status: 500 }
        );
    }
}
