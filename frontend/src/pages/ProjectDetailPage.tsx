import React, { useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import {
  ChevronRight,
  Plus,
  BookOpen,
  Layers,
  ArrowRight,
  Trash2,
  Pencil,
} from 'lucide-react';
import { useProject, useUpdateProject } from '@/hooks/useProjects';
import { useChapters, useDeleteChapter } from '@/hooks/useChapters';
import { useProviders } from '@/hooks/useBubbles';
import { CreateChapterModal } from '@/components/chapter/CreateChapterModal';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import { LoadingSpinner } from '@/components/common/LoadingSpinner';
import { EmptyState } from '@/components/common/EmptyState';
import { ErrorAlert } from '@/components/common/ErrorAlert';
import { useUiStore } from '@/stores/uiStore';
import {
  SOURCE_LANGUAGE_OPTIONS,
  TARGET_LANGUAGE_OPTIONS,
  formatSourceLanguageOptionLabel,
  getSourceLanguageLabel,
  getSupportedOcrLanguages,
  getTargetLanguageLabel,
  isOcrLanguageSupported,
} from '@/utils/bubbleLabels';

export const ProjectDetailPage: React.FC = () => {
  const { id: projectId } = useParams<{ id: string }>();
  const { data: project, isLoading: isProjectLoading, isError: isProjectError, error: projectError } =
    useProject(projectId || '');
  const { data: chapters, isLoading: isChaptersLoading } = useChapters(projectId || '');
  const { data: providersData } = useProviders();
  const updateProject = useUpdateProject(projectId || '');
  const deleteChapter = useDeleteChapter(projectId || '');
  const { openConfirmModal } = useUiStore();

  const [isCreateChapterOpen, setIsCreateChapterOpen] = useState(false);
  const [isEditLangOpen, setIsEditLangOpen] = useState(false);
  const [editSourceLang, setEditSourceLang] = useState('ja');
  const [editTargetLang, setEditTargetLang] = useState('vi');
  const [editLangError, setEditLangError] = useState<string | null>(null);

  if (isProjectLoading || isChaptersLoading) {
    return <LoadingSpinner message="Đang tải thông tin dự án..." />;
  }

  if (isProjectError || !project) {
    return (
      <ErrorAlert
        title="Không tìm thấy dự án"
        message={projectError instanceof Error ? projectError.message : 'Dự án không tồn tại.'}
      />
    );
  }

  const nextChapterNumber =
    chapters && chapters.length > 0
      ? Math.max(...chapters.map((c) => c.chapter_number)) + 1
      : 1;

  const handleDeleteChapter = (chapterId: string, chapterTitle: string) => {
    openConfirmModal({
      title: `Xóa "${chapterTitle}"?`,
      message: 'Hành động này sẽ xóa chapter và toàn bộ các trang ảnh đã lưu trên đĩa.',
      onConfirm: () => deleteChapter.mutate(chapterId),
    });
  };

  return (
    <div className="space-y-6">
      {/* Breadcrumb */}
      <div className="flex items-center space-x-2 text-xs text-ink-soft font-bold">
        <Link to="/" className="hover:text-ink transition underline">
          Dự án
        </Link>
        <ChevronRight className="w-3.5 h-3.5 text-ink-soft" />
        <span className="text-ink truncate">{project.title}</span>
      </div>

      {/* Project Banner Header */}
      <div className="manga-panel p-6 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2 mb-2">
            <span
              data-testid="project-language-badge"
              className="badge-manga bg-accent-blue text-ink font-extrabold"
              title="Mỗi dự án sử dụng một ngôn ngữ nguồn chung cho toàn bộ các chapter"
            >
              {getSourceLanguageLabel(project.source_language)} ({project.source_language}) →{' '}
              {getTargetLanguageLabel(project.target_language)} ({project.target_language})
            </span>
            <button
              type="button"
              data-testid="edit-project-language-btn"
              onClick={() => {
                setEditSourceLang(project.source_language);
                setEditTargetLang(project.target_language);
                setEditLangError(null);
                setIsEditLangOpen(true);
              }}
              className="px-2 py-0.5 rounded border-2 border-ink bg-surface hover:bg-accent-yellow/40 text-ink text-xs font-bold shadow-hard-xs inline-flex items-center gap-1 transition"
              title="Sửa ngôn ngữ nguồn hoặc ngôn ngữ đích cho toàn bộ dự án"
            >
              <Pencil className="w-3 h-3" />
              <span>Sửa ngôn ngữ</span>
            </button>
            <span className="badge-manga bg-paper text-ink">
              Hướng đọc: {project.reading_direction.toUpperCase()}
            </span>
          </div>

          <h1 className="text-2xl font-display font-extrabold text-ink">{project.title}</h1>
          <p className="text-sm text-ink-soft mt-1 max-w-2xl leading-relaxed">
            {project.description || 'Chưa có mô tả cho dự án.'}
          </p>

          {project.character_notes && (
            <div className="mt-3 p-3 rounded-md bg-paper border-2 border-ink text-xs text-ink shadow-hard-xs">
              <strong className="text-danger font-extrabold">Ghi chú xưng hô:</strong>{' '}
              {project.character_notes}
            </div>
          )}
        </div>

        <button
          onClick={() => setIsCreateChapterOpen(true)}
          className="btn-manga bg-primary text-white font-extrabold px-5 py-2.5 text-sm flex-shrink-0"
        >
          <Plus className="w-4 h-4 mr-1.5" />
          <span>Thêm Chapter</span>
        </button>
      </div>

      {/* Chapters Grid */}
      <div>
        <h2 className="text-lg font-display font-extrabold text-ink mb-4 flex items-center gap-2">
          <Layers className="w-5 h-5 text-ink" />
          <span>Danh sách Chapter ({chapters?.length || 0})</span>
        </h2>

        {chapters && chapters.length === 0 ? (
          <EmptyState
            icon={BookOpen}
            title="Chưa có chapter nào"
            description="Tạo chapter đầu tiên để bắt đầu tải lên các trang truyện tranh."
            action={
              <button
                onClick={() => setIsCreateChapterOpen(true)}
                className="btn-manga bg-primary text-white px-4 py-2 text-sm"
              >
                <Plus className="w-4 h-4 mr-1.5" />
                <span>Tạo Chapter 1</span>
              </button>
            }
          />
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {chapters?.map((chapter) => (
              <div
                key={chapter.id}
                className="group manga-panel p-5 hover:-translate-x-0.5 hover:-translate-y-0.5 hover:shadow-hard-md transition-all duration-150 flex flex-col justify-between"
              >
                <div>
                  <div className="flex items-center justify-between mb-2">
                    <span className="badge-manga bg-accent-yellow text-ink">
                      #{chapter.chapter_number}
                    </span>
                    <button
                      onClick={() =>
                        handleDeleteChapter(chapter.id, chapter.title)
                      }
                      title="Xóa chapter"
                      className="p-1.5 rounded-md border-2 border-ink bg-surface hover:bg-danger/10 text-danger shadow-hard-xs transition"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>

                  <h3 className="text-base font-display font-bold text-ink group-hover:text-primary transition line-clamp-1">
                    {chapter.title}
                  </h3>

                  {chapter.summary && (
                    <p className="mt-1 text-xs text-ink-soft line-clamp-2">
                      {chapter.summary}
                    </p>
                  )}
                </div>

                <div className="mt-5 pt-3 border-t-2 border-ink flex items-center justify-between text-xs text-ink-soft">
                  <span>
                    {new Date(chapter.created_at).toLocaleDateString('vi-VN')}
                  </span>
                  <Link
                    to={`/chapters/${chapter.id}`}
                    className="btn-manga bg-surface text-ink hover:bg-accent-yellow px-3 py-1 text-xs font-bold border-2 border-ink shadow-hard-xs inline-flex items-center space-x-1"
                  >
                    <span>Mở Chapter</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </Link>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <CreateChapterModal
        projectId={project.id}
        nextChapterNumber={nextChapterNumber}
        isOpen={isCreateChapterOpen}
        onClose={() => setIsCreateChapterOpen(false)}
      />

      <ConfirmDialog
        isOpen={isEditLangOpen}
        onCancel={() => setIsEditLangOpen(false)}
        onConfirm={async () => {
          setEditLangError(null);
          try {
            await updateProject.mutateAsync({
              source_language: editSourceLang,
              target_language: editTargetLang,
            });
            setIsEditLangOpen(false);
          } catch (err) {
            setEditLangError(
              err instanceof Error
                ? err.message
                : 'Không thể cập nhật ngôn ngữ dự án.'
            );
          }
        }}
        title="Đổi ngôn ngữ của dự án"
        description="Mỗi dự án dùng một Ngôn ngữ nguồn chung cho toàn bộ các chapter và trang bên trong."
        confirmLabel="Xác nhận lưu"
        cancelLabel="Hủy"
        tone="default"
        hasChoices={true}
        isPending={updateProject.isPending}
        disableConfirm={
          editSourceLang === project.source_language &&
          editTargetLang === project.target_language
        }
        testId="edit-project-language-dialog"
      >
        {(() => {
          const supportedLangs = getSupportedOcrLanguages(providersData);
          const editOcrSupported = isOcrLanguageSupported(
            editSourceLang,
            providersData
          );
          return (
            <div className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <label className="block space-y-1">
                  <span className="block text-[11px] font-bold uppercase text-ink">
                    Ngôn ngữ nguồn
                  </span>
                  <select
                    aria-label="Ngôn ngữ nguồn của dự án"
                    value={editSourceLang}
                    onChange={(e) => setEditSourceLang(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded border-2 border-ink bg-paper text-xs font-bold text-ink"
                  >
                    {SOURCE_LANGUAGE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {formatSourceLanguageOptionLabel(opt, supportedLangs)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block space-y-1">
                  <span className="block text-[11px] font-bold uppercase text-ink">
                    Ngôn ngữ dịch
                  </span>
                  <select
                    aria-label="Ngôn ngữ dịch của dự án"
                    value={editTargetLang}
                    onChange={(e) => setEditTargetLang(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded border-2 border-ink bg-paper text-xs font-bold text-ink"
                  >
                    {TARGET_LANGUAGE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              {!editOcrSupported && (
                <div className="p-2.5 rounded border border-amber-500 bg-amber-50 text-amber-950 text-[11px]">
                  Lưu ý: Đọc chữ tự động (OCR) cho{' '}
                  <strong>{getSourceLanguageLabel(editSourceLang)}</strong> sắp có
                  trong phiên bản tới; bạn vẫn có thể lưu cấu hình dự án trước.
                </div>
              )}

              {editSourceLang !== project.source_language && (
                <div className="p-2.5 rounded border border-ink/30 bg-paper text-ink-soft text-[11px]">
                  Nếu chapter đã chạy nhận diện/dịch trước đó, hãy kiểm tra hoặc
                  nhận diện lại sau khi đổi ngôn ngữ nguồn.
                </div>
              )}

              {editLangError && (
                <div className="p-2.5 rounded border-2 border-danger bg-red-50 text-red-900 text-xs font-bold">
                  {editLangError}
                </div>
              )}
            </div>
          );
        })()}
      </ConfirmDialog>
    </div>
  );
};
