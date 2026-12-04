import React from 'react';
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import {
  render,
  screen,
  fireEvent,
  waitFor,
  within,
} from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { BubbleList } from '@/components/bubbles/BubbleList';
import { InpaintModal } from '@/components/bubbles/InpaintModal';
import { PagePreviewModal } from '@/components/pages/PagePreviewModal';
import { ChapterDetailPage } from '@/pages/ChapterDetailPage';
import { useUiStore } from '@/stores/uiStore';
import { BUBBLE_KEYS } from '@/hooks/useBubbles';
import { INPAINT_KEYS } from '@/hooks/useInpaint';
import {
  Bubble,
  PageBubblesResponse,
  PageInpaintInfo,
  PageItem,
  ProvidersListResponse,
} from '@/types';

function makeProvidersPayload(): ProvidersListResponse {
  return {
    providers: [
      {
        provider_type: 'inpainting',
        name: 'opencv_inpaint',
        version: '1.0',
        capabilities: ['solid_fill', 'opencv_telea', 'opencv_ns'],
        supported_languages: ['*'],
        requires_gpu: false,
        license: 'BSD-3-Clause',
        status: 'IMPLEMENTED',
        healthy: true,
        model_downloaded: true,
        loaded: true,
        message: 'Ready',
      },
      {
        provider_type: 'inpainting',
        name: 'lama_onnx',
        version: '0.0',
        capabilities: ['lama'],
        supported_languages: ['*'],
        requires_gpu: false,
        license: 'Apache-2.0',
        status: 'NOT_IMPLEMENTED',
        healthy: false,
        model_downloaded: false,
        loaded: false,
        message: 'Disabled in M3a',
      },
    ],
    default_detection_provider: 'ogkalu_rtdetr_onnx',
    default_ocr_provider_ja: 'manga_ocr_onnx',
    default_inpainting_provider: 'opencv_inpaint',
    models_root: 'models',
    worker_online: false,
    active_workers: 0,
    worker_command: 'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker',
    download_command: 'backend\\.venv\\Scripts\\python.exe scripts\\download_models.py',
  };
}

function makeM3bPageBubbles(): PageBubblesResponse {
  const b1: Bubble = {
    id: 'b1',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'speech',
    geometry: { bbox: [80, 100, 260, 240], source_class: 'bubble+text_bubble' },
    mask_path: 'projects/proj1/chapter_001/page_0001/mask_v2.png',
    reading_order: 1,
    speaker_id: null,
    confidence: 0.96,
    status: 'detected',
    is_manual: false,
    order_locked: false,
    is_ignored: false,
    low_confidence: false,
    needs_review: false,
    review_reasons: [],
    ocr_invalidated: false,
    current_ocr: {
      id: 'o1',
      bubble_id: 'b1',
      provider: 'manga_ocr_onnx',
      provider_version: '1.0',
      source_text: '最初の台詞',
      detected_language: 'ja',
      confidence: 0.96,
      orientation: 'vertical',
      is_manual_edit: false,
      is_current: true,
      status: 'valid',
      created_at: '2026-11-27T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-27T00:00:00Z',
    updated_at: '2026-11-27T00:00:00Z',
  };
  const b2: Bubble = {
    id: 'b2',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'narration',
    geometry: { bbox: [320, 120, 520, 260], source_class: 'text_bubble' },
    mask_path: 'projects/proj1/chapter_001/page_0001/mask_v2.png',
    reading_order: 2,
    speaker_id: null,
    confidence: 0.89,
    status: 'detected',
    is_manual: false,
    order_locked: false,
    is_ignored: false,
    low_confidence: false,
    needs_review: false,
    review_reasons: [],
    ocr_invalidated: false,
    current_ocr: {
      id: 'o2',
      bubble_id: 'b2',
      provider: 'manga_ocr_onnx',
      provider_version: '1.0',
      source_text: 'Meanwhile outside the rain fell.',
      detected_language: 'en',
      confidence: 0.94,
      orientation: 'horizontal',
      is_manual_edit: false,
      is_current: true,
      status: 'valid',
      created_at: '2026-11-27T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-27T00:00:00Z',
    updated_at: '2026-11-27T00:00:00Z',
  };
  const bFree1: Bubble = {
    id: 'b_free_1',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'unknown',
    geometry: { bbox: [160, 420, 460, 520], source_class: 'text_free' },
    mask_path: null,
    reading_order: 3,
    speaker_id: null,
    confidence: 0.78,
    status: 'needs_review',
    is_manual: false,
    order_locked: false,
    is_ignored: false,
    low_confidence: false,
    needs_review: true,
    review_reasons: ['text_free'],
    suggested_type: 'narration',
    suggestion_label: 'Có thể là lời dẫn/thoại',
    suggestion_dismissed: false,
    ocr_invalidated: false,
    current_ocr: {
      id: 'o3',
      bubble_id: 'b_free_1',
      provider: 'manga_ocr_onnx',
      provider_version: '1.0',
      source_text: 'Đêm hôm đó mọi thứ thay đổi.',
      detected_language: 'vi',
      confidence: 0.95,
      orientation: 'horizontal',
      is_manual_edit: false,
      is_current: true,
      status: 'valid',
      created_at: '2026-11-27T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-27T00:00:00Z',
    updated_at: '2026-11-27T00:00:00Z',
  };
  const bFree2: Bubble = {
    id: 'b_free_2',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'unknown',
    geometry: { bbox: [180, 620, 480, 720], source_class: 'text_free' },
    mask_path: null,
    reading_order: 4,
    speaker_id: null,
    confidence: 0.81,
    status: 'needs_review',
    is_manual: false,
    order_locked: false,
    is_ignored: false,
    low_confidence: false,
    needs_review: true,
    review_reasons: ['text_free'],
    suggested_type: 'narration',
    suggestion_label: 'Có thể là lời dẫn/thoại',
    suggestion_dismissed: false,
    ocr_invalidated: false,
    current_ocr: {
      id: 'o4',
      bubble_id: 'b_free_2',
      provider: 'manga_ocr_onnx',
      provider_version: '1.0',
      source_text: 'The city never slept again.',
      detected_language: 'en',
      confidence: 0.93,
      orientation: 'horizontal',
      is_manual_edit: false,
      is_current: true,
      status: 'valid',
      created_at: '2026-11-27T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-27T00:00:00Z',
    updated_at: '2026-11-27T00:00:00Z',
  };
  const bIgn: Bubble = {
    id: 'b_ign',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'unknown',
    geometry: { bbox: [20, 20, 120, 60], source_class: 'text_free' },
    mask_path: null,
    reading_order: 5,
    speaker_id: null,
    confidence: 0.65,
    status: 'needs_review',
    is_manual: false,
    order_locked: false,
    is_ignored: true,
    low_confidence: false,
    needs_review: true,
    review_reasons: ['text_free'],
    suggested_type: null,
    suggestion_label: null,
    ocr_invalidated: false,
    current_ocr: {
      id: 'o5',
      bubble_id: 'b_ign',
      provider: 'manga_ocr_onnx',
      provider_version: '1.0',
      source_text: 'Chapter 1',
      detected_language: 'en',
      confidence: 0.91,
      orientation: 'horizontal',
      is_manual_edit: false,
      is_current: true,
      status: 'valid',
      created_at: '2026-11-27T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-27T00:00:00Z',
    updated_at: '2026-11-27T00:00:00Z',
  };

  return {
    page_id: 'p1',
    detected_source_language: 'ja',
    low_ocr_confidence_threshold: 0.88,
    low_detection_score_threshold: 0.5,
    low_resolution: false,
    low_resolution_warning: null,
    panel_split_used: true,
    panel_split_fallback: false,
    panel_split_reason: null,
    panel_split_confidence: 'strict',
    panels: [{ panel_id: 'panel_001', order: 1, bbox: [10, 10, 790, 1190] }],
    warnings: [],
    total_count: 5,
    needs_review_count: 3,
    ignored_count: 1,
    suggested_count: 2,
    bubbles: [b1, b2, bFree1, bFree2, bIgn],
  };
}

function makeInpaintInfo(invalidated = true): PageInpaintInfo {
  return {
    page_id: 'p1',
    status: invalidated ? 'invalidated' : 'active',
    invalidated,
    has_inpainted: true,
    has_mask: true,
    active_version: 2,
    versions_kept: 2,
    max_versions: 3,
    inpainted_url: '/api/v1/pages/p1/inpainted?v=2',
    mask_url: '/api/v1/pages/p1/mask?v=2',
    inpainted_checksum: 'sha256_inp',
    mask_checksum: 'sha256_mask',
    provider: 'opencv_inpaint',
    provider_version: '1.0',
    method: 'auto',
    dilate_px: 4,
    include_types: ['speech', 'narration'],
    input_hash: 'hash_v2',
    total_duration_ms: 42.5,
    inpainted_count: 2,
    needs_review_count: 1,
    ignored_skipped_ids: ['b_ign'],
    excluded_type_skipped_ids: ['b_free_1', 'b_free_2'],
    warnings: [],
    bubbles: [
      {
        bubble_id: 'b1',
        bubble_type: 'speech',
        region_class: 'uniform_white',
        method_used: 'solid_fill',
        quality_flag: 'ok',
        reason: null,
        ring_std: 0.5,
        ring_mad: 0.0,
        raw_ring_std: 30.27,
        raw_dominant_ratio: 0.9494,
        ring_trimmed_ratio: 0.45,
        ellipse_applied: true,
        dominant_ratio: 1.0,
        edge_density: 0.0,
        dilate_px: 4,
        mask_pixel_count: 1850,
        duration_ms: 5.2,
        inpainted: true,
        used_fallback_rect: false,
        error: null,
      },
      {
        bubble_id: 'b2',
        bubble_type: 'narration',
        region_class: 'complex_bg',
        method_used: 'opencv_telea',
        quality_flag: 'needs_review',
        reason: 'complex_bg_review',
        ring_std: 31.4,
        ring_mad: 26.2,
        raw_ring_std: 38.0,
        raw_dominant_ratio: 0.4,
        ring_trimmed_ratio: 0.12,
        ellipse_applied: true,
        dominant_ratio: 0.42,
        edge_density: 0.21,
        dilate_px: 4,
        mask_pixel_count: 2400,
        duration_ms: 14.8,
        inpainted: true,
        used_fallback_rect: false,
        error: null,
      },
    ],
    updated_at: '2026-11-27T01:00:00Z',
  };
}

function createWrapper(bubblesData: PageBubblesResponse, inpaintInfo?: PageInpaintInfo) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  client.setQueryData(BUBBLE_KEYS.byPage(bubblesData.page_id), bubblesData);
  if (inpaintInfo) {
    client.setQueryData(INPAINT_KEYS.byPage(bubblesData.page_id), inpaintInfo);
  }
  const Wrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, Wrapper };
}

describe('M3b Remove Text, Before/After/Mask, Bulk Type & Suggestions UI', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
    useUiStore.setState({
      previewPageId: null,
      selectedBubbleId: 'b1',
      selectedBubbleIds: [],
      hoveredBubbleId: null,
      bubbleFilter: 'all',
      showPanelOverlay: false,
      editorToolMode: 'select',
      reorderClickSequence: [],
      inpaintViewMode: 'original',
      showInpaintMask: false,
      splitSliderPercent: 50,
      rightPanelTab: 'bubbles',
      saveStatus: 'idle',
      saveError: null,
      flushPendingSave: null,
    });
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it('InpaintModal shows Auto by default, hides other methods under Advanced with disabled LaMa "Sắp có", and hides NOT_IMPLEMENTED/409 jargon', () => {
    const onConfirm = vi.fn();
    render(
      <InpaintModal
        isOpen={true}
        onClose={() => {}}
        onConfirm={onConfirm}
        isPending={false}
        title="Xóa chữ trang 1"
        providersData={makeProvidersPayload()}
      />
    );

    expect(
      screen.getByText('cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker')
    ).toBeInTheDocument();

    const speechCb = screen.getByRole('checkbox', { name: 'Thoại' }) as HTMLInputElement;
    const narrationCb = screen.getByRole('checkbox', { name: 'Lời dẫn' }) as HTMLInputElement;
    const sfxCb = screen.getByRole('checkbox', { name: 'Hiệu ứng âm thanh' }) as HTMLInputElement;
    const unknownCb = screen.getByRole('checkbox', { name: 'Chữ ngoài bóng thoại' }) as HTMLInputElement;
    expect(speechCb.checked).toBe(true);
    expect(narrationCb.checked).toBe(true);
    expect(sfxCb.checked).toBe(false);
    expect(unknownCb.checked).toBe(false);

    // By default ONLY Tự động (khuyên dùng) is visible; advanced panel & technical jargon are hidden
    expect(screen.getByText('Tự động (khuyên dùng)')).toBeInTheDocument();
    expect(screen.queryByTestId('inpaint-advanced-panel')).not.toBeInTheDocument();
    expect(screen.queryByText(/NOT_IMPLEMENTED/)).not.toBeInTheDocument();

    // Expanding Nâng cao reveals OpenCV methods & disabled LaMa ("Sắp có")
    fireEvent.click(screen.getByTestId('inpaint-advanced-toggle'));
    const advPanel = screen.getByTestId('inpaint-advanced-panel');
    expect(within(advPanel).getByText('Tô màu phẳng')).toBeInTheDocument();
    expect(within(advPanel).getByText('Vá láng giềng nhanh')).toBeInTheDocument();
    expect(within(advPanel).getByText('Vá theo đường nét')).toBeInTheDocument();
    const lamaRadio = within(advPanel).getByRole('radio', { name: /Vá nền thông minh LaMa/i }) as HTMLInputElement;
    expect(lamaRadio.disabled).toBe(true);
    expect(within(advPanel).getByText('Sắp có')).toBeInTheDocument();
    expect(screen.queryByText(/NOT_IMPLEMENTED/)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Bắt đầu Xóa chữ/i }));
    expect(onConfirm).toHaveBeenCalledWith({
      include_types: ['speech', 'narration'],
      method: 'auto',
      dilate_px: 4,
      force: false,
    });
  });

  it('PagePreviewModal renders 3-column workspace, stepper, Coming Soon tabs, aligns split/mask at zoom 50/100/200%, handles 409 error, quick-switches pages, and restores original', async () => {
    const bubblesData = makeM3bPageBubbles();
    const inpaintInfo = makeInpaintInfo(true);
    const p2Bubbles: PageBubblesResponse = {
      ...bubblesData,
      page_id: 'p2',
      bubbles: [],
      total_count: 0,
      needs_review_count: 0,
      ignored_count: 0,
      suggested_count: 0,
    };
    const pages: PageItem[] = [
      {
        id: 'p1',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: '01.png',
        width: 800,
        height: 1200,
        file_size: 2048,
        checksum: 'chk1',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: false,
        created_at: '2026-11-27T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p1/thumbnail',
        image_url: '/api/v1/pages/p1/image',
      },
      {
        id: 'p2',
        chapter_id: 'c1',
        page_number: 2,
        original_filename: '02.png',
        width: 800,
        height: 1200,
        file_size: 2048,
        checksum: 'chk2',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: false,
        created_at: '2026-11-27T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p2/thumbnail',
        image_url: '/api/v1/pages/p2/image',
      },
    ];

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.includes('/providers')) {
        return { ok: true, status: 200, json: async () => makeProvidersPayload() };
      }
      if (url.includes('/pages/p1/bubbles')) {
        return { ok: true, status: 200, json: async () => bubblesData };
      }
      if (url.includes('/pages/p2/bubbles')) {
        return { ok: true, status: 200, json: async () => p2Bubbles };
      }
      if (url.includes('/pages/p1/inpaint/info')) {
        return { ok: true, status: 200, json: async () => inpaintInfo };
      }
      if (url.includes('/pages/p2/inpaint/info')) {
        return { ok: true, status: 200, json: async () => ({ ...inpaintInfo, page_id: 'p2', status: 'none', has_inpainted: false, has_mask: false, active_version: null }) };
      }
      if (url.includes('/pages/p1/inpaint/restore') && method === 'POST') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...inpaintInfo,
            status: 'restored',
            invalidated: false,
            has_inpainted: false,
            has_mask: false,
            active_version: null,
          }),
        };
      }
      if (url.includes('/pages/p1/inpaint') && method === 'POST') {
        const parsed = JSON.parse((init?.body as string) || '{}');
        if (parsed.method === 'lama') {
          return {
            ok: false,
            status: 409,
            json: async () => ({
              error: {
                code: 'PROVIDER_ERROR',
                message: "Inpainting provider 'lama_onnx' for method 'lama' is NOT_IMPLEMENTED.",
              },
            }),
          };
        }
        return {
          ok: true,
          status: 202,
          json: async () => ({
            id: 'job_inp_1',
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'inpaint_page',
            status: 'pending',
            current_stage: 'QUEUED',
            progress: 0,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T01:00:00Z',
            updated_at: '2026-11-27T01:00:00Z',
            is_simulation: false,
          }),
        };
      }
      if (url.includes('/jobs/job_inp_1') && method === 'GET') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: 'job_inp_1',
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'inpaint_page',
            status: 'pending',
            current_stage: 'QUEUED',
            progress: 0,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T01:00:00Z',
            updated_at: '2026-11-27T01:00:00Z',
            is_simulation: false,
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    global.fetch = fetchMock;

    useUiStore.setState({ previewPageId: 'p1', selectedBubbleId: 'b1' });
    const { Wrapper } = createWrapper(bubblesData, inpaintInfo);
    render(
      <Wrapper>
        <PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />
      </Wrapper>
    );

    // 1. Check 3-column workspace, clean 2-row header/canvas bars & right tabs ('Vùng chữ', 'Dịch', 'Kiểu')
    const stepper = await screen.findByTestId('workspace-stepper');
    expect(stepper).toHaveTextContent('Nhận diện chữ');
    expect(stepper).toHaveTextContent('Xóa chữ');
    expect(stepper).toHaveTextContent('Dịch');
    expect(stepper).toHaveTextContent('Chèn chữ');
    expect(stepper).toHaveTextContent('Xuất');

    expect(screen.getByTestId('workspace-top-bar')).toBeInTheDocument();
    expect(screen.getByTestId('workspace-canvas-toolbar')).toBeInTheDocument();
    expect(screen.getByTestId('workspace-page-strip')).toBeInTheDocument();
    const workspaceCanvas = screen.getByTestId('workspace-canvas');
    expect(workspaceCanvas.className).toContain('bg-canvas');
    expect(workspaceCanvas.className).not.toMatch(/dark:|#E6E4DC|#1E1E24/i);
    // Inpaint summary chip sits on canvas toolbar ONLY (not overlaid on canvas image)
    expect(screen.getByTestId('canvas-inpaint-chip')).toHaveTextContent('Đã xóa 2 vùng');
    expect(within(workspaceCanvas).queryByTestId('inpaint-summary-pill')).not.toBeInTheDocument();

    // Open "Thêm" section in detail card to inspect ring_trimmed_ratio tooltip & rerun controls
    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    const detailTech = screen.getByTestId('detail-technical-section');
    expect(within(detailTech).getByTestId('detail-ring-trim-ratio')).toHaveTextContent(
      'trim=45.0% (sát ngưỡng)'
    );
    expect(
      within(detailTech).getByTestId('detail-ring-trim-ratio').getAttribute('title')
    ).toContain('INPAINT_MAX_RING_TRIM_FRACTION=50.0%');

    const tabsBar = screen.getByTestId('workspace-right-tabs');
    fireEvent.click(within(tabsBar).getByRole('tab', { name: 'Dịch' }));
    expect(screen.getByTestId('workspace-tab-translate-placeholder')).toHaveTextContent('Sắp có');
    fireEvent.click(within(tabsBar).getByRole('tab', { name: 'Kiểu' }));
    expect(screen.getByTestId('workspace-tab-style-placeholder')).toHaveTextContent('Sắp có');
    fireEvent.click(within(tabsBar).getByRole('tab', { name: 'Vùng chữ' }));

    // Invalidated slim banner appears with sole Chạy lại button; TopBar primary button moves to next step ('Dịch (Sắp có)')
    expect(screen.getByTestId('workspace-primary-action')).toHaveTextContent('Dịch (Sắp có)');
    const invBanner = await screen.findByTestId('inpaint-invalidated-banner');
    fireEvent.click(within(invBanner).getByRole('button', { name: 'Chạy lại' }));
    expect(await screen.findByTestId('inpaint-modal-dialog')).toBeInTheDocument();
    fireEvent.click(within(screen.getByTestId('inpaint-modal-dialog')).getByRole('button', { name: 'Hủy' }));

    // Toggle Before / After / Split + conditional Slider + Mask
    expect(screen.queryByTestId('split-slider-control')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Đã xóa chữ' }));
    const inpImg = await screen.findByTestId('inpainted-image-layer');
    expect(inpImg.getAttribute('src')).toContain('/pages/p1/inpainted?v=2');
    expect(screen.queryByTestId('split-slider-control')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'So sánh' }));
    expect(screen.getByTestId('split-slider-control')).toBeInTheDocument();
    const slider = screen.getByLabelText('Thanh trượt so sánh trước và sau');
    fireEvent.change(slider, { target: { value: '70' } });
    expect(inpImg.style.clipPath).toContain('30.00%');
    expect(screen.getByTestId('split-divider-line').style.left).toBe('70%');

    fireEvent.click(screen.getByRole('button', { name: 'Mặt nạ' }));
    const maskImg = screen.getByTestId('inpaint-mask-layer');
    expect(maskImg.getAttribute('src')).toContain('/pages/p1/mask?v=2');

    // Verify zoom 50%, 100%, 200% via preset menu updates shared transform container cleanly
    const container = screen.getByTestId('preview-transform-container');
    fireEvent.click(screen.getByTestId('zoom-preset-menu-btn'));
    fireEvent.click(screen.getByTitle('Đặt zoom 50%'));
    expect(container.style.transform).toContain('scale(0.5)');
    fireEvent.click(screen.getByTestId('zoom-preset-menu-btn'));
    fireEvent.click(screen.getByTitle('Đặt zoom 200%'));
    expect(container.style.transform).toContain('scale(2)');
    fireEvent.click(screen.getByTestId('zoom-preset-menu-btn'));
    fireEvent.click(screen.getByTitle('Đặt zoom 100%'));
    expect(container.style.transform).toContain('scale(1)');

    // Rerun single bubble from "Thêm" inside detail card (re-open "Thêm" after tab switch)
    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    const detailSection = screen.getByTestId('detail-inpaint-section');
    fireEvent.change(within(detailSection).getByLabelText('Phương pháp xóa chữ cho vùng này'), {
      target: { value: 'opencv_ns' },
    });
    fireEvent.change(within(detailSection).getByLabelText('Độ giãn vùng xóa cho vùng này'), {
      target: { value: '6' },
    });
    fireEvent.click(within(detailSection).getByRole('button', { name: 'Xóa lại vùng này' }));

    await waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([u, i]) => {
          if (!String(u).endsWith('/pages/p1/inpaint') || (i as RequestInit)?.method !== 'POST') {
            return false;
          }
          const parsed = JSON.parse((i as RequestInit).body as string);
          return Array.isArray(parsed.bubble_ids) && parsed.bubble_ids[0] === 'b1';
        }
      );
      expect(call).toBeTruthy();
      expect(JSON.parse((call![1] as RequestInit).body as string)).toEqual({
        bubble_ids: ['b1'],
        method: 'opencv_ns',
        dilate_px: 6,
        force: true,
      });
    });

    // Filter to inpaint needs_review ("Chưa xóa xong") shows b2 cleanly
    fireEvent.click(screen.getByRole('button', { name: /Chưa xóa xong/i }));
    expect(screen.getByText('Meanwhile outside the rain fell.')).toBeInTheDocument();

    // Restore original via More (...) menu -> centered ConfirmDialog (purge_files defaults to false)
    fireEvent.click(screen.getByTestId('workspace-more-menu-btn'));
    const moreMenu = screen.getByTestId('workspace-more-menu');
    expect(within(moreMenu).getByRole('menuitem', { name: /Nhận diện lại chữ/i })).toBeInTheDocument();
    expect(within(moreMenu).getByRole('menuitem', { name: /Chạy lại Xóa chữ/i })).toBeInTheDocument();
    expect(within(moreMenu).getByRole('menuitem', { name: /Xuất dữ liệu trang/i })).toBeInTheDocument();
    fireEvent.click(within(moreMenu).getByRole('menuitem', { name: /Khôi phục ảnh gốc/i }));

    const restoreDialog = await screen.findByTestId('restore-confirm-dialog');
    fireEvent.click(within(restoreDialog).getByRole('button', { name: 'Xác nhận khôi phục' }));

    await waitFor(() => {
      const rCall = fetchMock.mock.calls.find(
        ([u, i]) =>
          String(u).includes('/pages/p1/inpaint/restore') &&
          (i as RequestInit)?.method === 'POST'
      );
      expect(rCall).toBeTruthy();
      expect(JSON.parse((rCall![1] as RequestInit).body as string)).toEqual({
        purge_files: false,
      });
    });

    // Quick-switch page via left page strip
    fireEvent.click(screen.getByTestId('page-strip-item-p2'));
    await waitFor(() => {
      expect(useUiStore.getState().previewPageId).toBe('p2');
    });
  });

  it('prevents selecting is_ignored bubbles, supports bulk type change & Remove Text Selected with confirmation', async () => {
    const bubblesData = makeM3bPageBubbles();
    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/pages/p1/bubbles/batch-type') && (init?.method || '').toUpperCase() === 'PATCH') {
        return {
          ok: true,
          status: 200,
          json: async () => bubblesData,
        };
      }
      return { ok: true, status: 200, json: async () => bubblesData };
    });
    global.fetch = fetchMock;

    const onInpaintSelected = vi.fn();
    const { Wrapper } = createWrapper(bubblesData);
    render(
      <Wrapper>
        <BubbleList
          pageId="p1"
          bubblesData={bubblesData}
          readingDirection="rtl"
          onInpaintSelectedBubbles={onInpaintSelected}
        />
      </Wrapper>
    );

    // Sticky bottom batch bar is hidden until user selects bubbles
    expect(screen.queryByTestId('bubble-batch-action-bar')).not.toBeInTheDocument();

    // Checkbox for is_ignored bubble #5 MUST be disabled & never selected via Chọn ▾ menu
    const cbIgnored = screen.getByLabelText('Chọn vùng #5') as HTMLInputElement;
    expect(cbIgnored.disabled).toBe(true);

    // 'Chọn lọc' inside Chọn ▾ menu selects ONLY the 4 non-ignored bubbles (never #5!)
    fireEvent.click(screen.getByTestId('select-menu-trigger'));
    fireEvent.click(screen.getByRole('menuitem', { name: /Chọn lọc/i }));
    expect(useUiStore.getState().selectedBubbleIds).toEqual([
      'b1',
      'b2',
      'b_free_1',
      'b_free_2',
    ]);
    expect(useUiStore.getState().selectedBubbleIds).not.toContain('b_ign');

    // Bottom batch bar is now visible
    const batchBar = screen.getByTestId('bubble-batch-action-bar');
    expect(batchBar).toHaveTextContent('Đã chọn 4');

    // Pick 'Chọn chữ ngoài bóng thoại (2)' -> selects only [b_free_1, b_free_2] (not b_ign!)
    fireEvent.click(screen.getByTestId('select-menu-trigger'));
    fireEvent.click(screen.getByRole('menuitem', { name: /Chọn chữ ngoài bóng thoại/i }));
    expect(useUiStore.getState().selectedBubbleIds).toEqual(['b_free_1', 'b_free_2']);
    expect(screen.getByTestId('bubble-batch-action-bar')).toHaveTextContent('Đã chọn 2');

    // Open 'Đổi loại' menu -> choose 'Thoại' -> confirms via centered ConfirmDialog BEFORE calling API!
    fireEvent.click(screen.getByTestId('batch-type-dropdown-btn'));
    fireEvent.click(within(screen.getByTestId('batch-type-menu')).getByRole('menuitem', { name: 'Thoại' }));
    expect(fetchMock).not.toHaveBeenCalled();

    const confirmBox = await screen.findByTestId('batch-type-confirm-dialog');
    fireEvent.click(within(confirmBox).getByRole('button', { name: 'Xác nhận đổi loại' }));

    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([u]) =>
        String(u).includes('/pages/p1/bubbles/batch-type')
      );
      expect(call).toBeTruthy();
      expect(JSON.parse((call![1] as RequestInit).body as string)).toEqual({
        bubble_ids: ['b_free_1', 'b_free_2'],
        bubble_type: 'speech',
      });
    });

    // Batch Remove Text via sticky bar button -> centered ConfirmDialog with collapsed advanced options
    fireEvent.click(screen.getByTestId('batch-inpaint-btn'));
    const confirmInp = await screen.findByTestId('batch-inpaint-confirm-dialog');
    const advDetails = within(confirmInp).getByTestId('batch-inpaint-advanced-options') as HTMLDetailsElement;
    expect(advDetails.open).toBe(false);
    expect(onInpaintSelected).not.toHaveBeenCalled();
    fireEvent.click(within(confirmInp).getByRole('button', { name: 'Xác nhận xóa chữ' }));
    expect(onInpaintSelected).toHaveBeenCalledWith(['b_free_1', 'b_free_2'], {
      method: 'auto',
      dilate_px: 4,
    });
  });

  it('displays non-automatic text_free suggestions ("Có thể là lời dẫn/thoại") and supports reject, accept one, and accept all', async () => {
    const bubblesData = makeM3bPageBubbles();
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => bubblesData,
    });
    global.fetch = fetchMock;

    const { Wrapper } = createWrapper(bubblesData);
    render(
      <Wrapper>
        <BubbleList pageId="p1" bubblesData={bubblesData} readingDirection="rtl" />
      </Wrapper>
    );

    // Never auto-calls mutation on mount
    expect(fetchMock).not.toHaveBeenCalled();
    const summaryBanner = screen.getByTestId('suggestions-summary-banner');
    expect(summaryBanner).toHaveTextContent('2 gợi ý lời dẫn/thoại');

    // Reject (dismiss) one suggestion
    const pill1 = screen.getByTestId('suggestion-pill-b_free_1');
    fireEvent.click(within(pill1).getByRole('button', { name: 'Từ chối' }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([u]) =>
        String(u).includes('/pages/p1/bubbles/suggestions')
      );
      expect(call).toBeTruthy();
      expect(JSON.parse((call![1] as RequestInit).body as string)).toEqual({
        action: 'dismiss',
        bubble_ids: ['b_free_1'],
      });
    });

    // Accept one suggestion
    const pill2 = screen.getByTestId('suggestion-pill-b_free_2');
    fireEvent.click(within(pill2).getByRole('button', { name: 'Chấp nhận' }));
    await waitFor(() => {
      const call = fetchMock.mock.calls[1];
      expect(call).toBeTruthy();
      expect(JSON.parse((call![1] as RequestInit).body as string)).toEqual({
        action: 'accept',
        bubble_ids: ['b_free_2'],
        bubble_type: 'narration',
      });
    });

    // Accept all suggestions with target='speech'
    fireEvent.change(screen.getByLabelText('Loại đích khi chấp nhận gợi ý'), {
      target: { value: 'speech' },
    });
    fireEvent.click(within(summaryBanner).getByRole('button', { name: /Chấp nhận tất cả/i }));
    await waitFor(() => {
      const call = fetchMock.mock.calls[2];
      expect(call).toBeTruthy();
      expect(JSON.parse((call![1] as RequestInit).body as string)).toEqual({
        action: 'accept',
        bubble_type: 'speech',
      });
    });
  });

  it('ChapterDetailPage exposes Remove Text Chapter button opening InpaintModal', async () => {
    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.endsWith('/chapters/c1')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: 'c1',
            project_id: 'proj1',
            title: 'Chap 1',
            chapter_number: 1,
            summary: null,
            status: 'ready',
            created_at: '2026-11-27T00:00:00Z',
            page_count: 1,
          }),
        };
      }
      if (url.endsWith('/projects/proj1')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: 'proj1',
            title: 'Manga',
            description: null,
            source_language: 'ja',
            target_language: 'vi',
            reading_direction: 'rtl',
            translation_style: 'natural',
            character_notes: null,
            status: 'active',
            created_at: '2026-11-27T00:00:00Z',
            updated_at: '2026-11-27T00:00:00Z',
            chapter_count: 1,
          }),
        };
      }
      if (url.endsWith('/chapters/c1/pages')) {
        return {
          ok: true,
          status: 200,
          json: async () => [
            {
              id: 'p1',
              chapter_id: 'c1',
              page_number: 1,
              original_filename: '01.png',
              width: 800,
              height: 1200,
              file_size: 1000,
              checksum: 'chk1',
              detected_source_language: 'ja',
              status: 'detected',
              created_at: '2026-11-27T00:00:00Z',
              thumbnail_url: '/api/v1/pages/p1/thumbnail',
              image_url: '/api/v1/pages/p1/image',
            },
          ],
        };
      }
      if (url.includes('/providers')) {
        return { ok: true, status: 200, json: async () => makeProvidersPayload() };
      }
      if (url.endsWith('/chapters/c1/inpaint') && method === 'POST') {
        return {
          ok: true,
          status: 202,
          json: async () => ({
            id: 'job_ch_inp_1',
            chapter_id: 'c1',
            page_id: null,
            parent_job_id: null,
            job_type: 'inpaint_chapter',
            status: 'pending',
            current_stage: 'QUEUED',
            progress: 0,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T01:00:00Z',
            updated_at: '2026-11-27T01:00:00Z',
            is_simulation: false,
          }),
        };
      }
      if (url.includes('/jobs/job_inp_1') && method === 'GET') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: 'job_inp_1',
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'inpaint_page',
            status: 'pending',
            current_stage: 'QUEUED',
            progress: 0,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T01:00:00Z',
            updated_at: '2026-11-27T01:00:00Z',
            is_simulation: false,
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    global.fetch = fetchMock;

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/chapters/c1']}>
          <Routes>
            <Route path="/chapters/:id" element={<ChapterDetailPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );

    const btn = await screen.findByRole('button', { name: /Remove Text Chapter/i });
    fireEvent.click(btn);
    expect(screen.getByText(/Remove Text toàn bộ Chapter #1/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Bắt đầu Xóa chữ/i }));

    await waitFor(() => {
      const call = fetchMock.mock.calls.find(
        ([u, i]) =>
          String(u).endsWith('/chapters/c1/inpaint') &&
          (i as RequestInit)?.method === 'POST'
      );
      expect(call).toBeTruthy();
    });
  });

  it('surfaces non-silent risk-skipped banner & row badge, per-bubble undo API, and pre-delete warnings', async () => {
    const bubblesData = makeM3bPageBubbles();
    // Give b1 explicit bubble_bbox and make b2 a high-risk skipped bubble
    bubblesData.bubbles[0] = {
      ...bubblesData.bubbles[0]!,
      geometry: {
        bbox: [80, 100, 260, 240],
        bubble_bbox: [70, 90, 270, 250],
        source_class: 'bubble+text_bubble',
      },
    };
    const inpaintInfo: PageInpaintInfo = {
      ...makeInpaintInfo(false),
      inpainted_count: 1,
      needs_review_count: 1,
      risk_skipped_ids: ['b_free_1'],
      risk_skipped_count: 1,
      undone_bubble_ids: [],
      bubbles: [
        {
          bubble_id: 'b1',
          bubble_type: 'speech',
          region_class: 'uniform_white',
          method_used: 'solid_fill',
          quality_flag: 'ok',
          reason: null,
          ring_std: 0.5,
          ring_mad: 0.4,
          dominant_ratio: 0.99,
          edge_density: 0.0,
          dilate_px: 4,
          mask_pixel_count: 520,
          duration_ms: 8.0,
          inpainted: true,
          used_fallback_rect: false,
          error: null,
          undone: false,
        },
        {
          bubble_id: 'b_free_1',
          bubble_type: 'unknown',
          region_class: 'complex_bg',
          method_used: 'skipped_risk',
          quality_flag: 'needs_review',
          reason: 'high_risk_skipped_in_auto',
          ring_std: 22.0,
          ring_mad: 14.0,
          dominant_ratio: 0.42,
          edge_density: 0.25,
          dilate_px: 2,
          mask_pixel_count: 0,
          duration_ms: 4.0,
          inpainted: false,
          used_fallback_rect: false,
          error: null,
          skipped_for_risk: true,
          risk_reasons: ['no_bubble_complex_bg'],
          undone: false,
        },
      ],
    };

    const pages: PageItem[] = [
      {
        id: 'p1',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: 'p1.png',
        file_size: 1000,
        checksum: 'chk1',
        width: 800,
        height: 1200,
        detected_source_language: 'ja',
        status: 'inpainted',
        low_resolution: false,
        created_at: '2026-11-27T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p1/thumbnail',
        image_url: '/api/v1/pages/p1/image',
      },
    ];

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.includes('/bubbles/b1/inpaint/restore') && method === 'POST') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...inpaintInfo,
            active_version: 3,
            inpainted_count: 0,
            undone_bubble_ids: ['b1'],
            bubbles: [
              { ...inpaintInfo.bubbles[0]!, inpainted: false, undone: true },
              inpaintInfo.bubbles[1]!,
            ],
          }),
        };
      }
      if (url.endsWith('/pages/p1/inpaint') && method === 'POST') {
        return {
          ok: true,
          status: 202,
          json: async () => ({
            id: 'job_inp_risk_1',
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'inpaint_page',
            status: 'pending',
            current_stage: 'QUEUED',
            progress: 0,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T00:00:00Z',
            updated_at: '2026-11-27T00:00:00Z',
            is_simulation: false,
          }),
        };
      }
      if (url.includes('/jobs/job_inp_risk_1')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: 'job_inp_risk_1',
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'inpaint_page',
            status: 'pending',
            current_stage: 'QUEUED',
            progress: 0,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T00:00:00Z',
            updated_at: '2026-11-27T00:00:00Z',
            is_simulation: false,
          }),
        };
      }
      if (url.includes('/pages/p1/bubbles')) {
        return { ok: true, status: 200, json: async () => bubblesData };
      }
      if (url.includes('/pages/p1/inpaint/info')) {
        return { ok: true, status: 200, json: async () => inpaintInfo };
      }
      if (url.includes('/providers')) {
        return { ok: true, status: 200, json: async () => makeProvidersPayload() };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    global.fetch = fetchMock;

    const { Wrapper } = createWrapper(bubblesData, inpaintInfo);
    useUiStore.setState({ previewPageId: 'p1', selectedBubbleId: 'b1' });
    render(
      <Wrapper>
        <PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />
      </Wrapper>
    );

    // 1. Non-silent risk-skipped banner & row badge appear
    const riskBanner = await screen.findByTestId('inpaint-risk-skipped-banner');
    expect(riskBanner).toHaveTextContent('1 vùng chưa xóa vì có rủi ro');
    expect(screen.getByTestId('row-risk-skipped-b_free_1')).toHaveTextContent(
      'Chưa xóa (rủi ro)'
    );

    // 2. Per-bubble undo on b1 calls POST /pages/p1/bubbles/b1/inpaint/restore
    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    const undoBtn = await screen.findByTestId('undo-bubble-inpaint-btn');
    expect(undoBtn).toHaveTextContent('Hoàn tác xóa vùng này');
    fireEvent.click(undoBtn);
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(
          ([u, i]) =>
            String(u).includes('/pages/p1/bubbles/b1/inpaint/restore') &&
            (i as RequestInit)?.method === 'POST'
        )
      ).toBe(true);
    });

    // 3. Clicking riskBanner filter button shows filtered risky bubble; whole-page InpaintModal warns upfront when Ngoại bóng thoại is checked
    fireEvent.click(within(riskBanner).getByRole('button', { name: /Xem/i }));
    fireEvent.click(screen.getByTestId('workspace-more-menu-btn'));
    fireEvent.click(
      within(screen.getByTestId('workspace-more-menu')).getByRole('menuitem', {
        name: /Chạy lại Xóa chữ/i,
      })
    );
    const inpModal = await screen.findByTestId('inpaint-modal-dialog');
    fireEvent.click(within(inpModal).getByLabelText('Chữ ngoài bóng thoại'));
    expect(await screen.findByTestId('inpaint-modal-risk-warning')).toBeInTheDocument();
    fireEvent.click(within(inpModal).getByRole('button', { name: 'Hủy' }));

    // 4. Clicking risk-skipped bubble b_free_1 displays reason box and triggers pre-delete ConfirmDialog with allow_high_risk: true
    fireEvent.click(screen.getByText('Đêm hôm đó mọi thứ thay đổi.'));
    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    expect(await screen.findByTestId('detail-inpaint-risk-box')).toHaveTextContent(
      'Chữ nằm trên nền tranh phức tạp, không có viền bóng thoại bao quanh'
    );
    fireEvent.click(
      within(screen.getByTestId('detail-inpaint-section')).getByRole('button', {
        name: 'Xóa lại vùng này',
      })
    );
    const singleRiskDialog = await screen.findByTestId('single-inpaint-risk-dialog');
    fireEvent.click(
      within(singleRiskDialog).getByRole('button', { name: 'Vẫn xóa vùng này' })
    );
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([u, i]) => {
        if (!String(u).endsWith('/pages/p1/inpaint') || (i as RequestInit)?.method !== 'POST') {
          return false;
        }
        const parsed = JSON.parse((i as RequestInit).body as string);
        return Array.isArray(parsed.bubble_ids) && parsed.bubble_ids[0] === 'b_free_1';
      });
      expect(call).toBeTruthy();
      expect(JSON.parse((call![1] as RequestInit).body as string)).toEqual({
        bubble_ids: ['b_free_1'],
        method: 'auto',
        dilate_px: 2,
        force: true,
        allow_high_risk: true,
      });
    });
  });

  it('displays non-silent border-loss revert message on canvas frame, bubble row, and detail card with preview trigger', async () => {
    const bubblesData = makeM3bPageBubbles();
    const baseInfo = makeInpaintInfo(false);
    const revertInfo: PageInpaintInfo = {
      ...baseInfo,
      inpainted_count: 1,
      needs_review_count: 1,
      risk_skipped_ids: ['b1'],
      risk_skipped_count: 1,
      bubbles: [
        {
          ...baseInfo.bubbles[0]!,
          method_used: 'reverted_risk',
          quality_flag: 'needs_review',
          reason: 'post_border_loss_reverted',
          mask_pixel_count: 0,
          inpainted: false,
          skipped_for_risk: true,
          reverted_due_to_risk: true,
          risk_reasons: ['post_border_loss_reverted'],
        },
        baseInfo.bubbles[1]!,
      ],
    };

    const pages: PageItem[] = [
      {
        id: 'p1',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: 'p1.png',
        file_size: 1000,
        checksum: 'chk1',
        width: 800,
        height: 1200,
        detected_source_language: 'ja',
        status: 'inpainted',
        low_resolution: false,
        created_at: '2026-11-27T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p1/thumbnail',
        image_url: '/api/v1/pages/p1/image',
      },
    ];

    global.fetch = vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/pages/p1/bubbles')) {
        return { ok: true, status: 200, json: async () => bubblesData };
      }
      if (url.includes('/pages/p1/inpaint/info')) {
        return { ok: true, status: 200, json: async () => revertInfo };
      }
      if (url.includes('/providers')) {
        return { ok: true, status: 200, json: async () => makeProvidersPayload() };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });

    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    qc.setQueryData(BUBBLE_KEYS.byPage('p1'), bubblesData);
    qc.setQueryData(INPAINT_KEYS.byPage('p1'), revertInfo);

    useUiStore.setState({
      previewPageId: 'p1',
      selectedBubbleId: 'b1',
      editorToolMode: 'select',
      bubbleFilter: 'all',
    });
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />
        </MemoryRouter>
      </QueryClientProvider>
    );

    const frameCallout = await screen.findByTestId('frame-reverted-risk-b1');
    expect(frameCallout).toHaveTextContent(
      'Chưa xóa vì viền bong bóng có thể bị mất. Xem trước và xóa thử?'
    );
    expect(screen.getByTestId('bubble-box-b1').getAttribute('data-reverted-risk')).toBe('true');

    expect(screen.getByTestId('row-reverted-risk-b1')).toHaveTextContent(
      'Chưa xóa vì viền bong bóng có thể bị mất. Xem trước và xóa thử?'
    );

    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    const riskBox = await screen.findByTestId('detail-inpaint-risk-box');
    expect(riskBox).toHaveTextContent(
      'Chưa xóa vì viền bong bóng có thể bị mất. Xem trước và xóa thử?'
    );
    fireEvent.click(screen.getByTestId('detail-reverted-preview-btn'));
    expect(await screen.findByTestId('single-inpaint-risk-dialog')).toBeInTheDocument();
  });

  it('shows detach/attach balloon actions on selected frame, detail card, TopBar menu, and stale notices when invalidated', async () => {
    const baseBubbles = makeM3bPageBubbles();
    const speechUnlinked: Bubble = {
      ...baseBubbles.bubbles[0]!,
      id: 'b_unlinked',
      reading_order: 2,
      bubble_type: 'speech',
      geometry: { bbox: [320, 320, 480, 460], bubble_bbox: null, source_class: 'manual' },
      current_ocr: {
        ...baseBubbles.bubbles[0]!.current_ocr!,
        id: 'o2',
        bubble_id: 'b_unlinked',
        source_text: 'Chưa gắn bóng',
      },
    };
    const bubblesData: PageBubblesResponse = {
      ...baseBubbles,
      total_count: 2,
      bubbles: [
        {
          ...baseBubbles.bubbles[0]!,
          geometry: {
            bbox: [80, 100, 260, 240],
            bubble_bbox: [60, 80, 280, 260],
            source_class: 'bubble+text_bubble',
          },
        },
        speechUnlinked,
      ],
    };
    const staleInfo: PageInpaintInfo = {
      ...makeInpaintInfo(),
      status: 'invalidated',
      invalidated: true,
      has_inpainted: true,
      risk_skipped_ids: ['b_unlinked'],
      risk_skipped_count: 1,
      bubbles: [
        makeInpaintInfo().bubbles[0]!,
        {
          ...makeInpaintInfo().bubbles[0]!,
          bubble_id: 'b_unlinked',
          method_used: 'skipped_risk',
          quality_flag: 'needs_review',
          reason: 'no_bubble_complex_bg',
          mask_pixel_count: 0,
          inpainted: false,
          skipped_for_risk: true,
          risk_reasons: ['no_bubble_complex_bg'],
        },
      ],
    };
    const pages: PageItem[] = [
      {
        id: 'p1',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: 'p1.png',
        file_size: 1000,
        checksum: 'chk1',
        width: 800,
        height: 1200,
        detected_source_language: 'ja',
        status: 'inpainted',
        low_resolution: false,
        created_at: '2026-11-27T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p1/thumbnail',
        image_url: '/api/v1/pages/p1/image',
      },
    ];

    const detachUrls: string[] = [];
    const attachPageUrls: string[] = [];
    global.fetch = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.includes('/bubbles/b1/detach-bubble') && method === 'POST') {
        detachUrls.push(url);
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...bubblesData.bubbles[0]!,
            geometry: {
              ...bubblesData.bubbles[0]!.geometry,
              bubble_bbox: null,
              source_class: 'manual',
              manual_no_bubble: true,
            },
          }),
        };
      }
      if (url.includes('/pages/p1/bubbles/attach-bubbles') && method === 'POST') {
        attachPageUrls.push(url);
        return {
          ok: true,
          status: 202,
          json: async () => ({
            id: 'attach_job_1',
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'attach_bubbles',
            status: 'completed',
            current_stage: 'ATTACH_FINISHED',
            progress: 100,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T00:00:00Z',
            updated_at: '2026-11-27T00:00:00Z',
            is_simulation: false,
          }),
        };
      }
      if (url.includes('/jobs/attach_job_1')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: 'attach_job_1',
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'attach_bubbles',
            status: 'completed',
            current_stage: 'ATTACH_FINISHED',
            progress: 100,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T00:00:00Z',
            updated_at: '2026-11-27T00:00:00Z',
            is_simulation: false,
          }),
        };
      }
      if (url.includes('/pages/p1/bubbles')) {
        return { ok: true, status: 200, json: async () => bubblesData };
      }
      if (url.includes('/pages/p1/inpaint/info')) {
        return { ok: true, status: 200, json: async () => staleInfo };
      }
      if (url.includes('/providers')) {
        return { ok: true, status: 200, json: async () => makeProvidersPayload() };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });

    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    qc.setQueryData(BUBBLE_KEYS.byPage('p1'), bubblesData);
    qc.setQueryData(INPAINT_KEYS.byPage('p1'), staleInfo);

    useUiStore.setState({
      previewPageId: 'p1',
      selectedBubbleId: 'b1',
      editorToolMode: 'select',
      bubbleFilter: 'all',
    });

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />
        </MemoryRouter>
      </QueryClientProvider>
    );

    // 1. Selected frame shows "Không thuộc bóng thoại nào" directly on overlay SVG
    const frameDetach = await screen.findByTestId('frame-detach-bubble-btn-b1');
    expect(frameDetach).toHaveTextContent('Không thuộc bóng thoại nào');

    // 2. Detail panel "Xóa chữ" shows stale badge + stale alert + detach button
    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    expect(screen.getByTestId('detail-inpaint-status-badge')).toHaveTextContent('Đã hết hiệu lực');
    expect(screen.getByTestId('detail-inpaint-invalidated-notice')).toHaveTextContent('hết hiệu lực');
    expect(screen.getByTestId('detail-detach-bubble-btn')).toHaveTextContent('Không thuộc bóng thoại nào');

    // Click detach on overlay
    fireEvent.click(frameDetach);
    await waitFor(() => {
      expect(detachUrls.length).toBe(1);
    });

    // 3. Risk-skipped unlinked bubble shows reason + "Gắn lại bóng thoại" right on row, on frame overlay, in detail risk box & TopBar menu
    expect(screen.getByTestId('row-risk-details-b_unlinked')).toHaveTextContent('không có viền bóng thoại');
    expect(screen.getByTestId('row-attach-bubble-btn-b_unlinked')).toHaveTextContent('Gắn lại bóng thoại');

    useUiStore.setState({ selectedBubbleId: 'b_unlinked' });
    expect(await screen.findByTestId('frame-attach-bubble-btn-b_unlinked')).toHaveTextContent('Gắn lại bóng thoại');

    fireEvent.click(screen.getByTestId('workspace-more-menu-btn'));
    const attachMenu = screen.getByTestId('menu-attach-page-bubbles');
    expect(attachMenu).toHaveTextContent('Gắn lại bóng thoại');
    fireEvent.click(attachMenu);
    await waitFor(() => {
      expect(attachPageUrls.length).toBe(1);
    });

    // 4. InpaintModal displays stale notice when invalidated
    fireEvent.click(within(screen.getByTestId('inpaint-invalidated-banner')).getByRole('button', { name: 'Chạy lại' }));
    expect(await screen.findByTestId('inpaint-modal-stale-notice')).toHaveTextContent('hết hiệu lực');
  });
});

