param([Parameter(Mandatory = $true)][string]$HelperPath)

$ErrorActionPreference = 'Stop'
# Map each byte to one character so the ASCII edit preserves the rest of the
# installed script, including its original BOM and line endings.
$byteEncoding = [Text.Encoding]::GetEncoding(28591)
$source = $byteEncoding.GetString([IO.File]::ReadAllBytes($HelperPath))
$functionBody = [regex]::Match($source, '(?ms)^function Remove-CodexConfigToml \{\r?\n.*?^\}\r?$')
$legacyRead = '    $lines = Remove-CodexMcpTables (Get-Content -LiteralPath $configPath)'
$line = [regex]::Match($functionBody.Value, '(?m)^' + [regex]::Escape($legacyRead) + '(?=\r?$)')
if (-not $line.Success) { return }

$closingParen = $functionBody.Index + $line.Index + $legacyRead.Length - 1
$fixed = $source.Insert($closingParen, ' -Encoding UTF8')
$temporary = Join-Path ([IO.Path]::GetDirectoryName($HelperPath)) ([IO.Path]::GetRandomFileName())
try {
    [IO.File]::WriteAllBytes($temporary, $byteEncoding.GetBytes($fixed))
    [IO.File]::Replace($temporary, $HelperPath, [NullString]::Value)
} finally {
    [IO.File]::Delete($temporary)
}
