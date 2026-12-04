import React, { useState } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import {
  render,
  screen,
  fireEvent,
  within,
  waitFor,
  act,
} from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import { PagePreviewModal } from '@/components/pages/PagePreviewModal';
import { BubbleList } from '@/components/bubbles/BubbleList';
import { useUiStore } from '@/stores/uiStore';
import { BUBBLE_KEYS } from '@/hooks/useBubbles';
import { INPAINT_KEYS } from '@/hooks/useInpaint';
import { PageBubblesResponse, PageInpaintInfo, PageItem } from '@/types';

describe('TASK UI-CLEANUP Verification', () => {
  const originalFetch = global.fetch;
  const originalWebSocket = globalThis.WebSocket;

  beforeEach(() => {
    vi.restoreAllMocks();
    useUiStore.setState({
      previewPageId: null,
      selectedBubbleId: null,
      selectedBubbleIds: [],
      hoveredBubbleId: null,
      bubbleFilter: 'all',
      showPanelOverlay: false,
      editorToolMode: 'select',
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
    vi.useRealTimers();
    global.fetch = originalFetch;
    globalThis.WebSocket = originalWebSocket;
  });

  it('ConfirmDialog renders via portal on document.body, traps focus, respects danger Enter guard, handles Esc, and restores trigger focus', async () => {
    const onConfirm = vi.fn();

    const Harness: React.FC<{ tone?: 'default' | 'danger' }> = ({ tone = 'danger' }) => {
      const [open, setOpen] = useState(false);
      return (
        <div data-testid="app-root">
          <button type="button" onClick={() => setOpen(true)}>
            Mở xác nhận
          </button>
          <ConfirmDialog
            isOpen={open}
            onCancel={() => setOpen(false)}
            onConfirm={() => {
              onConfirm();
              setOpen(false);
            }}
            title="Xóa dữ liệu?"
            description="Thao tác này không thể hoàn tác."
            confirmLabel="Xác nhận xóa"
            cancelLabel="Hủy"
            tone={tone}
            testId="unit-confirm-dialog"
          />
        </div>
      );
    };

    const { container, rerender } = render(<Harness tone="danger" />);
    const triggerBtn = screen.getByRole('button', { name: 'Mở xác nhận' });
    triggerBtn.focus();
    fireEvent.click(triggerBtn);

    const dialog = await screen.findByTestId('unit-confirm-dialog');
    expect(container.contains(dialog)).toBe(false);
    expect(document.body.contains(dialog)).toBe(true);
    expect(dialog.getAttribute('role')).toBe('dialog');
    expect(dialog.getAttribute('aria-modal')).toBe('true');

    const cancelBtn = within(dialog).getByRole('button', { name: 'Hủy' });
    await waitFor(() => {
      expect(document.activeElement).toBe(cancelBtn);
    });

    // Pressing Enter while Cancel is focused on a danger dialog MUST NOT confirm!
    fireEvent.keyDown(dialog, { key: 'Enter' });
    expect(onConfirm).not.toHaveBeenCalled();

    fireEvent.click(triggerBtn);
    const dialogDanger2 = await screen.findByTestId('unit-confirm-dialog');
    const confirmBtn2 = within(dialogDanger2).getByRole('button', { name: 'Xác nhận xóa' });
    const closeBtn = within(dialogDanger2).getByRole('button', { name: 'Đóng hộp thoại' });

    // Focus trap cycles Tab / Shift+Tab within dialog elements
    closeBtn.focus();
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(confirmBtn2);
    fireEvent.keyDown(window, { key: 'Tab' });
    expect(document.activeElement).toBe(closeBtn);

    // Esc cancels and returns focus to trigger button
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('unit-confirm-dialog')).not.toBeInTheDocument();
    expect(document.activeElement).toBe(triggerBtn);
    expect(onConfirm).not.toHaveBeenCalled();

    // Default tone (without choices) allows Enter confirmation when dialog is open
    rerender(<Harness tone="default" />);
    fireEvent.click(triggerBtn);
    const dialogDefault = await screen.findByTestId('unit-confirm-dialog');
    const confirmDefaultBtn = within(dialogDefault).getByRole('button', { name: 'Xác nhận xóa' });
    await waitFor(() => {
      expect(document.activeElement).toBe(confirmDefaultBtn);
    });
    fireEvent.keyDown(dialogDefault, { key: 'Enter' });
    expect(onConfirm).toHaveBeenCalledTimes(1);

    // Warning tone (destructive/risky confirmation): focuses Cancel, Enter MUST NOT confirm even if confirm focused; only click confirms
    const WarningHarness: React.FC = () => {
      const [open, setOpen] = useState(false);
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Mở cảnh báo
          </button>
          <ConfirmDialog
            isOpen={open}
            onCancel={() => setOpen(false)}
            onConfirm={() => {
              onConfirm();
              setOpen(false);
            }}
            title="Cảnh báo rủi ro?"
            confirmLabel="Vẫn thực hiện"
            cancelLabel="Hủy"
            tone="warning"
            testId="warning-confirm-dialog"
          />
        </div>
      );
    };
    const { unmount: unmountWarn } = render(<WarningHarness />);
    fireEvent.click(screen.getByRole('button', { name: 'Mở cảnh báo' }));
    const warnDlg = await screen.findByTestId('warning-confirm-dialog');
    const warnCancel = within(warnDlg).getByRole('button', { name: 'Hủy' });
    await waitFor(() => {
      expect(document.activeElement).toBe(warnCancel);
    });
    // Pressing Enter while Cancel is auto-focused cancels & closes cleanly (never confirms)
    fireEvent.keyDown(warnDlg, { key: 'Enter' });
    expect(screen.queryByTestId('warning-confirm-dialog')).not.toBeInTheDocument();
    expect(onConfirm).toHaveBeenCalledTimes(1);

    // Reopen, focus Confirm button directly, press Enter -> still blocked on warning; explicit click confirms
    fireEvent.click(screen.getByRole('button', { name: 'Mở cảnh báo' }));
    const warnDlg2 = await screen.findByTestId('warning-confirm-dialog');
    const warnConfirm2 = within(warnDlg2).getByRole('button', { name: 'Vẫn thực hiện' });
    warnConfirm2.focus();
    fireEvent.keyDown(warnConfirm2, { key: 'Enter' });
    expect(onConfirm).toHaveBeenCalledTimes(1);
    fireEvent.click(warnConfirm2);
    expect(onConfirm).toHaveBeenCalledTimes(2);
    unmountWarn();

    // Dialog with choices (DetectModal pattern):
    // 1) Initial focus is first choice (NOT confirm), Enter MUST NOT confirm.
    // 2) Choosing "Làm mới toàn bộ" turns confirm button red (bg-danger), keeps radio focused, Enter STILL does not confirm; ONLY click confirms.
    const ChoicesHarness: React.FC = () => {
      const [open, setOpen] = useState(false);
      const [mode, setMode] = useState<'keep_manual' | 'reset_all'>('keep_manual');
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Mở lựa chọn
          </button>
          <ConfirmDialog
            isOpen={open}
            onCancel={() => setOpen(false)}
            onConfirm={() => {
              onConfirm(mode);
              setOpen(false);
            }}
            title="Nhận diện lại chữ"
            confirmLabel={mode === 'reset_all' ? 'Xác nhận làm mới toàn bộ' : 'Bắt đầu nhận diện'}
            cancelLabel="Hủy"
            tone={mode === 'reset_all' ? 'danger' : 'default'}
            hasChoices={true}
            testId="choices-confirm-dialog"
          >
            <label>
              <input
                type="radio"
                name="m"
                value="keep_manual"
                checked={mode === 'keep_manual'}
                onChange={() => setMode('keep_manual')}
              />
              Giữ thủ công
            </label>
            <label>
              <input
                type="radio"
                name="m"
                value="reset_all"
                checked={mode === 'reset_all'}
                onChange={() => setMode('reset_all')}
              />
              Làm mới toàn bộ
            </label>
          </ConfirmDialog>
        </div>
      );
    };
    render(<ChoicesHarness />);
    fireEvent.click(screen.getByRole('button', { name: 'Mở lựa chọn' }));
    const choicesDlg = await screen.findByTestId('choices-confirm-dialog');
    const keepRadio = within(choicesDlg).getByLabelText('Giữ thủ công') as HTMLInputElement;
    const resetRadio = within(choicesDlg).getByLabelText('Làm mới toàn bộ') as HTMLInputElement;
    await waitFor(() => {
      expect(document.activeElement).toBe(keepRadio);
    });
    // Enter in choices mode MUST NOT submit
    fireEvent.keyDown(keepRadio, { key: 'Enter' });
    expect(onConfirm).toHaveBeenCalledTimes(2);

    // Selecting "Làm mới toàn bộ" flips confirm button to danger (bg-danger) without stealing focus or submitting on Enter
    fireEvent.click(resetRadio);
    const dangerConfirmBtn = within(choicesDlg).getByRole('button', {
      name: 'Xác nhận làm mới toàn bộ',
    });
    expect(dangerConfirmBtn.className).toContain('bg-danger');
    fireEvent.keyDown(resetRadio, { key: 'Enter' });
    dangerConfirmBtn.focus();
    fireEvent.keyDown(dangerConfirmBtn, { key: 'Enter' });
    expect(onConfirm).toHaveBeenCalledTimes(2);

    // Explicit click submits cleanly
    fireEvent.click(dangerConfirmBtn);
    expect(onConfirm).toHaveBeenCalledTimes(3);
    expect(onConfirm).toHaveBeenLastCalledWith('reset_all');
  });

  it('BubbleList defaults expanded card to Chữ gốc + Bản dịch with collapsed "Thêm", keeps dedicated min-h-0 scroll container, and opens one at a time', () => {
    const bubblesData: PageBubblesResponse = {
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
      panels: [],
      warnings: [],
      total_count: 2,
      needs_review_count: 0,
      ignored_count: 0,
      bubbles: [
        {
          id: 'b1',
          page_id: 'p1',
          panel_id: null,
          bubble_type: 'speech',
          geometry: { bbox: [20, 20, 120, 120] },
          mask_path: null,
          reading_order: 1,
          speaker_id: null,
          confidence: 0.95,
          status: 'detected',
          is_manual: true,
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
            source_text: 'Câu một',
            detected_language: 'ja',
            confidence: 0.95,
            orientation: 'vertical',
            is_manual_edit: false,
            is_current: true,
            status: 'valid',
            created_at: '2026-11-27T00:00:00Z',
          },
          ocr_history_count: 1,
          created_at: '2026-11-27T00:00:00Z',
          updated_at: '2026-11-27T00:00:00Z',
        },
        {
          id: 'b2',
          page_id: 'p1',
          panel_id: null,
          bubble_type: 'narration',
          geometry: { bbox: [160, 40, 280, 140] },
          mask_path: null,
          reading_order: 2,
          speaker_id: null,
          confidence: 0.93,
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
            source_text: 'Câu hai',
            detected_language: 'ja',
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
        },
      ],
    };

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const { container } = render(
      <QueryClientProvider client={client}>
        <BubbleList pageId="p1" bubblesData={bubblesData} />
      </QueryClientProvider>
    );

    // Scroll layout classes for 1366x768 fixed header + scrollable region
    expect(screen.getByTestId('bubble-list-root').className).toContain('min-h-0');
    expect(screen.getByTestId('bubble-list-header').className).toContain('shrink-0');
    const scrollRegion = screen.getByTestId('bubble-list-scroll-region');
    expect(scrollRegion.className).toContain('min-h-0');
    expect(scrollRegion.className).toContain('overflow-y-auto');

    // Sticky bottom batch bar hidden when nothing is selected
    expect(screen.queryByTestId('bubble-batch-action-bar')).not.toBeInTheDocument();
    expect(container.textContent).toContain('Vùng chữ (2)');
    expect(container.textContent).toContain('Phải sang trái');
    expect(container.textContent).toContain('Chữ ngoài bóng thoại');

    // Clicking row 1 expands ONLY b1 with Câu thứ 1, Chữ gốc, Bản dịch placeholder, and collapsed "Thêm"
    fireEvent.click(screen.getByText('Câu một'));
    const detail1 = screen.getByTestId('bubble-detail-b1');
    expect(detail1).toHaveTextContent('Câu thứ 1');
    expect(within(detail1).getByLabelText('Chỉnh sửa chữ gốc')).toBeInTheDocument();
    expect(within(detail1).getByTestId('translation-placeholder-box')).toBeInTheDocument();
    expect(within(detail1).getByTestId('detail-more-toggle').getAttribute('aria-expanded')).toBe('false');
    expect(within(detail1).queryByTestId('detail-more-panel')).not.toBeInTheDocument();
    expect(screen.queryByTestId('bubble-detail-b2')).not.toBeInTheDocument();

    // Expanding "Thêm" reveals "Do bạn thêm", type selector, orientation, Bỏ qua, Xóa khung
    fireEvent.click(within(detail1).getByTestId('detail-more-toggle'));
    const morePanel = within(detail1).getByTestId('detail-more-panel');
    expect(morePanel).toHaveTextContent('Do bạn thêm');
    expect(within(morePanel).getByLabelText('Loại vùng chữ')).toBeInTheDocument();

    // Clicking row 2 collapses b1 and expands ONLY b2
    fireEvent.click(screen.getByText('Câu hai'));
    expect(screen.queryByTestId('bubble-detail-b1')).not.toBeInTheDocument();
    expect(screen.getByTestId('bubble-detail-b2')).toHaveTextContent('Câu thứ 2');
  });

  it('enforces single-place display per status, hides all internal technical jargon, supports resize/collapse, and auto-hides completed job notice', async () => {
    const pages: PageItem[] = [
      {
        id: 'p1',
        chapter_id: 'c1',
        page_number: 1,
        original_filename: '01.png',
        width: 800,
        height: 1200,
        file_size: 1024,
        checksum: 'abc',
        detected_source_language: 'ja',
        status: 'detected',
        low_resolution: true,
        low_resolution_warning: 'Low resolution image (800x1200)',
        needs_review_count: 1,
        created_at: '2026-11-27T00:00:00Z',
        thumbnail_url: '/api/v1/pages/p1/thumbnail',
        image_url: '/api/v1/pages/p1/image',
      },
    ];
    const bubblesData: PageBubblesResponse = {
      page_id: 'p1',
      detected_source_language: 'ja',
      low_ocr_confidence_threshold: 0.88,
      low_detection_score_threshold: 0.5,
      low_resolution: true,
      low_resolution_warning: 'Low resolution image (800x1200)',
      panel_split_used: true,
      panel_split_fallback: false,
      panel_split_reason: null,
      panel_split_confidence: 'strict',
      panels: [],
      warnings: ['Low resolution image (800x1200)'],
      total_count: 1,
      needs_review_count: 1,
      ignored_count: 0,
      bubbles: [
        {
          id: 'b1',
          page_id: 'p1',
          panel_id: null,
          bubble_type: 'speech',
          geometry: { bbox: [50, 50, 180, 160] },
          mask_path: 'm.png',
          reading_order: 1,
          speaker_id: null,
          confidence: 0.95,
          status: 'needs_review',
          is_manual: false,
          order_locked: false,
          is_ignored: false,
          low_confidence: false,
          needs_review: true,
          review_reasons: ['ocr_invalidated'],
          ocr_invalidated: true,
          current_ocr: null,
          ocr_history_count: 0,
          created_at: '2026-11-27T00:00:00Z',
          updated_at: '2026-11-27T00:00:00Z',
        },
      ],
    };
    const inpaintInfo: PageInpaintInfo = {
      page_id: 'p1',
      status: 'invalidated',
      invalidated: true,
      has_inpainted: true,
      has_mask: true,
      active_version: 1,
      versions_kept: 1,
      max_versions: 3,
      inpainted_url: '/api/v1/pages/p1/inpainted?v=1',
      mask_url: '/api/v1/pages/p1/mask?v=1',
      inpainted_checksum: 'sha_inp',
      mask_checksum: 'sha_mask',
      provider: 'opencv_inpaint',
      provider_version: '1.0',
      method: 'auto',
      dilate_px: 4,
      include_types: ['speech', 'narration'],
      input_hash: 'hash_1',
      total_duration_ms: 15,
      inpainted_count: 1,
      needs_review_count: 1,
      ignored_skipped_ids: [],
      excluded_type_skipped_ids: [],
      warnings: [],
      bubbles: [
        {
          bubble_id: 'b1',
          bubble_type: 'speech',
          region_class: 'uniform_white',
          method_used: 'solid_fill',
          quality_flag: 'needs_review',
          reason: 'excessive_ring_trim_review',
          ring_std: 0.4,
          ring_mad: 0.0,
          ring_trimmed_ratio: 0.55,
          dominant_ratio: 1.0,
          edge_density: 0.0,
          dilate_px: 4,
          mask_pixel_count: 1200,
          duration_ms: 4.5,
          inpainted: true,
          used_fallback_rect: false,
          error: null,
        },
      ],
      updated_at: '2026-11-27T00:00:00Z',
    };

    class MockWebSocket {
      static OPEN = 1;
      readyState = 0;
      onopen: (() => void) | null = null;
      onmessage: ((event: MessageEvent) => void) | null = null;
      onerror: (() => void) | null = null;
      onclose: (() => void) | null = null;
      close() {
        this.readyState = 3;
      }
    }
    globalThis.WebSocket = MockWebSocket as unknown as typeof WebSocket;

    let jobCounter = 0;
    let currentJobId = 'job_test_1';
    let jobStatusToReturn: 'running' | 'completed' | 'failed' = 'running';
    global.fetch = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method || 'GET').toUpperCase();
      if (url.includes('/providers')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            providers: [],
            default_detection_provider: 'ogkalu_rtdetr_onnx',
            default_ocr_provider_ja: 'manga_ocr_onnx',
            default_inpainting_provider: 'opencv_inpaint',
            models_root: 'models',
            worker_online: true,
            active_workers: 1,
            worker_command: 'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker',
            download_command: 'backend\\.venv\\Scripts\\python.exe scripts\\download_models.py',
          }),
        };
      }
      if (url.includes('/pages/p1/bubbles')) {
        return { ok: true, status: 200, json: async () => bubblesData };
      }
      if (url.includes('/pages/p1/inpaint/info')) {
        return { ok: true, status: 200, json: async () => inpaintInfo };
      }
      if (url.includes('/pages/p1/inpaint') && method === 'POST') {
        jobCounter += 1;
        currentJobId = `job_test_${jobCounter}`;
        return {
          ok: true,
          status: 202,
          json: async () => ({
            id: currentJobId,
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'inpaint_page',
            status: 'running',
            current_stage: 'INPAINTING',
            progress: 50,
            error_message: null,
            retry_count: 0,
            created_at: '2026-11-27T00:00:00Z',
            updated_at: '2026-11-27T00:00:00Z',
            is_simulation: false,
          }),
        };
      }
      if (url.includes('/jobs/job_test_')) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: currentJobId,
            chapter_id: 'c1',
            page_id: 'p1',
            parent_job_id: null,
            job_type: 'inpaint_page',
            status: jobStatusToReturn,
            current_stage: jobStatusToReturn === 'completed' ? 'COMPLETED' : 'FAILED',
            progress: jobStatusToReturn === 'completed' ? 100 : 50,
            error_message: jobStatusToReturn === 'failed' ? 'Lỗi xóa thử nghiệm' : null,
            retry_count: 0,
            created_at: '2026-11-27T00:00:00Z',
            updated_at: '2026-11-27T00:00:00Z',
            is_simulation: false,
          }),
        };
      }
      return { ok: true, status: 200, json: async () => ({}) };
    });

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    client.setQueryData(BUBBLE_KEYS.byPage('p1'), bubblesData);
    client.setQueryData(INPAINT_KEYS.byPage('p1'), inpaintInfo);

    useUiStore.setState({ previewPageId: 'p1', saveStatus: 'saved' });
    const { container } = render(
      <QueryClientProvider client={client}>
        <PagePreviewModal pages={pages} chapterId="c1" readingDirection="rtl" />
      </QueryClientProvider>
    );

    // Zero internal/technical jargon visible anywhere on main workspace view
    expect(container.textContent).not.toMatch(
      /Thứ tự #|Tạo tay|Lỗi xóa chữ|Cần đọc lại|Text tự do|is_ignored|bubble_ids|NOT_IMPLEMENTED|PROVIDER_ERROR|solid_fill|opencv_telea|Detect|OCR|RTL|LTR|Low resolution/
    );

    // 1. Low-res shown ONLY in TopBar chip (filtered from canvas overlay warnings)
    expect(screen.getByTestId('low-resolution-chip')).toHaveTextContent('Độ phân giải thấp');

    // 2. Left strip keeps !N cross-page badge
    expect(screen.getByTestId('page-strip-badge-p1')).toHaveTextContent('!1');

    // 3. Invalidated: ONLY invalidated banner holds Chạy lại button; TopBar primary action moves to next step
    expect(screen.getByTestId('inpaint-invalidated-banner')).toBeInTheDocument();
    expect(screen.getByTestId('workspace-primary-action')).toHaveTextContent('Dịch (Sắp có)');

    // 4. Inpaint count + needs review count shown ONLY in Canvas Toolbar chip (no canvas pill, no row chip)
    const canvasChip = screen.getByTestId('canvas-inpaint-chip');
    expect(canvasChip).toHaveTextContent('Đã xóa 1 vùng');
    expect(canvasChip).toHaveTextContent('1 cần xem lại');
    expect(screen.queryByTestId('inpaint-summary-pill')).not.toBeInTheDocument();
    expect(screen.queryByTestId('inpaint-badge-b1')).not.toBeInTheDocument();

    // 5. Save status 'Đã lưu' appears ONLY once (inside global-save-status on TopBar)
    expect(screen.getByTestId('global-save-status')).toHaveTextContent('Đã lưu');
    expect(screen.getAllByText('Đã lưu')).toHaveLength(1);

    // Split slider shown ONLY in Split mode
    expect(screen.queryByTestId('split-slider-control')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'So sánh' }));
    expect(screen.getByTestId('split-slider-control')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Gốc' }));
    expect(screen.queryByTestId('split-slider-control')).not.toBeInTheDocument();

    // Right panel resize & collapse to narrow icon strip
    const rightPanel = screen.getByTestId('workspace-right-panel');
    expect(rightPanel.style.width).toBe('380px');
    fireEvent.pointerDown(screen.getByTestId('workspace-right-resizer'), { clientX: 900 });
    fireEvent.pointerMove(window, { clientX: 820 });
    fireEvent.pointerUp(window);
    expect(rightPanel.style.width).toBe('460px');

    fireEvent.click(screen.getByTestId('toggle-inspector-switch'));
    expect(screen.queryByTestId('workspace-right-panel')).not.toBeInTheDocument();
    expect(screen.getByTestId('workspace-right-collapsed-bar')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('Mở bảng vùng chữ'));
    expect(screen.getByTestId('workspace-right-panel')).toBeInTheDocument();

    // 6. Active job progress bar clears on completion, shows brief notice then auto-hides after ~2.5s
    vi.useFakeTimers();
    fireEvent.click(within(screen.getByTestId('inpaint-invalidated-banner')).getByRole('button', { name: 'Chạy lại' }));
    const inpDialog = screen.getByTestId('inpaint-modal-dialog');
    fireEvent.click(within(inpDialog).getByRole('button', { name: /Chạy lại xóa chữ/i }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    expect(screen.getByTestId('page-inpaint-progress')).toBeInTheDocument();

    // Job finishes -> progress bar gone (no 100% stuck!), completion notice visible, then auto-hides after 2.6s
    jobStatusToReturn = 'completed';
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    expect(screen.queryByTestId('page-inpaint-progress')).not.toBeInTheDocument();
    expect(screen.getByTestId('job-completion-notice')).toHaveTextContent('Đã hoàn tất xóa chữ');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2600);
    });
    expect(screen.queryByTestId('job-completion-notice')).not.toBeInTheDocument();

    // Job failure -> error notice stays open even after 5s until dismissed
    jobStatusToReturn = 'failed';
    fireEvent.click(within(screen.getByTestId('inpaint-invalidated-banner')).getByRole('button', { name: 'Chạy lại' }));
    const inpDialog2 = screen.getByTestId('inpaint-modal-dialog');
    fireEvent.click(within(inpDialog2).getByRole('button', { name: /Chạy lại xóa chữ/i }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    expect(screen.getByTestId('job-completion-notice')).toHaveTextContent('Lỗi xóa thử nghiệm');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(screen.getByTestId('job-completion-notice')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText('Đóng thông báo'));
    expect(screen.queryByTestId('job-completion-notice')).not.toBeInTheDocument();
  });
});
