"use client";

import { useEffect, useMemo, useState } from "react";

export function LocalTimeText({
  iso,
  options,
  fallback = "",
  className,
  titleOptions,
}: {
  iso: string;
  options?: Intl.DateTimeFormatOptions;
  fallback?: string;
  className?: string;
  titleOptions?: Intl.DateTimeFormatOptions;
}) {
  const [formatted, setFormatted] = useState<string | null>(null);
  const [title, setTitle] = useState<string | null>(null);
  const optionsKey = useMemo(() => JSON.stringify(options ?? {}), [options]);
  const titleOptionsKey = useMemo(() => JSON.stringify(titleOptions ?? {}), [titleOptions]);

  useEffect(() => {
    const value = new Date(iso);
    setFormatted(new Intl.DateTimeFormat(undefined, options).format(value));
  }, [iso, options, optionsKey]);

  useEffect(() => {
    if (!titleOptions) {
      setTitle(null);
      return;
    }

    const value = new Date(iso);
    setTitle(new Intl.DateTimeFormat(undefined, titleOptions).format(value));
  }, [iso, titleOptions, titleOptionsKey]);

  return (
    <span className={className} suppressHydrationWarning title={title ?? undefined}>
      {formatted ?? fallback}
    </span>
  );
}
