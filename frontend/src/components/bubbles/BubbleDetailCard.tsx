import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Eraser,
  Eye,
  EyeOff,
  Link2,
  RotateCw,
  Save,
  Trash2,
  Undo2,
  Unlink,
} from 'lucide-react';
import {
  Bubble,
  BubbleInpaintResult,
  BubbleType,
  InpaintMethod,
  Orientation,
  PageBubblesResponse,
} from '@/types';
import {
  useAttachBubbleFrame,
  useDeleteBubble,
  useDetachBubbleFrame,
  useRerunBubbleOcr,
  useUpdateBubble,
  useUpdateBubbleOcr,
} from '@/hooks/useBubbles';
import { useUiStore } from '@/stores/uiStore';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import {
  BUBBLE_TYPE_OPTIONS,
  INPAINT_METHOD_OPTIONS,
  REGION_CLASS_LABELS,
  REVIEW_REASON_FRIENDLY_LABELS,
  formatRiskReasonsFriendly,
  getInpaintMethodLabel,
} from '@/utils/bubbleLabels';

interface BubbleDetailCardProps {
  bubble: Bubble;
  pageId: string;
  pageData?: PageBubblesResponse;
  inpaintResult?: BubbleInpaintResult;
  inpaintInvalidated?: boolean;
  onRerunInpaint?: (
    bubbleId: string,
    opts: { method: InpaintMethod; dilate_px: number; allow_high_risk?: boolean }
  ) => void;
  isInpaintPending?: boolean;
  onRestoreBubbleInpaint?: (bubbleId: string) => void;
  isRestoreBubblePending?: boolean;
  onAttachBubbleFrame?: (bubbleId: string) => void;
  isAttachBubblePending?: boolean;
  onJumpToOrder?: (bubbleId: string, desiredOrder: number) => void;
}

const ORIENTATIONS: { value: Orientation; label: string }[] = [
  { value: 'vertical', label: 'Dọc' },
  { value: 'horizontal', label: 'Ngang' },
  { value: 'unknown', label: 'Chưa rõ' },
];

export const BubbleDetailCard: React.FC<BubbleDetailCardProps> = ({
  bubble,
  pageId,
  pageData,
  inpaintResult,
  inpaintInvalidated = false,
  onRerunInpaint,
  isInpaintPending = false,
  onRestoreBubbleInpaint,
  isRestoreBubblePending = false,
  onAttachBubbleFrame,
  isAttachBubblePending = false,
  onJumpToOrder,
}) => {
  const updateBubble = useUpdateBubble(pageId);
  const updateOcr = useUpdateBubbleOcr(pageId);
  const rerunOcr = useRerunBubbleOcr(pageId);
  const deleteBubble = useDeleteBubble(pageId);
  const detachBubbleFrame = useDetachBubbleFrame(pageId);
  const attachBubbleFrame = useAttachBubbleFrame(pageId);
  const [frameLinkError, setFrameLinkError] = useState<string | null>(null);
  const { saveStatus, saveError, setSaveState, setFlushPendingSave } = useUiStore();

  const serverText = bubble.current_ocr?.source_text ?? '';
  const serverOrient = (bubble.current_ocr?.orientation as Orientation) || 'unknown';

  const [draftText, setDraftText] = useState(serverText);
  const [draftOrientation, setDraftOrientation] = useState<Orientation>(serverOrient);
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [confirmRiskyRerunOpen, setConfirmRiskyRerunOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [rerunMethod, setRerunMethod] = useState<InpaintMethod>('auto');
  const [rerunDilate, setRerunDilate] = useState<number>(inpaintResult?.dilate_px ?? 4);

  useEffect(() => {
    setRerunDilate(inpaintResult?.dilate_px ?? 4);
  }, [bubble.id, inpaintResult?.dilate_px]);

  const [editingOrder, setEditingOrder] = useState(false);
  const [orderInput, setOrderInput] = useState(String(bubble.reading_order));

  const syncKey = `${bubble.id}::${serverText}::${serverOrient}`;
  const lastSyncedKeyRef = useRef<string>(syncKey);
  useEffect(() => {
    if (lastSyncedKeyRef.current !== syncKey) {
      lastSyncedKeyRef.current = syncKey;
      setDraftText(serverText);
      setDraftOrientation(serverOrient);
      setConfirmDeleteOpen(false);
      setMoreOpen(false);
      setFrameLinkError(null);
    }
  }, [syncKey, serverText, serverOrient]);

  useEffect(() => {
    setOrderInput(String(bubble.reading_order));
    setEditingOrder(false);
  }, [bubble.id, bubble.reading_order]);

  const isTextDirty =
    lastSyncedKeyRef.current === syncKey &&
    (draftText !== serverText || draftOrientation !== serverOrient);

  const latestDraftRef = useRef({ text: draftText, orient: draftOrientation });
  latestDraftRef.current = { text: draftText, orient: draftOrientation };

  const updateOcrMutateAsyncRef = useRef(updateOcr.mutateAsync);
  updateOcrMutateAsyncRef.current = updateOcr.mutateAsync;

  const commitOcrSave = React.useCallback(
    async (textToSave: string, orientationToSave: Orientation): Promise<boolean> => {
      if (textToSave === serverText && orientationToSave === serverOrient) {
        return true;
      }
      try {
        await updateOcrMutateAsyncRef.current({
          bubbleId: bubble.id,
          data: {
            source_text: textToSave,
            orientation: orientationToSave,
          },
        });
        return true;
      } catch {
        return false;
      }
    },
    [bubble.id, serverText, serverOrient]
  );

  useEffect(() => {
    if (!isTextDirty) {
      setFlushPendingSave(null);
      return;
    }
    setFlushPendingSave(() =>
      commitOcrSave(latestDraftRef.current.text, latestDraftRef.current.orient)
    );
    return () => setFlushPendingSave(null);
  }, [isTextDirty, commitOcrSave, setFlushPendingSave]);

  useEffect(() => {
    if (!isTextDirty) return;
    const timer = setTimeout(() => {
      void commitOcrSave(draftText, draftOrientation);
    }, 650);
    return () => clearTimeout(timer);
  }, [draftText, draftOrientation, isTextDirty, commitOcrSave]);

  const handleRevertDraft = () => {
    setDraftText(serverText);
    setDraftOrientation(serverOrient);
    setSaveState('idle', null);
  };

  const handleToggleIgnored = () => {
    updateBubble.mutate({
      bubbleId: bubble.id,
      data: { is_ignored: !bubble.is_ignored },
    });
  };

  const handleCommitOrder = () => {
    const parsed = Number.parseInt(orderInput, 10);
    setEditingOrder(false);
    if (!Number.isFinite(parsed) || parsed === bubble.reading_order) {
      setOrderInput(String(bubble.reading_order));
      return;
    }
    if (onJumpToOrder) {
      onJumpToOrder(bubble.id, parsed);
    } else {
      updateBubble.mutate({
        bubbleId: bubble.id,
        data: { reading_order: Math.max(1, parsed), order_locked: true },
      });
    }
  };

  const [x1, y1, x2, y2] = bubble.geometry.bbox;
  const bw = Math.round(x2 - x1);
  const bh = Math.round(y2 - y1);
  const curOcr = bubble.current_ocr;
  const totalCount = pageData?.total_count ?? pageData?.bubbles?.length ?? 1;

  const trimRatio = inpaintResult?.ring_trimmed_ratio ?? 0;
  const trimPctText = `${(trimRatio * 100).toFixed(1)}%`;
  const nearTrimThreshold = trimRatio >= 0.4;
  const rawTooltip =
    inpaintResult?.raw_ring_std !== undefined &&
    inpaintResult?.raw_dominant_ratio !== undefined
      ? ` Thô trước lọc: raw_std=${inpaintResult.raw_ring_std.toFixed(2)}, raw_dom=${(
          inpaintResult.raw_dominant_ratio * 100
        ).toFixed(1)}%.`
      : '';

  return (
    <div
      data-testid={`bubble-detail-${bubble.id}`}
      className="p-3 bg-surface border-t-2 border-ink/30 space-y-2.5 text-ink"
      onClick={(e) => e.stopPropagation()}
    >
      {/* Compact Header: Friendly Reading Order ("Câu thứ N") */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 flex-wrap">
          {editingOrder ? (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleCommitOrder();
              }}
              className="flex items-center gap-1"
            >
              <input
                type="number"
                min={1}
                max={totalCount}
                value={orderInput}
                onChange={(e) => setOrderInput(e.target.value)}
                onBlur={handleCommitOrder}
                autoFocus
                aria-label="Số thứ tự đọc"
                className="w-14 px-1.5 py-0.5 text-xs font-extrabold border-2 border-ink rounded bg-paper"
              />
            </form>
          ) : (
            <button
              type="button"
              onClick={() => setEditingOrder(true)}
              className="badge-manga bg-accent-yellow text-ink text-xs font-extrabold px-2 py-0.5 hover:bg-amber-300 cursor-pointer"
              title="Nhấp để đổi nhanh thứ tự đọc"
            >
              Câu thứ {bubble.reading_order}
            </button>
          )}
          {bubble.is_punctuation_only && (
            <span
              data-testid="detail-punct-only-badge"
              title="Nội dung chỉ gồm dấu câu hoặc ký hiệu; không tính vào Cần xem lại chữ"
              className="text-[10px] font-bold px-1.5 py-0.5 rounded border border-slate-500 bg-slate-100 text-slate-900"
            >
              Chỉ có dấu câu
            </span>
          )}
          {bubble.status === 'reviewed' && !bubble.ocr_invalidated && (
            <span
              data-testid="detail-reviewed-badge"
              title="Trạng thái: Bạn đã đánh dấu đã xem vùng này (chỉ ẩn nhắc xem lại, không khẳng định chữ đã đúng)"
              className="text-[10px] font-semibold px-2 py-0.5 rounded-full border border-emerald-500/60 bg-emerald-50 text-emerald-800 inline-flex items-center gap-0.5 select-none"
            >
              <Check className="w-2.5 h-2.5" />
              <span>Đã xem</span>
            </span>
          )}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {!bubble.is_ignored && !bubble.ocr_invalidated && bubble.status !== 'reviewed' && (
            <button
              type="button"
              data-testid="detail-header-mark-reviewed-btn"
              disabled={updateBubble.isPending}
              onClick={() =>
                updateBubble.mutate({
                  bubbleId: bubble.id,
                  data: { status: 'reviewed' },
                })
              }
              className="px-2 py-0.5 rounded border border-ink bg-surface hover:bg-accent-yellow/40 text-ink shadow-hard-xs text-[11px] font-bold flex items-center gap-1 cursor-pointer transition"
              title="Đánh dấu đã xem vùng này để ẩn nhắc xem lại"
            >
              <span>Đánh dấu đã xem</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => rerunOcr.mutate(bubble.id)}
            disabled={rerunOcr.isPending}
            className="px-2 py-0.5 rounded border border-ink bg-paper hover:bg-surface text-[11px] font-bold flex items-center gap-1"
            title="Chạy tự động đọc lại chữ cho vùng này"
          >
            <RotateCw className={`w-3 h-3 ${rerunOcr.isPending ? 'animate-spin' : ''}`} />
            <span>Đọc lại chữ</span>
          </button>
        </div>
      </div>

      {/* Default View 1: Original Text + Inline Error Alert ONLY when save failed */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs gap-2">
          <span className="font-display font-extrabold text-ink">Chữ gốc</span>
          {saveStatus === 'error' && (
            <span
              role="alert"
              data-testid="ocr-inline-save-error"
              className="text-[11px] font-bold text-danger flex items-center gap-1"
              title={saveError || undefined}
            >
              <AlertTriangle className="w-3 h-3 shrink-0" />
              <span>{saveError || 'Lưu thất bại'}</span>
            </span>
          )}
        </div>

        <textarea
          aria-label="Chỉnh sửa chữ gốc"
          value={draftText}
          onChange={(e) => {
            const val = e.target.value;
            setDraftText(val);
            const dirty = val !== serverText || draftOrientation !== serverOrient;
            setSaveState(dirty ? 'dirty' : 'idle', null);
          }}
          onBlur={() => {
            if (isTextDirty) {
              void commitOcrSave(draftText, draftOrientation);
            }
          }}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
              e.preventDefault();
              void commitOcrSave(draftText, draftOrientation);
            } else if (e.key === 'Escape' && isTextDirty) {
              e.preventDefault();
              e.stopPropagation();
              handleRevertDraft();
            }
          }}
          rows={3}
          placeholder="Nhập hoặc sửa nội dung chữ gốc..."
          className="w-full p-2 rounded border-2 border-ink bg-paper font-sans text-sm leading-relaxed focus:outline-none focus:ring-2 focus:ring-ink resize-y"
        />

        {isTextDirty && (
          <div className="flex items-center justify-end gap-1.5">
            <button
              type="button"
              onClick={handleRevertDraft}
              className="btn-manga bg-paper text-ink text-[11px] px-2 py-0.5 flex items-center gap-1"
              title="Hoàn tác thay đổi chưa lưu (Esc)"
            >
              <Undo2 className="w-3 h-3" />
              <span>Hủy</span>
            </button>
            <button
              type="button"
              onClick={() => void commitOcrSave(draftText, draftOrientation)}
              className="btn-manga bg-accent-yellow text-ink text-[11px] px-2 py-0.5 flex items-center gap-1"
              title="Lưu ngay (Ctrl+Enter)"
            >
              <Save className="w-3 h-3" />
              <span>Lưu</span>
            </button>
          </div>
        )}
      </div>

      {/* Default View 2: Translation Placeholder Slot (M4) */}
      <div
        data-testid="translation-placeholder-box"
        className="p-2 rounded border border-ink/30 bg-paper/70 space-y-1 text-xs"
      >
        <div className="flex items-center justify-between">
          <span className="font-display font-extrabold text-ink-soft">Bản dịch</span>
          <span className="badge-manga bg-surface text-ink-soft text-[9px] px-1.5 py-0">
            Sắp có
          </span>
        </div>
        <p className="text-[11px] text-ink-soft italic">
          Chưa có bản dịch — tính năng dịch và chỉnh lời thoại sẽ bổ sung ở bước tiếp theo.
        </p>
      </div>

      {/* Collapsed "Thêm" Section (type, orientation, flags, manual tag, ignore, delete, inpaint rerun & technical) */}
      <div className="border-t border-ink/20 pt-2">
        <button
          type="button"
          data-testid="detail-more-toggle"
          aria-expanded={moreOpen}
          onClick={() => setMoreOpen((v) => !v)}
          className="w-full flex items-center justify-between px-2 py-1 rounded border border-ink/30 bg-paper hover:bg-surface text-xs font-bold text-ink transition"
        >
          <span className="flex items-center gap-1">
            {moreOpen ? (
              <ChevronDown className="w-3.5 h-3.5" />
            ) : (
              <ChevronRight className="w-3.5 h-3.5" />
            )}
            <span>Thêm</span>
          </span>
          <span className="text-[10px] text-ink-soft font-normal">
            Loại, hướng chữ, xóa chữ, thao tác khác
          </span>
        </button>

        {moreOpen && (
          <div
            data-testid="detail-more-panel"
            className="mt-2 p-2.5 rounded border border-ink/30 bg-paper space-y-2.5 text-xs"
          >
            {/* Type, Orientation, Manual badge */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <select
                  aria-label="Loại vùng chữ"
                  value={bubble.bubble_type}
                  onChange={(e) =>
                    updateBubble.mutate({
                      bubbleId: bubble.id,
                      data: { bubble_type: e.target.value as BubbleType },
                    })
                  }
                  className="text-xs font-bold px-2 py-0.5 border border-ink rounded bg-surface text-ink cursor-pointer"
                >
                  {BUBBLE_TYPE_OPTIONS.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>

                <div className="flex items-center rounded border border-ink overflow-hidden text-[11px] font-bold">
                  {ORIENTATIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => {
                        setDraftOrientation(opt.value);
                        void commitOcrSave(draftText, opt.value);
                      }}
                      className={`px-2 py-0.5 transition ${
                        draftOrientation === opt.value
                          ? 'bg-ink text-paper'
                          : 'bg-surface text-ink hover:bg-paper'
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>

                {bubble.is_manual && (
                  <span className="badge-manga bg-accent-blue text-white text-[10px]">
                    Do bạn thêm
                  </span>
                )}
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={handleToggleIgnored}
                  disabled={updateBubble.isPending}
                  className={`px-2 py-0.5 rounded border border-ink text-[11px] font-bold flex items-center gap-1 transition ${
                    bubble.is_ignored
                      ? 'bg-amber-100 text-ink hover:bg-amber-200'
                      : 'bg-surface text-ink hover:bg-paper'
                  }`}
                  title={
                    bubble.is_ignored
                      ? 'Khôi phục vùng này (phím K)'
                      : 'Bỏ qua vùng này khi xóa chữ và dịch (phím K)'
                  }
                >
                  {bubble.is_ignored ? (
                    <>
                      <Eye className="w-3 h-3 text-accent-green" />
                      <span>Khôi phục</span>
                    </>
                  ) : (
                    <>
                      <EyeOff className="w-3 h-3 text-ink-soft" />
                      <span>Bỏ qua</span>
                    </>
                  )}
                </button>

                <button
                  type="button"
                  onClick={() => setConfirmDeleteOpen(true)}
                  className="p-1 rounded border border-ink bg-surface text-danger hover:bg-red-50 transition"
                  title="Xóa khung vùng này (phím Delete)"
                  aria-label="Xóa khung"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            {/* OCR Invalidated / Review Flags */}
            {bubble.ocr_invalidated && (
              <div className="p-2 rounded border border-amber-500 bg-amber-50 text-amber-950 flex items-center justify-between gap-2">
                <span className="font-bold flex items-center gap-1">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                  <span>Khung đã thay đổi, chữ có thể sai.</span>
                </span>
                <button
                  type="button"
                  onClick={() => rerunOcr.mutate(bubble.id)}
                  disabled={rerunOcr.isPending}
                  className="px-2 py-0.5 rounded border border-ink bg-accent-yellow text-ink text-[11px] font-bold shrink-0"
                >
                  Đọc lại chữ
                </button>
              </div>
            )}

            {bubble.needs_review && bubble.review_reasons.length > 0 && (
              <div className="p-2 rounded border border-orange-400 bg-orange-50 text-orange-950 space-y-1.5">
                <div className="flex items-center justify-between font-bold text-orange-900">
                  <span className="flex items-center gap-1">
                    <AlertTriangle className="w-3.5 h-3.5 text-orange-600" />
                    Cần xem lại chữ ({bubble.review_reasons.length})
                  </span>
                  {!bubble.ocr_invalidated && (
                    <button
                      type="button"
                      data-testid="detail-mark-reviewed-btn"
                      onClick={() =>
                        updateBubble.mutate({
                          bubbleId: bubble.id,
                          data: { status: 'reviewed' },
                        })
                      }
                      className="text-[11px] px-2 py-0.5 rounded bg-surface border border-ink hover:bg-accent-yellow/40 text-ink font-bold shadow-hard-xs cursor-pointer transition"
                    >
                      Đánh dấu đã xem
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap gap-1">
                  {bubble.review_reasons.map((reason) => {
                    const meta = REVIEW_REASON_FRIENDLY_LABELS[reason] || {
                      label: reason,
                      desc: reason,
                    };
                    return (
                      <span
                        key={reason}
                        title={`${meta.desc} (${reason})`}
                        className="text-[11px] font-bold px-2 py-0.5 rounded bg-orange-200/80 border border-orange-400 text-orange-900"
                      >
                        {meta.label}
                      </span>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Per-bubble Inpaint Controls */}
            {(inpaintResult || (onRerunInpaint && !bubble.is_ignored)) && (() => {
              const lacksBubbleFrame =
                bubble.geometry.bubble_bbox === null ||
                (!bubble.geometry.bubble_bbox &&
                  (bubble.geometry.source_class === 'text_free' ||
                    bubble.geometry.source_class === 'text_bubble' ||
                    bubble.bubble_type === 'unknown'));
              const isComplexBg = inpaintResult?.region_class === 'complex_bg';
              const wasSkippedOrReverted = Boolean(
                inpaintResult?.skipped_for_risk || inpaintResult?.reverted_due_to_risk
              );
              const needsRiskConfirm = lacksBubbleFrame || isComplexBg || wasSkippedOrReverted;
              const friendlyRiskList = formatRiskReasonsFriendly(inpaintResult?.risk_reasons);
              const canUndoThisBubble = Boolean(
                onRestoreBubbleInpaint && inpaintResult?.inpainted && !inpaintResult?.undone
              );

              return (
              <div
                data-testid="detail-inpaint-section"
                className="p-2 rounded border border-ink/30 bg-surface space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 font-extrabold">
                    <Eraser className="w-3.5 h-3.5 text-primary shrink-0" />
                    <span>Xóa chữ</span>
                  </span>
                  {inpaintResult && (
                    <span
                      data-testid="detail-inpaint-status-badge"
                      title={`Phương pháp: ${getInpaintMethodLabel(
                        inpaintResult.method_used
                      )} · Nền: ${
                        REGION_CLASS_LABELS[inpaintResult.region_class] ||
                        inpaintResult.region_class
                      } · ring_trimmed_ratio=${trimPctText} (ngưỡng khởi điểm 50.0%${
                        inpaintResult.ellipse_applied ? ', thu elip' : ''
                      }).${rawTooltip}`}
                      className={`badge-manga text-[10px] cursor-help ${
                        inpaintInvalidated
                          ? 'bg-amber-100 border-amber-600 text-amber-950'
                          : inpaintResult.quality_flag === 'failed'
                          ? 'bg-red-100 border-red-600 text-red-950'
                          : inpaintResult.undone
                          ? 'bg-slate-100 border-ink/60 text-ink'
                          : inpaintResult.skipped_for_risk ||
                            inpaintResult.quality_flag === 'needs_review' ||
                            nearTrimThreshold
                          ? 'bg-orange-100 border-orange-600 text-orange-950'
                          : 'bg-emerald-100 border-emerald-600 text-emerald-950'
                      }`}
                    >
                      {inpaintInvalidated
                        ? 'Đã hết hiệu lực'
                        : inpaintResult.quality_flag === 'failed'
                        ? 'Thất bại'
                        : inpaintResult.undone
                        ? 'Đã hoàn tác'
                        : inpaintResult.skipped_for_risk
                        ? 'Chưa xóa vì có rủi ro'
                        : inpaintResult.quality_flag === 'needs_review'
                        ? 'Xóa chưa sạch'
                        : nearTrimThreshold
                        ? `Đã xóa (gần ngưỡng ${trimPctText})`
                        : 'Đã xóa sạch'}
                    </span>
                  )}
                </div>

                {inpaintInvalidated && inpaintResult && (
                  <div
                    data-testid="detail-inpaint-invalidated-notice"
                    className="p-2 rounded border border-amber-500 bg-amber-50 text-amber-950 text-[11px] flex items-start gap-1.5 font-bold"
                  >
                    <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0 mt-0.5" />
                    <span>
                      Kết quả xóa chữ trước đó đã hết hiệu lực do khung, nội dung hoặc thuật toán xử lý đã thay đổi — hãy chạy lại để cập nhật.
                    </span>
                  </div>
                )}

                {(bubble.bubble_type === 'speech' || bubble.bubble_type === 'narration') && (
                  <div
                    data-testid="detail-bubble-link-row"
                    className="flex flex-wrap items-center justify-between gap-1.5 pt-1 border-t border-ink/15 text-[11px]"
                  >
                    <span className="text-ink-soft font-bold">
                      {bubble.geometry.bubble_bbox
                        ? 'Đang gắn với viền bóng thoại'
                        : bubble.geometry.manual_no_bubble
                        ? 'Đã đánh dấu ngoài bóng thoại'
                        : 'Chưa gắn viền bóng thoại'}
                    </span>
                    {bubble.geometry.bubble_bbox ? (
                      <button
                        type="button"
                        data-testid="detail-detach-bubble-btn"
                        disabled={detachBubbleFrame.isPending}
                        onClick={() => {
                          setFrameLinkError(null);
                          detachBubbleFrame.mutate(bubble.id);
                        }}
                        className="px-2 py-0.5 rounded border border-ink bg-paper hover:bg-amber-100 text-ink font-bold flex items-center gap-1 disabled:opacity-50"
                      >
                        <Unlink className="w-3 h-3" />
                        <span>Không thuộc bóng thoại nào</span>
                      </button>
                    ) : (
                      <button
                        type="button"
                        data-testid="detail-attach-bubble-btn"
                        disabled={isAttachBubblePending || attachBubbleFrame.isPending}
                        onClick={() => {
                          setFrameLinkError(null);
                          if (onAttachBubbleFrame) {
                            onAttachBubbleFrame(bubble.id);
                            return;
                          }
                          attachBubbleFrame.mutate(bubble.id, {
                            onError: (err) => {
                              setFrameLinkError(
                                err instanceof Error
                                  ? err.message
                                  : 'Không tìm thấy bóng thoại phù hợp.'
                              );
                            },
                          });
                        }}
                        className="px-2 py-0.5 rounded border border-ink bg-amber-100 hover:bg-amber-200 text-amber-950 font-bold flex items-center gap-1 disabled:opacity-50"
                      >
                        <Link2 className="w-3 h-3" />
                        <span>Gắn lại bóng thoại</span>
                      </button>
                    )}
                    {frameLinkError && (
                      <div className="w-full text-[10px] font-bold text-danger">
                        {frameLinkError}
                      </div>
                    )}
                  </div>
                )}

                {(inpaintResult?.skipped_for_risk ||
                  inpaintResult?.reverted_due_to_risk ||
                  friendlyRiskList.length > 0) && (
                  <div
                    data-testid="detail-inpaint-risk-box"
                    className="p-2 rounded border border-amber-500 bg-amber-50 text-amber-950 text-[11px] space-y-1.5"
                  >
                    <div className="font-bold flex items-start gap-1.5 text-amber-900">
                      <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0 mt-0.5" />
                      <span>
                        {inpaintResult?.reverted_due_to_risk
                          ? 'Chưa xóa vì viền bong bóng có thể bị mất. Xem trước và xóa thử?'
                          : 'Vùng này được giữ lại vì có rủi ro'}
                      </span>
                    </div>
                    {friendlyRiskList.length > 0 ? (
                      <ul className="list-disc pl-4 space-y-0.5 text-[10px] text-amber-900">
                        {friendlyRiskList.map((txt, idx) => (
                          <li key={idx}>{txt}</li>
                        ))}
                      </ul>
                    ) : (
                      !inpaintResult?.reverted_due_to_risk && (
                        <p className="text-[10px] text-amber-900">
                          Giữ lại vì có nguy cơ chạm nét vẽ hoặc viền bóng thoại.
                        </p>
                      )
                    )}
                    <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                      {(bubble.bubble_type === 'speech' || bubble.bubble_type === 'narration') &&
                        !bubble.geometry.bubble_bbox &&
                        !bubble.is_ignored && (
                          <button
                            type="button"
                            data-testid="detail-risk-attach-bubble-btn"
                            disabled={isAttachBubblePending || attachBubbleFrame.isPending}
                            onClick={() => {
                              if (onAttachBubbleFrame) {
                                onAttachBubbleFrame(bubble.id);
                              } else {
                                attachBubbleFrame.mutate(bubble.id);
                              }
                            }}
                            className="btn-manga bg-amber-100 text-amber-950 border-amber-700 hover:bg-amber-200 text-[10px] px-2 py-0.5 flex items-center gap-1"
                          >
                            <Link2 className="w-3 h-3" />
                            <span>Gắn lại bóng thoại</span>
                          </button>
                        )}
                      {inpaintResult?.reverted_due_to_risk &&
                        onRerunInpaint &&
                        !bubble.is_ignored && (
                          <button
                            type="button"
                            data-testid="detail-reverted-preview-btn"
                            disabled={isInpaintPending}
                            onClick={() => setConfirmRiskyRerunOpen(true)}
                            className="btn-manga bg-amber-200 text-amber-950 border-amber-700 hover:bg-amber-300 text-[10px] px-2 py-0.5"
                          >
                            Xem trước và xóa thử
                          </button>
                        )}
                    </div>
                  </div>
                )}

                {((onRerunInpaint && !bubble.is_ignored) || canUndoThisBubble) && (
                  <div className="space-y-1.5 pt-1 border-t border-ink/15">
                    {onRerunInpaint && !bubble.is_ignored && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <select
                          aria-label="Phương pháp xóa chữ cho vùng này"
                          value={rerunMethod}
                          onChange={(e) => setRerunMethod(e.target.value as InpaintMethod)}
                          className="px-1.5 py-0.5 border border-ink rounded bg-paper font-bold text-[11px]"
                        >
                          {INPAINT_METHOD_OPTIONS.filter((o) => !o.disabled).map((o) => (
                            <option key={o.value} value={o.value}>
                              {o.label}
                            </option>
                          ))}
                        </select>
                        <select
                          aria-label="Độ giãn vùng xóa cho vùng này"
                          value={rerunDilate}
                          onChange={(e) => setRerunDilate(Number(e.target.value))}
                          title="Độ giãn vùng che nét chữ (px)"
                          className="px-1.5 py-0.5 border border-ink rounded bg-paper text-[11px] font-bold"
                        >
                          {[0, 1, 2, 3, 4, 5, 6, 8, 10, 12, 16].map((val) => (
                            <option key={val} value={val}>
                              Giãn {val}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          disabled={isInpaintPending}
                          onClick={() => {
                            if (needsRiskConfirm) {
                              setConfirmRiskyRerunOpen(true);
                              return;
                            }
                            onRerunInpaint(bubble.id, {
                              method: rerunMethod,
                              dilate_px: rerunDilate,
                            });
                          }}
                          className="btn-manga bg-primary text-white text-[11px] px-2.5 py-0.5 ml-auto"
                        >
                          Xóa lại vùng này
                        </button>
                      </div>
                    )}

                    {canUndoThisBubble && onRestoreBubbleInpaint && (
                      <div className="flex justify-end">
                        <button
                          type="button"
                          data-testid="undo-bubble-inpaint-btn"
                          disabled={isRestoreBubblePending}
                          onClick={() => onRestoreBubbleInpaint(bubble.id)}
                          className="btn-manga bg-paper text-ink hover:bg-surface text-[11px] px-2.5 py-0.5 flex items-center gap-1"
                        >
                          <Undo2 className="w-3 h-3" />
                          <span>Hoàn tác xóa vùng này</span>
                        </button>
                      </div>
                    )}
                  </div>
                )}

                <ConfirmDialog
                  isOpen={confirmRiskyRerunOpen}
                  onCancel={() => setConfirmRiskyRerunOpen(false)}
                  onConfirm={() => {
                    if (!onRerunInpaint) return;
                    onRerunInpaint(bubble.id, {
                      method: rerunMethod,
                      dilate_px: rerunDilate,
                      allow_high_risk: true,
                    });
                    setConfirmRiskyRerunOpen(false);
                  }}
                  title={`Xác nhận xóa vùng câu thứ ${bubble.reading_order}?`}
                  description={
                    lacksBubbleFrame && isComplexBg
                      ? 'Vùng này không có viền bóng thoại bao quanh và nằm trên nền tranh phức tạp. Hãy kiểm tra khung trước khi xóa.'
                      : lacksBubbleFrame
                      ? 'Vùng chữ này không có viền bóng thoại bao quanh; xóa có thể chạm vào nét vẽ hoặc đường khung lân cận.'
                      : 'Vùng này nằm trên nền tranh phức tạp hoặc có nguy cơ sứt viền bóng thoại. Bạn có chắc muốn xóa?'
                  }
                  confirmLabel="Vẫn xóa vùng này"
                  cancelLabel="Hủy"
                  tone="warning"
                  isPending={isInpaintPending}
                  testId="single-inpaint-risk-dialog"
                />
              </div>
              );
            })()}

            {/* Nested Technical Details & History */}
            <details
              data-testid="detail-technical-section"
              className="text-[11px] border-t border-ink/20 pt-1.5"
            >
              <summary className="cursor-pointer font-bold text-ink-soft hover:text-ink select-none">
                Chi tiết kỹ thuật &amp; lịch sử ({bubble.ocr_history?.length || 0})
              </summary>
              <div className="mt-1.5 space-y-1.5 font-mono text-[10px] text-ink-soft">
                <div>
                  Bbox: [{Math.round(x1)}, {Math.round(y1)}] ({bw}×{bh}px) · Điểm
                  phát hiện: {(bubble.confidence * 100).toFixed(1)}%
                  {curOcr?.confidence !== undefined &&
                    ` · OCR ${(curOcr.confidence * 100).toFixed(1)}%`}
                </div>
                {curOcr && (
                  <div>
                    Provider: {curOcr.provider} v{curOcr.provider_version}
                  </div>
                )}
                {inpaintResult && (
                  <div className="p-1.5 rounded border border-ink/20 bg-surface space-y-0.5">
                    <div>
                      class={inpaintResult.region_class} · method=
                      {inpaintResult.method_used} · dilate={inpaintResult.dilate_px}px
                      · mask={inpaintResult.mask_pixel_count}px
                    </div>
                    <div>
                      std={inpaintResult.ring_std.toFixed(2)} · dom=
                      {(inpaintResult.dominant_ratio * 100).toFixed(1)}% ·{' '}
                      <span
                        data-testid="detail-ring-trim-ratio"
                        title={`ring_trimmed_ratio=${trimPctText} (ngưỡng khởi điểm INPAINT_MAX_RING_TRIM_FRACTION=50.0%${
                          inpaintResult.ellipse_applied ? ', ellipse_applied=true' : ''
                        }).${rawTooltip}`}
                        className={nearTrimThreshold ? 'text-amber-800 font-bold' : ''}
                      >
                        trim={trimPctText}
                        {nearTrimThreshold ? ' (sát ngưỡng)' : ''}
                      </span>
                      {inpaintResult.reason ? ` · ${inpaintResult.reason}` : ''}
                    </div>
                  </div>
                )}

                {bubble.ocr_history && bubble.ocr_history.length > 1 && (
                  <div className="space-y-1 pt-1 border-t border-ink/15 font-sans">
                    <div className="font-bold flex items-center gap-1">
                      <Clock className="w-3 h-3" /> Lịch sử chữ (
                      {bubble.ocr_history.length} bản)
                    </div>
                    {bubble.ocr_history.map((h) => (
                      <div
                        key={h.id}
                        className="p-1.5 rounded bg-surface border border-ink/20 flex items-center justify-between gap-2"
                      >
                        <span className="truncate">{h.source_text || '(trống)'}</span>
                        <span className="text-[10px] shrink-0">
                          {h.is_manual_edit ? 'Do bạn sửa' : h.provider}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </details>
          </div>
        )}
      </div>

      {/* Centered ConfirmDialog for deleting bubble */}
      <ConfirmDialog
        isOpen={confirmDeleteOpen}
        onCancel={() => setConfirmDeleteOpen(false)}
        onConfirm={() => {
          deleteBubble.mutate(bubble.id, {
            onSuccess: () => setConfirmDeleteOpen(false),
          });
        }}
        title={`Xóa câu thứ ${bubble.reading_order}?`}
        description="Vùng này và toàn bộ nội dung chữ bên trong sẽ bị xóa khỏi trang. Thao tác này không thể hoàn tác."
        confirmLabel="Xác nhận xóa"
        cancelLabel="Hủy"
        tone="danger"
        isPending={deleteBubble.isPending}
        testId="delete-bubble-confirm-dialog"
      />
    </div>
  );
};
