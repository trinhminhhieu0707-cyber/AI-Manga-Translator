import React, { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { AlertCircle, AlertTriangle, HelpCircle, X } from 'lucide-react';

export type ConfirmDialogTone = 'default' | 'warning' | 'danger';

export interface ConfirmDialogProps {
  isOpen: boolean;
  onCancel: () => void;
  onConfirm: () => void;
  title: string;
  description?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: ConfirmDialogTone;
  isPending?: boolean;
  disableConfirm?: boolean;
  /** True when children contain interactive choices/inputs (e.g. radio/checkbox/select): prevents focusing confirm or confirming on Enter. */
  hasChoices?: boolean;
  /** Explicitly block Enter key from triggering confirm regardless of tone/choices. */
  disableEnterConfirm?: boolean;
  maxWidthClass?: string;
  testId?: string;
  children?: React.ReactNode;
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const CHOICE_FOCUSABLE_SELECTOR =
  'input:not([disabled]), select:not([disabled]), textarea:not([disabled])';

export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  isOpen,
  onCancel,
  onConfirm,
  title,
  description,
  confirmLabel = 'Xác nhận',
  cancelLabel = 'Hủy',
  tone = 'default',
  isPending = false,
  disableConfirm = false,
  hasChoices = false,
  disableEnterConfirm = false,
  maxWidthClass = 'max-w-md',
  testId = 'confirm-dialog',
  children,
}) => {
  const titleId = useId();
  const descId = useId();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const cancelBtnRef = useRef<HTMLButtonElement | null>(null);
  const confirmBtnRef = useRef<HTMLButtonElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  const onCancelRef = useRef(onCancel);
  onCancelRef.current = onCancel;
  const onConfirmRef = useRef(onConfirm);
  onConfirmRef.current = onConfirm;
  const toneRef = useRef(tone);
  toneRef.current = tone;
  const hasChoicesRef = useRef(hasChoices);
  hasChoicesRef.current = hasChoices;

  // Save previous active focus, set safe initial focus on open, and restore on close.
  // Depends only on [isOpen] so dynamic tone switches (e.g. selecting "Làm mới toàn bộ") never steal focus.
  useEffect(() => {
    if (!isOpen) return;
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    const raf = window.requestAnimationFrame(() => {
      if (toneRef.current === 'danger' || toneRef.current === 'warning') {
        cancelBtnRef.current?.focus();
        return;
      }
      if (hasChoicesRef.current) {
        const firstChoice = bodyRef.current?.querySelector<HTMLElement>(
          CHOICE_FOCUSABLE_SELECTOR
        );
        if (firstChoice) {
          firstChoice.focus();
        } else {
          cancelBtnRef.current?.focus();
        }
        return;
      }
      if (confirmBtnRef.current && !confirmBtnRef.current.disabled) {
        confirmBtnRef.current.focus();
      } else {
        cancelBtnRef.current?.focus();
      }
    });

    return () => {
      window.cancelAnimationFrame(raf);
      const prev = previousFocusRef.current;
      if (prev && prev.isConnected) {
        prev.focus();
      }
      previousFocusRef.current = null;
    };
  }, [isOpen]);

  // Keyboard handling (Esc to cancel, Enter safety guard, strict Tab focus trap) in capture phase
  useEffect(() => {
    if (!isOpen) return;

    const blockEnterConfirm =
      disableEnterConfirm ||
      hasChoices ||
      tone === 'danger' ||
      tone === 'warning';

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        if (!isPending) {
          onCancelRef.current();
        }
        return;
      }

      if (e.key === 'Tab') {
        const container = dialogRef.current;
        if (!container) return;
        const focusables = Array.from(
          container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
        ).filter((el) => {
          if (el.hasAttribute('hidden') || el.closest('[hidden]')) return false;
          const style = window.getComputedStyle(el);
          return style.display !== 'none' && style.visibility !== 'hidden';
        });
        if (focusables.length === 0) return;

        const first = focusables[0]!;
        const last = focusables[focusables.length - 1]!;
        const active = document.activeElement as HTMLElement | null;

        if (!active || !container.contains(active)) {
          e.preventDefault();
          e.stopPropagation();
          (e.shiftKey ? last : first).focus();
          return;
        }

        if (e.shiftKey && active === first) {
          e.preventDefault();
          e.stopPropagation();
          last.focus();
        } else if (!e.shiftKey && active === last) {
          e.preventDefault();
          e.stopPropagation();
          first.focus();
        }
        return;
      }

      if (e.key === 'Enter') {
        const active = document.activeElement as HTMLElement | null;
        if (
          active &&
          (active.tagName === 'TEXTAREA' || active.tagName === 'SELECT')
        ) {
          return;
        }
        if (active && active === cancelBtnRef.current) {
          e.preventDefault();
          e.stopPropagation();
          if (!isPending) onCancelRef.current();
          return;
        }
        if (blockEnterConfirm) {
          // Destructive dialogs and dialogs with choices MUST NOT confirm via Enter; require explicit click.
          e.preventDefault();
          e.stopPropagation();
          return;
        }
        if (
          active &&
          active.tagName === 'BUTTON' &&
          active !== confirmBtnRef.current
        ) {
          return;
        }
        if (!isPending && !disableConfirm) {
          e.preventDefault();
          e.stopPropagation();
          onConfirmRef.current();
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown, true);
    return () => window.removeEventListener('keydown', handleKeyDown, true);
  }, [isOpen, tone, isPending, disableConfirm, hasChoices, disableEnterConfirm]);

  if (!isOpen) return null;

  const iconBoxClass =
    tone === 'danger'
      ? 'bg-danger/10 border-danger text-danger'
      : tone === 'warning'
      ? 'bg-amber-100 border-amber-600 text-amber-800'
      : 'bg-accent-yellow/30 border-ink text-ink';

  const confirmBtnClass =
    tone === 'danger'
      ? 'bg-danger hover:bg-danger-hover text-white'
      : tone === 'warning'
      ? 'bg-primary hover:bg-primary-hover text-white'
      : 'bg-accent-yellow hover:bg-amber-300 text-ink';

  const content = (
    <div
      data-testid={`${testId}-backdrop`}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && !isPending) {
          onCancel();
        }
      }}
      className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-ink/60"
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descId : undefined}
        data-testid={testId}
        className={`w-full ${maxWidthClass} max-h-[90vh] overflow-y-auto bg-surface border-2 border-ink rounded-md p-5 shadow-hard-lg relative text-left space-y-4`}
      >
        <button
          type="button"
          onClick={onCancel}
          disabled={isPending}
          aria-label="Đóng hộp thoại"
          className="absolute top-3.5 right-3.5 text-ink-soft hover:text-ink p-1 rounded border border-transparent hover:border-ink transition disabled:opacity-40"
        >
          <X className="w-4 h-4" />
        </button>

        <div className="flex items-start gap-3.5 pr-6">
          <div
            className={`w-9 h-9 rounded border-2 flex items-center justify-center flex-shrink-0 shadow-hard-xs ${iconBoxClass}`}
          >
            {tone === 'danger' ? (
              <AlertCircle className="w-5 h-5" />
            ) : tone === 'warning' ? (
              <AlertTriangle className="w-5 h-5" />
            ) : (
              <HelpCircle className="w-5 h-5" />
            )}
          </div>
          <div className="flex-1 min-w-0">
            <h3
              id={titleId}
              className="text-base font-display font-extrabold text-ink leading-snug"
            >
              {title}
            </h3>
            {description && (
              <p
                id={descId}
                className="mt-1.5 text-xs text-ink-soft leading-relaxed"
              >
                {description}
              </p>
            )}
          </div>
        </div>

        {children && (
          <div ref={bodyRef} className="space-y-3">
            {children}
          </div>
        )}

        <div className="pt-3 border-t-2 border-ink/20 flex items-center justify-end gap-2.5">
          <button
            ref={cancelBtnRef}
            type="button"
            onClick={onCancel}
            disabled={isPending}
            className="btn-manga bg-paper text-ink px-4 py-1.5 text-xs"
          >
            {cancelLabel}
          </button>
          <button
            ref={confirmBtnRef}
            type="button"
            onClick={onConfirm}
            disabled={isPending || disableConfirm}
            className={`btn-manga px-4 py-1.5 text-xs ${confirmBtnClass}`}
          >
            {isPending ? 'Đang xử lý...' : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );

  return createPortal(content, document.body);
};
