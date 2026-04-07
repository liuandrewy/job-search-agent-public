'use client'

import { useEffect, useState, useCallback, useMemo, useRef } from 'react'
import { Loading } from '@/components/loading'

// ── Types ──

interface BucketVerdicts {
  total: number
  strong_fit: number
  good_fit: number
  marginal: number
  poor_fit: number
  unreviewed: number
}

interface PipelineData {
  sources: Record<string, number>
  visible: number
  hidden: number
  total: number
  has_location: number
  no_location: number
  passes_title: number
  fails_title: number
  buckets: Record<string, BucketVerdicts>
  applications: Record<string, number>
  app_verdict_tiers: Record<string, number>
  verdict_stage_matrix: Record<string, Record<string, number>>
}

interface SNode {
  key: string
  label: string
  count: number
  color: string
  col: number
  y: number
  h: number
}

interface SLink {
  srcKey: string
  tgtKey: string
  value: number
  color: string
}

// ── Palette ──
// 4 base hues: slate (neutral), teal (progress), warm (geography/caution), indigo (applications)
// Everything desaturated so band widths carry the visual weight, not color.

const C = {
  // Sources — unified cool slate (individual identity is secondary)
  source:      '#5e7a94',
  sourceDim:   '#8da4b8',
  sourceOther: '#b0bec5',

  // Funnel progression — muted teal
  pass:        '#2d8e82',
  // Drops — desaturated dusty rose (recedes, doesn't alarm)
  drop:        '#c4a0a0',

  // Location buckets — warm earth tones
  austin:      '#c06830',   // terracotta
  sfny:        '#a08530',   // dark gold
  seattle:     '#3a8078',   // sea green (PNW feel)
  remote:      '#4b9a70',   // muted green

  // Judge verdicts — green→amber→red, all muted
  strong_fit:  '#2d7a55',   // deep sage
  good_fit:    '#52a67e',   // medium green
  marginal:    '#b8922e',   // dark amber
  poor_fit:    '#b85c5c',   // muted brick
  unreviewed:  '#bcc5ce',   // cool grey

  // Application pipeline — indigo family
  applied:     '#5b52b0',
  waiting:     '#8a82cc',
  interview:   '#7a6aaa',
  screening:   '#b8922e',   // same amber as marginal (cohesion)

  // Terminal outcomes
  rejected:    '#b85c5c',   // legacy — kept for unmigrated data
  rejected_app: '#b85c5c',  // same as poor_fit (cohesion)
  rejected_interview: '#c07040', // orange-tinted brick
  offer:       '#2d7a55',   // same as strong_fit (cohesion)
  accepted:    '#2d7a55',
  closed:      '#95a0aa',
  withdrawn:   '#95a0aa',
  declined:    '#95a0aa',
}

const SOURCE_LABELS: Record<string, string> = {
  greenhouse_api: 'Greenhouse',
  lever_api: 'Lever',
  ashby_api: 'Ashby',
  workday_api: 'Workday',
  builtin: 'BuiltIn',
  chiefofstaff_network: 'CoS Network',
  wellfound_api: 'Wellfound',
  yc_discovered: 'YC',
}

// Top 3 sources get the primary slate, rest get dimmer variants
const SOURCE_COLORS: Record<string, string> = {
  greenhouse_api: C.source,
  ashby_api: C.source,
  lever_api: C.source,
  workday_api: C.sourceDim,
  builtin: C.sourceDim,
  chiefofstaff_network: C.sourceDim,
}

const BUCKET_LABELS: Record<string, string> = {
  austin: 'Austin',
  sf_ny: 'SF / NY',
  seattle: 'Seattle',
  remote: 'Remote',
}

const BUCKET_COLORS: Record<string, string> = {
  austin: C.austin,
  sf_ny: C.sfny,
  seattle: C.seattle,
  remote: C.remote,
}

const COL_HEADERS = ['Sources', 'All Jobs', 'Location', 'Title', 'Market', 'Judge', 'Outcome']

const VERDICT_ORDER: (keyof BucketVerdicts)[] = ['strong_fit', 'good_fit', 'marginal', 'poor_fit', 'unreviewed']

const VERDICT_LABELS: Record<string, string> = {
  strong_fit: 'Strong Fit',
  good_fit: 'Good Fit',
  marginal: 'Marginal',
  poor_fit: 'Poor Fit',
  unreviewed: 'Unreviewed',
}

const VERDICT_COLORS: Record<string, string> = {
  strong_fit: C.strong_fit,
  good_fit: C.good_fit,
  marginal: C.marginal,
  poor_fit: C.poor_fit,
  unreviewed: C.unreviewed,
}

// ── Build Sankey data ──

function buildSankey(data: PipelineData) {
  const nodes: SNode[] = []
  const links: SLink[] = []
  const nmap: Record<string, SNode> = {}

  function addNode(key: string, label: string, count: number, color: string, col: number) {
    const node: SNode = { key, label, count, color, col, y: 0, h: 0 }
    nodes.push(node)
    nmap[key] = node
    return node
  }

  function addLink(srcKey: string, tgtKey: string, value: number, color?: string) {
    if (value <= 0) return
    links.push({ srcKey, tgtKey, value, color: color || nmap[tgtKey]?.color || '#999' })
  }

  // Col 0: Sources
  const sortedSources = Object.entries(data.sources)
    .filter(([, v]) => v > 0)
    .sort((a, b) => b[1] - a[1])

  for (const [src, count] of sortedSources) {
    const label = SOURCE_LABELS[src] || src
    const color = SOURCE_COLORS[src] || C.sourceOther
    addNode(`src_${src}`, label, count, color, 0)
  }

  // Col 1: All visible
  addNode('visible', 'Visible Jobs', data.visible, C.pass, 1)

  // Col 2: Location
  addNode('loc_y', 'Has Location', data.has_location, C.pass, 2)
  addNode('loc_n', 'No Location', data.no_location, C.drop, 2)

  // Col 3: Title
  addNode('ttl_y', 'Title Pass', data.passes_title, C.pass, 3)
  addNode('ttl_n', 'Title Fail', data.fails_title, C.drop, 3)

  // Col 4: Buckets
  const bucketOrder = ['austin', 'sf_ny', 'seattle', 'remote']
  for (const bkt of bucketOrder) {
    const bdata = data.buckets[bkt]
    if (!bdata || bdata.total === 0) continue
    addNode(`bkt_${bkt}`, BUCKET_LABELS[bkt] || bkt, bdata.total, BUCKET_COLORS[bkt] || C.sourceOther, 4)
  }

  // Col 5: Judge verdicts
  const verdictTotals: Record<string, number> = {}
  for (const v of VERDICT_ORDER) {
    verdictTotals[v] = bucketOrder.reduce((sum, b) => sum + (data.buckets[b]?.[v] || 0), 0)
  }

  for (const v of VERDICT_ORDER) {
    if (verdictTotals[v] > 0) {
      addNode(`v_${v}`, VERDICT_LABELS[v], verdictTotals[v], VERDICT_COLORS[v], 5)
    }
  }

  const reviewed = (verdictTotals.strong_fit || 0) + (verdictTotals.good_fit || 0) +
    (verdictTotals.marginal || 0) + (verdictTotals.poor_fit || 0)

  // Col 6: Outcomes (direct from verdicts — no intermediate "Applied" node)
  const appsTotal = data.applications.total || 0
  const appWaiting = (data.applications.applied || 0) + (data.applications.saved || 0)
  const appRejectedApp = data.applications.rejected_app || 0
  const appRejectedInterview = data.applications.rejected_interview || 0
  const appRejected = (data.applications.rejected || 0) + appRejectedApp + appRejectedInterview
  const appScreening = data.applications.screening || 0
  const appInterview = data.applications.interview || 0
  const appOffer = data.applications.offer || 0
  const appClosed = data.applications.closed || 0
  const appWithdrawn = data.applications.withdrawn || 0
  const appAccepted = data.applications.accepted || 0
  const appDeclined = data.applications.declined || 0

  if (appRejected > 0) addNode('o_rej', 'Rejected', appRejected, C.rejected, 6)
  if (appScreening > 0) addNode('o_screen', 'Screening', appScreening, C.screening, 6)
  if (appInterview > 0) addNode('o_intv', 'Interview', appInterview, C.interview, 6)
  if (appOffer > 0) addNode('o_offer', 'Offer', appOffer, C.offer, 6)
  if (appAccepted > 0) addNode('o_accept', 'Accepted', appAccepted, C.accepted, 6)
  if (appWaiting > 0) addNode('o_wait', 'Waiting', appWaiting, C.waiting, 6)
  if (appWithdrawn > 0) addNode('o_with', 'Withdrawn', appWithdrawn, C.withdrawn, 6)
  if (appDeclined > 0) addNode('o_decl', 'Declined', appDeclined, C.declined, 6)
  if (appClosed > 0) addNode('o_close', 'Closed', appClosed, C.closed, 6)

  // ── Links ──

  // Sources → Visible
  for (const [src, count] of sortedSources) {
    addLink(`src_${src}`, 'visible', count, SOURCE_COLORS[src] || C.sourceOther)
  }

  // Visible → Location
  addLink('visible', 'loc_y', data.has_location, C.pass)
  addLink('visible', 'loc_n', data.no_location, C.drop)

  // Location → Title
  addLink('loc_y', 'ttl_y', data.passes_title, C.pass)
  addLink('loc_y', 'ttl_n', data.fails_title, C.drop)

  // Title → Buckets
  for (const bkt of bucketOrder) {
    const bdata = data.buckets[bkt]
    if (!bdata || bdata.total === 0) continue
    addLink('ttl_y', `bkt_${bkt}`, bdata.total, BUCKET_COLORS[bkt])
  }

  // Buckets → Verdicts
  for (const bkt of bucketOrder) {
    const bdata = data.buckets[bkt]
    if (!bdata) continue
    for (const v of VERDICT_ORDER) {
      const val = bdata[v] || 0
      if (val > 0) addLink(`bkt_${bkt}`, `v_${v}`, val, VERDICT_COLORS[v])
    }
  }

  // Verdicts → Outcomes (direct flows showing which verdicts lead to which outcomes)
  const vsm = data.verdict_stage_matrix || {}
  const STAGE_TO_NODE: Record<string, string> = {
    rejected: 'o_rej', rejected_app: 'o_rej', rejected_interview: 'o_rej',
    screening: 'o_screen', interview: 'o_intv',
    offer: 'o_offer', accepted: 'o_accept', closed: 'o_close',
    withdrawn: 'o_with', declined: 'o_decl',
    applied: 'o_wait', saved: 'o_wait',
  }
  for (const v of VERDICT_ORDER) {
    const stages = vsm[v]
    if (!stages) continue
    for (const [stage, count] of Object.entries(stages)) {
      const outcomeNode = STAGE_TO_NODE[stage]
      if (outcomeNode && count > 0) {
        addLink(`v_${v}`, outcomeNode, count, VERDICT_COLORS[v])
      }
    }
  }

  return { nodes, links, nmap, reviewed }
}

// ── Layout ──

function layoutSankey(
  nodes: SNode[],
  links: SLink[],
  width: number,
  height: number,
) {
  const NUM_COLS = 7
  const NODE_W = 18
  const PAD = 50
  const GAP = 8
  const MIN_H = 14

  const colSpacing = (width - PAD * 2 - NODE_W) / (NUM_COLS - 1)

  const columns: SNode[][] = Array.from({ length: NUM_COLS }, () => [])
  for (const n of nodes) columns[n.col].push(n)

  const colTotals = columns.map(col => col.reduce((s, n) => s + n.count, 0))
  const maxColTotal = Math.max(...colTotals, 1)

  for (let ci = 0; ci < NUM_COLS; ci++) {
    const col = columns[ci]
    if (col.length === 0) continue

    const colTotal = colTotals[ci]
    const totalGap = (col.length - 1) * GAP
    const availH = height - totalGap

    const scaleFactor = Math.min(1, colTotal / maxColTotal)
    const usableH = availH * scaleFactor

    const rawHeights = col.map(n => Math.max(MIN_H, (n.count / colTotal) * usableH))
    const totalRawH = rawHeights.reduce((s, h) => s + h, 0) + totalGap

    let startY = (height - totalRawH) / 2

    for (let i = 0; i < col.length; i++) {
      col[i].h = rawHeights[i]
      col[i].y = startY
      startY += rawHeights[i] + GAP
    }
  }

  type LayoutLink = SLink & {
    srcX: number; srcY: number; srcH: number
    tgtX: number; tgtY: number; tgtH: number
  }

  const srcUsed: Record<string, number> = {}
  const tgtUsed: Record<string, number> = {}

  const nmap: Record<string, SNode> = {}
  for (const n of nodes) nmap[n.key] = n

  const layoutLinks: LayoutLink[] = []
  for (const link of links) {
    const src = nmap[link.srcKey]
    const tgt = nmap[link.tgtKey]
    if (!src || !tgt) continue

    const srcOffset = srcUsed[link.srcKey] || 0
    const tgtOffset = tgtUsed[link.tgtKey] || 0

    const srcH = src.count > 0 ? Math.max(2, (link.value / src.count) * src.h) : 2
    const tgtH = tgt.count > 0 ? Math.max(2, (link.value / tgt.count) * tgt.h) : 2

    layoutLinks.push({
      ...link,
      srcX: PAD + src.col * colSpacing + NODE_W,
      srcY: src.y + srcOffset + srcH / 2,
      srcH,
      tgtX: PAD + tgt.col * colSpacing,
      tgtY: tgt.y + tgtOffset + tgtH / 2,
      tgtH,
    })

    srcUsed[link.srcKey] = srcOffset + srcH
    tgtUsed[link.tgtKey] = tgtOffset + tgtH
  }

  const layoutNodes = nodes.map(n => ({
    ...n,
    x: PAD + n.col * colSpacing,
  }))

  const headerX = columns.map((_, i) => PAD + i * colSpacing + NODE_W / 2)

  return { nodes: layoutNodes, links: layoutLinks, headerX, nodeW: NODE_W }
}

// ── Curved path ──

function CurvedLink({ x1, y1, x2, y2, w, color }: {
  x1: number; y1: number; x2: number; y2: number; w: number; color: string
}) {
  const mx = (x1 + x2) / 2
  return (
    <path
      d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`}
      fill="none"
      stroke={color}
      strokeWidth={Math.max(1.5, w)}
      strokeOpacity={0.35}
    />
  )
}

// ── Tooltip ──

function Tooltip({ x, y, children }: { x: number; y: number; children: React.ReactNode }) {
  return (
    <div
      className="absolute pointer-events-none bg-gray-900 text-white text-xs rounded-lg px-3 py-2 shadow-lg z-50"
      style={{ left: x, top: y, transform: 'translate(-50%, -100%) translateY(-8px)' }}
    >
      {children}
    </div>
  )
}

// ── Main component ──

export default function SankeyPage() {
  const [data, setData] = useState<PipelineData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [tooltip, setTooltip] = useState<{ x: number; y: number; content: string } | null>(null)
  const svgRef = useRef<SVGSVGElement>(null)

  const fetchData = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await fetch('/api/analytics/pipeline-sankey')
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const json = await res.json()
      if (json.error) throw new Error(json.error)
      setData(json as PipelineData)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unknown error')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { fetchData() }, [fetchData])

  const sankeyResult = useMemo(() => {
    if (!data) return null
    const { nodes, links, reviewed } = buildSankey(data)
    const layout = layoutSankey(nodes, links, 1200, 500)
    return { ...layout, reviewed }
  }, [data])

  const handleMouseMove = useCallback((e: React.MouseEvent) => {
    if (!svgRef.current || !sankeyResult) return
    const rect = svgRef.current.getBoundingClientRect()
    const x = e.clientX - rect.left
    const y = e.clientY - rect.top

    for (const n of sankeyResult.nodes) {
      if (x >= n.x && x <= n.x + sankeyResult.nodeW && y >= n.y && y <= n.y + n.h) {
        setTooltip({
          x: e.clientX - (svgRef.current.closest('.overflow-x-auto')?.getBoundingClientRect().left || rect.left),
          y: e.clientY - (svgRef.current.closest('.overflow-x-auto')?.getBoundingClientRect().top || rect.top),
          content: `${n.label}: ${n.count.toLocaleString()}`,
        })
        return
      }
    }
    setTooltip(null)
  }, [sankeyResult])

  if (loading) return <Loading />

  if (error) {
    return (
      <div className="p-8 text-center">
        <p className="text-red-600 mb-2">Failed to load pipeline data</p>
        <p className="text-sm text-gray-500 mb-4">{error}</p>
        <button onClick={fetchData} className="px-4 py-2 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700">
          Retry
        </button>
      </div>
    )
  }

  if (!data || !sankeyResult) return null

  const reviewed = sankeyResult.reviewed
  const appsTotal = data.applications.total || 0
  const heardBack = data.applications.heard_back || 0
  const responseRate = appsTotal > 0 ? (heardBack / appsTotal * 100) : 0
  const interviewsReceived = data.applications.interviews_received || 0

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-bold">Pipeline Sankey</h1>
          <p className="text-sm text-gray-500 mt-1">
            Full pipeline: sources → filters → judge review → applications → outcomes
          </p>
        </div>
        <button
          onClick={fetchData}
          className="px-4 py-2 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700"
        >
          Refresh
        </button>
      </div>

      {/* Hero metrics */}
      <div className="grid grid-cols-2 md:grid-cols-6 gap-4 mb-6">
        {[
          { label: 'Visible Jobs', value: data.visible.toLocaleString(), sub: `${data.hidden.toLocaleString()} hidden` },
          { label: 'Qualified', value: data.passes_title.toLocaleString(), sub: `${(data.passes_title / data.visible * 100).toFixed(0)}% of visible` },
          { label: 'Reviewed', value: reviewed.toLocaleString(), sub: `${(reviewed / data.passes_title * 100).toFixed(0)}% of qualified` },
          { label: 'Applied', value: appsTotal.toString(), sub: `${(appsTotal / Math.max(reviewed, 1) * 100).toFixed(1)}% of reviewed` },
          { label: 'Heard Back', value: heardBack.toString(), sub: `${responseRate.toFixed(0)}% response rate` },
          { label: 'Interviews', value: interviewsReceived.toString(), sub: `all-time (any stage)` },
        ].map(({ label, value, sub }) => (
          <div key={label} className="bg-white rounded-lg shadow px-4 py-3">
            <div className="text-xs text-gray-500 uppercase tracking-wide">{label}</div>
            <div className="text-2xl font-bold mt-1">{value}</div>
            <div className="text-xs text-gray-400 mt-0.5">{sub}</div>
          </div>
        ))}
      </div>

      {/* Sankey diagram */}
      <div className="bg-white rounded-lg shadow p-6">
        <div className="overflow-x-auto relative" onMouseMove={handleMouseMove} onMouseLeave={() => setTooltip(null)}>
          {tooltip && (
            <Tooltip x={tooltip.x} y={tooltip.y}>
              {tooltip.content}
            </Tooltip>
          )}
          <svg ref={svgRef} width={1200} height={540} className="min-w-[1200px]">
            {/* Column headers */}
            {COL_HEADERS.map((label, i) => (
              <text
                key={i}
                x={sankeyResult.headerX[i]}
                y={16}
                textAnchor="middle"
                fontSize={11}
                fontWeight={600}
                fill="#9ca3af"
                className="uppercase"
                letterSpacing={0.5}
              >
                {label}
              </text>
            ))}

            {/* Links */}
            <g transform="translate(0, 28)">
              {sankeyResult.links.map((link, i) => (
                <CurvedLink
                  key={i}
                  x1={link.srcX}
                  y1={link.srcY}
                  x2={link.tgtX}
                  y2={link.tgtY}
                  w={Math.max(1.5, link.srcH)}
                  color={link.color}
                />
              ))}
            </g>

            {/* Nodes */}
            <g transform="translate(0, 28)">
              {sankeyResult.nodes.map(node => (
                <g key={node.key}>
                  <rect
                    x={node.x}
                    y={node.y}
                    width={sankeyResult.nodeW}
                    height={node.h}
                    fill={node.color}
                    rx={3}
                    opacity={0.9}
                  />
                  {node.col <= 5 ? (
                    <text
                      x={node.x + sankeyResult.nodeW + 4}
                      y={node.y + node.h / 2}
                      dominantBaseline="middle"
                      fontSize={10}
                      fill="#374151"
                    >
                      <tspan fontWeight={600}>{node.label}</tspan>
                      <tspan fill="#9ca3af">{' '}{node.count.toLocaleString()}</tspan>
                    </text>
                  ) : (
                    <text
                      x={node.x - 4}
                      y={node.y + node.h / 2}
                      dominantBaseline="middle"
                      textAnchor="end"
                      fontSize={10}
                      fill="#374151"
                    >
                      <tspan fontWeight={600}>{node.label}</tspan>
                      <tspan fill="#9ca3af">{' '}{node.count.toLocaleString()}</tspan>
                    </text>
                  )}
                </g>
              ))}
            </g>
          </svg>
        </div>
      </div>
    </div>
  )
}
