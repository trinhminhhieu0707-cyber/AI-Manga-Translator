import React, { useState, useEffect } from 'react';
import {
  X,
  ChevronLeft,
  ChevronRight,
  ZoomIn,
  ZoomOut,
  RotateCcw,
} from 'lucide-react';
import { PageItem } from '@/types';
import { pagesApi } from '@/services/pagesApi';
import { useUiStore } from '@/stores/uiStore';

interface PagePreviewModalProps {
  pages: PageItem[];
}

export const PagePreviewModal: React.FC<PagePreviewModalProps> = ({ pages }) => {
  const { previewPageId, setPreviewPageId } = useUiStore();
  const [zoom, setZoom] = useState(1);

  const currentIndex = pages.findIndex((p) => p.id === previewPageId);
  const currentPage = pages[currentIndex];

  const handleClose = React.useCallback(() => {
    setPreviewPageId(null);
    setZoom(1);
  }, [setPreviewPageId]);

  const handlePrev = React.useCallback(() => {
    if (currentIndex > 0) {
      setPreviewPageId(pages[currentIndex - 1]!.id);
      setZoom(1);
    }
  }, [currentIndex, pages, setPreviewPageId]);

  const handleNext = React.useCallback(() => {
    if (currentIndex < pages.length - 1) {
      setPreviewPageId(pages[currentIndex + 1]!.id);
      setZoom(1);
    }
  }, [currentIndex, pages, setPreviewPageId]);

  // Keyboard navigation: ArrowLeft, ArrowRight, Escape
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (!previewPageId) return;

      if (e.key === 'Escape') {
        handleClose();
      } else if (e.key === 'ArrowLeft') {
        handlePrev();
      } else if (e.key === 'ArrowRight') {
        handleNext();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [previewPageId, handleClose, handlePrev, handleNext]);

  if (!previewPageId || !currentPage) return null;

  const imageUrl = pagesApi.getImageUrl(currentPage.id);

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-paper/95 bg-clean animate-in fade-in duration-100">
      {/* Top Header Bar */}
      <div className="h-14 border-b-2 border-ink px-6 flex items-center justify-between bg-surface select-none">
        <div className="flex items-center space-x-3">
          <span className="text-sm font-display font-extrabold text-ink">
            Trang {currentPage.page_number} / {pages.length}
          </span>
          <span className="text-xs text-ink-soft font-mono font-bold">
            ({currentPage.width} × {currentPage.height} px)
          </span>
        </div>

        {/* Zoom controls */}
        <div className="flex items-center space-x-2 bg-paper px-2.5 py-1 rounded-md border-2 border-ink shadow-hard-xs">
          <button
            onClick={() => setZoom((z) => Math.max(0.2, z - 0.2))}
            className="p-1 rounded text-ink hover:bg-surface border border-transparent hover:border-ink transition"
            title="Thu nhỏ"
          >
            <ZoomOut className="w-4 h-4" />
          </button>
          <span className="text-xs font-mono font-bold text-ink px-1">
            {Math.round(zoom * 100)}%
          </span>
          <button
            onClick={() => setZoom((z) => Math.min(3, z + 0.2))}
            className="p-1 rounded text-ink hover:bg-surface border border-transparent hover:border-ink transition"
            title="Phóng to"
          >
            <ZoomIn className="w-4 h-4" />
          </button>
          <button
            onClick={() => setZoom(1)}
            className="p-1 rounded text-ink hover:bg-surface border border-transparent hover:border-ink transition"
            title="Đặt lại cỡ"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        </div>

        <button
          onClick={handleClose}
          className="btn-manga bg-surface text-ink p-1.5"
          title="Đóng (Esc)"
        >
          <X className="w-5 h-5" />
        </button>
      </div>

      {/* Main Image Viewer (Webtoon-friendly scroll & zoom, Clean zone) */}
      <div className="flex-1 overflow-auto flex items-center justify-center p-4 relative bg-clean">
        {/* Navigation Arrow Left */}
        <button
          onClick={handlePrev}
          disabled={currentIndex <= 0}
          className="fixed left-4 top-1/2 -translate-y-1/2 p-3 rounded-md bg-surface border-2 border-ink text-ink shadow-hard hover:translate-x-0.5 transition disabled:opacity-20 z-10"
          title="Trang trước (←)"
        >
          <ChevronLeft className="w-6 h-6" />
        </button>

        {/* Image */}
        <div
          className="transition-transform duration-100 ease-out max-w-full"
          style={{ transform: `scale(${zoom})`, transformOrigin: 'top center' }}
        >
          <img
            src={imageUrl}
            alt={`Trang ${currentPage.page_number}`}
            className="rounded-md border-2 border-ink shadow-hard-lg max-h-[85vh] object-contain mx-auto bg-surface"
          />
        </div>

        {/* Navigation Arrow Right */}
        <button
          onClick={handleNext}
          disabled={currentIndex >= pages.length - 1}
          className="fixed right-4 top-1/2 -translate-y-1/2 p-3 rounded-md bg-surface border-2 border-ink text-ink shadow-hard hover:-translate-x-0.5 transition disabled:opacity-20 z-10"
          title="Trang sau (→)"
        >
          <ChevronRight className="w-6 h-6" />
        </button>
      </div>
    </div>
  );
};
