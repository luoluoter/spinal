const ui = Object.fromEntries([
  "file", "book-title", "page-count", "page-image", "previous", "next",
  "screens", "send", "clear-ghosting", "follow", "status", "font-size", "orientation", "paper", "rotation-hint",
].map(id => [id, document.getElementById(id)]));

let book = null;
let page = 1;
let displayed = null;
let reflowAnchor = null;
let busy = false;
let screenCount = 0;

function status(message, error = false) {
  ui.status.textContent = message;
  ui.status.dataset.error = String(error);
}

function updateControls() {
  ui.file.disabled = busy;
  ui.previous.disabled = busy || !book || page <= 1;
  ui.next.disabled = busy || !book || page >= book.pages;
  ui.screens.disabled = busy || !screenCount;
  ui.send.disabled = busy || !book || !ui.screens.value;
  ui["clear-ghosting"].disabled = busy || !displayed || displayed.book_id !== book?.id ||
    displayed.layout_id !== book.layout_id || displayed.page !== page || displayed.organ_id !== ui.screens.value;
  ui.follow.disabled = busy || !ui.screens.value;
  ui["font-size"].disabled = ui.orientation.disabled = busy || !book;
}

async function api(path, body, headers = {}) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "X-Reader-Request": "1", ...headers }, body,
  };
  const response = await fetch(path, options);
  const data = response.headers.get("content-type")?.includes("application/json")
    ? await response.json() : { error: await response.text() };
  if (!response.ok) throw new Error(data.error || "操作失败");
  return data;
}

function showPage() {
  const portrait = book.rotation % 180 !== 0;
  ui["book-title"].textContent = book.title;
  ui["page-count"].textContent = `${page} / ${book.pages}`;
  ui["font-size"].value = book.font_size;
  ui.orientation.value = book.orientation;
  ui.paper.classList.toggle("portrait", portrait);
  const rotationHint = {90: "EE05 机身顺时针转 90°", 180: "EE05 机身转 180°", 270: "EE05 机身逆时针转 90°"};
  ui["rotation-hint"].textContent = rotationHint[book.rotation] || "";
  ui["rotation-hint"].hidden = book.rotation === 0;
  ui["page-image"].width = portrait ? 480 : 800;
  ui["page-image"].height = portrait ? 800 : 480;
  ui["page-image"].src = `/api/page/${book.id}/${page}?layout=${book.layout_id}`;
  updateControls();
}

async function sendPage(mode = "fast") {
  if (busy || !ui.screens.value) return;
  busy = true;
  updateControls();
  status(mode === "full" ? "EE05 正在清残影…" : `EE05 正在刷新第 ${page} 页…`);
  try {
    const args = { book_id: book.id, layout_id: book.layout_id, page,
      organ_id: ui.screens.value, refresh_mode: mode };
    const receipt = await api("/api/display", JSON.stringify(args), { "Content-Type": "application/json" });
    displayed = receipt;
    const action = mode === "full" ? "已全刷" : "已显示";
    status(`EE05 ${action}第 ${receipt.page} 页 · 刷新票据 ${receipt.ticket}`);
  } catch (error) {
    status(error.message, true);
  } finally {
    busy = false;
    updateControls();
  }
}

function turn(delta) {
  if (busy || !book || page + delta < 1 || page + delta > book.pages) return;
  page += delta;
  reflowAnchor = null;
  showPage();
  if (ui.follow.checked && ui.screens.value) void sendPage();
}

async function changeLayout() {
  if (busy || !book) return;
  const args = {
    book_id: book.id, layout_id: book.layout_id, page, anchor: reflowAnchor,
    font_size: Number(ui["font-size"].value), orientation: ui.orientation.value,
  };
  busy = true;
  updateControls();
  status("正在重新排版…");
  let changed = false;
  try {
    const view = await api("/api/layout", JSON.stringify(args), { "Content-Type": "application/json" });
    book = view.book;
    page = view.page;
    reflowAnchor = view.anchor;
    changed = true;
    status("排版已更新");
  } catch (error) {
    status(error.message, true);
  } finally {
    busy = false;
    showPage();
  }
  if (changed && ui.follow.checked && ui.screens.value) void sendPage();
}

async function openFile() {
  const file = ui.file.files[0];
  if (!file || busy) return;
  busy = true;
  updateControls();
  status("正在排版…");
  let opened = false;
  try {
    book = await api(`/api/book?filename=${encodeURIComponent(file.name)}`, file);
    page = 1;
    reflowAnchor = null;
    opened = true;
    showPage();
    status("书已打开");
  } catch (error) {
    status(error.message, true);
  } finally {
    ui.file.value = "";
    busy = false;
    updateControls();
  }
  if (opened && ui.follow.checked && ui.screens.value) void sendPage();
}

async function start() {
  try {
    const current = await api("/api/state");
    book = current.book;
    displayed = current.display;
    page = current.page || 1;
    const choices = current.screens.map(screen =>
      new Option([screen.name, screen.transport].filter(Boolean).join(" · "), screen.id));
    screenCount = choices.length;
    ui.screens.replaceChildren(...(screenCount === 1 ? choices : [
      new Option(screenCount ? "选择 EE05" : "无可用 EE05", ""), ...choices,
    ]));
    if (current.display?.book_id === book.id && current.display.layout_id === book.layout_id) {
      if (current.screens.some(screen => screen.id === current.display.organ_id)) {
        ui.screens.value = current.display.organ_id;
      }
      status(`EE05 上次确认第 ${current.display.page} 页 · 刷新票据 ${current.display.ticket}`);
    }
    if (current.error) status(current.error, true);
    showPage();
  } catch (error) {
    status(error.message, true);
  }
}

ui.file.addEventListener("change", openFile);
ui.previous.addEventListener("click", () => turn(-1));
ui.next.addEventListener("click", () => turn(1));
ui.send.addEventListener("click", () => sendPage());
ui["clear-ghosting"].addEventListener("click", () => sendPage("full"));
ui["font-size"].addEventListener("change", changeLayout);
ui.orientation.addEventListener("change", changeLayout);
ui.screens.addEventListener("change", updateControls);
document.addEventListener("keydown", event => {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
      event.target.matches("input, select, button, [contenteditable]")) return;
  if (event.key === "ArrowLeft") turn(-1);
  if (event.key === "ArrowRight") turn(1);
});

void start();
