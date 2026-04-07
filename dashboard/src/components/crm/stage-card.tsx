'use client';

import { useState, useRef, useEffect, useCallback } from 'react';
import type { ApplicationStage, ApplicationWithMeta } from '@/lib/crm-types';
import { STAGE_COLORS, STAGE_LABELS } from '@/lib/constants';
import { StageDropdown } from './stage-dropdown';

interface StageCardProps {
  application: ApplicationWithMeta;
  onCardClick: () => void;
  onStageChange: (newStage: ApplicationStage) => void;
  onRemove?: () => void;
  onViewJob?: () => void;
  animationDelay?: number;
  isFading?: boolean;
}

export function StageCard({
  application,
  onCardClick,
  onStageChange,
  onRemove,
  onViewJob,
  animationDelay = 0,
  isFading = false,
}: StageCardProps) {
  const [confirmingRemove, setConfirmingRemove] = useState(false);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const hasAnimated = useRef(false);

  useEffect(() => {
    // Only animate on first mount
    hasAnimated.current = true;
  }, []);

  const colors = STAGE_COLORS[application.stage];
  const initial = application.company_name.charAt(0);
  const sourceLabel = application.source === 'agent' ? 'Agent' : 'Manual';
  const sourceColor = application.source === 'agent'
    ? 'bg-indigo-50 text-indigo-500'
    : 'bg-gray-100 text-gray-500';

  // Day color: green <4d, amber 4-6d, red >=7d
  const days = application.days_in_stage;
  const dayColor =
    days >= 7
      ? 'bg-red-50 text-red-500'
      : days >= 4
        ? 'bg-amber-50 text-amber-600'
        : 'bg-green-50 text-green-600';

  const daysText = days < 1 ? '<1d' : `${days}d`;

  // Judge verdict badge colors
  const verdictColors: Record<string, string> = {
    strong_fit: 'bg-emerald-50 text-emerald-600',
    good_fit: 'bg-green-50 text-green-600',
    marginal: 'bg-amber-50 text-amber-600',
    poor_fit: 'bg-red-50 text-red-500',
  };
  const verdictLabels: Record<string, string> = {
    strong_fit: 'Strong',
    good_fit: 'Good',
    marginal: 'Marginal',
    poor_fit: 'Poor',
  };

  // Avatar background based on stage
  const avatarBg = colors.bg;
  const avatarText = colors.text;

  // Pill styling for stage button
  const pillColors: Record<string, string> = {
    saved: 'bg-gray-100 text-gray-500',
    applied: 'bg-blue-50 text-blue-600',
    screening: 'bg-amber-50 text-amber-600',
    interview: 'bg-purple-50 text-purple-600',
    offer: 'bg-green-50 text-green-600',
    rejected_app: 'bg-red-50 text-red-500',
    rejected_interview: 'bg-orange-50 text-orange-500',
    withdrawn: 'bg-gray-100 text-gray-400',
    accepted: 'bg-emerald-50 text-emerald-600',
    declined: 'bg-slate-100 text-slate-500',
  };
  const pillClass = pillColors[application.stage] || pillColors.saved;

  const handleCardBodyClick = () => {
    if (!dropdownOpen) {
      onCardClick();
    }
  };

  const handlePillClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    setDropdownOpen((prev) => !prev);
  };

  const handleStageSelect = useCallback((newStage: ApplicationStage) => {
    setDropdownOpen(false);
    if (newStage !== application.stage) {
      onStageChange(newStage);
    }
  }, [application.stage, onStageChange]);

  const handleDropdownClose = useCallback(() => {
    setDropdownOpen(false);
  }, []);

  return (
    <div
      className={`group job-card bg-white rounded-xl border border-gray-200 ${colors.border} border-l-[3px] ${
        !hasAnimated.current ? 'card-animate' : ''
      } ${isFading ? 'fading-out' : ''} ${dropdownOpen ? 'dropdown-open' : ''}`}
      style={{
        animationDelay: !hasAnimated.current ? `${animationDelay}ms` : undefined,
        overflow: 'visible',
      }}
      onClick={handleCardBodyClick}
    >
      {/* Confirm remove bar */}
      {confirmingRemove && (
        <div className="flex items-center justify-between bg-red-50 px-4 py-2 rounded-t-xl border-b border-red-100">
          <span className="text-xs font-medium text-red-600">Remove from CRM?</span>
          <div className="flex items-center gap-1.5">
            <button
              onClick={(e) => { e.stopPropagation(); setConfirmingRemove(false); }}
              className="text-[11px] font-medium text-gray-500 hover:text-gray-700 px-2 py-0.5 rounded"
            >
              Cancel
            </button>
            <button
              onClick={(e) => { e.stopPropagation(); setConfirmingRemove(false); onRemove?.(); }}
              className="text-[11px] font-semibold text-white bg-red-500 hover:bg-red-600 px-2.5 py-0.5 rounded transition-colors"
            >
              Remove
            </button>
          </div>
        </div>
      )}

      <div className="p-4">
        {/* Header: Avatar + Company/Role */}
        <div className="flex items-start justify-between mb-2.5">
          <div className="flex items-center gap-3">
            <div
              className={`w-9 h-9 rounded-lg ${avatarBg} ${avatarText} text-sm font-bold flex items-center justify-center flex-shrink-0`}
            >
              {initial}
            </div>
            <div>
              <h3 className="text-sm font-semibold text-gray-900">
                {application.company_name}
              </h3>
              <p className="text-xs text-gray-500 mt-0.5">
                {application.role_title}
              </p>
            </div>
          </div>
          {/* Remove button - visible on card hover */}
          {onRemove && !confirmingRemove && (
            <button
              onClick={(e) => { e.stopPropagation(); setConfirmingRemove(true); }}
              className="opacity-0 group-hover:opacity-100 p-1 rounded-md hover:bg-red-50 text-gray-300 hover:text-red-400 transition-all"
              title="Remove from CRM"
            >
              <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                <path d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          )}
        </div>

        {/* Badges: days + source + judge verdict + coverage */}
        <div className="flex items-center gap-1.5 mb-2 flex-wrap">
          <span
            className={`px-1.5 py-0.5 ${dayColor} text-[10px] font-semibold rounded`}
          >
            {daysText}
          </span>
          <span
            className={`px-1.5 py-0.5 ${sourceColor} text-[10px] font-semibold rounded`}
          >
            {sourceLabel}
          </span>
          {application.judge_verdict && (
            <span
              className={`px-1.5 py-0.5 ${verdictColors[application.judge_verdict] || 'bg-gray-100 text-gray-500'} text-[10px] font-semibold rounded`}
            >
              {verdictLabels[application.judge_verdict] || application.judge_verdict}
            </span>
          )}
          {application.judge_coverage != null && (
            <span
              className="px-1.5 py-0.5 bg-blue-50 text-blue-600 text-[10px] font-semibold rounded"
            >
              {application.judge_coverage}%
            </span>
          )}
        </div>

        {/* One-liner summary or activity snippet */}
        <p className="text-xs text-gray-400 mb-3 line-clamp-1">
          {application.judge_one_liner || application.latest_activity || 'No recent activity'}
        </p>

        {/* Stage dropdown pill + View Job */}
        <div className="flex items-center justify-between pt-2 border-t border-gray-100 relative">
          <div className="flex items-center relative">
            <button
              onClick={handlePillClick}
              className={`${pillClass} text-[11px] font-semibold px-2.5 py-1 rounded-full flex items-center gap-1 hover:brightness-95 transition-colors`}
            >
              {STAGE_LABELS[application.stage]}
              <svg
                className="w-3 h-3 opacity-60"
                fill="none"
                stroke="currentColor"
                strokeWidth={2.5}
                viewBox="0 0 24 24"
              >
                <path d="M6 9l6 6 6-6" />
              </svg>
            </button>

            <StageDropdown
              currentStage={application.stage}
              isOpen={dropdownOpen}
              onSelect={handleStageSelect}
              onClose={handleDropdownClose}
            />
          </div>

          {onViewJob && application.job_id && (
            <button
              onClick={(e) => { e.stopPropagation(); onViewJob(); }}
              className="text-[11px] font-medium text-gray-400 hover:text-indigo-500 flex items-center gap-1 transition-colors"
              title="View job details"
            >
              <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                <path d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              Job
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
