'use client';

import { useRef, useLayoutEffect, useMemo, useCallback } from 'react';
import { ChevronRight } from 'lucide-react';
import type { ApplicationStage, ApplicationWithMeta } from '@/lib/crm-types';
import { ACTIVE_STAGES, TERMINAL_STAGES } from '@/lib/crm-types';
import { MINI_KANBAN_COLORS } from '@/lib/constants';
import { MiniKanbanColumn } from './mini-kanban-column';

interface MiniKanbanStripProps {
  applications: ApplicationWithMeta[];
  selectedStage: ApplicationStage;
  onStageSelect: (stage: ApplicationStage) => void;
  closedOpen: boolean;
  onClosedToggle: () => void;
}

export function MiniKanbanStrip({
  applications,
  selectedStage,
  onStageSelect,
  closedOpen,
  onClosedToggle,
}: MiniKanbanStripProps) {
  const stripRef = useRef<HTMLDivElement>(null);
  const connectorRef = useRef<HTMLDivElement>(null);
  const columnRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  // Group apps by stage
  const grouped = useMemo(() => {
    const map: Record<string, ApplicationWithMeta[]> = {};
    for (const stage of [...ACTIVE_STAGES, ...TERMINAL_STAGES]) {
      map[stage] = [];
    }
    for (const app of applications) {
      if (map[app.stage]) {
        map[app.stage].push(app);
      }
    }
    return map;
  }, [applications]);

  // Terminal / closed stage count
  const closedCount = useMemo(
    () =>
      TERMINAL_STAGES.reduce(
        (sum, stage) => sum + (grouped[stage]?.length ?? 0),
        0
      ),
    [grouped]
  );

  // Position the connector arrow under the selected column using transform (GPU-composited)
  const positionConnector = useCallback(() => {
    const colEl = columnRefs.current.get(selectedStage);
    const strip = stripRef.current;
    const connector = connectorRef.current;
    if (colEl && strip && connector) {
      const colRect = colEl.getBoundingClientRect();
      const stripRect = strip.getBoundingClientRect();
      const centerX = colRect.left + colRect.width / 2 - stripRect.left;
      connector.style.transform = `translateX(${centerX}px)`;
      connector.style.opacity = '1';
    }
  }, [selectedStage]);

  useLayoutEffect(() => {
    positionConnector();
    const onResize = () => positionConnector();
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [positionConnector, applications, closedOpen]);

  const setColumnRef = useCallback(
    (stage: string) => (el: HTMLDivElement | null) => {
      if (el) {
        columnRefs.current.set(stage, el);
      } else {
        columnRefs.current.delete(stage);
      }
    },
    []
  );

  // Terminal stages to show: rejected, withdrawn, accepted (match mockup order)
  const terminalStageOrder: ApplicationStage[] = [
    'rejected_interview',
    'rejected_app',
    'withdrawn',
    'accepted',
    'declined',
  ];

  return (
    <div
      className="bg-gray-50 border-b border-gray-200 relative"
      ref={stripRef}
    >
      <div className="max-w-[1440px] mx-auto px-6 py-4">
        <div className="flex items-stretch gap-3">
          {/* Active stage columns */}
          {ACTIVE_STAGES.map((stage) => (
            <div
              key={stage}
              ref={setColumnRef(stage)}
              className="flex-1"
            >
              <MiniKanbanColumn
                stage={stage}
                count={grouped[stage]?.length ?? 0}
                applications={grouped[stage] ?? []}
                isSelected={selectedStage === stage}
                onClick={() => onStageSelect(stage)}
              />
            </div>
          ))}

          {/* Divider */}
          <div className="w-px bg-gray-200 mx-1 self-stretch" />

          {/* Closed stages toggle + expanded terminal columns */}
          <div className="flex items-stretch gap-2">
            <button
              onClick={onClosedToggle}
              className="kanban-col flex-none bg-white rounded-xl border-2 border-transparent px-3 py-2.5 min-w-[80px] flex flex-col"
            >
              <div className="h-1 rounded-t-xl bg-gray-300 -mx-3 -mt-2.5 mb-2" />
              <div className="flex items-center gap-1.5 flex-1">
                <span className="text-xs font-semibold text-gray-400 uppercase tracking-wider">
                  Closed
                </span>
                <span className="text-xs font-bold text-gray-400 bg-gray-100 rounded-full w-5 h-5 flex items-center justify-center">
                  {closedCount}
                </span>
                <ChevronRight
                  className={`w-3.5 h-3.5 text-gray-400 transition-transform ${
                    closedOpen ? 'rotate-180' : ''
                  }`}
                />
              </div>
            </button>

            {/* Terminal stage columns (slide open) */}
            <div
              className="closed-stages flex items-stretch gap-2"
              style={{
                maxWidth: closedOpen ? '500px' : '0',
                opacity: closedOpen ? 1 : 0,
                overflow: 'hidden',
                transition:
                  'max-width 0.3s ease, opacity 0.25s ease',
              }}
            >
              {terminalStageOrder.map((stage) => {
                const apps = grouped[stage] ?? [];
                if (apps.length === 0 && !closedOpen) return null;
                const isRejected = stage === 'rejected_app' || stage === 'rejected_interview';
                return (
                  <div key={stage} ref={setColumnRef(stage)} className={isRejected ? 'w-[140px]' : undefined}>
                    <MiniKanbanColumn
                      stage={stage}
                      count={apps.length}
                      applications={apps}
                      isSelected={selectedStage === stage}
                      onClick={() => onStageSelect(stage)}
                      maxInitials={3}
                    />
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Connector arrow */}
      <div
        ref={connectorRef}
        className="connector-arrow absolute -bottom-[8px] left-0 z-10"
        style={{ opacity: 0 }}
      >
        <div className="w-4 h-4 bg-white border-b-2 border-r-2 border-gray-200 transform rotate-45 -translate-x-1/2" />
      </div>
    </div>
  );
}
