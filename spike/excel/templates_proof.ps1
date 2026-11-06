# Checks a template workbook built by `yoraito-sync excel template` in a fresh Excel:
# refresh, read key figures, optionally change the data and refresh again, export a picture of each sheet.
#
#   powershell -File spike\excel\templates_proof.ps1 -Workbook C:\path\Reports.xlsx -PictureDir C:\path\pics `
#       -ChangeCommand "uv run yoraito-sync demo load --variant 2"

param(
    [Parameter(Mandatory = $true)][string]$Workbook,
    [string]$PictureDir = "",
    [string]$ChangeCommand = ""
)
$ErrorActionPreference = "Stop"

function Find-Row($lo, [string]$column, [string]$value) {
    $col = $lo.ListColumns.Item($column).Index
    foreach ($row in $lo.ListRows) {
        if ([string]$row.Range.Item(1, $col).Value2 -eq $value) { return $row }
    }
    return $null
}

function Value($lo, [string]$keyColumn, [string]$key, [string]$valueColumn) {
    $row = Find-Row $lo $keyColumn $key
    if ($null -eq $row) { return $null }
    return $row.Range.Item(1, $lo.ListColumns.Item($valueColumn).Index).Value2
}

function Figures($wb) {
    $tb = $wb.Worksheets.Item("Trial Balance").ListObjects.Item(1)
    $pnl = $wb.Worksheets.Item("P&L by Month").ListObjects.Item(1)
    $bs = $wb.Worksheets.Item("Balance Sheet").ListObjects.Item(1)
    $ar = $wb.Worksheets.Item("AR Aging").ListObjects.Item(1)
    $ap = $wb.Worksheets.Item("AP Aging").ListObjects.Item(1)
    "  TB Checking debit (account 35): {0:N2}" -f (Value $tb "Key" "35" "Debit")
    "  TB Rent debit (account 7): {0:N2}" -f (Value $tb "Key" "7" "Debit")
    "  P&L Services, Oct 2026 (key 1): {0:N2}" -f (Value $pnl "Key" "1" "Oct 2026")
    "  P&L Net Income, Total: {0:N2}" -f (Value $pnl "Line" "Net Income" "Total")
    "  BS TOTAL ASSETS, Oct 2026: {0:N2}" -f (Value $bs "Line" "TOTAL ASSETS" "Oct 2026")
    "  BS TOTAL LIABILITIES AND EQUITY, Oct 2026: {0:N2}" -f (Value $bs "Line" "TOTAL LIABILITIES AND EQUITY" "Oct 2026")
    "  AR TOTAL: {0:N2}   AP TOTAL: {1:N2}" -f (Value $ar "Line" "TOTAL" "Total"), (Value $ap "Line" "TOTAL" "Total")
}

$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false
$xl.DisplayAlerts = $false
try {
    $wb = $xl.Workbooks.Open($Workbook)
    "queries: " + (($wb.Queries | ForEach-Object { $_.Name }) -join ", ")
    "refresh on open: " + (($wb.Connections | ForEach-Object { $_.OLEDBConnection.RefreshOnFileOpen }) -join ", ")
    $t0 = Get-Date
    $wb.RefreshAll()
    $xl.CalculateUntilAsyncQueriesDone()
    "refreshed in {0:N1}s" -f ((Get-Date) - $t0).TotalSeconds
    "before:"
    Figures $wb

    if ($ChangeCommand) {
        Invoke-Expression $ChangeCommand | Out-Null
        $wb.RefreshAll()
        $xl.CalculateUntilAsyncQueriesDone()
        "after '$ChangeCommand':"
        Figures $wb
    }

    if ($PictureDir) {
        New-Item -ItemType Directory -Force -Path $PictureDir | Out-Null
        foreach ($ws in $wb.Worksheets) {
            if ($ws.ListObjects.Count -eq 0) { continue }
            $lo = $ws.ListObjects.Item(1)
            $last = $lo.Range.Row + $lo.Range.Rows.Count - 1
            $lastCol = 0
            foreach ($c in $lo.ListColumns) { if (-not $c.Range.EntireColumn.Hidden) { $lastCol = [Math]::Max($lastCol, $c.Range.Column) } }
            $rng = $ws.Range($ws.Cells.Item(1, 1), $ws.Cells.Item($last, $lastCol))
            $file = Join-Path $PictureDir (($ws.Name -replace '[^A-Za-z0-9]+', '-').Trim('-') + ".png")
            # Copy, add a chart, paste, export. The clipboard in a hidden Excel is not always
            # ready, which gives a blank picture of about 1 KB; try again when that happens.
            for ($attempt = 1; $attempt -le 4; $attempt++) {
                $rng.CopyPicture(1, 2) | Out-Null
                $chart = $ws.ChartObjects().Add(0, 0, $rng.Width + 8, $rng.Height + 8)
                $chart.Activate() | Out-Null
                Start-Sleep -Milliseconds (200 * $attempt)
                $chart.Chart.Paste() | Out-Null
                $chart.Chart.Export($file, "PNG") | Out-Null
                $chart.Delete()
                if ((Get-Item $file).Length -gt 5000) { break }
            }
            "picture: $file"
        }
    }
} finally {
    $xl.Workbooks | ForEach-Object { $_.Close($false) }
    $xl.Quit()
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($xl)
}
