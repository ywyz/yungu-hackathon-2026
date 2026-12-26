<template>
  <router-view v-if="isPrintRoute" />
  <el-container v-else class="app-shell">
    <el-aside width="216px" class="app-aside">
      <div class="brand">
        <div class="brand-name">幼见明天</div>
        <div class="brand-sub">幼儿园班级管理工作台</div>
      </div>
      <el-menu :default-active="route.path" router class="app-menu">
        <el-menu-item index="/home"><el-icon><Sunny /></el-icon>班务首页</el-menu-item>
        <el-menu-item index="/roster"><el-icon><User /></el-icon>幼儿名册</el-menu-item>
        <el-menu-item index="/attendance"><el-icon><Calendar /></el-icon>每日考勤</el-menu-item>
        <el-menu-item index="/leave"><el-icon><Document /></el-icon>请假管理</el-menu-item>
        <el-menu-item index="/sickness"><el-icon><Phone /></el-icon>病缺追踪</el-menu-item>
        <el-menu-item index="/refund"><el-icon><Money /></el-icon>退费核对</el-menu-item>
        <el-menu-item index="/tables"><el-icon><Grid /></el-icon>表格中心</el-menu-item>
        <el-menu-item index="/settings"><el-icon><Setting /></el-icon>班级设置</el-menu-item>
      </el-menu>
      <div class="aside-footer">今天看见孩子<br />明天回应孩子。</div>
    </el-aside>
    <el-container>
      <el-header class="app-header" height="56px">
        <div class="header-info">
          <span class="chip chip-green">{{ meta?.class_name || "—" }}</span>
          <span class="chip">{{ meta?.semester || "—" }}</span>
          <span class="chip">聚焦日期 {{ meta?.demo_focus_date || "—" }}</span>
          <span class="chip">班主任 {{ meta?.teacher_name || "—" }}</span>
        </div>
        <el-tag type="warning" effect="plain" size="small">虚构演示数据</el-tag>
      </el-header>
      <el-main class="app-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<script setup lang="ts">
import { computed, onMounted } from "vue";
import { useRoute } from "vue-router";
import {
  Calendar, Document, Grid, Money, Phone, Setting, Sunny, User,
} from "@element-plus/icons-vue";
import { store, loadMeta } from "../store";

const route = useRoute();
const meta = computed(() => store.meta);
const isPrintRoute = computed(() => route.path.startsWith("/print"));

onMounted(() => {
  if (!store.meta) void loadMeta();
});
</script>
