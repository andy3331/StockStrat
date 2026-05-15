import { notFound } from "next/navigation";

import { StrategyDetailPanel } from "@/components/strategy-detail-panel";
import { api } from "@/lib/api";

export default async function StrategyDetailPage({
  params,
}: {
  params: { id: string };
}) {
  const { id } = params;

  try {
    const strategy = await api.getStrategyDetail(id);
    return <StrategyDetailPanel initialStrategy={strategy} />;
  } catch {
    notFound();
  }
}
