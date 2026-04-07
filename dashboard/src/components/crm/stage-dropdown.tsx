'use client';

import { useRef, useEffect } from 'react';
import { Check } from 'lucide-react';
import type { ApplicationStage } from '@/lib/crm-types';
import { ACTIVE_STAGES, TERMINAL_STAGES } from '@/lib/crm-types';
import { STAGE_LABELS } from '@/lib/constants';
import { STAGE_DOT_COLORS } from '@/lib/constants';

interface StageDropdownProps {
  currentStage: ApplicationStage;
  isOpen: boolean;
  onSelect: (stage: ApplicationStage) => void;
  onClose: () => void;
}

export function StageDropdown({
  currentStage,
  isOpen,
  onSelect,
  onClose,
}: StageDropdownProps) {
  const dropdownRef = useRef<HTMLDivElement>(null);

  // Close on click outside
  useEffect(() => {
    if (!isOpen) return;

    function handleClickOutside(event: MouseEvent) {
      if (
        dropdownRef.current &&
        !dropdownRef.current.contains(event.target as Node)
      ) {
        onClose();
      }
    }

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isOpen, onClose]);

  // Only show rejected and withdrawn as terminal options in dropdown
  const terminalOptions: ApplicationStage[] = ['rejected_app', 'rejected_interview', 'withdrawn'];

  return (
    <div
      ref={dropdownRef}
      className={`stage-dropdown ${isOpen ? 'open' : ''}`}
    >
      {/* Active stages */}
      {ACTIVE_STAGES.map((stage) => {
        const isCurrent = stage === currentStage;
        return (
          <div
            key={stage}
            className={`stage-dropdown-item ${isCurrent ? 'current' : ''}`}
            onClick={(e) => {
              e.stopPropagation();
              onSelect(stage);
            }}
          >
            <span
              className="dot"
              style={{ backgroundColor: STAGE_DOT_COLORS[stage] }}
            />
            <span style={{ flex: 1 }}>{STAGE_LABELS[stage]}</span>
            <span className="check">
              {isCurrent && <Check size={12} strokeWidth={2.5} />}
            </span>
          </div>
        );
      })}

      {/* Separator */}
      <div className="stage-dropdown-separator" />

      {/* Terminal stages */}
      {terminalOptions.map((stage) => {
        const isCurrent = stage === currentStage;
        return (
          <div
            key={stage}
            className={`stage-dropdown-item ${isCurrent ? 'current' : ''}`}
            onClick={(e) => {
              e.stopPropagation();
              onSelect(stage);
            }}
          >
            <span
              className="dot"
              style={{ backgroundColor: STAGE_DOT_COLORS[stage] }}
            />
            <span style={{ flex: 1 }}>{STAGE_LABELS[stage]}</span>
            <span className="check">
              {isCurrent && <Check size={12} strokeWidth={2.5} />}
            </span>
          </div>
        );
      })}
    </div>
  );
}
