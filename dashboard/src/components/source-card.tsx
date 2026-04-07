'use client'

import { useState } from 'react'
import { Pencil, Check, X, Loader2 } from 'lucide-react'
import { ArrayEditorModal } from '@/components/array-editor-modal'

interface SourceParameter {
  id: string
  source: string
  parameter_key: string
  parameter_value: unknown
  description: string | null
  updated_at: string
  updated_by: string
}

interface SourceCardProps {
  source: string
  displayName: string
  parameters: SourceParameter[]
  stats?: Record<string, unknown> | null
  errors?: Array<{ message: string; error_type: string; created_at: string }>
  onSave: (id: string, value: unknown) => Promise<void>
}

function formatKey(key: string): string {
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase())
}

function formatValue(value: unknown): string {
  if (Array.isArray(value)) {
    const items = value as string[]
    if (items.length === 0) return '(empty)'
    const preview = items.slice(0, 3).join(', ')
    return items.length > 3 ? `${preview}, ... (${items.length} total)` : preview
  }
  if (typeof value === 'boolean') return value ? 'Enabled' : 'Disabled'
  if (value === null || value === undefined) return '(not set)'
  return String(value)
}

export function SourceCard({ source, displayName, parameters, stats, errors, onSave }: SourceCardProps) {
  const [editingKey, setEditingKey] = useState<string | null>(null)
  const [editValue, setEditValue] = useState<string>('')
  const [savingId, setSavingId] = useState<string | null>(null)
  const [arrayModal, setArrayModal] = useState<{ param: SourceParameter } | null>(null)

  const enabledParam = parameters.find((p) => p.parameter_key === 'enabled')

  async function handleToggle(param: SourceParameter) {
    setSavingId(param.id)
    await onSave(param.id, !param.parameter_value)
    setSavingId(null)
  }

  async function handleInlineSave(param: SourceParameter) {
    setSavingId(param.id)
    let parsed: unknown = editValue
    if (typeof param.parameter_value === 'number') {
      parsed = Number(editValue)
    }
    await onSave(param.id, parsed)
    setSavingId(null)
    setEditingKey(null)
  }

  async function handleArraySave(param: SourceParameter, items: string[]) {
    setSavingId(param.id)
    await onSave(param.id, items)
    setSavingId(null)
    setArrayModal(null)
  }

  function startEdit(param: SourceParameter) {
    if (Array.isArray(param.parameter_value)) {
      setArrayModal({ param })
    } else {
      setEditingKey(param.parameter_key)
      setEditValue(String(param.parameter_value ?? ''))
    }
  }

  const statsJobsFound = stats && typeof stats === 'object' && 'jobs_found' in stats
    ? (stats as Record<string, number>).jobs_found
    : null
  const errorCount = errors?.length ?? 0

  return (
    <>
      <div className="bg-white rounded-lg border p-6 space-y-4">
        {/* Header */}
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-bold">{displayName}</h3>
          {enabledParam && (
            <button
              onClick={() => handleToggle(enabledParam)}
              disabled={savingId === enabledParam.id}
              className={`relative inline-flex h-7 w-12 items-center rounded-full transition-colors ${
                enabledParam.parameter_value ? 'bg-green-500' : 'bg-gray-300'
              }`}
            >
              {savingId === enabledParam.id ? (
                <Loader2 size={14} className="animate-spin absolute left-1/2 -translate-x-1/2 text-white" />
              ) : (
                <span
                  className={`inline-block h-5 w-5 transform rounded-full bg-white transition-transform ${
                    enabledParam.parameter_value ? 'translate-x-6' : 'translate-x-1'
                  }`}
                />
              )}
            </button>
          )}
        </div>

        {/* Error banner */}
        {errors && errors.length > 0 && (
          <div className="bg-red-50 border-l-4 border-red-400 p-3 text-sm text-red-700">
            {errors[0].message}
            {errors.length > 1 && (
              <span className="text-red-500 ml-1">(+{errors.length - 1} more)</span>
            )}
          </div>
        )}

        {/* Parameters */}
        <div className="space-y-3">
          {parameters
            .filter((p) => p.parameter_key !== 'enabled')
            .map((param) => (
              <div key={param.id} className="flex items-start justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium text-gray-700">
                    {formatKey(param.parameter_key)}
                  </div>
                  {param.description && (
                    <div className="text-xs text-gray-400">{param.description}</div>
                  )}

                  {editingKey === param.parameter_key ? (
                    <div className="flex items-center gap-2 mt-1">
                      {typeof param.parameter_value === 'number' ? (
                        <input
                          type="number"
                          value={editValue}
                          onChange={(e) => setEditValue(e.target.value)}
                          className="border rounded px-2 py-1 text-sm w-32 focus:outline-none focus:ring-2 focus:ring-blue-500"
                          autoFocus
                        />
                      ) : (
                        <input
                          type="text"
                          value={editValue}
                          onChange={(e) => setEditValue(e.target.value)}
                          className="border rounded px-2 py-1 text-sm flex-1 focus:outline-none focus:ring-2 focus:ring-blue-500"
                          autoFocus
                        />
                      )}
                      <button
                        onClick={() => handleInlineSave(param)}
                        disabled={savingId === param.id}
                        className="text-green-600 hover:text-green-700"
                      >
                        {savingId === param.id ? (
                          <Loader2 size={16} className="animate-spin" />
                        ) : (
                          <Check size={16} />
                        )}
                      </button>
                      <button
                        onClick={() => setEditingKey(null)}
                        className="text-gray-400 hover:text-gray-600"
                      >
                        <X size={16} />
                      </button>
                    </div>
                  ) : typeof param.parameter_value === 'boolean' ? (
                    <button
                      onClick={() => handleToggle(param)}
                      disabled={savingId === param.id}
                      className={`mt-1 relative inline-flex h-6 w-10 items-center rounded-full transition-colors ${
                        param.parameter_value ? 'bg-green-500' : 'bg-gray-300'
                      }`}
                    >
                      {savingId === param.id ? (
                        <Loader2 size={12} className="animate-spin absolute left-1/2 -translate-x-1/2 text-white" />
                      ) : (
                        <span
                          className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                            param.parameter_value ? 'translate-x-5' : 'translate-x-1'
                          }`}
                        />
                      )}
                    </button>
                  ) : (
                    <div className="text-sm text-gray-600 mt-1">{formatValue(param.parameter_value)}</div>
                  )}
                </div>

                {/* Edit button (not for booleans or currently editing) */}
                {typeof param.parameter_value !== 'boolean' && editingKey !== param.parameter_key && (
                  <button
                    onClick={() => startEdit(param)}
                    className="text-gray-400 hover:text-gray-600 mt-1 flex-shrink-0"
                  >
                    <Pencil size={16} />
                  </button>
                )}
              </div>
            ))}
        </div>

        {/* Footer stats */}
        <div className="text-xs text-gray-500 pt-2 border-t">
          {statsJobsFound !== null && <span>Last run: {statsJobsFound.toLocaleString()} jobs found</span>}
          {statsJobsFound !== null && errorCount > 0 && <span>, </span>}
          {errorCount > 0 && (
            <span className="text-red-500">{errorCount} error{errorCount !== 1 ? 's' : ''}</span>
          )}
          {statsJobsFound === null && errorCount === 0 && <span>No recent run data</span>}
        </div>
      </div>

      {/* Array editor modal */}
      {arrayModal && (
        <ArrayEditorModal
          isOpen={true}
          title={formatKey(arrayModal.param.parameter_key)}
          items={(arrayModal.param.parameter_value as string[]) || []}
          onSave={(items) => handleArraySave(arrayModal.param, items)}
          onClose={() => setArrayModal(null)}
        />
      )}
    </>
  )
}
