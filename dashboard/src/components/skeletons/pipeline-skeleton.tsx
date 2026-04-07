'use client'

import { SkeletonCard } from '@/components/skeleton'

// Only the card grid — SummaryStrip and MiniKanbanStrip render above
// the loading gate unconditionally (with zero-state data)
export function PipelineSkeleton() {
  return (
    <div className="grid grid-cols-3 gap-4">
      {Array.from({ length: 6 }).map((_, i) => (
        <SkeletonCard key={i} hasAvatar lines={2} />
      ))}
    </div>
  )
}
