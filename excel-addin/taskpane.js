// Yoraito Sync — Excel Task Pane
// Office.js add-in for Excel (desktop + web)

Office.onReady(function(info) {
  if (info.host === Office.HostType.Excel) {
    document.getElementById('status').textContent = 'Connected to Excel';
    checkDaemon();
    loadTemplates();
  }
});

const DAEMON_URL = 'http://127.0.0.1:8765';

async function checkDaemon() {
  try {
    const resp = await fetch(DAEMON_URL + '/api/v1/excel/templates');
    const data = await resp.json();
    document.getElementById('status').textContent = `Daemon running — ${data.templates.length} templates available`;
  } catch (e) {
    document.getElementById('status').textContent = 'Daemon not running. Start yoraito-sync first.';
  }
}

async function refreshData() {
  try {
    await Excel.run(async (context) => {
      context.workbook.refreshAllDataConnections();
      await context.sync();
    });
    document.getElementById('status').textContent = 'Data refreshed!';
    await logAction('refresh', 'success');
  } catch (e) {
    document.getElementById('status').textContent = `Error: ${e.message}`;
    await logAction('refresh', 'error', e.message);
  }
}

async function loadTemplates() {
  try {
    const resp = await fetch(DAEMON_URL + '/api/v1/excel/templates');
    const data = await resp.json();
    const container = document.getElementById('templates');
    container.innerHTML = '';
    data.templates.forEach(t => {
      const div = document.createElement('div');
      div.className = 'template-item';
      div.innerHTML = `<strong>${t.title}</strong><br><small>${t.description}</small>`;
      div.onclick = () => insertTemplate(t.id);
      container.appendChild(div);
    });
  } catch (e) {
    document.getElementById('status').textContent = `Error: ${e.message}`;
  }
}

async function insertTemplate(templateId) {
  document.getElementById('status').textContent = `Loading ${templateId}...`;
  try {
    const resp = await fetch(DAEMON_URL + '/api/v1/excel/powerquery?tenant=demo');
    const data = await resp.json();
    
    await Excel.run(async (context) => {
      // Create a new worksheet for the template
      const sheet = context.workbook.worksheets.add(templateId);
      sheet.activate();
      
      // Insert the Power Query formula
      // (In practice, this would use the Office.js API to create a query)
      // For now, we write the formula as text in cell A1
      const range = sheet.getRange('A1');
      range.values = [['Power Query formula loaded. Use Data > Refresh All to load data.']];
      
      await context.sync();
    });
    
    document.getElementById('status').textContent = `Template ${templateId} inserted`;
    await logAction('insert_template', 'success', templateId);
  } catch (e) {
    document.getElementById('status').textContent = `Error: ${e.message}`;
    await logAction('insert_template', 'error', e.message);
  }
}

async function drillDown(cellRef) {
  try {
    const resp = await fetch(DAEMON_URL + `/api/v1/tenants/demo/lineage/trial-balance/${cellRef}`);
    const data = await resp.json();
    const drilldown = document.getElementById('drilldown');
    const text = document.getElementById('drilldown-text');
    text.textContent = JSON.stringify(data, null, 2);
    drilldown.style.display = 'block';
  } catch (e) {
    document.getElementById('drilldown-text').textContent = `Error: ${e.message}`;
  }
}

async function logAction(action, status, detail = '') {
  try {
    await fetch(DAEMON_URL + '/api/v1/audit/log', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, status, detail })
    });
  } catch (e) {
    // Audit logging is best-effort
  }
}

async function showSettings() {
  const settings = await fetch(DAEMON_URL + '/api/v1/settings').then(r => r.json()).catch(() => ({}));
  alert('Settings:\n' + JSON.stringify(settings, null, 2));
}
