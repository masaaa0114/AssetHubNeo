// 画面の動き。計算はしない。
// 1. 説明の吹き出し  2. タブと目次、折りたたみ  3. 右から開く「ルール・ログ」  4. データの取得

// 1. 説明の吹き出し。押して開くのはブラウザの機能で、ここは位置と、マウスを乗せた時だけ。
let pinned = null;
// 最後に分かった、データの取得の状態。
let lastState = null;

function place(note, button) {
  const box = button.getBoundingClientRect();
  const width = Math.min(360, innerWidth - 24);
  note.style.width = width + "px";
  note.style.left = Math.max(12, Math.min(box.left, innerWidth - width - 12)) + "px";
  const below = box.bottom + 6;
  const fits = below + note.offsetHeight <= innerHeight - 8;
  note.style.top = (fits ? below : Math.max(8, box.top - note.offsetHeight - 6)) + "px";
}

function show(button) {
  const note = document.getElementById(button.getAttribute("popovertarget"));
  if (!note.matches(":popover-open")) note.showPopover();
  place(note, button);
  return note;
}

for (const button of document.querySelectorAll("button.tip")) {
  const note = document.getElementById(button.getAttribute("popovertarget"));
  button.addEventListener("click", (event) => {
    // もう一度押すと閉じる。
    event.preventDefault();
    if (pinned === button && note.matches(":popover-open")) {
      note.hidePopover();
      pinned = null;
      return;
    }
    show(button);
    pinned = button;
  });
  button.addEventListener("pointerenter", (event) => {
    if (event.pointerType === "mouse" && !pinned) show(button);
  });
  button.addEventListener("pointerleave", (event) => {
    if (event.pointerType === "mouse" && pinned !== button) note.hidePopover();
  });
  note.addEventListener("toggle", (event) => {
    if (event.newState === "closed" && pinned === button) pinned = null;
  });
}

// 2. タブと目次。root の中で、key が同じ名前の部分だけを出す。
function choose(root, key, name) {
  for (const each of root.querySelectorAll(`[data-${key}]`)) {
    const isChosen = each.dataset[key] === name;
    if (each.tagName === "BUTTON") each.setAttribute(key === "pane" ? "aria-selected" : "aria-current", isChosen);
    else each.hidden = !isChosen;
  }
}

function connect(root, key) {
  const buttons = [...root.querySelectorAll(`button[data-${key}]`)];
  for (const button of buttons) {
    button.addEventListener("click", () => choose(root, key, button.dataset[key]));
  }
  const first = buttons.find((each) => "first" in each.dataset) ?? buttons[0];
  if (first) choose(root, key, first.dataset[key]);
}

for (const root of document.querySelectorAll(".tabbed")) connect(root, "pane");
for (const root of document.querySelectorAll(".chapters")) connect(root, "chapter");

// 見出しを押すとたためる項目。閉じた項目は、ほかの会社でも次に開いたときも、閉じておく。
const folds = [...document.querySelectorAll("details.fold")];

function readFolded() {
  try {
    const keys = JSON.parse(localStorage.getItem("folded") ?? "[]");
    return Array.isArray(keys) ? keys : [];
  } catch {
    return [];
  }
}

const folded = readFolded();
for (const each of folds) {
  each.open = !folded.includes(each.dataset.fold);
  each.addEventListener("toggle", () => {
    const rest = readFolded().filter((key) => key !== each.dataset.fold);
    try {
      localStorage.setItem("folded", JSON.stringify(each.open ? rest : [...rest, each.dataset.fold]));
    } catch {
      // 覚えられなくても、今の画面ではたためる。
    }
  });
}
// 目次で選んだ章と、URL の # で指した項目は、閉じてあっても開く。
for (const button of document.querySelectorAll("button[data-chapter]")) {
  button.addEventListener("click", () => {
    const chapter = button.closest(".chapters").querySelector(`section[data-chapter="${button.dataset.chapter}"]`);
    chapter.querySelector(".fold").open = true;
  });
}
function openTarget() {
  const fold = document.getElementById(location.hash.slice(1))?.querySelector(":scope > .fold");
  if (fold) fold.open = true;
}
openTarget();
addEventListener("hashchange", openTarget);

// 買値を入れた後は、章の最後の「撤退ラインと半分利確」まで動く。
// ブラウザが章の初めへ動かした後に動かす。
if (location.hash === "#exit") {
  addEventListener("load", () => {
    requestAnimationFrame(() => document.querySelector("#exit h3:last-of-type")?.scrollIntoView());
  });
}

// 価格の登録。誤りは欄の下に出し、入れた値は消さない。保存できたら計算し直す。
const targetForm = document.querySelector(".target form");
if (targetForm) connectTarget(targetForm);

function connectTarget(form) {
  const result = form.querySelector(".result");
  const button = form.querySelector("button");
  const details = form.closest("details");
  if (location.hash === "#target") details.open = true;
  const message = sessionStorage.getItem("target-saved");
  sessionStorage.removeItem("target-saved");
  if (message) {
    const line = document.createElement("p");
    line.className = "message saved";
    line.setAttribute("role", "status");
    line.textContent = message;
    details.before(line);
    line.scrollIntoView({ block: "center" });
  }
  // 価格を書き換えたら、その価格を使うという意味にする。
  for (const each of form.querySelectorAll(".target-prices input")) {
    each.addEventListener("input", () => { form.elements.mode.value = "manual"; });
  }
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    result.textContent = "";
    for (const each of form.querySelectorAll("[data-error]")) each.textContent = "";
    for (const each of form.querySelectorAll("input")) each.removeAttribute("aria-invalid");
    try {
      const response = await fetch(form.action, { method: "POST", body: new URLSearchParams(new FormData(form)) });
      const state = await response.json();
      if (state.isSaved && state.changes.length) {
        sessionStorage.setItem("target-saved", `価格を保存した（${state.changes.join("、")}）`);
        location.reload();
        return;
      }
      result.textContent = state.problem ?? (state.isSaved ? "変わった値はない" : "保存していない。赤い欄を直す");
      for (const [name, reason] of Object.entries(state.errors)) {
        form.querySelector(`[data-error="${name}"]`).textContent = reason;
        form.elements[name].setAttribute("aria-invalid", "true");
      }
    } catch {
      result.textContent = "保存できない。python -m assethub screen が動いているかを確かめる";
    }
    button.disabled = false;
  });
}

// 信用倍率のグラフ。指した日の値を凡例に出す。離れると最後の日に戻る。
for (const chart of document.querySelectorAll(".margin-chart")) {
  const hits = [...chart.querySelectorAll(".hit")];
  const plot = chart.querySelector(".plot");
  const cursor = chart.querySelector(".cursor");
  const items = [...chart.querySelectorAll(".legend li")];
  let index = hits.length - 1;
  // 幅が狭くて横に動かすときは、新しい側から見せる。
  new ResizeObserver(() => { plot.scrollLeft = plot.scrollWidth; }).observe(plot);
  const point = (next) => {
    index = Math.max(0, Math.min(hits.length - 1, next));
    const hit = hits[index];
    const x = Number(hit.getAttribute("x")) + Number(hit.getAttribute("width")) / 2;
    cursor.setAttribute("x1", x);
    cursor.setAttribute("x2", x);
    chart.querySelector(".day").textContent = hit.dataset.day;
    JSON.parse(hit.dataset.values).forEach(([ratio, balance], each) => {
      items[each].querySelector("b").textContent = ratio;
      items[each].querySelector("small").textContent = balance;
    });
  };
  hits.forEach((hit, each) => {
    hit.addEventListener("pointerenter", () => point(each));
    hit.addEventListener("click", () => point(each));
  });
  plot.addEventListener("pointerleave", (event) => {
    if (event.pointerType === "mouse") point(hits.length - 1);
  });
  plot.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    point(index + step);
  });
}

// 会社の並べ替え。比較の表の社名を引っぱるか、矢印を押すと、全部の表と一覧が同じ順になる。
// 順番はこのブラウザに覚える。選び直す欄が並びを読む前に、覚えた順にしておく。
const companyRows = [...document.querySelectorAll(".cards tr[data-code]")];
if (companyRows.length > 1) connectOrder();

function connectOrder() {
  const shown = companyRows.map((each) => each.dataset.code);
  let dragged = null;

  function readOrder() {
    try {
      const codes = JSON.parse(localStorage.getItem("order") ?? "[]");
      return Array.isArray(codes) ? codes : [];
    } catch {
      return [];
    }
  }

  // 覚えていない会社は、今の順のまま後ろに置く。
  function sortCodes(codes, order) {
    const place = (code) => (order.includes(code) ? order.indexOf(code) : order.length);
    return [...codes].sort((a, b) => place(a) - place(b));
  }

  const listHeads = (table) => [...table.querySelectorAll("thead th[data-code]")];

  function apply(order) {
    for (const table of document.querySelectorAll(".matrix")) {
      const heads = listHeads(table);
      if (!heads.length) continue;
      const codes = heads.map((each) => each.dataset.code);
      const sorted = sortCodes(codes, order);
      // 項目と中央値の列は動かさない。
      const first = heads[0].cellIndex;
      for (const row of table.rows) {
        const cells = [...row.cells].slice(first);
        row.append(...sorted.map((code) => cells[codes.indexOf(code)]));
      }
      const moved = listHeads(table);
      moved.forEach((head, index) => {
        const [left, right] = head.querySelectorAll(".move button");
        if (!left) return;
        left.disabled = index === 0;
        right.disabled = index === moved.length - 1;
      });
    }
    const body = companyRows[0].parentElement;
    body.append(...sortCodes(shown, order).map((code) => companyRows[shown.indexOf(code)]));
    const boxes = document.querySelector(".chosen-list .boxes");
    const inputs = [...boxes.querySelectorAll("input[type=checkbox]")];
    const values = inputs.map((each) => each.value);
    boxes.append(...sortCodes(values, order).map((code) => inputs[values.indexOf(code)].closest(".box")));
    // 企業の詳細から戻ったときも、同じ順にする。
    for (const link of document.querySelectorAll('main a[href^="/company?"]')) {
      const url = new URL(link.href);
      const others = sortCodes(url.searchParams.getAll("with"), order);
      url.searchParams.delete("with");
      for (const code of others) url.searchParams.append("with", code);
      link.href = url.pathname + url.search + url.hash;
    }
  }

  // code の会社を、target の会社の前か後ろへ動かす。
  function move(code, target, isAfter) {
    if (code === target) return;
    const order = sortCodes(shown, readOrder()).filter((each) => each !== code);
    order.splice(order.indexOf(target) + (isAfter ? 1 : 0), 0, code);
    const rest = readOrder().filter((each) => !order.includes(each));
    apply(order);
    try {
      localStorage.setItem("order", JSON.stringify([...order, ...rest]));
    } catch {
      // 覚えられなくても、今の画面の順と URL は変える。
    }
    const search = "?" + new URLSearchParams(order.map((each) => ["code", each]));
    history.replaceState(null, "", search);
    sessionStorage.setItem("last", search);
  }

  function clearMarks() {
    for (const each of document.querySelectorAll(".drop-before, .drop-after")) each.classList.remove("drop-before", "drop-after");
  }

  function addButton(parent, head, step) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = step < 0 ? "←" : "→";
    button.setAttribute("aria-label", `${head.querySelector("a").textContent}を${step < 0 ? "左" : "右"}へ動かす`);
    button.addEventListener("click", () => {
      const heads = listHeads(head.closest("table"));
      const next = heads[heads.indexOf(head) + step];
      if (!next) return;
      move(head.dataset.code, next.dataset.code, step > 0);
      head.scrollIntoView({ block: "nearest", inline: "nearest" });
      // 端に着いて押せなくなったら、反対の矢印に移る。
      (button.disabled ? parent.querySelector("button:enabled") : button)?.focus({ preventScroll: true });
    });
    parent.append(button);
  }

  for (const table of document.querySelectorAll(".matrix")) {
    const heads = listHeads(table);
    if (heads.length < 2) continue;
    for (const head of heads) {
      head.draggable = true;
      head.title = "引っぱると順番を変えられる";
      head.querySelector("a").draggable = false;
      const buttons = document.createElement("span");
      buttons.className = "move";
      addButton(buttons, head, -1);
      addButton(buttons, head, 1);
      head.append(buttons);
      const isAfter = (event) => {
        const box = head.getBoundingClientRect();
        return event.clientX > box.left + box.width / 2;
      };
      // 同じ表の中だけで動かす。
      const canDrop = () => dragged && dragged !== head && dragged.closest("table") === table;
      head.addEventListener("dragstart", (event) => {
        dragged = head;
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", head.dataset.code);
        head.classList.add("dragged");
      });
      head.addEventListener("dragover", (event) => {
        if (!canDrop()) return;
        event.preventDefault();
        clearMarks();
        head.classList.add(isAfter(event) ? "drop-after" : "drop-before");
      });
      head.addEventListener("dragleave", clearMarks);
      head.addEventListener("drop", (event) => {
        if (!canDrop()) return;
        event.preventDefault();
        move(dragged.dataset.code, head.dataset.code, isAfter(event));
      });
      head.addEventListener("dragend", () => {
        head.classList.remove("dragged");
        clearMarks();
        dragged = null;
      });
    }
  }
  apply(readOrder());
}

// 比べる会社を選び直す欄。「今比べている会社」に、銘柄コードか「この業種の会社を追加」で会社を足す。
// 会社の一覧は出したまま、ボタンを押すまで変えない。
const chooser = document.querySelector(".chooser");
if (chooser) connectChooser();

function connectChooser() {
  const form = chooser.querySelector("form");
  const chosen = chooser.querySelector(".chosen-list .boxes");
  const candidates = chooser.querySelector(".candidates");
  // 「この業種の会社を追加」で開いた業種。開いていなければ空。
  let sector = "";
  const codeInput = chooser.querySelector(".by-code input");
  const addCode = chooser.querySelector(".add-code");
  const codeMessage = chooser.querySelector(".code-message");
  const button = chooser.querySelector("button.main");
  const fetchChosen = chooser.querySelector(".fetch.chosen");
  const listInputs = (root) => [...root.querySelectorAll("input[type=checkbox]")];
  const find = (root, code) => listInputs(root).find((each) => each.value === code);
  const compared = listInputs(chosen).map((each) => each.value);
  // 並べ替えただけなら、同じ会社を比べているとみなす。
  const comparedKey = [...compared].sort().join(" ");
  let isRestored = false;

  function showCounts() {
    const checked = listInputs(chosen).filter((each) => each.checked);
    const lacking = checked.filter((each) => "lacking" in each.dataset);
    chooser.querySelector(".none").hidden = chosen.childElementCount > 0;
    button.textContent = checked.length ? `選んだ${checked.length}社で比べる` : "比べる会社に印を付ける";
    button.disabled = !checked.length;
    fetchChosen.hidden = !lacking.length;
    fetchChosen.textContent = `選んだうちの${lacking.length}社のデータを取得`;
    fetchChosen.dataset.codes = lacking.map((each) => each.value).join(" ");
  }

  // 途中の選び方は、企業の詳細を見ても、データを取って出し直しても残す。タブを閉じるまで。
  function keep() {
    // 戻し終わる前に覚えると、まだ戻していない会社が消える。
    if (!isRestored) return;
    const codes = listInputs(chosen).filter((each) => each.checked).map((each) => each.value);
    const draft = { compared: comparedKey, codes, sector, isOpen: chooser.open };
    sessionStorage.setItem("draft", JSON.stringify(draft));
  }

  function add(box) {
    const added = box.cloneNode(true);
    const input = added.querySelector("input");
    input.name = "code";
    input.checked = true;
    input.dataset.added = "";
    chosen.append(added);
  }

  async function readBoxes(query) {
    const response = await fetch("/pick?" + new URLSearchParams(query));
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    return page.getElementById("content");
  }

  async function showCandidates() {
    const name = sector;
    candidates.replaceChildren();
    if (!name) return;
    candidates.textContent = "読み込み中";
    let content;
    try {
      content = await readBoxes({ sector: name });
    } catch {
      candidates.textContent = "会社を読めない。python -m assethub screen が動いているかを確かめる";
      return;
    }
    // 読んでいる間に、ほかの業種を開いていたら捨てる。
    if (sector !== name) return;
    for (const input of listInputs(content)) {
      // 送るのは「今比べている会社」の印だけ。
      input.removeAttribute("name");
      input.checked = Boolean(find(chosen, input.value)?.checked);
    }
    const title = document.createElement("h3");
    title.textContent = `${name}の会社`;
    candidates.replaceChildren(title, ...content.childNodes);
    if (lastState) markBusy(lastState);
  }

  // 入力した銘柄コードの会社を「今比べている会社」に足す。全部足せたら true。
  async function addByCode() {
    const text = codeInput.value.normalize("NFKC").trim();
    if (!text) return true;
    addCode.disabled = true;
    codeMessage.textContent = "調べている";
    try {
      const content = await readBoxes({ code: text });
      const found = listInputs(content);
      if (!found.length) {
        const reason = content.querySelector(".error-reason, .alert");
        codeMessage.textContent = reason?.textContent ?? "証券コードを入れる";
        return false;
      }
      const added = [];
      const unknown = [];
      for (const input of found) {
        const box = input.closest(".box");
        const name = box.querySelector("b").textContent;
        if (name === "一覧にない") {
          unknown.push(input.value);
          continue;
        }
        const own = find(chosen, input.value);
        if (own) own.checked = true;
        else add(box);
        const same = find(candidates, input.value);
        if (same) same.checked = true;
        added.push(name);
      }
      const texts = [];
      if (added.length) texts.push(`${added.join("、")}を選んだ`);
      if (unknown.length) texts.push(`${unknown.join("、")}は会社の一覧にない`);
      codeMessage.textContent = texts.join("。");
      // 見つからなかったコードは、直せるように残す。
      codeInput.value = unknown.join(" ");
      showCounts();
      keep();
      if (lastState) markBusy(lastState);
      return !unknown.length;
    } catch {
      codeMessage.textContent = "会社を読めない。python -m assethub screen が動いているかを確かめる";
      return false;
    } finally {
      addCode.disabled = false;
    }
  }

  addCode.addEventListener("click", addByCode);
  codeInput.addEventListener("keydown", (event) => {
    // 変換の確定の Enter では足さない。
    if (event.key !== "Enter" || event.isComposing) return;
    event.preventDefault();
    addByCode();
  });
  chosen.addEventListener("change", (event) => {
    const same = find(candidates, event.target.value);
    if (same) same.checked = event.target.checked;
  });
  candidates.addEventListener("change", (event) => {
    const input = event.target;
    const own = find(chosen, input.value);
    if (!own) add(input.closest(".box"));
    else if (input.checked || !("added" in own.dataset)) own.checked = input.checked;
    else own.closest(".box").remove();
  });
  form.addEventListener("change", () => {
    showCounts();
    keep();
  });
  chooser.addEventListener("toggle", keep);
  form.addEventListener("submit", async (event) => {
    if (codeInput.value.trim()) {
      // 「追加」を押し忘れたコードも、足してから比べる。
      event.preventDefault();
      if (await addByCode()) form.requestSubmit();
      return;
    }
    // 選び終わったので、次の画面では閉じておく。
    chooser.open = false;
    sessionStorage.removeItem("draft");
  });
  for (const each of document.querySelectorAll(".add-peer")) {
    each.addEventListener("click", () => {
      chooser.open = true;
      sector = each.dataset.sector;
      showCandidates().then(() => chooser.scrollIntoView({ block: "start" }));
      keep();
    });
  }

  async function restore() {
    const draft = JSON.parse(sessionStorage.getItem("draft") ?? "null");
    // ほかの会社を比べ始めていたら、前の途中の選び方は使わない。
    if (draft?.compared !== comparedKey) return;
    chooser.open = draft.isOpen || !compared.length;
    sector = draft.sector;
    for (const input of listInputs(chosen)) input.checked = draft.codes.includes(input.value);
    const others = draft.codes.filter((code) => !compared.includes(code));
    if (others.length) {
      const content = await readBoxes(others.map((code) => ["code", code]));
      for (const code of others) {
        const box = find(content, code)?.closest(".box");
        if (box && !find(chosen, code)) add(box);
      }
    }
    await showCandidates();
  }

  showCounts();
  restore().catch(() => {}).finally(() => {
    isRestored = true;
    showCounts();
  });
}

// 左上の名前を押したときは、最後に比べた会社に戻す。このブラウザのタブを閉じるまで覚える。
if (location.pathname === "/") {
  const last = sessionStorage.getItem("last") ?? "";
  if (new URLSearchParams(location.search).has("code")) sessionStorage.setItem("last", location.search);
  else if (new URLSearchParams(last).has("code")) location.replace("/" + last);
}

// 3. 右から開く「ルール・ログ」。
const drawer = document.getElementById("drawer");
const panes = [...drawer.querySelectorAll(".pane")];
let isSaved = false;

function countChanges(pane) {
  const inputs = [...pane.querySelectorAll("input[data-saved]")];
  let count = 0;
  for (const input of inputs) {
    const isChanged = input.value !== input.dataset.saved;
    input.classList.toggle("edited", isChanged);
    if (isChanged) count += 1;
  }
  const label = pane.querySelector(".changed");
  if (label) label.textContent = count ? `${count}か所を変えた（まだ保存していない）` : "";
  return count;
}

async function load(pane, url, options) {
  pane.setAttribute("aria-busy", "true");
  try {
    const response = await fetch(url, options);
    const page = new DOMParser().parseFromString(await response.text(), "text/html");
    pane.replaceChildren(...page.getElementById("content").childNodes);
    if (options?.method === "POST" && response.ok) isSaved = true;
    drawer.querySelector(".drawer-body").scrollTop = 0;
  } catch {
    // 入れた値を消さないように、上に足すだけにする。
    pane.querySelector(".offline")?.remove();
    const message = document.createElement("p");
    message.className = "message failed offline";
    message.textContent = "サーバーにつながらない。python -m assethub screen が動いているかを確かめる";
    pane.prepend(message);
  } finally {
    pane.removeAttribute("aria-busy");
    countChanges(pane);
  }
}

function openPane(name) {
  choose(drawer, "pane", name);
  const pane = panes.find((each) => each.dataset.pane === name);
  // 変えかけのルールは、読み直して消さない。ログは毎回読み直す。
  if (pane.dataset.source && !countChanges(pane)) load(pane, pane.dataset.source);
}

for (const button of drawer.querySelectorAll("button[data-pane]")) {
  button.addEventListener("click", () => openPane(button.dataset.pane));
}
for (const link of document.querySelectorAll(".open-drawer")) {
  link.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    drawer.showModal();
    openPane(link.dataset.pane);
  });
}

function confirmClose() {
  const count = panes.reduce((sum, pane) => sum + countChanges(pane), 0);
  return !count || confirm("保存していない変更がある。閉じると消える。閉じる？");
}

function closeDrawer() {
  if (confirmClose()) drawer.close();
}

drawer.querySelector(".close").addEventListener("click", closeDrawer);
// 欄の外を押しても閉じる。
drawer.addEventListener("mousedown", (event) => {
  if (event.target === drawer) closeDrawer();
});
drawer.addEventListener("cancel", (event) => {
  if (event.target !== drawer) return;
  event.preventDefault();
  closeDrawer();
});
drawer.addEventListener("close", () => {
  for (const pane of panes) if (pane.dataset.source) pane.replaceChildren();
  // 新しいルールで計算し直す。
  if (isSaved && document.body.classList.contains("computed")) location.reload();
});
drawer.addEventListener("submit", (event) => {
  const form = event.target;
  event.preventDefault();
  const pane = form.closest(".pane");
  const body = new URLSearchParams(new FormData(form));
  if (form.method === "post") load(pane, form.action, { method: "POST", body });
  else load(pane, `${form.action}?${body}`);
});
document.addEventListener("input", (event) => {
  const root = event.target.closest(".pane, main");
  if (root && event.target.matches("input[data-saved]")) countChanges(root);
});

// 4. データの取得。裏で動くので、ほかの画面へ移っても続く。
const fetchState = document.getElementById("fetch-state");
let wasRunning = false;

function addText(parent, tag, text) {
  const element = document.createElement(tag);
  element.textContent = text;
  parent.append(element);
  return element;
}

function markBusy(state) {
  const busy = new Set([...state.running, ...state.waiting]);
  for (const button of document.querySelectorAll("button.fetch")) {
    const codes = (button.dataset.codes ?? "").split(" ").filter(Boolean);
    const isBusy = codes.length > 0 && codes.every((code) => busy.has(code));
    button.disabled = isBusy;
  }
}

function showState(state) {
  lastState = state;
  markBusy(state);
  fetchState.replaceChildren();
  fetchState.className = "";
  const isSeen = sessionStorage.getItem("fetch-seen") === state.resultId;
  fetchState.hidden = !state.isRunning && (!state.resultId || isSeen);
  if (fetchState.hidden) return;
  if (state.isRunning) {
    addText(fetchState, "b", `${state.running.length}社のデータを取得中`);
    const waiting = state.waiting.length ? `、この後に${state.waiting.length}社` : "";
    if (state.step) addText(fetchState, "span", `${state.step}：${state.done}/${state.running.length}社${waiting}`);
    addText(fetchState, "small", "1社に1分ほどかかる。ほかの画面を見ていても続く");
    return;
  }
  const failed = state.results.filter((each) => each.reasons.length);
  fetchState.className = failed.length ? "failed" : "saved";
  addText(fetchState, "b", `データの取得が終わった：成功${state.results.length - failed.length}社、失敗${failed.length}社`);
  if (failed.length) {
    const list = addText(fetchState, "ul", "");
    for (const each of failed) addText(list, "li", `${each.code}：${each.reasons.join("、")}`);
  }
  const close = addText(fetchState, "button", "閉じる");
  close.type = "button";
  close.addEventListener("click", () => {
    sessionStorage.setItem("fetch-seen", state.resultId);
    fetchState.hidden = true;
  });
}

async function askState(options) {
  let state;
  try {
    const response = await fetch("/fetch", options);
    if (!response.ok) throw new Error();
    state = await response.json();
  } catch {
    if (!options && !wasRunning) return;
    fetchState.hidden = false;
    fetchState.className = "failed";
    fetchState.textContent = "データの取得の状態が分からない。python -m assethub screen が動いているかを確かめる";
    return;
  }
  showState(state);
  if (state.isRunning) {
    if (!wasRunning || !options) setTimeout(askState, 2000);
    wasRunning = true;
  } else if (wasRunning || options) {
    wasRunning = false;
    // 取れたデータで出し直す。ルールを変えている途中なら、消さないように待つ。
    if (!drawer.open) location.reload();
  }
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("button.fetch");
  if (!button) return;
  const codes = button.dataset.codes.split(" ");
  // 取る会社は、そのまま比べられるように印を付ける。
  for (const each of document.querySelectorAll(".chooser input[type=checkbox]")) {
    if (codes.includes(each.value) && !each.checked) each.click();
  }
  button.disabled = true;
  askState({ method: "POST", body: new URLSearchParams(codes.map((code) => ["code", code])) });
});
askState();
