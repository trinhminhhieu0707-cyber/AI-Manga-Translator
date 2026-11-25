import React, { useState } from 'react';
import { Plus, FolderGit2 } from 'lucide-react';
import { useProjects } from '@/hooks/useProjects';
import { ProjectCard } from '@/components/dashboard/ProjectCard';
import { CreateProjectModal } from '@/components/project/CreateProjectModal';
import { LoadingSpinner } from '@/components/common/LoadingSpinner';
import { EmptyState } from '@/components/common/EmptyState';
import { ErrorAlert } from '@/components/common/ErrorAlert';

export const DashboardPage: React.FC = () => {
  const { data: projects, isLoading, isError, error, refetch } = useProjects();
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);

  return (
    <div className="space-y-6">
      {/* Top Banner & Header */}
      <div className="manga-panel p-5 md:p-6 mb-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-display font-extrabold tracking-tight text-ink">
            Danh sách truyện tranh (Projects)
          </h1>
          <p className="text-sm text-ink-soft mt-1">
            Quản lý các bộ truyện tranh, chapter và ảnh đã tải lên
          </p>
        </div>

        <button
          onClick={() => setIsCreateModalOpen(true)}
          className="btn-manga bg-primary text-white font-extrabold px-5 py-2.5 text-sm flex-shrink-0"
        >
          <Plus className="w-4 h-4 mr-1.5" />
          <span>Tạo dự án mới</span>
        </button>
      </div>

      {/* Content Area */}
      {isLoading && <LoadingSpinner message="Đang tải danh sách dự án..." />}

      {isError && (
        <ErrorAlert
          title="Không thể tải danh sách dự án"
          message={
            error instanceof Error
              ? error.message
              : 'Vui lòng kiểm tra xem backend FastAPI đã khởi động chưa.'
          }
          onRetry={() => refetch()}
        />
      )}

      {!isLoading && !isError && projects && projects.length === 0 && (
        <EmptyState
          icon={FolderGit2}
          title="Chưa có dự án truyện nào"
          description="Bắt đầu dịch bằng cách tạo một dự án truyện tranh mới, sau đó tải các chapter lên."
          action={
            <button
              onClick={() => setIsCreateModalOpen(true)}
              className="btn-manga bg-primary text-white px-4 py-2 text-sm"
            >
              <Plus className="w-4 h-4 mr-1.5" />
              <span>Tạo dự án đầu tiên</span>
            </button>
          }
        />
      )}

      {!isLoading && !isError && projects && projects.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {projects.map((project) => (
            <ProjectCard key={project.id} project={project} />
          ))}
        </div>
      )}

      {/* Create Project Modal */}
      <CreateProjectModal
        isOpen={isCreateModalOpen}
        onClose={() => setIsCreateModalOpen(false)}
      />
    </div>
  );
};
