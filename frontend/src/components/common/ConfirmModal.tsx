import React, { useEffect } from 'react';
import { AlertCircle, X } from 'lucide-react';
import { useUiStore } from '@/stores/uiStore';

export const ConfirmModal: React.FC = () => {
  const { confirmModal, closeConfirmModal } = useUiStore();

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && confirmModal?.isOpen) {
        closeConfirmModal();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [confirmModal?.isOpen, closeConfirmModal]);

  if (!confirmModal?.isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/60 animate-in fade-in duration-100">
      <div className="w-full max-w-md bg-surface border-2 border-ink rounded-md p-6 shadow-hard-lg relative text-left">
        <button
          onClick={closeConfirmModal}
          className="absolute top-4 right-4 text-ink-soft hover:text-ink p-1 rounded border border-transparent hover:border-ink transition"
        >
          <X className="w-5 h-5" />
        </button>

        <div className="flex items-start space-x-4">
          <div className="w-10 h-10 rounded-md bg-danger/10 border-2 border-danger text-danger flex items-center justify-center flex-shrink-0 shadow-hard-xs">
            <AlertCircle className="w-5 h-5" />
          </div>
          <div className="flex-1">
            <h3 className="text-lg font-display font-extrabold text-ink">
              {confirmModal.title}
            </h3>
            <p className="mt-2 text-sm text-ink-soft leading-relaxed">
              {confirmModal.message}
            </p>
          </div>
        </div>

        <div className="mt-6 flex justify-end space-x-3">
          <button
            type="button"
            onClick={closeConfirmModal}
            className="btn-manga bg-surface text-ink px-4 py-2 text-sm"
          >
            Hủy bỏ
          </button>
          <button
            type="button"
            onClick={() => {
              confirmModal.onConfirm();
              closeConfirmModal();
            }}
            className="btn-manga bg-danger text-white px-4 py-2 text-sm"
          >
            Xác nhận xóa
          </button>
        </div>
      </div>
    </div>
  );
};
