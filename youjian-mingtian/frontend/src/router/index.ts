import { createRouter, createWebHashHistory } from "vue-router";

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/", redirect: "/home" },
    { path: "/home", component: () => import("../classroom/views/HomeView.vue") },
    { path: "/roster", component: () => import("../classroom/views/RosterView.vue") },
    { path: "/attendance", component: () => import("../classroom/views/AttendanceView.vue") },
    { path: "/leave", component: () => import("../classroom/views/LeaveView.vue") },
    { path: "/sickness", component: () => import("../classroom/views/SicknessView.vue") },
    { path: "/refund", component: () => import("../classroom/views/RefundView.vue") },
    { path: "/tables", component: () => import("../classroom/views/TablesView.vue") },
    { path: "/settings", component: () => import("../classroom/views/SettingsView.vue") },
    // 独立打印路由：无头浏览器 / PDF 导出使用
    { path: "/print/:kind", component: () => import("../classroom/views/PrintStandaloneView.vue") },
  ],
});

export default router;
