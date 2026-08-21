/**
 * Inline SVG icons. Eight glyphs does not justify an icon-library dependency, and emoji are
 * font-dependent, uncontrollable by design tokens and instantly cheapen a technical interface.
 *
 * One stroke width (1.5), one cap style, one grid. Consistency here is most of what separates a
 * considered interface from an assembled one.
 */

type Props = { className?: string; size?: number };

const base = (size: number) => ({
  width: size,
  height: size,
  viewBox: "0 0 24 24",
  fill: "none" as const,
  stroke: "currentColor",
  strokeWidth: 1.5,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
});

export const ArrowRight = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

export const ArrowUp = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M12 19V5M6 11l6-6 6 6" />
  </svg>
);

export const ArrowDown = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M12 5v14M6 13l6 6 6-6" />
  </svg>
);

export const Flag = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M4 21V4M4 4h11l-1.5 3.5L15 11H4" />
  </svg>
);

export const Check = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M4 12.5l5 5L20 6.5" />
  </svg>
);

export const Minus = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M5 12h14" />
  </svg>
);

export const Layers = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M12 3l9 5-9 5-9-5 9-5Z" />
    <path d="M3 13l9 5 9-5" opacity={0.55} />
  </svg>
);

export const Target = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <circle cx="12" cy="12" r="8" />
    <circle cx="12" cy="12" r="3.2" />
  </svg>
);

export const Gauge = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M4 17a8 8 0 1 1 16 0" />
    <path d="M12 17l4.5-5" />
  </svg>
);

export const Warning = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M12 4.5 21 19.5H3L12 4.5Z" />
    <path d="M12 10v4M12 17h.01" />
  </svg>
);

export const Restart = ({ className, size = 16 }: Props) => (
  <svg {...base(size)} className={className}>
    <path d="M20 12a8 8 0 1 1-2.6-5.9" />
    <path d="M20 4v4h-4" />
  </svg>
);
