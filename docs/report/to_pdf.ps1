# Opens a .docx in its own hidden Word instance, fills in any table of contents, saves it
# and exports a PDF next to it.
#   pwsh docs/report/to_pdf.ps1                                  -> docs/report/report.pdf
#   pwsh docs/report/to_pdf.ps1 -Name research_plan -Folder ..   -> docs/research_plan.pdf
param([string]$Name = "report", [string]$Folder = "")
# New-Object starts a separate Word process, so any Word window you have open is untouched.
$ErrorActionPreference = "Stop"
$dir  = Split-Path -Parent $MyInvocation.MyCommand.Path
if ($Folder) { $dir = if ([System.IO.Path]::IsPathRooted($Folder)) { $Folder } else { (Resolve-Path (Join-Path $dir $Folder)).Path } }
$docx = Join-Path $dir "$Name.docx"
$pdf  = Join-Path $dir "$Name.pdf"
$started = Get-Date
# Word works on a copy outside the synced folder: OneDrive can hold the original open
# while it syncs, and Word then refuses to save it ("read-only").
$work = Join-Path ([System.IO.Path]::GetTempPath()) ("report-" + [guid]::NewGuid())
New-Item -ItemType Directory $work | Out-Null
$wdocx = Join-Path $work "report.docx"
$wpdf  = Join-Path $work "report.pdf"
Copy-Item $docx $wdocx
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    $doc = $word.Documents.Open($wdocx, $false, $false, $false)
    foreach ($toc in $doc.TablesOfContents) { $toc.Update() }
    $doc.Fields.Update() | Out-Null
    $doc.Save()
    $doc.ExportAsFixedFormat($wpdf, 17)   # 17 = wdExportFormatPDF
    try { $doc.Close($false) } catch {}
} finally {
    try { $word.Quit() } catch {}
}
Copy-Item $wdocx $docx -Force
Copy-Item $wpdf $pdf -Force
Remove-Item $work -Recurse -Force
if ((Get-Item $pdf).LastWriteTime -lt $started) { throw "$Name.pdf was not updated" }
Write-Output "wrote $pdf"
