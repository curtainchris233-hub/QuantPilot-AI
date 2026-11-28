import type { Event } from "electron";
import type { ActiveLocalJobSummary, StopChildrenReport } from "./sidecarManager";

export interface LifecycleDependencies {
  readonly listActiveLocalJobs: () => Promise<ActiveLocalJobSummary[]>;
  readonly cancelActiveLocalJobs: (jobIds: readonly string[]) => Promise<number>;
  readonly abortPendingRequests: () => void;
  readonly persistWindowState: () => void;
  readonly stopAllChildren: () => Promise<StopChildrenReport>;
  readonly confirmQuitWithActiveJobs: (jobs: readonly ActiveLocalJobSummary[]) => Promise<boolean>;
  readonly completeQuit: () => void;
}

export interface BeforeQuitOutcome {
  readonly action: "allowed" | "cancelled_by_user" | "shutdown_completed" | "already_shutting_down";
  readonly activeJobsCount: number;
  readonly cancelledJobsCount: number;
  readonly report?: StopChildrenReport;
}

/**
 * Coordinates clean desktop shutdown:
 * 1. Checks for active RUNNING/QUEUED local research jobs and warns the user cleanly.
 * 2. Cancels confirmed in-flight local jobs, aborts pending network streams, saves window state.
 * 3. Reaps Next standalone and Python sidecar children (0 orphans) without touching cloud workers.
 */
export class DesktopLifecycleController {
  private readonly deps: LifecycleDependencies;
  private isShuttingDown: boolean = false;
  private readyToQuit: boolean = false;

  constructor(deps: LifecycleDependencies) {
    this.deps = deps;
  }

  isShutdownComplete(): boolean {
    return this.readyToQuit;
  }

  async handleBeforeQuit(event: Pick<Event, "preventDefault">): Promise<BeforeQuitOutcome> {
    if (this.readyToQuit) {
      return { action: "allowed", activeJobsCount: 0, cancelledJobsCount: 0 };
    }

    event.preventDefault();

    if (this.isShuttingDown) {
      return { action: "already_shutting_down", activeJobsCount: 0, cancelledJobsCount: 0 };
    }

    this.isShuttingDown = true;
    try {
      const activeJobs = await this.deps.listActiveLocalJobs().catch(() => [] as ActiveLocalJobSummary[]);
      if (activeJobs.length > 0) {
        const shouldProceed = await this.deps.confirmQuitWithActiveJobs(activeJobs);
        if (!shouldProceed) {
          this.isShuttingDown = false;
          return {
            action: "cancelled_by_user",
            activeJobsCount: activeJobs.length,
            cancelledJobsCount: 0,
          };
        }
      }

      const cancelledJobsCount =
        activeJobs.length > 0
          ? await this.deps.cancelActiveLocalJobs(activeJobs.map((j) => j.job_id)).catch(() => 0)
          : 0;

      try {
        this.deps.persistWindowState();
      } catch {
        // Persist errors must never block clean child reaping
      }

      this.deps.abortPendingRequests();
      const report = await this.deps.stopAllChildren();
      this.readyToQuit = true;
      this.deps.completeQuit();

      return {
        action: "shutdown_completed",
        activeJobsCount: activeJobs.length,
        cancelledJobsCount,
        report,
      };
    } catch {
      await this.deps.stopAllChildren().catch(() => undefined);
      this.readyToQuit = true;
      this.deps.completeQuit();
      return {
        action: "shutdown_completed",
        activeJobsCount: 0,
        cancelledJobsCount: 0,
      };
    }
  }

  async handleSignalShutdown(): Promise<StopChildrenReport> {
    if (this.readyToQuit) {
      return { nextStopped: true, pythonStopped: true, forcedKillCount: 0 };
    }
    this.isShuttingDown = true;
    try {
      this.deps.persistWindowState();
    } catch {
      // Ignore state write failures on OS signal
    }
    this.deps.abortPendingRequests();
    const report = await this.deps.stopAllChildren();
    this.readyToQuit = true;
    return report;
  }
}
