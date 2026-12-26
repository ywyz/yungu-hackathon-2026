/** 打印当前 .print-area；横向表格（11 号表）动态注入 @page 覆盖。 */
export function printArea(landscape = false): void {
  const id = "yjm-page-override";
  let styleEl = document.getElementById(id) as HTMLStyleElement | null;
  if (landscape) {
    if (!styleEl) {
      styleEl = document.createElement("style");
      styleEl.id = id;
      document.head.appendChild(styleEl);
    }
    styleEl.textContent = "@media print { @page { size: A4 landscape; margin: 0; } }";
  } else if (styleEl) {
    styleEl.remove();
  }
  window.setTimeout(() => {
    window.print();
    if (styleEl) window.setTimeout(() => styleEl.remove(), 800);
  }, 60);
}
