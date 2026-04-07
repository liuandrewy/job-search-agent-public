'use client';

interface ProgressRingProps {
  percentage: number;
  color: string; // hex color
  size?: number; // default 18
}

export function ProgressRing({ percentage, color, size = 18 }: ProgressRingProps) {
  const radius = (size / 2) - 2; // 2px stroke leaves room
  const circumference = 2 * Math.PI * radius;
  const offset = circumference - (circumference * Math.min(Math.max(percentage, 0), 100)) / 100;

  return (
    <svg
      className="metric-ring"
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      style={{ transform: 'rotate(-90deg)' }}
    >
      {/* Gray track */}
      <circle
        cx={size / 2}
        cy={size / 2}
        r={radius}
        fill="none"
        stroke="#e5e7eb"
        strokeWidth={2}
      />
      {/* Colored arc */}
      <circle
        cx={size / 2}
        cy={size / 2}
        r={radius}
        fill="none"
        stroke={color}
        strokeWidth={2}
        strokeDasharray={circumference}
        strokeDashoffset={offset}
        strokeLinecap="round"
        style={{ transition: 'stroke-dashoffset 0.6s cubic-bezier(0.4, 0, 0.2, 1)' }}
      />
    </svg>
  );
}
