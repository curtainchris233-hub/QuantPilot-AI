import type { Route } from "@playwright/test";

export function mockAutopilot(route: Route, path: string): Promise<void> | undefined {
  if (path.endsWith("/api/engine/autopilot/status")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        autopilot_enabled: true,
        default_execution_mode: "VIRTUAL_PAPER",
        live_trading_locked: true,
        live_trading_note_zh: "当前默认自动影子盘模拟运行，真实资金券商通道默认锁定。",
        fleet_count: 3,
        running_count: 3,
        paused_count: 0,
        guardian_alert_count: 0,
        total_initial_capital: 300000,
        total_equity: 312450,
        total_pnl: 12450,
        total_return_pct: 4.15,
        worst_drawdown_pct: 3.2,
        total_virtual_trades: 9,
        active_opportunities_count: 2,
        latest_watermark_date: "2026-10-28",
        last_evaluated_at: "2026-11-28T12:00:00Z",
        posterior_stats: { evaluated_5d_count: 4, win_rate_5d_pct: 75.0, avg_ret_5d_pct: 2.8 },
        email_status: {
          provider: "resend",
          configured: true,
          ready_to_send: true,
          resend_priority: true,
          priority_label_zh: "Resend API 优先已就绪",
          sender_masked: "on***g@resend.dev",
          using_default_resend_from: true,
          sandbox_sender: true,
          sandbox_note_zh: "当前使用 Resend 默认发件人 onboarding@resend.dev。",
          recipients_masked: ["tr***r@example.com"],
          recipient_count: 1,
          status_plain_zh: "Resend 交易机会提醒已就绪（有新信号时自动直发邮箱）",
        },
        headline_plain_zh:
          "自动影子盘已运行 3/3 套策略，虚拟总资产 $312,450（累计模拟收益 +4.15%，最大回撤 -3.2%），实盘资金通道保持安全锁定。",
        deployments: [
          {
            id: 1,
            name_zh: "美股龙头趋势回踩轮动（自动影子盘）",
            version_id: 1,
            version_tag: "v1.0-shadow",
            version_verdict: "PASS",
            mode: "VIRTUAL_PAPER",
            classification: "FORMAL",
            universe_ref: "pool:US",
            benchmark_symbol: "QQQ",
            timeframe: "1d",
            initial_capital: 100000,
            cash: 25000,
            current_equity: 106200,
            total_return_pct: 6.2,
            peak_equity: 107000,
            max_drawdown_pct: 1.9,
            max_allowed_dd_pct: 15,
            realistic_costs: true,
            status: "RUNNING",
            guardian_state: "HEALTHY",
            total_evaluations: 15,
            total_signals: 4,
            total_virtual_trades: 4,
          },
        ],
        recent_signals: [
          {
            id: 1,
            signal_uid: "sig_9f8e7d6c5b4a",
            deployment_id: 1,
            version_id: 1,
            version_tag: "v1.0-shadow",
            strategy_name_zh: "美股龙头趋势回踩轮动（自动影子盘）",
            classification: "FORMAL",
            symbol: "NVDA",
            symbol_name: "NVDA",
            market: "US",
            timeframe: "1d",
            bar_date: "2026-10-28",
            valid_until_date: "2026-11-04",
            action: "ENTRY",
            prev_weight_pct: 0,
            target_weight_pct: 20,
            reference_price: 144.1,
            price_kind: "CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
            invalidation_price: 136.5,
            data_quality: "VERIFIED",
            opportunity_status: "ACTIVE",
            execution_status: "VIRTUAL_FILLED",
            delivery_status: "SENT",
            outcome_status: "PARTIAL",
            reason_zh: "收盘站稳 50 日均线且 20 日动量/低波综合排名前列",
            detail_5part: {},
          },
        ],
        recent_orders: [],
      }),
    });
  }

  if (path.endsWith("/api/engine/autopilot/run")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        deployments_scanned: 3,
        total_processed_bars: 5,
        total_new_signals: 2,
        total_filled_orders: 2,
        per_deployment: [],
        errors: [],
        email_delivery: {
          attempted: true,
          ok: true,
          status: "SENT",
          provider: "resend",
          message_plain_zh: "已通过 resend 成功发送 2 条交易机会提醒邮件！",
        },
        summary_plain_zh: "自动影子盘推演完成：扫描 3 套策略，新增交易机会 2 条，模拟成交 2 笔。",
        status: {
          autopilot_enabled: true,
          default_execution_mode: "VIRTUAL_PAPER",
          live_trading_locked: true,
          live_trading_note_zh: "实盘资金通道保持安全锁定。",
          fleet_count: 3,
          running_count: 3,
          paused_count: 0,
          guardian_alert_count: 0,
          total_initial_capital: 300000,
          total_equity: 313800,
          total_pnl: 13800,
          total_return_pct: 4.6,
          worst_drawdown_pct: 3.2,
          total_virtual_trades: 11,
          active_opportunities_count: 3,
          latest_watermark_date: "2026-10-29",
          posterior_stats: { evaluated_5d_count: 4, win_rate_5d_pct: 75.0 },
          email_status: {
            provider: "resend",
            configured: true,
            ready_to_send: true,
            resend_priority: true,
            recipients_masked: ["tr***r@example.com"],
            recipient_count: 1,
            status_plain_zh: "Resend 交易机会提醒已就绪",
          },
          headline_plain_zh: "自动影子盘已更新至 2026-10-29，虚拟总资产 $313,800（+4.60%）。",
          deployments: [],
          recent_signals: [],
          recent_orders: [],
        },
      }),
    });
  }

  if (path.endsWith("/api/engine/autopilot/test-email")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        status: "SENT",
        delivery_stage: "PROVIDER_ACCEPTED",
        provider: "resend",
        message_id: "re_e2e_test_001",
        recipients_masked: ["tr***r@example.com"],
        message_plain_zh: "测试交易机会邮件已通过 resend 发出，请检查收件箱。",
      }),
    });
  }

  if (path.endsWith("/engine/autopilot/email-vault")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        configured: true,
        ready_to_send: true,
        key_source: "DB_ENCRYPTED",
        env_key_locked: false,
        env_recipient_locked: false,
        requires_email_verification_to_modify: true,
        recipients_masked: ["tr***r@example.com"],
        recipient_count: 1,
        custom_sender_configured: false,
        updated_at: "2026-11-28T12:00:00Z",
        test_email_result: {
          ok: true,
          status: "SENT",
          provider: "resend",
          recipients_masked: ["tr***r@example.com"],
          message_plain_zh: "测试交易机会邮件已通过 resend 发出。",
        },
        message_plain_zh: "邮件发送密钥与收件邮箱已加密安全保存至数据库（仅写入不回显），交易机会邮件提醒已立即生效！ 测试机会提醒邮件已同步发送！",
      }),
    });
  }

  if (path.endsWith("/engine/autopilot/cron-tick")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        mode: "if_stale",
        skipped_fresh: true,
        age_minutes: 12.5,
        summary_plain_zh: "自动影子盘距上次推演仅 13 分钟，无需重复补跑。",
      }),
    });
  }

  if (path.endsWith("/engine/autopilot/daily-brief")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        available: true,
        cache_hit: true,
        date_bjt: "2026-11-28",
        generated_at: "2026-11-28T00:05:00Z",
        stance: "OFFENSIVE",
        stance_label_zh: "多头顺势 · 聚焦共振龙头",
        action_guide_zh: "多套健康影子盘共振看多核心算力标的，严格按次日开盘价与 ATR 止损红线执行模拟跟踪。",
        fleet_summary: {
          fleet_count: 5,
          running_count: 5,
          total_equity_usd: 518400,
          total_equity_cny: 3732480,
          total_return_pct: 3.68,
          worst_drawdown_pct: 2.4,
          total_virtual_trades: 14,
        },
        consensus_picks: [
          {
            symbol: "NVDA",
            market: "US",
            strategies_count: 2,
            strategy_names_zh: ["美股龙头趋势回踩轮动", "AI算力半导体先锋"],
            conviction_score: 88.5,
            avg_target_weight_pct: 22.0,
            latest_price: 144.1,
            invalidation_price: 136.5,
            status_label_zh: "多策略共振看多",
            actions: ["ENTRY"],
            plain_summary_zh: "同时被 2 套健康影子盘选中。",
          },
        ],
        top_opportunities: [],
        risk_exits: [],
        markdown: "## 今日实战定调\n\n- **50/30/20 全天候影子舰队**运行正常，重点跟踪 **NVDA**（止损参考 $136.50）。",
        email_html: "<html><body><h2>QuantPilot 08:00 实战早报</h2></body></html>",
        email_delivery: {
          attempted: true,
          ok: true,
          status: "SENT",
          provider: "resend",
          message_plain_zh: "今日实战早晚报已通过 resend 发送至收件箱！",
        },
      }),
    });
  }

  if (path.includes("/engine/autopilot/monitor-feed")) {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        available: true,
        generated_at: "2026-11-28T12:00:00Z",
        active_counts: { L1: 0, L2: 1, L3: 1 },
        total_count: 2,
        email_channel: {
          configured: true,
          provider: "resend",
          priority_label_zh: "Resend API 优先已就绪",
          recipients_masked: ["tr***r@example.com"],
        },
        headline_plain_zh: "实时巡检共跟踪到 L1 风控离场 0 条 · L2 影子调仓机会 1 条 · L3 量价异动观察 1 条。",
        items: [
          {
            event_id: "sig_9f8e7d6c5b4a",
            symbol: "NVDA",
            market: "US",
            level: "L2",
            direction: "LONG",
            category_zh: "自动影子盘实战信号",
            strategy_name_zh: "美股龙头趋势回踩轮动",
            title_zh: "NVDA 新开仓买入（美股龙头趋势回踩轮动）",
            trigger_price: 144.1,
            stop_loss: 136.5,
            target_weight_pct: 20,
            reason_zh: "收盘站稳 50 日均线且截面动量排名前列。",
            delivery_status: "SENT",
            bar_date: "2026-10-28",
            is_formal_signal: true,
          },
        ],
      }),
    });
  }
}
