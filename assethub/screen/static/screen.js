// 説明の吹き出し。押して開くのはブラウザの機能で、ここは次の2つだけ。
// 1. ボタンの近くに出す  2. マウスを乗せても開く
let pinned = null;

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
