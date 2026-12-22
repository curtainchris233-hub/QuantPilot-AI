/** Public entry point for the desktop and browser workspaces. */
export {
  ApiV2Error, getOfflineRequestMode, requestV2, resetApiOriginCache, resolveApiOrigin, setOfflineRequestMode,
  type ApiResult,
} from "./openapiClient";
export * from "./api/workbench";
export * from "./api/market";
export * from "./api/dataManager";
export * from "./api/research";
export * from "./api/strategy";
export * from "./api/factors";
export * from "./api/opportunities";
export * from "./api/portfolio";
export * from "./api/backup";
export * from "./api/vps";
