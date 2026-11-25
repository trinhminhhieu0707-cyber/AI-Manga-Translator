import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { chaptersApi } from '@/services/chaptersApi';
import { ChapterCreateInput, ChapterUpdateInput, DemoJobCreateInput } from '@/types';
import { PROJECT_KEYS } from './useProjects';

export const CHAPTER_KEYS = {
  byProject: (projectId: string) => ['chapters', 'project', projectId] as const,
  detail: (id: string) => ['chapters', id] as const,
};

export function useChapters(projectId: string) {
  return useQuery({
    queryKey: CHAPTER_KEYS.byProject(projectId),
    queryFn: () => chaptersApi.listByProject(projectId),
    enabled: Boolean(projectId),
  });
}

export function useChapter(id: string) {
  return useQuery({
    queryKey: CHAPTER_KEYS.detail(id),
    queryFn: () => chaptersApi.get(id),
    enabled: Boolean(id),
  });
}

export function useCreateChapter(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: ChapterCreateInput) =>
      chaptersApi.create(projectId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: CHAPTER_KEYS.byProject(projectId),
      });
      queryClient.invalidateQueries({
        queryKey: PROJECT_KEYS.detail(projectId),
      });
    },
  });
}

export function useUpdateChapter(chapterId: string, projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: ChapterUpdateInput) =>
      chaptersApi.update(chapterId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: CHAPTER_KEYS.byProject(projectId),
      });
      queryClient.invalidateQueries({
        queryKey: CHAPTER_KEYS.detail(chapterId),
      });
    },
  });
}

export function useDeleteChapter(projectId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (chapterId: string) => chaptersApi.delete(chapterId),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: CHAPTER_KEYS.byProject(projectId),
      });
      queryClient.invalidateQueries({
        queryKey: PROJECT_KEYS.detail(projectId),
      });
    },
  });
}

export function useTriggerDemoJob(chapterId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input?: DemoJobCreateInput) =>
      chaptersApi.triggerDemoJob(chapterId, input),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: CHAPTER_KEYS.detail(chapterId),
      });
    },
  });
}

