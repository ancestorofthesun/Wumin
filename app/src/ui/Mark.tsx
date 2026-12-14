/**
 * Wumin's mark: an artist's seal with a brushed W cut into it, the stamp a painter presses on finished work.
 * Cinnabar is its colour; it is also pressed onto a picture the moment it is finished.
 */
const SEAL_PATH = "M68.0 16.0 60.4 16.6 50.5 19.0 43.5 22.1 35.0 27.8 27.8 35.0 23.4 41.3 20.0 48.1 17.0 57.9 16.0 68.0 16.1 190.6 16.6 195.6 18.2 203.1 21.0 210.2 24.8 216.9 31.2 224.8 35.0 228.2 41.3 232.6 50.5 237.0 55.4 238.4 62.9 239.7 190.6 239.9 198.1 239.0 203.1 237.8 210.2 235.0 216.9 231.2 224.8 224.8 229.8 219.0 232.6 214.7 237.0 205.5 238.4 200.6 239.7 193.1 239.9 65.4 239.0 57.9 237.8 52.9 235.0 45.8 231.2 39.1 224.8 31.2 216.9 24.8 207.9 20.0 203.1 18.2 195.6 16.6 188.0 16.0ZM45.7 69.8 80.7 64.6 97.4 178.0 113.1 95.2 141.7 89.1 158.6 178.0 177.2 51.1 213.2 46.0 214.9 52.1 214.9 55.9 214.2 59.5 161.8 197.1 160.9 198.3 159.6 198.9 158.1 198.9 156.2 197.1 128.0 128.7 99.6 197.4 98.7 198.5 97.3 199.0 95.9 198.8 94.7 197.9Z";

export function Seal({ size = 28, color = "var(--seal)", className = "seal", title }: {
  size?: number; color?: string; className?: string; title?: string;
}) {
  return (
    <svg className={className} viewBox="16 16 224 224" width={size} height={size} role={title ? "img" : undefined}
         aria-hidden={title ? undefined : true} aria-label={title}>
      <path fill={color} fillRule="evenodd" d={SEAL_PATH} />
    </svg>
  );
}

/** Kept for older call sites: the seal at its usual size. */
export function Mark({ size }: { breathing?: boolean; size?: number }) {
  return <Seal size={size ?? 40} />;
}
