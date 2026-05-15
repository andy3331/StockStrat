import { BacktestWorkbench } from "@/components/backtest-workbench";
import { api } from "@/lib/api";

export default async function BacktestPage() {
  const strategies = await api.getStrategies();

  return <BacktestWorkbench strategies={strategies} />;
}
