import React from "react";
import { SegmentedControl } from "@/components/SegmentedControl";
import type { PortfolioSubTab } from "@/lib/router";
import { OpportunitiesTab } from "./portfolio/OpportunitiesTab";
import { PortfolioBooks } from "./portfolio/PortfolioBooks";
import { AllocationPanel } from "./portfolio/AllocationPanel";
import { JournalTab } from "./portfolio/JournalTab";
import { CsvImportDialog } from "./portfolio/CsvImportDialog";
import { HypothesisDialog } from "./portfolio/HypothesisDialog";
import { usePortfolio } from "./portfolio/usePortfolio";
import "./hero2.css";

export {
  ALLOCATION_METHOD_OPTIONS,
  formatCurrencyValue,
  formatAttributionZh,
  type SectorConcentrationRow,
  computeSectorConcentration,
  formatA09StageMeta,
  formatA09ProximityLabel,
  formatScorecardWinRate,
  buildResearchPlanLinkQuery,
} from "./portfolio/portfolioModel";

export const PortfolioPage: React.FC = () => {
  const {
    activeTab,
    openWorkspace,
    booksQuery,
    csvModalOpen,
    hypModalOpen,
    opportunities,
    books,
    allocation,
    journal,
    csv,
    hypothesis,
  } = usePortfolio();

  return (
    <section className="ws-view-active" aria-label="机会与复盘">
      <div className="editorial-wrap-wide">
        <div className="masthead">
          <div>
            <h1 className="masthead-h1">机会与复盘</h1>
            <p className="masthead-sub">
              <span>客观信号台账 · 物理隔离三账本（严禁跨账本加总）· 实盘下单永久锁闭</span>
              {booksQuery.data?.fromCache ? <span className="cache-banner">离线缓存</span> : null}
            </p>
          </div>
          <SegmentedControl<PortfolioSubTab>
            ariaLabel="机会与复盘子视图"
            value={activeTab}
            onChange={(nextTab) => openWorkspace("portfolio", { portfolioTab: nextTab })}
            options={[
              { value: "opportunities", label: "机会与记分卡" },
              { value: "books", label: "三账本组合" },
              { value: "journal", label: "复盘与假设" },
            ]}
          />
        </div>

        {activeTab === "opportunities" ? <OpportunitiesTab {...opportunities} /> : null}
        {activeTab === "books" ? (
          <>
            <PortfolioBooks {...books} />
            <AllocationPanel {...allocation} />
          </>
        ) : null}
        {activeTab === "journal" ? <JournalTab {...journal} /> : null}
      </div>

      {csvModalOpen ? <CsvImportDialog {...csv} /> : null}
      {hypModalOpen ? <HypothesisDialog {...hypothesis} /> : null}
    </section>
  );
};

export default PortfolioPage;
