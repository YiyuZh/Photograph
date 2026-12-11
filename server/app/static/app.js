// 智摄：复制、文件选择、提交确认。没有框架，页面不依赖它也能用。
(() => {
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

  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy]");
    if (!button) return;
    const source = button.dataset.copy.startsWith("#") ? document.querySelector(button.dataset.copy) : null;
    const text = source ? (source.value ?? source.innerText) : button.dataset.copy;
    const label = button.querySelector("[data-label]") || button;
    const original = label.textContent;
    try {
      await copyText(text);
      button.classList.add("is-done");
      label.textContent = "已复制";
    } catch {
      label.textContent = "复制失败，请手动选择";
    }
    clearTimeout(button._reset);
    button._reset = setTimeout(() => {
      button.classList.remove("is-done");
      label.textContent = original;
    }, 1600);
  });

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
