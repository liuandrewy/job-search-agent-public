'use client'

import { SkeletonTable } from '@/components/skeleton'

const HEADERS = ['Title', 'Company', 'Location', 'Triage', 'Coverage', 'Source', 'Posted', 'Added', 'Actions']

export function JobsTableSkeleton() {
  return (
    <div className="rounded-lg border bg-white overflow-hidden">
      <SkeletonTable columns={9} rows={10} headers={HEADERS} />
    </div>
  )
}
