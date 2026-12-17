import React from 'react';

interface StatusBadgeProps {
  ok: boolean | null;
  label: string;
}

export const StatusBadge: React.FC<StatusBadgeProps> = ({ ok, label }) => {
  const background = ok === null ? '#f1f3f4' : ok ? '#e6f4ea' : '#fce8e6';
  const color = ok === null ? '#5f6368' : ok ? '#137333' : '#c5221f';

  return (
    <span
      style={{
        display: 'inline-block',
        padding: '4px 10px',
        borderRadius: 999,
        fontSize: 12,
        fontWeight: 600,
        background,
        color,
      }}
    >
      {label}
    </span>
  );
};
