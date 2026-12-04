import React from 'react';
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BubbleOverlay } from '@/components/bubbles/BubbleOverlay';
import { BubbleList } from '@/components/bubbles/BubbleList';
import { DetectModal } from '@/components/bubbles/DetectModal';
import { CreateProjectModal } from '@/components/project/CreateProjectModal';
import { ProjectDetailPage } from '@/pages/ProjectDetailPage';
import { PageThumbnailCard } from '@/components/pages/PageThumbnailCard';
import { PagePreviewModal } from '@/components/pages/PagePreviewModal';
import { useUiStore } from '@/stores/uiStore';
import {
  Bubble,
  PageBubblesResponse,
  PageInpaintInfo,
  PageItem,
  ProvidersListResponse,
} from '@/types';

const sampleBubbles: Bubble[] = [
  {
    id: 'b1',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'speech',
    geometry: {
      bbox: [100, 100, 250, 220],
      source_class: 'bubble+text_bubble',
      panel_order: 1,
    },
    mask_path: null,
    reading_order: 1,
    speaker_id: null,
    confidence: 0.94,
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
      source_text: 'こんにちは',
      detected_language: 'ja',
      confidence: 0.96,
      orientation: 'vertical',
      is_manual_edit: false,
      is_current: true,
      status: 'valid',
      created_at: '2026-11-26T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-26T00:00:00Z',
    updated_at: '2026-11-26T00:00:00Z',
  },
  {
    id: 'b2',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'unknown',
    geometry: { bbox: [300, 400, 420, 520], source_class: 'text_free' },
    mask_path: null,
    reading_order: 2,
    speaker_id: null,
    confidence: 0.72,
    status: 'needs_review',
    is_manual: false,
    order_locked: false,
    is_ignored: true,
    low_confidence: false,
    needs_review: true,
    review_reasons: ['text_free', 'ocr_suspect'],
    ocr_invalidated: false,
    current_ocr: {
      id: 'o2',
      bubble_id: 'b2',
      provider: 'manga_ocr_onnx',
      provider_version: '1.0',
      source_text: 'ああああああ',
      detected_language: 'ja',
      confidence: 0.91,
      orientation: 'vertical',
      is_manual_edit: false,
      is_current: true,
      status: 'valid',
      created_at: '2026-11-26T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-26T00:00:00Z',
    updated_at: '2026-11-26T00:00:00Z',
  },
];

const samplePageBubbles: PageBubblesResponse = {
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
  panels: [{ panel_id: 'panel_001', order: 1, bbox: [20, 20, 780, 1180] }],
  warnings: [],
  total_count: 2,
  needs_review_count: 0, // b2 is ignored so excluded from page needs_review_count / !N
  ignored_count: 1,
  bubbles: sampleBubbles,
};

function renderWithQuery(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe('M2b-1 components', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
    useUiStore.setState({
      previewPageId: null,
      selectedBubbleId: null,
      hoveredBubbleId: null,
      bubbleFilter: 'all',
      showPanelOverlay: false,
    });
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it('BubbleOverlay renders SVG viewBox, panels when toggled, and selects bubble on click', () => {
    useUiStore.setState({ showPanelOverlay: true });
    const { container } = render(
      <BubbleOverlay
        width={800}
        height={1200}
        bubbles={sampleBubbles}
        panels={samplePageBubbles.panels}
      />
    );

    const svg = container.querySelector('svg');
    expect(svg).toBeTruthy();
    expect(svg?.getAttribute('viewBox')).toBe('0 0 800 1200');
    expect(screen.getByText('P1')).toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
    expect(screen.getByText('2')).toBeInTheDocument();
    expect(screen.getByText('!')).toBeInTheDocument();

    fireEvent.click(screen.getByText('1').closest('g')!);
    expect(useUiStore.getState().selectedBubbleId).toBe('b1');
  });

  it('BubbleList filters bubbles, respects readingDirection prop, and toggles is_ignored via API', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ ...sampleBubbles[0], is_ignored: true }),
    });
    global.fetch = fetchMock;

    renderWithQuery(
      <BubbleList
        pageId="p1"
        bubblesData={samplePageBubbles}
        readingDirection="ltr"
      />
    );

    expect(screen.getByText('Trái sang phải')).toBeInTheDocument();
    expect(screen.getByText('こんにちは')).toBeInTheDocument();
    expect(screen.getByText('ああああああ')).toBeInTheDocument();

    // Filter to ignored only -> only b2 visible
    fireEvent.click(screen.getByText('Bị bỏ qua').closest('button')!);
    expect(screen.queryByText('こんにちは')).not.toBeInTheDocument();
    expect(screen.getByText('ああああああ')).toBeInTheDocument();

    // Select b2 -> open "Thêm" section -> check friendly review reasons
    fireEvent.click(screen.getByText('ああああああ'));
    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    expect(screen.getByText('Chữ có dấu hiệu lạ')).toBeInTheDocument();
    expect(
      screen.getByTitle('Chữ nằm trực tiếp trên nền tranh hoặc hiệu ứng. (text_free)')
    ).toHaveTextContent('Chữ ngoài bóng thoại');

    // Reset filter to all, select b1, open "Thêm", and click Bỏ qua
    fireEvent.click(screen.getByText('Tất cả').closest('button')!);
    fireEvent.click(screen.getByText('こんにちは'));
    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    fireEvent.click(
      screen.getByTitle('Bỏ qua vùng này khi xóa chữ và dịch (phím K)')
    );

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toContain('/bubbles/b1');
    expect((init as RequestInit).method).toBe('PUT');
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      is_ignored: true,
    });
  });

  it('PagePreviewModal strictly obeys API low_resolution flag instead of any hardcoded client threshold', async () => {
    const pages: PageItem[] = [
      {
        id: 'p_900',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: '900px.png',
        width: 900,
        height: 1100,
        file_size: 1000,
        checksum: 'abc',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: false,
        low_resolution_warning: null,
        created_at: '2026-11-26T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p_900/thumbnail',
        image_url: '/api/v1/pages/p_900/image',
      },
      {
        id: 'p_low',
        chapter_id: 'c1',
        page_number: 2,
        original_filename: 'low.png',
        width: 500,
        height: 700,
        file_size: 500,
        checksum: 'def',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: true,
        low_resolution_warning: 'Low resolution image (500x700px, long edge 700px < 800px)',
        created_at: '2026-11-26T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p_low/thumbnail',
        image_url: '/api/v1/pages/p_low/image',
      },
    ];

    global.fetch = vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/providers')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            providers: [],
            default_detection_provider: 'ogkalu_rtdetr_onnx',
            default_ocr_provider_ja: 'manga_ocr_onnx',
            models_root: 'models',
            worker_online: false,
            active_workers: 0,
            worker_command: 'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker',
            download_command: 'backend\\.venv\\Scripts\\python.exe scripts\\download_models.py',
          }),
        };
      }
      if (url.includes('/pages/p_low/bubbles')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...samplePageBubbles,
            page_id: 'p_low',
            low_resolution: true,
            low_resolution_warning: 'Low resolution image (500x700px, long edge 700px < 800px)',
            warnings: ['Low resolution image (500x700px, long edge 700px < 800px)'],
          }),
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({ ...samplePageBubbles, page_id: 'p_900' }),
      };
    });

    // 1. Page 900x1100 with API low_resolution=false must NOT trigger low-res badge (no hardcoded 1200!)
    useUiStore.setState({ previewPageId: 'p_900' });
    renderWithQuery(<PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />);
    await waitFor(() => {
      expect(screen.getByText('Trang 1 / 2')).toBeInTheDocument();
    });
    expect(screen.queryByText('Độ phân giải thấp')).not.toBeInTheDocument();

    // 2. Navigate to page p_low with API low_resolution=true -> renders badge + API warning
    fireEvent.click(screen.getByTitle('Trang sau (→)'));
    await waitFor(() => {
      expect(screen.getByText('Độ phân giải thấp')).toBeInTheDocument();
    });
  });

  it('PageThumbnailCard renders status badges accurately', () => {
    const basePage: PageItem = {
      id: 'p1',
      chapter_id: 'c1',
      page_number: 1,
      original_filename: '01.png',
      width: 500,
      height: 700,
      file_size: 100,
      checksum: 'x',
      detected_source_language: null,
      status: 'pending',
      low_resolution: true,
      bubble_count: 0,
      needs_review_count: 0,
      created_at: '2026-11-26T00:00:00Z',
      thumbnail_url: '/api/v1/pages/p1/thumbnail',
      image_url: '/api/v1/pages/p1/image',
    };

    renderWithQuery(
      <PageThumbnailCard
        page={basePage}
        chapterId="c1"
        isFirst={true}
        isLast={true}
        onMoveUp={() => {}}
        onMoveDown={() => {}}
      />
    );
    expect(screen.getByText('Chưa detect')).toBeInTheDocument();
    expect(screen.getByText('Low-res')).toBeInTheDocument();
  });

  it('DetectModal displays unified worker command and never fake run_worker.py', () => {
    const mockProviders: ProvidersListResponse = {
      providers: [
        {
          provider_type: 'detection',
          name: 'ogkalu_rtdetr_onnx',
          version: '1.0',
          capabilities: [],
          supported_languages: ['*'],
          requires_gpu: false,
          license: 'MIT',
          status: 'IMPLEMENTED',
          healthy: false,
          model_downloaded: false,
          loaded: false,
          message: 'Missing',
        },
      ],
      default_detection_provider: 'ogkalu_rtdetr_onnx',
      default_ocr_provider_ja: 'manga_ocr_onnx',
      models_root: 'models',
      worker_online: false,
      active_workers: 0,
      worker_command: 'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker',
      download_command: 'backend\\.venv\\Scripts\\python.exe scripts\\download_models.py',
    };

    render(
      <DetectModal
        isOpen={true}
        onClose={() => {}}
        onConfirm={() => {}}
        isPending={false}
        title="Detect trang 1"
        providersData={mockProviders}
      />
    );

    expect(
      screen.getByText('cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker')
    ).toBeInTheDocument();
    expect(screen.queryByText(/run_worker\.py/)).not.toBeInTheDocument();
    // Friendly mode copy without exposing technical flags keep_manual/reset_all
    expect(screen.getByText(/Giữ các chỉnh sửa thủ công/i)).toBeInTheDocument();
    expect(screen.getByText(/Làm mới toàn bộ/i)).toBeInTheDocument();
    expect(screen.queryByText(/keep_manual/)).not.toBeInTheDocument();
    expect(screen.queryByText(/reset_all/)).not.toBeInTheDocument();
  });

  it('shows short friendly reason chips on rows, renames tab to Cần xem lại chữ, adds Chỉ có dấu câu filter, and supports single + batch Đánh dấu đã xem with distinct button vs status styling', async () => {
    const baseB1 = sampleBubbles[0]!;
    const baseB2 = sampleBubbles[1]!;
    const bubbles: Bubble[] = [
      {
        ...baseB1,
        id: 'b_bubble_only',
        reading_order: 1,
        status: 'needs_review',
        needs_review: true,
        is_punctuation_only: false,
        review_reasons: ['bubble_only', 'ocr_low'],
        current_ocr: {
          ...baseB1.current_ocr!,
          source_text: 'ボクッ',
          confidence: 0.64,
        },
      },
      {
        ...baseB1,
        id: 'b_punct',
        reading_order: 2,
        status: 'detected',
        needs_review: false,
        is_punctuation_only: true,
        review_reasons: [],
        current_ocr: {
          ...baseB1.current_ocr!,
          id: 'o_punct',
          bubble_id: 'b_punct',
          source_text: '...',
          confidence: 0.93,
        },
      },
      {
        ...baseB2,
        id: 'b_text_free',
        reading_order: 3,
        is_ignored: false,
        needs_review: true,
        is_punctuation_only: false,
        review_reasons: ['text_free'],
      },
      {
        ...baseB1,
        id: 'b_reviewed',
        reading_order: 4,
        status: 'reviewed',
        needs_review: false,
        is_punctuation_only: false,
        review_reasons: [],
        current_ocr: {
          ...baseB1.current_ocr!,
          id: 'o_rev',
          bubble_id: 'b_reviewed',
          source_text: '確認済み',
          confidence: 0.96,
        },
      },
    ];
    const pageData: PageBubblesResponse = {
      ...samplePageBubbles,
      total_count: 4,
      needs_review_count: 2,
      punctuation_only_count: 1,
      ignored_count: 0,
      bubbles,
    };

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/pages/p1/bubbles/batch-review') && (init?.method || '').toUpperCase() === 'PATCH') {
        return { ok: true, status: 200, json: async () => pageData };
      }
      if (url.includes('/bubbles/b_bubble_only') && (init?.method || '').toUpperCase() === 'PUT') {
        return {
          ok: true,
          status: 200,
          json: async () => ({ ...bubbles[0], status: 'reviewed', needs_review: false, review_reasons: [] }),
        };
      }
      return { ok: true, status: 200, json: async () => pageData };
    });
    global.fetch = fetchMock;

    renderWithQuery(
      <BubbleList pageId="p1" bubblesData={pageData} readingDirection="rtl" />
    );

    // Tab renamed to "Cần xem lại chữ" (old "Cần kiểm tra" removed) + "Chỉ có dấu câu" tab present
    expect(screen.getByRole('button', { name: /Cần xem lại chữ/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Cần kiểm tra/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Chỉ có dấu câu/i })).toBeInTheDocument();

    // Row displays short friendly reason chips directly (not just "!")
    expect(screen.getByTestId('row-reason-chip-b_bubble_only-bubble_only')).toHaveTextContent('Bóng không rõ chữ');
    expect(screen.getByTestId('row-reason-chip-b_bubble_only-ocr_low')).toHaveTextContent('Chữ đọc thấp');
    expect(screen.getByTestId('row-reason-chip-b_text_free-text_free')).toHaveTextContent('Chữ ngoài bóng thoại');
    expect(screen.getByTestId('row-punct-only-b_punct')).toHaveTextContent('Chỉ có dấu câu');

    // Filter to "Chỉ có dấu câu" shows ONLY b_punct and still allows opening & editing it
    fireEvent.click(screen.getByRole('button', { name: /Chỉ có dấu câu/i }));
    expect(screen.queryByText('ボクッ')).not.toBeInTheDocument();
    expect(screen.getByText('...')).toBeInTheDocument();
    fireEvent.click(screen.getByText('...'));
    expect(screen.getByTestId('bubble-detail-b_punct')).toBeInTheDocument();
    expect(screen.getByLabelText('Chỉnh sửa chữ gốc')).toHaveValue('...');

    // Switch back to all and mark single region seen cleanly
    // Verify distinct labels & styling: button = "Đánh dấu đã xem" (bordered shadow button) vs status = "✓ Đã xem" (flat rounded-full badge)
    fireEvent.click(screen.getByRole('button', { name: /Tất cả/i }));
    const markBtn = screen.getByTestId('row-mark-reviewed-btn-b_bubble_only');
    expect(markBtn).toHaveTextContent('Đánh dấu đã xem');
    expect(markBtn.className).toContain('shadow-hard-xs');
    expect(markBtn.className).not.toContain('rounded-full');

    const reviewedBadge = screen.getByTestId('row-reviewed-badge-b_reviewed');
    expect(reviewedBadge).toHaveTextContent('Đã xem');
    expect(reviewedBadge.className).toContain('rounded-full');
    expect(reviewedBadge.className).not.toContain('shadow-hard-xs');

    fireEvent.click(markBtn);
    await waitFor(() => {
      const putCall = fetchMock.mock.calls.find(
        ([u, i]) => String(u).includes('/bubbles/b_bubble_only') && (i as RequestInit)?.method === 'PUT'
      );
      expect(putCall).toBeTruthy();
      expect(JSON.parse((putCall![1] as RequestInit).body as string)).toEqual({ status: 'reviewed' });
    });

    // Select 2 regions -> bottom sticky batch bar "Đánh dấu đã xem" calls PATCH /batch-review
    fireEvent.click(screen.getByLabelText('Chọn vùng #1'));
    fireEvent.click(screen.getByLabelText('Chọn vùng #3'));
    const batchBar = screen.getByTestId('bubble-batch-action-bar');
    expect(batchBar).toHaveTextContent('Đánh dấu đã xem');
    fireEvent.click(screen.getByTestId('batch-review-btn'));
    await waitFor(() => {
      const batchCall = fetchMock.mock.calls.find(
        ([u, i]) => String(u).includes('/pages/p1/bubbles/batch-review') && (i as RequestInit)?.method === 'PATCH'
      );
      expect(batchCall).toBeTruthy();
      expect(JSON.parse((batchCall![1] as RequestInit).body as string)).toEqual({
        bubble_ids: ['b_bubble_only', 'b_text_free'],
        reviewed: true,
      });
    });
  });

  it('assigns each bubble to exactly one primary group (Chưa xóa xong > Cần xem lại chữ > Chỉ có dấu câu > Ổn), matches tab counts to row counts, and shows all reason chips', () => {
    const baseB1 = sampleBubbles[0]!;
    const bubbles: Bubble[] = [
      // 1. Inpaint dirty + also needs_review -> MUST go ONLY to "Chưa xóa xong"
      {
        ...baseB1,
        id: 'b_dirty',
        reading_order: 1,
        status: 'needs_review',
        needs_review: true,
        is_punctuation_only: false,
        review_reasons: ['ocr_low'],
        current_ocr: { ...baseB1.current_ocr!, source_text: 'dirty_text', confidence: 0.5 },
      },
      // 2. Punct-only + detection_low + bubble_only -> MUST go ONLY to "Cần xem lại chữ" with chip "Khung có thể sai"
      {
        ...baseB1,
        id: 'b_punct_det_low',
        reading_order: 2,
        status: 'needs_review',
        needs_review: true,
        is_punctuation_only: true,
        review_reasons: ['detection_low', 'bubble_only'],
        current_ocr: { ...baseB1.current_ocr!, source_text: '...!', confidence: 0.57 },
      },
      // 3. Punct-only + bubble_only (good det) -> MUST go ONLY to "Chỉ có dấu câu", still renders "Bóng không rõ chữ" chip
      {
        ...baseB1,
        id: 'b_punct_clean',
        reading_order: 3,
        status: 'detected',
        needs_review: false,
        is_punctuation_only: true,
        review_reasons: ['bubble_only'],
        current_ocr: { ...baseB1.current_ocr!, source_text: '...', confidence: 0.93 },
      },
      // 4. Clean OK bubble -> "Ổn" (none of the 3 issue tabs)
      {
        ...baseB1,
        id: 'b_ok',
        reading_order: 4,
        status: 'detected',
        needs_review: false,
        is_punctuation_only: false,
        review_reasons: [],
        current_ocr: { ...baseB1.current_ocr!, source_text: '大丈夫', confidence: 0.99 },
      },
      // 5. Ignored bubble that ALSO has text_free + needs_review + punct + inpaint needs_review
      // -> MUST appear ONLY in "Bị bỏ qua" and "Tất cả" (NEVER in Chưa xóa xong / Cần xem lại chữ / Chỉ có dấu câu / Chữ ngoài bóng thoại)
      {
        ...baseB1,
        id: 'b_ignored_all',
        reading_order: 5,
        bubble_type: 'unknown',
        geometry: { bbox: [300, 300, 380, 380], source_class: 'text_free' },
        status: 'needs_review',
        is_ignored: true,
        needs_review: true,
        is_punctuation_only: true,
        review_reasons: ['text_free'],
        current_ocr: { ...baseB1.current_ocr!, source_text: '...', confidence: 0.5 },
      },
    ];

    const pageData: PageBubblesResponse = {
      ...samplePageBubbles,
      total_count: 5,
      needs_review_count: 2, // b_dirty + b_punct_det_low (b_ignored_all excluded!)
      punctuation_only_count: 1,
      ignored_count: 1,
      bubbles,
    };

    const inpaintInfo = {
      page_id: 'p1',
      has_inpainted: true,
      bubbles: [
        {
          bubble_id: 'b_dirty',
          bubble_type: 'speech',
          inpainted: true,
          method_used: 'lama',
          region_class: 'complex_bg',
          quality_flag: 'needs_review',
          skipped_for_risk: false,
          reverted_due_to_risk: false,
          mask_pixel_count: 120,
        },
        {
          bubble_id: 'b_punct_det_low',
          bubble_type: 'speech',
          inpainted: true,
          method_used: 'solid_fill',
          region_class: 'uniform_bg',
          quality_flag: 'ok',
          skipped_for_risk: false,
          reverted_due_to_risk: false,
          mask_pixel_count: 40,
        },
        {
          bubble_id: 'b_ignored_all',
          bubble_type: 'unknown',
          inpainted: false,
          method_used: 'none',
          region_class: 'complex_bg',
          quality_flag: 'needs_review',
          skipped_for_risk: true,
          reverted_due_to_risk: false,
          mask_pixel_count: 0,
        },
      ],
    } as unknown as PageInpaintInfo;

    const { container } = renderWithQuery(
      <BubbleList
        pageId="p1"
        bubblesData={pageData}
        inpaintInfo={inpaintInfo}
        readingDirection="rtl"
      />
    );

    const getVisibleRowOrders = () =>
      Array.from(
        container.querySelectorAll('input[aria-label^="Chọn vùng #"]')
      ).map((el) => el.getAttribute('aria-label')!.replace('Chọn vùng #', ''));

    // Check "Tất cả" -> includes all 5 bubbles
    const allBtn = screen.getByRole('button', { name: /Tất cả/i });
    expect(allBtn).toHaveTextContent('5');
    expect(getVisibleRowOrders()).toEqual(['1', '2', '3', '4', '5']);

    // Check ALL reason chips are rendered regardless of group (b_punct_clean is in "Chỉ có dấu câu" yet shows "Bóng không rõ chữ")
    expect(screen.getByTestId('row-reason-chip-b_punct_clean-bubble_only')).toHaveTextContent('Bóng không rõ chữ');
    expect(screen.getByTestId('row-reason-chip-b_punct_det_low-detection_low')).toHaveTextContent('Khung có thể sai');

    // Tab 1: Chưa xóa xong (1) -> only #1 (b_dirty; #5 ignored excluded!)
    const dirtyBtn = screen.getByRole('button', { name: /Chưa xóa xong/i });
    expect(dirtyBtn).toHaveTextContent('1');
    fireEvent.click(dirtyBtn);
    const dirtyRows = getVisibleRowOrders();
    expect(dirtyRows).toEqual(['1']);
    expect(dirtyRows.length).toBe(1);

    // Tab 2: Cần xem lại chữ (1) -> only #2 (b_punct_det_low; #1 prioritized & #5 ignored excluded!)
    const reviewBtn = screen.getByRole('button', { name: /Cần xem lại chữ/i });
    expect(reviewBtn).toHaveTextContent('1');
    fireEvent.click(reviewBtn);
    const reviewRows = getVisibleRowOrders();
    expect(reviewRows).toEqual(['2']);
    expect(reviewRows.length).toBe(1);

    // Tab 3: Chỉ có dấu câu (1) -> only #3 (b_punct_clean; #2 prioritized & #5 ignored excluded!)
    const punctBtn = screen.getByRole('button', { name: /Chỉ có dấu câu/i });
    expect(punctBtn).toHaveTextContent('1');
    fireEvent.click(punctBtn);
    const punctRows = getVisibleRowOrders();
    expect(punctRows).toEqual(['3']);
    expect(punctRows.length).toBe(1);

    // Tab 4: Bị bỏ qua (1) -> only #5 (b_ignored_all)
    const ignoredBtn = screen.getByRole('button', { name: /Bị bỏ qua/i });
    expect(ignoredBtn).toHaveTextContent('1');
    fireEvent.click(ignoredBtn);
    const ignoredRows = getVisibleRowOrders();
    expect(ignoredRows).toEqual(['5']);
    expect(ignoredRows.length).toBe(1);

    // Tab 5: Chữ ngoài bóng thoại (0) -> #5 ignored text_free MUST NOT show here
    const textFreeBtn = screen.getByRole('button', { name: /Chữ ngoài bóng thoại/i });
    expect(textFreeBtn).toHaveTextContent('0');
    fireEvent.click(textFreeBtn);
    expect(getVisibleRowOrders()).toEqual([]);

    // Mutual exclusion + sum invariant: no bubble in two primary/ignored tabs, sum + OK(1) == total(5)
    const allGrouped = [...dirtyRows, ...reviewRows, ...punctRows, ...ignoredRows];
    expect(new Set(allGrouped).size).toBe(allGrouped.length);
    expect(allGrouped.length + 1).toBe(bubbles.length);
  });

  it('blocks DetectModal immediately for unsupported source_language (en) without exposing technical tokens, unlocks dynamically via /providers, and marks Sắp có in CreateProjectModal', async () => {
    const baseProviders: ProvidersListResponse = {
      providers: [
        {
          provider_type: 'detection',
          name: 'ogkalu_rtdetr_onnx',
          version: '1.0',
          capabilities: ['bubble'],
          supported_languages: ['multi'],
          requires_gpu: false,
          license: 'MIT',
          status: 'IMPLEMENTED',
          healthy: true,
          model_downloaded: true,
          loaded: false,
          message: 'OK',
        },
        {
          provider_type: 'ocr',
          name: 'manga_ocr_onnx',
          version: '1.0',
          capabilities: ['ocr'],
          supported_languages: ['ja'],
          requires_gpu: false,
          license: 'Apache-2.0',
          status: 'IMPLEMENTED',
          healthy: true,
          model_downloaded: true,
          loaded: false,
          message: 'OK',
        },
        {
          provider_type: 'ocr',
          name: 'rapidocr_en',
          version: '0.1',
          capabilities: ['ocr'],
          supported_languages: ['en'],
          requires_gpu: false,
          license: 'Apache-2.0',
          status: 'NOT_IMPLEMENTED',
          healthy: true,
          model_downloaded: true,
          loaded: false,
          message: 'Stub',
        },
      ],
      default_detection_provider: 'ogkalu_rtdetr_onnx',
      default_ocr_provider_ja: 'manga_ocr_onnx',
      default_source_language: 'ja',
      implemented_ocr_languages: ['ja'],
      models_root: 'models',
      worker_online: true,
      active_workers: 1,
      download_command: 'dl',
    };

    const onConfirm = vi.fn();
    const { rerender } = renderWithQuery(
      <DetectModal
        isOpen={true}
        onClose={vi.fn()}
        onConfirm={onConfirm}
        isPending={false}
        title="Nhận diện lại chữ trang 1"
        providersData={baseProviders}
        sourceLanguage="en"
        projectId="proj_en"
      />
    );

    const dialog = await screen.findByTestId('detect-confirm-dialog');
    const alertBox = within(dialog).getByTestId('detect-unsupported-lang-alert');
    expect(alertBox).toHaveTextContent('Chưa thể nhận diện chữ cho Tiếng Anh');
    expect(alertBox.textContent).not.toContain('rapidocr_en');
    expect(alertBox.textContent).not.toContain('NOT_IMPLEMENTED');

    const startBtn = within(dialog).getByRole('button', { name: 'Bắt đầu nhận diện' }) as HTMLButtonElement;
    expect(startBtn.disabled).toBe(true);

    // When /providers reports 'en' as implemented, button unlocks automatically
    const unlockedProviders: ProvidersListResponse = {
      ...baseProviders,
      implemented_ocr_languages: ['ja', 'en'],
    };
    rerender(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <DetectModal
          isOpen={true}
          onClose={vi.fn()}
          onConfirm={onConfirm}
          isPending={false}
          title="Nhận diện lại chữ trang 1"
          providersData={unlockedProviders}
          sourceLanguage="en"
          projectId="proj_en"
        />
      </QueryClientProvider>
    );
    expect(screen.queryByTestId('detect-unsupported-lang-alert')).not.toBeInTheDocument();
    expect((screen.getByRole('button', { name: 'Bắt đầu nhận diện' }) as HTMLButtonElement).disabled).toBe(false);

    // CreateProjectModal marks unsupported OCR languages with "Sắp có" from /providers
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => baseProviders,
    });
    renderWithQuery(<CreateProjectModal isOpen={true} onClose={vi.fn()} />);
    const srcSelect = await screen.findByLabelText('Ngôn ngữ gốc');
    await waitFor(() => {
      expect(within(srcSelect).getByRole('option', { name: /Tiếng Anh.*Sắp có/i })).toBeInTheDocument();
    });
    expect(within(srcSelect).getByRole('option', { name: /Tiếng Hàn.*Sắp có/i })).toBeInTheDocument();
    expect(within(srcSelect).getByRole('option', { name: /Tiếng Trung.*Sắp có/i })).toBeInTheDocument();
    expect(within(srcSelect).getByRole('option', { name: 'Tiếng Nhật (Manga)' })).toBeInTheDocument();
  });

  it('ProjectDetailPage allows editing project languages with confirmation & Enter guard, and PagePreviewModal shows gentle language mismatch warning', async () => {
    const projectPayload = {
      id: 'proj_1',
      title: 'Bleach',
      description: 'desc',
      source_language: 'en',
      target_language: 'vi',
      reading_direction: 'rtl',
      translation_style: 'shonen',
      character_notes: null,
      status: 'active',
      created_at: '2026-12-01T00:00:00Z',
      updated_at: '2026-12-01T00:00:00Z',
      chapter_count: 1,
    };

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/projects/proj_1') && (init?.method || 'GET').toUpperCase() === 'PATCH') {
        const body = JSON.parse(init!.body as string);
        return {
          ok: true,
          status: 200,
          json: async () => ({ ...projectPayload, ...body }),
        };
      }
      if (url.endsWith('/projects/proj_1')) {
        return { ok: true, status: 200, json: async () => projectPayload };
      }
      if (url.endsWith('/projects/proj_1/chapters')) {
        return { ok: true, status: 200, json: async () => [] };
      }
      if (url.includes('/providers')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            providers: [],
            default_detection_provider: 'ogkalu_rtdetr_onnx',
            default_ocr_provider_ja: 'manga_ocr_onnx',
            default_source_language: 'ja',
            implemented_ocr_languages: ['ja'],
            models_root: 'models',
            worker_online: true,
            active_workers: 1,
            download_command: 'dl',
          }),
        };
      }
      if (url.includes('/pages/p1/bubbles')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...samplePageBubbles,
            project_source_language: 'en',
            language_mismatch_warning:
              'Trang này có nhiều ký tự tiếng Nhật (Kana/Kanji) nhưng dự án đang đặt Ngôn ngữ nguồn là Tiếng Anh.',
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    global.fetch = fetchMock;

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/projects/proj_1']}>
          <Routes>
            <Route path="/projects/:id" element={<ProjectDetailPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );

    const editLangBtn = await screen.findByTestId('edit-project-language-btn');
    fireEvent.click(editLangBtn);
    const editDialog = await screen.findByTestId('edit-project-language-dialog');
    const srcSelect = within(editDialog).getByLabelText('Ngôn ngữ nguồn của dự án');
    fireEvent.change(srcSelect, { target: { value: 'ja' } });

    // Enter inside choices dialog MUST NOT submit PATCH
    fireEvent.keyDown(editDialog, { key: 'Enter' });
    expect(
      fetchMock.mock.calls.some(([u, i]) => String(u).endsWith('/projects/proj_1') && (i as RequestInit)?.method === 'PATCH')
    ).toBe(false);

    // Explicit click confirms & sends PATCH
    fireEvent.click(within(editDialog).getByRole('button', { name: 'Xác nhận lưu' }));
    await waitFor(() => {
      const patchCall = fetchMock.mock.calls.find(
        ([u, i]) => String(u).endsWith('/projects/proj_1') && (i as RequestInit)?.method === 'PATCH'
      );
      expect(patchCall).toBeTruthy();
      expect(JSON.parse((patchCall![1] as RequestInit).body as string)).toEqual({
        source_language: 'ja',
        target_language: 'vi',
      });
    });

    // PagePreviewModal shows gentle language mismatch banner when language_mismatch_warning exists
    const pages: PageItem[] = [
      {
        id: 'p1',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: 'tora.jpg',
        width: 800,
        height: 1200,
        file_size: 1000,
        checksum: 'abc',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: false,
        low_resolution_warning: null,
        created_at: '2026-12-01T00:00:00Z',
        thumbnail_url: '/t',
        image_url: '/i',
      },
    ];
    useUiStore.setState({ previewPageId: 'p1' });
    renderWithQuery(
      <PagePreviewModal
        pages={pages}
        chapterId="c1"
        projectId="proj_1"
        sourceLanguage="en"
        readingDirection="rtl"
      />
    );
    const mismatchBanner = await screen.findByTestId('page-language-mismatch-notice');
    expect(mismatchBanner).toHaveTextContent('ký tự tiếng Nhật');
    expect(within(mismatchBanner).getByText('Sửa ngôn ngữ dự án')).toBeInTheDocument();
  });
});
