'use client';

import type { ReactNode } from 'react';
import type { ApplicationStage, ApplicationWithMeta } from '@/lib/crm-types';
import { STAGE_LABELS } from '@/lib/constants';
import { StageCard } from './stage-card';

interface ExpandedStageDetailProps {
  applications: ApplicationWithMeta[];
  stage: ApplicationStage;
  onCardClick: (application: ApplicationWithMeta) => void;
  onStageChange: (id: string, newStage: ApplicationStage) => void;
  onRemove?: (id: string) => void;
  onViewJob?: (jobId: string) => void;
  fadingCardId?: string | null;
  companyFilter?: ReactNode;
}

export function ExpandedStageDetail({
  applications,
  stage,
  onCardClick,
  onStageChange,
  onRemove,
  onViewJob,
  fadingCardId,
  companyFilter,
}: ExpandedStageDetailProps) {
  return (
    <div className="max-w-[1440px] mx-auto px-6 py-6">
      {/* Header */}
      <div className="flex items-center justify-between mb-5">
        <div className="flex items-center gap-3">
          <h2 className="text-base font-semibold text-gray-900">
            {STAGE_LABELS[stage]}
          </h2>
          <span className="text-xs text-gray-400 font-medium">
            {applications.length} application{applications.length !== 1 ? 's' : ''}
          </span>
        </div>
        {companyFilter && <div>{companyFilter}</div>}
      </div>

      {/* 3-column card grid */}
      <div className="grid grid-cols-3 gap-4">
        {applications.map((app, index) => (
          <StageCard
            key={app.id}
            application={app}
            onCardClick={() => onCardClick(app)}
            onStageChange={(newStage) => onStageChange(app.id, newStage)}
            onRemove={onRemove ? () => onRemove(app.id) : undefined}
            onViewJob={onViewJob && app.job_id ? () => onViewJob(app.job_id!) : undefined}
            animationDelay={index * 50}
            isFading={fadingCardId === app.id}
          />
        ))}
      </div>

      {/* Empty state */}
      {applications.length === 0 && (
        <div className="text-center py-16 text-gray-400">
          <p className="text-sm">No applications in {STAGE_LABELS[stage]}</p>
        </div>
      )}
    </div>
  );
}
