'use client';

import { useState } from 'react';
import { speakerAvatar } from '@/lib/avatars';
import { ts } from '@/lib/typography';

export default function SpeakerAvatar({ name, color, size = 48 }: { name: string; color?: string; size?: 24 | 48 }) {
  const src = speakerAvatar(name);
  const [failed, setFailed] = useState<string>();
  return (
    <span aria-hidden style={{
      ...ts('caption', 'var(--ink)'), display: 'inline-grid', placeItems: 'center', flexShrink: 0, boxSizing: 'border-box',
      width: size, height: size, verticalAlign: 'middle', overflow: 'hidden', borderRadius: '50%',
      border: color ? '1px solid ' + color : undefined, background: 'var(--hairline)',
    }}>
      {src && failed !== src
        ? <img src={src} alt="" loading="lazy" decoding="async" width={size} height={size}
            style={{ objectFit: 'cover', width: '100%', height: '100%',
              filter: size === 24 && src.endsWith('.svg') ? 'grayscale(1)' : undefined }} onError={() => setFailed(src)} />
        : Array.from(name.trim())[0]}
    </span>
  );
}
