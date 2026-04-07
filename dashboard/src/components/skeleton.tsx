'use client'

interface SkeletonProps {
  className?: string
}

export function Skeleton({ className = '' }: SkeletonProps) {
  return <div className={`bg-gray-200 rounded animate-pulse ${className}`} />
}

interface SkeletonTextProps {
  lines?: number
  widths?: string[]
}

export function SkeletonText({ lines = 3, widths }: SkeletonTextProps) {
  const defaultWidths = ['w-full', 'w-3/4', 'w-1/2']
  return (
    <div className="space-y-2">
      {Array.from({ length: lines }).map((_, i) => (
        <Skeleton
          key={i}
          className={`h-4 ${(widths ?? defaultWidths)[i % (widths ?? defaultWidths).length]}`}
        />
      ))}
    </div>
  )
}

interface SkeletonTableRowProps {
  columns: number
  widths?: string[]
}

export function SkeletonTableRow({ columns, widths }: SkeletonTableRowProps) {
  const defaultWidths = ['w-32', 'w-24', 'w-20', 'w-16', 'w-16', 'w-20', 'w-20', 'w-20', 'w-16']
  return (
    <tr>
      {Array.from({ length: columns }).map((_, i) => (
        <td key={i} className="px-4 py-4">
          <Skeleton className={`h-4 ${(widths ?? defaultWidths)[i % (widths ?? defaultWidths).length]}`} />
        </td>
      ))}
    </tr>
  )
}

interface SkeletonTableProps {
  columns: number
  rows?: number
  headers?: string[]
}

export function SkeletonTable({ columns, rows = 10, headers }: SkeletonTableProps) {
  return (
    <table className="w-full">
      {headers && (
        <thead>
          <tr className="border-b text-left text-sm text-gray-500">
            {headers.map((h, i) => (
              <th key={i} className="px-4 py-3 font-medium">{h}</th>
            ))}
          </tr>
        </thead>
      )}
      <tbody>
        {Array.from({ length: rows }).map((_, i) => (
          <SkeletonTableRow key={i} columns={columns} />
        ))}
      </tbody>
    </table>
  )
}

interface SkeletonCardProps {
  lines?: number
  hasAvatar?: boolean
}

export function SkeletonCard({ lines = 3, hasAvatar = false }: SkeletonCardProps) {
  return (
    <div className="rounded-lg border p-4 space-y-3">
      {hasAvatar && (
        <div className="flex items-center gap-3">
          <Skeleton className="h-10 w-10 rounded-full" />
          <div className="space-y-2 flex-1">
            <Skeleton className="h-4 w-3/4" />
            <Skeleton className="h-3 w-1/2" />
          </div>
        </div>
      )}
      {!hasAvatar && <SkeletonText lines={lines} />}
    </div>
  )
}

export function SkeletonBadge() {
  return <Skeleton className="h-5 w-16 rounded-full" />
}
