import { NextRequest, NextResponse } from 'next/server';
import { supabase } from '@/lib/supabase';

/**
 * GET /api/profile
 * Fetch the job profile configuration (v2 format)
 */
export async function GET() {
    try {
        const { data, error } = await supabase
            .from('job_profile')
            .select('*')
            .eq('user_id', 'default')
            .single();

        if (error && error.code !== 'PGRST116') {
            console.error('Error fetching profile:', error);
            return NextResponse.json(
                { error: 'Failed to fetch profile' },
                { status: 500 }
            );
        }

        if (!data) {
            return NextResponse.json(
                { error: 'Profile not found' },
                { status: 404 }
            );
        }

        return NextResponse.json({ profile: data });
    } catch (error) {
        console.error('GET /api/profile error:', error);
        return NextResponse.json(
            { error: 'Failed to fetch profile' },
            { status: 500 }
        );
    }
}

/**
 * PUT /api/profile
 * Create or update the job profile configuration (v2 format)
 */
export async function PUT(request: NextRequest) {
    try {
        const body = await request.json();

        const profileData = {
            user_id: 'default',
            background: body.background || '',
            target_criteria: body.target_criteria || '',
            exclusion_criteria: body.exclusion_criteria || '',
            seniority_min_years: body.seniority_min_years ?? 3,
            seniority_max_years: body.seniority_max_years ?? 10,
            updated_at: new Date().toISOString(),
        };

        // Upsert the profile
        const { data, error } = await supabase
            .from('job_profile')
            .upsert(profileData, { onConflict: 'user_id' })
            .select()
            .single();

        if (error) {
            console.error('Error saving profile:', error);
            return NextResponse.json(
                { error: 'Failed to save profile' },
                { status: 500 }
            );
        }

        return NextResponse.json({ profile: data });
    } catch (error) {
        console.error('PUT /api/profile error:', error);
        return NextResponse.json(
            { error: 'Failed to save profile' },
            { status: 500 }
        );
    }
}
