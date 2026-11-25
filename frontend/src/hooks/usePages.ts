import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { pagesApi } from '@/services/pagesApi';
import { chaptersApi } from '@/services/chaptersApi';
import { PageReorderItem } from '@/types';
import { CHAPTER_KEYS } from './useChapters';

export const PAGE_KEYS = {
  byChapter: (chapterId: string) => ['pages', 'chapter', chapterId] as const,
  detail: (id: string) => ['pages', id] as const,
};

export function usePages(chapterId: string) {
  return useQuery({
    queryKey: PAGE_KEYS.byChapter(chapterId),
    queryFn: () => pagesApi.listByChapter(chapterId),
    enabled: Boolean(chapterId),
  });
}

export function usePage(id: string) {
  return useQuery({
    queryKey: PAGE_KEYS.detail(id),
    queryFn: () => pagesApi.get(id),
    enabled: Boolean(id),
  });
}

export function useDeletePage(chapterId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (pageId: string) => pagesApi.delete(pageId),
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

export function useReorderPages(chapterId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (orders: PageReorderItem[]) =>
      pagesApi.reorder(chapterId, orders),
    onSuccess: (data) => {
      queryClient.setQueryData(PAGE_KEYS.byChapter(chapterId), data);
      queryClient.invalidateQueries({
        queryKey: PAGE_KEYS.byChapter(chapterId),
      });
    },
  });
}

export function useUploadPages(chapterId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (files: File[]) => chaptersApi.uploadPages(chapterId, files),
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

