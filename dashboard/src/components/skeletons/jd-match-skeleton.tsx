'use client'

import { Skeleton, SkeletonText, SkeletonBadge } from '@/components/skeleton'

function QueueRowSkeleton() {
  return (
    <div className="flex items-center gap-3 px-4 py-3 border-b">
      <div className="flex-1 space-y-1.5">
        <Skeleton className="h-4 w-3/4" />
        <Skeleton className="h-3 w-1/2" />
      </div>
      <SkeletonBadge />
    </div>
  )
}

export function JdMatchSkeleton() {
  return (
    <div className="flex gap-4 h-full">
      {/* Queue panel */}
      <div className="w-96 rounded-lg border bg-white overflow-hidden flex-shrink-0">
        <div className="px-4 py-3 border-b">
          <Skeleton className="h-5 w-48 mb-2" />
          <Skeleton className="h-3 w-32" />
        </div>
        {Array.from({ length: 8 }).map((_, i) => (
          <QueueRowSkeleton key={i} />
        ))}
      </div>
      {/* Detail panel */}
      <div className="flex-1 rounded-lg border bg-white p-6 space-y-4">
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="h-4 w-1/3" />
        <div className="pt-4 space-y-3">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-5/6" />
          <Skeleton className="h-4 w-4/5" />
        </div>
        <div className="pt-4 grid grid-cols-2 gap-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="rounded-lg border p-3 space-y-2">
              <Skeleton className="h-3 w-1/2" />
              <SkeletonBadge />
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
