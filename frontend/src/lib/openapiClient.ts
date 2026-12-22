import type { paths } from "./generated/openapi";
import { sendRequest, type ApiResult, type RequestOptions } from "./api/transport";

export {
  ApiV2Error, getOfflineRequestMode, resetApiOriginCache, resolveApiOrigin, setOfflineRequestMode,
  type ApiResult,
} from "./api/transport";

export type ApiPath = keyof paths;
type Method = NonNullable<RequestOptions<unknown>["method"]>;
type PathMethod<P extends ApiPath> = keyof paths[P] & Lowercase<Method>;
export type ApiMethod<P extends ApiPath> = PathMethod<P> | Uppercase<PathMethod<P>>;
export type PathsFor<M extends Method> = {
  [P in ApiPath]: M extends ApiMethod<P> ? P : never;
}[ApiPath];

type GeneratedOperation<P extends ApiPath, M extends ApiMethod<P>> = paths[P][Lowercase<M> & PathMethod<P>];
// validate-spec reads Request.body() directly, so FastAPI cannot describe its two JSON envelopes.
type Operation<P extends ApiPath, M extends ApiMethod<P>> =
  P extends "/api/v2/strategies/validate-spec"
    ? Omit<GeneratedOperation<P, M>, "requestBody"> & {
        requestBody: {
          content: { "application/json": { raw: string } | { spec: Record<string, unknown> } };
        };
      }
    : GeneratedOperation<P, M>;

type Json<T> = T extends { content: { "application/json": infer Data } } ? Data : never;
type Success<T> = T extends { responses: infer R } ? Json<R[Extract<keyof R, `2${string}`>]> : never;
export type ApiResponse<P extends ApiPath, M extends ApiMethod<P>> = Success<Operation<P, M>>;

export type ApiRequestBody<P extends ApiPath, M extends ApiMethod<P>> =
  Operation<P, M> extends { requestBody?: infer B } ? Json<B> : never;

type ParametersOf<P extends ApiPath, M extends ApiMethod<P>> =
  Operation<P, M> extends { parameters: infer Params extends UrlOptions } ? Params : never;
type Parameter<T, K extends PropertyKey> = K extends keyof T ? Exclude<T[K], undefined> : never;
export type ApiPathParams<P extends ApiPath, M extends ApiMethod<P>> = Parameter<ParametersOf<P, M>, "path">;
export type ApiQuery<P extends ApiPath, M extends ApiMethod<P>> = Parameter<ParametersOf<P, M>, "query">;

type BodyOption<P extends ApiPath, M extends ApiMethod<P>> =
  Operation<P, M> extends { requestBody: unknown }
    ? { body: ApiRequestBody<P, M> }
    : { body?: ApiRequestBody<P, M> };

export type ApiOptions<P extends ApiPath, M extends ApiMethod<P>> =
  Omit<RequestOptions<ApiResponse<P, M>>, "body" | "method"> &
  Pick<ParametersOf<P, M>, ("path" | "query") & keyof ParametersOf<P, M>> &
  BodyOption<P, M>;

type Args<Options> = {} extends Options ? [options?: Options] : [options: Options];
type UrlOptions = {
  path?: Record<string, string | number | null>;
  query?: Record<string, unknown>;
};

function buildUrl(template: string, { path, query }: UrlOptions): string {
  const pathname = template.replace(/\{([^}]+)\}/g, (_, key: string) => {
    const value = path?.[key];
    if (value == null) throw new TypeError(`缺少路径参数 ${key}`);
    return encodeURIComponent(String(value));
  });
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    // Keep the existing serialized URLs stable: they also identify offline snapshots.
    if (value == null || value === "") continue;
    params.set(key, String(value));
  }
  return params.size ? `${pathname}?${params}` : pathname;
}

function bindMethod<M extends Method>(method: M) {
  return function request<P extends PathsFor<M>>(
    path: P,
    ...args: Args<ApiOptions<NoInfer<P>, M & ApiMethod<P>>>
  ): Promise<ApiResult<ApiResponse<P, M & ApiMethod<P>>>> {
    const [options] = args;
    return sendRequest(buildUrl(path, options ?? {}), { ...options, method });
  };
}

export const openapiClient = {
  GET: bindMethod("GET"),
  POST: bindMethod("POST"),
  PUT: bindMethod("PUT"),
  PATCH: bindMethod("PATCH"),
  DELETE: bindMethod("DELETE"),
};

/** Existing callers can still supply an already serialized v2 URL. */
export async function requestV2<T>(
  path: `/api/v2/${string}`,
  options?: Omit<RequestOptions<T>, "headers" | "timeoutMs">,
): Promise<ApiResult<T>> {
  return sendRequest(path, options);
}
