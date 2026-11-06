# Proves Excel desktop's Power Query can refresh from yoraito-sync with the per-install key.
#
# Needs: Windows, Excel 2016 or later, and a running daemon with the demo tenant:
#   yoraito-sync demo load
#   yoraito-sync serve
# Run:
#   $env:YORAITO_KEY = (yoraito-sync key show)   # kept out of the console output
#   powershell -File spike\excel\refresh_proof.ps1 -Out C:\path\proof.xlsx
#
# Steps: build a workbook with the two queries the daemon hands out, load the
# trial balance into a table, read it, ask the caller to change the data
# (demo variant 2), refresh, read again, then refresh with a wrong key.

param(
    [string]$Tenant = "demo",
    [int]$Port = 8765,
    [string]$Out = "",
    [string]$ChangeCommand = ""
)

$ErrorActionPreference = "Stop"
$key = $env:YORAITO_KEY
if (-not $key) { throw "Set YORAITO_KEY first (yoraito-sync key show)." }

$headers = @{ "X-Yoraito-Key" = $key }
$pq = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/excel/powerquery?tenant_id=$Tenant" -Headers $headers

function Read-Table($lo) {
    $names = @($lo.HeaderRowRange.Value2)
    $rows = @()
    foreach ($r in 1..$lo.DataBodyRange.Rows.Count) {
        $row = @{}
        foreach ($c in 1..$names.Count) { $row[$names[$c - 1]] = $lo.DataBodyRange.Cells.Item($r, $c).Value2 }
        $rows += [pscustomobject]$row
    }
    return $rows
}

function Summary($label, $rows) {
    $debit = ($rows | Measure-Object -Property debit -Sum).Sum
    $credit = ($rows | Measure-Object -Property credit -Sum).Sum
    $checking = ($rows | Where-Object { $_.account_id -eq "35" }).debit
    $rent = ($rows | Where-Object { $_.account_id -eq "7" }).debit
    "{0}: rows={1} debit={2:N2} credit={3:N2} checking={4:N2} rent={5:N2}" -f $label, $rows.Count, $debit, $credit, $checking, $rent
}

$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false
$xl.DisplayAlerts = $false
try {
    "Excel " + $xl.Version
    $wb = $xl.Workbooks.Add()
    $null = $wb.Queries.Add("YoraitoKey", $pq.key_query)
    $null = $wb.Queries.Add("TrialBalance", $pq.trial_balance_query)
    $ws = $wb.Worksheets.Item(1)
    $ws.Name = "Trial Balance"
    $conn = 'OLEDB;Provider=Microsoft.Mashup.OleDb.1;Data Source=$Workbook$;Location=TrialBalance;Extended Properties=""'
    $lo = $ws.ListObjects.Add(0, $conn, [Type]::Missing, 1, $ws.Range("A1"))
    $lo.Name = "TrialBalance"
    $qt = $lo.QueryTable
    $qt.CommandType = 2
    $qt.CommandText = "SELECT * FROM [TrialBalance]"
    $qt.BackgroundQuery = $false

    $t0 = Get-Date
    $null = $qt.Refresh($false)
    "first refresh took {0:N1}s" -f ((Get-Date) - $t0).TotalSeconds
    Summary "before" (Read-Table $lo)

    if ($ChangeCommand) {
        "changing data: $ChangeCommand"
        Invoke-Expression $ChangeCommand | Out-Host
    }
    $t0 = Get-Date
    $wb.RefreshAll()
    $xl.CalculateUntilAsyncQueriesDone()
    "Refresh All took {0:N1}s" -f ((Get-Date) - $t0).TotalSeconds
    Summary "after" (Read-Table $lo)

    if ($Out) {
        # Save before the wrong-key test so the saved workbook keeps working data.
        $wb.SaveAs($Out, 51)
        "saved $Out"
    }

    $wb.Queries.Item("YoraitoKey").Formula = '"wrong-key-wrong-key-wrong-key" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'
    try {
        $null = $qt.Refresh($false)
        "wrong key: refresh unexpectedly succeeded"
    } catch {
        "wrong key: refresh failed as expected -> " + ($_.Exception.Message -replace "\s+", " ")
    }
} finally {
    $xl.Workbooks | ForEach-Object { $_.Close($false) }
    $xl.Quit()
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($xl)
}
