// Yoraito Sync — Google Sheets Add-on
// Install: Extensions → Apps Script → paste this code → Save → Refresh sheet

const DAEMON_URL = 'http://127.0.0.1:8765';

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Yoraito Sync')
    .addItem('Push Trial Balance', 'pushTrialBalance')
    .addItem('Push P&L by Month', 'pushPnlMonthly')
    .addItem('Push All Templates', 'pushAllTemplates')
    .addSeparator()
    .addItem('Refresh All', 'refreshAll')
    .addItem('Settings', 'showSettings')
    .addToUi();
}

function getApiKey() {
  return PropertiesService.getScriptProperties().getProperty('yoraito_key') || '';
}

function setApiKey() {
  const ui = SpreadsheetApp.getUi();
  const response = ui.prompt('Enter your yoraito-sync install key:', getApiKey());
  if (response.getSelectedButton() === ui.Button.OK) {
    PropertiesService.getScriptProperties().setProperty('yoraito_key', response.getResponseText());
    ui.alert('Key saved!');
  }
}

function pushTrialBalance() {
  pushReport('TrialBalance', 'Trial Balance');
}

function pushPnlMonthly() {
  pushReport('ProfitAndLoss', 'P&L by Month');
}

function pushAllTemplates() {
  const ui = SpreadsheetApp.getUi();
  const response = ui.alert('Push all templates?', 'This will create multiple sheets. Continue?', ui.ButtonSet.YES_NO);
  if (response !== ui.Button.YES) return;

  const templates = getTemplates();
  templates.forEach(t => {
    pushTemplate(t.id, t.sheet);
  });
  ui.alert('All templates pushed!');
}

function pushReport(reportName, sheetName) {
  const ui = SpreadsheetApp.getUi();
  const sheet = SpreadsheetApp.getActiveSpreadsheet();
  const targetSheet = sheet.getSheetByName(sheetName) || sheet.insertSheet(sheetName);
  targetSheet.clear();

  try {
    const resp = UrlFetchApp.fetch(DAEMON_URL + '/api/v1/tenants/demo/reports/' + reportName + '/table', {
      headers: { 'X-Yoraito-Key': getApiKey() }
    });
    const data = JSON.parse(resp.getContentText());

    // Write headers
    const headers = data.columns.map(c => c.name);
    targetSheet.appendRow(headers);

    // Write data rows
    data.rows.forEach(row => {
      const values = data.columns.map(c => row[c.name] !== undefined ? row[c.name] : '');
      targetSheet.appendRow(values);
    });

    // Format
    targetSheet.getRange(1, 1, 1, headers.length).setFontWeight('bold');
    targetSheet.autoResizeColumns(1, headers.length);

    ui.alert(reportName + ' pushed successfully!');
  } catch (e) {
    ui.alert('Error: ' + e.message + '\n\nMake sure yoraito-sync daemon is running on ' + DAEMON_URL);
  }
}

function pushTemplate(templateId, sheetName) {
  const ui = SpreadsheetApp.getUi();
  const sheet = SpreadsheetApp.getActiveSpreadsheet();
  const targetSheet = sheet.getSheetByName(sheetName) || sheet.insertSheet(sheetName);
  targetSheet.clear();

  try {
    const resp = UrlFetchApp.fetch(DAEMON_URL + '/api/v1/tenants/demo/tables/' + templateId, {
      headers: { 'X-Yoraito-Key': getApiKey() }
    });
    const data = JSON.parse(resp.getContentText());

    const headers = data.columns.map(c => c.name);
    targetSheet.appendRow(headers);

    data.rows.forEach(row => {
      const values = data.columns.map(c => row[c.name] !== undefined ? row[c.name] : '');
      targetSheet.appendRow(values);
    });

    targetSheet.getRange(1, 1, 1, headers.length).setFontWeight('bold');
    targetSheet.autoResizeColumns(1, headers.length);
  } catch (e) {
    Logger.log('Error pushing ' + templateId + ': ' + e.message);
  }
}

function getTemplates() {
  try {
    const resp = UrlFetchApp.fetch(DAEMON_URL + '/api/v1/excel/templates', {
      headers: { 'X-Yoraito-Key': getApiKey() }
    });
    return JSON.parse(resp.getContentText()).templates;
  } catch (e) {
    return [];
  }
}

function refreshAll() {
  const templates = getTemplates();
  templates.forEach(t => pushTemplate(t.id, t.sheet));
  SpreadsheetApp.getUi().alert('All templates refreshed!');
}

function showSettings() {
  setApiKey();
}
