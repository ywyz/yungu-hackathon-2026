/** 多人演示模式的访客标识（D1）。
 *
 * 每个浏览器上下文一个稳定标识（localStorage 持久化）：
 * 同一访客刷新或另开标签页保持自己的进度；不同上下文（独立浏览器配置）互不影响。
 * 后端仅在 YJM_VISITOR_MODE=1 时按该标识隔离读写，单人模式忽略此头。
 */
const VISITOR_KEY = "yjm-visitor-id";
const VISITOR_RE = /^[A-Za-z0-9_-]{1,64}$/;
// localStorage 不可用时退回当前标签页会话内存标识，绝不退化为无标识（主库）请求
let memoryVisitorId = "";

function newVisitorId(): string {
  const raw = typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID().replace(/-/g, "")
    : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
  return `v-${raw.slice(0, 24)}`;
}

export function getVisitorId(): string {
  try {
    const id = window.localStorage.getItem(VISITOR_KEY);
    if (id && VISITOR_RE.test(id)) return id;
    const created = newVisitorId();
    window.localStorage.setItem(VISITOR_KEY, created);
    return created;
  } catch {
    if (!memoryVisitorId) memoryVisitorId = newVisitorId();
    return memoryVisitorId;
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const visitor = getVisitorId();
  if (!visitor) {
    throw new Error("当前演示空间初始化失败：无法建立有效访客标识");
  }
  headers["X-YJM-Visitor"] = visitor;
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { ...headers, ...((init?.headers as Record<string, string> | undefined) ?? {}) },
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
