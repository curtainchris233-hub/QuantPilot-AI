"""SQLAlchemy models for multi-broker accounts, portfolio snapshots, hard risk policy, and execution audit."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text, UniqueConstraint

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class BrokerAccount(Base):
    """Configured broker or exchange account (local paper, manual imported, OKX, Binance, Longbridge, IBKR)."""

    __tablename__ = "broker_accounts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(96), nullable=False)
    broker = Column(String(32), index=True, nullable=False)  # local_paper | manual_imported | okx | binance | longbridge | ibkr
    environment = Column(String(16), default="PAPER", nullable=False)  # PAPER | MANUAL | TESTNET | LIVE
    access_mode = Column(String(24), default="READ_ONLY", nullable=False)  # READ_ONLY | TRADE_ENABLED | MANUAL_LEDGER
    credentials_encrypted = Column(Text, nullable=True)  # Fernet ciphertext JSON
    config_json = Column(Text, nullable=True)  # Non-secret broker config (e.g. gateway_url, account_code)
    status = Column(String(24), default="ACTIVE", nullable=False)  # ACTIVE | ERROR | DISABLED
    last_sync_at = Column(DateTime, nullable=True)
    last_error = Column(String(320), nullable=True)
    is_default = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=_utcnow, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class AccountSnapshot(Base):
    """Point-in-time balance and position snapshot for each synced broker account."""

    __tablename__ = "account_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(Integer, index=True, nullable=False)
    base_currency = Column(String(16), default="USD", nullable=False)
    total_equity = Column(Float, default=0.0, nullable=False)
    available_cash = Column(Float, default=0.0, nullable=False)
    holdings_value = Column(Float, default=0.0, nullable=False)
    unrealized_pnl = Column(Float, default=0.0, nullable=False)
    balances_json = Column(Text, nullable=True)
    positions_json = Column(Text, nullable=True)
    synced_at = Column(DateTime, default=_utcnow, index=True, nullable=False)


class RiskPolicy(Base):
    """Single-row global hard risk guardrail policy and 3-tier execution mode state."""

    __tablename__ = "risk_policies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    execution_mode = Column(
        String(32),
        default="READ_ONLY_PAPER",
        nullable=False,
    )  # READ_ONLY_PAPER | SEMI_AUTO | LIVE_AUTO
    kill_switch_active = Column(Boolean, default=False, nullable=False)
    kill_switch_reason = Column(String(255), nullable=True)
    kill_switch_triggered_at = Column(DateTime, nullable=True)

    # Hard quantitative risk thresholds
    max_risk_per_trade_pct = Column(Float, default=1.5, nullable=False)  # hard cap 5.0%
    max_position_pct = Column(Float, default=20.0, nullable=False)  # max single-symbol exposure %
    max_gross_exposure_pct = Column(Float, default=95.0, nullable=False)  # max total book exposure %
    max_daily_loss_pct = Column(Float, default=4.0, nullable=False)  # daily circuit breaker
    halve_drawdown_pct = Column(Float, default=5.0, nullable=False)  # halve position size before stop-out
    max_total_drawdown_pct = Column(Float, default=10.0, nullable=False)  # peak-to-trough circuit breaker
    max_adv_pct = Column(Float, default=2.0, nullable=False)  # max % of 20d avg daily volume
    max_daily_orders = Column(Integer, default=15, nullable=False)
    pending_order_ttl_minutes = Column(Integer, default=60, nullable=False)  # SEMI_AUTO expiry TTL
    require_stop_loss = Column(Boolean, default=True, nullable=False)
    symbol_whitelist_json = Column(Text, default="[]", nullable=False)  # empty => all allowed
    live_unlocked_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class ExecutionOrder(Base):
    """Unified multi-broker order intent, risk-check audit trail, and execution status ledger."""

    __tablename__ = "execution_orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    client_order_id = Column(String(96), unique=True, index=True, nullable=False)
    broker_order_id = Column(String(128), index=True, nullable=True)
    account_id = Column(Integer, index=True, nullable=False)
    broker = Column(String(32), nullable=False)
    environment = Column(String(16), nullable=False)
    strategy_id = Column(String(64), nullable=True)
    strategy_version_id = Column(Integer, index=True, nullable=True)
    approval_id = Column(Integer, index=True, nullable=True)
    bot_id = Column(Integer, index=True, nullable=True)
    source = Column(String(32), default="MANUAL", nullable=False)  # MANUAL | TREND_PLAN | BOT
    symbol = Column(String(32), index=True, nullable=False)
    market = Column(String(24), default="us_equity", nullable=False)
    side = Column(String(16), nullable=False)  # BUY | SELL
    order_type = Column(String(16), default="LIMIT", nullable=False)  # LIMIT | MARKET
    quantity = Column(Float, nullable=False)
    limit_price = Column(Float, nullable=True)
    reference_price = Column(Float, nullable=False)
    stop_loss_price = Column(Float, nullable=True)
    take_profit_price = Column(Float, nullable=True)
    filled_qty = Column(Float, default=0.0, nullable=False)
    accounted_filled_qty = Column(Float, default=0.0, nullable=False)
    filled_avg_price = Column(Float, nullable=True)
    fee = Column(Float, default=0.0, nullable=False)
    currency = Column(String(16), default="USD", nullable=False)
    status = Column(String(32), index=True, nullable=False)
    # Status values: PENDING_CONFIRM | CONFIRMING | RISK_REJECTED | VETO_BLOCKED | LAWS_BLOCKED | SUBMITTED | PARTIALLY_FILLED | FILLED | UNKNOWN_OUTCOME | CANCEL_PENDING | CANCEL_FAILED | CANCELLED | EXPIRED | FAILED
    reject_reason = Column(String(320), nullable=True)
    close_reason = Column(String(48), nullable=True)  # HIT_T1 | HIT_T2 | STOP_LOSS | SIGNAL_EXIT | KILL_SWITCH | MANUAL_CLOSE
    risk_check_json = Column(Text, nullable=True)
    veto_json = Column(Text, nullable=True)
    laws_json = Column(Text, nullable=True)
    entry_snapshot_json = Column(Text, nullable=True)
    fx_rates_json = Column(String(255), nullable=True)
    note = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=_utcnow, index=True, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class StrategyPosition(Base):
    """Per-(account_id, strategy_id, strategy_version_id, symbol) attribution ledger.

    Prevents multiple strategies or manual orders sharing the same broker account from
    contaminating each other's holding size or cross-liquidating sibling positions.
    Version 0 is the explicit representation of an unversioned/manual order; using a
    non-null key keeps the uniqueness contract portable across SQLite and PostgreSQL.
    """

    __tablename__ = "strategy_positions"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "strategy_id",
            "strategy_version_id",
            "symbol",
            name="uq_strategy_position_acct_strat_version_sym",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(Integer, index=True, nullable=False)
    strategy_id = Column(String(64), index=True, nullable=False)
    strategy_version_id = Column(Integer, default=0, server_default="0", nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    currency = Column(String(16), default="USD", nullable=False)
    quantity = Column(Float, default=0.0, nullable=False)
    avg_entry_price = Column(Float, default=0.0, nullable=False)
    realized_pnl = Column(Float, default=0.0, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class ExecutionFill(Base):
    """Individual venue/manual execution fill ledger with per-account `(account_id, venue_fill_id)` deduplication.

    Guarantees duplicate REST/WebSocket fill callbacks or repeated CSV imports within the same
    account are strictly deduplicated while allowing distinct accounts to hold identical external
    fill IDs without colliding across books.
    """

    __tablename__ = "execution_fills"
    __table_args__ = (
        UniqueConstraint("account_id", "venue_fill_id", name="uq_execution_fill_account_venue_fill"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(Integer, index=True, nullable=False)
    account_id = Column(Integer, index=True, nullable=False)
    broker = Column(String(32), nullable=False)
    client_order_id = Column(String(96), index=True, nullable=True)
    broker_order_id = Column(String(128), index=True, nullable=True)
    venue_fill_id = Column(String(128), index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    side = Column(String(16), nullable=False)
    fill_qty = Column(Float, nullable=False)
    fill_price = Column(Float, nullable=False)
    fee = Column(Float, default=0.0, nullable=False)
    fee_currency = Column(String(16), default="USD", nullable=True)
    filled_at = Column(DateTime, default=_utcnow, nullable=False)
    raw_json = Column(Text, nullable=True)
    # S3-C1: explicit isolation marker. NULL = valid fill; non-NULL = orphan (never counted).
    orphan_reason = Column(String(64), nullable=True, index=True)
    created_at = Column(DateTime, default=_utcnow, nullable=False)


class ManualLedgerEvent(Base):
    """Manual / CSV cashflow & corporate action ledger (DEPOSIT, WITHDRAW, DIVIDEND, INTEREST, FEE, SPLIT).

    Strictly deduplicated per `(account_id, external_event_id)` so repeated imports leave cash,
    position quantities, and TWR (excluding external cashflows) 100% invariant.
    """

    __tablename__ = "manual_ledger_events"
    __table_args__ = (
        UniqueConstraint("account_id", "external_event_id", name="uq_manual_ledger_event_account_ext_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(Integer, index=True, nullable=False)
    external_event_id = Column(String(128), index=True, nullable=False)
    event_type = Column(String(24), index=True, nullable=False)  # DEPOSIT | WITHDRAW | DIVIDEND | INTEREST | FEE | SPLIT
    symbol = Column(String(32), index=True, nullable=True)
    currency = Column(String(16), default="USD", nullable=False)
    amount = Column(Float, default=0.0, nullable=False)
    split_ratio = Column(Float, nullable=True)
    event_time_utc = Column(DateTime, default=_utcnow, index=True, nullable=False)
    note = Column(String(320), nullable=True)
    raw_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utcnow, nullable=False)


class TradeJournalNote(Base):
    """Editable post-trade review annotations decoupled from immutable execution judgments."""

    __tablename__ = "trade_journal_notes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(Integer, unique=True, index=True, nullable=False)
    reason_note = Column(Text, nullable=True)
    deviation_note = Column(Text, nullable=True)
    next_rule_to_test = Column(Text, nullable=True)
    tags_json = Column(Text, default="[]", nullable=False)
    created_at = Column(DateTime, default=_utcnow, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class ExecutorLease(Base):
    """Database-backed single-executor lease with monotonic fencing token (v4.5 T01 / F22)."""

    __tablename__ = "executor_leases"

    lease_key = Column(String(96), primary_key=True, index=True)
    owner_id = Column(String(128), nullable=False, default="")
    fencing_token = Column(Integer, default=0, nullable=False)
    acquired_at = Column(DateTime, default=_utcnow, nullable=False)
    heartbeat_at = Column(DateTime, default=_utcnow, nullable=False)
    expires_at = Column(DateTime, default=lambda: datetime(1970, 1, 1, 0, 0, 0), nullable=False)

