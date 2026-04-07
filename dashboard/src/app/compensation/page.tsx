'use client';

import { useEffect, useState, useCallback } from 'react';
import { Loading } from '@/components/loading';
import type { ApplicationWithMeta } from '@/lib/crm-types';
import { STAGE_COLORS } from '@/lib/constants';
import { DollarSign, Percent, TrendingUp, Pencil, Check, X, ExternalLink } from 'lucide-react';
import Link from 'next/link';

// ============================================================================
// Types
// ============================================================================

interface CompEntry extends ApplicationWithMeta {
  // All fields already on ApplicationWithMeta — this alias is for clarity
}

// ============================================================================
// Helpers
// ============================================================================

function formatSalary(n: number | null): string {
  if (n == null) return '';
  return `$${n.toLocaleString()}`;
}

function formatRange(min: number | null, max: number | null): string {
  if (min == null && max == null) return '—';
  if (min != null && max != null && min === max) return formatSalary(min);
  if (min != null && max != null) return `${formatSalary(min)} – ${formatSalary(max)}`;
  if (min != null) return `${formatSalary(min)}+`;
  return `Up to ${formatSalary(max)}`;
}

function formatBonus(pct: number | null): string {
  if (pct == null) return '—';
  return `${pct}%`;
}

function totalComp(min: number | null, max: number | null, bonus: number | null): string {
  // Use max (or min if no max) as base, add bonus
  const base = max ?? min;
  if (base == null) return '—';
  const bonusMult = bonus != null ? 1 + bonus / 100 : 1;
  const total = Math.round(base * bonusMult);
  return formatSalary(total);
}

// ============================================================================
// Inline editable cell
// ============================================================================

function EditableCell({
  value,
  onSave,
  format = 'text',
  placeholder = '—',
}: {
  value: string | number | null;
  onSave: (val: string) => Promise<void>;
  format?: 'currency' | 'percent' | 'text';
  placeholder?: string;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);

  function startEdit() {
    // For currency, strip $ and commas for editing
    const raw = value == null ? '' : String(value);
    setDraft(raw);
    setEditing(true);
  }

  async function save() {
    setSaving(true);
    try {
      await onSave(draft.trim());
    } finally {
      setSaving(false);
      setEditing(false);
    }
  }

  function cancel() {
    setEditing(false);
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === 'Enter') save();
    if (e.key === 'Escape') cancel();
  }

  if (editing) {
    return (
      <div className="flex items-center gap-1">
        <input
          autoFocus
          type={format === 'text' ? 'text' : 'number'}
          step={format === 'percent' ? '0.5' : '1000'}
          className="w-24 px-1.5 py-0.5 text-sm border rounded focus:ring-1 focus:ring-blue-400 focus:border-blue-400"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={saving}
        />
        <button onClick={save} disabled={saving} className="text-green-600 hover:text-green-800">
          <Check size={14} />
        </button>
        <button onClick={cancel} className="text-gray-400 hover:text-gray-600">
          <X size={14} />
        </button>
      </div>
    );
  }

  let display: string;
  if (value == null || value === '') {
    display = placeholder;
  } else if (format === 'currency') {
    display = formatSalary(Number(value));
  } else if (format === 'percent') {
    display = `${value}%`;
  } else {
    display = String(value);
  }

  const isEmpty = value == null || value === '';

  return (
    <button
      onClick={startEdit}
      className={`group flex items-center gap-1 text-sm text-left ${isEmpty ? 'text-gray-300 italic' : 'text-gray-900'} hover:text-blue-600`}
    >
      {display}
      <Pencil size={12} className="opacity-0 group-hover:opacity-50 transition-opacity" />
    </button>
  );
}

// ============================================================================
// Editable textarea cell (for equity notes)
// ============================================================================

function EditableTextArea({
  value,
  onSave,
  placeholder = '—',
}: {
  value: string | null;
  onSave: (val: string) => Promise<void>;
  placeholder?: string;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);

  function startEdit() {
    setDraft(value || '');
    setEditing(true);
  }

  async function save() {
    setSaving(true);
    try {
      await onSave(draft.trim());
    } finally {
      setSaving(false);
      setEditing(false);
    }
  }

  if (editing) {
    return (
      <div className="flex flex-col gap-1">
        <textarea
          autoFocus
          rows={2}
          className="w-full px-2 py-1 text-sm border rounded focus:ring-1 focus:ring-blue-400 focus:border-blue-400 resize-none"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') setEditing(false);
            if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); save(); }
          }}
          disabled={saving}
        />
        <div className="flex gap-1">
          <button onClick={save} disabled={saving} className="text-xs text-green-600 hover:text-green-800">Save</button>
          <button onClick={() => setEditing(false)} className="text-xs text-gray-400 hover:text-gray-600">Cancel</button>
        </div>
      </div>
    );
  }

  const isEmpty = !value;

  return (
    <button
      onClick={startEdit}
      className={`group flex items-center gap-1 text-sm text-left ${isEmpty ? 'text-gray-300 italic' : 'text-gray-900'} hover:text-blue-600`}
    >
      <span className="line-clamp-2">{value || placeholder}</span>
      <Pencil size={12} className="opacity-0 group-hover:opacity-50 transition-opacity flex-shrink-0" />
    </button>
  );
}

// ============================================================================
// Summary cards
// ============================================================================

function SummaryCards({ apps }: { apps: CompEntry[] }) {
  const withComp = apps.filter(a => a.salary_min != null || a.salary_max != null);
  const bases = withComp.map(a => a.salary_max ?? a.salary_min ?? 0).filter(v => v > 0);
  const avgBase = bases.length ? Math.round(bases.reduce((s, v) => s + v, 0) / bases.length) : null;
  const maxBase = bases.length ? Math.max(...bases) : null;
  const withBonus = withComp.filter(a => a.bonus_pct != null);
  const avgBonus = withBonus.length
    ? Math.round((withBonus.reduce((s, a) => s + (a.bonus_pct ?? 0), 0) / withBonus.length) * 10) / 10
    : null;

  const cards = [
    {
      label: 'Roles with Comp Data',
      value: `${withComp.length} / ${apps.length}`,
      icon: DollarSign,
      color: 'text-green-600 bg-green-50',
    },
    {
      label: 'Avg Base (High)',
      value: avgBase != null ? formatSalary(avgBase) : '—',
      icon: TrendingUp,
      color: 'text-blue-600 bg-blue-50',
    },
    {
      label: 'Highest Base',
      value: maxBase != null ? formatSalary(maxBase) : '—',
      icon: DollarSign,
      color: 'text-purple-600 bg-purple-50',
    },
    {
      label: 'Avg Bonus %',
      value: avgBonus != null ? `${avgBonus}%` : '—',
      icon: Percent,
      color: 'text-amber-600 bg-amber-50',
    },
  ];

  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
      {cards.map((c) => (
        <div key={c.label} className="bg-white rounded-lg border p-4 flex items-center gap-3">
          <div className={`p-2 rounded-lg ${c.color}`}>
            <c.icon size={20} />
          </div>
          <div>
            <p className="text-xs text-gray-500">{c.label}</p>
            <p className="text-lg font-semibold text-gray-900">{c.value}</p>
          </div>
        </div>
      ))}
    </div>
  );
}

// ============================================================================
// Main Page
// ============================================================================

type SortKey = 'company' | 'base' | 'bonus' | 'total';
type SortDir = 'asc' | 'desc';
type Filter = 'all' | 'has_comp' | 'missing_comp';

export default function CompensationPage() {
  const [apps, setApps] = useState<CompEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [sortKey, setSortKey] = useState<SortKey>('total');
  const [sortDir, setSortDir] = useState<SortDir>('desc');
  const [filter, setFilter] = useState<Filter>('all');

  const fetchApps = useCallback(async () => {
    const res = await fetch('/api/applications?status=all');
    if (!res.ok) return;
    const { applications } = await res.json();
    setApps(applications);
    setLoading(false);
  }, []);

  useEffect(() => {
    fetchApps();
  }, [fetchApps]);

  async function updateField(id: string, field: string, rawValue: string) {
    const numericFields = ['salary_min', 'salary_max', 'bonus_pct'];
    let value: unknown;
    if (numericFields.includes(field)) {
      value = rawValue === '' ? null : Number(rawValue);
      if (value !== null && isNaN(value as number)) return;
    } else {
      value = rawValue;
    }

    const res = await fetch(`/api/applications/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ [field]: value }),
    });
    if (!res.ok) return;

    // Optimistically update local state
    setApps(prev =>
      prev.map(a => (a.id === id ? { ...a, [field]: value } : a))
    );
  }

  // Filter
  const filtered = apps.filter(a => {
    if (filter === 'has_comp') return a.salary_min != null || a.salary_max != null;
    if (filter === 'missing_comp') return a.salary_min == null && a.salary_max == null;
    return true;
  });

  // Sort
  const sorted = [...filtered].sort((a, b) => {
    let av = 0, bv = 0;
    switch (sortKey) {
      case 'company':
        return sortDir === 'asc'
          ? a.company_name.localeCompare(b.company_name)
          : b.company_name.localeCompare(a.company_name);
      case 'base':
        av = a.salary_max ?? a.salary_min ?? 0;
        bv = b.salary_max ?? b.salary_min ?? 0;
        break;
      case 'bonus':
        av = a.bonus_pct ?? 0;
        bv = b.bonus_pct ?? 0;
        break;
      case 'total': {
        const aBase = a.salary_max ?? a.salary_min ?? 0;
        const bBase = b.salary_max ?? b.salary_min ?? 0;
        av = aBase * (1 + (a.bonus_pct ?? 0) / 100);
        bv = bBase * (1 + (b.bonus_pct ?? 0) / 100);
        break;
      }
    }
    return sortDir === 'asc' ? av - bv : bv - av;
  });

  function toggleSort(key: SortKey) {
    if (sortKey === key) {
      setSortDir(d => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortKey(key);
      setSortDir('desc');
    }
  }

  function SortHeader({ label, col }: { label: string; col: SortKey }) {
    const active = sortKey === col;
    return (
      <button
        onClick={() => toggleSort(col)}
        className={`flex items-center gap-1 text-xs font-semibold uppercase tracking-wider ${active ? 'text-blue-700' : 'text-gray-500 hover:text-gray-700'}`}
      >
        {label}
        {active && (
          <span className="text-[10px]">{sortDir === 'asc' ? '▲' : '▼'}</span>
        )}
      </button>
    );
  }

  if (loading) return <Loading />;

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold text-gray-900">Compensation Tracker</h1>
        <div className="flex gap-2">
          {(['all', 'has_comp', 'missing_comp'] as Filter[]).map(f => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              className={`px-3 py-1.5 text-xs font-medium rounded-lg border transition-colors ${
                filter === f
                  ? 'bg-blue-50 border-blue-200 text-blue-700'
                  : 'bg-white border-gray-200 text-gray-600 hover:bg-gray-50'
              }`}
            >
              {f === 'all' ? 'All' : f === 'has_comp' ? 'Has Comp' : 'Missing Comp'}
            </button>
          ))}
        </div>
      </div>

      <SummaryCards apps={apps} />

      <div className="bg-white rounded-lg border overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead>
              <tr className="border-b bg-gray-50">
                <th className="text-left px-4 py-3 w-[260px]">
                  <SortHeader label="Company / Role" col="company" />
                </th>
                <th className="text-left px-4 py-3 w-[80px]">
                  <span className="text-xs font-semibold uppercase tracking-wider text-gray-500">Stage</span>
                </th>
                <th className="text-left px-4 py-3 w-[180px]">
                  <SortHeader label="Base Salary" col="base" />
                </th>
                <th className="text-left px-4 py-3 w-[90px]">
                  <SortHeader label="Bonus" col="bonus" />
                </th>
                <th className="text-left px-4 py-3 w-[110px]">
                  <SortHeader label="Total Cash" col="total" />
                </th>
                <th className="text-left px-4 py-3 w-[200px]">
                  <span className="text-xs font-semibold uppercase tracking-wider text-gray-500">Equity</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {sorted.map((app) => {
                const stageColor = STAGE_COLORS[app.stage] || { bg: 'bg-gray-100', text: 'text-gray-700' };
                return (
                  <tr key={app.id} className="hover:bg-gray-50 transition-colors">
                    {/* Company / Role */}
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <div className="min-w-0">
                          <Link
                            href={`/pipeline?app=${app.id}`}
                            className="text-sm font-medium text-gray-900 hover:text-blue-600 truncate block"
                          >
                            {app.company_name}
                          </Link>
                          <p className="text-xs text-gray-500 truncate">{app.role_title}</p>
                        </div>
                        {app.apply_url && (
                          <a href={app.apply_url} target="_blank" rel="noopener noreferrer" className="text-gray-300 hover:text-blue-500 flex-shrink-0">
                            <ExternalLink size={12} />
                          </a>
                        )}
                      </div>
                    </td>

                    {/* Stage */}
                    <td className="px-4 py-3">
                      <span className={`inline-block px-2 py-0.5 text-[11px] font-medium rounded-full ${stageColor.bg} ${stageColor.text}`}>
                        {app.stage.replace('_', ' ')}
                      </span>
                    </td>

                    {/* Base Salary (min – max) */}
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1">
                        <EditableCell
                          value={app.salary_min}
                          onSave={(v) => updateField(app.id, 'salary_min', v)}
                          format="currency"
                          placeholder="min"
                        />
                        <span className="text-gray-300 text-sm">–</span>
                        <EditableCell
                          value={app.salary_max}
                          onSave={(v) => updateField(app.id, 'salary_max', v)}
                          format="currency"
                          placeholder="max"
                        />
                      </div>
                    </td>

                    {/* Bonus % */}
                    <td className="px-4 py-3">
                      <EditableCell
                        value={app.bonus_pct}
                        onSave={(v) => updateField(app.id, 'bonus_pct', v)}
                        format="percent"
                      />
                    </td>

                    {/* Total Cash */}
                    <td className="px-4 py-3">
                      <span className="text-sm font-medium text-gray-900">
                        {totalComp(app.salary_min, app.salary_max, app.bonus_pct)}
                      </span>
                    </td>

                    {/* Equity Notes */}
                    <td className="px-4 py-3">
                      <EditableTextArea
                        value={app.equity_notes}
                        onSave={(v) => updateField(app.id, 'equity_notes', v)}
                      />
                    </td>
                  </tr>
                );
              })}
              {sorted.length === 0 && (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center text-gray-400 text-sm">
                    No applications found
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
