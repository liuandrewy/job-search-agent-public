'use client';

import { memo } from 'react';
import type { ApplicationStage, ApplicationWithMeta } from '@/lib/crm-types';
import { STAGE_LABELS } from '@/lib/constants';
import { MINI_KANBAN_COLORS } from '@/lib/constants';

interface MiniKanbanColumnProps {
  stage: ApplicationStage;
  count: number;
  applications: ApplicationWithMeta[];
  isSelected: boolean;
  onClick: () => void;
  maxInitials?: number;
}

const DEFAULT_MAX_INITIALS = 6;

export const MiniKanbanColumn = memo(function MiniKanbanColumn({
  stage,
  count,
  applications,
  isSelected,
  onClick,
  maxInitials = DEFAULT_MAX_INITIALS,
}: MiniKanbanColumnProps) {
  const colors = MINI_KANBAN_COLORS[stage];
  const label = STAGE_LABELS[stage];
  const visibleApps = applications.slice(0, maxInitials);
  const overflow = applications.length - maxInitials;

  return (
    <div
      className={`kanban-col flex-1 bg-white rounded-xl border-2 relative cursor-pointer ${
        isSelected
          ? `shadow-sm active ${colors.activeBorder}`
          : 'border-transparent'
      }`}
      onClick={onClick}
    >
      {/* Colored header bar */}
      <div
        className={`h-1 rounded-t-xl ${colors.headerBg}`}
      />

      <div className="px-3 py-2.5">
        {/* Stage label + count */}
        <div className="flex items-center justify-between mb-2">
          <span
            className={`text-xs font-semibold uppercase tracking-wider ${colors.label}`}
          >
            {label}
          </span>
          <span
            className={`text-xs font-bold rounded-full w-5 h-5 flex items-center justify-center ${colors.countBg} ${colors.countText}`}
          >
            {count}
          </span>
        </div>

        {/* Company initial circles */}
        <div className="flex items-center gap-1.5 min-h-[28px]">
          {visibleApps.map((app) => {
            const initial =
              app.company_name.length <= 2
                ? app.company_name
                : app.company_name.charAt(0);
            return (
              <div
                key={app.id}
                className={`mini-initial w-7 h-7 rounded-lg text-[10px] font-bold flex items-center justify-center ${colors.initialBg} ${colors.initialText}`}
                title={app.company_name}
              >
                {initial}
              </div>
            );
          })}
          {overflow > 0 && (
            <div
              className="w-7 h-7 rounded-lg text-[10px] font-bold flex items-center justify-center bg-gray-100 text-gray-400"
              title={`${overflow} more`}
            >
              +{overflow}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}, (prev, next) =>
  prev.stage === next.stage &&
  prev.count === next.count &&
  prev.isSelected === next.isSelected &&
  prev.applications.length === next.applications.length
);
