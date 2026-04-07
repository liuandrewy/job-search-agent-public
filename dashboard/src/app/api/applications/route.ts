import { NextRequest, NextResponse } from 'next/server';
import { getApplications, createApplication } from '@/lib/crm-supabase';
import { ALL_STAGES, CreateApplicationPayload, ApplicationStage } from '@/lib/crm-types';

function validateRequired(body: Record<string, unknown>, fields: string[]): string | null {
    for (const field of fields) {
        if (!body[field] || (typeof body[field] === 'string' && (body[field] as string).trim() === '')) {
            return `${field} is required`;
        }
    }
    return null;
}

function isValidStage(stage: unknown): stage is ApplicationStage {
    return typeof stage === 'string' && ALL_STAGES.includes(stage as ApplicationStage);
}

/**
 * GET /api/applications
 * Fetch applications with optional status filter
 * Query params: status = 'active' | 'closed' | 'all' (default: 'active')
 */
export async function GET(request: NextRequest) {
    try {
        const { searchParams } = new URL(request.url);
        const status = searchParams.get('status') || 'active';

        if (status !== 'active' && status !== 'closed' && status !== 'all') {
            return NextResponse.json(
                { error: 'Invalid status parameter. Must be active, closed, or all' },
                { status: 400 }
            );
        }

        const applications = await getApplications(status);

        return NextResponse.json({ applications }, { status: 200 });
    } catch (error) {
        console.error('GET /api/applications error:', error);
        return NextResponse.json(
            { error: 'Failed to fetch applications' },
            { status: 500 }
        );
    }
}

/**
 * POST /api/applications
 * Create a new application
 * Body: { job_id?, company_name, role_title, apply_url?, stage?, notes? }
 */
export async function POST(request: NextRequest) {
    try {
        const body = await request.json() as Record<string, unknown>;

        // Validate required fields
        const validationError = validateRequired(body, ['company_name', 'role_title']);
        if (validationError) {
            return NextResponse.json(
                { error: validationError },
                { status: 400 }
            );
        }

        // Validate stage if provided
        if (body.stage !== undefined && !isValidStage(body.stage)) {
            return NextResponse.json(
                { error: 'Invalid stage' },
                { status: 400 }
            );
        }

        const payload: CreateApplicationPayload = {
            company_name: (body.company_name as string).trim(),
            role_title: (body.role_title as string).trim(),
        };

        if (body.job_id && typeof body.job_id === 'string') {
            payload.job_id = body.job_id;
        }
        if (body.apply_url && typeof body.apply_url === 'string') {
            payload.apply_url = body.apply_url;
        }
        if (body.stage && isValidStage(body.stage)) {
            payload.stage = body.stage;
        }
        if (body.notes && typeof body.notes === 'string') {
            payload.notes = body.notes;
        }
        if (body.source === 'agent' || body.source === 'manual') {
            payload.source = body.source;
        }

        const application = await createApplication(payload);

        return NextResponse.json({ application }, { status: 201 });
    } catch (error) {
        console.error('POST /api/applications error:', error);
        return NextResponse.json(
            { error: 'Failed to create application' },
            { status: 500 }
        );
    }
}
