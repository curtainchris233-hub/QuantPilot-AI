import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AppShell } from "@/components/AppShell";
import { ReplayBarrierProvider } from "@/lib/ReplayBarrierContext";
import { RouterProvider, useRouter } from "@/lib/router";
import { WorkbenchProvider } from "@/lib/workbenchContext";
import { MarketPage } from "@/pages/MarketPage";
import { PortfolioPage } from "@/pages/PortfolioPage";
import { ResearchPage } from "@/pages/ResearchPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { StrategyPage } from "@/pages/StrategyPage";
import { TodayPage } from "@/pages/TodayPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: false,
      staleTime: 15_000,
    },
  },
});

const ActiveWorkspaceView: React.FC = () => {
  const { route } = useRouter();
  switch (route.workspace) {
    case "today":
      return <TodayPage />;
    case "research":
      return <ResearchPage />;
    case "strategy":
      return <StrategyPage />;
    case "market":
      return <MarketPage />;
    case "portfolio":
      return <PortfolioPage />;
    case "settings":
      return <SettingsPage />;
    default:
      return <TodayPage />;
  }
};

export const App: React.FC = () => {
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider>
        <ReplayBarrierProvider>
          <WorkbenchProvider>
            <AppShell>
              <ActiveWorkspaceView />
            </AppShell>
          </WorkbenchProvider>
        </ReplayBarrierProvider>
      </RouterProvider>
    </QueryClientProvider>
  );
};

export default App;
