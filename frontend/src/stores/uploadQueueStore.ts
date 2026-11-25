import { create } from 'zustand';
import { validateClientFile } from '@/utils/fileValidation';
import { naturalSortFiles } from '@/utils/naturalSort';

export interface QueueItem {
  id: string;
  file: File;
  previewUrl: string;
  status: 'pending' | 'uploading' | 'success' | 'error';
  clientError?: string;
  serverError?: string;
}

interface UploadQueueState {
  items: QueueItem[];
  isUploading: boolean;
  addFiles: (files: File[]) => void;
  removeFile: (id: string) => void;
  clearQueue: () => void;
  setUploading: (uploading: boolean) => void;
  markItemSuccess: (id: string) => void;
  markItemError: (id: string, error: string) => void;
}

export const useUploadQueueStore = create<UploadQueueState>((set, get) => ({
  items: [],
  isUploading: false,

  addFiles: (newFiles: File[]) => {
    const sorted = naturalSortFiles(newFiles);
    const newItems: QueueItem[] = sorted.map((file) => {
      const id = `${file.name}_${file.size}_${Date.now()}_${Math.random()}`;
      const validation = validateClientFile(file);
      const previewUrl = validation.valid ? URL.createObjectURL(file) : '';

      return {
        id,
        file,
        previewUrl,
        status: validation.valid ? 'pending' : 'error',
        clientError: validation.error,
      };
    });

    set((state) => ({
      items: [...state.items, ...newItems],
    }));
  },

  removeFile: (id: string) => {
    const item = get().items.find((i) => i.id === id);
    if (item?.previewUrl) {
      URL.revokeObjectURL(item.previewUrl);
    }
    set((state) => ({
      items: state.items.filter((i) => i.id !== id),
    }));
  },

  clearQueue: () => {
    get().items.forEach((item) => {
      if (item.previewUrl) {
        URL.revokeObjectURL(item.previewUrl);
      }
    });
    set({ items: [], isUploading: false });
  },

  setUploading: (uploading: boolean) => set({ isUploading: uploading }),

  markItemSuccess: (id: string) =>
    set((state) => ({
      items: state.items.map((i) =>
        i.id === id ? { ...i, status: 'success' } : i
      ),
    })),

  markItemError: (id: string, error: string) =>
    set((state) => ({
      items: state.items.map((i) =>
        i.id === id ? { ...i, status: 'error', serverError: error } : i
      ),
    })),
}));

