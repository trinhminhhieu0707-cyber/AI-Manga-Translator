import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { pagesApi } from '@/services/pagesApi';
import {
  InpaintChapterJobRequest,
  InpaintJobRequest,
  InpaintRestoreRequest,
} from '@/types';
import { PAGE_KEYS } from './usePages';
import { CHAPTER_KEYS } from './useChapters';
import { BUBBLE_KEYS } from './useBubbles';
import { useUiStore } from '@/stores/uiStore';

export const INPAINT_KEYS = {
  byPage: (pageId: string) => ['inpaint', 'page', pageId] as const,
};

export function usePageInpaintInfo(pageId: string | null) {
  return useQuery({
    queryKey: INPAINT_KEYS.byPage(pageId || ''),
    queryFn: () => pagesApi.getInpaintInfo(pageId!),
    enabled: Boolean(pageId),
  });
}

export function useInpaintPage(pageId: string, chapterId?: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: InpaintJobRequest = {}) =>
      pagesApi.inpaintPage(pageId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: INPAINT_KEYS.byPage(pageId) });
      if (chapterId) {
        queryClient.invalidateQueries({
          queryKey: PAGE_KEYS.byChapter(chapterId),
        });
      }
    },
  });
}

export function useInpaintChapter(chapterId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: InpaintChapterJobRequest = {}) =>
      pagesApi.inpaintChapter(chapterId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: PAGE_KEYS.byChapter(chapterId),
      });
      queryClient.invalidateQueries({
        queryKey: CHAPTER_KEYS.detail(chapterId),
      });
    },
  });
}

export function useRestoreInpaint(pageId: string, chapterId?: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;
  const setInpaintViewMode = useUiStore.getState().setInpaintViewMode;
  const setShowInpaintMask = useUiStore.getState().setShowInpaintMask;

  return useMutation({
    mutationFn: (data: InpaintRestoreRequest = {}) =>
      pagesApi.restoreInpaint(pageId, data),
    onMutate: () => {
      setSaveState('saving', null);
    },
    onError: (err) => {
      setSaveState(
        'error',
        err instanceof Error ? err.message : 'Lỗi khi khôi phục ảnh gốc.'
      );
    },
    onSuccess: (info) => {
      queryClient.setQueryData(INPAINT_KEYS.byPage(pageId), info);
      queryClient.invalidateQueries({ queryKey: INPAINT_KEYS.byPage(pageId) });
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      if (chapterId) {
        queryClient.invalidateQueries({
          queryKey: PAGE_KEYS.byChapter(chapterId),
        });
      }
      setInpaintViewMode('original');
      setShowInpaintMask(false);
      setSaveState('saved', null);
    },
  });
}

export function useRestoreBubbleInpaint(pageId: string, chapterId?: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (bubbleId: string) =>
      pagesApi.restoreBubbleInpaint(pageId, bubbleId),
    onMutate: () => {
      setSaveState('saving', null);
    },
    onError: (err) => {
      setSaveState(
        'error',
        err instanceof Error ? err.message : 'Không thể hoàn tác xóa vùng này.'
      );
    },
    onSuccess: (info) => {
      queryClient.setQueryData(INPAINT_KEYS.byPage(pageId), info);
      queryClient.invalidateQueries({ queryKey: INPAINT_KEYS.byPage(pageId) });
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      if (chapterId) {
        queryClient.invalidateQueries({
          queryKey: PAGE_KEYS.byChapter(chapterId),
        });
      }
      setSaveState('saved', null);
    },
  });
}

