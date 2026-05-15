"use client";

import { useEffect, useState } from "react";
import { useRouter, useParams } from "next/navigation";
import { ArrowLeft, LoaderCircle } from "lucide-react";

import { SignalDetailView } from "@/components/signal-detail-view";
import { api } from "@/lib/api";
import { SignalDetail } from "@/lib/types";

export default function SignalDetailPage() {
  const router = useRouter();
  const params = useParams();
  const id = params.id as string;
  const [signal, setSignal] = useState<SignalDetail | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    api.getSignalDetail(id).then(setSignal).catch(() => setError(true));
  }, [id]);

  if (error) {
    return (
      <div className="space-y-4">
        <button
          type="button"
          onClick={() => router.back()}
          className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-white transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Back</span>
        </button>
        <div className="py-12 text-center text-sm text-muted">Signal not found.</div>
      </div>
    );
  }

  if (!signal) {
    return (
      <div className="flex items-center justify-center py-20">
        <LoaderCircle className="h-5 w-5 animate-spin text-muted" />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => router.back()}
          className="inline-flex items-center gap-1.5 rounded-card px-2.5 py-1.5 text-sm text-muted hover:text-white hover:bg-panel-hover transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Back</span>
        </button>
        <div className="h-4 w-px bg-line" />
        <div>
          <span className="text-2xs font-medium uppercase tracking-wider text-accent">{signal.symbol}</span>
          <span className="ml-2 text-2xs text-muted">{signal.strategy}</span>
        </div>
      </div>

      <SignalDetailView initialSignal={signal} />
    </div>
  );
}
