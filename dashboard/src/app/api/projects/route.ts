import { NextResponse } from 'next/server'
import { readFile } from 'fs/promises'
import { join } from 'path'

interface ActiveProject {
  name: string
  goal: string
  status: string
  keyFiles: string[]
  notes: string
}

interface BacklogItem {
  number: number
  title: string
  detail: string
  hasSpec: boolean
}

interface CompletedItem {
  name: string
  date: string
  summary: string
}

interface ProjectsData {
  lastUpdated: string
  active: ActiveProject[]
  backlog: {
    p0: BacklogItem[]
    p1: BacklogItem[]
    p2: BacklogItem[]
    p3: BacklogItem[]
  }
  completed: {
    recent: CompletedItem[]
    totalCount: number
  }
}

function parseStatusMd(content: string): ProjectsData {
  const lines = content.split('\n')

  // Extract last updated
  const updatedMatch = content.match(/\*\*Last updated:\*\*\s*(.+)/)
  const lastUpdated = updatedMatch ? updatedMatch[1].trim() : ''

  // Parse active workstreams
  const active: ActiveProject[] = []
  const activeStart = lines.findIndex(l => l.trim() === '## Active Workstreams')
  if (activeStart >= 0) {
    let i = activeStart + 1
    let current: ActiveProject | null = null

    while (i < lines.length) {
      const line = lines[i]

      // Stop at next ## section
      if (line.startsWith('## ') && !line.includes('Active Workstreams')) break
      if (line.trim() === '---') { i++; continue }

      if (line.startsWith('### ')) {
        if (current) active.push(current)
        current = { name: line.replace('### ', '').trim(), goal: '', status: '', keyFiles: [], notes: '' }
      } else if (current && line.startsWith('- **Goal:**')) {
        current.goal = line.replace('- **Goal:**', '').trim()
      } else if (current && line.startsWith('- **Status:**')) {
        current.status = line.replace('- **Status:**', '').trim()
      } else if (current && line.startsWith('- **Key files:**')) {
        const filesStr = line.replace('- **Key files:**', '').trim()
        current.keyFiles = Array.from(filesStr.matchAll(/`([^`]+)`/g)).map(m => m[1])
      } else if (current && line.startsWith('- **Notes:**')) {
        current.notes = line.replace('- **Notes:**', '').trim()
      }

      i++
    }
    if (current) active.push(current)
  }

  // Parse backlog
  const backlog: ProjectsData['backlog'] = { p0: [], p1: [], p2: [], p3: [] }
  const priorityMap: Record<string, keyof typeof backlog> = {
    'P0': 'p0', 'P1': 'p1', 'P2': 'p2', 'P3': 'p3',
  }

  const backlogStart = lines.findIndex(l => l.trim() === '## Backlog')
  if (backlogStart >= 0) {
    let currentPriority: keyof typeof backlog | null = null
    for (let i = backlogStart + 1; i < lines.length; i++) {
      const line = lines[i]

      // Detect priority headers
      for (const [prefix, key] of Object.entries(priorityMap)) {
        if (line.startsWith('### ' + prefix)) {
          currentPriority = key
          break
        }
      }

      // Parse table rows (skip header and separator rows)
      if (currentPriority && line.startsWith('|') && !line.startsWith('| #') && !line.startsWith('|--')) {
        const cells = line.split('|').map(c => c.trim()).filter(Boolean)
        if (cells.length >= 3) {
          const num = parseInt(cells[0], 10)
          if (!isNaN(num)) {
            const title = cells[1].replace(/\*\*/g, '').replace(/`/g, '')
            const detail = cells[2]
            const hasSpec = detail.toLowerCase().includes('spec:')
            backlog[currentPriority].push({ number: num, title, detail, hasSpec })
          }
        }
      }
    }
  }

  // Parse completed
  const allCompleted: CompletedItem[] = []
  const completedStart = lines.findIndex(l => l.trim() === '## Completed')
  if (completedStart >= 0) {
    const completedEnd = lines.findIndex((l, i) => i > completedStart && l.trim() === '## Backlog')
    const endIdx = completedEnd >= 0 ? completedEnd : lines.length

    for (let i = completedStart + 1; i < endIdx; i++) {
      const line = lines[i].trim()

      // Match: - **Name** (Date) — Summary
      const match = line.match(/^- \*\*(.+?)\*\*\s*(?:\((.+?)\))?\s*(?:—|-)?\s*(.*)$/)
      if (match) {
        allCompleted.push({
          name: match[1],
          date: match[2] || '',
          summary: match[3] || '',
        })
      }
    }
  }

  return {
    lastUpdated,
    active,
    backlog,
    completed: {
      recent: allCompleted.slice(0, 5),
      totalCount: allCompleted.length,
    },
  }
}

export async function GET() {
  try {
    // STATUS.md is at the repo root (two levels up from dashboard/src/app/api/projects/)
    // Try multiple possible paths
    const possiblePaths = [
      join(process.cwd(), '..', 'STATUS.md'),
      join(process.cwd(), 'STATUS.md'),
    ]

    let content = ''
    for (const p of possiblePaths) {
      try {
        content = await readFile(p, 'utf-8')
        break
      } catch {
        continue
      }
    }

    if (!content) {
      return NextResponse.json({ error: 'STATUS.md not found' }, { status: 404 })
    }

    const data = parseStatusMd(content)
    return NextResponse.json(data)
  } catch (error) {
    console.error('Error parsing STATUS.md:', error)
    return NextResponse.json({ error: 'Failed to parse STATUS.md' }, { status: 500 })
  }
}
