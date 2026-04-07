'use client'

import { useState, useEffect, useRef, useMemo } from 'react'
import { Search, Building2, X, ChevronDown, Check } from 'lucide-react'

interface Props {
  companies: string[]
  selected: string[]
  onSelect: (companies: string[]) => void
}

export function CompanyCombobox({ companies, selected, onSelect }: Props) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [])

  const filtered = useMemo(() => {
    if (!query.trim()) return companies
    const q = query.toLowerCase()
    return companies.filter(c => c.toLowerCase().includes(q))
  }, [companies, query])

  function toggleCompany(company: string) {
    if (selected.includes(company)) {
      onSelect(selected.filter(c => c !== company))
    } else {
      onSelect([...selected, company])
    }
  }

  function handleClear(e: React.MouseEvent) {
    e.stopPropagation()
    onSelect([])
    setQuery('')
  }

  const label = selected.length === 0
    ? 'All companies'
    : selected.length === 1
      ? selected[0]
      : `${selected.length} companies`

  return (
    <div ref={ref} className="relative">
      {/* Trigger button */}
      <button
        type="button"
        onClick={() => {
          setOpen(!open)
          if (!open) setTimeout(() => inputRef.current?.focus(), 0)
        }}
        className={`
          flex items-center gap-2 rounded-lg px-3 py-2 text-sm
          border transition-all duration-150
          ${open
            ? 'border-blue-300 bg-white shadow-sm ring-2 ring-blue-100'
            : selected.length > 0
              ? 'border-blue-200 bg-blue-50 hover:border-blue-300'
              : 'border-gray-200 bg-white hover:border-gray-300 hover:shadow-sm'
          }
          min-w-[180px]
        `}
      >
        <Building2 className={`w-3.5 h-3.5 flex-shrink-0 ${
          selected.length > 0 ? 'text-blue-500' : 'text-gray-400'
        }`} />

        {selected.length > 0 ? (
          <>
            <span className="text-blue-700 font-medium truncate max-w-[140px]">{label}</span>
            <span
              role="button"
              tabIndex={0}
              onClick={handleClear}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') handleClear(e as unknown as React.MouseEvent) }}
              className="ml-auto flex-shrink-0 text-blue-400 hover:text-blue-600 cursor-pointer rounded-full hover:bg-blue-100 p-0.5 transition-colors"
            >
              <X className="w-3 h-3" />
            </span>
          </>
        ) : (
          <span className="text-gray-400">All companies</span>
        )}

        <ChevronDown className={`
          ml-auto w-3.5 h-3.5 flex-shrink-0 transition-transform duration-200
          ${selected.length > 0 ? 'text-blue-400' : 'text-gray-400'}
          ${open ? 'rotate-180' : ''}
        `} />
      </button>

      {/* Dropdown */}
      {open && (
        <div className="absolute right-0 z-50 mt-1.5 w-72 bg-white rounded-xl shadow-lg border border-gray-200 overflow-hidden dropdown-animate">
          {/* Search input */}
          <div className="p-2 border-b border-gray-100">
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-gray-400" />
              <input
                ref={inputRef}
                type="text"
                placeholder="Search companies..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="w-full pl-8 pr-3 py-2 text-sm bg-gray-50 border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-200 focus:border-blue-300 focus:bg-white transition-all placeholder:text-gray-400"
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && filtered.length === 1) {
                    toggleCompany(filtered[0])
                  }
                  if (e.key === 'Escape') setOpen(false)
                }}
              />
            </div>
          </div>

          {/* Clear all */}
          {selected.length > 0 && (
            <button
              type="button"
              onClick={() => { onSelect([]); setQuery('') }}
              className="w-full text-left px-3 py-2 text-xs font-medium text-blue-600 hover:bg-blue-50 border-b border-gray-100 transition-colors"
            >
              Clear selection ({selected.length})
            </button>
          )}

          {/* Company list */}
          <div className="max-h-64 overflow-y-auto overscroll-contain">
            {filtered.length === 0 ? (
              <div className="px-3 py-6 text-center">
                <Search className="w-5 h-5 text-gray-300 mx-auto mb-1.5" />
                <p className="text-sm text-gray-400">No companies match &ldquo;{query}&rdquo;</p>
              </div>
            ) : (
              filtered.map(company => {
                const isSelected = selected.includes(company)
                return (
                  <button
                    key={company}
                    type="button"
                    onClick={() => toggleCompany(company)}
                    className={`
                      w-full text-left px-3 py-2 text-sm flex items-center gap-2.5
                      transition-colors duration-100
                      ${isSelected
                        ? 'bg-blue-50 hover:bg-blue-100'
                        : 'hover:bg-gray-50'
                      }
                    `}
                  >
                    <span className={`
                      w-4.5 h-4.5 flex-shrink-0 rounded border flex items-center justify-center transition-all duration-150
                      ${isSelected
                        ? 'bg-blue-600 border-blue-600 shadow-sm'
                        : 'border-gray-300 bg-white'
                      }
                    `}
                    style={{ width: '18px', height: '18px' }}
                    >
                      {isSelected && <Check className="w-3 h-3 text-white" strokeWidth={3} />}
                    </span>
                    <span className={`truncate ${isSelected ? 'text-blue-700 font-medium' : 'text-gray-700'}`}>
                      {company}
                    </span>
                  </button>
                )
              })
            )}
          </div>

          {/* Footer with count */}
          <div className="border-t border-gray-100 px-3 py-1.5 bg-gray-50">
            <p className="text-[11px] text-gray-400">
              {filtered.length} of {companies.length} companies
            </p>
          </div>
        </div>
      )}
    </div>
  )
}
