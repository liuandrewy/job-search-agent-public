'use client';

import { useMemo } from 'react';
import type { ApplicationStage } from '@/lib/crm-types';
import { ACTIVE_STAGES } from '@/lib/crm-types';
import { CHEVRON_COLORS } from '@/lib/constants';

interface ChevronStepperProps {
  currentStage: ApplicationStage;
  onStageChange: (newStage: ApplicationStage) => void;
}

const STEP_LABELS: Record<string, string> = {
  saved: 'Saved',
  applied: 'Applied',
  screening: 'Screen',
  interview: 'Interview',
  offer: 'Offer',
};

export function ChevronStepper({
  currentStage,
  onStageChange,
}: ChevronStepperProps) {
  const currentIdx = ACTIVE_STAGES.indexOf(
    currentStage as (typeof ACTIVE_STAGES)[number]
  );

  const steps = useMemo(() => {
    return ACTIVE_STAGES.map((stage, i) => {
      const isCurrent = i === currentIdx;
      const isPast = currentIdx >= 0 && i < currentIdx;

      const colors = CHEVRON_COLORS[stage];
      let bgColor: string;
      let textColor: string;

      if (isCurrent) {
        bgColor = colors.current;
        textColor = colors.currentText;
      } else if (isPast) {
        bgColor = colors.past;
        textColor = colors.pastText;
      } else {
        bgColor = colors.future;
        textColor = colors.futureText;
      }

      // Clip-path for arrow shape
      let clipPath: string;
      if (i === 0) {
        // First: flat left, arrow right
        clipPath =
          'polygon(0 0, calc(100% - 6px) 0, 100% 50%, calc(100% - 6px) 100%, 0 100%)';
      } else if (i === ACTIVE_STAGES.length - 1) {
        // Last: notch left, flat right
        clipPath = 'polygon(6px 0, 100% 0, 100% 100%, 0 100%, 6px 50%)';
      } else {
        // Middle: notch left, arrow right
        clipPath =
          'polygon(6px 0, calc(100% - 6px) 0, 100% 50%, calc(100% - 6px) 100%, 0 100%, 6px 50%)';
      }

      return {
        stage,
        label: STEP_LABELS[stage] || stage,
        bgColor,
        textColor,
        hoverBg: isPast ? colors.hover : isCurrent ? colors.current : colors.hover,
        clipPath,
      };
    });
  }, [currentIdx]);

  return (
    <div className="chevron-stepper" style={{ display: 'flex', alignItems: 'center', gap: 0, height: '22px' }}>
      {steps.map((step, i) => (
        <button
          key={step.stage}
          className="chevron-step"
          onClick={(e) => {
            e.stopPropagation();
            onStageChange(step.stage);
          }}
          title={`Move to ${step.label}`}
          style={{
            position: 'relative',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            flex: 1,
            height: '22px',
            padding: i === 0 ? '0 8px 0 8px' : '0 8px 0 10px',
            fontSize: '9px',
            fontWeight: 600,
            letterSpacing: '0.02em',
            cursor: 'pointer',
            border: 'none',
            outline: 'none',
            background: 'none',
            whiteSpace: 'nowrap',
            lineHeight: '22px',
            WebkitUserSelect: 'none',
            userSelect: 'none',
          }}
          onMouseEnter={(e) => {
            const bg = e.currentTarget.querySelector(
              '.chevron-bg'
            ) as HTMLElement;
            if (bg) bg.style.background = step.hoverBg;
          }}
          onMouseLeave={(e) => {
            const bg = e.currentTarget.querySelector(
              '.chevron-bg'
            ) as HTMLElement;
            if (bg) bg.style.background = step.bgColor;
          }}
        >
          <div
            className="chevron-bg"
            style={{
              position: 'absolute',
              inset: 0,
              zIndex: 0,
              clipPath: step.clipPath,
              background: step.bgColor,
              transition: 'background 0.18s ease, opacity 0.18s ease',
            }}
          />
          <span
            style={{
              position: 'relative',
              zIndex: 1,
              color: step.textColor,
            }}
          >
            {step.label}
          </span>
        </button>
      ))}
    </div>
  );
}
