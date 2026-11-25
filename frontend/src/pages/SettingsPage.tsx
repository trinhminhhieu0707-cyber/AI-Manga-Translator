import React from 'react';
import { Settings, Server, KeyRound, ShieldAlert } from 'lucide-react';
import { useHealth } from '@/hooks/useHealth';
import { API_BASE_URL } from '@/services/apiClient';
import { WS_BASE_URL } from '@/hooks/useJobProgress';

export const SettingsPage: React.FC = () => {
  const { data: health, isLoading, isError } = useHealth();

  return (
    <div className="space-y-6">
      <div className="manga-panel p-5 md:p-6">
        <h1 className="text-2xl font-display font-extrabold tracking-tight text-ink flex items-center gap-2">
          <Settings className="w-6 h-6 text-ink" />
          <span>Cài đặt hệ thống</span>
        </h1>
        <p className="text-sm text-ink-soft mt-1">
          Thông tin máy chủ backend, môi trường chạy local và cấu hình AI
        </p>
      </div>

      {/* Backend Status Card */}
      <div className="manga-panel p-6 space-y-4">
        <h3 className="text-base font-display font-bold text-ink flex items-center gap-2">
          <Server className="w-5 h-5 text-ink" />
          <span>Trạng thái Backend FastAPI</span>
        </h3>

        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-4 text-xs">
          <div className="p-3 rounded-md bg-paper border-2 border-ink shadow-hard-xs">
            <span className="text-ink-soft font-bold block mb-1">Kết nối</span>
            <span
              className={`badge-manga ${
                !isError && health?.status === 'ok'
                  ? 'bg-accent-green text-ink'
                  : 'bg-danger text-white'
              }`}
            >
              {isLoading ? 'Đang kiểm tra...' : isError ? 'Mất kết nối' : 'Hoạt động'}
            </span>
          </div>

          <div className="p-3 rounded-md bg-paper border-2 border-ink shadow-hard-xs">
            <span className="text-ink-soft font-bold block mb-1">Phiên bản</span>
            <span className="font-mono font-bold text-ink">
              v{health?.version || '0.1.0'}
            </span>
          </div>

          <div className="p-3 rounded-md bg-paper border-2 border-ink shadow-hard-xs">
            <span className="text-ink-soft font-bold block mb-1">Cơ sở dữ liệu</span>
            <span className="font-mono font-bold text-ink">
              {health?.database || 'SQLite WAL'}
            </span>
          </div>

          <div className="p-3 rounded-md bg-paper border-2 border-ink shadow-hard-xs">
            <span className="text-ink-soft font-bold block mb-1">Worker Process</span>
            <span
              className={`badge-manga font-mono ${
                health?.worker_online ? 'bg-accent-blue text-ink' : 'bg-danger text-white'
              }`}
            >
              {health?.worker_online ? `Online (${health.active_workers})` : 'Offline'}
            </span>
          </div>

          <div className="p-3 rounded-md bg-paper border-2 border-ink shadow-hard-xs">
            <span className="text-ink-soft font-bold block mb-1">Lưu trữ ảnh</span>
            <span className="font-mono font-bold text-ink">
              {health?.storage || 'Disk Storage'}
            </span>
          </div>
        </div>

        <div className="pt-2 text-xs text-ink-soft space-y-1 font-mono font-bold">
          <div>API Endpoint: <span className="text-ink">{API_BASE_URL}</span></div>
          <div>WebSocket Endpoint: <span className="text-ink">{WS_BASE_URL}</span></div>
        </div>
      </div>

      {/* AI Providers Section (Milestone M4 Preview) */}
      <div className="manga-panel p-6 space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-base font-display font-bold text-ink flex items-center gap-2">
            <KeyRound className="w-5 h-5 text-ink" />
            <span>AI Translation Providers (BYOK)</span>
          </h3>
          <span className="badge-manga bg-accent-yellow text-ink">
            Sắp có ở Milestone M4
          </span>
        </div>

        <div className="p-4 rounded-md bg-paper border-2 border-ink text-xs text-ink space-y-2 shadow-hard-xs">
          <div className="flex items-start space-x-2 text-ink">
            <ShieldAlert className="w-4 h-4 text-primary flex-shrink-0 mt-0.5" />
            <span>
              Theo đúng Spec v3, hệ thống sẽ hỗ trợ cơ chế <strong>BYOK (Bring Your Own Key)</strong> cho Gemini, DeepSeek, Claude... Khóa API được lưu an toàn trong Windows Credential Manager (OS keyring), không lưu trong DB.
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
