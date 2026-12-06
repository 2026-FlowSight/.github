$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $env:PUPPETEER_SKIP_DOWNLOAD = 'true'
    Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.mmd' | ForEach-Object {
        foreach ($extension in '.svg', '.png') {
            npx --yes --package @mermaid-js/mermaid-cli@12.2.0 mmdc -i $_.FullName -o ($_.FullName -replace '\.mmd$', $extension) -c mermaid-config.json -p puppeteer-config.json -b white -s 2
            if ($LASTEXITCODE -ne 0) { throw "Render failed: $($_.Name)" }
        }
    }
    $readmePath = Join-Path $PSScriptRoot 'README.md'
    $diagramText = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'high_level.mmd')).Trim()
    $readmeText = [IO.File]::ReadAllText($readmePath)
    $replacement = '<!-- MAIN-DIAGRAM-START -->' + [Environment]::NewLine + '```mermaid' + [Environment]::NewLine + $diagramText + [Environment]::NewLine + '```' + [Environment]::NewLine + '<!-- MAIN-DIAGRAM-END -->'
    $readmeText = [regex]::Replace($readmeText, '(?s)<!-- MAIN-DIAGRAM-START -->.*?<!-- MAIN-DIAGRAM-END -->', [System.Text.RegularExpressions.MatchEvaluator]{ param($match) $replacement })
    [IO.File]::WriteAllText($readmePath, $readmeText, [Text.UTF8Encoding]::new($false))
} finally {
    Pop-Location
}
