'use client'

import { useEffect, useRef, useState } from 'react'
import { usePathname } from 'next/navigation'

export function NavigationProgress() {
  const pathname = usePathname()
  const [progress, setProgress] = useState(0)
  const [visible, setVisible] = useState(false)
  const prevPath = useRef(pathname)
  const timerRef = useRef<ReturnType<typeof setTimeout>>(undefined)

  useEffect(() => {
    if (pathname === prevPath.current) return
    prevPath.current = pathname

    // Navigation completed — finish the bar
    setProgress(100)
    clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => {
      setVisible(false)
      setProgress(0)
    }, 300)
  }, [pathname])

  useEffect(() => {
    // Intercept link clicks to start the bar before pathname changes
    const handleClick = (e: MouseEvent) => {
      const anchor = (e.target as HTMLElement).closest('a')
      if (!anchor) return
      const href = anchor.getAttribute('href')
      if (!href || href.startsWith('http') || href.startsWith('#')) return
      if (href === prevPath.current) return

      // Start progress bar
      setVisible(true)
      setProgress(15)
      clearTimeout(timerRef.current)

      // Ramp to ~80% over 500ms
      timerRef.current = setTimeout(() => setProgress(80), 100)
    }

    document.addEventListener('click', handleClick, true)
    return () => document.removeEventListener('click', handleClick, true)
  }, [])

  if (!visible && progress === 0) return null

  return (
    <div
      className="fixed top-0 left-0 z-[9999] h-0.5 bg-blue-500 transition-all duration-300 ease-out"
      style={{
        width: `${progress}%`,
        opacity: progress >= 100 ? 0 : 1,
        transition: progress === 0
          ? 'none'
          : progress >= 100
            ? 'width 200ms ease-out, opacity 300ms ease-out 100ms'
            : 'width 400ms ease-out',
      }}
    />
  )
}
