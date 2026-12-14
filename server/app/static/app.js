// 智摄：复制正文/图片、看片台红笔圈帧、文件选择、提交确认。没有框架，页面不依赖它也能用。
(() => {
  const csrfToken = () => document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";

  const flashDone = (button, doneText = "已复制") => {
    const label = button.querySelector("[data-label]") || button;
    if (!button._originalLabel) button._originalLabel = label.textContent;
    button.classList.add("is-done");
    label.textContent = doneText;
    clearTimeout(button._reset);
    button._reset = setTimeout(() => {
      button.classList.remove("is-done");
      label.textContent = button._originalLabel;
    }, 1600);
  };

  const copyText = async (text) => {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  };

  const copyImageUrl = async (url) => {
    if (!navigator.clipboard || !window.ClipboardItem || !window.isSecureContext) {
      throw new Error("clipboard image unsupported");
    }
    const resp = await fetch(url, { credentials: "same-origin" });
    if (!resp.ok) throw new Error("fetch failed");
    const srcBlob = await resp.blob();
    let pngBlob = srcBlob;
    if (srcBlob.type !== "image/png") {
      const bitmap = await createImageBitmap(srcBlob);
      const canvas = document.createElement("canvas");
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
      canvas.getContext("2d").drawImage(bitmap, 0, 0);
      bitmap.close();
      pngBlob = await new Promise((resolve, reject) =>
        canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("toBlob failed"))), "image/png"),
      );
    }
    await navigator.clipboard.write([new ClipboardItem({ "image/png": pngBlob })]);
  };

  document.addEventListener("click", async (event) => {
    const textBtn = event.target.closest("[data-copy]");
    if (textBtn) {
      const source = textBtn.dataset.copy.startsWith("#") ? document.querySelector(textBtn.dataset.copy) : null;
      const text = source ? (source.value ?? source.innerText) : textBtn.dataset.copy;
      try {
        await copyText(text);
        flashDone(textBtn, "已复制");
      } catch {
        flashDone(textBtn, "复制失败");
      }
      return;
    }

    const imgBtn = event.target.closest("[data-copy-image]");
    if (imgBtn) {
      const url = imgBtn.dataset.copyImage;
      try {
        await copyImageUrl(url);
        flashDone(imgBtn, "已复制");
      } catch {
        window.open(url, "_blank", "noopener");
      }
    }
  });

  // 看片台交互红笔圈帧
  const picker = document.querySelector("[data-frame-picker]");
  if (picker) {
    const endpoint = picker.dataset.framePicker;
    const total = Number(picker.dataset.totalFrames || 0);
    const summaryEl = document.querySelector("[data-frame-summary]");
    const resetBtn = document.querySelector("[data-frame-reset]");

    const buttons = () => [...picker.querySelectorAll("[data-frame-path]")];
    const renderState = (selectedList, manual) => {
      const set = new Set(selectedList);
      const showCircles = manual || selectedList.length < total;
      for (const btn of buttons()) {
        const active = showCircles && set.has(btn.dataset.framePath);
        btn.classList.toggle("mark-circle", active);
        btn.setAttribute("aria-pressed", String(set.has(btn.dataset.framePath)));
      }
      if (summaryEl) {
        if (manual) {
          summaryEl.innerHTML = `已手动圈选 <b data-frame-count>${selectedList.length}</b> 张随 Prompt 发送`;
        } else if (selectedList.length < total) {
          summaryEl.innerHTML = `已自动圈选 <b data-frame-count>${selectedList.length}</b> / ${total} 张，点击帧可调整`;
        } else {
          summaryEl.innerHTML = `共 <b data-frame-count>${total}</b> 张全发，点击帧可只发重点`;
        }
      }
      if (resetBtn) resetBtn.hidden = !manual;
    };

    const sync = async (payload) => {
      const resp = await fetch(endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken() },
        body: JSON.stringify(payload),
      });
      if (!resp.ok) return;
      const data = await resp.json();
      renderState(data.selected || [], Boolean(data.manual));
    };

    picker.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-frame-path]");
      if (!btn) return;
      const currentlyManual = resetBtn ? !resetBtn.hidden : false;
      let next;
      if (!currentlyManual && buttons().every((b) => !b.classList.contains("mark-circle"))) {
        // 首次从“全发无圈”点击某一帧，理解为开始圈选这一帧
        next = [btn.dataset.framePath];
      } else {
        const active = buttons()
          .filter((b) => b.classList.contains("mark-circle"))
          .map((b) => b.dataset.framePath);
        const path = btn.dataset.framePath;
        next = active.includes(path) ? active.filter((p) => p !== path) : [...active, path];
      }
      sync(next.length ? { paths: next } : { reset: true });
    });

    if (resetBtn) {
      resetBtn.addEventListener("click", () => sync({ reset: true }));
    }
  }

  // 新建任务页：切到“优化我的视频”才展示对标参考选择
  const refField = document.querySelector("[data-reference-field]");
  if (refField) {
    const radios = [...document.querySelectorAll('input[name="task_type"]')];
    const toggleRef = () => {
      const checked = radios.find((r) => r.checked);
      refField.hidden = !checked || checked.value !== "improve";
    };
    for (const radio of radios) radio.addEventListener("change", toggleRef);
    toggleRef();
  }

  document.addEventListener("submit", (event) => {
    const form = event.target;
    const message = form.dataset.confirm;
    if (message && !window.confirm(message)) {
      event.preventDefault();
      return;
    }
    const tooBig = [...form.querySelectorAll("input[type=file][data-max-bytes]")].find(
      (input) => input.files[0] && input.files[0].size > Number(input.dataset.maxBytes),
    );
    if (tooBig) {
      event.preventDefault();
      const limit = Math.round(Number(tooBig.dataset.maxBytes) / 1048576);
      window.alert(`文件超过 ${limit} MB 上限`);
      return;
    }
    const button = event.submitter;
    if (button && button.dataset.busy) {
      requestAnimationFrame(() => {
        button.setAttribute("aria-busy", "true");
        button.disabled = true;
        const label = button.querySelector("[data-label]") || button;
        label.textContent = button.dataset.busy;
      });
    }
  });

  for (const zone of document.querySelectorAll(".dropzone")) {
    const input = zone.querySelector("input[type=file]");
    const name = zone.querySelector(".file-name");
    const show = () => {
      if (name) name.textContent = input.files[0] ? input.files[0].name : "";
      zone.classList.toggle("has-file", Boolean(input.files[0]));
    };
    input.addEventListener("change", show);
    zone.addEventListener("dragover", () => zone.classList.add("is-over"));
    for (const type of ["dragleave", "drop"]) zone.addEventListener(type, () => zone.classList.remove("is-over"));
    window.addEventListener("pageshow", show);
  }
})();
