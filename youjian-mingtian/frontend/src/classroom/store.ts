import { reactive } from "vue";
import { get } from "./api/client";
import type { Meta } from "./types";

export const store = reactive<{ meta: Meta | null; reloadFlag: number }>({
  meta: null,
  reloadFlag: 0,
});

export async function loadMeta(): Promise<void> {
  store.meta = await get<Meta>("/meta");
}

/** 演示数据重置等全局刷新 */
export function notifyReload(): void {
  store.reloadFlag += 1;
  void loadMeta();
}
