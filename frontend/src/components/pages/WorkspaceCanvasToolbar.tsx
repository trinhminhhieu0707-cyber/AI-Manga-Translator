import React, { useEffect, useRef, useState } from 'react';
import {
  ChevronDown,
  Columns,
  Eye,
  Layers,
  ListOrdered,
  MousePointer,
  PanelRightClose,
  PanelRightOpen,
  RotateCcw,
  SquarePlus,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { InpaintViewMode } from '@/types';
import { EditorToolMode } from '@/stores/uiStore';

interface WorkspaceCanvasToolbarProps {
  editorToolMode: EditorToolMode;
  onSelectToolMode: (mode: EditorToolMode) => void;
  autoOcrOnDraw: boolean;
  onChangeAutoOcrOnDraw: (val: boolean) => void;
  ocrModelReady: boolean;

  hasInpainted: boolean;
  inpaintedCount: number;
  inpaintNeedsReviewCount: number;
  onClickInpaintReviewChip: () => void;
  effectiveViewMode: InpaintViewMode;
  onChangeViewMode: (mode: InpaintViewMode) => void;
  splitSliderPercent: number;
  onChangeSplitPercent: (pct: number) => void;
  maskUrl: string | null;
  showInpaintMask: boolean;
  onToggleInpaintMask: () => void;

  showPanelOverlay: boolean;
  panelCount: number;
  onTogglePanelOverlay: () => void;

  zoom: number;
  fitWidthMode: boolean;
  onZoomOut: () => void;
  onZoomIn: () => void;
  onSetZoomPreset: (preset: '0.5' | '1' | '2' | 'fit-width' | 'fit-page') => void;
  onResetZoomPan: () => void;

  isInspectorOpen: boolean;
  onToggleInspector: () => void;
}

export const WorkspaceCanvasToolbar: React.FC<WorkspaceCanvasToolbarProps> = ({
  editorToolMode,
  onSelectToolMode,
  autoOcrOnDraw,
  onChangeAutoOcrOnDraw,
  ocrModelReady,
  hasInpainted,
  inpaintedCount,
  inpaintNeedsReviewCount,
  onClickInpaintReviewChip,
  effectiveViewMode,
  onChangeViewMode,
  splitSliderPercent,
  onChangeSplitPercent,
  maskUrl,
  showInpaintMask,
  onToggleInpaintMask,
  showPanelOverlay,
  panelCount,
  onTogglePanelOverlay,
  zoom,
  fitWidthMode,
  onZoomOut,
  onZoomIn,
  onSetZoomPreset,
  onResetZoomPan,
  isInspectorOpen,
  onToggleInspector,
}) => {
  const [zoomMenuOpen, setZoomMenuOpen] = useState(false);
  const zoomMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!zoomMenuOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (zoomMenuRef.current && !zoomMenuRef.current.contains(e.target as Node)) {
        setZoomMenuOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setZoomMenuOpen(false);
    };
    window.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleEsc);
    return () => {
      window.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleEsc);
    };
  }, [zoomMenuOpen]);

  return (
    <div
      data-testid="workspace-canvas-toolbar"
      className="h-10 border-b-2 border-ink px-3 bg-paper flex items-center justify-between gap-2 overflow-x-auto overflow-y-visible shrink-0 text-xs"
    >
      <div className="flex items-center gap-2 shrink-0">
        {/* Group 1: Edit Tools (Single-select) */}
        <div className="flex items-center gap-1.5 pr-2 border-r-2 border-ink/20">
          <div
            role="group"
            aria-label="Công cụ sửa khung"
            className="flex items-center bg-surface p-0.5 rounded border-2 border-ink font-bold"
          >
            <button
              type="button"
              onClick={() => onSelectToolMode('select')}
              title="Chọn, kéo, chỉnh kích thước khung (phím V)"
              aria-label="Chọn / Sửa khung (V)"
              aria-pressed={editorToolMode === 'select'}
              className={`px-2 py-0.5 rounded flex items-center gap-1 transition whitespace-nowrap ${
                editorToolMode === 'select'
                  ? 'bg-ink text-paper'
                  : 'text-ink hover:bg-paper'
              }`}
            >
              <MousePointer className="w-3.5 h-3.5" />
              <span className="hidden 2xl:inline">Sửa khung</span>
            </button>

            <button
              type="button"
              onClick={() => onSelectToolMode('draw')}
              title="Vẽ thêm khung mới trên ảnh (phím B)"
              aria-label="Thêm khung (B)"
              aria-pressed={editorToolMode === 'draw'}
              className={`px-2 py-0.5 rounded flex items-center gap-1 transition whitespace-nowrap ${
                editorToolMode === 'draw'
                  ? 'bg-accent-blue text-white'
                  : 'text-ink hover:bg-paper'
              }`}
            >
              <SquarePlus className="w-3.5 h-3.5" />
              <span className="hidden 2xl:inline">Thêm khung</span>
            </button>

            <button
              type="button"
              onClick={() =>
                onSelectToolMode(editorToolMode === 'reorder' ? 'select' : 'reorder')
              }
              title="Nhấp lần lượt từng khung trên ảnh để đặt thứ tự đọc (phím O)"
              aria-label="Nhấp thứ tự (O)"
              aria-pressed={editorToolMode === 'reorder'}
              className={`px-2 py-0.5 rounded flex items-center gap-1 transition whitespace-nowrap ${
                editorToolMode === 'reorder'
                  ? 'bg-accent-yellow text-ink'
                  : 'text-ink hover:bg-paper'
              }`}
            >
              <ListOrdered className="w-3.5 h-3.5" />
              <span className="hidden 2xl:inline">Thứ tự</span>
            </button>
          </div>

          {editorToolMode === 'draw' && (
            <label
              className="flex items-center gap-1 text-[11px] font-bold px-1.5 py-0.5 rounded border border-ink bg-surface cursor-pointer whitespace-nowrap"
              title={
                ocrModelReady
                  ? 'Tự động đọc chữ ngay khi vừa vẽ xong khung mới'
                  : 'Chưa có bộ nhận diện chữ nên sẽ tạo khung trống'
              }
            >
              <input
                type="checkbox"
                checked={autoOcrOnDraw && ocrModelReady}
                disabled={!ocrModelReady}
                onChange={(e) => onChangeAutoOcrOnDraw(e.target.checked)}
                className="rounded border-ink"
              />
              <span>Tự đọc chữ</span>
            </label>
          )}
        </div>

        {/* Group 2: View Modes + Inpaint Summary Chip + Split Slider + Mask & Panel */}
        <div className="flex items-center gap-1.5 pr-2 border-r-2 border-ink/20">
          <div
            role="group"
            aria-label="Chế độ xem ảnh"
            className="flex items-center bg-surface p-0.5 rounded border-2 border-ink font-bold"
          >
            <button
              type="button"
              onClick={() => onChangeViewMode('original')}
              className={`px-2 py-0.5 rounded transition whitespace-nowrap ${
                effectiveViewMode === 'original'
                  ? 'bg-ink text-paper'
                  : 'text-ink hover:bg-paper'
              }`}
              title="Xem ảnh gốc ban đầu"
            >
              Gốc
            </button>
            <button
              type="button"
              disabled={!hasInpainted}
              onClick={() => onChangeViewMode('inpainted')}
              className={`px-2 py-0.5 rounded transition whitespace-nowrap disabled:opacity-40 ${
                effectiveViewMode === 'inpainted'
                  ? 'bg-accent-green text-ink'
                  : 'text-ink hover:bg-paper'
              }`}
              title="Xem ảnh sau khi đã xóa chữ"
            >
              Đã xóa chữ
            </button>
            <button
              type="button"
              disabled={!hasInpainted}
              onClick={() => onChangeViewMode('split')}
              className={`px-2 py-0.5 rounded flex items-center gap-1 transition whitespace-nowrap disabled:opacity-40 ${
                effectiveViewMode === 'split'
                  ? 'bg-accent-blue text-white'
                  : 'text-ink hover:bg-paper'
              }`}
              title="Kéo thanh chia đôi để so sánh trước và sau xóa chữ"
            >
              <Columns className="w-3 h-3" />
              <span>So sánh</span>
            </button>
          </div>

          {/* Single-source Inpaint Count + Needs Review Chip inside Canvas Toolbar */}
          {hasInpainted && (
            <button
              type="button"
              data-testid="canvas-inpaint-chip"
              onClick={onClickInpaintReviewChip}
              title={
                inpaintNeedsReviewCount > 0
                  ? 'Nhấn để lọc các vùng chưa xóa xong trong danh sách'
                  : 'Tổng số vùng đã xóa chữ trên trang'
              }
              className={`badge-manga text-[10px] whitespace-nowrap cursor-pointer transition ${
                inpaintNeedsReviewCount > 0
                  ? 'bg-orange-100 border-orange-500 text-orange-950 hover:bg-orange-200'
                  : 'bg-surface border-ink/40 text-ink hover:border-ink'
              }`}
            >
              <span>Đã xóa {inpaintedCount} vùng</span>
              {inpaintNeedsReviewCount > 0 && (
                <span className="font-extrabold">
                  · {inpaintNeedsReviewCount} cần xem lại
                </span>
              )}
            </button>
          )}

          {/* Split slider shown ONLY in Split comparison mode */}
          {hasInpainted && effectiveViewMode === 'split' && (
            <div
              data-testid="split-slider-control"
              className="flex items-center gap-1 bg-surface px-2 py-0.5 rounded border border-ink text-[11px] font-mono font-bold whitespace-nowrap"
            >
              <span className="text-ink-soft">Sau/Trước</span>
              <input
                type="range"
                aria-label="Thanh trượt so sánh trước và sau"
                min={0}
                max={100}
                value={splitSliderPercent}
                onChange={(e) => onChangeSplitPercent(Number(e.target.value))}
                className="w-16 accent-ink cursor-ew-resize"
              />
              <span>{splitSliderPercent}%</span>
            </div>
          )}

          {hasInpainted && maskUrl && (
            <button
              type="button"
              onClick={onToggleInpaintMask}
              aria-pressed={showInpaintMask}
              aria-label="Mặt nạ"
              title="Bật/tắt lớp mặt nạ vùng chữ đã xóa"
              className={`p-1 rounded border border-ink transition flex items-center gap-1 ${
                showInpaintMask
                  ? 'bg-accent-pink text-ink'
                  : 'bg-surface text-ink hover:bg-paper'
              }`}
            >
              <Eye className="w-3.5 h-3.5" />
              <span className="hidden 2xl:inline font-bold text-[11px]">Mặt nạ</span>
            </button>
          )}

          <button
            type="button"
            onClick={onTogglePanelOverlay}
            aria-pressed={showPanelOverlay}
            aria-label="Khung truyện tham khảo"
            title={`Hiện/ẩn khung truyện tham khảo (${panelCount} khung)`}
            className={`p-1 rounded border border-ink transition flex items-center gap-1 ${
              showPanelOverlay
                ? 'bg-indigo-100 border-indigo-600 text-indigo-950'
                : 'bg-surface text-ink hover:bg-paper'
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            <span className="hidden 2xl:inline font-bold text-[11px]">Khung</span>
          </button>
        </div>

        {/* Group 3: Zoom Controls + Preset Menu + Reset */}
        <div className="flex items-center gap-1" ref={zoomMenuRef}>
          <div className="flex items-center bg-surface px-1 py-0.5 rounded border-2 border-ink">
            <button
              type="button"
              onClick={onZoomOut}
              className="p-0.5 rounded text-ink hover:bg-paper transition"
              title="Thu nhỏ"
              aria-label="Thu nhỏ"
            >
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              data-testid="zoom-preset-menu-btn"
              aria-haspopup="menu"
              aria-expanded={zoomMenuOpen}
              onClick={() => setZoomMenuOpen((v) => !v)}
              className="px-1.5 text-[11px] font-mono font-bold text-ink hover:bg-paper rounded flex items-center gap-0.5"
              title="Chọn mức thu phóng"
            >
              <span>{fitWidthMode ? 'Vừa rộng' : `${Math.round(zoom * 100)}%`}</span>
              <ChevronDown className="w-3 h-3" />
            </button>
            <button
              type="button"
              onClick={onZoomIn}
              className="p-0.5 rounded text-ink hover:bg-paper transition"
              title="Phóng to"
              aria-label="Phóng to"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
          </div>

          <button
            type="button"
            onClick={onResetZoomPan}
            className="p-1 rounded border border-ink bg-surface text-ink hover:bg-paper transition"
            title="Đặt lại kích thước và vị trí"
            aria-label="Đặt lại thu phóng"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>

          {zoomMenuOpen && (
            <div
              role="menu"
              data-testid="zoom-preset-menu"
              className="fixed top-[88px] z-50 w-36 rounded-md border-2 border-ink bg-surface shadow-hard-md py-1 text-xs font-bold"
            >
              <button
                type="button"
                role="menuitem"
                title="Đặt zoom 50%"
                onClick={() => {
                  onSetZoomPreset('0.5');
                  setZoomMenuOpen(false);
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-paper"
              >
                0.5× (50%)
              </button>
              <button
                type="button"
                role="menuitem"
                title="Đặt zoom 100%"
                onClick={() => {
                  onSetZoomPreset('1');
                  setZoomMenuOpen(false);
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-paper"
              >
                1× (100%)
              </button>
              <button
                type="button"
                role="menuitem"
                title="Đặt zoom 200%"
                onClick={() => {
                  onSetZoomPreset('2');
                  setZoomMenuOpen(false);
                }}
                className="w-full px-3 py-1.5 text-left hover:bg-paper"
              >
                2× (200%)
              </button>
              <div className="my-1 border-t border-ink/15" />
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  onSetZoomPreset('fit-width');
                  setZoomMenuOpen(false);
                }}
                className={`w-full px-3 py-1.5 text-left hover:bg-paper ${
                  fitWidthMode ? 'bg-accent-yellow/30' : ''
                }`}
              >
                Vừa rộng
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  onSetZoomPreset('fit-page');
                  setZoomMenuOpen(false);
                }}
                className={`w-full px-3 py-1.5 text-left hover:bg-paper ${
                  !fitWidthMode && zoom === 1 ? 'bg-accent-yellow/30' : ''
                }`}
              >
                Vừa trang
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Right Switch: Collapse/Expand Right Inspector Column */}
      <button
        type="button"
        data-testid="toggle-inspector-switch"
        aria-pressed={isInspectorOpen}
        aria-label={isInspectorOpen ? 'Thu gọn cột vùng chữ' : 'Mở cột vùng chữ'}
        title={isInspectorOpen ? 'Thu gọn bảng vùng chữ' : 'Mở bảng vùng chữ'}
        onClick={onToggleInspector}
        className={`p-1 rounded border border-ink transition shrink-0 ${
          isInspectorOpen ? 'bg-ink text-paper' : 'bg-surface text-ink hover:bg-paper'
        }`}
      >
        {isInspectorOpen ? (
          <PanelRightClose className="w-4 h-4" />
        ) : (
          <PanelRightOpen className="w-4 h-4" />
        )}
      </button>
    </div>
  );
};
