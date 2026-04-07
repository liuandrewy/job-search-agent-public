'use client'

import { useSyncExternalStore } from 'react'
import { CheckCircle, AlertCircle, Info } from 'lucide-react'

type ToastType = 'success' | 'error' | 'info'

interface Toast {
  id: number
  message: string
  type: ToastType
}

// Module-level store — no context provider needed
let toasts: Toast[] = []
let nextId = 0
const listeners = new Set<() => void>()

function emit() {
  listeners.forEach(fn => fn())
}

export function toast(message: string, opts?: { type?: ToastType }) {
  const id = nextId++
  const type = opts?.type ?? 'success'
  toasts = [...toasts, { id, message, type }]
  emit()

  setTimeout(() => {
    toasts = toasts.filter(t => t.id !== id)
    emit()
  }, 3000)
}

function subscribe(cb: () => void) {
  listeners.add(cb)
  return () => { listeners.delete(cb) }
}

function getSnapshot() {
  return toasts
}

const ICONS: Record<ToastType, typeof CheckCircle> = {
  success: CheckCircle,
  error: AlertCircle,
  info: Info,
}

export function ToastContainer() {
  const items = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)

  if (items.length === 0) return null

  return (
    <div className="fixed bottom-24 left-1/2 -translate-x-1/2 z-[60] flex flex-col-reverse gap-2 items-center pointer-events-none">
      {items.map(t => {
        const Icon = ICONS[t.type]
        return (
          <div
            key={t.id}
            className="pointer-events-auto bg-gray-900 text-white text-sm px-4 py-2.5 rounded-lg shadow-lg flex items-center gap-2 animate-in fade-in slide-in-from-bottom-2 duration-200 max-w-md"
          >
            <Icon className="w-4 h-4 flex-shrink-0" />
            <span>{t.message}</span>
          </div>
        )
      })}
    </div>
  )
}
