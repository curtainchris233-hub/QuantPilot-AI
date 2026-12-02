"use client";

import { AiResearchBriefView } from "@/features/research/AiResearchBriefView";

/**
 * Legacy /research entry point (permanently redirected to /predictions?view=report in next.config.mjs).
 * Kept rendering AiResearchBriefView directly for static analysis compatibility and direct component usage.
 */
export default function ResearchPage() {
  return <AiResearchBriefView />;
}
