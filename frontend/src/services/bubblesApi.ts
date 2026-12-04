import { request, API_BASE_URL } from './apiClient';
import {
  Bubble,
  BubbleBatchIgnoreRequest,
  BubbleBatchReviewRequest,
  BubbleBatchTypeRequest,
  BubbleCreateInput,
  BubbleOCRUpdateInput,
  BubbleReorderItem,
  BubbleReorderRequest,
  BubbleSuggestionActionRequest,
  BubbleUpdateInput,
  DetectJobRequest,
  Job,
  OCRResult,
  PageBubblesResponse,
  ProvidersListResponse,
} from '@/types';

export const bubblesApi = {
  listByPage: async (pageId: string): Promise<PageBubblesResponse> => {
    return request<PageBubblesResponse>(`/pages/${pageId}/bubbles`);
  },

  create: async (pageId: string, data: BubbleCreateInput): Promise<Bubble> => {
    return request<Bubble>(`/pages/${pageId}/bubbles`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  update: async (bubbleId: string, data: BubbleUpdateInput): Promise<Bubble> => {
    return request<Bubble>(`/bubbles/${bubbleId}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  },

  delete: async (bubbleId: string): Promise<void> => {
    return request<void>(`/bubbles/${bubbleId}`, {
      method: 'DELETE',
    });
  },

  updateOcr: async (
    bubbleId: string,
    data: BubbleOCRUpdateInput
  ): Promise<OCRResult> => {
    return request<OCRResult>(`/bubbles/${bubbleId}/ocr`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  },

  rerunOcr: async (bubbleId: string): Promise<Bubble> => {
    return request<Bubble>(`/bubbles/${bubbleId}/ocr/rerun`, {
      method: 'POST',
    });
  },

  reorder: async (
    pageId: string,
    orders: BubbleReorderItem[]
  ): Promise<PageBubblesResponse> => {
    const payload: BubbleReorderRequest = { orders };
    return request<PageBubblesResponse>(`/pages/${pageId}/bubbles/reorder`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  batchIgnore: async (
    pageId: string,
    payload: BubbleBatchIgnoreRequest
  ): Promise<PageBubblesResponse> => {
    return request<PageBubblesResponse>(`/pages/${pageId}/bubbles/batch`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  batchType: async (
    pageId: string,
    payload: BubbleBatchTypeRequest
  ): Promise<PageBubblesResponse> => {
    return request<PageBubblesResponse>(`/pages/${pageId}/bubbles/batch-type`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  batchReview: async (
    pageId: string,
    payload: BubbleBatchReviewRequest
  ): Promise<PageBubblesResponse> => {
    return request<PageBubblesResponse>(`/pages/${pageId}/bubbles/batch-review`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  handleSuggestions: async (
    pageId: string,
    payload: BubbleSuggestionActionRequest
  ): Promise<PageBubblesResponse> => {
    return request<PageBubblesResponse>(`/pages/${pageId}/bubbles/suggestions`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  detachBubbleFrame: async (bubbleId: string): Promise<Bubble> => {
    return request<Bubble>(`/bubbles/${bubbleId}/detach-bubble`, {
      method: 'POST',
    });
  },

  attachBubbleFrame: async (bubbleId: string): Promise<Job> => {
    return request<Job>(`/bubbles/${bubbleId}/attach-bubble`, {
      method: 'POST',
    });
  },

  attachPageBubbles: async (pageId: string): Promise<Job> => {
    return request<Job>(`/pages/${pageId}/bubbles/attach-bubbles`, {
      method: 'POST',
    });
  },

  listProviders: async (): Promise<ProvidersListResponse> => {
    return request<ProvidersListResponse>('/providers');
  },

  detectPage: async (
    pageId: string,
    data: DetectJobRequest = {}
  ): Promise<Job> => {
    return request<Job>(`/pages/${pageId}/detect`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  detectChapter: async (
    chapterId: string,
    data: DetectJobRequest = {}
  ): Promise<Job> => {
    return request<Job>(`/chapters/${chapterId}/detect`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  getImageUrl: (pageId: string): string => {
    return `${API_BASE_URL}/pages/${pageId}/image`;
  },
};
