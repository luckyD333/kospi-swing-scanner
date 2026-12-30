'use client';

import dynamic from 'next/dynamic';
import { useEffect, useState } from 'react';

const AboutOverlay = dynamic(() => import('./AboutOverlay'), { ssr: false });

export default function LazyAboutOverlay(props: { open: boolean; onClose: () => void }) {
  // 처음 열 때만 로드하고 이후에는 닫기 애니메이션을 위해 유지한다.
  const [opened, setOpened] = useState(false);
  useEffect(() => {
    if (props.open) setOpened(true);
  }, [props.open]);
  return opened || props.open ? <AboutOverlay {...props} /> : null;
}
