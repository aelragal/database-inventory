"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("connection");
const status = byId("status");
const engine = byId("engine");
const filter = byId("database-filter");
const pageSize = 100;
let inventory = null;
let tableRows = [];
let page = 0;

const defaults = {
  PostgreSQL: [5432, "postgres", "Initial database", "Use a database this role can connect to."],
  Oracle: [2484, "", "Service name", "Use the CDB root service to discover pluggable databases."],
  "SQL Server": [1433, "master", "Initial database", "Use the TCP port assigned to your SQL Server instance."],
};

function configureEngine() {
  const [port, target, label, hint] = defaults[engine.value];
  const oracleTcp = engine.value === "Oracle" && form.elements.oracle_protocol.value === "tcp";
  byId("port").value = oracleTcp ? 1521 : port;
  byId("target").value = target;
  byId("target").placeholder = engine.value === "Oracle" ? "orcl.example.com" : target;
  byId("target-label").textContent = label;
  byId("target-hint").textContent = hint;
  byId("postgres-options").hidden = engine.value !== "PostgreSQL";
  byId("oracle-options").hidden = engine.value !== "Oracle";
  byId("sql-options").hidden = engine.value !== "SQL Server";
}

function setStatus(message, error = false) {
  status.textContent = message;
  status.hidden = !message;
  status.classList.toggle("error", error);
}

function appendRow(parent, values) {
  const row = parent.insertRow();
  for (const value of values) {
    row.insertCell().textContent = value;
  }
}

function showPage() {
  const body = byId("tables");
  body.replaceChildren();
  const start = page * pageSize;
  for (const row of tableRows.slice(start, start + pageSize)) {
    appendRow(body, row);
  }
  byId("table-scroll").hidden = tableRows.length === 0;
  byId("empty-tables").hidden = tableRows.length > 0;
  byId("empty-tables").textContent = "No tables listed for this selection.";
  byId("pagination").hidden = tableRows.length <= pageSize;
  byId("previous").disabled = page === 0;
  byId("next").disabled = start + pageSize >= tableRows.length;
  byId("page-label").textContent = (start + 1) + "–" +
    Math.min(start + pageSize, tableRows.length) + " of " + tableRows.length;
}

function filterTables() {
  tableRows = [];
  const selected = filter.value === "" ? inventory.databases : [inventory.databases[Number(filter.value)]];
  for (const db of selected) {
    for (const table of db.tables) {
      tableRows.push([db.name, table.schema_name, table.name, table.kind]);
    }
  }
  page = 0;
  showPage();
}

function showInventory(result) {
  byId("scope").textContent = result.scope;
  byId("database-count").textContent = result.databases.length;
  byId("scanned-count").textContent = result.databases.filter((db) => db.status === "Scanned").length;
  byId("table-count").textContent = result.databases.reduce((count, db) => count + db.tables.length, 0);
  const notes = byId("notes");
  notes.replaceChildren();
  for (const note of result.notes) {
    const item = document.createElement("li");
    item.textContent = note;
    notes.append(item);
  }
  const databaseRows = byId("databases");
  databaseRows.replaceChildren();
  filter.replaceChildren(new Option("All databases", ""));
  result.databases.forEach((db, index) => {
    appendRow(databaseRows, [db.name, db.kind, db.availability, db.status,
      db.status === "Scanned" ? db.tables.length : "—", db.detail]);
    filter.add(new Option(db.name, String(index)));
  });
  inventory = result;
  filterTables();
  byId("results").hidden = false;
  byId("scope").hidden = false;
  byId("exports").hidden = false;
}

async function postJson(path, data) {
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(data),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.error || "The request failed. Check the connection settings and try again.");
  }
  return response;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = byId("submit");
  const fields = Object.fromEntries(new FormData(form));
  fields.port = Number(fields.port);
  fields.include_system = form.elements.include_system.checked;
  fields.sql_trust_certificate = form.elements.sql_trust_certificate.checked;
  form.elements.password.value = "";
  submit.disabled = true;
  inventory = null;
  byId("results").hidden = true;
  byId("scope").hidden = true;
  byId("exports").hidden = true;
  setStatus("Discovering databases and tables…");
  try {
    const response = await postJson("/api/discover", fields);
    showInventory(await response.json());
    const scanned = inventory.databases.filter((db) => db.status === "Scanned").length;
    setStatus(scanned + " of " + inventory.databases.length + " databases or containers scanned.");
  } catch (error) {
    setStatus(error.message, true);
  } finally {
    submit.disabled = false;
  }
});

byId("exports").addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-export]");
  if (!button || !inventory) return;
  const filetype = button.dataset.export;
  const currentInventory = inventory;
  button.disabled = true;
  try {
    const response = await postJson("/api/export/" + filetype, currentInventory);
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = "database_inventory." + filetype;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    if (inventory === currentInventory) setStatus(error.message, true);
  } finally {
    button.disabled = false;
  }
});

engine.addEventListener("change", configureEngine);
byId("oracle-options").querySelector("select").addEventListener("change", (event) => {
  if (["1521", "2484"].includes(byId("port").value)) {
    byId("port").value = event.target.value === "tcps" ? 2484 : 1521;
  }
});
filter.addEventListener("change", filterTables);
byId("previous").addEventListener("click", () => { page -= 1; showPage(); });
byId("next").addEventListener("click", () => { page += 1; showPage(); });
configureEngine();
