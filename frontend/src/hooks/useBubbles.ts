import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { bubblesApi } from '@/services/bubblesApi';
import {
  Bubble,
  BubbleBatchIgnoreRequest,
  BubbleBatchReviewRequest,
  BubbleBatchTypeRequest,
  BubbleCreateInput,
  BubbleOCRUpdateInput,
  BubbleReorderItem,
  BubbleSuggestionActionRequest,
  BubbleUpdateInput,
  DetectJobRequest,
  PageBubblesResponse,
} from '@/types';
import { PAGE_KEYS } from './usePages';
import { CHAPTER_KEYS } from './useChapters';
import { useUiStore } from '@/stores/uiStore';

export const BUBBLE_KEYS = {
  byPage: (pageId: string) => ['bubbles', 'page', pageId] as const,
  providers: ['providers'] as const,
};

function recomputeSummaryCounts(
  bubbles: Bubble[],
  prev: PageBubblesResponse
): PageBubblesResponse {
  return {
    ...prev,
    total_count: bubbles.length,
    needs_review_count: bubbles.filter(
      (b) => !b.is_ignored && (b.needs_review || b.ocr_invalidated)
    ).length,
    punctuation_only_count: bubbles.filter(
      (b) =>
        !b.is_ignored &&
        Boolean(b.is_punctuation_only) &&
        !b.needs_review &&
        !b.ocr_invalidated
    ).length,
    ignored_count: bubbles.filter((b) => b.is_ignored).length,
    suggested_count: bubbles.filter((b) => Boolean(b.suggested_type)).length,
    bubbles,
  };
}

function getErrMessage(err: unknown): string {
  return err instanceof Error ? err.message : 'Lỗi không xác định khi lưu dữ liệu.';
}

export function usePageBubbles(pageId: string | null) {
  return useQuery({
    queryKey: BUBBLE_KEYS.byPage(pageId || ''),
    queryFn: () => bubblesApi.listByPage(pageId!),
    enabled: Boolean(pageId),
  });
}

export function useProviders() {
  return useQuery({
    queryKey: BUBBLE_KEYS.providers,
    queryFn: () => bubblesApi.listProviders(),
    staleTime: 10_000,
    refetchInterval: 15_000, // Poll provider & worker status periodically
  });
}

export function useDetectPage(pageId: string, chapterId?: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: DetectJobRequest = {}) => bubblesApi.detectPage(pageId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      if (chapterId) {
        queryClient.invalidateQueries({ queryKey: PAGE_KEYS.byChapter(chapterId) });
      }
    },
  });
}

export function useDetectChapter(chapterId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (data: DetectJobRequest = {}) => bubblesApi.detectChapter(chapterId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: PAGE_KEYS.byChapter(chapterId) });
      queryClient.invalidateQueries({ queryKey: CHAPTER_KEYS.detail(chapterId) });
    },
  });
}

export function useUpdateBubble(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: ({ bubbleId, data }: { bubbleId: string; data: BubbleUpdateInput }) =>
      bubblesApi.update(bubbleId, data),
    onMutate: async ({ bubbleId, data }) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const nextBubbles = previous.bubbles.map((b) => {
          if (b.id !== bubbleId) return b;
          const geomChanged = Boolean(data.geometry);
          const updated: Bubble = {
            ...b,
            ...(data.geometry ? { geometry: { ...b.geometry, ...data.geometry }, is_manual: true } : {}),
            ...(data.bubble_type ? { bubble_type: data.bubble_type } : {}),
            ...(data.reading_order !== undefined
              ? { reading_order: data.reading_order, order_locked: true }
              : {}),
            ...(data.order_locked !== undefined ? { order_locked: data.order_locked } : {}),
            ...(data.is_ignored !== undefined ? { is_ignored: data.is_ignored } : {}),
            ...(data.status ? { status: data.status } : {}),
          };
          if (data.status === 'reviewed' && !geomChanged) {
            updated.needs_review = b.ocr_invalidated ? true : false;
            updated.review_reasons = b.ocr_invalidated ? b.review_reasons : [];
          }
          if (geomChanged) {
            updated.ocr_invalidated = Boolean(b.current_ocr);
            updated.needs_review = true;
            updated.status = 'needs_review';
          }
          return updated;
        });
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(nextBubbles, previous)
        );
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: (serverUpdated: Bubble) => {
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const nextBubbles = previous.bubbles.map((b) =>
          b.id === serverUpdated.id ? serverUpdated : b
        );
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(nextBubbles, previous)
        );
      }
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      queryClient.invalidateQueries({ queryKey: ['inpaint', 'page', pageId] });
      queryClient.invalidateQueries({ queryKey: ['pages'] });
    },
  });
}

export function useCreateBubble(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;
  const setSelectedBubbleId = useUiStore.getState().setSelectedBubbleId;

  return useMutation({
    mutationFn: (data: BubbleCreateInput) => bubblesApi.create(pageId, data),
    onMutate: async (data) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const nextOrder =
          data.reading_order ??
          (previous.bubbles.length > 0
            ? Math.max(...previous.bubbles.map((b) => b.reading_order)) + 1
            : 1);
        const tempBubble: Bubble = {
          id: `__temp_${Date.now()}`,
          page_id: pageId,
          panel_id: null,
          bubble_type: data.bubble_type || 'speech',
          geometry: data.geometry,
          mask_path: null,
          reading_order: nextOrder,
          speaker_id: null,
          confidence: 1.0,
          status: 'manual',
          is_manual: true,
          order_locked: Boolean(data.reading_order),
          is_ignored: Boolean(data.is_ignored),
          low_confidence: false,
          needs_review: false,
          review_reasons: [],
          ocr_invalidated: false,
          current_ocr: null,
          ocr_history_count: 0,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        };
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts([...previous.bubbles, tempBubble], previous)
        );
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: (created) => {
      setSelectedBubbleId(created.id);
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      queryClient.invalidateQueries({ queryKey: ['inpaint', 'page', pageId] });
      queryClient.invalidateQueries({ queryKey: ['pages'] });
    },
  });
}

export function useDeleteBubble(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (bubbleId: string) => bubblesApi.delete(bubbleId),
    onMutate: async (bubbleId) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const remaining = previous.bubbles
          .filter((b) => b.id !== bubbleId)
          .sort((a, b) => a.reading_order - b.reading_order)
          .map((b, idx) => ({ ...b, reading_order: idx + 1 }));
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(remaining, previous)
        );
        const ui = useUiStore.getState();
        if (ui.selectedBubbleId === bubbleId) {
          ui.setSelectedBubbleId(null);
        }
        if (ui.selectedBubbleIds.includes(bubbleId)) {
          ui.setSelectedBubbleIds(
            ui.selectedBubbleIds.filter((id) => id !== bubbleId)
          );
        }
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: () => {
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      queryClient.invalidateQueries({ queryKey: ['inpaint', 'page', pageId] });
      queryClient.invalidateQueries({ queryKey: ['pages'] });
    },
  });
}

export function useUpdateBubbleOcr(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: ({ bubbleId, data }: { bubbleId: string; data: BubbleOCRUpdateInput }) =>
      bubblesApi.updateOcr(bubbleId, data),
    onMutate: async ({ bubbleId, data }) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const nextBubbles = previous.bubbles.map((b) => {
          if (b.id !== bubbleId) return b;
          const optimisticOcr = {
            id: b.current_ocr?.id || `__temp_ocr_${Date.now()}`,
            bubble_id: bubbleId,
            provider: 'manual_edit',
            provider_version: '1.0',
            source_text: data.source_text,
            detected_language:
              data.detected_language ?? b.current_ocr?.detected_language ?? 'ja',
            confidence: 1.0,
            orientation: data.orientation ?? b.current_ocr?.orientation ?? 'unknown',
            is_manual_edit: true,
            is_current: true,
            status: 'valid',
            created_at: new Date().toISOString(),
          };
          return {
            ...b,
            status: 'reviewed',
            needs_review: false,
            review_reasons: [],
            ocr_invalidated: false,
            current_ocr: optimisticOcr,
          };
        });
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(nextBubbles, previous)
        );
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: () => {
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
    },
  });
}

export function useRerunBubbleOcr(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (bubbleId: string) => bubblesApi.rerunOcr(bubbleId),
    onMutate: () => {
      setSaveState('saving', null);
    },
    onError: (err) => {
      setSaveState('error', getErrMessage(err));
    },
    onSuccess: () => {
      setSaveState('saved', null);
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
    },
  });
}

export function useReorderBubbles(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (orders: BubbleReorderItem[]) => bubblesApi.reorder(pageId, orders),
    onMutate: async (orders) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const orderMap = new Map(orders.map((o) => [o.bubble_id, o.reading_order]));
        const nextBubbles = previous.bubbles
          .map((b) => ({
            ...b,
            reading_order: orderMap.get(b.id) ?? b.reading_order,
            order_locked: true,
          }))
          .sort((a, b) => a.reading_order - b.reading_order);
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(nextBubbles, previous)
        );
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: (data) => {
      queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), data);
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
    },
  });
}

export function useBatchIgnoreBubbles(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (payload: BubbleBatchIgnoreRequest) =>
      bubblesApi.batchIgnore(pageId, payload),
    onMutate: async ({ bubble_ids, is_ignored }) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const targetSet = new Set(bubble_ids);
        const nextBubbles = previous.bubbles.map((b) =>
          targetSet.has(b.id) ? { ...b, is_ignored } : b
        );
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(nextBubbles, previous)
        );
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: (data) => {
      queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), data);
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      queryClient.invalidateQueries({ queryKey: ['inpaint', 'page', pageId] });
      queryClient.invalidateQueries({ queryKey: ['pages'] });
    },
  });
}

export function useBatchReviewBubbles(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (payload: BubbleBatchReviewRequest) =>
      bubblesApi.batchReview(pageId, payload),
    onMutate: async ({ bubble_ids, reviewed }) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const targetSet = new Set(bubble_ids);
        const nextBubbles = previous.bubbles.map((b) => {
          if (!targetSet.has(b.id) || b.is_ignored) return b;
          if (!reviewed) return b;
          return {
            ...b,
            status: 'reviewed',
            needs_review: b.ocr_invalidated ? true : false,
            review_reasons: b.ocr_invalidated ? b.review_reasons : [],
          };
        });
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(nextBubbles, previous)
        );
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: (data) => {
      queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), data);
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
    },
  });
}

export function useBatchTypeBubbles(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (payload: BubbleBatchTypeRequest) =>
      bubblesApi.batchType(pageId, payload),
    onMutate: async ({ bubble_ids, bubble_type }) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const targetSet = new Set(bubble_ids);
        const nextBubbles = previous.bubbles.map((b) => {
          if (!targetSet.has(b.id) || b.is_ignored) return b;
          const nextGeom =
            bubble_type !== 'unknown' && b.geometry.source_class === 'text_free'
              ? { ...b.geometry, source_class: 'manual_reclassified' }
              : b.geometry;
          return {
            ...b,
            bubble_type,
            geometry: nextGeom,
            ...(bubble_type !== 'unknown'
              ? { suggested_type: null, suggestion_label: null }
              : {}),
          };
        });
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(nextBubbles, previous)
        );
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: (data) => {
      queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), data);
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      queryClient.invalidateQueries({ queryKey: ['inpaint', 'page', pageId] });
      queryClient.invalidateQueries({ queryKey: ['pages'] });
    },
  });
}

export function useHandleBubbleSuggestions(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (payload: BubbleSuggestionActionRequest) =>
      bubblesApi.handleSuggestions(pageId, payload),
    onMutate: async (payload) => {
      setSaveState('saving', null);
      await queryClient.cancelQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        const targetSet = payload.bubble_ids ? new Set(payload.bubble_ids) : null;
        const nextBubbles = previous.bubbles.map((b) => {
          if (b.is_ignored) return b;
          if (targetSet && !targetSet.has(b.id)) return b;
          if (payload.action === 'accept') {
            if (!b.suggested_type) return b;
            const nextType = payload.bubble_type || b.suggested_type;
            return {
              ...b,
              bubble_type: nextType,
              geometry: { ...b.geometry, source_class: 'manual_reclassified' },
              suggested_type: null,
              suggestion_label: null,
            };
          }
          if (!targetSet && !b.suggested_type) return b;
          return {
            ...b,
            suggested_type: null,
            suggestion_label: null,
            suggestion_dismissed: true,
          };
        });
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(nextBubbles, previous)
        );
      }
      return { previous };
    },
    onError: (err, _vars, context) => {
      if (context?.previous) {
        queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), context.previous);
      }
      setSaveState('error', `${getErrMessage(err)} (Đã hoàn tác)`);
    },
    onSuccess: (data) => {
      queryClient.setQueryData(BUBBLE_KEYS.byPage(pageId), data);
      setSaveState('saved', null);
    },
    onSettled: (_data, _err, vars) => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      if (vars.action === 'accept') {
        queryClient.invalidateQueries({ queryKey: ['inpaint', 'page', pageId] });
      }
    },
  });
}

export function useDetachBubbleFrame(pageId: string) {
  const queryClient = useQueryClient();
  const setSaveState = useUiStore.getState().setSaveState;

  return useMutation({
    mutationFn: (bubbleId: string) => bubblesApi.detachBubbleFrame(bubbleId),
    onMutate: () => {
      setSaveState('saving', null);
    },
    onError: (err) => {
      setSaveState('error', getErrMessage(err));
    },
    onSuccess: (updated) => {
      const previous = queryClient.getQueryData<PageBubblesResponse>(
        BUBBLE_KEYS.byPage(pageId)
      );
      if (previous) {
        queryClient.setQueryData(
          BUBBLE_KEYS.byPage(pageId),
          recomputeSummaryCounts(
            previous.bubbles.map((b) => (b.id === updated.id ? updated : b)),
            previous
          )
        );
      }
      setSaveState('saved', null);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
      queryClient.invalidateQueries({ queryKey: ['inpaint', 'page', pageId] });
      queryClient.invalidateQueries({ queryKey: ['pages'] });
    },
  });
}

export function useAttachBubbleFrame(pageId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (bubbleId: string) => bubblesApi.attachBubbleFrame(bubbleId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
    },
  });
}

export function useAttachPageBubbles(pageId: string) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: () => bubblesApi.attachPageBubbles(pageId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(pageId) });
    },
  });
}
