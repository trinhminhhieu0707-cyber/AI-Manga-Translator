import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleDot,
  Download,
  Eraser,
  Languages,
  Link2,
  Loader2,
  MoreHorizontal,
  RefreshCw,
  Sparkles,
  Undo2,
  X,
} from 'lucide-react';
import { PageItem, SaveStatus } from '@/types';
import { RightPanelTab } from '@/stores/uiStore';

interface WorkspaceTopBarProps {
  currentPage: PageItem;
  currentIndex: number;
  totalPages: number;
  lowRes: boolean;
  lowResWarning: string | null;
  saveStatus: SaveStatus;
  saveError: string | null;
  totalBubblesCount: number;
  hasInpainted: boolean;
  isDetectRunning: boolean;
  isInpaintRunning: boolean;
  brokenSpeechCount?: number;
  isAttachBubblesPending?: boolean;
  onAttachPageBubbles?: () => void;
  onPrevPage: () => void;
  onNextPage: () => void;
  onOpenDetectModal: () => void;
  onOpenInpaintModal: (force: boolean) => void;
  onOpenRestoreDialog: () => void;
  onExportPageJson: () => void;
  onSelectRightTab: (tab: RightPanelTab) => void;
  onClose: () => void;
}

export const WorkspaceTopBar: React.FC<WorkspaceTopBarProps> = ({
  currentPage,
  currentIndex,
  totalPages,
  lowRes,
  lowResWarning,
  saveStatus,
  saveError,
  totalBubblesCount,
  hasInpainted,
  isDetectRunning,
  isInpaintRunning,
  brokenSpeechCount = 0,
  isAttachBubblesPending = false,
  onAttachPageBubbles,
  onPrevPage,
  onNextPage,
  onOpenDetectModal,
  onOpenInpaintModal,
  onOpenRestoreDialog,
  onExportPageJson,
  onSelectRightTab,
  onClose,
}) => {
  const [moreOpen, setMoreOpen] = useState(false);
  const moreRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!moreOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (moreRef.current && !moreRef.current.contains(e.target as Node)) {
        setMoreOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMoreOpen(false);
      }
    };
    window.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleEsc);
    return () => {
      window.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleEsc);
    };
  }, [moreOpen]);

  const detectDone = totalBubblesCount > 0;
  const inpaintDone = hasInpainted;

  // Single primary action depending strictly on the next uncompleted step
  // Note: when inpaint is invalidated, the ONLY rerun button sits inside the invalidated banner.
  let primaryBtn: {
    label: string;
    toneClass: string;
    disabled: boolean;
    icon: React.ReactNode;
    onClick: () => void;
  };

  if (!detectDone) {
    primaryBtn = {
      label: 'Nhận diện chữ',
      toneClass: 'bg-accent-yellow text-ink',
      disabled: isDetectRunning,
      icon: <Sparkles className="w-3.5 h-3.5" />,
      onClick: onOpenDetectModal,
    };
  } else if (!hasInpainted) {
    primaryBtn = {
      label: 'Xóa chữ',
      toneClass: 'bg-primary text-white',
      disabled: isInpaintRunning,
      icon: <Eraser className="w-3.5 h-3.5" />,
      onClick: () => onOpenInpaintModal(false),
    };
  } else {
    primaryBtn = {
      label: 'Dịch (Sắp có)',
      toneClass: 'bg-accent-blue text-white',
      disabled: false,
      icon: <Languages className="w-3.5 h-3.5" />,
      onClick: () => onSelectRightTab('translate'),
    };
  }

  // Stepper shows at most one compact status icon per step (no repeated text or % numbers)
  const steps = [
    {
      id: 'detect',
      label: 'Nhận diện chữ',
      state: isDetectRunning ? 'running' : detectDone ? 'done' : 'pending',
      tooltip: isDetectRunning
        ? 'Đang nhận diện chữ...'
        : detectDone
        ? `Đã nhận diện xong (${totalBubblesCount} vùng). Nhấn để chạy lại.`
        : 'Chưa nhận diện chữ. Nhấn để bắt đầu.',
      onClick: () => {
        if (!isDetectRunning) onOpenDetectModal();
      },
    },
    {
      id: 'inpaint',
      label: 'Xóa chữ',
      state: isInpaintRunning ? 'running' : inpaintDone ? 'done' : 'pending',
      tooltip: isInpaintRunning
        ? 'Đang xóa chữ...'
        : inpaintDone
        ? 'Đã có ảnh xóa chữ. Nhấn để chạy lại.'
        : 'Chưa xóa chữ. Nhấn để thực hiện.',
      onClick: () => {
        if (!isInpaintRunning && detectDone) {
          onOpenInpaintModal(Boolean(hasInpainted));
        }
      },
    },
    {
      id: 'translate',
      label: 'Dịch',
      state: 'pending' as const,
      tooltip: 'Dịch thuật ngữ cảnh (Sắp có)',
      onClick: () => onSelectRightTab('translate'),
    },
    {
      id: 'typeset',
      label: 'Chèn chữ',
      state: 'pending' as const,
      tooltip: 'Căn chỉnh và chèn chữ dịch (Sắp có)',
      onClick: () => onSelectRightTab('style'),
    },
    {
      id: 'export',
      label: 'Xuất',
      state: 'pending' as const,
      tooltip: 'Xuất dữ liệu trang',
      onClick: onExportPageJson,
    },
  ];

  return (
    <header
      data-testid="workspace-top-bar"
      className="h-12 border-b-2 border-ink px-3 flex items-center justify-between gap-2 bg-surface overflow-x-auto overflow-y-visible shrink-0"
    >
      {/* Left: Page Nav & Compact Status Chips */}
      <div className="flex items-center gap-1.5 shrink-0">
        <div className="flex items-center border-2 border-ink rounded bg-paper shadow-hard-xs">
          <button
            type="button"
            onClick={onPrevPage}
            disabled={currentIndex <= 0}
            className="p-1 text-ink hover:bg-surface disabled:opacity-30 transition"
            title="Trang trước"
            aria-label="Trang trước"
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
          <span
            className="px-2 text-xs font-display font-extrabold text-ink whitespace-nowrap"
            title={`Kích thước ảnh gốc: ${currentPage.width} × ${currentPage.height}`}
          >
            Trang {currentPage.page_number} / {totalPages}
          </span>
          <button
            type="button"
            onClick={onNextPage}
            disabled={currentIndex >= totalPages - 1}
            className="p-1 text-ink hover:bg-surface disabled:opacity-30 transition"
            title="Trang sau"
            aria-label="Trang sau"
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>

        {lowRes && (
          <span
            data-testid="low-resolution-chip"
            className="badge-manga bg-amber-100 border-amber-500 text-amber-900 text-[10px] whitespace-nowrap"
            title={
              lowResWarning ||
              'Độ phân giải ảnh thấp, độ chính xác nhận diện có thể giảm'
            }
          >
            <AlertTriangle className="w-3 h-3 text-amber-600 shrink-0" />
            <span>Độ phân giải thấp</span>
          </span>
        )}

        {/* Single primary Save Status Chip */}
        {saveStatus !== 'idle' && (
          <span
            data-testid="global-save-status"
            className={`badge-manga text-[10px] whitespace-nowrap ${
              saveStatus === 'saving'
                ? 'bg-blue-100 border-blue-500 text-blue-900'
                : saveStatus === 'dirty'
                ? 'bg-amber-100 border-amber-500 text-amber-900'
                : saveStatus === 'error'
                ? 'bg-red-100 border-red-500 text-red-900'
                : 'bg-green-100 border-green-500 text-green-900'
            }`}
            title={saveError || undefined}
          >
            {saveStatus === 'saving' && (
              <>
                <Loader2 className="w-3 h-3 animate-spin" />
                <span>Đang lưu...</span>
              </>
            )}
            {saveStatus === 'dirty' && <span>Chờ lưu...</span>}
            {saveStatus === 'saved' && (
              <>
                <Check className="w-3 h-3" />
                <span>Đã lưu</span>
              </>
            )}
            {saveStatus === 'error' && (
              <>
                <AlertTriangle className="w-3 h-3" />
                <span>Lỗi lưu</span>
              </>
            )}
          </span>
        )}
      </div>

      {/* Center: Compact Pipeline Stepper */}
      <nav
        data-testid="workspace-stepper"
        aria-label="Tiến trình xử lý trang"
        className="flex items-center gap-1 shrink-0 text-[11px]"
      >
        {steps.map((step, idx) => {
          const toneClass =
            step.state === 'running'
              ? 'bg-accent-blue text-white border-ink'
              : step.state === 'done'
              ? 'bg-accent-green/25 text-ink border-ink'
              : 'bg-paper text-ink-soft border-ink/30 hover:border-ink hover:text-ink';
          return (
            <React.Fragment key={step.id}>
              {idx > 0 && <span className="text-ink-soft font-bold">·</span>}
              <button
                type="button"
                onClick={step.onClick}
                title={step.tooltip}
                className={`px-2 py-0.5 rounded border font-bold flex items-center gap-1 whitespace-nowrap transition ${toneClass}`}
              >
                {step.state === 'running' ? (
                  <Loader2 className="w-3 h-3 animate-spin shrink-0" />
                ) : step.state === 'done' ? (
                  <Check className="w-3 h-3 text-green-700 shrink-0" />
                ) : (
                  <CircleDot className="w-3 h-3 opacity-60 shrink-0" />
                )}
                <span>{step.label}</span>
              </button>
            </React.Fragment>
          );
        })}
      </nav>

      {/* Right: Single Primary Action + More (...) Menu + Close */}
      <div className="flex items-center gap-1.5 shrink-0">
        <button
          type="button"
          data-testid="workspace-primary-action"
          disabled={primaryBtn.disabled}
          onClick={primaryBtn.onClick}
          className={`btn-manga text-xs py-1 px-3 flex items-center gap-1.5 whitespace-nowrap shadow-hard-xs ${primaryBtn.toneClass}`}
        >
          {primaryBtn.icon}
          <span>{primaryBtn.label}</span>
        </button>

        <div className="relative" ref={moreRef}>
          <button
            type="button"
            data-testid="workspace-more-menu-btn"
            aria-haspopup="menu"
            aria-expanded={moreOpen}
            onClick={() => setMoreOpen((v) => !v)}
            className="btn-manga bg-paper text-ink p-1.5"
            title="Thao tác khác"
            aria-label="Thao tác khác"
          >
            <MoreHorizontal className="w-4 h-4" />
          </button>

          {moreOpen && (
            <div
              role="menu"
              data-testid="workspace-more-menu"
              className="fixed right-3 top-12 z-50 w-56 rounded-md border-2 border-ink bg-surface shadow-hard-md py-1 text-xs font-bold"
            >
              <button
                type="button"
                role="menuitem"
                disabled={isDetectRunning}
                onClick={() => {
                  setMoreOpen(false);
                  onOpenDetectModal();
                }}
                className="w-full px-3 py-2 text-left hover:bg-paper flex items-center gap-2 disabled:opacity-40"
              >
                <RefreshCw className="w-3.5 h-3.5 text-ink-soft" />
                <span>Nhận diện lại chữ</span>
              </button>

              <button
                type="button"
                role="menuitem"
                disabled={isInpaintRunning || totalBubblesCount === 0}
                onClick={() => {
                  setMoreOpen(false);
                  onOpenInpaintModal(true);
                }}
                className="w-full px-3 py-2 text-left hover:bg-paper flex items-center gap-2 disabled:opacity-40"
              >
                <Eraser className="w-3.5 h-3.5 text-primary" />
                <span>Chạy lại Xóa chữ</span>
              </button>

              {onAttachPageBubbles && (
                <button
                  type="button"
                  role="menuitem"
                  data-testid="menu-attach-page-bubbles"
                  disabled={isAttachBubblesPending || brokenSpeechCount === 0}
                  onClick={() => {
                    setMoreOpen(false);
                    onAttachPageBubbles();
                  }}
                  className="w-full px-3 py-2 text-left hover:bg-paper flex items-center gap-2 disabled:opacity-40"
                >
                  <Link2 className="w-3.5 h-3.5 text-amber-700" />
                  <span>
                    Gắn lại bóng thoại{brokenSpeechCount > 0 ? ` (${brokenSpeechCount})` : ''}
                  </span>
                </button>
              )}

              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setMoreOpen(false);
                  onExportPageJson();
                }}
                className="w-full px-3 py-2 text-left hover:bg-paper flex items-center gap-2"
              >
                <Download className="w-3.5 h-3.5 text-ink-soft" />
                <span>Xuất dữ liệu trang</span>
              </button>

              <div className="my-1 border-t border-ink/15" />

              <button
                type="button"
                role="menuitem"
                disabled={!hasInpainted}
                onClick={() => {
                  setMoreOpen(false);
                  onOpenRestoreDialog();
                }}
                className="w-full px-3 py-2 text-left hover:bg-red-50 text-danger flex items-center gap-2 disabled:opacity-40"
              >
                <Undo2 className="w-3.5 h-3.5" />
                <span>Khôi phục ảnh gốc</span>
              </button>
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={onClose}
          className="btn-manga bg-surface text-ink p-1.5"
          title="Đóng (Esc)"
          aria-label="Đóng"
        >
          <X className="w-4 h-4" />
        </button>
      </div>
    </header>
  );
};
