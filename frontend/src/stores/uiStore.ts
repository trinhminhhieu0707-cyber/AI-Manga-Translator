import { create } from 'zustand';

interface UiState {
  isSidebarOpen: boolean;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;

  previewPageId: string | null;
  setPreviewPageId: (id: string | null) => void;

  confirmModal: {
    isOpen: boolean;
    title: string;
    message: string;
    onConfirm: () => void;
  } | null;
  openConfirmModal: (modal: {
    title: string;
    message: string;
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
  setPreviewPageId: (id) => set({ previewPageId: id }),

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

