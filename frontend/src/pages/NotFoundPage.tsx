import React from 'react';
import { Link } from 'react-router-dom';
import { Home } from 'lucide-react';
import { EmptyState } from '@/components/common/EmptyState';

export const NotFoundPage: React.FC = () => {
  return (
    <div className="py-12">
      <EmptyState
        title="Trang không tồn tại"
        description="Đường dẫn bạn truy cập không tồn tại hoặc đã bị thay đổi."
        action={
          <Link
            to="/"
            className="btn-manga bg-primary text-white px-4 py-2 text-sm inline-flex items-center space-x-2"
          >
            <Home className="w-4 h-4" />
            <span>Về trang chủ</span>
          </Link>
        }
      />
    </div>
  );
};
