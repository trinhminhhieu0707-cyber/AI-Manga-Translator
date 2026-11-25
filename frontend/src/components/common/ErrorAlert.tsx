import React from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';

interface ErrorAlertProps {
  title?: string;
  message: string;
  onRetry?: () => void;
}

export const ErrorAlert: React.FC<ErrorAlertProps> = ({
  title = 'Đã xảy ra lỗi',
  message,
  onRetry,
}) => {
  return (
    <div className="p-4 rounded-md border-2 border-danger bg-danger/10 text-ink flex items-start space-x-3 shadow-hard-sm">
      <AlertTriangle className="w-5 h-5 text-danger flex-shrink-0 mt-0.5" />
      <div className="flex-1 text-sm">
        <h4 className="font-bold text-danger">{title}</h4>
        <p className="mt-1 text-ink-soft">{message}</p>
        {onRetry && (
          <button
            onClick={onRetry}
            className="mt-3 btn-manga bg-danger text-white px-3 py-1 text-xs"
          >
            <RefreshCw className="w-3.5 h-3.5 mr-1" />
            <span>Thử lại</span>
          </button>
        )}
      </div>
    </div>
  );
};
