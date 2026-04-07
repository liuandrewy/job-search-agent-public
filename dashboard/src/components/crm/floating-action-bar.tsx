'use client';

import { Plus, RefreshCw } from 'lucide-react';

interface FloatingActionBarProps {
  onAddApplication: () => void;
  onSyncGmail?: () => void;
}

export function FloatingActionBar({
  onAddApplication,
  onSyncGmail,
}: FloatingActionBarProps) {
  return (
    <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-40">
      <div className="fab-bar bg-white/80 border border-gray-200 rounded-2xl shadow-lg px-2 py-2 flex items-center gap-2">
        <button
          onClick={onAddApplication}
          className="px-4 py-2.5 bg-gray-900 text-white text-sm font-medium rounded-xl hover:bg-gray-800 transition-colors flex items-center gap-2"
        >
          <Plus className="w-4 h-4" />
          Add Application
        </button>
        {onSyncGmail && (
          <button
            onClick={onSyncGmail}
            className="px-4 py-2.5 bg-white text-gray-700 text-sm font-medium rounded-xl hover:bg-gray-50 border border-gray-200 transition-colors flex items-center gap-2"
          >
            <RefreshCw className="w-4 h-4" />
            Sync Gmail
          </button>
        )}
      </div>
    </div>
  );
}
