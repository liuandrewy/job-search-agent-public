'use client';

import { useState, useEffect } from 'react';
import type { ApplicationStage } from '@/lib/crm-types';
import { ACTIVE_STAGES } from '@/lib/crm-types';
import { STAGE_LABELS } from '@/lib/constants';

interface AddApplicationModalProps {
    isOpen: boolean;
    onClose: () => void;
    onCreated: () => void;
}

interface FormData {
    company_name: string;
    role_title: string;
    apply_url: string;
    stage: ApplicationStage;
    notes: string;
}

interface FormErrors {
    company_name?: string;
    role_title?: string;
}

export function AddApplicationModal({ isOpen, onClose, onCreated }: AddApplicationModalProps) {
    const [formData, setFormData] = useState<FormData>({
        company_name: '',
        role_title: '',
        apply_url: '',
        stage: 'saved',
        notes: '',
    });
    const [errors, setErrors] = useState<FormErrors>({});
    const [isSubmitting, setIsSubmitting] = useState(false);

    useEffect(() => {
        if (!isOpen) return;
        const handleKeyDown = (e: KeyboardEvent) => {
            if (e.key === 'Escape') onClose();
        };
        document.addEventListener('keydown', handleKeyDown);
        return () => document.removeEventListener('keydown', handleKeyDown);
    }, [isOpen, onClose]);

    if (!isOpen) return null;

    const validate = (): boolean => {
        const newErrors: FormErrors = {};

        if (!formData.company_name.trim()) {
            newErrors.company_name = 'Company name is required';
        }
        if (!formData.role_title.trim()) {
            newErrors.role_title = 'Role title is required';
        }

        setErrors(newErrors);
        return Object.keys(newErrors).length === 0;
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();

        if (!validate()) return;

        setIsSubmitting(true);
        try {
            const payload = {
                company_name: formData.company_name.trim(),
                role_title: formData.role_title.trim(),
                apply_url: formData.apply_url.trim() || undefined,
                stage: formData.stage,
                notes: formData.notes.trim() || undefined,
            };

            const res = await fetch('/api/applications', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });

            if (!res.ok) {
                const data = await res.json();
                throw new Error(data.error || 'Failed to create application');
            }

            // Reset form
            setFormData({
                company_name: '',
                role_title: '',
                apply_url: '',
                stage: 'saved',
                notes: '',
            });
            setErrors({});
            onCreated();
            onClose();
        } catch (err) {
            console.error('Failed to create application:', err);
            setErrors({ company_name: err instanceof Error ? err.message : 'Failed to create' });
        } finally {
            setIsSubmitting(false);
        }
    };

    const handleChange = (field: keyof FormData, value: string) => {
        setFormData({ ...formData, [field]: value });
        if (errors[field as keyof FormErrors]) {
            setErrors({ ...errors, [field]: undefined });
        }
    };

    return (
        <div className="fixed inset-0 z-50 overflow-y-auto">
            {/* Backdrop */}
            <div
                className="fixed inset-0 bg-black bg-opacity-50 transition-opacity"
                onClick={onClose}
            />

            {/* Modal */}
            <div className="flex min-h-full items-center justify-center p-4">
                <div className="relative bg-white rounded-lg shadow-xl w-full max-w-md">
                    {/* Header */}
                    <div className="flex items-center justify-between p-4 border-b">
                        <h2 className="text-lg font-semibold text-gray-900">
                            Add Application
                        </h2>
                        <button
                            onClick={onClose}
                            className="text-gray-400 hover:text-gray-600 text-xl leading-none"
                        >
                            &times;
                        </button>
                    </div>

                    {/* Form */}
                    <form onSubmit={handleSubmit} className="p-4 space-y-4">
                        {/* Company Name */}
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Company Name <span className="text-red-500">*</span>
                            </label>
                            <input
                                type="text"
                                value={formData.company_name}
                                onChange={(e) => handleChange('company_name', e.target.value)}
                                className={`w-full border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 ${
                                    errors.company_name ? 'border-red-500' : 'border-gray-300'
                                }`}
                                placeholder="e.g., Acme Corp"
                            />
                            {errors.company_name && (
                                <p className="mt-1 text-sm text-red-500">{errors.company_name}</p>
                            )}
                        </div>

                        {/* Role Title */}
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Role Title <span className="text-red-500">*</span>
                            </label>
                            <input
                                type="text"
                                value={formData.role_title}
                                onChange={(e) => handleChange('role_title', e.target.value)}
                                className={`w-full border rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 ${
                                    errors.role_title ? 'border-red-500' : 'border-gray-300'
                                }`}
                                placeholder="e.g., Senior Product Manager"
                            />
                            {errors.role_title && (
                                <p className="mt-1 text-sm text-red-500">{errors.role_title}</p>
                            )}
                        </div>

                        {/* Apply URL */}
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Apply URL
                            </label>
                            <input
                                type="url"
                                value={formData.apply_url}
                                onChange={(e) => handleChange('apply_url', e.target.value)}
                                className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                                placeholder="https://..."
                            />
                        </div>

                        {/* Stage */}
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Initial Stage
                            </label>
                            <select
                                value={formData.stage}
                                onChange={(e) => handleChange('stage', e.target.value)}
                                className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 bg-white"
                            >
                                {ACTIVE_STAGES.map((stage) => (
                                    <option key={stage} value={stage}>
                                        {STAGE_LABELS[stage]}
                                    </option>
                                ))}
                            </select>
                        </div>

                        {/* Notes */}
                        <div>
                            <label className="block text-sm font-medium text-gray-700 mb-1">
                                Notes
                            </label>
                            <textarea
                                value={formData.notes}
                                onChange={(e) => handleChange('notes', e.target.value)}
                                rows={3}
                                className="w-full border border-gray-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 resize-none"
                                placeholder="Add any initial notes..."
                            />
                        </div>

                        {/* Actions */}
                        <div className="flex justify-end gap-3 pt-2">
                            <button
                                type="button"
                                onClick={onClose}
                                className="px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 rounded-md"
                            >
                                Cancel
                            </button>
                            <button
                                type="submit"
                                disabled={isSubmitting}
                                className="px-4 py-2 text-sm bg-blue-600 text-white rounded-md hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed"
                            >
                                {isSubmitting ? 'Adding...' : 'Add Application'}
                            </button>
                        </div>
                    </form>
                </div>
            </div>
        </div>
    );
}
