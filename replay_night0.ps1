$base = "https://night-watch-r.onrender.com"
$path = "tests\data\Night_Watch_Night_0.json"
$night = Get-Content $path -Raw | ConvertFrom-Json
$deliveries = $night.deliveries
Write-Host "Loaded $($deliveries.Count) deliveries"

function Canonical($obj) {
    if ($null -eq $obj) { return "null" }
    if ($obj -is [System.Collections.IDictionary]) {
        $pairs = foreach ($k in ($obj.Keys | Sort-Object)) { "`"$k`":$(Canonical $obj[$k])" }
        return "{" + ($pairs -join ",") + "}"
    }
    if ($obj -is [System.Management.Automation.PSCustomObject]) {
        $props = $obj.PSObject.Properties
        $pairs = foreach ($k in ($props.Name | Sort-Object)) { "`"$k`":$(Canonical $props[$k].Value)" }
        return "{" + ($pairs -join ",") + "}"
    }
    if ($obj -is [System.Collections.IEnumerable] -and -not ($obj -is [string])) {
        $items = foreach ($x in $obj) { Canonical $x }
        return "[" + ($items -join ",") + "]"
    }
    return ($obj | ConvertTo-Json -Compress)
}

Write-Host "Warming /health..."
Invoke-RestMethod -Uri "$base/health" | Out-Null

$passed = 0; $failed = 0; $failedSeqs = @()
foreach ($d in $deliveries) {
    $seq = $d.event.seq
    $bodyJson = $d.event | ConvertTo-Json -Depth 30 -Compress
    try {
        $resp = Invoke-RestMethod -Method Post -Uri "$base/decide" -ContentType "application/json" -Body $bodyJson
        $actual = $resp
    } catch {
        $reader = New-Object System.IO.StreamReader($_.Exception.Response.GetResponseStream())
        $actual = $reader.ReadToEnd() | ConvertFrom-Json
    }
    $c1 = Canonical $actual
    $c2 = Canonical $d.body
    if ($c1 -eq $c2) {
        $passed++
        Write-Host "seq $seq  PASS" -ForegroundColor Green
    } else {
        $failed++
        $failedSeqs += $seq
        Write-Host "seq $seq  FAIL" -ForegroundColor Red
        Write-Host "  expected: $c2"
        Write-Host "  actual:   $c1"
    }
}

Write-Host ""
Write-Host "Passed: $passed / $($passed + $failed)"
if ($failed -gt 0) { Write-Host "Failed seqs: $($failedSeqs -join ', ')" -ForegroundColor Red; exit 1 }
else { Write-Host "Night 0 replay: ALL PASS (canonical)" -ForegroundColor Green }
