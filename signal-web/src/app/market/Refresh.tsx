'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function Refresh() {
  const router = useRouter();
  useEffect(() => {
    document.querySelector('main nav [aria-current="date"]')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
    const timer = setInterval(() => router.refresh(), 120_000);
    return () => clearInterval(timer);
  }, [router]);
  return null;
}
