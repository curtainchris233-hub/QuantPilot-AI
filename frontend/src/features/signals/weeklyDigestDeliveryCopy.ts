export type WeeklyDigestDispatchSummary = {
  sent_count: number;
  provider_accepted_count?: number;
  delivered_count?: number;
  deduped_count: number;
  skipped_count: number;
  failed_count: number;
};

export type WeeklyDigestDeliveryCopy = {
  tone: "success" | "info" | "warn" | "danger";
  title: string;
  description: string;
};

export function describeWeeklyDigestPush(
  periodKey: string,
  dispatch: WeeklyDigestDispatchSummary,
): WeeklyDigestDeliveryCopy {
  const deliveredCount = dispatch.delivered_count ?? 0;
  const acceptedCount =
    dispatch.provider_accepted_count ??
    Math.max(0, dispatch.sent_count - deliveredCount);

  if (deliveredCount > 0) {
    return {
      tone: "success",
      title: `周报 ${periodKey} 已确认送达 ${deliveredCount} 个通道`,
      description:
        acceptedCount > 0
          ? `另有 ${acceptedCount} 个通道仅获服务商受理，尚未收到最终送达回执。`
          : `去重跳过 ${dispatch.deduped_count} 个 · 未配置跳过 ${dispatch.skipped_count} 个`,
    };
  }
  if (acceptedCount > 0) {
    return {
      tone: "warn",
      title: `周报 ${periodKey} 已由服务商受理 ${acceptedCount} 个通道，尚未确认送达`,
      description: `受理不等于送达；失败 ${dispatch.failed_count} 个 · 去重 ${dispatch.deduped_count} 个 · 未配置 ${dispatch.skipped_count} 个`,
    };
  }
  if (dispatch.deduped_count > 0) {
    return {
      tone: "info",
      title: `本周周报 ${periodKey} 已被幂等拦截 ${dispatch.deduped_count} 个通道`,
      description: "AlertLedger 保证同一自然周不重复打扰。",
    };
  }
  return {
    tone: dispatch.failed_count > 0 ? "danger" : "warn",
    title: `周报 ${periodKey} 未确认送达`,
    description: `失败 ${dispatch.failed_count} 个 · 未配置 ${dispatch.skipped_count} 个；受理和去重都不会被显示为送达。`,
  };
}
