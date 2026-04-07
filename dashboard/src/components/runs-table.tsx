'use client'

import { PipelineRun } from '@/lib/types'
import { formatDistanceToNow, format, differenceInMinutes } from 'date-fns'
import { CheckCircle, XCircle, Loader } from 'lucide-react'

interface RunsTableProps {
  runs: PipelineRun[]
}

export function RunsTable({ runs }: RunsTableProps) {
  if (runs.length === 0) {
    return (
      <div className="bg-white rounded-lg p-8 text-center text-gray-500">
        No pipeline runs found.
      </div>
    )
  }

  function getStatusIcon(status: string) {
    switch (status) {
      case 'completed':
        return <CheckCircle size={18} className="text-green-600" />
      case 'failed':
        return <XCircle size={18} className="text-red-600" />
      case 'running':
        return <Loader size={18} className="text-yellow-600 animate-spin" />
      default:
        return null
    }
  }

  function getDuration(run: PipelineRun) {
    if (!run.completed_at) {
      return 'In progress...'
    }
    const minutes = differenceInMinutes(new Date(run.completed_at), new Date(run.started_at))
    if (minutes < 1) {
      return '< 1 min'
    }
    return `${minutes} min`
  }

  return (
    <div className="bg-white rounded-lg shadow overflow-hidden">
      <table className="min-w-full divide-y divide-gray-200">
        <thead className="bg-gray-50">
          <tr>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Status
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Started
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Duration
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Discovered
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              New
            </th>
            <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
              Scored
            </th>
          </tr>
        </thead>
        <tbody className="bg-white divide-y divide-gray-200">
          {runs.map((run) => (
            <tr key={run.id} className="hover:bg-gray-50">
              <td className="px-4 py-4">
                <div className="flex items-center gap-2">
                  {getStatusIcon(run.status)}
                  <span className={`text-sm capitalize ${
                    run.status === 'completed' ? 'text-green-600' :
                    run.status === 'failed' ? 'text-red-600' :
                    'text-yellow-600'
                  }`}>
                    {run.status}
                  </span>
                </div>
              </td>
              <td className="px-4 py-4">
                <div className="text-sm text-gray-700">
                  {format(new Date(run.started_at), 'MMM d, h:mm a')}
                </div>
                <div className="text-xs text-gray-500">
                  {formatDistanceToNow(new Date(run.started_at), { addSuffix: true })}
                </div>
              </td>
              <td className="px-4 py-4">
                <div className="text-sm text-gray-700">{getDuration(run)}</div>
              </td>
              <td className="px-4 py-4">
                <div className="text-sm text-gray-700">{run.jobs_discovered}</div>
              </td>
              <td className="px-4 py-4">
                <div className="text-sm text-gray-700">{run.jobs_new}</div>
              </td>
              <td className="px-4 py-4">
                <div className="text-sm text-gray-700">{run.jobs_scored}</div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
