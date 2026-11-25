import React from 'react';
import { Link } from 'react-router-dom';
import { BookOpen, Trash2, ArrowRight } from 'lucide-react';
import { Project } from '@/types';
import { useUiStore } from '@/stores/uiStore';
import { useDeleteProject } from '@/hooks/useProjects';

interface ProjectCardProps {
  project: Project;
}

export const ProjectCard: React.FC<ProjectCardProps> = ({ project }) => {
  const { openConfirmModal } = useUiStore();
  const deleteProject = useDeleteProject();

  const handleDelete = (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();

    openConfirmModal({
      title: `Xóa dự án "${project.title}"?`,
      message:
        'Hành động này sẽ xóa toàn bộ chapter, trang truyện và dọn sạch các tệp ảnh lưu trên đĩa máy tính.',
      onConfirm: () => deleteProject.mutate(project.id),
    });
  };

  return (
    <div className="group relative manga-panel p-5 hover:-translate-x-0.5 hover:-translate-y-0.5 hover:shadow-hard-md transition-all duration-150 flex flex-col justify-between">
      <div>
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="w-10 h-10 rounded-md border-2 border-ink bg-accent-yellow text-ink flex items-center justify-center flex-shrink-0 shadow-hard-xs">
            <BookOpen className="w-5 h-5" />
          </div>

          <div className="flex items-center space-x-1.5">
            <span className="badge-manga bg-paper text-ink">
              {project.reading_direction.toUpperCase()}
            </span>
            <span className="badge-manga bg-accent-blue text-ink font-extrabold">
              {project.source_language} → {project.target_language}
            </span>
          </div>
        </div>

        <h3 className="text-lg font-display font-bold text-ink group-hover:text-primary transition line-clamp-1">
          {project.title}
        </h3>

        <p className="mt-1.5 text-xs text-ink-soft line-clamp-2 leading-relaxed">
          {project.description || 'Chưa có mô tả cho dự án này.'}
        </p>
      </div>

      <div className="mt-5 pt-3.5 border-t-2 border-ink flex items-center justify-between text-xs text-ink-soft">
        <span>Tạo: {new Date(project.created_at).toLocaleDateString('vi-VN')}</span>

        <div className="flex items-center space-x-2">
          <button
            onClick={handleDelete}
            title="Xóa dự án"
            className="p-1.5 rounded-md border-2 border-ink bg-surface hover:bg-danger/10 text-danger shadow-hard-xs transition"
          >
            <Trash2 className="w-4 h-4" />
          </button>

          <Link
            to={`/projects/${project.id}`}
            className="btn-manga bg-surface text-ink hover:bg-accent-yellow px-3 py-1 text-xs font-bold border-2 border-ink shadow-hard-xs inline-flex items-center space-x-1"
          >
            <span>Mở</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>
      </div>
    </div>
  );
};
