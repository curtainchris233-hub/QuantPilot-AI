/**
 * 评分档位唯一口径（Single Source of Truth）。
 *
 * 历史问题：同一个 0–100 分在四个页面被判成四种结果 —— 38 分在个股页是
 * caution、选股页是 neutral、工作台是 negative、研究页是 weak。用户看到的
 * "好/差"取决于页面，而不是分数本身。
 *
 * 现在只有这一张阈值表。任何页面想把分数变成颜色/文案，必须调用本模块，
 * 不允许在业务文件里再写 >=70 / >=80 / >=68 之类的分界。
 *
 * 阈值语义（越高越好，风险类由调用方先翻转）：
 *   strong  ≥ 75  证据充分、方向明确
 *   healthy ≥ 55  方向偏正面，但未到强势
 *   neutral ≥ 40  中性/分歧
 *   weak    < 40  明显偏弱或数据不足
 */

export type ScoreBand = "strong" | "healthy" | "neutral" | "weak";

export type ScoreTone = "positive" | "negative" | "caution" | "accent" | "neutral";

/** 唯一边界表：改这里等于全站改口径。 */
export const SCORE_BAND_THRESHOLDS = {
  strong: 75,
  healthy: 55,
  neutral: 40,
} as const;

/** 评分 → 档位；缺失必须是 null，不能默认成任何一档。 */
export function scoreBandOf(score: number | null | undefined): ScoreBand | null {
  if (typeof score !== "number" || !Number.isFinite(score)) return null;
  if (score >= SCORE_BAND_THRESHOLDS.strong) return "strong";
  if (score >= SCORE_BAND_THRESHOLDS.healthy) return "healthy";
  if (score >= SCORE_BAND_THRESHOLDS.neutral) return "neutral";
  return "weak";
}

/** 风险类分数越低越安全：先翻转成"越高越好"再判档。 */
export function scoreBandOfRisk(riskScore: number | null | undefined): ScoreBand | null {
  if (typeof riskScore !== "number" || !Number.isFinite(riskScore)) return null;
  return scoreBandOf(100 - riskScore);
}

export const SCORE_BAND_LABEL_ZH: Record<ScoreBand, string> = {
  strong: "强",
  healthy: "较好",
  neutral: "中性",
  weak: "偏弱",
};

export function scoreBandTone(band: ScoreBand | null): ScoreTone {
  switch (band) {
    case "strong":
      return "positive";
    case "healthy":
      return "accent";
    case "neutral":
      return "neutral";
    case "weak":
      return "caution";
    default:
      return "neutral";
  }
}

/** 直接给分数配语义色（tone 版）。 */
export function scoreToneOf(score: number | null | undefined): ScoreTone {
  return scoreBandTone(scoreBandOf(score));
}
