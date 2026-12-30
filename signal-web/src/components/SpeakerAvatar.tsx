'use client';

import { useState } from 'react';
import { speakerAvatar } from '@/lib/avatars';
import { ts } from '@/lib/typography';

export default function SpeakerAvatar({ name, color }: { name: string; color?: string }) {
  const src = speakerAvatar(name);
  const [failed, setFailed] = useState<string>();
  return (
    <span aria-hidden style={{
      ...ts('caption', 'var(--ink)'), display: 'inline-grid', placeItems: 'center', flex: '0 0 24px',
      width: 24, height: 24, verticalAlign: 'middle', overflow: 'hidden', borderRadius: '50%',
      border: color ? '1px solid ' + color : undefined, background: 'var(--hairline)',
    }}>
      {src && failed !== src
        ? <img src={src} alt="" loading="lazy" decoding="async" width={24} height={24}
            style={{ objectFit: 'cover', width: '100%', height: '100%' }} onError={() => setFailed(src)} />
        : Array.from(name.trim())[0]}
    </span>
  );
}
