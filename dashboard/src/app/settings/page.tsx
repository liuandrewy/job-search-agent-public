'use client';

import { useState, useEffect } from 'react';
import { Save, Loader2, RotateCcw } from 'lucide-react';

interface JobProfile {
    id: string;
    background: string;
    target_criteria: string;
    exclusion_criteria: string;
    seniority_min_years: number;
    seniority_max_years: number;
    updated_at: string;
}

const DEFAULT_PROFILE: Omit<JobProfile, 'id' | 'updated_at'> = {
    background: `3-8 years in Strategy & Operations at tech companies. Has held titles like "Strategy & Ops," "Business Operations," "Chief of Staff." Experience spans strategic planning, cross-functional program management, executive decision support, and building operational infrastructure. Currently building AI agent tooling (Python, Supabase, Vercel) as a skill acquisition project.`,
    target_criteria: `- Roles where the core job is thinking about the business, not running a functional silo
- Cross-functional scope (works across teams, not embedded in one)
- Proximity to leadership and strategic decisions
- Companies in tech, AI/ML, or tech-adjacent industries
- Located in Austin, TX or fully remote (US)
- Seniority: Manager through Director level (3-10 years experience range)
- Compensation: $120K+ base (or startup equity-adjusted equivalent)`,
    exclusion_criteria: `- Functional operations roles where "Operations" means running one department's processes (Sales Ops, Customer Ops, HR Ops, IT Ops, DevOps, ML Ops, Revenue Ops, Marketing Ops)
- Entry-level roles (Coordinator, Associate, Junior, Analyst I)
- C-suite roles (CEO, COO, CFO, CTO)
- Senior Director+ or VP roles requiring 10+ years experience
- Individual contributor roles in engineering, design, data science, or product
- Roles in recruiting, marketing execution, sales, or customer support
- Roles at non-tech companies unless the role itself is tech/AI-focused`,
    seniority_min_years: 3,
    seniority_max_years: 10,
};

export default function SettingsPage() {
    const [profile, setProfile] = useState<JobProfile | null>(null);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [success, setSuccess] = useState(false);

    useEffect(() => {
        fetchProfile();
    }, []);

    async function fetchProfile() {
        try {
            const res = await fetch('/api/profile');
            if (res.ok) {
                const data = await res.json();
                setProfile(data.profile);
            } else if (res.status === 404) {
                setProfile(null);
            }
        } catch (err) {
            console.error('Failed to fetch profile:', err);
            setError('Failed to load profile');
        } finally {
            setLoading(false);
        }
    }

    async function handleSave() {
        setSaving(true);
        setError(null);
        setSuccess(false);

        const dataToSave = profile || DEFAULT_PROFILE;

        try {
            const res = await fetch('/api/profile', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(dataToSave),
            });

            if (!res.ok) {
                throw new Error('Failed to save');
            }

            const data = await res.json();
            setProfile(data.profile);
            setSuccess(true);
            setTimeout(() => setSuccess(false), 3000);
        } catch (err) {
            console.error('Failed to save profile:', err);
            setError('Failed to save profile');
        } finally {
            setSaving(false);
        }
    }

    function handleReset() {
        setProfile({
            id: profile?.id || '',
            updated_at: profile?.updated_at || '',
            ...DEFAULT_PROFILE,
        });
    }

    function updateField(field: keyof JobProfile, value: string | number) {
        if (profile) {
            setProfile({ ...profile, [field]: value });
        } else {
            setProfile({
                id: '',
                updated_at: '',
                ...DEFAULT_PROFILE,
                [field]: value,
            } as JobProfile);
        }
    }

    const currentProfile = profile || { ...DEFAULT_PROFILE, id: '', updated_at: '' };

    if (loading) {
        return (
            <div className="flex items-center justify-center py-12">
                <Loader2 className="animate-spin text-gray-400" size={24} />
            </div>
        );
    }

    return (
        <div className="max-w-4xl">
            <div className="flex items-center justify-between mb-6">
                <div>
                    <h1 className="text-2xl font-bold">Job Scoring Profile</h1>
                    <p className="text-sm text-gray-500 mt-1">
                        Configure the candidate profile used for resume matching
                    </p>
                </div>
                <div className="flex gap-2">
                    <button
                        onClick={handleReset}
                        className="flex items-center gap-2 px-4 py-2 border border-gray-300 text-gray-700 rounded-lg hover:bg-gray-50 text-sm font-medium"
                    >
                        <RotateCcw size={16} />
                        Reset to Default
                    </button>
                    <button
                        onClick={handleSave}
                        disabled={saving}
                        className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:bg-blue-400 text-sm font-medium"
                    >
                        {saving ? (
                            <Loader2 size={16} className="animate-spin" />
                        ) : (
                            <Save size={16} />
                        )}
                        Save Changes
                    </button>
                </div>
            </div>

            {error && (
                <div className="mb-4 p-3 bg-red-50 border border-red-200 text-red-700 rounded-lg text-sm">
                    {error}
                </div>
            )}

            {success && (
                <div className="mb-4 p-3 bg-green-50 border border-green-200 text-green-700 rounded-lg text-sm">
                    Profile saved successfully! Changes will apply to the next scoring run.
                </div>
            )}

            <div className="space-y-6">
                {/* Background */}
                <div className="bg-white rounded-lg border p-4">
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                        Candidate Background
                        <span className="font-normal text-gray-500 ml-2">
                            (your experience and skills)
                        </span>
                    </label>
                    <textarea
                        value={currentProfile.background}
                        onChange={(e) => updateField('background', e.target.value)}
                        rows={4}
                        className="w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                        placeholder="Describe your background, experience, and relevant skills..."
                    />
                    <p className="mt-1 text-xs text-gray-400">
                        This helps the LLM understand what makes you qualified for certain roles.
                    </p>
                </div>

                {/* Target Criteria */}
                <div className="bg-white rounded-lg border p-4">
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                        What You Want
                        <span className="font-normal text-gray-500 ml-2">
                            (criteria for good-fit roles)
                        </span>
                    </label>
                    <textarea
                        value={currentProfile.target_criteria}
                        onChange={(e) => updateField('target_criteria', e.target.value)}
                        rows={8}
                        className="w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 font-mono"
                        placeholder="- Cross-functional scope&#10;- Proximity to leadership&#10;- Tech companies..."
                    />
                    <p className="mt-1 text-xs text-gray-400">
                        List the attributes that make a role a good fit. Use bullet points for clarity.
                    </p>
                </div>

                {/* Exclusion Criteria */}
                <div className="bg-white rounded-lg border p-4">
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                        What You Do NOT Want
                        <span className="font-normal text-gray-500 ml-2">
                            (criteria to exclude roles)
                        </span>
                    </label>
                    <textarea
                        value={currentProfile.exclusion_criteria}
                        onChange={(e) => updateField('exclusion_criteria', e.target.value)}
                        rows={8}
                        className="w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 font-mono"
                        placeholder="- Sales Ops, Marketing Ops, etc.&#10;- Entry-level roles&#10;- Non-tech companies..."
                    />
                    <p className="mt-1 text-xs text-gray-400">
                        List role types, industries, or attributes that should be excluded.
                    </p>
                </div>

                {/* Seniority Range */}
                <div className="bg-white rounded-lg border p-4">
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                        Seniority Range (years of experience)
                    </label>
                    <div className="flex items-center gap-4">
                        <div className="flex items-center gap-2">
                            <span className="text-sm text-gray-500">Min:</span>
                            <input
                                type="number"
                                min={0}
                                max={20}
                                value={currentProfile.seniority_min_years}
                                onChange={(e) => updateField('seniority_min_years', parseInt(e.target.value) || 0)}
                                className="w-20 border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                            />
                        </div>
                        <div className="flex items-center gap-2">
                            <span className="text-sm text-gray-500">Max:</span>
                            <input
                                type="number"
                                min={0}
                                max={30}
                                value={currentProfile.seniority_max_years}
                                onChange={(e) => updateField('seniority_max_years', parseInt(e.target.value) || 0)}
                                className="w-20 border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                            />
                        </div>
                        <span className="text-sm text-gray-500">years</span>
                    </div>
                    <p className="mt-2 text-xs text-gray-400">
                        Roles requiring experience outside this range will be scored lower.
                    </p>
                </div>

                {/* Last Updated */}
                {profile?.updated_at && (
                    <div className="text-sm text-gray-500">
                        Last updated: {new Date(profile.updated_at).toLocaleString()}
                    </div>
                )}
            </div>
        </div>
    );
}
