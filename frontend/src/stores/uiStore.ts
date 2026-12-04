import { create } from 'zustand';
import { InpaintViewMode, SaveStatus } from '@/types';

export type BubbleFilter =
  | 'all'
  | 'needs_review'
  | 'punctuation_only'
  | 'ignored'
  | 'text_free'
  | 'inpaint_needs_review';
export type EditorToolMode = 'select' | 'draw' | 'reorder';
export type RightPanelTab = 'bubbles' | 'translate' | 'style';

interface UiState {
  isSidebarOpen: boolean;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;

  previewPageId: string | null;
  setPreviewPageId: (id: string | null) => void;

  selectedBubbleId: string | null;
  setSelectedBubbleId: (id: string | null) => void;

  selectedBubbleIds: string[];
  setSelectedBubbleIds: (ids: string[]) => void;
  toggleMultiSelectBubble: (id: string) => void;
  clearMultiSelectBubbles: () => void;

  hoveredBubbleId: string | null;
  setHoveredBubbleId: (id: string | null) => void;

  bubbleFilter: BubbleFilter;
  setBubbleFilter: (filter: BubbleFilter) => void;

  showPanelOverlay: boolean;
  setShowPanelOverlay: (show: boolean) => void;
  toggleShowPanelOverlay: () => void;

  editorToolMode: EditorToolMode;
  setEditorToolMode: (mode: EditorToolMode) => void;

  inpaintViewMode: InpaintViewMode;
  setInpaintViewMode: (mode: InpaintViewMode) => void;
  showInpaintMask: boolean;
  setShowInpaintMask: (show: boolean) => void;
  toggleShowInpaintMask: () => void;
  splitSliderPercent: number;
  setSplitSliderPercent: (pct: number) => void;
  rightPanelTab: RightPanelTab;
  setRightPanelTab: (tab: RightPanelTab) => void;

  reorderClickSequence: string[];
  pushReorderClick: (bubbleId: string) => void;
  resetReorderClicks: () => void;

  saveStatus: SaveStatus;
  saveError: string | null;
  lastSavedAt: number | null;
  setSaveState: (status: SaveStatus, error?: string | null) => void;

  flushPendingSave: (() => Promise<boolean>) | null;
  setFlushPendingSave: (fn: (() => Promise<boolean>) | null) => void;

  confirmModal: {
    isOpen: boolean;
    title: string;
    message: string;
    confirmLabel?: string;
    variant?: 'danger' | 'primary';
    onConfirm: () => void;
  } | null;
  openConfirmModal: (modal: {
    title: string;
    message: string;
    confirmLabel?: string;
    variant?: 'danger' | 'primary';
    onConfirm: () => void;
  }) => void;
  closeConfirmModal: () => void;
}

export const useUiStore = create<UiState>((set) => ({
  isSidebarOpen: true,
  toggleSidebar: () =>
    set((state) => ({ isSidebarOpen: !state.isSidebarOpen })),
  setSidebarOpen: (open) => set({ isSidebarOpen: open }),

  previewPageId: null,
  setPreviewPageId: (id) =>
    set({
      previewPageId: id,
      selectedBubbleId: null,
      selectedBubbleIds: [],
      hoveredBubbleId: null,
      editorToolMode: 'select',
      reorderClickSequence: [],
      showInpaintMask: false,
      splitSliderPercent: 50,
      saveStatus: 'idle',
      saveError: null,
      flushPendingSave: null,
    }),

  selectedBubbleId: null,
  setSelectedBubbleId: (id) => set({ selectedBubbleId: id }),

  selectedBubbleIds: [],
  setSelectedBubbleIds: (ids) => set({ selectedBubbleIds: ids }),
  toggleMultiSelectBubble: (id) =>
    set((state) => ({
      selectedBubbleIds: state.selectedBubbleIds.includes(id)
        ? state.selectedBubbleIds.filter((item) => item !== id)
        : [...state.selectedBubbleIds, id],
    })),
  clearMultiSelectBubbles: () => set({ selectedBubbleIds: [] }),

  hoveredBubbleId: null,
  setHoveredBubbleId: (id) => set({ hoveredBubbleId: id }),

  bubbleFilter: 'all',
  setBubbleFilter: (filter) => set({ bubbleFilter: filter }),

  showPanelOverlay: false,
  setShowPanelOverlay: (show) => set({ showPanelOverlay: show }),
  toggleShowPanelOverlay: () =>
    set((state) => ({ showPanelOverlay: !state.showPanelOverlay })),

  editorToolMode: 'select',
  setEditorToolMode: (mode) =>
    set({
      editorToolMode: mode,
      reorderClickSequence: mode === 'reorder' ? [] : [],
    }),

  inpaintViewMode: 'original',
  setInpaintViewMode: (mode) => set({ inpaintViewMode: mode }),
  showInpaintMask: false,
  setShowInpaintMask: (show) => set({ showInpaintMask: show }),
  toggleShowInpaintMask: () =>
    set((state) => ({ showInpaintMask: !state.showInpaintMask })),
  splitSliderPercent: 50,
  setSplitSliderPercent: (pct) =>
    set({ splitSliderPercent: Math.max(0, Math.min(100, pct)) }),
  rightPanelTab: 'bubbles',
  setRightPanelTab: (tab) => set({ rightPanelTab: tab }),

  reorderClickSequence: [],
  pushReorderClick: (bubbleId) =>
    set((state) =>
      state.reorderClickSequence.includes(bubbleId)
        ? state
        : { reorderClickSequence: [...state.reorderClickSequence, bubbleId] }
    ),
  resetReorderClicks: () => set({ reorderClickSequence: [] }),

  saveStatus: 'idle',
  saveError: null,
  lastSavedAt: null,
  setSaveState: (status, error = null) =>
    set({
      saveStatus: status,
      saveError: error,
      ...(status === 'saved' ? { lastSavedAt: Date.now() } : {}),
    }),

  flushPendingSave: null,
  setFlushPendingSave: (fn) => set({ flushPendingSave: fn }),

  confirmModal: null,
  openConfirmModal: (modal) =>
    set({
      confirmModal: {
        ...modal,
        isOpen: true,
      },
    }),
  closeConfirmModal: () => set({ confirmModal: null }),
}));
