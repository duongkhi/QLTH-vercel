/* Giao diện JavaScript thuần cho QLTH Local (Viện Vật lý) - đồng bộ theo index.html */

const API_BASE = "";
let currentToken = null;
let currentUser = null;

// ---------- Helper gọi API ----------
async function fetchApi(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...options.headers };
  if (currentToken) {
    headers["Authorization"] = "Bearer " + currentToken;
  }
  const res = await fetch(API_BASE + path, { ...options, headers });
  let data = null;
  try {
    data = await res.json();
  } catch (_) {
    data = {};
  }
  if (!res.ok) {
    const err = new Error(data.detail || "Lỗi gọi API: " + path);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

function showToast(message, type = "info") {
  const container = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = "toast " + type;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

// ---------- Xác thực ----------
function updateAuthUI() {
  const loginBtn = document.getElementById("loginOpenBtn");
  const logoutBtn = document.getElementById("logoutBtn");
  const accountCard = document.getElementById("accountCard");
  const accountName = document.getElementById("accountName");
  const accountRole = document.getElementById("accountRole");
  const authOnly = document.querySelectorAll("[data-auth-only]");

  if (currentUser && currentUser.username) {
    if (loginBtn) loginBtn.hidden = true;
    if (logoutBtn) logoutBtn.hidden = false;
    if (accountCard) accountCard.hidden = false;
    if (accountName) accountName.textContent = currentUser.username;
    if (accountRole) accountRole.textContent = (currentUser.role || "khách").toUpperCase();
    authOnly.forEach((el) => (el.hidden = false));
  } else {
    if (loginBtn) loginBtn.hidden = false;
    if (logoutBtn) logoutBtn.hidden = true;
    if (accountCard) accountCard.hidden = true;
    authOnly.forEach((el) => (el.hidden = true));
  }
}

async function doLogin(username, password) {
  const data = await fetchApi("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ username: username, password: password }),
  });
  currentToken = data.access_token;
  currentUser = data.user;
  localStorage.setItem("qlth_token", currentToken);
  localStorage.setItem("qlth_user", JSON.stringify(currentUser));
  updateAuthUI();
  showToast("Đăng nhập thành công: " + currentUser.username, "success");
  return data;
}

function doLogout() {
  currentToken = null;
  currentUser = null;
  localStorage.removeItem("qlth_token");
  localStorage.removeItem("qlth_user");
  updateAuthUI();
  showView("home");
  showToast("Đã đăng xuất.", "info");
}

// ---------- Điều hướng giữa các trang ----------
function showView(viewId) {
  document.querySelectorAll(".view").forEach((v) => {
    v.classList.remove("active-view");
  });
  const target = document.getElementById("view-" + viewId);
  if (target) {
    target.classList.add("active-view");
  }

  document.querySelectorAll(".nav-item").forEach((item) => {
    item.classList.remove("active");
    if (item.getAttribute("data-view") === viewId) {
      item.classList.add("active");
    }
  });

  const title = document.getElementById("pageTitle");
  const subtitle = document.getElementById("pageSubtitle");
  const titles = {
    profiles: ["Hồ sơ cán bộ", "Tra cứu thông tin công khai"],
    salary: ["Quản trị lương", "Biến động lương và thông báo"],
    finance: ["Tài chính & đề tài", "Ngân sách, giải ngân và chứng từ"],
    journal: ["Sản phẩm khoa học", "Công bố và danh mục chất lượng"],
    knowledge: ["Tri thức nội bộ", "Quy chế, thông tư và định mức"],
    templates: ["Thư viện biểu mẫu", "Mẫu DOCX dùng chung"],
    skills: ["Kho Skill", "Tự động hóa nghiệp vụ"],
    users: ["Quản trị người dùng", "Tài khoản và quyền công cụ"],
    data: ["Dữ liệu & cấu hình AI", "Chỉ dành cho quản trị viên"],
    settings: ["Cài đặt hồ sơ", "Thông tin cá nhân và sản phẩm"],
  };
  if (title && titles[viewId]) {
    title.textContent = titles[viewId][0];
    subtitle.textContent = titles[viewId][1];
  } else if (title) {
    title.textContent = viewId;
    subtitle.textContent = "";
  }

  const sidebar = document.getElementById("sidebar");
  if (sidebar) sidebar.classList.remove("open");
}

// ---------- Trang thông tin Viện ----------
async function loadInstituteInfo() {
  try {
    const meta = await fetchApi("/api/meta");

    const introEl = document.getElementById("instituteIntro");
    if (introEl) {
      introEl.textContent =
        "Viện Vật lý là đơn vị thành viên của Viện Hàn lâm Khoa học & Công nghệ Việt Nam, thực hiện nghiên cứu, đào tạo và ứng dụng công nghệ trong các lĩnh vực vật lý cơ bản và vật lý ứng dụng.";
    }

    const unitList = document.getElementById("unitList");
    if (unitList) {
      unitList.innerHTML = "";
      const units = meta.units || [];
      if (units.length) {
        units.forEach((unit) => {
          const card = document.createElement("article");
          card.className = "card inst-pillar";
          card.innerHTML =
            "<span class='inst-pillar-icon'>🏢</span><h3>" +
            escapeHtml(unit) +
            "</h3><p>Đơn vị trực thuộc Viện Vật lý.</p>";
          unitList.appendChild(card);
        });
      } else {
        unitList.innerHTML = "<p class='muted'>Chưa có danh sách đơn vị trực thuộc.</p>";
      }
    }
  } catch (err) {
    console.error("Không load được thông tin viện:", err);
    showToast("Không tải được thông tin viện. Vui lòng kiểm tra kết nối.", "error");
  }
}

// ---------- Hồ sơ cán bộ ----------
async function loadProfiles() {
  const list = document.getElementById("profileList");
  const search = document.getElementById("profileSearch");
  if (!list) return;
  try {
    const data = await fetchApi("/api/profiles");
    const profiles = data.profiles || [];
    const keyword = (search.value || "").toLowerCase();

    list.innerHTML = "";
    profiles.forEach((p) => {
      const ten = p.ho_va_ten || p.username || p.key || "";
      const donvi = p.don_vi_cong_tac || p.donvi || "";
      if (ten.toLowerCase().indexOf(keyword) < 0 && donvi.toLowerCase().indexOf(keyword) < 0) {
        return;
      }
      const card = document.createElement("article");
      card.className = "card profile-card";
      card.innerHTML =
        "<div class='avatar'>HS</div>" +
        "<h3>" + escapeHtml(ten) + "</h3>" +
        "<p>" + escapeHtml(donvi) + "</p>" +
        "<p class='muted'>" + escapeHtml(p.chuc_vu || "") + "</p>";
      card.onclick = () => loadPublicProfile(p.key || ten);
      list.appendChild(card);
    });
  } catch (err) {
    console.error("Không load hồ sơ:", err);
    list.innerHTML = "<p class='muted'>Không tải được danh sách hồ sơ.</p>";
    showToast("Không tải được danh sách hồ sơ.", "error");
  }
}

async function loadPublicProfile(key) {
  const container = document.getElementById("publicProfile");
  if (!container) return;
  try {
    const data = await fetchApi("/api/profiles/" + encodeURIComponent(key));
    container.innerHTML =
      "<div class='profile-header'><div class='avatar'>HS</div><div>" +
      "<h2>" + escapeHtml(data.ho_va_ten || key) + "</h2>" +
      "<p>" + escapeHtml(data.chuc_vu || "") + " · " + escapeHtml(data.don_vi_cong_tac || "") + "</p>" +
      "</div></div>" +
      "<div class='profile-section'><h3>Thông tin công khai</h3>" +
      "<div class='key-value-grid'>" +
      Object.entries(data.data || {}).map(([k, v]) =>
        "<div class='key-value'><strong>" + escapeHtml(k) + "</strong>" +
        "<p>" + escapeHtml(String(v)) + "</p></div>"
      ).join("") +
      "</div></div>";
    container.hidden = false;
  } catch (err) {
    container.innerHTML = "<p class='muted'>Không tải được chi tiết hồ sơ.</p>";
    container.hidden = false;
  }
}

// ---------- Cài đặt hồ sơ ----------
async function loadSettings() {
  const content = document.getElementById("settingsContent");
  const empty = document.getElementById("settingsEmpty");
  if (!content) return;
  try {
    const me = await fetchApi("/api/auth/me");
    const key = me.username;
    const profile = await fetchApi("/api/profiles/" + encodeURIComponent(key) + "/edit");

    empty.hidden = true;
    content.hidden = false;

    // Hiển thị các trường cơ bản
    const fields = document.getElementById("profileFields");
    if (fields) {
      fields.innerHTML = "";
      const data = profile.data || {};
      const basicFields = ["ho_va_ten", "email", "so_dien_thoai", "don_vi_cong_tac", "chuc_vu", "hoc_ham", "hoc_vi"];
      basicFields.forEach((f) => {
        const label = document.createElement("label");
        label.className = "full-field";
        label.textContent = f;
        const input = document.createElement("input");
        input.type = "text";
        input.id = "field_" + f;
        input.value = data[f] || "";
        label.appendChild(input);
        fields.appendChild(label);
      });
    }

    document.getElementById("profileExtraJson").value = JSON.stringify(data.extra || {}, null, 2);
  } catch (err) {
    empty.hidden = false;
    content.hidden = true;
  }
}

async function saveProfile() {
  const form = document.getElementById("profileForm");
  if (!form) return;
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      const me = await fetchApi("/api/auth/me");
      const key = me.username;
      const data = {};
      document.querySelectorAll("#profileFields input").forEach((inp) => {
        if (inp.id && inp.id.startsWith("field_")) {
          data[inp.id.slice(6)] = inp.value;
        }
      });
      const extraText = document.getElementById("profileExtraJson").value.trim();
      if (extraText) {
        data.extra = JSON.parse(extraText);
      }
      await fetchApi("/api/profiles/" + encodeURIComponent(key), {
        method: "PUT",
        body: JSON.stringify({ data: data, overwrite: false }),
      });
      showToast("Đã lưu hồ sơ.", "success");
    } catch (err) {
      showToast(err.message || "Không lưu được hồ sơ.", "error");
    }
  };
}

// ---------- Quản trị lương ----------
async function loadSalary() {
  const table = document.getElementById("salaryTable");
  if (!table) return;
  try {
    const data = await fetchApi("/api/salary");
    const rows = data.profiles || [];
    const canManage = data.can_manage === true;
    const keyword = (document.getElementById("salarySearch").value || "").toLowerCase();

    table.innerHTML = "";
    rows.forEach((r) => {
      const ten = r.ho_va_ten || "";
      if (ten.toLowerCase().indexOf(keyword) < 0) return;
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + escapeHtml(ten) + "</td>" +
        "<td>" + escapeHtml(r.don_vi_cong_tac || "") + "</td>" +
        "<td>" + escapeHtml(r.bac_he_so || "") + "</td>" +
        "<td>" + escapeHtml(r.tien_luong || "") + "</td>" +
        "<td>" + escapeHtml(r.thuc_nhan || "") + "</td>" +
        "<td>" + escapeHtml(r.thang || "") + "</td>" +
        "<td>" +
        (canManage
          ? "<button class='btn btn-secondary' onclick='viewSalaryDetail(\"" + escapeJs(r.key) + "\")'>Chi tiết</button>"
          : "<button class='btn btn-secondary' disabled>Chi tiết</button>") +
        "</td>";
      table.appendChild(tr);
    });
  } catch (err) {
    console.error("Không load lương:", err);
    table.innerHTML = "<tr><td class='empty-row'>Không tải được bảng lương.</td></tr>";
    showToast("Không tải được bảng lương.", "error");
  }
}

window.viewSalaryDetail = async function (key) {
  const detail = document.getElementById("salaryDetail");
  try {
    const data = await fetchApi("/api/salary/" + encodeURIComponent(key));
    const rec = data.data || {};
    detail.innerHTML =
      "<h3>Chi tiết lương: " + escapeHtml(rec.ho_va_ten || key) + "</h3>" +
      "<p>Email: " + escapeHtml(rec.email || "") + "</p>" +
      "<p>Đơn vị: " + escapeHtml(rec.don_vi_cong_tac || "") + "</p>" +
      "<p>Lương thực nhận: " + escapeHtml(rec.thuc_nhan || "") + "</p>";
    detail.hidden = false;
  } catch (err) {
    detail.innerHTML = "<p class='muted'>Không tải được chi tiết.</p>";
    detail.hidden = false;
  }
};

async function importSalaryPreview() {
  const form = document.getElementById("salaryImportForm");
  const result = document.getElementById("salaryImportForm");
  const applyBtn = document.getElementById("salaryImportApply");
  const fileInput = document.getElementById("salaryExcelFile");
  const monthInput = document.getElementById("salaryImportMonth");
  const yearInput = document.getElementById("salaryImportYear");

  if (!form || !fileInput.files[0]) {
    showToast("Vui lòng chọn file Excel.", "error");
    return;
  }
  const formData = new FormData();
  formData.append("file", fileInput.files[0]);
  formData.append("month", monthInput.value);
  formData.append("year", yearInput.value);
  formData.append("apply", "false");

  try {
    const res = await fetch(API_BASE + "/api/salary-import", {
      method: "POST",
      headers: currentToken ? { Authorization: "Bearer " + currentToken } : {},
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Không kiểm tra được thay đổi.");
    }
    const data = await res.json();
    document.getElementById("salaryImportResult").innerHTML =
      "<p class='muted'>" + (data.message || "Đã kiểm tra xong.") + "</p>";
    applyBtn.disabled = false;
    applyBtn.onclick = () => applySalaryChanges(fileInput.files[0], monthInput.value, yearInput.value);
  } catch (err) {
    showToast(err.message || "Lỗi kiểm tra Excel.", "error");
  }
}

async function applySalaryChanges(file, month, year) {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("month", month);
  formData.append("year", year);
  formData.append("apply", "true");
  try {
    const res = await fetch(API_BASE + "/api/salary-import", {
      method: "POST",
      headers: currentToken ? { Authorization: "Bearer " + currentToken } : {},
      body: formData,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Không lưu được thay đổi.");
    }
    const data = await res.json();
    document.getElementById("salaryImportResult").innerHTML =
      "<p class='toast success'>" + (data.message || "Đã lưu thay đổi.") + "</p>";
    showToast(data.message || "Đã lưu thay đổi lương.", "success");
    await loadSalary();
  } catch (err) {
    showToast(err.message || "Lỗi lưu thay đổi lương.", "error");
  }
}

// ---------- Tài chính & đề tài ----------
async function loadFinance() {
  const metrics = document.getElementById("financeMetrics");
  const table = document.getElementById("financeTable");
  if (!metrics || !table) return;
  try {
    const data = await fetchApi("/api/finance");
    const projects = data.projects || {};
    const m = data.metrics || {};

    metrics.innerHTML = "";
    Object.entries(m).forEach(([key, metric]) => {
      const card = document.createElement("div");
      card.className = "metric-card";
      card.innerHTML = "<strong>" + escapeHtml(metric.ten_de_tai || key) + "</strong>" +
        "<span>KP: " + escapeHtml(metric.kp_thuc_te || 0) + " / Lũy kế: " + escapeHtml(metric.luy_ke || 0) + "</span>";
      metrics.appendChild(card);
    });

    table.innerHTML = "";
    Object.entries(projects).forEach(([key, p]) => {
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + escapeHtml(key) + "</td>" +
        "<td>" + escapeHtml(p.ten_de_tai || "") + "</td>" +
        "<td>" + escapeHtml(p.chu_nhiem || "") + "</td>" +
        "<td>" + escapeHtml(p.kp_thuc_te || 0) + "</td>" +
        "<td>" + escapeHtml(p.luy_ke || 0) + "</td>" +
        "<td>" + escapeHtml(p.ty_le || "") + "</td>" +
        "<td><button class='btn btn-secondary'>Chi tiết</button></td>";
      table.appendChild(tr);
    });
  } catch (err) {
    console.error("Không load tài chính:", err);
    showToast("Không tải được tài chính & đề tài.", "error");
  }
}

// ---------- Sản phẩm khoa học ----------
async function loadJournal() {
  const table = document.getElementById("publicationTable");
  if (!table) return;
  try {
    const params = new URLSearchParams();
    const f = document.getElementById("publicationFilter");
    if (f) {
      const from = f.elements.namedItem("from_year");
      const to = f.elements.namedItem("to_year");
      const unit = f.elements.namedItem("unit");
      const person = f.elements.namedItem("person");
      if (from && from.value) params.append("from_year", from.value);
      if (to && to.value) params.append("to_year", to.value);
      if (unit && unit.value) params.append("unit", unit.value);
      if (person && person.value) params.append("person", person.value);
    }
    const data = await fetchApi("/api/journal/publications?" + params.toString());
    const rows = data.rows || data.publications || [];
    table.innerHTML = "";
    rows.forEach((r) => {
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + escapeHtml(r.ten_bai_bao || "") + "</td>" +
        "<td>" + escapeHtml(r.tac_gia || "") + "</td>" +
        "<td>" + escapeHtml(r.tap_chi || "") + "</td>" +
        "<td>" + escapeHtml(r.nam || "") + "</td>" +
        "<td>" + escapeHtml(r.chi_so || "") + "</td>" +
        "<td>" + escapeHtml(r.quy || "") + "</td>" +
        "<td>" + escapeHtml(r.doi || "") + "</td>";
      table.appendChild(tr);
    });
  } catch (err) {
    console.error("Không load khoa học:", err);
    showToast("Không tải được sản phẩm khoa học.", "error");
  }
}

async function searchCatalog() {
  const query = document.getElementById("catalogQuery").value;
  const table = document.getElementById("catalogTable");
  if (!table) return;
  try {
    const data = await fetchApi("/api/journal/catalog?q=" + encodeURIComponent(query));
    const rows = data.results || [];
    table.innerHTML = "";
    rows.forEach((r) => {
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + escapeHtml(r.journal_name || r.source_title || "") + "</td>" +
        "<td>" + escapeHtml(r.issn || "") + "</td>" +
        "<td>" + escapeHtml(r.chi_so || "") + "</td>" +
        "<td>" + escapeHtml(r.quy || "") + "</td>" +
        "<td>" + escapeHtml(r.nam || "") + "</td>" +
        "<td><button class='btn btn-secondary'>Chi tiết</button></td>";
      table.appendChild(tr);
    });
  } catch (err) {
    showToast("Không tìm được danh mục.", "error");
  }
}

// ---------- Tri thức nội bộ ----------
async function loadKnowledge() {
  const list = document.getElementById("knowledgeList");
  if (!list) return;
  try {
    const data = await fetchApi("/api/knowledge");
    const docs = data.documents || [];
    list.innerHTML = "";
    docs.forEach((d) => {
      const card = document.createElement("div");
      card.className = "item-card";
      card.innerHTML =
        "<h3>" + escapeHtml(d.document_name || d.key) + "</h3>" +
        "<p>" + escapeHtml(d.rule_count + " quy tắc") + "</p>" +
        "<button class='btn btn-secondary'>Xem quy tắc</button>";
      list.appendChild(card);
    });
  } catch (err) {
    showToast("Không tải được tri thức nội bộ.", "error");
  }
}

// ---------- Thư viện biểu mẫu ----------
async function loadTemplates() {
  const list = document.getElementById("templateList");
  if (!list) return;
  try {
    const data = await fetchApi("/api/templates");
    const templates = data.templates || [];
    list.innerHTML = "";
    templates.forEach((t) => {
      const card = document.createElement("div");
      card.className = "item-card";
      card.innerHTML =
        "<h3>" + escapeHtml(t.name || "") + "</h3>" +
        "<p>" + escapeHtml(t.category || "") + " · " + escapeHtml(t.description || "") + "</p>" +
        "<button class='btn btn-secondary' onclick='downloadTemplate(\"" + escapeJs(t.id || "") + "\")'>Tải về</button>";
      list.appendChild(card);
    });
  } catch (err) {
    showToast("Không tải được thư viện biểu mẫu.", "error");
  }
}

window.downloadTemplate = function (id) {
  window.location.href = API_BASE + "/api/templates/" + encodeURIComponent(id) + "/download";
};

// ---------- Kho Skill ----------
async function loadSkills() {
  const list = document.getElementById("skillList");
  if (!list) return;
  try {
    const data = await fetchApi("/api/skills");
    const skills = data.skills || [];
    list.innerHTML = "";
    skills.forEach((s) => {
      const card = document.createElement("div");
      card.className = "item-card";
      card.innerHTML =
        "<h3>" + escapeHtml(s.skill_name) + "</h3>" +
        "<p>" + escapeHtml(s.description || "") + "</p>" +
        "<p class='muted'>" + (s.can_use ? "Được sử dụng" : "Không được sử dụng") + "</p>" +
        "<button class='btn btn-secondary' " + (s.can_use ? "" : "disabled") + ">Chạy</button>";
      list.appendChild(card);
    });
  } catch (err) {
    showToast("Không tải được danh sách Skill.", "error");
  }
}

// ---------- Quản trị người dùng ----------
async function loadUsers() {
  const table = document.getElementById("userTable");
  if (!table) return;
  try {
    const data = await fetchApi("/api/users");
    const users = data.users || [];
    table.innerHTML = "";
    users.forEach((u) => {
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + escapeHtml(u.username) + "</td>" +
        "<td>" + escapeHtml(u.role || "") + "</td>" +
        "<td>" + escapeHtml(u.ho_va_ten || "") + "</td>" +
        "<td>" + escapeHtml((u.allowed_tools || []).join(", ")) + "</td>" +
        "<td><button class='btn btn-secondary'>Chi tiết</button></td>";
      table.appendChild(tr);
    });
  } catch (err) {
    showToast("Không tải được danh sách người dùng.", "error");
  }
}

// ---------- Dữ liệu & AI ----------
async function loadDataKeys() {
  const list = document.getElementById("dataKeyList");
  const search = document.getElementById("dataKeySearch");
  const editor = document.getElementById("dataEditor");
  const saveBtn = document.getElementById("dataSaveBtn");
  const deleteBtn = document.getElementById("dataDeleteBtn");
  if (!list || !editor) return;
  try {
    const data = await fetchApi("/api/data/keys");
    const keys = data.keys || [];
    const keyword = (search.value || "").toLowerCase();
    list.innerHTML = "";
    keys.forEach((k) => {
      if (k.toLowerCase().indexOf(keyword) < 0) return;
      const btn = document.createElement("button");
      btn.className = "key-button";
      btn.textContent = k;
      btn.onclick = async () => {
        document.querySelectorAll(".key-button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        try {
          const val = await fetchApi("/api/data/" + encodeURIComponent(k));
          editor.value = JSON.stringify(val.data || {}, null, 2);
          saveBtn.disabled = false;
          deleteBtn.disabled = false;
          saveBtn.onclick = async () => {
            try {
              await fetchApi("/api/data/" + encodeURIComponent(k), {
                method: "PUT",
                body: JSON.stringify({ data: JSON.parse(editor.value) }),
              });
              showToast("Đã lưu dữ liệu.", "success");
            } catch (err) {
              showToast(err.message || "Không lưu được dữ liệu.", "error");
            }
          };
          deleteBtn.onclick = async () => {
            if (!confirm("Xóa khóa '" + k + "'?")) return;
            try {
              await fetchApi("/api/data/" + encodeURIComponent(k), { method: "DELETE" });
              showToast("Đã xóa dữ liệu.", "success");
              loadDataKeys();
              editor.value = "";
              saveBtn.disabled = true;
              deleteBtn.disabled = true;
            } catch (err) {
              showToast(err.message || "Không xóa được dữ liệu.", "error");
            }
          };
        } catch (err) {
          showToast(err.message || "Không tải được nội dung khóa.", "error");
        }
      };
      list.appendChild(btn);
    });
  } catch (err) {
    showToast("Không tải được danh sách khóa dữ liệu.", "error");
  }
}

// ---------- Trợ lý AI ----------
async function sendChat() {
  const input = document.getElementById("chatInput");
  const messages = document.getElementById("chatMessages");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  const userEl = document.createElement("div");
  userEl.className = "chat-message user";
  userEl.textContent = text;
  messages.appendChild(userEl);

  try {
    const history = [];
    const data = await fetchApi("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message: text, history: history }),
    });
    const botEl = document.createElement("div");
    botEl.className = "chat-message assistant";
    botEl.textContent = data.answer || "Không có phản hồi.";
    messages.appendChild(botEl);
  } catch (err) {
    const botEl = document.createElement("div");
    botEl.className = "chat-message assistant error";
    botEl.textContent = "❌ Lỗi: " + (err.message || "Không gọi được AI.");
    messages.appendChild(botEl);
  }
  messages.scrollTop = messages.scrollHeight;
}

// ---------- Khởi tạo ----------
document.addEventListener("DOMContentLoaded", async () => {
  const savedToken = localStorage.getItem("qlth_token");
  const savedUser = localStorage.getItem("qlth_user");
  if (savedToken) currentToken = savedToken;
  if (savedUser) {
    try { currentUser = JSON.parse(savedUser); } catch (_) { currentUser = null; }
  }
  updateAuthUI();

  // Chuyển trang
  document.querySelectorAll("[data-go]").forEach((btn) => {
    btn.addEventListener("click", () => showView(btn.getAttribute("data-go")));
  });
  document.querySelectorAll(".nav-item").forEach((item) => {
    item.addEventListener("click", () => {
      const view = item.getAttribute("data-view");
      if (view) showView(view);
    });
  });

  // Đăng nhập / đăng xuất
  const loginOpenBtn = document.getElementById("loginOpenBtn");
  const authDialog = document.getElementById("authDialog");
  const authForm = document.getElementById("authForm");
  const authSubmit = document.getElementById("authSubmit");
  const logoutBtn = document.getElementById("logoutBtn");

  if (loginOpenBtn && authDialog) {
    loginOpenBtn.addEventListener("click", () => authDialog.showModal());
  }
  if (authForm) {
    authForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const username = document.getElementById("authUsername").value.trim();
      const password = document.getElementById("authPassword").value;
      try {
        await doLogin(username, password);
        authDialog.close();
        document.getElementById("authUsername").value = "";
        document.getElementById("authPassword").value = "";
      } catch (err) {
        showToast(err.message || "Đăng nhập thất bại.", "error");
      } finally {
        if (authSubmit) authSubmit.disabled = false;
      }
    });
  }
  if (logoutBtn) {
    logoutBtn.addEventListener("click", doLogout);
  }

  // Menu mobile
  const menuBtn = document.getElementById("menuBtn");
  const sidebar = document.getElementById("sidebar");
  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", () => sidebar.classList.toggle("open"));
  }

  // Theme
  const themeBtn = document.getElementById("themeBtn");
  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const html = document.documentElement;
      const isDark = html.getAttribute("data-theme") === "dark";
      html.setAttribute("data-theme", isDark ? "light" : "dark");
      themeBtn.textContent = isDark ? "🌙 Chế độ tối" : "☀️ Chế độ sáng";
    });
  }

  // Trang mặc định
  showView("home");
  await loadInstituteInfo();

  // Hồ sơ cán bộ
  const profileSearch = document.getElementById("profileSearch");
  const profileReload = document.getElementById("profileReload");
  if (profileSearch) profileSearch.addEventListener("input", loadProfiles);
  if (profileReload) profileReload.addEventListener("click", loadProfiles);

  // Cài đặt hồ sơ
  const settingsReload = document.getElementById("settingsReload");
  if (settingsReload) settingsReload.addEventListener("click", loadSettings);
  saveProfile();

  // Lương
  const salaryCreateBtn = document.getElementById("salaryCreateBtn");
  const salarySearch = document.getElementById("salarySearch");
  const salaryReload = document.getElementById("salaryReload");
  const salaryImportForm = document.getElementById("salaryImportForm");
  if (salaryCreateBtn) salaryCreateBtn.addEventListener("click", () => showToast("Chức năng tạo hồ sơ lương sẽ được bật sau.", "info"));
  if (salarySearch) salarySearch.addEventListener("input", loadSalary);
  if (salaryReload) salaryReload.addEventListener("click", loadSalary);
  if (salaryImportForm) salaryImportForm.addEventListener("submit", (e) => { e.preventDefault(); importSalaryPreview(); });

  // Tài chính
  const financeReload = document.getElementById("financeReload");
  if (financeReload) financeReload.addEventListener("click", loadFinance);

  // Khoa học
  const publicationReload = document.getElementById("publicationReload");
  const publicationFilter = document.getElementById("publicationFilter");
  const catalogSearchForm = document.getElementById("catalogSearchForm");
  const catalogUploadForm = document.getElementById("catalogUploadForm");
  if (publicationReload) publicationReload.addEventListener("click", loadJournal);
  if (publicationFilter) publicationFilter.addEventListener("submit", (e) => { e.preventDefault(); loadJournal(); });
  if (catalogSearchForm) catalogSearchForm.addEventListener("submit", (e) => { e.preventDefault(); searchCatalog(); });
  if (catalogUploadForm) {
    catalogUploadForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const file = document.getElementById("catalogFile").files[0];
      if (!file) return;
      const formData = new FormData();
      formData.append("file", file);
      try {
        const res = await fetch(API_BASE + "/api/journal/catalog/upload", {
          method: "POST",
          headers: currentToken ? { Authorization: "Bearer " + currentToken } : {},
          body: formData,
        });
        if (!res.ok) throw new Error("Không nạp được danh mục.");
        showToast("Đã nạp danh mục.", "success");
      } catch (err) {
        showToast(err.message || "Lỗi nạp danh mục.", "error");
      }
    });
  }

  // Tri thức
  const knowledgeUploadForm = document.getElementById("knowledgeUploadForm");
  if (knowledgeUploadForm) {
    knowledgeUploadForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const file = document.getElementById("knowledgeFile").files[0];
      const module = document.getElementById("knowledgeModule").value;
      if (!file) return;
      const formData = new FormData();
      formData.append("file", file);
      formData.append("module", module);
      try {
        const res = await fetch(API_BASE + "/api/knowledge/upload", {
          method: "POST",
          headers: currentToken ? { Authorization: "Bearer " + currentToken } : {},
          body: formData,
        });
        if (!res.ok) throw new Error("Không phân tích được file.");
        showToast("Đã lưu tri thức nội bộ.", "success");
        loadKnowledge();
      } catch (err) {
        showToast(err.message || "Lỗi phân tích tài liệu.", "error");
      }
    });
  }

  // Biểu mẫu
  const templateForm = document.getElementById("templateForm");
  if (templateForm) {
    templateForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const file = document.getElementById("templateFile").files[0];
      const name = document.getElementById("templateName").value;
      const category = document.getElementById("templateCategory").value;
      const description = document.getElementById("templateDescription").value;
      if (!file || !name) return;
      const formData = new FormData();
      formData.append("file", file);
      formData.append("name", name);
      formData.append("category", category);
      formData.append("description", description);
      try {
        const res = await fetch(API_BASE + "/api/templates", {
          method: "POST",
          headers: currentToken ? { Authorization: "Bearer " + currentToken } : {},
          body: formData,
        });
        if (!res.ok) throw new Error("Không lưu được biểu mẫu.");
        showToast("Đã lưu biểu mẫu.", "success");
        loadTemplates();
      } catch (err) {
        showToast(err.message || "Lỗi lưu biểu mẫu.", "error");
      }
    });
  }

  // Skill
  const skillInitializeBtn = document.getElementById("skillInitializeBtn");
  if (skillInitializeBtn) {
    skillInitializeBtn.addEventListener("click", async () => {
      try {
        const res = await fetchApi("/api/skills/initialize", { method: "POST" });
        showToast(res.message || "Đã đồng bộ Skill.", "success");
        loadSkills();
      } catch (err) {
        showToast(err.message || "Lỗi đồng bộ Skill.", "error");
      }
    });
  }

  // Người dùng
  const userCreateBtn = document.getElementById("userCreateBtn");
  const userReload = document.getElementById("userReload");
  if (userCreateBtn) userCreateBtn.addEventListener("click", () => showToast("Chức năng tạo tài khoản sẽ được bật sau.", "info"));
  if (userReload) userReload.addEventListener("click", loadUsers);

  // Dữ liệu
  const dataKeySearch = document.getElementById("dataKeySearch");
  if (dataKeySearch) dataKeySearch.addEventListener("input", loadDataKeys);

  // Chat
  const chatForm = document.getElementById("chatForm");
  const chatToggleBtn = document.getElementById("chatToggleBtn");
  const chatCloseBtn = document.getElementById("chatCloseBtn");
  const chatPanel = document.getElementById("chatPanel");
  if (chatForm) chatForm.addEventListener("submit", (e) => { e.preventDefault(); sendChat(); });
  if (chatToggleBtn && chatPanel) chatToggleBtn.addEventListener("click", () => chatPanel.classList.toggle("open"));
  if (chatCloseBtn && chatPanel) chatCloseBtn.addEventListener("click", () => chatPanel.classList.remove("open"));

  // Tải dữ liệu ban đầu theo trang hiện tại
  loadProfiles();
  loadSalary();
  loadFinance();
  loadJournal();
  loadKnowledge();
  loadTemplates();
  loadSkills();
  loadUsers();
  loadDataKeys();
});
