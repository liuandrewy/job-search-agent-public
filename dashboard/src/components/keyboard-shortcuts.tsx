'use client'

import { useEffect, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'

const G_PREFIX_TIMEOUT_MS = 500

const NAV_SHORTCUTS: Record<string, string> = {
  j: '/',
  m: '/jd-match',
  p: '/pipeline',
}

const CHEAT_SHEET_ROWS = [
  { key: 'g j', action: 'Go to Jobs' },
  { key: 'g m', action: 'Go to Match' },
  { key: 'g p', action: 'Go to Pipeline' },
  { key: '/', action: 'Focus search input' },
  { key: 'Esc', action: 'Blur focused element or close modal' },
  { key: '?', action: 'Toggle this cheat sheet' },
]

function isTypingTarget(activeElement: Element | null) {
  if (!activeElement || !(activeElement instanceof HTMLElement)) return false

  const tag = activeElement.tagName.toLowerCase()
  if (tag === 'input' || tag === 'textarea') return true

  if (activeElement.isContentEditable) return true
  if (activeElement.closest('[contenteditable]')) return true

  return false
}

export function KeyboardShortcuts() {
  const router = useRouter()
  const [showCheatSheet, setShowCheatSheet] = useState(false)
  const gPrefixActive = useRef(false)
  const clearPrefixTimer = useRef<number | null>(null)

  useEffect(() => {
    const clearPrefix = () => {
      gPrefixActive.current = false
      if (clearPrefixTimer.current) {
        window.clearTimeout(clearPrefixTimer.current)
        clearPrefixTimer.current = null
      }
    }

    const startPrefixWindow = () => {
      gPrefixActive.current = true
      if (clearPrefixTimer.current) window.clearTimeout(clearPrefixTimer.current)
      clearPrefixTimer.current = window.setTimeout(() => {
        gPrefixActive.current = false
        clearPrefixTimer.current = null
      }, G_PREFIX_TIMEOUT_MS)
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return

      const activeElement = document.activeElement
      const key = event.key.toLowerCase()

      if (event.key === 'Escape') {
        if (showCheatSheet) {
          event.preventDefault()
          setShowCheatSheet(false)
          clearPrefix()
          return
        }

        if (activeElement instanceof HTMLElement && activeElement !== document.body) {
          activeElement.blur()
          clearPrefix()
          return
        }

        window.dispatchEvent(new CustomEvent('close-modal'))
        clearPrefix()
        return
      }

      if (isTypingTarget(activeElement)) return

      if (event.key === '?') {
        event.preventDefault()
        setShowCheatSheet(prev => !prev)
        clearPrefix()
        return
      }

      if (event.key === '/') {
        event.preventDefault()
        const searchInput = document.querySelector<HTMLInputElement>(
          'input[type="text"], input[type="search"]'
        )
        searchInput?.focus()
        clearPrefix()
        return
      }

      if (key === 'g') {
        startPrefixWindow()
        return
      }

      if (!gPrefixActive.current) return

      clearPrefix()
      const route = NAV_SHORTCUTS[key]
      if (!route) return

      event.preventDefault()
      router.push(route)
    }

    window.addEventListener('keydown', onKeyDown)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      if (clearPrefixTimer.current) {
        window.clearTimeout(clearPrefixTimer.current)
      }
    }
  }, [router, showCheatSheet])

  if (!showCheatSheet) return null

  return (
    <div
      className='fixed inset-0 z-[120] bg-black/50 flex items-center justify-center p-4'
      onClick={event => {
        if (event.target === event.currentTarget) setShowCheatSheet(false)
      }}
    >
      <div className='w-full max-w-lg rounded-xl bg-white p-6 shadow-2xl'>
        <h2 className='text-lg font-semibold text-gray-900'>Keyboard Shortcuts</h2>
        <div className='mt-4 grid grid-cols-[auto,1fr] gap-x-4 gap-y-2 text-sm text-gray-700'>
          <div className='font-semibold text-gray-900'>Key</div>
          <div className='font-semibold text-gray-900'>Action</div>
          {CHEAT_SHEET_ROWS.map(row => (
            <div key={row.key} className='contents'>
              <div>
                <kbd className='inline-flex min-w-16 justify-center rounded border border-gray-300 bg-gray-50 px-2 py-1 font-mono text-xs text-gray-800'>
                  {row.key}
                </kbd>
              </div>
              <div className='flex items-center'>{row.action}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
