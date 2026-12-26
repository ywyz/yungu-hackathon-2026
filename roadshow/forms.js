/* Browser-only roadshow: render the same fictional records shown in the workbench. */
(() => {
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
  const money = cents => Number.isFinite(cents) ? (cents / 100).toFixed(2) : '待核';
  const dates = list => list.map(s => s.slice(5).replace('-', '/')).join('、') || '—';
  const fullDate = text => text.replace(/^(\d+)-0?(\d+)-0?(\d+)$/, '$1年$2月$3日');
  const titles = {
    '06': '学期保教费退费核对表', '07': '月度请假统计表',
    '08': '伙食费退费核对表', '09': '延时服务费退费核对表', '11': '因病缺勤追踪登记表'
  };

  function note(item) {
    const n = Object.fromEntries(Object.entries(item).map(([key, value]) => [key, escape(value)]));
    const receiver = n.teacher.endsWith('老师') ? n.teacher : n.teacher + '老师';
    return `<div class="rf-slip">
      <div class="rf-slip-title">请假条</div>
      <div>尊敬的${receiver}：</div>
      <div class="rf-reason">${n.class_name}${n.child_name}小朋友因${n.reason}，需请假${n.days_text}天（即${n.range_text}）。恳请批准，谢谢！</div>
      <div class="rf-sign">请假人：________<br>${fullDate(n.sign_date)}</div>
    </div>`;
  }
  function notes(items) {
    const pages = [];
    for (let i = 0; i < items.length; i += 3) {
      pages.push(`<div class="rf-paper rf-trio">${items.slice(i, i + 3).map(note).join('')}</div>`);
    }
    return pages.join('') || '<div class="rf-paper">本月没有请假条</div>';
  }

  window.renderForm = function (code, snap, sickRows = snap.sickRows) {
    if (code === '10') return notes(snap.notes);
    const { month, class_name, teacher_name } = snap.overview.meta;
    const { config: cfg, care, meal, afterschool: late, attendance_pending, hold } = snap.refund;
    const remarks = [], meta = [class_name, teacher_name, month];
    let heads, rows, total;
    if (attendance_pending && code !== '11') remarks.push('考勤未确认，本表为试算');
    switch (code) {
      case '06':
        meta.push('基数 ' + money(cfg.care_base_cents) + ' 元', cfg.rule_version);
        if (hold) remarks.push('保教费档位待核');
        heads = ['编号', '姓名', '全天缺勤日期（月/日）', '天数', '退费比例', '金额（元）'];
        rows = care.rows.map(r => [r.child_code, r.child_name, dates(r.absent_dates), r.days,
          r.matched ? Math.round(r.ratio * 100) + '%' : '不退', money(r.amount_cents)]);
        total = ['合计', '', '', '', '', money(care.total_cents)];
        break;
      case '07':
        meta.push('连续请假扣除首个工作日');
        heads = ['班级', '班主任', '请假学生', '人次', '核定请假日期（月/日）', '收条时间'];
        rows = snap.leaveRows.map(r => [r.class_name, r.teacher_name, r.child_name, r.count, dates(r.dates), r.receipt_date]);
        total = ['合计', '', '', snap.leaveRows.reduce((sum, row) => sum + row.count, 0), '', ''];
        break;
      case '08':
        meta.push('日单价 ' + money(cfg.meal_rate_cents) + ' 元');
        heads = ['编号', '姓名', '请假段', '核定日期（月/日）', '天数', '金额（元）'];
        rows = snap.mealRows.map(r => [r.child_code, r.child_name, r.segments.map(s => s.segment_code).join('、'), dates(r.dates), r.days, money(r.amount_cents)]);
        total = ['合计', '', '', '', meal.total_days, money(meal.total_cents)];
        break;
      case '09':
        meta.push('月费 ' + money(cfg.afterschool_fee_cents) + ' 元', '工作日 ' + cfg.workdays + ' 天');
        if (late.account_pending) remarks.push('收款资料待核，金额仅供核对');
        if (late.total_pending) remarks.push('工作日或核定次数待核');
        heads = ['编号', '姓名', '晚托核定状态', '次数', '工作日', '中行核验', '金额（元）'];
        rows = late.rows.map(r => [r.child_code, r.child_name, r.count == null ? '未核定' : '已核定',
          r.count ?? '—', r.workdays, r.account_label, money(r.amount_cents)]);
        total = ['合计', '', '', '', '', '', late.total_pending ? '待核' : money(late.total_cents)];
        break;
      case '11':
        heads = ['B 日期', 'C 班级', 'D 幼儿姓名', 'E 性别', 'F 缺勤原因', 'G 是否就医', 'H 目前状况', 'I 家长姓名', 'J 电访老师', 'K 备注'];
        rows = sickRows.map(r => [r.date, r.class_name, r.child_name, r.gender, r.reason,
          r.medical_status === 'unknown' || r.medical_display === '待核' ? '' : r.medical_display,
          r.current_condition, r.parent_name, r.caller_teacher, r.remark]);
        break;
      default: return '';
    }
    const row = (cells, tag = 'td') => '<tr>' + cells.map(c => `<${tag}>${escape(c)}</${tag}>`).join('') + '</tr>';
    return `<div class="rf-paper rf-${code}">
      <div class="rf-heading"><span>${code} 号表</span><b>${titles[code]}</b><span>虚构演示</span></div>
      <div class="rf-meta">${meta.map(escape).join('　·　')}</div>
      ${remarks.length ? '<div class="rf-hold">' + remarks.join('　/　') + '</div>' : ''}
      <table><thead>${row(heads, 'th')}</thead><tbody>${rows.map(r => row(r)).join('')}</tbody>
      ${total ? '<tfoot>' + row(total) + '</tfoot>' : ''}</table>
      <div class="rf-review"><span>班主任签字：____________</span><span>园务审核：____________</span></div>
    </div>`;
  };
})();
