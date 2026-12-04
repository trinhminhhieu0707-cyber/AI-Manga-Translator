import React from 'react';
import { useUiStore } from '@/stores/uiStore';
import { ConfirmDialog } from './ConfirmDialog';

export const ConfirmModal: React.FC = () => {
  const { confirmModal, closeConfirmModal } = useUiStore();

  return (
    <ConfirmDialog
      isOpen={Boolean(confirmModal?.isOpen)}
      onCancel={closeConfirmModal}
      onConfirm={() => {
        confirmModal?.onConfirm();
        closeConfirmModal();
      }}
      title={confirmModal?.title || ''}
      description={confirmModal?.message}
      confirmLabel={confirmModal?.confirmLabel || 'Xác nhận xóa'}
      cancelLabel="Hủy bỏ"
      tone={confirmModal?.variant === 'primary' ? 'default' : 'danger'}
      testId="global-confirm-dialog"
    />
  );
};
