'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function JudgeRefresh() {
  const router = useRouter();

  useEffect(() => {
    const id = setInterval(() => router.refresh(), 120_000);
    return () => clearInterval(id);
  }, [router]);

  return null;
}
