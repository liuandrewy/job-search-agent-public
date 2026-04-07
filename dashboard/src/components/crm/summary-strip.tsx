'use client';

import { useMemo } from 'react';
import { Clock } from 'lucide-react';
import type { ApplicationWithMeta } from '@/lib/crm-types';
import { ACTIVE_STAGES } from '@/lib/crm-types';
import { ProgressRing } from './progress-ring';

interface SummaryStripProps {
  applications: ApplicationWithMeta[];
}

export function SummaryStrip({ applications }: SummaryStripProps) {
  const stats = useMemo(() => {
    const activeApps = applications.filter((a) =>
      (ACTIVE_STAGES as readonly string[]).includes(a.stage)
    );

    const activeCount = activeApps.length;

    const avgDays =
      activeApps.length > 0
        ? Math.round(
            activeApps.reduce((sum, a) => sum + a.days_in_stage, 0) /
              activeApps.length
          )
        : 0;

    const offerCount = applications.filter((a) => a.stage === 'offer').length;

    // Total-ever-applied: everything except 'saved'
    const totalApplied = applications.filter((a) => a.stage !== 'saved').length;

    // Screen rate: progressed past applied
    const progressedCount = applications.filter((a) =>
      ['screening', 'interview', 'offer', 'accepted'].includes(a.stage)
    ).length;
    const screenRate =
      totalApplied > 0 ? Math.round((progressedCount / totalApplied) * 100) : 0;

    // Split rejections: post-application vs post-interview
    const postAppRejects = applications.filter((a) => a.stage === 'rejected_app');
    const postInterviewRejects = applications.filter((a) => a.stage === 'rejected_interview');

    const postAppRejectRate =
      totalApplied > 0 ? Math.round((postAppRejects.length / totalApplied) * 100) : 0;
    const postInterviewRejectRate =
      totalApplied > 0 ? Math.round((postInterviewRejects.length / totalApplied) * 100) : 0;

    // In progress
    const inProgress = applications.filter((a) =>
      ['applied', 'screening', 'interview', 'offer'].includes(a.stage)
    ).length;

    // Colors
    let screenColor: string;
    if (screenRate > 25) screenColor = '#16a34a';
    else if (screenRate >= 15) screenColor = '#d97706';
    else screenColor = '#dc2626';

    // Post-app reject: lower is better
    let postAppRejectColor: string;
    if (postAppRejectRate < 30) postAppRejectColor = '#16a34a';
    else if (postAppRejectRate <= 50) postAppRejectColor = '#d97706';
    else postAppRejectColor = '#dc2626';

    // Post-interview reject: lower is better, tighter thresholds
    let postInterviewRejectColor: string;
    if (postInterviewRejectRate < 15) postInterviewRejectColor = '#16a34a';
    else if (postInterviewRejectRate <= 30) postInterviewRejectColor = '#d97706';
    else postInterviewRejectColor = '#dc2626';

    return {
      activeCount,
      avgDays,
      offerCount,
      screenRate,
      screenColor,
      postAppRejects: postAppRejects.length,
      postAppRejectRate,
      postAppRejectColor,
      postInterviewRejects: postInterviewRejects.length,
      postInterviewRejectRate,
      postInterviewRejectColor,
      inProgress,
    };
  }, [applications]);

  return (
    <header className="border-b border-gray-100 bg-white z-30">
      <div className="max-w-[1440px] mx-auto px-6 py-3 flex items-center justify-between">
        {/* Left: title + CRM badge */}
        <div className="flex items-center gap-3">
          <h1 className="text-lg font-semibold tracking-tight text-gray-900">
            Pipeline
          </h1>
          <span className="text-xs bg-gray-100 text-gray-500 rounded-full px-2.5 py-0.5 font-medium">
            CRM
          </span>
        </div>

        {/* Right: stats + analytics pills */}
        <div className="flex items-center gap-4 text-sm">
          {/* Active count */}
          <div className="flex items-center gap-1.5">
            <span className="inline-block w-2 h-2 rounded-full bg-blue-500" />
            <span className="text-gray-600">
              <span className="font-semibold text-gray-900">
                {stats.activeCount}
              </span>{' '}
              Active
            </span>
          </div>

          <div className="text-gray-300">|</div>

          {/* Avg days */}
          <div className="flex items-center gap-1.5">
            <Clock className="w-3.5 h-3.5 text-gray-400" />
            <span className="text-gray-600">
              Avg{' '}
              <span className="font-semibold text-gray-900">
                {stats.avgDays}d
              </span>
            </span>
          </div>

          <div className="text-gray-300">|</div>

          {/* Offer */}
          <div className="flex items-center gap-1.5">
            <span className="inline-block w-2 h-2 rounded-full bg-green-500 pulse-gentle" />
            <span className="font-semibold text-green-700">
              {stats.offerCount}
            </span>
            <span className="text-gray-500 text-xs">Offer</span>
          </div>

          <div className="text-gray-200 text-xs">|</div>

          {/* Screen Rate */}
          <div className="flex items-center gap-1.5 bg-gray-50 rounded-full px-2.5 py-1 border border-gray-100">
            <ProgressRing
              percentage={stats.screenRate}
              color={stats.screenColor}
              size={16}
            />
            <span className="text-[10px] text-gray-500">Screen</span>
            <span
              className="text-[10px] font-semibold"
              style={{ color: stats.screenColor }}
            >
              {stats.screenRate}%
            </span>
          </div>

          {/* Rejected post-application */}
          <div className="flex items-center gap-1.5 bg-gray-50 rounded-full px-2.5 py-1 border border-gray-100">
            <ProgressRing
              percentage={stats.postAppRejectRate}
              color={stats.postAppRejectColor}
              size={16}
            />
            <span className="text-[10px] text-gray-500">Rej@App</span>
            <span
              className="text-[10px] font-semibold"
              style={{ color: stats.postAppRejectColor }}
            >
              {stats.postAppRejectRate}%
            </span>
            <span className="text-[9px] text-gray-400">({stats.postAppRejects})</span>
          </div>

          {/* Rejected post-interview */}
          <div className="flex items-center gap-1.5 bg-gray-50 rounded-full px-2.5 py-1 border border-gray-100">
            <ProgressRing
              percentage={stats.postInterviewRejectRate}
              color={stats.postInterviewRejectColor}
              size={16}
            />
            <span className="text-[10px] text-gray-500">Rej@Int</span>
            <span
              className="text-[10px] font-semibold"
              style={{ color: stats.postInterviewRejectColor }}
            >
              {stats.postInterviewRejectRate}%
            </span>
            <span className="text-[9px] text-gray-400">({stats.postInterviewRejects})</span>
          </div>

          {/* In Progress */}
          <div className="flex items-center gap-1.5 bg-gray-50 rounded-full px-2.5 py-1 border border-gray-100">
            <span className="inline-block w-1.5 h-1.5 rounded-full bg-blue-400" />
            <span className="text-[10px] text-gray-500">Active</span>
            <span className="text-[10px] font-semibold text-gray-700">
              {stats.inProgress}
            </span>
          </div>
        </div>
      </div>
    </header>
  );
}
