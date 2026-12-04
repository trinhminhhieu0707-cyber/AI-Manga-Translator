import React, { useState, useEffect, useRef, useMemo } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  AlertTriangle,
  Eraser,
  Ban,
  Check,
  PanelRightOpen,
  MessageSquare,
  Languages,
  Type,
  X,
} from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import {
  DetectMode,
  BubbleType,
  InpaintJobRequest,
  InpaintMethod,
  PageItem,
  ReadingDirection,
} from '@/types';
import { pagesApi } from '@/services/pagesApi';
import { useUiStore } from '@/stores/uiStore';
import {
  BUBBLE_KEYS,
  useAttachBubbleFrame,
  useAttachPageBubbles,
  useCreateBubble,
  useDeleteBubble,
  useDetachBubbleFrame,
  useDetectPage,
  usePageBubbles,
  useProviders,
  useReorderBubbles,
  useUpdateBubble,
} from '@/hooks/useBubbles';
import {
  INPAINT_KEYS,
  useInpaintPage,
  usePageInpaintInfo,
  useRestoreBubbleInpaint,
  useRestoreInpaint,
} from '@/hooks/useInpaint';
import { PAGE_KEYS } from '@/hooks/usePages';
import { useJobProgress } from '@/hooks/useJobProgress';
import { BubbleOverlay } from '@/components/bubbles/BubbleOverlay';
import { BubbleList } from '@/components/bubbles/BubbleList';
import { DetectModal } from '@/components/bubbles/DetectModal';
import { InpaintModal } from '@/components/bubbles/InpaintModal';
import { WorkspaceTopBar } from '@/components/pages/WorkspaceTopBar';
import { WorkspaceCanvasToolbar } from '@/components/pages/WorkspaceCanvasToolbar';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import {
  formatFriendlyDetectError,
  formatFriendlyInpaintError,
} from '@/utils/bubbleLabels';
import {
  BboxTuple,
  clientXToSplitPercent,
  computeReorderFromClickSequence,
  computeSplitClipInset,
} from '@/utils/coordinates';

interface PagePreviewModalProps {
  pages: PageItem[];
  chapterId?: string;
  projectId?: string;
  sourceLanguage?: string | null;
  readingDirection?: ReadingDirection;
}

const MIN_RIGHT_PANEL_WIDTH = 300;
const MAX_RIGHT_PANEL_WIDTH = 560;
const DEFAULT_RIGHT_PANEL_WIDTH = 380;

export const PagePreviewModal: React.FC<PagePreviewModalProps> = ({
  pages,
  chapterId,
  projectId,
  sourceLanguage,
  readingDirection = 'rtl',
}) => {
  const queryClient = useQueryClient();
  const {
    previewPageId,
    setPreviewPageId,
    showPanelOverlay,
    toggleShowPanelOverlay,
    bubbleFilter,
    setBubbleFilter,
    editorToolMode,
    setEditorToolMode,
    inpaintViewMode,
    setInpaintViewMode,
    showInpaintMask,
    toggleShowInpaintMask,
    splitSliderPercent,
    setSplitSliderPercent,
    rightPanelTab,
    setRightPanelTab,
    selectedBubbleId,
    reorderClickSequence,
    pushReorderClick,
    resetReorderClicks,
    saveStatus,
    saveError,
    setSaveState,
  } = useUiStore();

  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [fitWidthMode, setFitWidthMode] = useState(false);
  const [isDraggingCanvas, setIsDraggingCanvas] = useState(false);
  const [isDraggingSplit, setIsDraggingSplit] = useState(false);
  const splitImageWrapperRef = useRef<HTMLDivElement | null>(null);
  const dragStartRef = useRef<{
    startX: number;
    startY: number;
    initPanX: number;
    initPanY: number;
  } | null>(null);

  const [isInspectorOpen, setIsInspectorOpen] = useState(true);
  const [rightPanelWidth, setRightPanelWidth] = useState(DEFAULT_RIGHT_PANEL_WIDTH);
  const [isResizingPanel, setIsResizingPanel] = useState(false);
  const resizeStartRef = useRef<{ startX: number; startWidth: number } | null>(null);

  const [isDetectModalOpen, setIsDetectModalOpen] = useState(false);
  const [detectError, setDetectError] = useState<string | null>(null);
  const [activeDetectJobId, setActiveDetectJobId] = useState<string | null>(null);

  const [isInpaintModalOpen, setIsInpaintModalOpen] = useState(false);
  const [inpaintModalForce, setInpaintModalForce] = useState(false);
  const [inpaintError, setInpaintError] = useState<string | null>(null);
  const [activeInpaintJobId, setActiveInpaintJobId] = useState<string | null>(null);
  const [activeAttachJobId, setActiveAttachJobId] = useState<string | null>(null);

  // Brief job completion / persistent job error notice (auto-hides ~2.5s on success, stays until dismissed on error)
  const [jobCompletionNotice, setJobCompletionNotice] = useState<{
    kind: 'success' | 'error';
    message: string;
  } | null>(null);

  const [confirmingRestore, setConfirmingRestore] = useState(false);
  const [purgeFilesOnRestore, setPurgeFilesOnRestore] = useState(false);

  const [autoOcrOnDraw, setAutoOcrOnDraw] = useState<boolean>(true);
  const [pendingLeaveAction, setPendingLeaveAction] = useState<{
    label: string;
    execute: () => void;
  } | null>(null);

  const currentIndex = pages.findIndex((p) => p.id === previewPageId);
  const currentPage = pages[currentIndex];
  const pageId = currentPage?.id || '';

  const { data: bubblesData, isLoading: isBubblesLoading } = usePageBubbles(
    currentPage?.id || null
  );
  const { data: inpaintInfo } = usePageInpaintInfo(currentPage?.id || null);
  const { data: providersData } = useProviders();
  const detectMutation = useDetectPage(pageId, chapterId);
  const inpaintMutation = useInpaintPage(pageId, chapterId);
  const restoreInpaintMutation = useRestoreInpaint(pageId, chapterId);
  const restoreBubbleMutation = useRestoreBubbleInpaint(pageId, chapterId);
  const updateBubbleMutation = useUpdateBubble(pageId);
  const detachFrameMutation = useDetachBubbleFrame(pageId);
  const attachFrameMutation = useAttachBubbleFrame(pageId);
  const attachPageMutation = useAttachPageBubbles(pageId);
  const createBubbleMutation = useCreateBubble(pageId);
  const deleteBubbleMutation = useDeleteBubble(pageId);
  const reorderMutation = useReorderBubbles(pageId);
  const jobProgress = useJobProgress(activeDetectJobId);
  const inpaintJobProgress = useJobProgress(activeInpaintJobId);
  const attachJobProgress = useJobProgress(activeAttachJobId);

  const ocrModelReady = useMemo(() => {
    if (!providersData?.providers) return false;
    const ocrProv = providersData.providers.find(
      (p) => p.name === providersData.default_ocr_provider_ja
    );
    return Boolean(ocrProv?.model_downloaded);
  }, [providersData]);

  // Handle Detect job completion/failure cleanly (clear progress bar & auto-hide success after ~2.5s)
  useEffect(() => {
    if (!activeDetectJobId) return;
    if (
      jobProgress.status === 'completed' ||
      jobProgress.status === 'failed' ||
      jobProgress.status === 'cancelled'
    ) {
      if (currentPage?.id) {
        queryClient.invalidateQueries({
          queryKey: BUBBLE_KEYS.byPage(currentPage.id),
        });
      }
      if (chapterId) {
        queryClient.invalidateQueries({
          queryKey: PAGE_KEYS.byChapter(chapterId),
        });
      }
      if (jobProgress.status === 'completed') {
        setJobCompletionNotice({
          kind: 'success',
          message: 'Đã hoàn tất nhận diện chữ trên trang.',
        });
      } else {
        setJobCompletionNotice({
          kind: 'error',
          message:
            jobProgress.errorMessage ||
            'Quá trình nhận diện chữ chưa hoàn thành.',
        });
      }
      setActiveDetectJobId(null);
    }
  }, [
    activeDetectJobId,
    jobProgress.status,
    jobProgress.errorMessage,
    currentPage?.id,
    chapterId,
    queryClient,
  ]);

  // Handle Inpaint job completion/failure cleanly (never leave 100% progress bar stuck beside stale banner)
  useEffect(() => {
    if (!activeInpaintJobId) return;
    if (
      inpaintJobProgress.status === 'completed' ||
      inpaintJobProgress.status === 'failed' ||
      inpaintJobProgress.status === 'cancelled'
    ) {
      if (currentPage?.id) {
        queryClient.invalidateQueries({
          queryKey: INPAINT_KEYS.byPage(currentPage.id),
        });
        queryClient.invalidateQueries({
          queryKey: BUBBLE_KEYS.byPage(currentPage.id),
        });
      }
      if (chapterId) {
        queryClient.invalidateQueries({
          queryKey: PAGE_KEYS.byChapter(chapterId),
        });
      }
      if (inpaintJobProgress.status === 'completed') {
        if (inpaintViewMode === 'original') {
          setInpaintViewMode('inpainted');
        }
        setJobCompletionNotice({
          kind: 'success',
          message: 'Đã hoàn tất xóa chữ trên trang.',
        });
      } else {
        setJobCompletionNotice({
          kind: 'error',
          message:
            inpaintJobProgress.errorMessage ||
            'Quá trình xóa chữ gặp sự cố hoặc đã bị hủy.',
        });
      }
      setActiveInpaintJobId(null);
    }
  }, [
    activeInpaintJobId,
    inpaintJobProgress.status,
    inpaintJobProgress.errorMessage,
    currentPage?.id,
    chapterId,
    queryClient,
    inpaintViewMode,
    setInpaintViewMode,
  ]);

  // Handle Attach Bubbles background job completion/failure cleanly
  useEffect(() => {
    if (!activeAttachJobId) return;
    if (
      attachJobProgress.status === 'completed' ||
      attachJobProgress.status === 'failed' ||
      attachJobProgress.status === 'cancelled'
    ) {
      if (currentPage?.id) {
        queryClient.invalidateQueries({
          queryKey: BUBBLE_KEYS.byPage(currentPage.id),
        });
        queryClient.invalidateQueries({
          queryKey: INPAINT_KEYS.byPage(currentPage.id),
        });
      }
      if (chapterId) {
        queryClient.invalidateQueries({
          queryKey: PAGE_KEYS.byChapter(chapterId),
        });
      }
      if (attachJobProgress.status === 'completed') {
        setJobCompletionNotice({
          kind: 'success',
          message: 'Đã hoàn tất gắn lại bóng thoại cho trang.',
        });
      } else {
        setJobCompletionNotice({
          kind: 'error',
          message:
            attachJobProgress.errorMessage ||
            'Không tìm thấy bóng thoại phù hợp hoặc tiến trình đã bị hủy.',
        });
      }
      setActiveAttachJobId(null);
    }
  }, [
    activeAttachJobId,
    attachJobProgress.status,
    attachJobProgress.errorMessage,
    currentPage?.id,
    chapterId,
    queryClient,
  ]);

  // Auto-hide short completion toast after ~2.5s; errors NEVER auto-hide
  useEffect(() => {
    if (!jobCompletionNotice || jobCompletionNotice.kind !== 'success') return;
    const timer = window.setTimeout(() => {
      setJobCompletionNotice(null);
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [jobCompletionNotice]);

  // Right panel drag resize effect
  useEffect(() => {
    if (!isResizingPanel) return;
    const onMove = (e: PointerEvent) => {
      if (!resizeStartRef.current) return;
      const dx = resizeStartRef.current.startX - e.clientX;
      const next = Math.max(
        MIN_RIGHT_PANEL_WIDTH,
        Math.min(MAX_RIGHT_PANEL_WIDTH, resizeStartRef.current.startWidth + dx)
      );
      setRightPanelWidth(next);
    };
    const onUp = () => {
      setIsResizingPanel(false);
      resizeStartRef.current = null;
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    return () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
  }, [isResizingPanel]);

  const inpaintResultMap = useMemo(() => {
    const map = new Map<
      string,
      NonNullable<typeof inpaintInfo>['bubbles'][number]
    >();
    for (const r of inpaintInfo?.bubbles || []) {
      map.set(r.bubble_id, r);
    }
    return map;
  }, [inpaintInfo?.bubbles]);

  const filteredBubbleIds = useMemo(() => {
    const list = bubblesData?.bubbles || [];
    if (bubbleFilter === 'all') return undefined;
    if (bubbleFilter === 'needs_review') {
      return new Set(
        list.filter((b) => b.needs_review || b.ocr_invalidated).map((b) => b.id)
      );
    }
    if (bubbleFilter === 'punctuation_only') {
      return new Set(list.filter((b) => Boolean(b.is_punctuation_only)).map((b) => b.id));
    }
    if (bubbleFilter === 'inpaint_needs_review') {
      return new Set(
        list
          .filter((b) => {
            const res = inpaintResultMap.get(b.id);
            return Boolean(
              res &&
                (res.skipped_for_risk ||
                  res.reverted_due_to_risk ||
                  res.quality_flag === 'needs_review' ||
                  res.quality_flag === 'failed')
            );
          })
          .map((b) => b.id)
      );
    }
    if (bubbleFilter === 'ignored') {
      return new Set(list.filter((b) => b.is_ignored).map((b) => b.id));
    }
    if (bubbleFilter === 'text_free') {
      return new Set(
        list
          .filter(
            (b) =>
              b.bubble_type === 'unknown' || b.geometry.source_class === 'text_free'
          )
          .map((b) => b.id)
      );
    }
    return undefined;
  }, [bubblesData?.bubbles, bubbleFilter, inpaintResultMap]);

  const attemptLeaveWithUnsavedCheck = React.useCallback(
    async (label: string, execute: () => void) => {
      const { saveStatus: curSaveStatus, flushPendingSave } =
        useUiStore.getState();
      if (curSaveStatus === 'saving') {
        setPendingLeaveAction({ label, execute });
        return;
      }
      if (curSaveStatus === 'dirty') {
        if (flushPendingSave) {
          const ok = await flushPendingSave();
          if (ok) {
            setPendingLeaveAction(null);
            execute();
            return;
          }
        }
        setPendingLeaveAction({ label, execute });
        return;
      }
      if (curSaveStatus === 'error') {
        setPendingLeaveAction({ label, execute });
        return;
      }
      setPendingLeaveAction(null);
      execute();
    },
    []
  );

  const handleClose = React.useCallback(() => {
    void attemptLeaveWithUnsavedCheck('đóng trình xem trang', () => {
      setPreviewPageId(null);
      setActiveDetectJobId(null);
      setDetectError(null);
      setActiveInpaintJobId(null);
      setActiveAttachJobId(null);
      setInpaintError(null);
      setJobCompletionNotice(null);
      setConfirmingRestore(false);
      setZoom(1);
      setPan({ x: 0, y: 0 });
    });
  }, [attemptLeaveWithUnsavedCheck, setPreviewPageId]);

  const handleSelectPageById = React.useCallback(
    (targetPageId: string, actionLabel: string) => {
      if (targetPageId === currentPage?.id) return;
      void attemptLeaveWithUnsavedCheck(actionLabel, () => {
        setPreviewPageId(targetPageId);
        setActiveDetectJobId(null);
        setDetectError(null);
        setActiveInpaintJobId(null);
        setActiveAttachJobId(null);
        setInpaintError(null);
        setJobCompletionNotice(null);
        setConfirmingRestore(false);
        setZoom(1);
        setPan({ x: 0, y: 0 });
      });
    },
    [attemptLeaveWithUnsavedCheck, currentPage?.id, setPreviewPageId]
  );

  const handlePrev = React.useCallback(() => {
    if (currentIndex <= 0) return;
    handleSelectPageById(pages[currentIndex - 1]!.id, 'chuyển sang trang trước');
  }, [currentIndex, handleSelectPageById, pages]);

  const handleNext = React.useCallback(() => {
    if (currentIndex >= pages.length - 1) return;
    handleSelectPageById(pages[currentIndex + 1]!.id, 'chuyển sang trang tiếp theo');
  }, [currentIndex, handleSelectPageById, pages]);

  // Global keyboard shortcuts (inactive inside form fields or open dialogs)
  useEffect(() => {
    const isEditableElement = (el: EventTarget | Element | null): boolean => {
      if (!el || !(el instanceof HTMLElement)) return false;
      if (
        el.tagName === 'INPUT' ||
        el.tagName === 'TEXTAREA' ||
        el.tagName === 'SELECT' ||
        el.isContentEditable
      ) {
        return true;
      }
      return Boolean(
        el.closest('input, textarea, select, [contenteditable="true"]')
      );
    };

    const hasModalOpen =
      isDetectModalOpen ||
      isInpaintModalOpen ||
      confirmingRestore ||
      Boolean(pendingLeaveAction);

    const handleKeyDown = (e: KeyboardEvent) => {
      if (
        !previewPageId ||
        hasModalOpen ||
        Boolean(document.querySelector('[role="dialog"]'))
      ) {
        return;
      }
      const isEditingText =
        isEditableElement(e.target) || isEditableElement(document.activeElement);

      if (e.key === 'Escape') {
        if (isEditingText) return;
        if (editorToolMode !== 'select') {
          setEditorToolMode('select');
          return;
        }
        handleClose();
        return;
      }

      if (isEditingText || e.ctrlKey || e.metaKey || e.altKey) return;

      if (e.key === 'ArrowLeft') {
        handlePrev();
      } else if (e.key === 'ArrowRight') {
        handleNext();
      } else if (e.key === 'v' || e.key === 'V') {
        setEditorToolMode('select');
      } else if (e.key === 'b' || e.key === 'B' || e.key === 'd' || e.key === 'D') {
        setEditorToolMode('draw');
      } else if (e.key === 'o' || e.key === 'O') {
        setEditorToolMode(editorToolMode === 'reorder' ? 'select' : 'reorder');
      } else if ((e.key === 'k' || e.key === 'K') && selectedBubbleId) {
        const targetBubble = bubblesData?.bubbles?.find(
          (b) => b.id === selectedBubbleId
        );
        if (targetBubble) {
          updateBubbleMutation.mutate({
            bubbleId: selectedBubbleId,
            data: { is_ignored: !targetBubble.is_ignored },
          });
        }
      } else if (e.key === 'Delete' && selectedBubbleId) {
        deleteBubbleMutation.mutate(selectedBubbleId);
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [
    previewPageId,
    isDetectModalOpen,
    isInpaintModalOpen,
    confirmingRestore,
    pendingLeaveAction,
    editorToolMode,
    selectedBubbleId,
    bubblesData?.bubbles,
    handleClose,
    handlePrev,
    handleNext,
    setEditorToolMode,
    updateBubbleMutation,
    deleteBubbleMutation,
  ]);

  const handleUpdateBbox = React.useCallback(
    (bubbleId: string, bbox: BboxTuple) => {
      updateBubbleMutation.mutate({
        bubbleId,
        data: { geometry: { bbox } },
      });
    },
    [updateBubbleMutation]
  );

  const handleCreateBox = React.useCallback(
    (bbox: BboxTuple) => {
      createBubbleMutation.mutate(
        {
          geometry: { bbox },
          bubble_type: 'speech',
          run_ocr: autoOcrOnDraw && ocrModelReady,
        },
        {
          onSuccess: () => {
            setEditorToolMode('select');
          },
        }
      );
    },
    [createBubbleMutation, autoOcrOnDraw, ocrModelReady, setEditorToolMode]
  );

  const handleReorderClick = React.useCallback(
    (bubbleId: string) => {
      const bubbles = bubblesData?.bubbles || [];
      if (reorderClickSequence.includes(bubbleId)) return;
      const nextSeq = [...reorderClickSequence, bubbleId];
      pushReorderClick(bubbleId);
      if (bubbles.length > 0 && nextSeq.length >= bubbles.length) {
        const orders = computeReorderFromClickSequence(bubbles, nextSeq);
        reorderMutation.mutate(orders, {
          onSuccess: () => {
            resetReorderClicks();
            setEditorToolMode('select');
          },
        });
      }
    },
    [
      bubblesData?.bubbles,
      reorderClickSequence,
      pushReorderClick,
      reorderMutation,
      resetReorderClicks,
      setEditorToolMode,
    ]
  );

  const handleMouseDown = (e: React.MouseEvent) => {
    if (e.button !== 0 || editorToolMode === 'draw') return;
    setIsDraggingCanvas(true);
    dragStartRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      initPanX: pan.x,
      initPanY: pan.y,
    };
  };

  const handleMouseMove = (e: React.MouseEvent) => {
    if (!isDraggingCanvas || !dragStartRef.current) return;
    const dx = e.clientX - dragStartRef.current.startX;
    const dy = e.clientY - dragStartRef.current.startY;
    setPan({
      x: dragStartRef.current.initPanX + dx,
      y: dragStartRef.current.initPanY + dy,
    });
  };

  const handleMouseUp = () => {
    setIsDraggingCanvas(false);
    dragStartRef.current = null;
  };

  const handleResetZoomPan = () => {
    setFitWidthMode(false);
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  const handleSetZoomPreset = (
    preset: '0.5' | '1' | '2' | 'fit-width' | 'fit-page'
  ) => {
    if (preset === 'fit-width') {
      setFitWidthMode(true);
      setZoom(1);
      setPan({ x: 0, y: 0 });
      return;
    }
    if (preset === 'fit-page') {
      setFitWidthMode(false);
      setZoom(1);
      setPan({ x: 0, y: 0 });
      return;
    }
    setZoom(Number(preset));
    setPan({ x: 0, y: 0 });
  };

  const handleRerunSingleBubble = React.useCallback(
    (
      bubbleId: string,
      opts: { method: InpaintMethod; dilate_px: number; allow_high_risk?: boolean }
    ) => {
      setInpaintError(null);
      setJobCompletionNotice(null);
      inpaintMutation.mutate(
        {
          bubble_ids: [bubbleId],
          method: opts.method,
          dilate_px: opts.dilate_px,
          force: true,
          ...(opts.allow_high_risk ? { allow_high_risk: true } : {}),
        },
        {
          onSuccess: (job) => {
            setActiveInpaintJobId(job.id);
          },
          onError: (err) => {
            setInpaintError(
              formatFriendlyInpaintError(err, 'Không thể xóa lại chữ cho vùng này.')
            );
          },
        }
      );
    },
    [inpaintMutation]
  );

  const handleRestoreSingleBubble = React.useCallback(
    (bubbleId: string) => {
      setInpaintError(null);
      restoreBubbleMutation.mutate(bubbleId, {
        onSuccess: () => {
          setJobCompletionNotice({
            kind: 'success',
            message: 'Đã hoàn tác xóa chữ cho vùng đã chọn.',
          });
        },
        onError: (err) => {
          setInpaintError(
            formatFriendlyInpaintError(err, 'Không thể hoàn tác xóa vùng này.')
          );
        },
      });
    },
    [restoreBubbleMutation]
  );

  const handleDetachBubbleFrame = React.useCallback(
    (bubbleId: string) => {
      setInpaintError(null);
      detachFrameMutation.mutate(bubbleId, {
        onSuccess: () => {
          setJobCompletionNotice({
            kind: 'success',
            message: 'Đã đánh dấu khung này không thuộc bóng thoại nào.',
          });
        },
        onError: (err) => {
          setJobCompletionNotice({
            kind: 'error',
            message:
              err instanceof Error
                ? err.message
                : 'Không thể tách khung khỏi bóng thoại.',
          });
        },
      });
    },
    [detachFrameMutation]
  );

  const handleAttachBubbleFrame = React.useCallback(
    (bubbleId: string) => {
      setInpaintError(null);
      setJobCompletionNotice(null);
      attachFrameMutation.mutate(bubbleId, {
        onSuccess: (job) => {
          setActiveAttachJobId(job.id);
        },
        onError: (err) => {
          setJobCompletionNotice({
            kind: 'error',
            message:
              err instanceof Error
                ? err.message
                : 'Không thể bắt đầu gắn lại bóng thoại.',
          });
        },
      });
    },
    [attachFrameMutation]
  );

  const handleAttachPageBubbles = React.useCallback(() => {
    setInpaintError(null);
    setJobCompletionNotice(null);
    attachPageMutation.mutate(undefined, {
      onSuccess: (job) => {
        setActiveAttachJobId(job.id);
      },
      onError: (err) => {
        setJobCompletionNotice({
          kind: 'error',
          message:
            err instanceof Error
              ? err.message
              : 'Không thể bắt đầu gắn lại bóng thoại cho trang này.',
        });
      },
    });
  }, [attachPageMutation]);

  const handleInpaintSelectedBubbles = React.useCallback(
    (bubbleIds: string[], opts: { method: InpaintMethod; dilate_px: number }) => {
      if (bubbleIds.length === 0) return;
      setInpaintError(null);
      setJobCompletionNotice(null);
      const hasRiskyConfirmed = bubbleIds.some((id) => {
        const b = bubblesData?.bubbles?.find((x) => x.id === id);
        if (!b) return false;
        const res = inpaintResultMap.get(id);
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
      });
      inpaintMutation.mutate(
        {
          bubble_ids: bubbleIds,
          method: opts.method,
          dilate_px: opts.dilate_px,
          force: true,
          ...(hasRiskyConfirmed ? { allow_high_risk: true } : {}),
        },
        {
          onSuccess: (job) => {
            setActiveInpaintJobId(job.id);
          },
          onError: (err) => {
            setInpaintError(
              formatFriendlyInpaintError(err, 'Không thể xóa chữ các vùng đã chọn.')
            );
          },
        }
      );
    },
    [bubblesData?.bubbles, inpaintMutation, inpaintResultMap]
  );

  const handleExportPageJson = React.useCallback(() => {
    if (!currentPage) return;
    const payload = {
      page: {
        id: currentPage.id,
        page_number: currentPage.page_number,
        width: currentPage.width,
        height: currentPage.height,
        original_filename: currentPage.original_filename,
      },
      bubbles: bubblesData?.bubbles || [],
      panels: bubblesData?.panels || [],
      inpaint: inpaintInfo || null,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `page_${String(currentPage.page_number).padStart(4, '0')}_data.json`;
    a.click();
    URL.revokeObjectURL(url);
  }, [currentPage, bubblesData, inpaintInfo]);

  useEffect(() => {
    if (!isDraggingSplit || !currentPage) return;
    const handleMove = (e: PointerEvent) => {
      const boxEl = splitImageWrapperRef.current;
      if (!boxEl) return;
      const pct = clientXToSplitPercent(
        e.clientX,
        boxEl.getBoundingClientRect(),
        currentPage.width,
        currentPage.height
      );
      setSplitSliderPercent(pct);
    };
    const handleUp = () => setIsDraggingSplit(false);
    window.addEventListener('pointermove', handleMove);
    window.addEventListener('pointerup', handleUp);
    return () => {
      window.removeEventListener('pointermove', handleMove);
      window.removeEventListener('pointerup', handleUp);
    };
  }, [isDraggingSplit, currentPage, setSplitSliderPercent]);

  const activeInpaintNeedsReviewCount = React.useMemo(() => {
    if (!inpaintInfo?.has_inpainted) return 0;
    if (!bubblesData?.bubbles) return inpaintInfo.needs_review_count ?? 0;
    const ignoredIds = new Set(
      bubblesData.bubbles.filter((b) => b.is_ignored).map((b) => b.id)
    );
    if (inpaintInfo.bubbles && inpaintInfo.bubbles.length > 0) {
      return inpaintInfo.bubbles.filter(
        (r) =>
          !ignoredIds.has(r.bubble_id) &&
          (r.skipped_for_risk ||
            r.reverted_due_to_risk ||
            r.quality_flag === 'needs_review' ||
            r.quality_flag === 'failed')
      ).length;
    }
    return inpaintInfo.needs_review_count ?? 0;
  }, [bubblesData?.bubbles, inpaintInfo]);

  if (!previewPageId || !currentPage) return null;

  const imageUrl = pagesApi.getImageUrl(currentPage.id);
  const hasInpainted = Boolean(inpaintInfo?.has_inpainted && inpaintInfo?.inpainted_url);
  const effectiveViewMode = hasInpainted ? inpaintViewMode : 'original';
  const inpaintedUrl = hasInpainted
    ? pagesApi.getInpaintedUrl(currentPage.id, inpaintInfo?.active_version)
    : null;
  const maskUrl =
    hasInpainted && inpaintInfo?.has_mask
      ? pagesApi.getMaskUrl(currentPage.id, inpaintInfo?.active_version)
      : null;

  const lowRes = Boolean(
    bubblesData ? bubblesData.low_resolution : currentPage.low_resolution
  );
  const lowResWarning =
    bubblesData?.low_resolution_warning ?? currentPage.low_resolution_warning ?? null;

  // Exclude duplicate low-resolution warning from floating canvas list (TopBar chip is sole primary source)
  const nonDuplicateCanvasWarnings = (bubblesData?.warnings || []).filter(
    (w) => !/^low resolution/i.test(w.trim())
  );

  const pageBubbleSummary = (() => {
    const activeBubbles = (bubblesData?.bubbles || []).filter((b) => !b.is_ignored);
    const noBubbleCountByType: Partial<Record<BubbleType, number>> = {};
    const complexBgCountByType: Partial<Record<BubbleType, number>> = {};
    for (const b of activeBubbles) {
      const t = b.bubble_type;
      const lacksBubbleFrame =
        b.geometry.bubble_bbox === null ||
        (!b.geometry.bubble_bbox &&
          (b.geometry.source_class === 'text_free' ||
            b.geometry.source_class === 'text_bubble' ||
            b.bubble_type === 'unknown'));
      if (lacksBubbleFrame) {
        noBubbleCountByType[t] = (noBubbleCountByType[t] ?? 0) + 1;
      }
      if (inpaintResultMap.get(b.id)?.region_class === 'complex_bg') {
        complexBgCountByType[t] = (complexBgCountByType[t] ?? 0) + 1;
      }
    }
    return {
      speechNarrationCount: activeBubbles.filter(
        (b) => b.bubble_type === 'speech' || b.bubble_type === 'narration'
      ).length,
      sfxCount: activeBubbles.filter((b) => b.bubble_type === 'sfx').length,
      unknownCount: activeBubbles.filter((b) => b.bubble_type === 'unknown').length,
      ignoredCount: bubblesData?.ignored_count ?? 0,
      noBubbleCountByType,
      complexBgCountByType,
    };
  })();

  const riskSkippedCount =
    inpaintInfo?.risk_skipped_count ??
    inpaintInfo?.risk_skipped_ids?.length ??
    (inpaintInfo?.bubbles || []).filter((b) => b.skipped_for_risk).length;

  const isDetectRunning =
    detectMutation.isPending ||
    (Boolean(activeDetectJobId) &&
      (jobProgress.status === 'pending' || jobProgress.status === 'running'));

  const isInpaintRunning =
    inpaintMutation.isPending ||
    (Boolean(activeInpaintJobId) &&
      (inpaintJobProgress.status === 'pending' ||
        inpaintJobProgress.status === 'running'));

  const isAttachRunning =
    attachFrameMutation.isPending ||
    attachPageMutation.isPending ||
    (Boolean(activeAttachJobId) &&
      (attachJobProgress.status === 'pending' ||
        attachJobProgress.status === 'running'));

  const showActiveProgress = Boolean(
    activeInpaintJobId || activeDetectJobId || activeAttachJobId
  );
  const activeProg = activeInpaintJobId
    ? inpaintJobProgress
    : activeAttachJobId
    ? attachJobProgress
    : jobProgress;
  const activeProgLabel = activeInpaintJobId
    ? `Đang xóa chữ trang ${currentPage.page_number}`
    : activeAttachJobId
    ? `Đang gắn lại bóng thoại trang ${currentPage.page_number}`
    : `Đang nhận diện chữ trang ${currentPage.page_number}`;

  return (
    <div
      data-testid="page-workspace-root"
      className="fixed inset-0 h-screen min-h-0 overflow-hidden z-50 flex flex-col bg-paper select-none"
    >
      {/* Row 1: Primary Flow Top Bar */}
      <WorkspaceTopBar
        currentPage={currentPage}
        currentIndex={currentIndex}
        totalPages={pages.length}
        lowRes={lowRes}
        lowResWarning={lowResWarning}
        saveStatus={saveStatus}
        saveError={saveError}
        totalBubblesCount={bubblesData?.total_count ?? 0}
        hasInpainted={hasInpainted}
        isDetectRunning={isDetectRunning}
        isInpaintRunning={isInpaintRunning}
        brokenSpeechCount={
          (bubblesData?.bubbles || []).filter(
            (b) =>
              !b.is_ignored &&
              (b.bubble_type === 'speech' || b.bubble_type === 'narration') &&
              !b.geometry.bubble_bbox &&
              !b.geometry.manual_no_bubble
          ).length
        }
        isAttachBubblesPending={isAttachRunning}
        onAttachPageBubbles={handleAttachPageBubbles}
        onPrevPage={handlePrev}
        onNextPage={handleNext}
        onOpenDetectModal={() => {
          setDetectError(null);
          setIsDetectModalOpen(true);
        }}
        onOpenInpaintModal={(force) => {
          setInpaintError(null);
          setInpaintModalForce(force);
          setIsInpaintModalOpen(true);
        }}
        onOpenRestoreDialog={() => setConfirmingRestore(true)}
        onExportPageJson={handleExportPageJson}
        onSelectRightTab={(tab) => {
          setRightPanelTab(tab);
          setIsInspectorOpen(true);
        }}
        onClose={handleClose}
      />

      {/* Row 2: Canvas View & Edit Tools Toolbar */}
      <WorkspaceCanvasToolbar
        editorToolMode={editorToolMode}
        onSelectToolMode={setEditorToolMode}
        autoOcrOnDraw={autoOcrOnDraw}
        onChangeAutoOcrOnDraw={setAutoOcrOnDraw}
        ocrModelReady={ocrModelReady}
        hasInpainted={hasInpainted}
        inpaintedCount={inpaintInfo?.inpainted_count ?? 0}
        inpaintNeedsReviewCount={activeInpaintNeedsReviewCount}
        onClickInpaintReviewChip={() => {
          setRightPanelTab('bubbles');
          setIsInspectorOpen(true);
          if (activeInpaintNeedsReviewCount > 0) {
            setBubbleFilter('inpaint_needs_review');
          } else {
            setBubbleFilter('all');
          }
        }}
        effectiveViewMode={effectiveViewMode}
        onChangeViewMode={setInpaintViewMode}
        splitSliderPercent={splitSliderPercent}
        onChangeSplitPercent={setSplitSliderPercent}
        maskUrl={maskUrl}
        showInpaintMask={showInpaintMask}
        onToggleInpaintMask={toggleShowInpaintMask}
        showPanelOverlay={showPanelOverlay}
        panelCount={bubblesData?.panels?.length ?? 0}
        onTogglePanelOverlay={toggleShowPanelOverlay}
        zoom={zoom}
        fitWidthMode={fitWidthMode}
        onZoomOut={() => setZoom((z) => Math.max(0.2, +(z - 0.2).toFixed(2)))}
        onZoomIn={() => setZoom((z) => Math.min(4, +(z + 0.2).toFixed(2)))}
        onSetZoomPreset={handleSetZoomPreset}
        onResetZoomPan={handleResetZoomPan}
        isInspectorOpen={isInspectorOpen}
        onToggleInspector={() => setIsInspectorOpen((v) => !v)}
      />

      {/* Single Running Job Progress Bar (auto-clears on completion, never stuck at 100%) */}
      {showActiveProgress && (
        <div
          data-testid="page-inpaint-progress"
          className="px-3 py-1 bg-surface border-b-2 border-ink text-xs space-y-1 shrink-0"
        >
          <div className="flex items-center justify-between font-bold">
            <span className="flex items-center gap-2">
              <Eraser className="w-3.5 h-3.5 text-primary" />
              <span>{activeProgLabel}:</span>
              <span className="font-mono">{activeProg.progress}%</span>
            </span>
            {(activeProg.status === 'pending' || activeProg.status === 'running') && (
              <button
                type="button"
                onClick={activeProg.cancelJob}
                disabled={activeProg.isCancelling}
                className="btn-manga bg-danger text-white text-[11px] px-2 py-0.5 flex items-center gap-1"
              >
                <Ban className="w-3 h-3" />
                <span>Hủy</span>
              </button>
            )}
          </div>
          <div className="w-full h-1.5 rounded bg-paper border border-ink overflow-hidden">
            <div
              className="h-full bg-primary transition-all duration-200"
              style={{ width: `${activeProg.progress}%` }}
            />
          </div>
        </div>
      )}

      {/* Brief Job Result Notice (success auto-hides ~2.5s; error persists until dismissed) */}
      {!showActiveProgress && jobCompletionNotice && (
        <div
          data-testid="job-completion-notice"
          role={jobCompletionNotice.kind === 'error' ? 'alert' : 'status'}
          className={`px-3 py-1 border-b-2 text-xs font-bold flex items-center justify-between gap-2 shrink-0 ${
            jobCompletionNotice.kind === 'error'
              ? 'bg-red-50 border-red-500 text-red-900'
              : 'bg-green-50 border-green-600 text-green-950'
          }`}
        >
          <span className="flex items-center gap-1.5">
            {jobCompletionNotice.kind === 'error' ? (
              <AlertTriangle className="w-3.5 h-3.5 text-red-600 shrink-0" />
            ) : (
              <Check className="w-3.5 h-3.5 text-green-700 shrink-0" />
            )}
            <span>{jobCompletionNotice.message}</span>
          </span>
          <button
            type="button"
            onClick={() => setJobCompletionNotice(null)}
            aria-label="Đóng thông báo"
            className="p-0.5 rounded hover:bg-surface"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Single Invalidated Inpaint Banner (sole trigger for stale rerun) */}
      {hasInpainted && inpaintInfo?.invalidated && (
        <div
          role="alert"
          data-testid="inpaint-invalidated-banner"
          className="px-3 py-1 bg-amber-100 border-b-2 border-amber-600 text-amber-950 text-xs font-bold flex items-center justify-between gap-2 shrink-0"
        >
          <span className="flex items-center gap-1.5 truncate">
            <AlertTriangle className="w-3.5 h-3.5 text-amber-700 shrink-0" />
            <span>Kết quả xóa chữ đã hết hiệu lực do khung, nội dung hoặc thuật toán đã thay đổi.</span>
          </span>
          <button
            type="button"
            onClick={() => {
              setInpaintError(null);
              setInpaintModalForce(true);
              setIsInpaintModalOpen(true);
            }}
            className="btn-manga bg-primary text-white text-[11px] px-2.5 py-0.5 shrink-0"
          >
            Chạy lại
          </button>
        </div>
      )}

      {/* Non-silent skipped high-risk regions banner */}
      {hasInpainted && riskSkippedCount > 0 && (
        <div
          role="status"
          data-testid="inpaint-risk-skipped-banner"
          className="px-3 py-1 bg-orange-50 border-b-2 border-orange-500 text-orange-950 text-xs font-bold flex items-center justify-between gap-2 shrink-0"
        >
          <span className="flex items-center gap-1.5 truncate">
            <AlertTriangle className="w-3.5 h-3.5 text-orange-600 shrink-0" />
            <span>
              {riskSkippedCount} vùng chưa xóa vì có rủi ro làm mất nét vẽ hoặc viền bóng thoại.
            </span>
          </span>
          <button
            type="button"
            onClick={() => {
              setRightPanelTab('bubbles');
              setIsInspectorOpen(true);
              setBubbleFilter('inpaint_needs_review');
            }}
            className="btn-manga bg-paper text-ink hover:bg-surface text-[11px] px-2.5 py-0.5 shrink-0"
          >
            Xem &amp; xác nhận từng vùng
          </button>
        </div>
      )}

      {inpaintError && !isInpaintModalOpen && (
        <div className="px-3 py-1 bg-red-50 border-b-2 border-red-500 text-red-900 text-xs font-bold flex items-center justify-between shrink-0">
          <span>{inpaintError}</span>
          <button
            type="button"
            onClick={() => setInpaintError(null)}
            className="underline"
          >
            Đóng
          </button>
        </div>
      )}

      {bubblesData?.language_mismatch_warning && (
        <div
          role="status"
          data-testid="page-language-mismatch-notice"
          className="px-3 py-1 bg-amber-50/90 border-b border-amber-400 text-amber-950 text-[11px] font-medium flex items-center justify-between gap-2 shrink-0"
        >
          <span className="flex items-center gap-1.5 truncate">
            <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
            <span>{bubblesData.language_mismatch_warning}</span>
          </span>
          {projectId && (
            <a
              href={`/projects/${projectId}`}
              className="font-bold underline text-amber-900 hover:text-ink shrink-0"
            >
              Sửa ngôn ngữ dự án
            </a>
          )}
        </div>
      )}

      {/* Main 3-Column Page Workspace: min-h-0 ensures right list scrolls cleanly at 1366x768 */}
      <div className="flex-1 min-h-0 flex overflow-hidden relative">
        {/* Left Column: Page Thumbnail Strip (keeps !N badge as sole cross-page signal) */}
        <aside
          data-testid="workspace-page-strip"
          aria-label="Dải trang trong chapter"
          className="hidden sm:flex w-28 md:w-32 shrink-0 min-h-0 flex-col border-r-2 border-ink bg-paper overflow-y-auto p-1.5 space-y-1.5"
        >
          <div className="text-[10px] font-display font-extrabold uppercase text-ink-soft px-1">
            Trang ({pages.length})
          </div>
          {pages.map((p) => {
            const isCurrent = p.id === currentPage.id;
            return (
              <button
                key={p.id}
                type="button"
                data-testid={`page-strip-item-${p.id}`}
                onClick={() =>
                  handleSelectPageById(p.id, `chuyển sang trang ${p.page_number}`)
                }
                className={`w-full text-left p-1 rounded border-2 transition space-y-0.5 ${
                  isCurrent
                    ? 'border-ink bg-accent-yellow shadow-hard-xs'
                    : 'border-ink/30 bg-surface hover:border-ink'
                }`}
              >
                <div className="relative aspect-[3/4] w-full rounded border border-ink overflow-hidden bg-paper">
                  <img
                    src={pagesApi.getThumbnailUrl(p.id)}
                    alt={`Thumb #${p.page_number}`}
                    loading="lazy"
                    decoding="async"
                    className="w-full h-full object-contain"
                  />
                  <span className="absolute top-0.5 left-0.5 px-1 rounded bg-ink text-paper text-[9px] font-mono font-extrabold">
                    #{p.page_number}
                  </span>
                  {(p.needs_review_count ?? 0) > 0 && (
                    <span
                      data-testid={`page-strip-badge-${p.id}`}
                      className="absolute top-0.5 right-0.5 px-1 rounded bg-orange-600 text-white text-[9px] font-mono font-bold"
                      title={`${p.needs_review_count} vùng cần xem lại chữ`}
                    >
                      !{p.needs_review_count}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </aside>

        {/* Center Column: Neutral Canvas Area (bg-canvas token; no floating inpaint summary pill) */}
        <div className="flex-1 min-w-0 min-h-0 relative flex overflow-hidden">
          <button
            type="button"
            onClick={handlePrev}
            disabled={currentIndex <= 0}
            className="absolute left-2.5 top-1/2 -translate-y-1/2 p-2 rounded-md bg-surface border-2 border-ink text-ink shadow-hard hover:translate-x-0.5 transition disabled:opacity-20 z-20"
            title="Trang trước (←)"
          >
            <ChevronLeft className="w-4 h-4" />
          </button>

          <div
            data-testid="workspace-canvas"
            className={`flex-1 relative flex justify-center bg-canvas bg-clean ${
              fitWidthMode ? 'overflow-y-auto overflow-x-hidden items-start py-6' : 'overflow-hidden items-center'
            } ${
              editorToolMode === 'draw'
                ? 'cursor-crosshair'
                : isDraggingCanvas
                ? 'cursor-grabbing'
                : 'cursor-grab'
            }`}
            onMouseDown={handleMouseDown}
            onMouseMove={handleMouseMove}
            onMouseUp={handleMouseUp}
          >
            {nonDuplicateCanvasWarnings.length > 0 && (
              <div className="absolute top-2.5 left-12 z-10 flex flex-col gap-1 max-w-md pointer-events-auto">
                {nonDuplicateCanvasWarnings.map((w, i) => (
                  <div
                    key={i}
                    className="px-2 py-0.5 text-[11px] font-bold rounded border-2 border-amber-500 bg-amber-50 text-amber-950 flex items-center gap-1.5 shadow-hard-xs"
                  >
                    <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}

            {/* Shared Scaled & Panned Container */}
            <div
              data-testid="preview-transform-container"
              className="relative transition-transform duration-75 ease-out select-none"
              style={{
                transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
                transformOrigin: fitWidthMode ? 'top center' : 'center center',
                willChange: 'transform',
              }}
            >
              <div ref={splitImageWrapperRef} className="relative isolate">
                <img
                  src={imageUrl}
                  alt={`Trang ${currentPage.page_number}`}
                  decoding="async"
                  className={`rounded border-2 border-ink shadow-hard-lg object-contain block bg-surface pointer-events-none ${
                    fitWidthMode
                      ? 'w-[720px] max-w-[85vw] h-auto'
                      : 'max-h-[78vh] max-w-[75vw]'
                  }`}
                  draggable={false}
                />

                {hasInpainted && effectiveViewMode !== 'original' && inpaintedUrl && (
                  <img
                    src={inpaintedUrl}
                    alt={`Trang ${currentPage.page_number} đã xóa chữ`}
                    data-testid="inpainted-image-layer"
                    decoding="async"
                    className="absolute inset-0 w-full h-full object-contain rounded pointer-events-none select-none"
                    style={
                      effectiveViewMode === 'split'
                        ? { clipPath: computeSplitClipInset(splitSliderPercent) }
                        : undefined
                    }
                    draggable={false}
                  />
                )}

                {hasInpainted && effectiveViewMode === 'split' && (
                  <div
                    data-testid="split-divider-line"
                    className="absolute inset-y-0 w-0.5 bg-primary z-20"
                    style={{ left: `${splitSliderPercent}%` }}
                  >
                    <button
                      type="button"
                      data-testid="split-divider-handle"
                      aria-label="Kéo thanh so sánh trước sau trên ảnh"
                      onPointerDown={(e) => {
                        e.stopPropagation();
                        setIsDraggingSplit(true);
                      }}
                      className="pointer-events-auto cursor-ew-resize -translate-x-1/2 top-1/2 -translate-y-1/2 relative w-6 h-8 rounded border-2 border-ink bg-primary text-white text-[10px] font-extrabold shadow-hard-xs flex items-center justify-center"
                    >
                      ↔
                    </button>
                  </div>
                )}

                {hasInpainted && showInpaintMask && maskUrl && (
                  <img
                    src={maskUrl}
                    alt={`Mặt nạ xóa chữ trang ${currentPage.page_number}`}
                    data-testid="inpaint-mask-layer"
                    decoding="async"
                    className="absolute inset-0 w-full h-full object-contain rounded pointer-events-none select-none opacity-75"
                    style={{ mixBlendMode: 'difference' }}
                    draggable={false}
                  />
                )}
              </div>

              {bubblesData?.bubbles && (
                <BubbleOverlay
                  width={currentPage.width}
                  height={currentPage.height}
                  bubbles={bubblesData.bubbles}
                  panels={bubblesData.panels || []}
                  inpaintResults={inpaintInfo?.bubbles}
                  filteredBubbleIds={filteredBubbleIds}
                  zoom={zoom}
                  onUpdateBbox={handleUpdateBbox}
                  onCreateBox={handleCreateBox}
                  onReorderClick={handleReorderClick}
                  onDetachBubbleFrame={handleDetachBubbleFrame}
                  onAttachBubbleFrame={handleAttachBubbleFrame}
                />
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={handleNext}
            disabled={currentIndex >= pages.length - 1}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 p-2 rounded-md bg-surface border-2 border-ink text-ink shadow-hard hover:-translate-x-0.5 transition disabled:opacity-20 z-20"
            title="Trang sau (→)"
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>

        {/* Right Column: Resizable Expanded Panel OR Narrow Collapsed Strip */}
        {isInspectorOpen ? (
          <aside
            data-testid="workspace-right-panel"
            style={{ width: `${rightPanelWidth}px` }}
            className="relative h-full min-h-0 overflow-hidden flex-shrink-0 z-20 flex flex-col border-l-2 border-ink bg-surface"
          >
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="Kéo đổi chiều rộng cột vùng chữ"
              data-testid="workspace-right-resizer"
              onPointerDown={(e) => {
                e.preventDefault();
                resizeStartRef.current = {
                  startX: e.clientX,
                  startWidth: rightPanelWidth,
                };
                setIsResizingPanel(true);
              }}
              className="absolute left-0 inset-y-0 w-1.5 -translate-x-1/2 cursor-col-resize hover:bg-primary/40 z-30"
              title="Kéo để thay đổi độ rộng"
            />

            <div
              data-testid="workspace-right-tabs"
              role="tablist"
              className="flex border-b-2 border-ink bg-paper p-1 gap-1 text-xs font-bold shrink-0"
            >
              {(
                [
                  { id: 'bubbles', label: 'Vùng chữ' },
                  { id: 'translate', label: 'Dịch' },
                  { id: 'style', label: 'Kiểu' },
                ] as const
              ).map((t) => {
                const active = rightPanelTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setRightPanelTab(t.id)}
                    className={`flex-1 py-1 px-2 rounded border transition ${
                      active
                        ? 'bg-ink text-paper border-ink shadow-hard-xs'
                        : 'bg-surface text-ink border-ink/30 hover:border-ink'
                    }`}
                  >
                    {t.label}
                  </button>
                );
              })}
            </div>

            <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
              {rightPanelTab === 'bubbles' ? (
                <BubbleList
                  pageId={currentPage.id}
                  bubblesData={bubblesData}
                  inpaintInfo={inpaintInfo}
                  onRerunBubbleInpaint={handleRerunSingleBubble}
                  onRestoreBubbleInpaint={handleRestoreSingleBubble}
                  isRestoreBubblePending={restoreBubbleMutation.isPending}
                  onAttachBubbleFrame={handleAttachBubbleFrame}
                  isAttachFramePending={isAttachRunning}
                  onInpaintSelectedBubbles={handleInpaintSelectedBubbles}
                  isInpaintPending={isInpaintRunning}
                  isLoading={isBubblesLoading}
                  readingDirection={readingDirection}
                />
              ) : rightPanelTab === 'translate' ? (
                <div
                  data-testid="workspace-tab-translate-placeholder"
                  className="p-6 h-full flex flex-col items-center justify-center text-center space-y-2 bg-paper"
                >
                  <span className="badge-manga bg-accent-yellow text-ink">
                    Sắp có
                  </span>
                  <h4 className="font-display font-extrabold text-sm text-ink">
                    Dịch thuật ngữ cảnh
                  </h4>
                  <p className="text-xs text-ink-soft max-w-xs">
                    Chức năng dịch từng vùng chữ và giữ nhất quán xưng hô toàn truyện sẽ sớm ra mắt.
                  </p>
                </div>
              ) : (
                <div
                  data-testid="workspace-tab-style-placeholder"
                  className="p-6 h-full flex flex-col items-center justify-center text-center space-y-2 bg-paper"
                >
                  <span className="badge-manga bg-accent-blue text-white">
                    Sắp có
                  </span>
                  <h4 className="font-display font-extrabold text-sm text-ink">
                    Kiểu chữ &amp; Chèn chữ
                  </h4>
                  <p className="text-xs text-ink-soft max-w-xs">
                    Tùy chỉnh phông chữ, kích cỡ, căn lề và xuất trang hoàn chỉnh sẽ sớm ra mắt.
                  </p>
                </div>
              )}
            </div>
          </aside>
        ) : (
          <aside
            data-testid="workspace-right-collapsed-bar"
            aria-label="Thanh thu gọn cột vùng chữ"
            className="w-11 h-full flex-shrink-0 z-20 flex flex-col items-center py-2 gap-2 border-l-2 border-ink bg-surface"
          >
            <button
              type="button"
              onClick={() => setIsInspectorOpen(true)}
              className="p-1.5 rounded border border-ink bg-paper hover:bg-accent-yellow text-ink"
              title="Mở bảng vùng chữ"
              aria-label="Mở bảng vùng chữ"
            >
              <PanelRightOpen className="w-4 h-4" />
            </button>
            <div className="w-6 border-t border-ink/20" />
            <button
              type="button"
              onClick={() => {
                setRightPanelTab('bubbles');
                setIsInspectorOpen(true);
              }}
              className={`p-1.5 rounded border ${
                rightPanelTab === 'bubbles'
                  ? 'bg-ink text-paper border-ink'
                  : 'bg-paper text-ink border-ink/30 hover:border-ink'
              }`}
              title="Vùng chữ"
            >
              <MessageSquare className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => {
                setRightPanelTab('translate');
                setIsInspectorOpen(true);
              }}
              className={`p-1.5 rounded border ${
                rightPanelTab === 'translate'
                  ? 'bg-ink text-paper border-ink'
                  : 'bg-paper text-ink border-ink/30 hover:border-ink'
              }`}
              title="Dịch (Sắp có)"
            >
              <Languages className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => {
                setRightPanelTab('style');
                setIsInspectorOpen(true);
              }}
              className={`p-1.5 rounded border ${
                rightPanelTab === 'style'
                  ? 'bg-ink text-paper border-ink'
                  : 'bg-paper text-ink border-ink/30 hover:border-ink'
              }`}
              title="Kiểu chữ (Sắp có)"
            >
              <Type className="w-4 h-4" />
            </button>
          </aside>
        )}
      </div>

      {/* Centered Dialogs */}
      <DetectModal
        isOpen={isDetectModalOpen}
        onClose={() => setIsDetectModalOpen(false)}
        onConfirm={(mode: DetectMode) => {
          setDetectError(null);
          setJobCompletionNotice(null);
          detectMutation.mutate(
            { mode },
            {
              onSuccess: (job) => {
                setActiveDetectJobId(job.id);
                setIsDetectModalOpen(false);
              },
              onError: (err) => {
                setDetectError(
                  formatFriendlyDetectError(
                    err,
                    'Không thể bắt đầu nhận diện chữ.'
                  )
                );
              },
            }
          );
        }}
        isPending={detectMutation.isPending}
        errorMessage={detectError}
        title={`Nhận diện lại chữ trang ${currentPage.page_number}`}
        providersData={providersData}
        sourceLanguage={sourceLanguage ?? bubblesData?.project_source_language}
        projectId={projectId}
      />

      <InpaintModal
        isOpen={isInpaintModalOpen}
        onClose={() => setIsInpaintModalOpen(false)}
        onConfirm={(payload: InpaintJobRequest) => {
          setInpaintError(null);
          setJobCompletionNotice(null);
          inpaintMutation.mutate(payload, {
            onSuccess: (job) => {
              setActiveInpaintJobId(job.id);
              setIsInpaintModalOpen(false);
            },
            onError: (err) => {
              setInpaintError(
                formatFriendlyInpaintError(err, 'Không thể bắt đầu xóa chữ.')
              );
            },
          });
        }}
        isPending={inpaintMutation.isPending}
        errorMessage={inpaintError}
        title={`Xóa chữ trang ${currentPage.page_number}`}
        providersData={providersData}
        defaultForce={inpaintModalForce}
        isInvalidated={Boolean(hasInpainted && inpaintInfo?.invalidated)}
        bubbleSummary={pageBubbleSummary}
      />

      <ConfirmDialog
        isOpen={confirmingRestore}
        onCancel={() => setConfirmingRestore(false)}
        onConfirm={() => {
          restoreInpaintMutation.mutate(
            { purge_files: purgeFilesOnRestore },
            {
              onSuccess: () => {
                setConfirmingRestore(false);
                setPurgeFilesOnRestore(false);
              },
            }
          );
        }}
        title={`Khôi phục trang ${currentPage.page_number} về ảnh gốc?`}
        description="Trang sẽ quay lại hiển thị ảnh gốc ban đầu trước khi xóa chữ."
        confirmLabel="Xác nhận khôi phục"
        cancelLabel="Hủy"
        tone="danger"
        hasChoices={true}
        isPending={restoreInpaintMutation.isPending}
        testId="restore-confirm-dialog"
      >
        <label className="p-2.5 rounded border border-ink/30 bg-paper flex items-center gap-2 text-xs font-medium cursor-pointer select-none">
          <input
            type="checkbox"
            checked={purgeFilesOnRestore}
            onChange={(e) => setPurgeFilesOnRestore(e.target.checked)}
            className="rounded border-ink"
          />
          <span>
            Xóa vĩnh viễn các ảnh đã xóa chữ lưu trên máy (mặc định tắt để giữ bản sao phòng cần xem lại).
          </span>
        </label>
      </ConfirmDialog>

      <ConfirmDialog
        isOpen={Boolean(pendingLeaveAction)}
        onCancel={() => setPendingLeaveAction(null)}
        onConfirm={() => {
          if (!pendingLeaveAction) return;
          const fn = pendingLeaveAction.execute;
          setPendingLeaveAction(null);
          setSaveState('idle', null);
          fn();
        }}
        title="Có thay đổi chữ chưa được lưu"
        description={`Nội dung bạn vừa sửa chưa lưu xong${
          saveStatus === 'error' && saveError ? ` (${saveError})` : ''
        }. Bạn có muốn ${pendingLeaveAction?.label || 'rời trang này'} và bỏ phần chưa lưu không?`}
        confirmLabel="Bỏ thay đổi & tiếp tục"
        cancelLabel="Ở lại chỉnh sửa"
        tone="danger"
        testId="unsaved-leave-dialog"
      />
    </div>
  );
};
