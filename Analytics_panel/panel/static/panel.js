const period = document.querySelector(".period select");
period?.addEventListener("change", () => period.form.submit());

document.querySelectorAll(".delete").forEach(form => {
  form.addEventListener("submit", event => {
    if (!confirm("Удалить набор правил? История проверок сохранится.")) {
      event.preventDefault();
    }
  });
});

const reveal = document.querySelector("#reveal");
reveal?.addEventListener("click", () => {
  const field = document.querySelector("[name=password]");
  field.type = field.type === "password" ? "text" : "password";
  reveal.ariaLabel = field.type === "password" ? "Показать пароль" : "Скрыть пароль";
});

document.querySelector("#format")?.addEventListener("click", () => {
  const editor = document.querySelector("textarea");
  try {
    editor.value = JSON.stringify(JSON.parse(editor.value), null, 2);
  } catch (error) {
    alert("Проверьте JSON. " + error.message);
  }
});

async function updateProgress(row) {
  const state = row.querySelector("[data-state]");
  try {
    const response = await fetch("/api/files/" + row.dataset.batch, {cache: "no-store"});
    if (response.status === 401 || response.status === 404) {
      state.textContent = response.status === 401 ? "Войдите снова" : "Файл не найден";
      return;
    }
    if (!response.ok) throw new Error();
    const data = await response.json();
    row.querySelector("[data-count]").textContent = data.done + " / " + data.total +
      (data.state === "failed" ? " · прервано" : "");
    row.querySelector("[data-errors]").textContent = data.errors;
    if (data.state !== "running") {
      row.querySelector("[data-download]").hidden = false;
      state.remove();
      delete row.dataset.batch;
      if (!document.querySelector("[data-batch]")) document.querySelector("#refresh")?.remove();
      return;
    }
    state.textContent = "В работе";
  } catch {
    state.textContent = "Нет связи, повторяем…";
  }
  setTimeout(() => updateProgress(row), 3000);
}

document.querySelectorAll("[data-batch]").forEach(updateProgress);
