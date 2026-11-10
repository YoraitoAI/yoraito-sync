// Yoraito Sync — Google Sheets Add-on
// Install: Extensions → Apps Script → paste this code

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Yoraito Sync')
    .addItem('Push Data from QuickBooks', 'pushData')
    .addItem('Refresh All', 'refreshData')
    .addItem('Settings', 'showSettings')
    .addToUi();
}

function pushData() {
  const ui = SpreadsheetApp.getUi();
  const response = ui.prompt('Enter your yoraito-sync daemon URL (default: http://127.0.0.1:8765):');
  if (response.getSelectedButton() !== ui.Button.OK) return;

  const daemonUrl = response.getResponseText() || 'http://127.0.0.1:8765';
  const sheet = SpreadsheetApp.getActiveSpreadsheet();

  try {
    // Get trial balance from daemon
    const resp = UrlFetchApp.fetch(daemonUrl + '/api/v1/tenants/demo/trial-balance', {
      headers: { 'X-Yoraito-Key': PropertiesService.getScriptProperties().getProperty('yoraito_key') || '' }
    });
    const data = JSON.parse(resp.getContentText());

    // Write to sheet
    const tbSheet = sheet.getSheetByName('Trial Balance') || sheet.insertSheet('Trial Balance');
    tbSheet.clear();
    tbSheet.appendRow(['Account', 'Debit', 'Credit', 'Balance']);
    data.rows.forEach(row => {
      tbSheet.appendRow([row.account_name, row.debit, row.credit, row.balance]);
    });

    ui.alert('Data pushed successfully!');
  } catch (e) {
    ui.alert('Error: ' + e.message + '\n\nMake sure yoraito-sync daemon is running.');
  }
}

function refreshData() {
  pushData(); // For now, refresh = push
}

function showSettings() {
  const ui = SpreadsheetApp.getUi();
  const key = PropertiesService.getScriptProperties().getProperty('yoraito_key') || '';
  const response = ui.prompt('Enter your yoraito-sync install key:', key);
  if (response.getSelectedButton() === ui.Button.OK) {
    PropertiesService.getScriptProperties().setProperty('yoraito_key', response.getResponseText());
    ui.alert('Key saved!');
  }
}
