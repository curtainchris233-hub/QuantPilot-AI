import type { components } from "../generated/openapi";
import type { ApiResult } from "./transport";

type Schemas = components["schemas"];
// The public page types expose named fields, without the generated unknown-key index.
type Named<T> = { [K in keyof T as string extends K ? never : K]: T[K] };
export type Schema<N extends keyof Schemas> = Named<Schemas[N]>;

// FastAPI serializes model defaults even when they are optional in the schema.
// Preserve the existing required fields for pages without replacing null values.
export type WithDefaults<N extends keyof Schemas, K extends keyof Schema<N> = keyof Schema<N>> =
  Omit<Schema<N>, K> & Required<Pick<Schema<N>, K>>;
export type DefaultedExcept<N extends keyof Schemas, K extends keyof Schema<N>> =
  Required<Omit<Schema<N>, K>> & Pick<Schema<N>, K>;

export type Replace<T, Fields extends Partial<Record<keyof T, unknown>>> = Omit<T, keyof Fields> & Fields;
export type PageResult<T> = Promise<ApiResult<T>>;

// Check the generated response, including nested types, against the page's
// declared fields. Defaulted fields may be optional on the wire.
type WireShape<T> = T extends object ? { [K in keyof T]?: WireShape<T[K]> } : T;

export function pageResult<Page, Wire extends WireShape<Page>>(
  result: PageResult<Wire> & (keyof Page extends keyof Named<Wire> ? unknown : never),
): PageResult<Page> {
  return result as PageResult<Page & Wire>;
}
