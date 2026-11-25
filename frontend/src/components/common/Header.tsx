import React from 'react';
import { Menu, Wifi, WifiOff } from 'lucide-react';
import { useUiStore } from '@/stores/uiStore';
import { useHealth } from '@/hooks/useHealth';

export const Header: React.FC = () => {
  const { toggleSidebar } = useUiStore();
  const { data: health, isError } = useHealth();

  const isConnected = !isError && health?.status === 'ok';

  return (
    <header className="h-16 border-b-2 border-ink bg-surface sticky top-0 z-30 px-4 md:px-6 flex items-center justify-between">
      <div className="flex items-center space-x-3">
        <button
          onClick={toggleSidebar}
          className="p-1.5 rounded-md border-2 border-ink text-ink hover:bg-paper hover:shadow-hard-xs transition"
          title="Thu gọn menu"
        >
          <Menu className="w-5 h-5" />
        </button>
        <span className="text-xs font-extrabold tracking-wider text-ink uppercase bg-paper px-2.5 py-1 rounded-md border-2 border-ink shadow-hard-xs">
          Manga Panel Studio
        </span>
      </div>

      <div className="flex items-center space-x-2.5">
        {/* Backend health status badge */}
        <div
          className={`flex items-center space-x-1.5 px-3 py-1 rounded-md text-xs font-bold border-2 border-ink shadow-hard-xs ${
            isConnected
              ? 'bg-accent-green text-ink'
              : 'bg-danger text-white'
          }`}
        >
          {isConnected ? (
            <>
              <Wifi className="w-3.5 h-3.5" />
              <span>Backend Online</span>
            </>
          ) : (
            <>
              <WifiOff className="w-3.5 h-3.5" />
              <span>Backend Offline</span>
            </>
          )}
        </div>

        {/* Worker health status badge */}
        <div
          className={`flex items-center space-x-1.5 px-3 py-1 rounded-md text-xs font-bold border-2 border-ink shadow-hard-xs ${
            health?.worker_online
              ? 'bg-accent-blue text-ink'
              : 'bg-accent-yellow text-ink'
          }`}
          title={health?.worker_online ? 'Worker process đang hoạt động' : 'Worker process chưa bật'}
        >
          <span className={`w-2 h-2 rounded-full border border-ink ${health?.worker_online ? 'bg-ink' : 'bg-paper'}`} />
          <span>{health?.worker_online ? 'Worker Online' : 'Worker Offline'}</span>
        </div>
      </div>
    </header>
  );
};
