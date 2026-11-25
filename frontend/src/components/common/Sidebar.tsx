import React from 'react';
import { NavLink } from 'react-router-dom';
import { BookOpen, FolderGit2, Settings, Sparkles } from 'lucide-react';
import { useUiStore } from '@/stores/uiStore';

export const Sidebar: React.FC = () => {
  const { isSidebarOpen } = useUiStore();

  const navLinks = [
    { to: '/', label: 'Dự án (Projects)', icon: FolderGit2 },
    { to: '/settings', label: 'Cài đặt (Settings)', icon: Settings },
  ];

  return (
    <aside
      className={`fixed md:sticky top-0 left-0 z-40 h-screen border-r-2 border-ink bg-surface flex flex-col transition-all duration-200 ${
        isSidebarOpen ? 'w-64' : 'w-0 -translate-x-full md:translate-x-0 md:w-20'
      }`}
    >
      {/* Brand Logo */}
      <div className="h-16 flex items-center px-4 border-b-2 border-ink space-x-3 overflow-hidden bg-paper">
        <div className="w-9 h-9 rounded-md bg-primary border-2 border-ink flex items-center justify-center text-white shadow-hard-xs flex-shrink-0">
          <BookOpen className="w-5 h-5" />
        </div>
        {isSidebarOpen && (
          <div className="flex flex-col overflow-hidden">
            <span className="font-display font-extrabold text-base tracking-tight text-ink whitespace-nowrap">
              Comic Translator
            </span>
            <span className="text-[10px] uppercase font-bold tracking-wider text-ink-soft flex items-center gap-1">
              <Sparkles className="w-2.5 h-2.5 text-primary" /> Manga Studio
            </span>
          </div>
        )}
      </div>

      {/* Nav Links */}
      <nav className="p-3 space-y-2 flex-1 overflow-y-auto">
        {navLinks.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                `flex items-center space-x-3 px-3.5 py-2.5 rounded-md text-sm font-bold border-2 transition ${
                  isActive
                    ? 'bg-accent-yellow text-ink border-ink shadow-hard-sm'
                    : 'text-ink-soft hover:text-ink hover:bg-paper border-transparent hover:border-ink'
                }`
              }
            >
              <Icon className="w-5 h-5 flex-shrink-0" />
              {isSidebarOpen && (
                <span className="whitespace-nowrap">{item.label}</span>
              )}
            </NavLink>
          );
        })}
      </nav>

      {/* Footer Info */}
      {isSidebarOpen && (
        <div className="p-3 border-t-2 border-ink bg-paper text-[11px] text-ink-soft">
          <p className="font-bold text-ink">AI Comic Translator</p>
          <p>Manga Panel Edition • v0.1.0</p>
        </div>
      )}
    </aside>
  );
};
