<template>
  <div>
    <h2 class="page-title">班务首页 · 今天需要处理什么</h2>
    <p class="page-sub">{{ data?.meta.date }}（{{ data?.meta.day_code || "非工作日" }}）· {{ data?.meta.class_name }} · {{ data?.meta.teacher_name }} · 所有数据为虚构演示数据</p>

    <div class="panel" v-if="data">
      <div class="stat-row">
        <StatCard label="今日应到" :value="data.attendance.expected" />
        <StatCard label="全天出勤" :value="data.attendance.full_present" tone="warn" note="全天到" />
        <StatCard label="部分出勤" :value="data.attendance.partial" note="半天在园" />
        <StatCard label="全天缺勤" :value="data.attendance.full_absent" tone="danger" />
        <StatCard label="待确认" :value="data.attendance.pending" tone="warn" :note="data.unconfirmed_children.join('、') || '均已确认'" />
        <StatCard label="因病缺勤" :value="data.attendance.sick" tone="danger" note="病缺追踪跟进中" />
      </div>
    </div>

    <div class="panel" v-if="data">
      <h3 style="margin-top: 0;">今日待办</h3>
      <div class="todo-item">
        <span>待联系家长：{{ data.todos.pending_contact_children.map(c => c.child_name).join("、") || "无" }}</span>
        <el-button size="small" type="primary" plain @click="$router.push('/sickness')">去病缺追踪</el-button>
      </div>
      <div class="todo-item">
        <span>待打印请假条 {{ data.todos.notes_to_print }} 张</span>
        <el-button size="small" type="primary" plain @click="$router.push('/leave')">去请假管理</el-button>
      </div>
      <div class="todo-item" v-for="item in data.todos.month_end" :key="item.label">
        <span>{{ item.label }}：{{ item.value }}</span>
      </div>
    </div>

    <div class="panel">
      <h3 style="margin-top: 0;">快捷操作</h3>
      <div class="quick-actions">
        <el-button v-if="data?.confirm_rest_available" type="primary" @click="confirmRest">
          确认其余 {{ data?.attendance.pending }} 人出勤
        </el-button>
        <el-button @click="$router.push('/attendance')">每日考勤</el-button>
        <el-button @click="$router.push('/refund')">退费核对</el-button>
        <el-button @click="$router.push('/tables')">表格中心</el-button>
      </div>
      <el-divider style="margin: 14px 0;" />
      <span class="muted">演示操作（真实走业务流程，结果由原始数据计算）：</span>
      <div class="quick-actions" style="margin-top: 8px;">
        <el-button type="success" plain @click="demoExtendDing">丁白天续假一天</el-button>
        <el-button type="success" plain @click="demoAfterschool15">丁晚托核定改为 15 次</el-button>
        <el-button type="warning" plain @click="confirmReset">恢复初始演示数据</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { get, post } from "../api/client";
import type { Overview } from "../types";
import StatCard from "../components/StatCard.vue";
import { notifyReload } from "../store";

const data = ref<Overview | null>(null);

async function load(): Promise<void> {
  data.value = await get<Overview>("/overview");
}

async function confirmRest(): Promise<void> {
  if (!data.value) return;
  await post("/attendance/confirm", { date: data.value.meta.date });
  ElMessage.success("已确认其余幼儿出勤");
  await load();
  notifyReload();
}

async function demoExtendDing(): Promise<void> {
  await post("/demo/extend-ding");
  ElMessage.success("丁的白天事假已续至演示聚焦日");
  await load();
}

async function demoAfterschool15(): Promise<void> {
  await post("/demo/afterschool-ding-15");
  ElMessage.success("丁的晚托核定已改为 15 次");
  await load();
}

async function confirmReset(): Promise<void> {
  await ElMessageBox.confirm("将清空当前数据并恢复初始虚构演示数据，确定？", "恢复演示数据", {
    type: "warning",
    confirmButtonText: "恢复",
    cancelButtonText: "取消",
  });
  await post("/demo/reset");
  ElMessage.success("已恢复初始演示数据");
  await load();
  notifyReload();
}

onMounted(() => {
  void load();
});
</script>
