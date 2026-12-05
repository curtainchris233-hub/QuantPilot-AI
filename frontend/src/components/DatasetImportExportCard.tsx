"use client";

import { useRef, useState } from "react";
import { Database, Download, FileSpreadsheet, ShieldAlert, Upload } from "lucide-react";
import {
  ApiError,
  exportMarketDataset,
  importMarketDataset,
  type DatasetImportResponse,
} from "@/lib/api";
import { Badge, Button, Card, CardHeader, Notice, Pill } from "@/components/ui";
import { useToast } from "@/components/motion";

export function DatasetImportExportCard({ canMutate = true }: { canMutate?: boolean }) {
  const { toast } = useToast();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [symbol, setSymbol] = useState("NVDA");
  const [interval, setIntervalVal] = useState("1d");
  const [adjustment, setAdjustment] = useState("raw");
  const [exportFormat, setExportFormat] = useState<"csv" | "parquet">("csv");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [lastImport, setLastImport] = useState<DatasetImportResponse | null>(null);
  const [importError, setImportError] = useState<string | null>(null);

  const handleImport = async () => {
    if (!selectedFile) {
      toast({ tone: "warn", title: "请先选择 CSV 或 Parquet 数据文件" });
      return;
    }
    setImporting(true);
    setImportError(null);
    try {
      const fmt: "csv" | "parquet" = selectedFile.name.toLowerCase().endsWith(".parquet")
        ? "parquet"
        : "csv";
      const res = await importMarketDataset({
        symbol,
        file: selectedFile,
        format: fmt,
        interval,
        adjustment,
      });
      setLastImport(res);
      toast({
        tone: "success",
        title: `已导入 ${res.symbol}（共 ${res.row_count} 行数据）`,
        description: "已自动归档到你的本地研究目录，只供你自己回测研究，不会混进正式买卖信号。",
      });
    } catch (err) {
      const apiErr = err as ApiError;
      setImportError(`${apiErr.message}${apiErr.code ? `（${apiErr.code}）` : ""}`);
      toast({
        tone: "danger",
        title: "表格格式检查未通过",
        description: apiErr.message,
      });
    } finally {
      setImporting(false);
    }
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      const res = await exportMarketDataset({
        symbol,
        interval,
        adjustment,
        source_id: "USER_IMPORTED",
        format: exportFormat,
      });
      const url = URL.createObjectURL(res.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast({
        tone: "success",
        title: `已导出 ${res.filename}`,
        description: `已无损导出为 ${exportFormat.toUpperCase()} 格式文件。`,
      });
    } catch (err) {
      const apiErr = err as ApiError;
      toast({
        tone: "danger",
        title: "导出失败",
        description: apiErr.message,
      });
    } finally {
      setExporting(false);
    }
  };

  return (
    <Card>
      <CardHeader
        title={
          <span className="flex flex-wrap items-center gap-2 text-body">
            <FileSpreadsheet className="h-4 w-4 text-accent" aria-hidden />
            <span>导入或导出你自己的行情表格（CSV / Parquet）</span>
            <Pill tone="caution">仅自己研究用 · 不发交易信号</Pill>
          </span>
        }
        description="上传后会自动检查日期、开高低收价格和成交量是否完整无误。为了保护实盘安全，自己上传的数据只用来做本地回测，不会混进正式买卖信号里。"
      />

      <div className="space-y-3 border-t border-line p-4 text-micro">
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block space-y-1">
            <span className="text-nano font-medium text-muted">标的代码</span>
            <input
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              placeholder="NVDA / 0700.HK / BTC-USDT"
              className="num w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-nano font-medium text-muted">周期</span>
            <select
              value={interval}
              onChange={(e) => setIntervalVal(e.target.value)}
              className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
            >
              <option value="1d">日线 (1d)</option>
              <option value="4h">4 小时 (4h)</option>
              <option value="1h">1 小时 (1h)</option>
            </select>
          </label>
          <label className="block space-y-1">
            <span className="text-nano font-medium text-muted">复权口径</span>
            <select
              value={adjustment}
              onChange={(e) => setAdjustment(e.target.value)}
              className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
            >
              <option value="raw">不复权 (raw)</option>
              <option value="qfq">前复权 (qfq)</option>
              <option value="hfq">后复权 (hfq)</option>
            </select>
          </label>
          <label className="block space-y-1">
            <span className="text-nano font-medium text-muted">导出格式</span>
            <select
              value={exportFormat}
              onChange={(e) => setExportFormat(e.target.value as "csv" | "parquet")}
              className="w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-micro text-ink"
            >
              <option value="csv">UTF-8 CSV (.csv)</option>
              <option value="parquet">Float64 Parquet (.parquet)</option>
            </select>
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 rounded-subcard border border-line bg-panelAlt/70 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="dataset-import-file" className="sr-only">
              选择要导入的行情数据文件（CSV 或 Parquet）
            </label>
            <input
              id="dataset-import-file"
              ref={fileInputRef}
              type="file"
              accept=".csv,.parquet,.pq"
              aria-describedby={selectedFile ? undefined : "dataset-import-file-hint"}
              onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
              className="text-nano text-inkSoft file:mr-2 file:rounded-pill file:border file:border-line file:bg-panelSolid file:px-2.5 file:py-1 file:text-nano file:font-medium file:text-ink"
            />
            {selectedFile ? (
              <Badge tone="neutral">{selectedFile.name}</Badge>
            ) : (
              <span id="dataset-import-file-hint" className="text-nano text-muted">
                支持包含 date,open,high,low,close,volume 的 CSV 或 Parquet
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="primary"
              disabled={!canMutate || !selectedFile}
              loading={importing}
              onClick={() => void handleImport()}
              icon={<Upload className="h-3.5 w-3.5" aria-hidden />}
            >
              校验并导入本地库
            </Button>
            <Button
              size="sm"
              variant="secondary"
              loading={exporting}
              onClick={() => void handleExport()}
              icon={<Download className="h-3.5 w-3.5" aria-hidden />}
            >
              导出 {exportFormat.toUpperCase()}
            </Button>
          </div>
        </div>

        {importError ? (
          <Notice tone="danger" title="导入校验拦截">
            {importError}
          </Notice>
        ) : null}

        {lastImport ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-positive/30 bg-positiveSoft/30 px-3 py-2 text-nano">
            <span className="inline-flex items-center gap-1.5 font-medium text-ink">
              <Database className="h-3.5 w-3.5 text-positive" aria-hidden />
              已归档 {lastImport.symbol} · {lastImport.row_count} 根 K 线 · 版本 {lastImport.dataset_version}
            </span>
            <span className="num text-muted">
              仅本地研究专用（不发正式信号） · 文件指纹 {lastImport.snapshot_sha256.slice(0, 10)}
            </span>
          </div>
        ) : null}

        <div className="flex items-center gap-1.5 text-nano text-muted">
          <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-caution" aria-hidden />
          <span>安全隔离：你自己上传的行情表格会单独存放，只用来做本地回测研究，绝对不会混进正式买卖信号里。</span>
        </div>
      </div>
    </Card>
  );
}
