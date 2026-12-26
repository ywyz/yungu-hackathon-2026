/** 多人演示模式的访客标识（D1）。
 *
 * 每个浏览器上下文一个稳定标识（localStorage 持久化）：
 * 同一访客刷新或另开标签页保持自己的进度；不同上下文（独立浏览器配置）互不影响。
 * 后端仅在 YJM_VISITOR_MODE=1 时按该标识隔离读写，单人模式忽略此头。
 */
const VISITOR_KEY = "yjm-visitor-id";

export function getVisitorId(): string {
  try {
    let id = window.localStorage.getItem(VISITOR_KEY);
    if (!id) {
      id = `v-${crypto.randomUUID().replace(/-/g, "").slice(0, 24)}`;
      window.localStorage.setItem(VISITOR_KEY, id);
    }
    return id;
  } catch {
    return ""; // 无法持久化时退回单人模式行为
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const visitor = getVisitorId();
  if (visitor) headers["X-YJM-Visitor"] = visitor;
  const res = await fetch(`/api${path}`, {
    headers,
    ...init,
  });
  if (!res.ok) {
    let detail = `请求失败（${res.status}）`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body?.detail) detail = body.detail;
    } catch {
      /* 保留默认错误信息 */
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const get = <T>(path: string) => api<T>(path);

export const post = <T>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body ?? {}) });

export const put = <T>(path: string, body?: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body ?? {}) });
