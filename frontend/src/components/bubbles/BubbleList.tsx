import React, { useEffect, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  Check,
  ChevronDown,
  Eraser,
  Eye,
  EyeOff,
  GripVertical,
  Lightbulb,
  Link2,
  ListOrdered,
  MessageSquare,
  Search,
  X,
} from 'lucide-react';
import {
  BubbleType,
  InpaintMethod,
  PageBubblesResponse,
  PageInpaintInfo,
  ReadingDirection,
} from '@/types';
import { useUiStore, BubbleFilter } from '@/stores/uiStore';
import { BubbleDetailCard } from './BubbleDetailCard';
import {
  useBatchIgnoreBubbles,
  useBatchReviewBubbles,
  useBatchTypeBubbles,
  useHandleBubbleSuggestions,
  useReorderBubbles,
  useUpdateBubble,
} from '@/hooks/useBubbles';
import {
  computeReorderFromClickSequence,
  computeReorderOnListMove,
  computeReorderToExplicitPosition,
} from '@/utils/coordinates';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import {
  BUBBLE_TYPE_OPTIONS,
  INPAINT_METHOD_OPTIONS,
  REVIEW_REASON_FRIENDLY_LABELS,
  formatRiskReasonsFriendly,
  getBubbleTypeLabel,
  getBubbleTypeShortLabel,
  getReadingDirectionLabel,
} from '@/utils/bubbleLabels';

interface BubbleListProps {
  pageId: string;
  bubblesData?: PageBubblesResponse;
  inpaintInfo?: PageInpaintInfo;
  onRerunBubbleInpaint?: (
    bubbleId: string,
    opts: { method: InpaintMethod; dilate_px: number; allow_high_risk?: boolean }
  ) => void;
  onRestoreBubbleInpaint?: (bubbleId: string) => void;
  isRestoreBubblePending?: boolean;
  onAttachBubbleFrame?: (bubbleId: string) => void;
  isAttachFramePending?: boolean;
  onInpaintSelectedBubbles?: (
    bubbleIds: string[],
    opts: { method: InpaintMethod; dilate_px: number }
  ) => void;
  isInpaintPending?: boolean;
  isLoading?: boolean;
  readingDirection?: ReadingDirection;
}

export const BubbleList: React.FC<BubbleListProps> = ({
  pageId,
  bubblesData,
  inpaintInfo,
  onRerunBubbleInpaint,
  onRestoreBubbleInpaint,
  isRestoreBubblePending = false,
  onAttachBubbleFrame,
  isAttachFramePending = false,
  onInpaintSelectedBubbles,
  isInpaintPending = false,
  isLoading,
  readingDirection = 'rtl',
}) => {
  const {
    selectedBubbleId,
    setSelectedBubbleId,
    selectedBubbleIds,
    setSelectedBubbleIds,
    toggleMultiSelectBubble,
    clearMultiSelectBubbles,
    hoveredBubbleId,
    setHoveredBubbleId,
    bubbleFilter,
    setBubbleFilter,
    editorToolMode,
    setEditorToolMode,
    reorderClickSequence,
    resetReorderClicks,
  } = useUiStore();

  const reorderMutation = useReorderBubbles(pageId);
  const updateBubbleMutation = useUpdateBubble(pageId);
  const batchIgnoreMutation = useBatchIgnoreBubbles(pageId);
  const batchReviewMutation = useBatchReviewBubbles(pageId);
  const batchTypeMutation = useBatchTypeBubbles(pageId);
  const suggestionMutation = useHandleBubbleSuggestions(pageId);

  const [draggedId, setDraggedId] = useState<string | null>(null);
  const [dragOverId, setDragOverId] = useState<string | null>(null);
  const [editingRowOrderId, setEditingRowOrderId] = useState<string | null>(null);
  const [rowOrderDraft, setRowOrderDraft] = useState<string>('');
  const [searchQuery, setSearchQuery] = useState<string>('');

  const [selectMenuOpen, setSelectMenuOpen] = useState(false);
  const [batchTypeMenuOpen, setBatchTypeMenuOpen] = useState(false);
  const selectMenuRef = useRef<HTMLDivElement | null>(null);
  const batchTypeMenuRef = useRef<HTMLDivElement | null>(null);

  const [pendingBatchType, setPendingBatchType] = useState<BubbleType | null>(null);
  const [batchInpaintDialogOpen, setBatchInpaintDialogOpen] = useState(false);
  const [batchInpaintMethod, setBatchInpaintMethod] = useState<InpaintMethod>('auto');
  const [batchInpaintDilate, setBatchInpaintDilate] = useState<number>(4);
  const [suggestionAcceptType, setSuggestionAcceptType] =
    useState<'narration' | 'speech'>('narration');

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (
        selectMenuOpen &&
        selectMenuRef.current &&
        !selectMenuRef.current.contains(e.target as Node)
      ) {
        setSelectMenuOpen(false);
      }
      if (
        batchTypeMenuOpen &&
        batchTypeMenuRef.current &&
        !batchTypeMenuRef.current.contains(e.target as Node)
      ) {
        setBatchTypeMenuOpen(false);
      }
    };
    window.addEventListener('mousedown', handleOutside);
    return () => window.removeEventListener('mousedown', handleOutside);
  }, [selectMenuOpen, batchTypeMenuOpen]);

  const bubbles = React.useMemo(
    () =>
      [...(bubblesData?.bubbles || [])].sort(
        (a, b) => a.reading_order - b.reading_order
      ),
    [bubblesData?.bubbles]
  );

  const inpaintResultByBubble = React.useMemo(() => {
    const map = new Map<
      string,
      NonNullable<PageInpaintInfo['bubbles']>[number]
    >();
    for (const r of inpaintInfo?.bubbles || []) {
      map.set(r.bubble_id, r);
    }
    return map;
  }, [inpaintInfo?.bubbles]);

  const getPrimaryGroup = React.useCallback(
    (
      b: PageBubblesResponse['bubbles'][number]
    ):
      | 'ignored'
      | 'inpaint_needs_review'
      | 'needs_review'
      | 'punctuation_only'
      | 'ok' => {
      if (b.is_ignored) {
        return 'ignored';
      }
      const res = inpaintResultByBubble.get(b.id);
      if (
        inpaintInfo?.has_inpainted &&
        res &&
        (res.skipped_for_risk ||
          res.reverted_due_to_risk ||
          res.quality_flag === 'needs_review' ||
          res.quality_flag === 'failed')
      ) {
        return 'inpaint_needs_review';
      }
      if (b.needs_review || b.ocr_invalidated) {
        return 'needs_review';
      }
      if (b.is_punctuation_only) {
        return 'punctuation_only';
      }
      return 'ok';
    },
    [inpaintInfo?.has_inpainted, inpaintResultByBubble]
  );

  const inpaintNeedsReviewCount = React.useMemo(
    () =>
      bubbles.filter((b) => getPrimaryGroup(b) === 'inpaint_needs_review')
        .length,
    [bubbles, getPrimaryGroup]
  );

  const needsReviewTabCount = React.useMemo(
    () => bubbles.filter((b) => getPrimaryGroup(b) === 'needs_review').length,
    [bubbles, getPrimaryGroup]
  );

  const punctuationOnlyCount = React.useMemo(
    () =>
      bubbles.filter((b) => getPrimaryGroup(b) === 'punctuation_only').length,
    [bubbles, getPrimaryGroup]
  );

  const ignoredTabCount = React.useMemo(
    () => bubbles.filter((b) => getPrimaryGroup(b) === 'ignored').length,
    [bubbles, getPrimaryGroup]
  );

  const textFreeTabCount = React.useMemo(
    () =>
      bubbles.filter(
        (b) =>
          !b.is_ignored &&
          (b.bubble_type === 'unknown' ||
            b.geometry.source_class === 'text_free')
      ).length,
    [bubbles]
  );

  const filteredBubbles = React.useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return bubbles.filter((b) => {
      if (bubbleFilter === 'needs_review') {
        if (getPrimaryGroup(b) !== 'needs_review') return false;
      } else if (bubbleFilter === 'punctuation_only') {
        if (getPrimaryGroup(b) !== 'punctuation_only') return false;
      } else if (bubbleFilter === 'inpaint_needs_review') {
        if (getPrimaryGroup(b) !== 'inpaint_needs_review') return false;
      } else if (bubbleFilter === 'ignored') {
        if (getPrimaryGroup(b) !== 'ignored') return false;
      } else if (bubbleFilter === 'text_free') {
        if (
          b.is_ignored ||
          (b.bubble_type !== 'unknown' &&
            b.geometry.source_class !== 'text_free')
        ) {
          return false;
        }
      }
      if (!q) return true;
      const text = (b.current_ocr?.source_text || '').toLowerCase();
      const orderStr = `#${b.reading_order}`;
      return text.includes(q) || orderStr.includes(q) || String(b.reading_order) === q;
    });
  }, [bubbles, bubbleFilter, getPrimaryGroup, searchQuery]);

  // Filter tabs: single group per bubble ("Bị bỏ qua" is isolated from issue/punct/text_free tabs;
  // non-ignored priority: "Chưa xóa xong" > "Cần xem lại chữ" > "Chỉ có dấu câu" > "Ổn").
  // Tab count === filteredBubbles.length when that tab is selected.
  const filterTabs: { id: BubbleFilter; label: string; count: number }[] = [
    { id: 'all', label: 'Tất cả', count: bubbles.length },
    {
      id: 'needs_review',
      label: 'Cần xem lại chữ',
      count: needsReviewTabCount,
    },
    {
      id: 'punctuation_only',
      label: 'Chỉ có dấu câu',
      count: punctuationOnlyCount,
    },
    ...(inpaintInfo?.has_inpainted
      ? [
          {
            id: 'inpaint_needs_review' as BubbleFilter,
            label: 'Chưa xóa xong',
            count: inpaintNeedsReviewCount,
          },
        ]
      : []),
    {
      id: 'ignored',
      label: 'Bị bỏ qua',
      count: ignoredTabCount,
    },
    {
      id: 'text_free',
      label: 'Chữ ngoài bóng thoại',
      count: textFreeTabCount,
    },
  ];

  const handleJumpToOrder = (bubbleId: string, desiredOrder: number) => {
    const orders = computeReorderToExplicitPosition(
      bubbles,
      bubbleId,
      desiredOrder
    );
    if (orders) {
      reorderMutation.mutate(orders);
    }
  };

  const handleMoveStep = (index: number, delta: -1 | 1) => {
    const targetIdx = index + delta;
    if (targetIdx < 0 || targetIdx >= bubbles.length) return;
    const from = bubbles[index];
    const to = bubbles[targetIdx];
    if (!from || !to) return;
    const orders = computeReorderOnListMove(bubbles, from.id, to.id);
    if (orders) {
      reorderMutation.mutate(orders);
    }
  };

  const handleApplyClickReorder = () => {
    if (reorderClickSequence.length === 0) return;
    const orders = computeReorderFromClickSequence(bubbles, reorderClickSequence);
    reorderMutation.mutate(orders, {
      onSuccess: () => {
        resetReorderClicks();
        setEditorToolMode('select');
      },
    });
  };

  const selectedSet = React.useMemo(
    () => new Set(selectedBubbleIds),
    [selectedBubbleIds]
  );

  const allNonIgnoredIds = React.useMemo(
    () => bubbles.filter((b) => !b.is_ignored).map((b) => b.id),
    [bubbles]
  );

  const filteredSelectableIds = React.useMemo(
    () => filteredBubbles.filter((b) => !b.is_ignored).map((b) => b.id),
    [filteredBubbles]
  );

  const textFreeIds = React.useMemo(
    () =>
      bubbles
        .filter(
          (b) =>
            !b.is_ignored &&
            (b.bubble_type === 'unknown' ||
              b.geometry.source_class === 'text_free')
        )
        .map((b) => b.id),
    [bubbles]
  );

  const suggestedBubbles = React.useMemo(
    () => bubbles.filter((b) => Boolean(b.suggested_type) && !b.is_ignored),
    [bubbles]
  );

  const selectedBubblesList = React.useMemo(
    () => bubbles.filter((b) => selectedSet.has(b.id)),
    [bubbles, selectedSet]
  );
  const eligibleSelectedIds = React.useMemo(
    () => selectedBubblesList.filter((b) => !b.is_ignored).map((b) => b.id),
    [selectedBubblesList]
  );

  if (isLoading) {
    return (
      <div className="p-6 text-center text-ink-soft font-bold text-xs space-y-2">
        <div className="w-5 h-5 border-2 border-ink border-t-transparent rounded-full animate-spin mx-auto" />
        <p>Đang tải danh sách vùng chữ...</p>
      </div>
    );
  }

  return (
    <div
      data-testid="bubble-list-root"
      className="flex flex-col flex-1 h-full min-h-0 overflow-hidden bg-paper relative"
    >
      {/* Fixed Panel Header (always stays pinned, never overlaps scrollable list) */}
      <div
        data-testid="bubble-list-header"
        className="p-2.5 border-b-2 border-ink bg-surface space-y-2 shrink-0"
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 min-w-0">
            <MessageSquare className="w-4 h-4 text-ink shrink-0" />
            <span className="text-xs font-display font-extrabold text-ink truncate">
              Vùng chữ ({bubbles.length})
            </span>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            <span
              className="text-[10px] font-bold text-ink-soft"
              title={`Hướng đọc chuẩn (${readingDirection.toUpperCase()})`}
            >
              {getReadingDirectionLabel(readingDirection)}
            </span>

            {bubbles.length > 0 && (
              <div className="relative" ref={selectMenuRef}>
                <button
                  type="button"
                  data-testid="select-menu-trigger"
                  aria-haspopup="menu"
                  aria-expanded={selectMenuOpen}
                  onClick={() => setSelectMenuOpen((v) => !v)}
                  className="px-2 py-0.5 rounded border border-ink bg-paper hover:bg-surface text-[11px] font-bold text-ink flex items-center gap-0.5"
                >
                  <span>Chọn</span>
                  <ChevronDown className="w-3 h-3" />
                </button>

                {selectMenuOpen && (
                  <div
                    role="menu"
                    data-testid="select-menu-dropdown"
                    className="absolute right-0 top-full mt-1 z-40 w-52 rounded-md border-2 border-ink bg-surface shadow-hard-md py-1 text-xs font-bold"
                  >
                    <button
                      type="button"
                      role="menuitem"
                      disabled={allNonIgnoredIds.length === 0}
                      onClick={() => {
                        setSelectedBubbleIds(allNonIgnoredIds);
                        setSelectMenuOpen(false);
                      }}
                      className="w-full px-3 py-1.5 text-left hover:bg-paper disabled:opacity-40"
                    >
                      Chọn tất cả ({allNonIgnoredIds.length})
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      disabled={filteredSelectableIds.length === 0}
                      onClick={() => {
                        setSelectedBubbleIds(filteredSelectableIds);
                        setSelectMenuOpen(false);
                      }}
                      className="w-full px-3 py-1.5 text-left hover:bg-paper disabled:opacity-40"
                    >
                      Chọn lọc ({filteredSelectableIds.length})
                    </button>
                    {textFreeIds.length > 0 && (
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          setSelectedBubbleIds(textFreeIds);
                          setSelectMenuOpen(false);
                        }}
                        className="w-full px-3 py-1.5 text-left hover:bg-paper"
                      >
                        Chọn chữ ngoài bóng thoại ({textFreeIds.length})
                      </button>
                    )}
                    {selectedBubbleIds.length > 0 && (
                      <>
                        <div className="my-1 border-t border-ink/15" />
                        <button
                          type="button"
                          role="menuitem"
                          onClick={() => {
                            clearMultiSelectBubbles();
                            setSelectMenuOpen(false);
                          }}
                          className="w-full px-3 py-1.5 text-left text-danger hover:bg-red-50"
                        >
                          Bỏ chọn ({selectedBubbleIds.length})
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Compact Optional Search Input */}
        {bubbles.length > 0 && (
          <div className="relative flex items-center">
            <Search className="w-3.5 h-3.5 text-ink-soft absolute left-2 pointer-events-none" />
            <input
              type="text"
              aria-label="Tìm trong danh sách vùng chữ"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Tìm nội dung hoặc số thứ tự..."
              className="w-full pl-7 pr-6 py-1 rounded border border-ink/40 bg-paper text-xs text-ink focus:border-ink focus:outline-none"
            />
            {searchQuery && (
              <button
                type="button"
                aria-label="Xóa tìm kiếm"
                onClick={() => setSearchQuery('')}
                className="absolute right-1.5 p-0.5 text-ink-soft hover:text-ink"
              >
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
        )}

        {/* Single-row Horizontally Scrollable Filter Tabs */}
        <div className="flex items-center gap-1 overflow-x-auto pb-0.5 text-[11px] select-none flex-nowrap">
          {filterTabs.map((tab) => {
            const isActive = bubbleFilter === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setBubbleFilter(tab.id)}
                className={`px-2 py-0.5 rounded font-bold border transition shrink-0 whitespace-nowrap flex items-center gap-1 ${
                  isActive
                    ? 'bg-ink text-paper border-ink shadow-hard-xs'
                    : 'bg-paper text-ink border-ink/30 hover:bg-surface'
                }`}
              >
                <span>{tab.label}</span>
                <span
                  className={`text-[10px] px-1 rounded ${
                    isActive ? 'bg-paper text-ink' : 'bg-surface text-ink-soft'
                  }`}
                >
                  {tab.count}
                </span>
              </button>
            );
          })}
        </div>

        {/* Slim Suggestion Strip at Top of List (never auto-mutates) */}
        {suggestedBubbles.length > 0 && (
          <div
            data-testid="suggestions-summary-banner"
            className="px-2 py-1 rounded border border-teal-600 bg-teal-50 text-teal-950 text-[11px] flex items-center justify-between gap-1.5"
          >
            <span className="font-bold flex items-center gap-1 truncate">
              <Lightbulb className="w-3.5 h-3.5 text-teal-700 shrink-0" />
              <span>{suggestedBubbles.length} gợi ý lời dẫn/thoại</span>
            </span>
            <div className="flex items-center gap-1 shrink-0">
              <button
                type="button"
                onClick={() => {
                  setBubbleFilter('text_free');
                  const first = suggestedBubbles[0];
                  if (first) setSelectedBubbleId(first.id);
                }}
                className="px-1.5 py-0.5 rounded border border-teal-700 bg-surface hover:bg-teal-100 font-bold text-[10px]"
              >
                Xem
              </button>
              <select
                aria-label="Loại đích khi chấp nhận gợi ý"
                value={suggestionAcceptType}
                onChange={(e) =>
                  setSuggestionAcceptType(e.target.value as 'narration' | 'speech')
                }
                className="px-1 py-0.5 border border-teal-700 rounded bg-surface text-[10px] font-bold text-teal-950"
              >
                <option value="narration">Lời dẫn</option>
                <option value="speech">Thoại</option>
              </select>
              <button
                type="button"
                disabled={suggestionMutation.isPending}
                onClick={() =>
                  suggestionMutation.mutate({
                    action: 'accept',
                    bubble_type: suggestionAcceptType,
                  })
                }
                className="px-1.5 py-0.5 rounded border border-ink bg-teal-600 hover:bg-teal-700 text-white font-extrabold text-[10px]"
              >
                Chấp nhận tất cả
              </button>
            </div>
          </div>
        )}

        {/* Click-sequence Reorder Helper Strip */}
        {editorToolMode === 'reorder' && (
          <div className="px-2 py-1.5 rounded border border-blue-600 bg-blue-50 text-blue-950 text-[11px] flex items-center justify-between gap-2">
            <span className="flex items-center gap-1 font-bold">
              <ListOrdered className="w-3.5 h-3.5 text-blue-700" />
              <span>
                Nhấp thứ tự ({reorderClickSequence.length}/{bubbles.length})
              </span>
            </span>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={resetReorderClicks}
                className="px-1.5 py-0.5 rounded border border-blue-400 bg-surface text-[10px] font-bold"
              >
                Đặt lại
              </button>
              <button
                type="button"
                onClick={handleApplyClickReorder}
                disabled={reorderClickSequence.length === 0 || reorderMutation.isPending}
                className="px-2 py-0.5 rounded border border-ink bg-accent-yellow text-ink font-extrabold text-[10px] disabled:opacity-40"
              >
                Áp dụng
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Dedicated Scrollable Bubble List (min-h-0 guarantees proper scroll height in 1366x768) */}
      <div
        data-testid="bubble-list-scroll-region"
        className="flex-1 min-h-0 overflow-y-auto p-2 space-y-1.5"
      >
        {filteredBubbles.length === 0 ? (
          <div className="p-8 text-center text-xs text-ink-soft font-bold">
            Không có vùng chữ nào phù hợp bộ lọc.
          </div>
        ) : (
          filteredBubbles.map((bubble, listIdx) => {
            const isExpanded = selectedBubbleId === bubble.id;
            const isChecked = selectedSet.has(bubble.id);
            const isHovered = hoveredBubbleId === bubble.id;
            const isDragTarget = dragOverId === bubble.id && draggedId !== bubble.id;
            const curOcrText = bubble.current_ocr?.source_text || '';
            const canDragReorder =
              bubbleFilter === 'all' && !searchQuery.trim() && bubbles.length > 1;
            const isEditingThisRowOrder = editingRowOrderId === bubble.id;
            const inpRes = inpaintResultByBubble.get(bubble.id);

            return (
              <div
                key={bubble.id}
                draggable={canDragReorder}
                onDragStart={(e) => {
                  if (
                    !canDragReorder ||
                    (e.target instanceof HTMLElement &&
                      e.target.closest('textarea, input, select'))
                  ) {
                    e.preventDefault();
                    return;
                  }
                  setDraggedId(bubble.id);
                  e.dataTransfer.effectAllowed = 'move';
                  e.dataTransfer.setData('text/plain', bubble.id);
                }}
                onDragOver={(e) => {
                  if (!canDragReorder || !draggedId) return;
                  e.preventDefault();
                  e.dataTransfer.dropEffect = 'move';
                  setDragOverId(bubble.id);
                }}
                onDragLeave={() => {
                  if (dragOverId === bubble.id) setDragOverId(null);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  const sourceId = draggedId || e.dataTransfer.getData('text/plain');
                  setDraggedId(null);
                  setDragOverId(null);
                  if (!canDragReorder || !sourceId || sourceId === bubble.id) return;
                  const orders = computeReorderOnListMove(bubbles, sourceId, bubble.id);
                  if (orders) {
                    reorderMutation.mutate(orders);
                  }
                }}
                onDragEnd={() => {
                  setDraggedId(null);
                  setDragOverId(null);
                }}
                onMouseEnter={() => setHoveredBubbleId(bubble.id)}
                onMouseLeave={() => setHoveredBubbleId(null)}
                className={`rounded border-2 transition select-none ${
                  isDragTarget
                    ? 'border-blue-600 bg-blue-50'
                    : isExpanded
                    ? 'border-ink bg-surface shadow-hard-xs'
                    : isHovered
                    ? 'border-ink bg-surface'
                    : 'border-ink/20 bg-surface/70 hover:border-ink/50'
                }`}
              >
                {/* Clean Row Header (single-row summary, NO duplicate status chips) */}
                <div
                  onClick={() =>
                    setSelectedBubbleId(isExpanded ? null : bubble.id)
                  }
                  className={`p-2 cursor-pointer ${
                    isExpanded ? 'bg-accent-yellow/15' : ''
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex items-center gap-1 min-w-0">
                      <input
                        type="checkbox"
                        aria-label={`Chọn vùng #${bubble.reading_order}`}
                        checked={!bubble.is_ignored && isChecked}
                        disabled={bubble.is_ignored}
                        title={
                          bubble.is_ignored
                            ? 'Không thể chọn vùng đang bị bỏ qua'
                            : `Chọn vùng #${bubble.reading_order}`
                        }
                        onClick={(e) => e.stopPropagation()}
                        onChange={() => {
                          if (!bubble.is_ignored) {
                            toggleMultiSelectBubble(bubble.id);
                          }
                        }}
                        className="rounded border-ink text-ink focus:ring-ink cursor-pointer disabled:opacity-35 disabled:cursor-not-allowed"
                      />

                      {canDragReorder && (
                        <span
                          className="text-ink-soft cursor-grab"
                          title="Kéo thả để đổi thứ tự"
                        >
                          <GripVertical className="w-3.5 h-3.5" />
                        </span>
                      )}

                      {isEditingThisRowOrder ? (
                        <input
                          type="number"
                          min={1}
                          max={bubbles.length}
                          value={rowOrderDraft}
                          autoFocus
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => setRowOrderDraft(e.target.value)}
                          onBlur={() => {
                            const parsed = Number.parseInt(rowOrderDraft, 10);
                            setEditingRowOrderId(null);
                            if (Number.isFinite(parsed)) {
                              handleJumpToOrder(bubble.id, parsed);
                            }
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              const parsed = Number.parseInt(rowOrderDraft, 10);
                              setEditingRowOrderId(null);
                              if (Number.isFinite(parsed)) {
                                handleJumpToOrder(bubble.id, parsed);
                              }
                            } else if (e.key === 'Escape') {
                              setEditingRowOrderId(null);
                            }
                          }}
                          className="w-11 px-1 py-0.2 text-xs font-black border-2 border-ink rounded bg-paper"
                        />
                      ) : (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setRowOrderDraft(String(bubble.reading_order));
                            setEditingRowOrderId(bubble.id);
                          }}
                          title="Nhấp để nhập số thứ tự đọc mới"
                          className={`text-xs font-black px-1.5 py-0.5 rounded border border-ink hover:bg-amber-200 ${
                            isExpanded
                              ? 'bg-ink text-paper hover:text-ink'
                              : 'bg-paper text-ink'
                          }`}
                        >
                          #{bubble.reading_order}
                        </button>
                      )}

                      <span
                        title={`Loại vùng: ${getBubbleTypeLabel(bubble.bubble_type)} (${bubble.bubble_type})`}
                        className="text-[10px] font-bold text-ink-soft px-1 border border-ink/30 rounded bg-paper"
                      >
                        {getBubbleTypeShortLabel(bubble.bubble_type)}
                      </span>

                      {bubble.is_ignored && (
                        <span title="Vùng đã bỏ qua" className="text-ink-soft">
                          <EyeOff className="w-3 h-3" />
                        </span>
                      )}

                      {inpRes?.reverted_due_to_risk && !bubble.is_ignored ? (
                        <span
                          className="text-[10px] font-bold px-1 rounded border border-amber-500 bg-amber-100 text-amber-950 shrink-0"
                          title="Chưa xóa vì viền bong bóng có thể bị mất. Xem trước và xóa thử?"
                        >
                          Chưa xóa (rủi ro viền)
                        </span>
                      ) : inpRes?.skipped_for_risk && !bubble.is_ignored ? (
                        <span
                          data-testid={`row-risk-skipped-${bubble.id}`}
                          className="text-[10px] font-bold px-1 rounded border border-amber-500 bg-amber-100 text-amber-950 shrink-0"
                          title="Chưa xóa tự động vì có rủi ro; mở chi tiết để kiểm tra và xác nhận xóa"
                        >
                          Chưa xóa (rủi ro)
                        </span>
                      ) : null}
                      {inpRes?.undone && !bubble.is_ignored && (
                        <span
                          data-testid={`row-undone-${bubble.id}`}
                          className="text-[10px] font-bold px-1 rounded border border-ink/40 bg-surface text-ink-soft shrink-0"
                        >
                          Đã hoàn tác
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      {canDragReorder && (
                        <div
                          className="flex items-center"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <button
                            type="button"
                            disabled={listIdx === 0}
                            onClick={() => handleMoveStep(listIdx, -1)}
                            className="p-0.5 rounded hover:bg-paper disabled:opacity-20"
                            title="Đẩy lên"
                            aria-label={`Đẩy vùng #${bubble.reading_order} lên`}
                          >
                            <ArrowUp className="w-3 h-3" />
                          </button>
                          <button
                            type="button"
                            disabled={listIdx === filteredBubbles.length - 1}
                            onClick={() => handleMoveStep(listIdx, 1)}
                            className="p-0.5 rounded hover:bg-paper disabled:opacity-20"
                            title="Đẩy xuống"
                            aria-label={`Đẩy vùng #${bubble.reading_order} xuống`}
                          >
                            <ArrowDown className="w-3 h-3" />
                          </button>
                        </div>
                      )}
                      <span
                        className="text-[10px] font-mono font-bold text-ink-soft"
                        title="Độ tin cậy nhận diện chữ"
                      >
                        {bubble.current_ocr?.confidence !== undefined
                          ? `${Math.round(bubble.current_ocr.confidence * 100)}%`
                          : '--'}
                      </span>
                    </div>
                  </div>

                  {/* Truncated OCR Snippet */}
                  <div
                    className={`mt-1 text-xs truncate ${
                      bubble.is_ignored
                        ? 'text-ink-soft line-through'
                        : 'text-ink font-medium'
                    }`}
                  >
                    {curOcrText ? (
                      curOcrText
                    ) : (
                      <span className="text-ink-soft italic text-[11px]">
                        (Chưa có chữ)
                      </span>
                    )}
                  </div>

                  {/* Direct Friendly Flag Reasons & Review / Punctuation Status */}
                  {/* Show chips on ALL non-ignored bubbles that have any reason or special state */}
                  {!bubble.is_ignored &&
                    (bubble.review_reasons.length > 0 ||
                      bubble.is_punctuation_only ||
                      bubble.ocr_invalidated ||
                      (bubble.status === 'reviewed' && !bubble.ocr_invalidated)) && (
                      <div
                        data-testid={`row-review-reasons-${bubble.id}`}
                        className="mt-1 flex flex-wrap items-center gap-1"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {/* ALL reason chips — shown regardless of which group the bubble is in */}
                        {(bubble.review_reasons.length > 0
                          ? bubble.review_reasons
                          : bubble.ocr_invalidated
                          ? ['ocr_invalidated']
                          : []
                        ).map((reason) => {
                            const meta = REVIEW_REASON_FRIENDLY_LABELS[reason] || {
                              label: reason,
                              desc: reason,
                            };
                            const ocrPctInfo =
                              reason === 'ocr_low' &&
                              bubble.current_ocr?.confidence !== undefined
                                ? ` · độ tin cậy ${Math.round(
                                    bubble.current_ocr.confidence * 100
                                  )}%`
                                : '';
                            // Neutralized reasons (shown on punct-only bubbles as informational)
                            const isNeutralized =
                              bubble.is_punctuation_only &&
                              !bubble.needs_review &&
                              ['ocr_low', 'ocr_suspect', 'ocr_empty', 'bubble_only'].includes(reason);
                            return (
                              <span
                                key={reason}
                                data-testid={`row-reason-chip-${bubble.id}-${reason}`}
                                title={`${meta.label}: ${meta.desc}${ocrPctInfo} (${reason})`}
                                className={
                                  isNeutralized
                                    ? 'text-[10px] font-bold px-1.5 py-0.2 rounded border border-slate-400 bg-slate-50 text-slate-500 line-through'
                                    : 'text-[10px] font-bold px-1.5 py-0.2 rounded border border-orange-400 bg-orange-100 text-orange-950'
                                }
                              >
                                {meta.label}
                              </span>
                            );
                          })}
                        {bubble.is_punctuation_only && (
                          <span
                            data-testid={`row-punct-only-${bubble.id}`}
                            title="Nội dung đọc ra chỉ gồm dấu câu/ký hiệu; không tính vào Cần xem lại chữ"
                            className="text-[10px] font-bold px-1.5 py-0.2 rounded border border-slate-500 bg-slate-100 text-slate-900"
                          >
                            Chỉ có dấu câu
                          </span>
                        )}
                        {bubble.status === 'reviewed' &&
                          !bubble.needs_review &&
                          !bubble.ocr_invalidated && (
                            <span
                              data-testid={`row-reviewed-badge-${bubble.id}`}
                              title="Trạng thái: Bạn đã đánh dấu đã xem vùng này (chỉ ẩn nhắc xem lại, không khẳng định chữ đã đúng)"
                              className="text-[10px] font-semibold px-2 py-0.2 rounded-full border border-emerald-500/60 bg-emerald-50 text-emerald-800 inline-flex items-center gap-0.5 select-none"
                            >
                              <Check className="w-2.5 h-2.5" />
                              <span>Đã xem</span>
                            </span>
                          )}
                        {bubble.needs_review && !bubble.ocr_invalidated && (
                          <button
                            type="button"
                            data-testid={`row-mark-reviewed-btn-${bubble.id}`}
                            disabled={updateBubbleMutation.isPending}
                            onClick={() =>
                              updateBubbleMutation.mutate({
                                bubbleId: bubble.id,
                                data: { status: 'reviewed' },
                              })
                            }
                            title="Đánh dấu đã xem vùng này để ẩn nhắc xem lại"
                            aria-label={`Đánh dấu đã xem vùng #${bubble.reading_order}`}
                            className="ml-auto text-[10px] font-bold px-2 py-0.5 rounded border border-ink bg-surface hover:bg-accent-yellow/40 text-ink shadow-hard-xs inline-flex items-center cursor-pointer transition disabled:opacity-50"
                          >
                            <span>Đánh dấu đã xem</span>
                          </button>
                        )}
                      </div>
                    )}

                  {(inpRes?.skipped_for_risk || inpRes?.reverted_due_to_risk) && !bubble.is_ignored && (() => {
                    const rowReasons = formatRiskReasonsFriendly(inpRes.risk_reasons);
                    const reasonText =
                      inpRes.reverted_due_to_risk
                        ? 'Chưa xóa vì viền bong bóng có thể bị mất. Xem trước và xóa thử?'
                        : rowReasons[0] ||
                          'Giữ lại vì có nguy cơ chạm nét vẽ hoặc viền bóng thoại.';
                    const canRowReattach =
                      Boolean(onAttachBubbleFrame) &&
                      (bubble.bubble_type === 'speech' || bubble.bubble_type === 'narration') &&
                      !bubble.geometry.bubble_bbox;
                    return (
                      <div
                        onClick={(e) => e.stopPropagation()}
                        data-testid={
                          inpRes.reverted_due_to_risk
                            ? `row-reverted-risk-${bubble.id}`
                            : `row-risk-details-${bubble.id}`
                        }
                        className="mt-1 px-1.5 py-1 rounded border border-amber-500 bg-amber-50 text-amber-950 text-[10px] space-y-1 leading-snug"
                      >
                        <div className="font-bold">{reasonText}</div>
                        {canRowReattach && (
                          <button
                            type="button"
                            data-testid={`row-attach-bubble-btn-${bubble.id}`}
                            disabled={isAttachFramePending}
                            onClick={() => onAttachBubbleFrame?.(bubble.id)}
                            className="px-1.5 py-0.5 rounded border border-ink bg-amber-200 hover:bg-amber-300 text-amber-950 font-bold inline-flex items-center gap-1 disabled:opacity-50"
                          >
                            <Link2 className="w-2.5 h-2.5" />
                            <span>Gắn lại bóng thoại</span>
                          </button>
                        )}
                      </div>
                    );
                  })()}

                  {/* Single-place Suggestion Pill on row (never duplicated inside expanded card) */}
                  {bubble.suggested_type && !bubble.is_ignored && (
                    <div
                      onClick={(e) => e.stopPropagation()}
                      data-testid={`suggestion-pill-${bubble.id}`}
                      className="mt-1.5 px-1.5 py-0.5 rounded border border-teal-600 bg-teal-50 text-teal-950 flex items-center justify-between gap-1 text-[10px]"
                    >
                      <span className="font-bold flex items-center gap-1 truncate">
                        <Lightbulb className="w-3 h-3 text-teal-700 shrink-0" />
                        <span>
                          {bubble.suggestion_label || 'Có thể là lời dẫn/thoại'}
                        </span>
                      </span>
                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          disabled={suggestionMutation.isPending}
                          onClick={() =>
                            suggestionMutation.mutate({
                              action: 'accept',
                              bubble_ids: [bubble.id],
                              bubble_type: suggestionAcceptType,
                            })
                          }
                          className="px-1.5 py-0.2 rounded border border-ink bg-teal-600 text-white font-bold hover:bg-teal-700 flex items-center gap-0.5"
                          title="Chấp nhận gợi ý"
                        >
                          <Check className="w-2.5 h-2.5" />
                          <span>Chấp nhận</span>
                        </button>
                        <button
                          type="button"
                          disabled={suggestionMutation.isPending}
                          onClick={() =>
                            suggestionMutation.mutate({
                              action: 'dismiss',
                              bubble_ids: [bubble.id],
                            })
                          }
                          className="px-1.5 py-0.2 rounded border border-teal-700 bg-surface text-teal-900 font-bold hover:bg-teal-100 flex items-center gap-0.5"
                          title="Từ chối gợi ý"
                        >
                          <X className="w-2.5 h-2.5" />
                          <span>Từ chối</span>
                        </button>
                      </div>
                    </div>
                  )}
                </div>

                {/* Inline Expanded Detail Card (ONLY 1 row open at a time) */}
                {isExpanded && (
                  <BubbleDetailCard
                    bubble={bubble}
                    pageId={pageId}
                    pageData={bubblesData}
                    inpaintResult={inpRes}
                    inpaintInvalidated={Boolean(inpaintInfo?.has_inpainted && inpaintInfo?.invalidated)}
                    onRerunInpaint={onRerunBubbleInpaint}
                    isInpaintPending={isInpaintPending}
                    onRestoreBubbleInpaint={onRestoreBubbleInpaint}
                    isRestoreBubblePending={isRestoreBubblePending}
                    onAttachBubbleFrame={onAttachBubbleFrame}
                    isAttachBubblePending={isAttachFramePending}
                    onJumpToOrder={handleJumpToOrder}
                  />
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Sticky Bottom Batch Action Bar (visible ONLY when bubbles are selected) */}
      {selectedBubbleIds.length > 0 && (
        <div
          data-testid="bubble-batch-action-bar"
          className="shrink-0 z-20 p-2 border-t-2 border-ink bg-surface shadow-hard-sm flex flex-wrap items-center justify-between gap-1.5 text-[11px]"
        >
          <span className="font-display font-extrabold text-ink">
            Đã chọn {selectedBubbleIds.length}
          </span>

          <div className="flex flex-wrap items-center gap-1">
            <button
              type="button"
              data-testid="batch-review-btn"
              disabled={eligibleSelectedIds.length === 0 || batchReviewMutation.isPending}
              onClick={() =>
                batchReviewMutation.mutate({
                  bubble_ids: eligibleSelectedIds,
                  reviewed: true,
                })
              }
              className="px-2 py-1 rounded border border-ink bg-surface hover:bg-accent-yellow/40 font-bold text-ink shadow-hard-xs flex items-center gap-1 disabled:opacity-40"
            >
              <span>Đánh dấu đã xem</span>
            </button>

            <button
              type="button"
              disabled={batchIgnoreMutation.isPending}
              onClick={() =>
                batchIgnoreMutation.mutate({
                  bubble_ids: selectedBubbleIds,
                  is_ignored: true,
                })
              }
              className="px-2 py-1 rounded border border-ink bg-amber-100 hover:bg-amber-200 font-bold text-ink flex items-center gap-1"
            >
              <EyeOff className="w-3 h-3" />
              <span>Bỏ qua</span>
            </button>

            <button
              type="button"
              disabled={batchIgnoreMutation.isPending}
              onClick={() =>
                batchIgnoreMutation.mutate({
                  bubble_ids: selectedBubbleIds,
                  is_ignored: false,
                })
              }
              className="px-2 py-1 rounded border border-ink bg-green-100 hover:bg-green-200 font-bold text-ink flex items-center gap-1"
            >
              <Eye className="w-3 h-3" />
              <span>Khôi phục</span>
            </button>

            <div className="relative" ref={batchTypeMenuRef}>
              <button
                type="button"
                data-testid="batch-type-dropdown-btn"
                aria-haspopup="menu"
                aria-expanded={batchTypeMenuOpen}
                disabled={eligibleSelectedIds.length === 0 || batchTypeMutation.isPending}
                onClick={() => setBatchTypeMenuOpen((v) => !v)}
                className="px-2 py-1 rounded border border-ink bg-accent-yellow hover:bg-amber-300 font-extrabold text-ink flex items-center gap-0.5 disabled:opacity-40"
              >
                <span>Đổi loại</span>
                <ChevronDown className="w-3 h-3" />
              </button>

              {batchTypeMenuOpen && (
                <div
                  role="menu"
                  data-testid="batch-type-menu"
                  className="absolute bottom-full right-0 mb-1 z-40 w-44 rounded-md border-2 border-ink bg-surface shadow-hard-md py-1 text-xs font-bold"
                >
                  {BUBBLE_TYPE_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setBatchTypeMenuOpen(false);
                        setPendingBatchType(opt.value);
                      }}
                      className="w-full px-3 py-1.5 text-left hover:bg-paper"
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {onInpaintSelectedBubbles && (
              <button
                type="button"
                data-testid="batch-inpaint-btn"
                disabled={eligibleSelectedIds.length === 0 || isInpaintPending}
                onClick={() => setBatchInpaintDialogOpen(true)}
                className="px-2 py-1 rounded border border-ink bg-primary text-white hover:bg-primary-hover font-extrabold flex items-center gap-1 disabled:opacity-40"
              >
                <Eraser className="w-3 h-3" />
                <span>Xóa chữ</span>
              </button>
            )}

            <button
              type="button"
              onClick={clearMultiSelectBubbles}
              className="px-2 py-1 rounded border border-ink/50 bg-paper hover:bg-surface font-bold text-ink-soft hover:text-ink"
            >
              Bỏ chọn
            </button>
          </div>
        </div>
      )}

      {/* Centered ConfirmDialog: Batch Change Bubble Type */}
      <ConfirmDialog
        isOpen={pendingBatchType !== null}
        onCancel={() => setPendingBatchType(null)}
        onConfirm={() => {
          if (!pendingBatchType) return;
          batchTypeMutation.mutate(
            {
              bubble_ids: eligibleSelectedIds,
              bubble_type: pendingBatchType,
            },
            {
              onSuccess: () => setPendingBatchType(null),
            }
          );
        }}
        title={`Đổi ${eligibleSelectedIds.length} vùng đã chọn sang "${
          pendingBatchType ? getBubbleTypeLabel(pendingBatchType) : ''
        }"?`}
        description="Nếu trang đã xóa chữ trước đó, bạn sẽ cần chạy lại xóa chữ để cập nhật theo loại mới. Các vùng đã bỏ qua sẽ giữ nguyên."
        confirmLabel="Xác nhận đổi loại"
        cancelLabel="Hủy"
        tone="default"
        isPending={batchTypeMutation.isPending}
        disableConfirm={eligibleSelectedIds.length === 0}
        testId="batch-type-confirm-dialog"
      />

      {/* Centered ConfirmDialog: Batch Inpaint Selected Regions */}
      <ConfirmDialog
        isOpen={batchInpaintDialogOpen}
        onCancel={() => setBatchInpaintDialogOpen(false)}
        onConfirm={() => {
          if (!onInpaintSelectedBubbles) return;
          onInpaintSelectedBubbles(eligibleSelectedIds, {
            method: batchInpaintMethod,
            dilate_px: batchInpaintDilate,
          });
          setBatchInpaintDialogOpen(false);
        }}
        title={`Xóa chữ cho ${eligibleSelectedIds.length} vùng đã chọn?`}
        description="Hệ thống chỉ xóa chữ trong phạm vi các vùng hợp lệ bạn đã chọn. Những vùng đã bỏ qua sẽ giữ nguyên."
        confirmLabel="Xác nhận xóa chữ"
        cancelLabel="Hủy"
        tone="warning"
        hasChoices={true}
        isPending={isInpaintPending}
        disableConfirm={eligibleSelectedIds.length === 0}
        testId="batch-inpaint-confirm-dialog"
      >
        {(() => {
          const selectedRiskyCount = eligibleSelectedIds.filter((id) => {
            const b = bubbles.find((x) => x.id === id);
            if (!b) return false;
            const res = inpaintResultByBubble.get(id);
            const lacksBubbleFrame =
              b.geometry.bubble_bbox === null ||
              (!b.geometry.bubble_bbox &&
                (b.geometry.source_class === 'text_free' ||
                  b.geometry.source_class === 'text_bubble' ||
                  b.bubble_type === 'unknown'));
            return (
              lacksBubbleFrame ||
              res?.region_class === 'complex_bg' ||
              Boolean(res?.skipped_for_risk)
            );
          }).length;
          if (selectedRiskyCount === 0) return null;
          return (
            <div
              data-testid="batch-inpaint-risk-warning"
              className="p-2 rounded border-2 border-amber-500 bg-amber-50 text-amber-950 text-[11px] font-medium"
            >
              Cảnh báo: Có <strong>{selectedRiskyCount}</strong> vùng đã chọn không có viền bóng thoại bao quanh hoặc nằm trên nền tranh phức tạp. Hãy kiểm tra kỹ khung vùng trước khi xác nhận xóa.
            </div>
          );
        })()}
        <details
          data-testid="batch-inpaint-advanced-options"
          className="p-2.5 rounded border border-ink/30 bg-paper text-xs"
        >
          <summary className="cursor-pointer font-bold text-ink select-none">
            Tùy chọn nâng cao
          </summary>
          <div className="mt-2.5 grid grid-cols-1 sm:grid-cols-2 gap-2">
            <label className="space-y-1">
              <span className="block text-[11px] font-bold text-ink-soft">
                Phương pháp vá nền
              </span>
              <select
                aria-label="Phương pháp xóa chữ cho các vùng đã chọn"
                value={batchInpaintMethod}
                onChange={(e) => setBatchInpaintMethod(e.target.value as InpaintMethod)}
                className="w-full px-2 py-1 border border-ink rounded bg-surface text-xs font-bold"
              >
                {INPAINT_METHOD_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value} disabled={opt.disabled}>
                    {opt.comingSoon ? `${opt.label} (Sắp có)` : opt.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="block text-[11px] font-bold text-ink-soft">
                Độ giãn vùng xóa
              </span>
              <select
                aria-label="Độ giãn vùng xóa cho các vùng đã chọn"
                value={batchInpaintDilate}
                onChange={(e) => setBatchInpaintDilate(Number(e.target.value))}
                className="w-full px-2 py-1 border border-ink rounded bg-surface text-xs font-bold"
              >
                {[0, 2, 4, 6, 8].map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </details>
      </ConfirmDialog>
    </div>
  );
};
