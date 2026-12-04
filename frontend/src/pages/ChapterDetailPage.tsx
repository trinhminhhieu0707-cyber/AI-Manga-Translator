import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { ChevronRight, Eraser, FileImage, Layers, Sparkles, RefreshCw, AlertTriangle, Terminal, Ban } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { useChapter } from '@/hooks/useChapters';
import { useProject } from '@/hooks/useProjects';
import { PAGE_KEYS, usePages, useReorderPages } from '@/hooks/usePages';
import { BUBBLE_KEYS, useDetectChapter, useProviders } from '@/hooks/useBubbles';
import { INPAINT_KEYS, useInpaintChapter } from '@/hooks/useInpaint';
import { useJobProgress } from '@/hooks/useJobProgress';
import { UploadDropzone } from '@/components/upload/UploadDropzone';
import { UploadQueueList } from '@/components/upload/UploadQueueList';
import { PageThumbnailCard } from '@/components/pages/PageThumbnailCard';
import { PagePreviewModal } from '@/components/pages/PagePreviewModal';
import {
  formatFriendlyDetectError,
  formatFriendlyInpaintError,
} from '@/utils/bubbleLabels';
import { DetectModal } from '@/components/bubbles/DetectModal';
import { InpaintModal } from '@/components/bubbles/InpaintModal';
import { DemoJobCard } from '@/components/chapter/DemoJobCard';
import { LoadingSpinner } from '@/components/common/LoadingSpinner';
import { ErrorAlert } from '@/components/common/ErrorAlert';
import { EmptyState } from '@/components/common/EmptyState';
import { DetectMode, InpaintJobRequest } from '@/types';

export const ChapterDetailPage: React.FC = () => {
  const { id: chapterId } = useParams<{ id: string }>();
  const { data: chapter, isLoading: isChapterLoading } = useChapter(chapterId || '');
  const { data: project } = useProject(chapter?.project_id || '');
  const { data: pages, isLoading: isPagesLoading } = usePages(chapterId || '');
  const reorderPages = useReorderPages(chapterId || '');
  const queryClient = useQueryClient();
  const { data: providersData } = useProviders();
  const detectChapterMutation = useDetectChapter(chapterId || '');
  const inpaintChapterMutation = useInpaintChapter(chapterId || '');
  const [isDetectModalOpen, setIsDetectModalOpen] = useState(false);
  const [detectError, setDetectError] = useState<string | null>(null);
  const [activeDetectJobId, setActiveDetectJobId] = useState<string | null>(null);
  const detectJob = useJobProgress(activeDetectJobId);

  const [isInpaintModalOpen, setIsInpaintModalOpen] = useState(false);
  const [inpaintError, setInpaintError] = useState<string | null>(null);
  const [activeInpaintJobId, setActiveInpaintJobId] = useState<string | null>(null);
  const inpaintJob = useJobProgress(activeInpaintJobId);

  useEffect(() => {
    if (!activeDetectJobId) return;
    const interval =
      detectJob.status === 'running' || detectJob.status === 'pending'
        ? setInterval(() => {
            if (chapterId) {
              queryClient.invalidateQueries({ queryKey: PAGE_KEYS.byChapter(chapterId) });
            }
          }, 2000)
        : null;

    if (
      detectJob.status === 'completed' ||
      detectJob.status === 'failed' ||
      detectJob.status === 'cancelled'
    ) {
      if (chapterId) {
        queryClient.invalidateQueries({ queryKey: PAGE_KEYS.byChapter(chapterId) });
        (pages || []).forEach((p) => {
          queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(p.id) });
        });
      }
    }
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [activeDetectJobId, detectJob.status, chapterId, queryClient, pages]);

  useEffect(() => {
    if (!activeInpaintJobId) return;
    const interval =
      inpaintJob.status === 'running' || inpaintJob.status === 'pending'
        ? setInterval(() => {
            if (chapterId) {
              queryClient.invalidateQueries({ queryKey: PAGE_KEYS.byChapter(chapterId) });
            }
          }, 2000)
        : null;

    if (
      inpaintJob.status === 'completed' ||
      inpaintJob.status === 'failed' ||
      inpaintJob.status === 'cancelled'
    ) {
      if (chapterId) {
        queryClient.invalidateQueries({ queryKey: PAGE_KEYS.byChapter(chapterId) });
        (pages || []).forEach((p) => {
          queryClient.invalidateQueries({ queryKey: INPAINT_KEYS.byPage(p.id) });
          queryClient.invalidateQueries({ queryKey: BUBBLE_KEYS.byPage(p.id) });
        });
      }
    }
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [activeInpaintJobId, inpaintJob.status, chapterId, queryClient, pages]);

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

        <div className="flex items-center space-x-3">
          {providersData && (
            <div
              className={`flex items-center space-x-1.5 px-2.5 py-1 rounded text-xs font-mono font-bold border ${
                providersData.worker_online
                  ? 'bg-green-50 border-green-300 text-green-800'
                  : 'bg-red-50 border-red-300 text-red-800'
              }`}
              title={
                providersData.worker_online
                  ? `Worker đang hoạt động (${providersData.active_workers} worker)`
                  : 'Worker chưa chạy! Job sẽ nằm trong hàng đợi.'
              }
            >
              <div
                className={`w-2 h-2 rounded-full ${
                  providersData.worker_online ? 'bg-green-500 animate-pulse' : 'bg-red-500'
                }`}
              />
              <span>{providersData.worker_online ? 'Worker Online' : 'Worker Offline'}</span>
            </div>
          )}

          <button
            onClick={() => {
              setDetectError(null);
              setIsDetectModalOpen(true);
            }}
            disabled={
              sortedPages.length === 0 ||
              detectChapterMutation.isPending ||
              detectJob.status === 'pending' ||
              detectJob.status === 'running'
            }
            className="btn-manga bg-accent-yellow text-ink px-4 py-2 text-xs flex items-center space-x-2 disabled:opacity-50"
          >
            {detectChapterMutation.isPending || detectJob.status === 'running' ? (
              <RefreshCw className="w-4 h-4 animate-spin" />
            ) : (
              <Sparkles className="w-4 h-4" />
            )}
            <span>
              {detectJob.status === 'running'
                ? `Đang detect (${detectJob.progress}%)`
                : detectJob.status === 'pending'
                ? 'Đang chờ worker...'
                : 'Detect toàn bộ Chapter'}
            </span>
          </button>

          <button
            type="button"
            onClick={() => {
              setInpaintError(null);
              setIsInpaintModalOpen(true);
            }}
            disabled={
              sortedPages.length === 0 ||
              inpaintChapterMutation.isPending ||
              inpaintJob.status === 'pending' ||
              inpaintJob.status === 'running'
            }
            className="btn-manga bg-primary text-white px-4 py-2 text-xs flex items-center space-x-2 disabled:opacity-50"
          >
            {inpaintChapterMutation.isPending || inpaintJob.status === 'running' ? (
              <RefreshCw className="w-4 h-4 animate-spin" />
            ) : (
              <Eraser className="w-4 h-4" />
            )}
            <span>
              {inpaintJob.status === 'running'
                ? `Đang xóa chữ (${inpaintJob.progress}%)`
                : inpaintJob.status === 'pending'
                ? 'Đang chờ xóa chữ...'
                : 'Remove Text Chapter'}
            </span>
          </button>
        </div>
      </div>

      {/* Worker Offline / Missing Models Banner */}
      {providersData && (!providersData.worker_online || providersData.providers.some((p) => p.status === 'IMPLEMENTED' && !p.model_downloaded)) && (
        <div className="manga-panel p-4 bg-amber-50 border-amber-500 text-xs text-ink space-y-2">
          {!providersData.worker_online && (
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-bold text-red-800">
                <AlertTriangle className="w-4 h-4 text-red-600 shrink-0" />
                <span>Worker Process đang Offline — cần chạy worker để xử lý Detect/OCR:</span>
              </div>
              <code className="px-2 py-1 rounded bg-paper border border-ink font-mono text-[11px] flex items-center gap-1.5 select-all">
                <Terminal className="w-3.5 h-3.5 shrink-0" />
                <span>
                  {providersData.worker_command ||
                    'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker'}
                </span>
              </code>
            </div>
          )}
          {providersData.providers.some((p) => p.status === 'IMPLEMENTED' && !p.model_downloaded) && (
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-1 border-t border-amber-300">
              <div className="flex items-center gap-2 font-bold text-amber-900">
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
                <span>Chưa tải đủ model ONNX (Detection/OCR):</span>
              </div>
              <code className="px-2 py-1 rounded bg-paper border border-ink font-mono text-[11px] select-all">
                {providersData.download_command}
              </code>
            </div>
          )}
        </div>
      )}

      {/* Active Chapter Detect Job Progress */}
      {activeDetectJobId && (
        <div className="manga-panel p-4 bg-surface space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <div className="font-bold text-ink flex items-center gap-2">
              <span>Tiến độ Detect Chapter:</span>
              <span className="badge-manga bg-accent-yellow text-ink">
                {(detectJob.status || 'pending').toUpperCase()}
              </span>
              <span className="font-mono text-ink-soft">
                {detectJob.currentStage || 'QUEUED'}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="font-mono font-bold">{detectJob.progress}%</span>
              {(detectJob.status === 'pending' || detectJob.status === 'running') && (
                <button
                  onClick={detectJob.cancelJob}
                  disabled={detectJob.isCancelling}
                  className="btn-manga bg-danger text-white text-[11px] px-2 py-1"
                >
                  <Ban className="w-3 h-3 mr-1" /> Hủy
                </button>
              )}
            </div>
          </div>
          <div className="w-full h-2.5 rounded bg-paper border-2 border-ink overflow-hidden">
            <div
              className={`h-full transition-all duration-300 ${
                detectJob.status === 'failed'
                  ? 'bg-danger'
                  : detectJob.status === 'completed'
                  ? 'bg-accent-green'
                  : 'bg-accent-blue'
              }`}
              style={{ width: `${detectJob.progress}%` }}
            />
          </div>
          {detectJob.errorMessage && (
            <div className="text-red-700 font-bold">{detectJob.errorMessage}</div>
          )}
        </div>
      )}

      {/* Active Chapter Inpaint (Remove Text) Job Progress */}
      {activeInpaintJobId && (
        <div className="manga-panel p-4 bg-surface space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <div className="font-bold text-ink flex items-center gap-2">
              <span>Tiến độ Xóa chữ (Remove Text) Chapter:</span>
              <span className="badge-manga bg-primary text-white">
                {(inpaintJob.status || 'pending').toUpperCase()}
              </span>
              <span className="font-mono text-ink-soft">
                {inpaintJob.currentStage || 'QUEUED'}
              </span>
            </div>
            <div className="flex items-center gap-2">
              <span className="font-mono font-bold">{inpaintJob.progress}%</span>
              {(inpaintJob.status === 'pending' || inpaintJob.status === 'running') && (
                <button
                  type="button"
                  onClick={inpaintJob.cancelJob}
                  disabled={inpaintJob.isCancelling}
                  className="btn-manga bg-danger text-white text-[11px] px-2 py-1"
                >
                  <Ban className="w-3 h-3 mr-1" /> Hủy
                </button>
              )}
            </div>
          </div>
          <div className="w-full h-2.5 rounded bg-paper border-2 border-ink overflow-hidden">
            <div
              className={`h-full transition-all duration-300 ${
                inpaintJob.status === 'failed'
                  ? 'bg-danger'
                  : inpaintJob.status === 'completed'
                  ? 'bg-accent-green'
                  : 'bg-primary'
              }`}
              style={{ width: `${inpaintJob.progress}%` }}
            />
          </div>
          {inpaintJob.errorMessage && (
            <div className="text-red-700 font-bold">{inpaintJob.errorMessage}</div>
          )}
        </div>
      )}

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
      <PagePreviewModal
        pages={sortedPages}
        chapterId={chapter.id}
        projectId={project?.id}
        sourceLanguage={project?.source_language}
        readingDirection={project?.reading_direction}
      />

      {/* Chapter Detect Modal */}
      <DetectModal
        isOpen={isDetectModalOpen}
        onClose={() => setIsDetectModalOpen(false)}
        onConfirm={(mode: DetectMode) => {
          setDetectError(null);
          detectChapterMutation.mutate(
            { mode },
            {
              onSuccess: (job) => {
                setActiveDetectJobId(job.id);
                setIsDetectModalOpen(false);
              },
              onError: (err) => {
                setDetectError(
                  formatFriendlyDetectError(err, 'Không thể tạo job detect.')
                );
              },
            }
          );
        }}
        isPending={detectChapterMutation.isPending}
        errorMessage={detectError}
        title={`Detect toàn bộ Chapter #${chapter.chapter_number}`}
        providersData={providersData}
        sourceLanguage={project?.source_language}
        projectId={project?.id}
      />

      {/* Chapter Inpaint (Remove Text) Modal */}
      <InpaintModal
        isOpen={isInpaintModalOpen}
        onClose={() => setIsInpaintModalOpen(false)}
        onConfirm={(payload: InpaintJobRequest) => {
          setInpaintError(null);
          inpaintChapterMutation.mutate(payload, {
            onSuccess: (job) => {
              setActiveInpaintJobId(job.id);
              setIsInpaintModalOpen(false);
            },
            onError: (err) => {
              setInpaintError(
                formatFriendlyInpaintError(err, 'Không thể tạo yêu cầu xóa chữ.')
              );
            },
          });
        }}
        isPending={inpaintChapterMutation.isPending}
        errorMessage={inpaintError}
        title={`Remove Text toàn bộ Chapter #${chapter.chapter_number}`}
        providersData={providersData}
      />
    </div>
  );
};
