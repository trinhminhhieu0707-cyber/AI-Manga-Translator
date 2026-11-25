import React from 'react';
import { LucideIcon, Inbox } from 'lucide-react';

interface EmptyStateProps {
  icon?: LucideIcon;
  title: string;
  description?: string;
  action?: React.ReactNode;
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  icon: Icon = Inbox,
  title,
  description,
  action,
}) => {
  return (
    <div className="flex flex-col items-center justify-center p-10 text-center rounded-md border-2 border-dashed border-ink bg-surface shadow-hard-sm">
      <div className="w-14 h-14 rounded-md border-2 border-ink bg-accent-yellow flex items-center justify-center mb-4 text-ink shadow-hard-xs">
        <Icon className="w-7 h-7" />
      </div>
      <h3 className="text-xl font-display font-bold text-ink">{title}</h3>
      {description && (
        <p className="text-sm text-ink-soft max-w-sm mt-1 mb-6">
          {description}
        </p>
      )}
      {action && <div>{action}</div>}
    </div>
  );
};
