import React from 'react';
import { Trash2, ZoomIn, ArrowUp, ArrowDown } from 'lucide-react';
import { PageItem } from '@/types';
import { pagesApi } from '@/services/pagesApi';
import { useUiStore } from '@/stores/uiStore';
import { useDeletePage } from '@/hooks/usePages';

interface PageThumbnailCardProps {
  page: PageItem;
  chapterId: string;
  isFirst: boolean;
  isLast: boolean;
  onMoveUp: () => void;
  onMoveDown: () => void;
}

export const PageThumbnailCard: React.FC<PageThumbnailCardProps> = ({
  page,
  chapterId,
  isFirst,
  isLast,
  onMoveUp,
  onMoveDown,
}) => {
  const { setPreviewPageId, openConfirmModal } = useUiStore();
  const deletePage = useDeletePage(chapterId);

  const thumbnailUrl = pagesApi.getThumbnailUrl(page.id);

  const handleDelete = (e: React.MouseEvent) => {
    e.stopPropagation();
    openConfirmModal({
      title: `Xóa trang số ${page.page_number}?`,
      message:
        'Hành động này sẽ xóa trang và tệp ảnh gốc khỏi đĩa máy tính.',
      onConfirm: () => deletePage.mutate(page.id),
    });
  };

  return (
    <div
      onClick={() => setPreviewPageId(page.id)}
      className="group relative manga-panel p-2 hover:-translate-x-0.5 hover:-translate-y-0.5 hover:shadow-hard-md transition-all cursor-pointer flex flex-col justify-between"
    >
      {/* Thumbnail Container */}
      <div className="relative aspect-[3/4] w-full rounded border-2 border-ink overflow-hidden bg-surface flex items-center justify-center">
        <img
          src={thumbnailUrl}
          alt={`Trang ${page.page_number}`}
          loading="lazy"
          className="w-full h-full object-contain"
          onError={(e) => {
            // Fallback to original image if thumbnail is delayed
            (e.target as HTMLImageElement).src = pagesApi.getImageUrl(page.id);
          }}
        />

        {/* Hover overlay with zoom hint */}
        <div className="absolute inset-0 bg-ink/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center">
          <div className="p-2 rounded-md bg-surface border-2 border-ink text-ink shadow-hard-xs">
            <ZoomIn className="w-5 h-5" />
          </div>
        </div>

        {/* Page number badge */}
        <div className="absolute top-1.5 left-1.5 badge-manga bg-accent-yellow text-ink shadow-hard-xs">
          #{page.page_number}
        </div>

        {/* Status badges */}
        <div className="absolute top-1.5 right-1.5 flex flex-col items-end gap-1">
          {page.active_job_status === 'pending' || page.active_job_status === 'running' ? (
            <div className="badge-manga bg-accent-blue text-white text-[10px] animate-pulse">
              {page.active_job_status === 'pending' ? 'Đang chờ' : `${page.active_job_progress || 0}%`}
            </div>
          ) : page.last_error ? (
            <div className="badge-manga bg-red-600 text-white text-[10px]" title={page.last_error}>
              Lỗi
            </div>
          ) : (page.needs_review_count ?? 0) > 0 ? (
            <div
              className="badge-manga bg-orange-600 text-white text-[10px]"
              title={`${page.needs_review_count} vùng cần xem lại chữ`}
            >
              ! {page.needs_review_count}
            </div>
          ) : (page.bubble_count ?? 0) > 0 ? (
            <div className="badge-manga bg-green-600 text-white text-[10px]">
              {page.bubble_count}b
            </div>
          ) : (
            <div className="badge-manga bg-paper/90 text-ink-soft text-[10px]">
              Chưa detect
            </div>
          )}

          {page.low_resolution && (
            <div
              className="badge-manga bg-amber-200 text-amber-900 border-amber-400 text-[9px]"
              title={page.low_resolution_warning || 'Độ phân giải thấp'}
            >
              Low-res
            </div>
          )}
        </div>
      </div>

      {/* Page Info & Controls */}
      <div className="mt-2 flex items-center justify-between text-xs px-1">
        <div className="overflow-hidden">
          <div className="text-[10px] font-mono font-bold text-ink">
            {page.width} × {page.height}
          </div>
          <div className="text-[10px] text-ink-soft truncate max-w-[80px]" title={page.original_filename}>
            {page.original_filename}
          </div>
        </div>

        {/* Reorder and Delete action buttons */}
        <div className="flex items-center space-x-1" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            disabled={isFirst}
            onClick={onMoveUp}
            className="p-1 rounded text-ink hover:bg-paper border border-transparent hover:border-ink transition disabled:opacity-20"
            title="Đẩy lên trước"
          >
            <ArrowUp className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            disabled={isLast}
            onClick={onMoveDown}
            className="p-1 rounded text-ink hover:bg-paper border border-transparent hover:border-ink transition disabled:opacity-20"
            title="Đẩy ra sau"
          >
            <ArrowDown className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={handleDelete}
            className="p-1 rounded text-danger hover:bg-danger/10 border border-transparent hover:border-danger transition"
            title="Xóa trang"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
};
