import { expect, test, type Response } from "@playwright/test";

test.describe("QP-023 real local strategy instance identity", () => {
  test.skip(
    process.env.QP023_LIVE_E2E !== "1",
    "Set QP023_LIVE_E2E=1 when a real local backend is seeded with 16 same-name deployments.",
  );

  test("shows all 16 same-name instances once with stable deployment/version identity", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("qp.quickStartDismissed", "1");
      window.localStorage.setItem("qp.sidebarCollapsed", "0");
      window.localStorage.setItem("qp.theme", "light");
      window.localStorage.setItem("qp.privacyMask", "0");
    });

    const statusResponses: Response[] = [];
    page.on("response", (response) => {
      if (
        new URL(response.url()).pathname === "/api/engine/autopilot/status" &&
        response.request().method() === "GET"
      ) {
        statusResponses.push(response);
      }
    });
    await page.goto("/trading", { waitUntil: "domcontentloaded" });
    const runningCard = page.getByRole("region", { name: "运行中策略" });
    await expect(runningCard).toBeVisible({ timeout: 30_000 });
    await expect(runningCard).toContainText("共 16 套可统计账本");
    await expect.poll(() => statusResponses.length, { timeout: 10_000 }).toBeGreaterThan(0);
    const statusResponse = statusResponses[statusResponses.length - 1];
    expect(statusResponse.ok()).toBe(true);
    const statusBody = (await statusResponse.json()) as {
      fleet_count: number;
      deployments: Array<{ id: number; version_id: number; name_zh: string }>;
    };
    expect(statusBody.fleet_count).toBe(16);
    expect(statusBody.deployments).toHaveLength(16);
    expect(new Set(statusBody.deployments.map((item) => item.id)).size).toBe(16);
    expect(new Set(statusBody.deployments.map((item) => item.version_id)).size).toBe(16);
    expect(new Set(statusBody.deployments.map((item) => item.name_zh))).toEqual(
      new Set(["同名策略"]),
    );

    const expectedLabels = statusBody.deployments
      .map((item) => `实例 D${item.id} · 版本 V${item.version_id}`)
      .sort();

    const firstRows = runningCard.locator("tbody tr");
    await expect(firstRows).toHaveCount(4);
    const firstLabels = await runningCard
      .locator("[data-strategy-instance]")
      .evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-strategy-instance")));
    expect(firstLabels).toHaveLength(4);
    expect(new Set(firstLabels).size).toBe(4);

    await runningCard.getByRole("button", { name: /全部 16 套/ }).click();
    const detailCard = page.getByRole("region", { name: "模拟持仓与成交" });
    await expect(detailCard.getByRole("tab", { name: "策略排行" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const instanceLabels = detailCard.locator(
      'tbody [data-strategy-instance]',
    );
    await expect(instanceLabels).toHaveCount(16, { timeout: 30_000 });
    const allLabels = await instanceLabels.evaluateAll((nodes) =>
      nodes.map((node) => node.getAttribute("data-strategy-instance")),
    );
    expect(new Set(allLabels).size).toBe(16);
    expect(allLabels.sort()).toEqual(expectedLabels);
    await expect(detailCard).toContainText("展示 16 个唯一实例");
  });
});
