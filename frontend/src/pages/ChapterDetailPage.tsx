import React from 'react';
import { useParams, Link } from 'react-router-dom';
import { ChevronRight, FileImage, Layers } from 'lucide-react';
import { useChapter } from '@/hooks/useChapters';
import { useProject } from '@/hooks/useProjects';
import { usePages, useReorderPages } from '@/hooks/usePages';
import { UploadDropzone } from '@/components/upload/UploadDropzone';
import { UploadQueueList } from '@/components/upload/UploadQueueList';
import { PageThumbnailCard } from '@/components/pages/PageThumbnailCard';
import { PagePreviewModal } from '@/components/pages/PagePreviewModal';
import { DemoJobCard } from '@/components/chapter/DemoJobCard';
import { LoadingSpinner } from '@/components/common/LoadingSpinner';
import { ErrorAlert } from '@/components/common/ErrorAlert';
import { EmptyState } from '@/components/common/EmptyState';

export const ChapterDetailPage: React.FC = () => {
  const { id: chapterId } = useParams<{ id: string }>();
  const { data: chapter, isLoading: isChapterLoading } = useChapter(chapterId || '');
  const { data: project } = useProject(chapter?.project_id || '');
  const { data: pages, isLoading: isPagesLoading } = usePages(chapterId || '');
  const reorderPages = useReorderPages(chapterId || '');

  if (isChapterLoading || isPagesLoading) {
    return <LoadingSpinner message="Đang tải trang truyện..." />;
  }

  if (!chapter) {
    return <ErrorAlert title="Lỗi" message="Không tìm thấy chapter." />;
  }

  const sortedPages = pages ? [...pages].sort((a, b) => a.page_number - b.page_number) : [];

  const handleMovePage = async (currentIndex: number, direction: 'up' | 'down') => {
    if (!sortedPages) return;
    const targetIndex = direction === 'up' ? currentIndex - 1 : currentIndex + 1;
    if (targetIndex < 0 || targetIndex >= sortedPages.length) return;

    // Create a new array with swapped elements
    const updated = [...sortedPages];
    const temp = updated[currentIndex]!;
    updated[currentIndex] = updated[targetIndex]!;
    updated[targetIndex] = temp;

    // Generate reorder payload with continuous 1..N numbers
    const payload = updated.map((p, idx) => ({
      page_id: p.id,
      page_number: idx + 1,
    }));

    await reorderPages.mutateAsync(payload);
  };

  return (
    <div className="space-y-6">
      {/* Breadcrumb */}
      <div className="flex items-center space-x-2 text-xs text-ink-soft font-bold">
        <Link to="/" className="hover:text-ink transition underline">
          Dự án
        </Link>
        <ChevronRight className="w-3.5 h-3.5 text-ink-soft" />
        {project && (
          <>
            <Link
              to={`/projects/${project.id}`}
              className="hover:text-ink transition underline truncate max-w-xs"
            >
              {project.title}
            </Link>
            <ChevronRight className="w-3.5 h-3.5 text-ink-soft" />
          </>
        )}
        <span className="text-ink">{chapter.title}</span>
      </div>

      {/* Chapter Title Bar */}
      <div className="manga-panel p-5 md:p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-display font-extrabold text-ink flex items-center gap-2">
            <span>{chapter.title}</span>
            <span className="badge-manga bg-accent-yellow text-ink">
              #{chapter.chapter_number}
            </span>
          </h1>
          <p className="text-sm text-ink-soft mt-0.5">
            Tổng cộng {sortedPages.length} trang truyện đã tải lên
          </p>
        </div>
      </div>

      {/* Demo Job Card (WebSocket live progress test) */}
      <DemoJobCard chapterId={chapter.id} />

      {/* Upload Area */}
      <div className="space-y-4">
        <h2 className="text-base font-display font-bold text-ink flex items-center gap-2">
          <FileImage className="w-4 h-4 text-ink" />
          <span>Tải ảnh lên Chapter</span>
        </h2>
        <UploadDropzone />
        <UploadQueueList chapterId={chapter.id} />
      </div>

      {/* Pages Gallery */}
      <div className="space-y-4 pt-4 border-t-2 border-ink">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-display font-bold text-ink flex items-center gap-2">
            <Layers className="w-4 h-4 text-ink" />
            <span>Thư viện trang ({sortedPages.length})</span>
          </h2>
          <span className="text-xs text-ink-soft">
            Click vào trang để xem ảnh gốc phóng to • Dùng mũi tên để đổi thứ tự
          </span>
        </div>

        {sortedPages.length === 0 ? (
          <EmptyState
            icon={FileImage}
            title="Chưa có trang truyện nào"
            description="Kéo thả ảnh hoặc chọn tệp ở khu vực tải lên phía trên."
          />
        ) : (
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3.5">
            {sortedPages.map((page, index) => (
              <PageThumbnailCard
                key={page.id}
                page={page}
                chapterId={chapter.id}
                isFirst={index === 0}
                isLast={index === sortedPages.length - 1}
                onMoveUp={() => handleMovePage(index, 'up')}
                onMoveDown={() => handleMovePage(index, 'down')}
              />
            ))}
          </div>
        )}
      </div>

      {/* Full Page Preview Modal */}
      <PagePreviewModal pages={sortedPages} />
    </div>
  );
};
