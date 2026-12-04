import React from 'react';
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import {
  render,
  screen,
  fireEvent,
  waitFor,
  within,
  act,
} from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BubbleOverlay } from '@/components/bubbles/BubbleOverlay';
import { BubbleList } from '@/components/bubbles/BubbleList';
import { BubbleDetailCard } from '@/components/bubbles/BubbleDetailCard';
import { PagePreviewModal } from '@/components/pages/PagePreviewModal';
import { useUiStore } from '@/stores/uiStore';
import { BUBBLE_KEYS } from '@/hooks/useBubbles';
import {
  Bubble,
  PageBubblesResponse,
  PageItem,
  ProvidersListResponse,
} from '@/types';

function makeBubblesData(): PageBubblesResponse {
  const b1: Bubble = {
    id: 'b1',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'speech',
    geometry: { bbox: [100, 100, 300, 260], source_class: 'bubble+text_bubble' },
    mask_path: null,
    reading_order: 1,
    speaker_id: null,
    confidence: 0.95,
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
      created_at: '2026-11-26T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-26T00:00:00Z',
    updated_at: '2026-11-26T00:00:00Z',
  };
  const b2: Bubble = {
    id: 'b2',
    page_id: 'p1',
    panel_id: 'panel_001',
    bubble_type: 'unknown',
    geometry: { bbox: [400, 420, 560, 560], source_class: 'text_free' },
    mask_path: null,
    reading_order: 2,
    speaker_id: null,
    confidence: 0.72,
    status: 'needs_review',
    is_manual: false,
    order_locked: false,
    is_ignored: false,
    low_confidence: false,
    needs_review: true,
    review_reasons: ['text_free'],
    ocr_invalidated: false,
    current_ocr: {
      id: 'o2',
      bubble_id: 'b2',
      provider: 'manga_ocr_onnx',
      provider_version: '1.0',
      source_text: '背景文字',
      detected_language: 'ja',
      confidence: 0.85,
      orientation: 'vertical',
      is_manual_edit: false,
      is_current: true,
      status: 'valid',
      created_at: '2026-11-26T00:00:00Z',
    },
    ocr_history_count: 1,
    created_at: '2026-11-26T00:00:00Z',
    updated_at: '2026-11-26T00:00:00Z',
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
    panels: [{ panel_id: 'panel_001', order: 1, bbox: [20, 20, 780, 1180] }],
    warnings: [],
    total_count: 2,
    needs_review_count: 1,
    ignored_count: 0,
    bubbles: [b1, b2],
  };
}

function createQueryWrapper(initialData?: PageBubblesResponse) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  if (initialData) {
    client.setQueryData(BUBBLE_KEYS.byPage(initialData.page_id), initialData);
  }
  const Wrapper: React.FC<{ children: React.ReactNode }> = ({ children }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, Wrapper };
}

function mockSvgBoundingRect(svg: SVGSVGElement, width: number, height: number) {
  svg.getBoundingClientRect = () =>
    ({
      left: 0,
      top: 0,
      width,
      height,
      right: width,
      bottom: height,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    }) as DOMRect;
}

describe('M2b-2 manual editing & optimistic rollback', () => {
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
      saveStatus: 'idle',
      saveError: null,
      flushPendingSave: null,
    });
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it('edits OCR text with save status & optimistic rollback on API error', async () => {
    const initial = makeBubblesData();
    const { client, Wrapper } = createQueryWrapper(initial);

    let shouldFail = false;
    global.fetch = vi.fn().mockImplementation(async () => {
      if (shouldFail) {
        return {
          ok: false,
          status: 500,
          json: async () => ({ error: { code: 'ERR', message: 'DB locked' } }),
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ...initial.bubbles[0]!.current_ocr,
          source_text: '編集後セリフ',
          is_manual_edit: true,
          confidence: 1.0,
        }),
      };
    });

    const { rerender } = render(
      <Wrapper>
        <BubbleDetailCard
          bubble={initial.bubbles[0]!}
          pageId="p1"
          pageData={initial}
        />
      </Wrapper>
    );

    const textarea = screen.getByLabelText('Chỉnh sửa chữ gốc') as HTMLTextAreaElement;
    expect(textarea.value).toBe('最初の台詞');

    // Type edit -> dirty store state -> Ctrl+Enter saves cleanly (TopBar owns 'Đã lưu', no inline duplicate)
    fireEvent.change(textarea, { target: { value: '編集後セリフ' } });
    expect(useUiStore.getState().saveStatus).toBe('dirty');

    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true });

    await waitFor(() => {
      expect(useUiStore.getState().saveStatus).toBe('saved');
    });

    // Update cache with saved data and verify rollback + inline error warning when next edit fails
    const updatedCache = {
      ...initial,
      bubbles: [
        {
          ...initial.bubbles[0]!,
          current_ocr: {
            ...initial.bubbles[0]!.current_ocr!,
            source_text: '編集後セリフ',
            is_manual_edit: true,
          },
        },
        initial.bubbles[1]!,
      ],
    };
    client.setQueryData(BUBBLE_KEYS.byPage('p1'), updatedCache);
    rerender(
      <Wrapper>
        <BubbleDetailCard
          bubble={updatedCache.bubbles[0]!}
          pageId="p1"
          pageData={updatedCache}
        />
      </Wrapper>
    );

    shouldFail = true;
    fireEvent.change(textarea, { target: { value: '壊れる編集' } });
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true });

    await waitFor(() => {
      expect(useUiStore.getState().saveStatus).toBe('error');
    });
    expect(screen.getByTestId('ocr-inline-save-error')).toHaveTextContent('Đã hoàn tác');
    expect(useUiStore.getState().saveError).toContain('Đã hoàn tác');
    const rolledBack = client.getQueryData<PageBubblesResponse>(BUBBLE_KEYS.byPage('p1'));
    expect(rolledBack?.bubbles[0]?.current_ocr?.source_text).toBe('編集後セリフ');
  });

  it('supports SVG move, resize handle at zoom=2x, and draw new bbox in BubbleOverlay', () => {
    const initial = makeBubblesData();
    const onUpdateBbox = vi.fn();
    const onCreateBox = vi.fn();

    const { container, rerender } = render(
      <BubbleOverlay
        width={800}
        height={1200}
        bubbles={initial.bubbles}
        zoom={2}
        onUpdateBbox={onUpdateBbox}
        onCreateBox={onCreateBox}
      />
    );
    const svg = container.querySelector('svg')!;
    // At zoom=2 on 400x600 base display, rendered rect is 800x1200 -> 1 client px == 1 image px
    mockSvgBoundingRect(svg, 800, 1200);

    // 1. Move b1 by (+40, -20)
    const boxEl = screen.getByTestId('bubble-box-b1');
    fireEvent.pointerDown(boxEl, { button: 0, clientX: 150, clientY: 150 });
    act(() => {
      fireEvent.pointerMove(window, { clientX: 190, clientY: 130 });
      fireEvent.pointerUp(window);
    });
    expect(onUpdateBbox).toHaveBeenCalledWith('b1', [140, 80, 340, 240]);

    // 2. Resize SE handle by (+50, +60)
    onUpdateBbox.mockClear();
    const seHandle = screen.getByTestId('resize-handle-b1-se');
    fireEvent.pointerDown(seHandle, { button: 0, clientX: 300, clientY: 260 });
    act(() => {
      fireEvent.pointerMove(window, { clientX: 350, clientY: 320 });
      fireEvent.pointerUp(window);
    });
    expect(onUpdateBbox).toHaveBeenCalledWith('b1', [100, 100, 350, 320]);

    // 3. Draw mode creates new clamped bbox
    useUiStore.setState({ editorToolMode: 'draw' });
    rerender(
      <BubbleOverlay
        width={800}
        height={1200}
        bubbles={initial.bubbles}
        zoom={2}
        onUpdateBbox={onUpdateBbox}
        onCreateBox={onCreateBox}
      />
    );
    const drawLayer = screen.getByTestId('draw-capture-layer');
    fireEvent.pointerDown(drawLayer, { button: 0, clientX: 50, clientY: 500 });
    act(() => {
      fireEvent.pointerMove(window, { clientX: 250, clientY: 640 });
      fireEvent.pointerUp(window);
    });
    expect(onCreateBox).toHaveBeenCalledWith([50, 500, 250, 640]);
  });

  it('deletes bubble cleanly with inline confirmation and re-indexes remaining orders', async () => {
    const initial = makeBubblesData();
    const { client, Wrapper } = createQueryWrapper(initial);

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 204,
      json: async () => null,
    });

    render(
      <Wrapper>
        <BubbleDetailCard
          bubble={initial.bubbles[0]!}
          pageId="p1"
          pageData={initial}
        />
      </Wrapper>
    );

    fireEvent.click(screen.getByTestId('detail-more-toggle'));
    fireEvent.click(screen.getByLabelText('Xóa khung'));
    const confirmDialog = await screen.findByTestId('delete-bubble-confirm-dialog');
    fireEvent.click(within(confirmDialog).getByRole('button', { name: 'Xác nhận xóa' }));

    await waitFor(() => {
      const cache = client.getQueryData<PageBubblesResponse>(BUBBLE_KEYS.byPage('p1'));
      expect(cache?.bubbles.length).toBe(1);
      expect(cache?.bubbles[0]?.id).toBe('b2');
      expect(cache?.bubbles[0]?.reading_order).toBe(1);
    });
  });

  it('batch ignores selected text_free bubbles atomically & rolls back on error', async () => {
    const initial = makeBubblesData();
    const { client, Wrapper } = createQueryWrapper(initial);

    let failBatch = false;
    const fetchMock = vi.fn().mockImplementation(async (_url, init) => {
      if (failBatch) {
        return {
          ok: false,
          status: 500,
          json: async () => ({ error: { code: 'ERR', message: 'Batch failed' } }),
        };
      }
      const parsed = JSON.parse((init as RequestInit).body as string);
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ...initial,
          ignored_count: parsed.is_ignored ? 1 : 0,
          bubbles: initial.bubbles.map((b) =>
            parsed.bubble_ids.includes(b.id)
              ? { ...b, is_ignored: parsed.is_ignored }
              : b
          ),
        }),
      };
    });
    global.fetch = fetchMock;

    render(
      <Wrapper>
        <BubbleList pageId="p1" bubblesData={initial} />
      </Wrapper>
    );

    // Bottom batch bar hidden initially when nothing selected
    expect(screen.queryByTestId('bubble-batch-action-bar')).not.toBeInTheDocument();

    // Open Chọn ▾ menu -> Chọn chữ ngoài bóng thoại -> click Bỏ qua in sticky bottom bar
    fireEvent.click(screen.getByTestId('select-menu-trigger'));
    fireEvent.click(screen.getByRole('menuitem', { name: /Chọn chữ ngoài bóng thoại/i }));
    const actionBar = screen.getByTestId('bubble-batch-action-bar');
    expect(actionBar).toHaveTextContent('Đã chọn 1');
    fireEvent.click(within(actionBar).getByRole('button', { name: 'Bỏ qua' }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toContain('/pages/p1/bubbles/batch');
    expect((init as RequestInit).method).toBe('PATCH');
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      bubble_ids: ['b2'],
      is_ignored: true,
    });

    // Trigger failing batch restore -> rolls back ignored_count cleanly
    failBatch = true;
    const restoreBtn = within(screen.getByTestId('bubble-batch-action-bar')).getByRole('button', {
      name: 'Khôi phục',
    });
    fireEvent.click(restoreBtn);
    await waitFor(() => {
      expect(useUiStore.getState().saveStatus).toBe('error');
    });
    const rolled = client.getQueryData<PageBubblesResponse>(BUBBLE_KEYS.byPage('p1'));
    expect(rolled?.ignored_count).toBe(1);
  });

  it('reorders bubbles via inline click-number jump and step/drag reorder', async () => {
    const initial = makeBubblesData();
    const { Wrapper } = createQueryWrapper(initial);

    const fetchMock = vi.fn().mockImplementation(async (_url, init) => {
      const body = JSON.parse((init as RequestInit).body as string) as {
        orders: { bubble_id: string; reading_order: number }[];
      };
      const orderMap = new Map<string, number>(
        body.orders.map((o) => [o.bubble_id, o.reading_order])
      );
      return {
        ok: true,
        status: 200,
        json: async () => ({
          ...initial,
          bubbles: initial.bubbles
            .map((b) => ({
              ...b,
              reading_order: orderMap.get(b.id) ?? b.reading_order,
              order_locked: true,
            }))
            .sort((a, b) => a.reading_order - b.reading_order),
        }),
      };
    });
    global.fetch = fetchMock;

    const { container } = render(
      <Wrapper>
        <BubbleList pageId="p1" bubblesData={initial} />
      </Wrapper>
    );

    // 1. Click step-up arrow on bubble #2 -> swaps to [b2, b1]
    fireEvent.click(screen.getByLabelText('Đẩy vùng #2 lên'));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    const payload1 = JSON.parse((fetchMock.mock.calls[0]![1] as RequestInit).body as string);
    expect(payload1.orders).toEqual([
      { bubble_id: 'b2', reading_order: 1 },
      { bubble_id: 'b1', reading_order: 2 },
    ]);

    // 2. Click badge '#1' inside list row to type inline number '2' and press Enter
    const firstRow = container.querySelector('[draggable="true"]')! as HTMLElement;
    fireEvent.click(within(firstRow).getByTitle('Nhấp để nhập số thứ tự đọc mới'));
    const inlineInput = within(firstRow).getByRole('spinbutton');
    fireEvent.change(inlineInput, { target: { value: '2' } });
    fireEvent.keyDown(inlineInput, { key: 'Enter' });

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(2);
    });
  });

  it('disables modal shortcuts when focus is inside textarea or input and enables them outside', async () => {
    const p1Bubbles = makeBubblesData();
    const p2Bubbles: PageBubblesResponse = {
      ...makeBubblesData(),
      page_id: 'p2',
      bubbles: [],
      total_count: 0,
      needs_review_count: 0,
      ignored_count: 0,
    };
    const pages: PageItem[] = [
      {
        id: 'p1',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: '01.png',
        width: 800,
        height: 1200,
        file_size: 1000,
        checksum: 'c1',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: false,
        created_at: '2026-11-26T00:00:00Z',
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
        file_size: 1000,
        checksum: 'c2',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: false,
        created_at: '2026-11-26T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p2/thumbnail',
        image_url: '/api/v1/pages/p2/image',
      },
    ];
    const providersPayload: ProvidersListResponse = {
      providers: [],
      default_detection_provider: 'ogkalu_rtdetr_onnx',
      default_ocr_provider_ja: 'manga_ocr_onnx',
      models_root: 'models',
      worker_online: false,
      active_workers: 0,
      worker_command: 'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker',
      download_command: 'backend\\.venv\\Scripts\\python.exe scripts\\download_models.py',
    };

    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.includes('/providers')) {
        return { ok: true, status: 200, json: async () => providersPayload };
      }
      if (url.includes('/pages/p1/bubbles')) {
        return { ok: true, status: 200, json: async () => p1Bubbles };
      }
      if (url.includes('/pages/p2/bubbles')) {
        return { ok: true, status: 200, json: async () => p2Bubbles };
      }
      if (url.includes('/bubbles/b1') && method === 'PUT') {
        const body = JSON.parse(init?.body as string);
        return {
          ok: true,
          status: 200,
          json: async () => ({ ...p1Bubbles.bubbles[0]!, ...body }),
        };
      }
      if (url.includes('/bubbles/b1') && method === 'DELETE') {
        return { ok: true, status: 204, json: async () => null };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    global.fetch = fetchMock;

    useUiStore.setState({ previewPageId: 'p1', selectedBubbleId: 'b1' });
    const { Wrapper } = createQueryWrapper(p1Bubbles);

    render(
      <Wrapper>
        <PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />
      </Wrapper>
    );

    const textarea = await screen.findByLabelText('Chỉnh sửa chữ gốc');
    textarea.focus();

    for (const key of ['k', 'v', 'b', 'd', 'o', 'Delete', 'ArrowRight', 'ArrowLeft']) {
      fireEvent.keyDown(textarea, { key });
    }
    expect(useUiStore.getState().editorToolMode).toBe('select');
    expect(useUiStore.getState().previewPageId).toBe('p1');
    const mutationsInsideTextarea = fetchMock.mock.calls.filter(([, init]) =>
      ['PUT', 'DELETE', 'PATCH', 'POST'].includes(((init as RequestInit)?.method || 'GET').toUpperCase())
    );
    expect(mutationsInsideTextarea).toHaveLength(0);

    // Also focus inline order spinbutton <input> -> shortcuts must NOT trigger
    fireEvent.click(screen.getAllByTitle('Nhấp để nhập số thứ tự đọc mới')[0]!);
    const orderInput = screen.getByRole('spinbutton');
    orderInput.focus();
    fireEvent.keyDown(orderInput, { key: 'b' });
    fireEvent.keyDown(orderInput, { key: 'k' });
    fireEvent.keyDown(orderInput, { key: 'ArrowRight' });
    expect(useUiStore.getState().editorToolMode).toBe('select');
    expect(useUiStore.getState().previewPageId).toBe('p1');

    // Blur input -> shortcuts DO work outside inputs
    orderInput.blur();
    fireEvent.keyDown(window, { key: 'b' });
    expect(useUiStore.getState().editorToolMode).toBe('draw');

    fireEvent.keyDown(window, { key: 'o' });
    expect(useUiStore.getState().editorToolMode).toBe('reorder');

    fireEvent.keyDown(window, { key: 'v' });
    expect(useUiStore.getState().editorToolMode).toBe('select');

    fireEvent.keyDown(window, { key: 'k' });
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(
          ([u, i]) =>
            String(u).includes('/bubbles/b1') &&
            (i as RequestInit)?.method === 'PUT' &&
            JSON.parse((i as RequestInit).body as string).is_ignored === true
        )
      ).toBe(true);
    });
  });

  it('auto-saves dirty OCR draft before page switch and warns if saving fails on close or navigation', async () => {
    const p1Bubbles = makeBubblesData();
    const p2Bubbles: PageBubblesResponse = {
      ...makeBubblesData(),
      page_id: 'p2',
      bubbles: [],
      total_count: 0,
      needs_review_count: 0,
      ignored_count: 0,
    };
    const pages: PageItem[] = [
      {
        id: 'p1',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: '01.png',
        width: 800,
        height: 1200,
        file_size: 1000,
        checksum: 'c1',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: false,
        created_at: '2026-11-26T00:00:00Z',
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
        file_size: 1000,
        checksum: 'c2',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: false,
        created_at: '2026-11-26T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p2/thumbnail',
        image_url: '/api/v1/pages/p2/image',
      },
    ];
    const providersPayload: ProvidersListResponse = {
      providers: [],
      default_detection_provider: 'ogkalu_rtdetr_onnx',
      default_ocr_provider_ja: 'manga_ocr_onnx',
      models_root: 'models',
      worker_online: false,
      active_workers: 0,
      worker_command: 'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker',
      download_command: 'backend\\.venv\\Scripts\\python.exe scripts\\download_models.py',
    };

    let failOcrPut = false;
    const fetchMock = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.includes('/providers')) {
        return { ok: true, status: 200, json: async () => providersPayload };
      }
      if (url.includes('/pages/p1/bubbles')) {
        return { ok: true, status: 200, json: async () => p1Bubbles };
      }
      if (url.includes('/pages/p2/bubbles')) {
        return { ok: true, status: 200, json: async () => p2Bubbles };
      }
      if (url.includes('/bubbles/b1/ocr') && method === 'PUT') {
        if (failOcrPut) {
          return {
            ok: false,
            status: 500,
            json: async () => ({ error: { code: 'ERR', message: 'Save failed' } }),
          };
        }
        const body = JSON.parse(init?.body as string);
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...p1Bubbles.bubbles[0]!.current_ocr!,
            source_text: body.source_text,
            orientation: body.orientation,
            is_manual_edit: true,
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });
    global.fetch = fetchMock;

    // Case 1: dirty draft auto-saves cleanly when user clicks Next before debounce expires
    useUiStore.setState({ previewPageId: 'p1', selectedBubbleId: 'b1' });
    const { Wrapper } = createQueryWrapper(p1Bubbles);
    const { unmount } = render(
      <Wrapper>
        <PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />
      </Wrapper>
    );

    const textarea1 = await screen.findByLabelText('Chỉnh sửa chữ gốc');
    fireEvent.change(textarea1, { target: { value: 'Flushed before switch' } });
    expect(useUiStore.getState().saveStatus).toBe('dirty');

    fireEvent.click(screen.getByTitle('Trang sau (→)'));

    await waitFor(() => {
      expect(useUiStore.getState().previewPageId).toBe('p2');
    });
    expect(
      fetchMock.mock.calls.some(
        ([u, i]) =>
          String(u).includes('/bubbles/b1/ocr') &&
          (i as RequestInit)?.method === 'PUT' &&
          JSON.parse((i as RequestInit).body as string).source_text === 'Flushed before switch'
      )
    ).toBe(true);
    unmount();

    // Case 2: when saving fails on close / navigation, show explicit warning & let user stay or discard
    failOcrPut = true;
    useUiStore.setState({
      previewPageId: 'p1',
      selectedBubbleId: 'b1',
      saveStatus: 'idle',
      saveError: null,
      flushPendingSave: null,
    });
    const { Wrapper: Wrapper2 } = createQueryWrapper(p1Bubbles);
    render(
      <Wrapper2>
        <PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />
      </Wrapper2>
    );

    const textarea2 = await screen.findByLabelText('Chỉnh sửa chữ gốc');
    fireEvent.change(textarea2, { target: { value: 'Unsaved broken edit' } });

    fireEvent.click(screen.getByTitle('Đóng (Esc)'));
    const leaveDialog = await screen.findByTestId('unsaved-leave-dialog');
    expect(leaveDialog).toBeInTheDocument();
    expect(useUiStore.getState().previewPageId).toBe('p1');

    // User chooses to stay -> dialog closes and draft remains intact on page 1
    fireEvent.click(within(leaveDialog).getByRole('button', { name: 'Ở lại chỉnh sửa' }));
    expect(screen.queryByTestId('unsaved-leave-dialog')).not.toBeInTheDocument();
    expect(useUiStore.getState().previewPageId).toBe('p1');

    // User clicks Next page while still in 'error' -> warns again via ConfirmDialog, then discards to proceed
    fireEvent.click(screen.getByTitle('Trang sau (→)'));
    const leaveDialog2 = await screen.findByTestId('unsaved-leave-dialog');
    fireEvent.click(
      within(leaveDialog2).getByRole('button', { name: 'Bỏ thay đổi & tiếp tục' })
    );
    await waitFor(() => {
      expect(useUiStore.getState().previewPageId).toBe('p2');
    });
  });
});
