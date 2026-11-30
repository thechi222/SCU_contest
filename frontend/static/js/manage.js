// 管理台:帳號審核、工作核准、設備隔離與全平台使用情形(README §4.12)
import { api, ApiError, element } from "./api.js";

const POLL_INTERVAL = 10000;

const summaryBox = document.getElementById("manage-summary");
const pendingBox = document.getElementById("pending-users");
const reviewBox = document.getElementById("pending-batches");
const usersBody = document.getElementById("manage-users");
const nodesBody = document.getElementById("manage-node-list");
const jobsBody = document.getElementById("manage-jobs");
const rentalsBody = document.getElementById("manage-rentals");
const eventsBox = document.getElementById("manage-events");
const errorText = document.getElementById("manage-error");

const ROLE_TEXT = { student: "學生", staff: "教職員" };
const JOB_STATUS = {
  review: "待核准", queued: "排隊中", loading: "準備中", running: "執行中", retrying: "重新排隊",
  completed: "已完成", failed: "失敗", cancelled: "已取消", rejected: "未核准",
};
const RENTAL_STATUS = {
  queued: "排隊中", starting: "啟動中", active: "使用中", ending: "結束中",
  ended: "已結束", expired: "已到期", failed: "啟動失敗", cancelled: "已取消",
};

function metric(label, value, hint) {
  const card = element("div", "metric");
  card.append(element("p", "metric-label", label), element("p", "metric-value", String(value)));
  if (hint) card.append(element("p", "metric-hint", hint));
  return card;
}

function when(value) {
  return value ? new Date(value).toLocaleString("zh-TW") : "—";
}

async function patchUser(userId, body) {
  errorText.textContent = "";
  try {
    await api(`/api/admin/users/${userId}`, { method: "PATCH", body });
    await refresh();
  } catch (err) {
    errorText.textContent = err.message;
  }
}

function actionButton(label, userId, body) {
  const button = element("button", "link-button", label);
  button.addEventListener("click", () => patchUser(userId, body));
  return button;
}

async function patchNode(nodeId, body) {
  errorText.textContent = "";
  try {
    await api(`/api/nodes/${nodeId}`, { method: "PATCH", body });
    await refresh();
  } catch (err) {
    errorText.textContent = err.message;
  }
}

function nodeButton(label, nodeId, body, confirmText) {
  const button = element("button", "link-button", label);
  button.addEventListener("click", () => {
    if (!confirmText || window.confirm(confirmText)) patchNode(nodeId, body);
  });
  return button;
}

async function reviewBatch(batchId, action, note) {
  errorText.textContent = "";
  try {
    await api(`/api/admin/batches/${batchId}/${action}`, { method: "POST", body: { note } });
    await refresh();
  } catch (err) {
    errorText.textContent = err.message;
  }
}

function batchLine(batch) {
  const line = element("div", "node-row");
  const megabytes = (batch.total_bytes / 1024 / 1024).toFixed(1);
  const approve = element("button", "link-button", "核准");
  approve.addEventListener("click", () => reviewBatch(batch.id, "approve", ""));
  const reject = element("button", "link-button", "駁回");
  reject.addEventListener("click", () => {
    const note = window.prompt(`駁回「${batch.name}」的理由(會顯示給使用者):`, "");
    if (note !== null) reviewBatch(batch.id, "reject", note.trim());
  });
  line.append(
    element("span", "node-name", batch.name),
    element("span", "cell-muted", `${batch.user}(${batch.user_name})`),
    element("span", "cell-muted", `${batch.kind}・${batch.files} 個檔案・${megabytes} MB`),
    element("span", "cell-muted", batch.node_name ? `指定 ${batch.node_name}` : "不指定設備"),
    element("span", "cell-muted", when(batch.created_at)),
    approve,
    reject,
  );
  return line;
}

function timeInput(value, label) {
  const input = element("input");
  input.type = "time";
  input.value = value ?? "";
  input.setAttribute("aria-label", label);
  return input;
}

function nodeRow(node) {
  const row = element("tr");
  const name = element("th", null, node.name);
  name.setAttribute("scope", "row");

  const online = node.last_seen && Date.now() - new Date(node.last_seen).getTime() < 30000;
  const status = element("td");
  status.append(
    element("span", online ? "status status-online" : "status status-offline", online ? "在線" : "離線"),
    element("span", "cell-muted", node.sharing ? " 分享中" : " 未分享"),
    element("span", "cell-muted", node.local_enabled ? "・機台已允許" : "・機台未 enable"),
  );
  if (node.quarantined) {
    status.append(element("span", "status status-quarantined", "已隔離"),
                  element("p", "cell-muted", node.quarantine_reason));
  }

  const schedule = element("td");
  const start = timeInput(node.schedule_start, `${node.name} 開放開始時間`);
  const end = timeInput(node.schedule_end, `${node.name} 開放結束時間`);
  const save = element("button", "link-button", "儲存時段");
  save.addEventListener("click", () => {
    if (Boolean(start.value) !== Boolean(end.value)) {
      errorText.textContent = "開放時段的開始與結束時間需同時填寫,或同時留空代表全天開放。";
      return;
    }
    patchNode(node.id, { schedule_start: start.value || null, schedule_end: end.value || null });
  });
  schedule.append(start, element("span", "cell-muted", " – "), end, save);

  const actions = element("td");
  if (node.quarantined) {
    actions.append(nodeButton("核對後解除隔離", node.id, { quarantined: false },
                              `請先確認「${node.name}」上的工作容器已停止並移除。確定解除隔離,讓這台設備重新接單?`));
  }
  actions.append(
    nodeButton(node.sharing ? "關閉分享" : "開啟分享", node.id, { sharing: !node.sharing }),
    nodeButton(node.allow_rental ? "停止接受租借" : "接受租借", node.id, { allow_rental: !node.allow_rental }),
    nodeButton("撤銷", node.id, { revoked: true },
               `確定撤銷「${node.name}」?撤銷後該機台的憑證立即失效,需重新配對才能再接入。`),
  );

  row.append(name, element("td", "cell-muted", node.gpu_name), status, schedule, actions);
  return row;
}

function userRow(user) {
  const row = element("tr");
  const id = element("th", null, user.student_id);
  id.setAttribute("scope", "row");
  if (user.is_admin) id.append(element("span", "tag", "管理員"));

  const status = element("td");
  status.append(element("span", user.is_active ? "status status-idle" : "status status-offline",
                        user.is_active ? "已啟用" : "待核可"));

  const actions = element("td");
  actions.append(user.is_active
    ? actionButton("停用", user.id, { is_active: false })
    : actionButton("核可", user.id, { is_active: true }));
  actions.append(user.is_admin
    ? actionButton("取消管理員", user.id, { is_admin: false })
    : actionButton("設為管理員", user.id, { is_admin: true }));

  row.append(
    id,
    element("td", "cell-muted", user.name),
    element("td", "cell-muted", ROLE_TEXT[user.role] ?? user.role),
    status,
    element("td", "cell-muted", `${user.jobs_today} / ${user.jobs_total}`),
    element("td", "cell-muted", String(user.nodes_total)),
    element("td", "cell-muted", `${user.max_running} / ${user.daily_limit}`),
    element("td", "cell-muted", when(user.date_joined)),
    actions,
  );
  return row;
}

function render(data) {
  const s = data.summary;
  summaryBox.replaceChildren(
    metric("註冊帳號", s.users_total, `管理員 ${s.users_admin} 人`),
    metric("待核可", s.users_pending, s.users_pending ? "需要處理" : "目前沒有"),
    metric("待核准工作", s.jobs_review, s.jobs_review ? "需要處理" : "目前沒有"),
    metric("今日工作", s.jobs_today, `排隊 ${s.jobs_queued},執行中 ${s.jobs_running}`),
    metric("登錄設備", s.nodes_total,
           `線上 ${data.usage.nodes_online},閒置 ${data.usage.nodes_idle}` +
           (s.nodes_quarantined ? `,隔離 ${s.nodes_quarantined}` : "")),
    metric("互動式租借", s.rentals_open, "排隊與使用中合計"),
  );

  pendingBox.replaceChildren(...(data.pending_users.length
    ? [(() => {
        const list = element("div");
        for (const user of data.pending_users) {
          const line = element("div", "node-row");
          line.append(
            element("span", "node-name", `${user.student_id} ${user.name}`),
            element("span", "cell-muted", ROLE_TEXT[user.role] ?? user.role),
            element("span", "cell-muted", when(user.date_joined)),
            actionButton("核可", user.id, { is_active: true }),
          );
          list.append(line);
        }
        return list;
      })()]
    : [element("p", "empty", "目前沒有待核可的帳號。")]));

  reviewBox.replaceChildren(...(data.pending_batches.length
    ? data.pending_batches.map(batchLine)
    : [element("p", "empty", "目前沒有待核准的工作。")]));

  usersBody.replaceChildren(...data.users.map(userRow));

  // 正在編輯開放時段時不重繪,避免輸入到一半被輪詢覆蓋
  const editing = document.activeElement?.tagName === "INPUT" && nodesBody.contains(document.activeElement);
  if (!editing) {
    nodesBody.replaceChildren(...(data.nodes.length
      ? data.nodes.map(nodeRow)
      : [(() => {
          const row = element("tr");
          const cell = element("td", "empty", "目前尚無已接入的校內設備。");
          cell.colSpan = 5;
          row.append(cell);
          return row;
        })()]));
  }

  jobsBody.replaceChildren(...data.jobs.map((job) => {
    const row = element("tr");
    const time = element("th", null, when(job.created_at));
    time.setAttribute("scope", "row");
    const status = element("td");
    status.append(element("span", `status status-${job.status}`, JOB_STATUS[job.status] ?? job.status));
    row.append(
      time,
      element("td", "cell-muted", `${job.user}(${job.user_name})`),
      element("td", "cell-muted", job.filename),
      element("td", "cell-muted", job.kind),
      status,
      element("td", "cell-muted", String(job.attempt_count)),
    );
    return row;
  }));

  rentalsBody.replaceChildren(...data.rentals.map((rental) => {
    const row = element("tr");
    const time = element("th", null, when(rental.created_at));
    time.setAttribute("scope", "row");
    const status = element("td");
    status.append(element("span", `status status-${rental.status}`,
                          RENTAL_STATUS[rental.status] ?? rental.status));
    row.append(
      time,
      element("td", "cell-muted", rental.workspace_label),
      element("td", "cell-muted", `${rental.minutes} 分鐘`),
      element("td", "cell-muted", rental.node_name ?? "—"),
      status,
    );
    return row;
  }));

  eventsBox.replaceChildren(...(data.events.length
    ? data.events.map((event) => element(
        "p", "cell-muted", `${when(event.created_at)}｜${event.user ?? "—"}｜${event.message}`))
    : [element("p", "empty", "尚無事件紀錄。")]));
}

async function refresh() {
  try {
    render(await api("/api/admin/overview"));
    return true;
  } catch (err) {
    if (err instanceof ApiError && err.code === "NOT_AUTHENTICATED") {
      window.location.assign("/login/");
      return false;
    }
    if (err instanceof ApiError && err.code === "PERMISSION_DENIED") {
      errorText.textContent = "這個頁面僅限管理員使用。";
      return false;
    }
    console.error(err);
    return true;
  }
}

async function tick() {
  if (await refresh()) {
    window.setTimeout(tick, POLL_INTERVAL);
  }
}

tick();
