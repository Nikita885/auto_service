(function () {
  "use strict";
  const { $, $$, el, esc, fmt, guard } = App;
  const url = "/master/finance/";
  const headings = ["Выручка", "Себестоимость", "Валовая прибыль", "Вознаграждение", "После начислений"];
  const metrics = ["revenue", "cost", "gross", "reward", "after_reward"];
  const kinds = { work: "Работа", material: "Материал работы", stock: "Запас",
    customer_material: "Материал заказчика" };
  const money = (value) => value == null ? "—" : fmt.money(value, 2);
  let generation = 0;
  let shownQuery = null;

  function cells(values, tag) {
    return "<tr>" + values.map(value => "<" + tag + ">" + esc(value) + "</" + tag + ">").join("") + "</tr>";
  }

  function table(columns, rows, title) {
    return '<div class="table-wrap" tabindex="0" role="region" aria-label="' + esc(title) +
      '"><table><thead>' + cells(columns, "th") + "</thead><tbody>" +
      rows.map(row => cells(row, "td")).join("") + "</tbody></table></div>";
  }

  function amounts(row) {
    return metrics.map(key => money(row[key]));
  }

  function render(report) {
    const names = report.employees;
    const keys = Object.keys(names).filter(key => !report.employee || key === report.employee);
    const groups = report.breakdown.map(group =>
      [group.label, ...keys.map(key => money(group.by_employee[key]?.revenue)), money(group.totals.revenue)]);
    const totals = [["Итого", ...amounts(report.totals)]];
    for (const group of report.breakdown) totals.push([group.label, ...amounts(group.totals)]);
    const documents = report.documents.map(doc => {
      const byEmployee = doc.rows.map(row => [
        row.date, row.name, names[row.employee], row.participation == null ? "—" : row.participation + "%",
        money(row.price), ...amounts(row),
      ]);
      const composition = doc.composition.map(line => [
        kinds[line.kind], line.name, line.quantity + " " + line.unit,
        money(line.price), money(line.discount), money(line.total),
        doc.composition.find(work => work.line_id === "work:" + line.work_id)?.name ?? "—",
        money(line.material_total),
        line.base_before_discount == null ? "—" :
          money(line.base_before_discount) + " / " + money(line.base_after_discount),
        (line.performers || []).filter(item =>
          !report.employee || (item.ref || "unassigned") === report.employee).map(item =>
          (item.name || "Без сотрудника") + " · " + item.participation + "% · " +
          item.accrual_type + " " + item.rate + " · " + money(item.amount)).join("; ") || "—",
      ]);
      return "<details><summary>" + esc([doc.number, doc.booking, doc.point,
        money(doc.totals.revenue)].filter(Boolean).join(" · ")) + "</summary>" +
        table(["Дата", "Строка", "Исполнитель", "Участие", "Цена", ...headings], byEmployee, "Движения") +
        "<details><summary>Состав заказ-наряда</summary>" +
        table(["Тип", "Наименование", "Количество", "Цена", "Скидка", "Сумма",
          "Связанная работа", "Материалы к работе", "База до / после скидки",
          "Начисление 1С"], composition, "Состав заказ-наряда") + "</details></details>";
    });
    const gaps = report.incomplete.length ? "<details><summary>Заказ-наряды без движений (" +
      report.incomplete.length + ")</summary>" + table(["Заказ-наряд", "Запись"],
      report.incomplete.map(item => [item.order || "—", item.booking]), "Без движений") + "</details>" : "";
    $("#finance-output").innerHTML = (documents.length ?
      '<h3>Итоги за период</h3>' + table(["Категория", ...headings], totals, "Итоги") +
      '<h3>Выручка по исполнителям</h3>' + table(["Категория", ...keys.map(key => names[key]), "Итого"], groups, "Выручка по исполнителям") +
      '<h3>Заказ-наряды</h3>' : "") + gaps + documents.join("");
  }

  function clear() {
    ++generation;
    shownQuery = null;
    $("#finance-output")?.replaceChildren();
    if ($("#finance-status")) $("#finance-status").textContent = "";
    $("#finance-form")?.reset();
    if ($("#finance-export")) $("#finance-export").disabled = true;
  }

  function open(api, points) {
    const form = $("#finance-form");
    const point = form.elements.service_point;
    const employee = form.elements.employee;
    const exportButton = $("#finance-export");
    const currentPoint = point.value;
    point.replaceChildren(el("option", { value: "", text: "Все точки" }),
      ...points.map(item => el("option", { value: item.id, text: item.name })));
    point.value = currentPoint;
    if (point.selectedIndex < 0) point.selectedIndex = 0;

    async function load(days) {
      const request = ++generation;
      const params = new URLSearchParams(new FormData(form));
      for (const [key, value] of [...params]) if (!value) params.delete(key);
      if (days) {
        params.delete("date_from");
        params.delete("date_to");
        params.set("days", days);
      }
      const status = $("#finance-status");
      shownQuery = null;
      exportButton.disabled = true;
      $("#finance-output").replaceChildren();
      status.textContent = "Загружаем отчёт…";
      const report = await guard(() => api.get(url + "?" + params));
      if (request !== generation) return;
      if (!report) { status.textContent = "Отчёт не загрузился. Повторите запрос кнопкой «Показать»."; return; }
      status.textContent = report.documents.length
        ? "Заказ-нарядов в движениях: " + report.documents.length + ". Прочерк означает, что показатель не определён."
        : "В обмене нет движений за выбранный период.";
      form.elements.date_from.value = report.period.date_from;
      form.elements.date_to.value = report.period.date_to;
      employee.replaceChildren(el("option", { value: "", text: "Все исполнители" }),
        ...Object.entries(report.employees).map(([id, name]) => el("option", { value: id, text: name })));
      if (report.employee && !report.employees[report.employee]) {
        employee.append(el("option", { value: report.employee, text: "Выбранный исполнитель" }));
      }
      employee.value = report.employee || "";
      render(report);
      params.set("date_from", report.period.date_from);
      params.set("date_to", report.period.date_to);
      params.delete("days");
      shownQuery = params.toString();
      exportButton.disabled = false;
    }
    form.onsubmit = event => { event.preventDefault(); load(); };
    form.oninput = form.onchange = () => {
      ++generation;
      shownQuery = null;
      exportButton.disabled = true;
      $("#finance-output").replaceChildren();
      $("#finance-status").textContent = "Фильтры изменились. Нажмите «Показать».";
    };
    $$("[data-finance-days]").forEach(button => { button.onclick = () => load(button.dataset.financeDays); });
    exportButton.onclick = async () => {
      if (shownQuery === null) return;
      const query = shownQuery;
      const request = generation;
      exportButton.disabled = true;
      const blob = await guard(() => api.request(url + "xlsx/?" + query, { blob: true }));
      if (request !== generation || query !== shownQuery) return;
      exportButton.disabled = false;
      if (!blob) return;
      const href = URL.createObjectURL(blob);
      el("a", { href, download: "onec-finance.xlsx" }).click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
    };
    load();
  }
  window.Finance = { open, clear };
})();
