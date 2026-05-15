import { StrategyLabClient } from "@/components/strategy-lab-client";
import { api } from "@/lib/api";

export default async function StrategyLabPage() {
  const [strategies, schedule] = await Promise.all([
    api.getStrategies(),
    api.getSystemSchedule(),
  ]);

  return <StrategyLabClient initialStrategies={strategies} schedule={schedule} />;
}
