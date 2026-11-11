# Builds a yoraito-sync template workbook with Excel itself (COM), so the saved file is one Excel wrote.
#
# Called by yoraito_sync.excel.build_workbook:
#   powershell -File excel_builder.ps1 -SpecPath spec.json -Out C:\path\Book.xlsx
# The per-install key arrives in $env:YORAITO_KEY, never on the command line or in the spec.
# The spec lists the queries (name, M formula) and one sheet per template.
#
# For each sheet: a title, a one-line note, the query loaded as a table at A4, money columns
# formatted, total rows bold (Kind = "summary"), section headings bold, helper columns hidden.
# Every query refreshes when the file is opened. Prints one JSON line describing the result.

param(
    [Parameter(Mandatory = $true)][string]$SpecPath,
    [Parameter(Mandatory = $true)][string]$Out
)

$ErrorActionPreference = "Stop"
$spec = Get-Content -Raw -Encoding UTF8 $SpecPath | ConvertFrom-Json
$key = $env:YORAITO_KEY
if (-not $key -or $key -notmatch '^[A-Za-z0-9_-]{20,128}$') { throw "YORAITO_KEY is missing or malformed" }

$MoneyFormat = '#,##0.00;(#,##0.00);"-"'
$PercentFormat = '0.0"%";-0.0"%";"-"'

function Test-Numeric($range) {
    $values = $range.Value2
    if ($values -is [double]) { return $true }
    foreach ($v in $values) { if ($v -is [double]) { return $true } }
    return $false
}

$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false
$xl.DisplayAlerts = $false
$result = [ordered]@{ ok = $false; sheets = @() }
try {
    $wb = $xl.Workbooks.Add()
    while ($wb.Worksheets.Count -gt 1) { $wb.Worksheets.Item($wb.Worksheets.Count).Delete() }

    $null = $wb.Queries.Add("YoraitoKey", '"' + $key + '" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]')
    foreach ($q in $spec.queries) { $null = $wb.Queries.Add($q.name, $q.formula) }

    $index = 0
    foreach ($s in $spec.sheets) {
        if ($index -eq 0) { $ws = $wb.Worksheets.Item(1) }
        else { $ws = $wb.Worksheets.Add([Type]::Missing, $wb.Worksheets.Item($wb.Worksheets.Count)) }
        $index++
        $ws.Name = $s.name
        $ws.Range("A1").Value2 = $s.title
        $ws.Range("A1").Font.Bold = $true
        $ws.Range("A1").Font.Size = 14
        $ws.Range("A2").Value2 = $s.subtitle
        $ws.Range("A2").Font.Italic = $true
        $ws.Range("A2").Font.Color = 0x595959

        $conn = 'OLEDB;Provider=Microsoft.Mashup.OleDb.1;Data Source=$Workbook$;Location=' + $s.query + ';Extended Properties=""'
        $lo = $ws.ListObjects.Add(0, $conn, [Type]::Missing, 1, $ws.Range("A4"))
        $lo.Name = $s.table
        $qt = $lo.QueryTable
        $qt.CommandType = 2
        $qt.CommandText = "SELECT * FROM [" + $s.query + "]"
        $qt.BackgroundQuery = $false
        $qt.PreserveFormatting = $true
        # Excel's own resize on refresh mis-measures in a hidden instance and would undo the
        # widths set below; keep them.
        $qt.AdjustColumnWidth = $false
        $null = $qt.Refresh($false)
        $lo.TableStyle = "TableStyleLight1"

        foreach ($col in $lo.ListColumns) {
            if ($null -ne $col.DataBodyRange -and (Test-Numeric $col.DataBodyRange)) {
                # Columns named "% ..." hold percentages (94.2 means 94.2%), the rest money.
                if ($col.Name.StartsWith("%")) { $col.DataBodyRange.NumberFormat = $PercentFormat }
                else { $col.DataBodyRange.NumberFormat = $MoneyFormat }
            }
        }
        if ($s.kind_column) {
            $kindCol = $lo.ListColumns.Item($s.kind_column).Range.Column
            # INDEX(...ROW()) keeps the rule free of relative references, which COM would
            # resolve against whatever cell happens to be active.
            foreach ($kind in @("summary", "header")) {
                $rule = $lo.DataBodyRange.FormatConditions.Add(2, [Type]::Missing,
                    '=INDEX($A:$XFD,ROW(),' + $kindCol + ')="' + $kind + '"')
                $rule.Font.Bold = $true
            }
        }
        # Width from the longest text in each column (header included), with room for growth.
        foreach ($col in $lo.ListColumns) {
            $longest = 0
            foreach ($v in @($col.Range.Value2)) {
                if ($null -eq $v) { continue }
                $text = if ($v -is [double]) { "{0:N2}" -f $v } else { [string]$v }
                $longest = [Math]::Max($longest, $text.Length)
            }
            $col.Range.EntireColumn.ColumnWidth = [Math]::Min(60, [Math]::Max(10, $longest + 4))
        }
        $ws.Range("A2").WrapText = $false
        foreach ($h in $s.hide) { $lo.ListColumns.Item($h).Range.EntireColumn.Hidden = $true }

        $result.sheets += [ordered]@{ name = $s.name; table = $s.table; rows = $lo.ListRows.Count; columns = $lo.ListColumns.Count }
    }

    foreach ($c in $wb.Connections) {
        try { $c.OLEDBConnection.RefreshOnFileOpen = $true } catch { }
    }

    $about = $wb.Worksheets.Add([Type]::Missing, $wb.Worksheets.Item($wb.Worksheets.Count))
    $about.Name = "About"
    $lines = @(
        "yoraito-sync templates",
        "",
        "Company: " + $spec.tenant_id + "  (query YoraitoTenant)",
        "Data comes from yoraito-sync on this computer: http://127.0.0.1:" + $spec.port,
        "Data > Refresh All updates every sheet; the workbook also refreshes when it is opened.",
        "Look values up by the Key column (the source system's id), not by cell position: rows move when accounts are added.",
        "If refresh says the credentials are invalid, paste the install key into the YoraitoKey query: Install key... in the Yoraito Sync window, then Copy (or 'yoraito-sync key show').",
        "",
        "Built " + (Get-Date -Format "yyyy-MM-dd HH:mm")
    )
    # Range("A<n>") rather than Cells.Item(row, col), which PowerShell's COM binder mis-types.
    for ($i = 0; $i -lt $lines.Count; $i++) { $about.Range("A" + ($i + 1)).Value2 = [string]$lines[$i] }
    $about.Range("A1").Font.Bold = $true
    $about.Range("A1").Font.Size = 14

    $wb.Worksheets.Item(1).Activate()
    $wb.SaveAs($Out, 51)
    $result.ok = $true
    $result.out = $Out
}
finally {
    $xl.Workbooks | ForEach-Object { $_.Close($false) }
    $xl.Quit()
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($xl)
}
$result | ConvertTo-Json -Compress -Depth 4
