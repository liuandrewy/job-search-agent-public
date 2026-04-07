'use client'

import { useState, useEffect } from 'react'
import { X, Plus } from 'lucide-react'

interface ArrayEditorModalProps {
  isOpen: boolean
  title: string
  items: string[]
  onSave: (items: string[]) => void
  onClose: () => void
}

export function ArrayEditorModal({ isOpen, title, items, onSave, onClose }: ArrayEditorModalProps) {
  const [editItems, setEditItems] = useState<string[]>(items)
  const [newItem, setNewItem] = useState('')

  useEffect(() => {
    if (!isOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [isOpen, onClose])

  if (!isOpen) return null

  function handleAdd() {
    const trimmed = newItem.trim()
    if (trimmed && !editItems.includes(trimmed)) {
      setEditItems([...editItems, trimmed])
      setNewItem('')
    }
  }

  function handleRemove(index: number) {
    setEditItems(editItems.filter((_, i) => i !== index))
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === 'Enter') {
      e.preventDefault()
      handleAdd()
    }
  }

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center" onClick={onClose}>
      <div
        className="bg-white rounded-lg shadow-xl w-full max-w-lg max-h-[80vh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <div>
            <h3 className="text-lg font-semibold">{title}</h3>
            <p className="text-sm text-gray-500">{editItems.length} items</p>
          </div>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600">
            <X size={20} />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-2">
          {editItems.length === 0 && (
            <p className="text-sm text-gray-400 text-center py-4">No items. Add one below.</p>
          )}
          {editItems.map((item, index) => (
            <div key={index} className="flex items-center justify-between bg-gray-50 rounded px-3 py-2 text-sm">
              <span className="truncate mr-2">{item}</span>
              <button
                onClick={() => handleRemove(index)}
                className="text-gray-400 hover:text-red-500 flex-shrink-0"
              >
                <X size={16} />
              </button>
            </div>
          ))}
        </div>

        {/* Footer */}
        <div className="border-t px-6 py-4 space-y-3">
          <div className="flex gap-2">
            <input
              type="text"
              value={newItem}
              onChange={(e) => setNewItem(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Add new item..."
              className="flex-1 border rounded px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <button
              onClick={handleAdd}
              disabled={!newItem.trim()}
              className="flex items-center gap-1 px-3 py-2 bg-blue-600 text-white rounded text-sm hover:bg-blue-700 disabled:bg-gray-300"
            >
              <Plus size={16} />
              Add
            </button>
          </div>
          <div className="flex justify-end gap-2">
            <button
              onClick={onClose}
              className="px-4 py-2 border border-gray-300 text-gray-700 rounded text-sm hover:bg-gray-50"
            >
              Cancel
            </button>
            <button
              onClick={() => onSave(editItems)}
              className="px-4 py-2 bg-blue-600 text-white rounded text-sm hover:bg-blue-700"
            >
              Save
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
