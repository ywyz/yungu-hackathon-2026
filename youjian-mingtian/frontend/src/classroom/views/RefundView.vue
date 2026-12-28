<template>
  <div>
    <h2 class="page-title">退费核对 · 三类退费分开计算</h2>
    <p class="page-sub">伙食费 / 保教费 / 晚托互不混用；每笔金额可追溯原始考勤与请假段；更正显示差额并保留历史。虚构演示数据。</p>

    <div class="panel">
      <div style="display: flex; gap: 12px; align-items: center;">
        <span>月份</span>
        <el-select v-model="month" style="width: 130px;">
          <el-option v-for="m in months" :key="m" :value="m" :label="m" />
        </el-select>
        <span v-if="loading" class="muted">退费数据加载中……</span>
        <span v-else-if="loadError" style="color: #c96f5e;">{{ loadError }}</span>
        <el-alert v-if="data?.attendance_pending" type="warning" :closable="false" style="flex: 1;"
          :title="`考勤未确认（${data.pending_dates.join('、')}），白天考勤相关费用（伙食费/保教费）等待确认`" />
      </div>
    </div>

    <div class="panel" v-if="data">
      <el-tabs v-model="tab">
        <el-tab-pane label="伙食费退费（08）" name="meal">
          <el-table :data="data.meal.rows" size="small" border>
            <el-table-column type="expand">
              <template #default="{ row }">
                <div style="padding: 6px 24px;">
                  <el-table :data="row.segments" size="small" border>
                    <el-table-column prop="segment_code" label="请假段" width="100" />
                    <el-table-column label="核定请假日期（按段扣除首日）" min-width="260">
                      <template #default="{ row: seg }">{{ seg.dates.join("、") }}</template>
                    </el-table-column>
                    <el-table-column prop="days" label="天数" width="60" />
                    <el-table-column label="金额" width="100">
                      <template #default="{ row: seg }">￥{{ fmtCents(seg.amount_cents) }}</template>
                    </el-table-column>
                  </el-table>
                </div>
              </template>
            </el-table-column>
            <el-table-column prop="child_code" label="编号" width="60" />
            <el-table-column prop="child_name" label="姓名" width="90" />
            <el-table-column label="请假段" width="140">
              <template #default="{ row }">{{ row.segments.map((s: { segment_code: string }) => s.segment_code).join("、") }}</template>
            </el-table-column>
            <el-table-column label="核定请假日期" min-width="280">
              <template #default="{ row }">{{ row.dates.join("、") }}</template>
            </el-table-column>
            <el-table-column prop="days" label="天数" width="60" />
            <el-table-column label="日单价" width="90">
              <template #default="{ row }">￥{{ fmtCents(row.rate_cents) }}</template>
            </el-table-column>
            <el-table-column label="金额" width="100">
              <template #default="{ row }">
                <span class="money">￥{{ fmtCents(row.amount_cents) }}</span>
              </template>
            </el-table-column>
          </el-table>
          <div style="margin-top: 10px; text-align: right;">
            合计 <b>{{ data.meal.total_days }}</b> 天 × ￥{{ fmtCents(data.config.meal_rate_cents) }} ·
            <span class="money" style="font-size: 16px;">￥{{ fmtCents(data.meal.total_cents) }}</span>
            <span class="muted" style="margin-left: 8px;">按幼儿汇总，展开可核对各段</span>
          </div>
        </el-tab-pane>

        <el-tab-pane label="保教费退费（06）" name="care">
          <el-alert v-if="data.care.cannot_compute" type="error" :closable="false" style="margin-bottom: 10px;"
            title="当月工作日数为 0，保教费退费不能计算（不按全月档出确定金额）" />
          <el-alert v-if="data.care.calendar_conflict" type="error" :closable="false" style="margin-bottom: 10px;"
            :title="`园历 ${data.care.calendar_conflict.calendar} 个工作日与配置 ${data.care.calendar_conflict.config} 天不符，保教费待核，禁止自动定案`" />
          <el-alert v-if="data.tier_conflict" type="error" :closable="false" style="margin-bottom: 10px;"
            title="财务表与通用试算存在冲突，金额待核，不允许据此确定最终退费" />
          <el-alert v-if="data.care.full_month_pending" type="warning" :closable="false" style="margin-bottom: 10px;"
            title="全月 100% 档须核实整月实际不在园（缺勤天数不足园历工作日数），该档金额待核" />
          <el-table :data="data.care.rows" size="small" border>
            <el-table-column prop="child_code" label="编号" width="60" />
            <el-table-column prop="child_name" label="姓名" width="90" />
            <el-table-column label="整天不在园工作日" min-width="260">
              <template #default="{ row }">{{ row.absent_dates.join("、") || "无" }}</template>
            </el-table-column>
            <el-table-column prop="days" label="天数" width="60" />
            <el-table-column label="档位" width="150">
              <template #default="{ row }">
                <span v-if="!row.matched">不足 {{ careMinTier }} 天 · 不退</span>
                <span v-else-if="row.full_month_pending">全月 · 100% 待核</span>
                <span v-else-if="row.min_days === data.config.workdays">全月 · 100%</span>
                <span v-else>满 {{ row.min_days }} 天 · {{ Math.round(row.ratio * 100) }}%</span>
              </template>
            </el-table-column>
            <el-table-column :label="`退费金额（基数 ￥${fmtCents(data.config.care_base_cents)}）`" width="150">
              <template #default="{ row }">
                <span class="money" v-if="row.amount_cents !== null">￥{{ fmtCents(row.amount_cents) }}</span>
                <span v-else class="muted">待核</span>
              </template>
            </el-table-column>
          </el-table>
          <div style="margin-top: 10px; text-align: right;">
            合计 <span class="money" style="font-size: 16px;">￥{{ fmtCents(data.care.total_cents) }}</span>
            <span class="muted" style="margin-left: 8px;">{{ data.hold ? "待核（禁止自动定案）" : data.config.rule_version }}</span>
          </div>
        </el-tab-pane>

        <el-tab-pane label="晚托退费（09）" name="afterschool">
          <el-alert v-if="data.afterschool.cannot_compute" type="error" :closable="false"
            title="当月工作日数为 0，晚托退费不能计算" />
          <el-alert v-if="data.afterschool.calendar_conflict" type="error" :closable="false"
            :title="`园历 ${data.afterschool.calendar_conflict.calendar} 个工作日与配置 ${data.afterschool.calendar_conflict.config} 天不符，合计待核，不出确定总额`" />
          <el-alert v-if="data.afterschool.assessment_conflicts.length" type="warning" :closable="false"
            :title="`核定次数超过当月工作日，需复核：${data.afterschool.assessment_conflicts.map((c) => `${c.child_name}（${c.child_code}）${c.count} 次 > ${c.workdays} 天`).join('；')}；超次者金额未知，不计入确定合计`" />
          <el-alert v-if="data.afterschool.amount_unknown && !data.afterschool.cannot_compute" type="warning" :closable="false"
            title="尚有次数未核定（金额未知）或超次待复核的幼儿：合计待核；已明确核零/核定正数者金额确定" />
          <el-alert v-if="data.afterschool.account_pending" type="warning" :closable="false"
            title="收款资料待核（中行核验状态），金额保留，暂不能完整出表" />
          <el-table :data="data.afterschool.rows" size="small" border style="margin-top: 8px;">
            <el-table-column prop="child_code" label="编号" width="60" />
            <el-table-column prop="child_name" label="姓名" width="90" />
            <el-table-column label="报名缴费" width="110">
              <template #default="{ row }">已报名已缴费</template>
            </el-table-column>
            <el-table-column label="核定状态" width="120">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'assessed' || row.status === 'zero_confirmed' ? 'success' : 'info'" effect="plain">
                  {{ statusLabel(row.status, row.count) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="晚托请假次数" width="110">
              <template #default="{ row }">
                <span>{{ row.count ?? "—" }}</span>
                <span v-if="row.over_workdays" class="muted">（超次，待复核）</span>
              </template>
            </el-table-column>
            <el-table-column label="中行核验状态" width="110">
              <template #default="{ row }">
                <el-tag size="small" :type="row.account_status === 'verified' ? 'success' : 'warning'" effect="plain">
                  {{ row.account_label }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column :label="`退费（￥${fmtCents(data.config.afterschool_fee_cents)} × 次数 ÷ ${data.config.workdays} 个工作日）`" min-width="260">
              <template #default="{ row }">
                <span class="money" v-if="row.amount_cents !== null">￥{{ fmtCents(row.amount_cents) }}</span>
                <span v-else class="muted">{{ row.over_workdays ? "超次待复核" : "未核（待核）" }}</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="110">
              <template #default="{ row }">
                <el-button size="small" type="primary" plain :disabled="!canOperateMonth" @click="openAssess(row)">
                  {{ row.status === "paid_unassessed" ? "核定" : "改核定" }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <div style="margin-top: 10px; text-align: right;">
            合计
            <span class="money" style="font-size: 16px;">￥{{ fmtCents(data.afterschool.total_cents) }}</span>
            <span class="muted" style="margin-left: 8px;">
              {{ data.afterschool.total_pending ? "合计待核（不出确定总额）" : "每人每月最后一步四舍五入到分后汇总" }}
            </span>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>

    <div class="panel" v-if="data">
      <h3 style="margin-top: 0;">退费更正流水（调整前后金额与追溯）</h3>
      <el-table :data="data.adjustments" size="small" border>
        <el-table-column prop="created_at" label="时间" width="150" />
        <el-table-column label="类别" width="100">
          <template #default="{ row }">{{ CATEGORY_LABEL[row.category] ?? row.category }}</template>
        </el-table-column>
        <el-table-column prop="child_name" label="幼儿" width="90" />
        <el-table-column label="调整前" width="90">
          <template #default="{ row }">￥{{ fmtCents(row.before_cents) }}</template>
        </el-table-column>
        <el-table-column label="调整后" width="90">
          <template #default="{ row }">￥{{ fmtCents(row.after_cents) }}</template>
        </el-table-column>
        <el-table-column label="差额" width="90">
          <template #default="{ row }">
            <span :style="{ color: row.diff_cents >= 0 ? '#c96f5e' : '#7fa86c' }">
              {{ row.diff_cents >= 0 ? "+" : "" }}￥{{ fmtCents(row.diff_cents) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column prop="reason" label="原因" min-width="140" />
        <el-table-column prop="detail" label="说明" min-width="160" />
        <el-table-column prop="operator" label="操作者" width="90" />
        <el-table-column prop="rule_basis" label="规则依据" min-width="200" />
      </el-table>
    </div>

    <el-dialog v-model="assessVisible" title="晚托请假次数核定" width="420px" @closed="invalidateAssess">
      <p style="margin-top: 0;">{{ assessTarget?.child_name }} · {{ assessMonth }}</p>
      <el-form label-width="110px">
        <el-form-item label="核定次数">
          <el-input-number v-model="assessForm.count" :min="0"
            :max="assessWorkdays" placeholder="未核定（留空）" />
          <span class="muted" style="margin-left: 8px;">上限为当月 {{ assessWorkdays }} 个工作日</span>
        </el-form-item>
        <el-form-item label="确认零次">
          <el-switch v-model="assessForm.zero_confirmed" />
        </el-form-item>
        <el-form-item label="备注"><el-input v-model="assessForm.note" /></el-form-item>
      </el-form>
      <el-alert type="info" :closable="false"
        title="晚托次数由老师单独核定，白天考勤更正不会自动修改该值；留空且未勾选核零无法保存。" />
      <template #footer>
        <el-button @click="assessVisible = false">取消</el-button>
        <el-button type="primary" :disabled="!canSubmitAssess" @click="submitAssess">保存核定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { get, post } from "../api/client";
import type { AfterschoolRow, RefundData } from "../types";
import { AFTERSCHOOL_STATUS_LABEL, CATEGORY_LABEL, fmtCents } from "../types";
import { store } from "../store";

const data = ref<RefundData | null>(null);
const tab = ref("meal");
const month = ref("2026-09");
const loadedMonth = ref("");
const loading = ref(false);
const loadError = ref("");
const months = computed(() => store.meta?.months ?? [month.value]);
const assessVisible = ref(false);
const assessTarget = ref<AfterschoolRow | null>(null);
const assessMonth = ref("");
const assessWorkdays = ref(31);
const assessForm = ref<{ count: number | null; zero_confirmed: boolean; note: string }>(
  { count: null, zero_confirmed: false, note: "" },
);
const submittingAssess = ref(false);
let loadSeq = 0;
let assessOpSeq = 0;
const careMinTier = computed(() => data.value?.config.care_tiers.find((t) => t.min_days !== null)?.min_days ?? 10);

// 仅在非加载、非失败且数据所属月份与当前选择一致时允许核定操作
const canOperateMonth = computed(
  () => !loading.value && !loadError.value && data.value !== null
    && data.value.month === month.value && loadedMonth.value === month.value,
);
const assessInputValid = computed((): boolean => {
  const c = assessForm.value.count;
  if (assessForm.value.zero_confirmed) return c === null || c === 0;
  return typeof c === "number" && Number.isInteger(c) && c >= 1 && c <= assessWorkdays.value;
});
const canSubmitAssess = computed(
  () => assessVisible.value && canOperateMonth.value && !submittingAssess.value
    && assessTarget.value !== null && assessMonth.value === month.value
    && assessInputValid.value,
);

function statusLabel(status: string, count: number | null): string {
  if (status === "assessed") return `已核定 ${count ?? 0} 次`;
  if (status === "zero_confirmed") return "已确认零次";
  if (status === "paid_unassessed") return "已缴费未核定";
  return AFTERSCHOOL_STATUS_LABEL[status] ?? status;
}

function invalidateAssess(): void {
  assessOpSeq += 1;
  assessTarget.value = null;
  assessMonth.value = "";
}

async function load(): Promise<void> {
  const wanted = month.value;
  const seq = ++loadSeq;
  loading.value = true;
  loadError.value = "";
  // 切月/重载立即作废旧数据与已打开的核定弹窗，禁止继续操作旧月份记录
  data.value = null;
  loadedMonth.value = "";
  assessVisible.value = false;
  invalidateAssess();
  try {
    const res = await get<RefundData>(`/refunds?month=${wanted}`);
    if (seq !== loadSeq || wanted !== month.value || res.month !== wanted) return;
    data.value = res;
    loadedMonth.value = wanted;
  } catch (e) {
    if (seq !== loadSeq || wanted !== month.value) return;
    loadError.value = `退费数据加载失败：${(e as Error).message}`;
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

function openAssess(row: AfterschoolRow): void {
  if (!canOperateMonth.value) {
    ElMessage.warning("当前月份数据尚未加载完成，不能核定");
    return;
  }
  assessTarget.value = { ...row };
  assessMonth.value = loadedMonth.value;
  assessWorkdays.value = data.value!.config.workdays;
  // 未核定保持空值 null，绝不自动填 0
  assessForm.value = {
    count: row.count ?? null,
    zero_confirmed: row.status === "zero_confirmed",
    note: "",
  };
  assessVisible.value = true;
}

async function submitAssess(): Promise<void> {
  // 提交处理函数自身强校验：不依赖按钮 disabled，月份/加载状态/快照任一失效即拒绝
  if (!canSubmitAssess.value || !assessTarget.value) {
    ElMessage.error(
      assessForm.value.zero_confirmed
        ? "核定数据未就绪或已过期，请等待当前月份加载完成后重试"
        : "请输入正数核定次数；确为 0 次请勾选「确认零次」",
    );
    return;
  }
  const snapshot = {
    child_id: assessTarget.value.child_id,
    month: assessMonth.value,
    count: assessForm.value.count,
    zero_confirmed: assessForm.value.zero_confirmed,
    note: assessForm.value.note,
  };
  const opSeq = ++assessOpSeq;
  submittingAssess.value = true;
  try {
    await post("/afterschool/assess", snapshot);
    if (opSeq === assessOpSeq) {
      ElMessage.success("晚托核定已更新，退费流水已记录");
      assessVisible.value = false;
    }
    await load();
  } catch (e) {
    ElMessage.error((e as Error).message);
  } finally {
    submittingAssess.value = false;
  }
}

watch(month, () => {
  void load();
});

onMounted(() => {
  // 支持 ?tab=care|afterschool|meal 直达指定页签（演示与核对用）
  const q = new URLSearchParams(window.location.hash.split("?")[1] ?? "");
  const wanted = q.get("tab");
  if (wanted && ["meal", "care", "afterschool"].includes(wanted)) {
    tab.value = wanted;
  }
  void load();
});
</script>
