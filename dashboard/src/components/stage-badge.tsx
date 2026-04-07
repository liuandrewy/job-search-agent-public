'use client';

import type { ApplicationStage } from '@/lib/crm-types';
import { STAGE_COLORS, STAGE_LABELS } from '@/lib/constants';

interface StageBadgeProps {
    stage: ApplicationStage;
    size?: 'sm' | 'md' | 'lg';
    showDays?: number;
}

export function StageBadge({ stage, size = 'md', showDays }: StageBadgeProps) {
    const colors = STAGE_COLORS[stage];
    const label = STAGE_LABELS[stage];

    const sizeClasses = {
        sm: 'px-1.5 py-0.5 text-xs',
        md: 'px-2 py-1 text-sm',
        lg: 'px-3 py-1.5 text-base',
    };

    const daysText = showDays !== undefined
        ? (showDays < 1 ? '< 1d' : `${showDays}d`)
        : null;

    return (
        <span
            className={`inline-flex items-center gap-1.5 rounded-full font-medium ${colors.bg} ${colors.text} ${sizeClasses[size]}`}
        >
            {label}
            {daysText && (
                <span className="opacity-75">{daysText}</span>
            )}
        </span>
    );
}
