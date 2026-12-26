<template>
  <div>
    <h2 class="page-title">幼儿名册 · 一次录入，多表复用</h2>
    <p class="page-sub">幼儿编号是唯一标识（同名幼儿使用不同编号）；修改姓名后所有预览表格同步更新。虚构演示数据，不含真实敏感信息。</p>

    <div class="panel">
      <el-button type="primary" @click="openCreate">新增幼儿</el-button>
      <el-table :data="children" style="width: 100%; margin-top: 12px;" size="small" border>
        <el-table-column prop="code" label="编号" width="70" />
        <el-table-column prop="name" label="姓名" width="110" />
        <el-table-column prop="gender" label="性别" width="55" />
        <el-table-column prop="birth_date" label="出生日期" width="105" />
        <el-table-column prop="class_name" label="班级" width="90" />
        <el-table-column prop="enroll_date" label="入园日期" width="105" />
        <el-table-column label="在园状态" width="80">
          <template #default="{ row }">{{ CHILD_STATUS_LABEL[row.status] ?? row.status }}</template>
        </el-table-column>
        <el-table-column prop="exit_date" label="离园/转班生效" width="120">
          <template #default="{ row }">
            <span v-if="row.exit_date">{{ row.exit_date }}</span>
            <span v-else-if="row.status !== 'active'" class="muted">待核</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="guardian_name" label="监护人" width="130" />
        <el-table-column prop="payer_name" label="缴费人" width="130" />
        <el-table-column prop="cardholder_alias" label="持卡人（别名）" width="130" />
        <el-table-column label="缴费状态" width="80">
          <template #default="{ row }">{{ PAYMENT_STATUS_LABEL[row.payment_status] ?? row.payment_status }}</template>
        </el-table-column>
        <el-table-column label="晚托" width="110">
          <template #default="{ row }">
            {{ row.afterschool_enrolled ? (row.afterschool_paid ? "已报名已缴费" : "已报名未缴费") : "未参加" }}
          </template>
        </el-table-column>
        <el-table-column label="医保登记" width="85">
          <template #default="{ row }">{{ row.insurance_status === "registered" ? "已登记" : "未登记" }}</template>
        </el-table-column>
        <el-table-column label="退费账户核验" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.refund_account_verified === 'verified' ? 'success' : 'warning'" effect="plain">
              {{ ACCOUNT_STATUS_LABEL[row.refund_account_verified] ?? row.refund_account_verified }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" plain @click="openEdit(row)">编辑</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="dialogVisible" :title="isCreate ? '新增幼儿' : '编辑幼儿'" width="520px">
      <el-form :model="form" label-width="130px" size="small">
        <el-form-item label="编号" v-if="isCreate">
          <el-input v-model="form.code" placeholder="留空自动生成" style="width: 140px;" />
        </el-form-item>
        <el-form-item label="姓名"><el-input v-model="form.name" /></el-form-item>
        <el-form-item label="性别">
          <el-radio-group v-model="form.gender">
            <el-radio value="男">男</el-radio>
            <el-radio value="女">女</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="出生日期">
          <el-input v-model="form.birth_date" placeholder="YYYY-MM-DD" />
        </el-form-item>
        <el-form-item label="入园日期">
          <el-input v-model="form.enroll_date" placeholder="YYYY-MM-DD" />
        </el-form-item>
        <el-form-item label="在园状态">
          <el-select v-model="form.status" style="width: 140px;">
            <el-option value="active" label="在园" />
            <el-option value="left" label="离园" />
            <el-option value="transferred" label="转班" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="form.status !== 'active'" label="离园/转班生效">
          <el-input v-model="form.exit_date" placeholder="YYYY-MM-DD（此前班籍仍有效）" style="width: 180px;" />
        </el-form-item>
        <el-form-item label="监护人姓名"><el-input v-model="form.guardian_name" /></el-form-item>
        <el-form-item label="联系电话（别名）"><el-input v-model="form.guardian_phone_alias" /></el-form-item>
        <el-form-item label="缴费人姓名"><el-input v-model="form.payer_name" /></el-form-item>
        <el-form-item label="持卡人（别名）"><el-input v-model="form.cardholder_alias" /></el-form-item>
        <el-form-item label="缴费状态">
          <el-select v-model="form.payment_status" style="width: 140px;">
            <el-option value="paid" label="已缴费" />
            <el-option value="pending" label="待核" />
            <el-option value="none" label="未登记" />
          </el-select>
        </el-form-item>
        <el-form-item label="晚托报名">
          <el-switch v-model="form.afterschool_enrolled" />
        </el-form-item>
        <el-form-item label="晚托缴费" v-if="form.afterschool_enrolled">
          <el-switch v-model="form.afterschool_paid" />
        </el-form-item>
        <el-form-item label="医保登记状态">
          <el-select v-model="form.insurance_status" style="width: 140px;">
            <el-option value="registered" label="已登记" />
            <el-option value="unregistered" label="未登记" />
          </el-select>
        </el-form-item>
        <el-form-item label="退费账户核验">
          <el-select v-model="form.refund_account_verified" style="width: 140px;">
            <el-option value="verified" label="已核验" />
            <el-option value="pending" label="待核" />
            <el-option value="unverified" label="未核验" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import { get, post, put } from "../api/client";
import type { ChildRow } from "../types";
import { ACCOUNT_STATUS_LABEL, CHILD_STATUS_LABEL, PAYMENT_STATUS_LABEL } from "../types";

const children = ref<ChildRow[]>([]);
const dialogVisible = ref(false);
const isCreate = ref(true);
const editingId = ref<number | null>(null);

const emptyForm = {
  code: "", name: "", gender: "男", birth_date: "", enroll_date: "", exit_date: "", status: "active",
  guardian_name: "", guardian_phone_alias: "", payer_name: "", cardholder_alias: "",
  payment_status: "none", afterschool_enrolled: false, afterschool_paid: false,
  insurance_status: "unregistered", refund_account_verified: "unverified", note: "",
};
const form = ref({ ...emptyForm });

async function load(): Promise<void> {
  const data = await get<{ rows: ChildRow[] }>("/children");
  children.value = data.rows;
}

function openCreate(): void {
  isCreate.value = true;
  editingId.value = null;
  form.value = { ...emptyForm };
  dialogVisible.value = true;
}

function openEdit(row: ChildRow): void {
  isCreate.value = false;
  editingId.value = row.id;
  form.value = {
    code: row.code, name: row.name, gender: row.gender || "男",
    birth_date: row.birth_date, enroll_date: row.enroll_date, exit_date: row.exit_date, status: row.status,
    guardian_name: row.guardian_name, guardian_phone_alias: row.guardian_phone_alias,
    payer_name: row.payer_name, cardholder_alias: row.cardholder_alias,
    payment_status: row.payment_status,
    afterschool_enrolled: row.afterschool_enrolled, afterschool_paid: row.afterschool_paid,
    insurance_status: row.insurance_status, refund_account_verified: row.refund_account_verified,
    note: row.note,
  };
  dialogVisible.value = true;
}

async function save(): Promise<void> {
  try {
    if (isCreate.value) {
      await post("/children", form.value);
      ElMessage.success("幼儿已新增（编号为唯一标识）");
    } else {
      await put(`/children/${editingId.value}`, form.value);
      ElMessage.success("已保存，所有预览表格将同步更新");
    }
    dialogVisible.value = false;
    await load();
  } catch (e) {
    ElMessage.error((e as Error).message);
  }
}

onMounted(() => {
  void load();
});
</script>
