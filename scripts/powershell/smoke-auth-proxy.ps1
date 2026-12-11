# Slice A eight-step authentication/proxy smoke test.
#
# Exercises the full browser-equivalent flow through the Next.js web origin
# only (default http://127.0.0.1:3000). The API port is never called
# directly: /api/v1/* must arrive via the same-origin rewrite proxy.
# Prerequisites: API on 127.0.0.1:8000, web production server on :3000,
# local .env seeded (seed_development), DJANGO_CSRF_TRUSTED_ORIGINS set.
# Credentials are read from .env and never printed.
$ErrorActionPreference = "Stop"
$base = if ($env:MOVA_WEB_BASE_URL) { $env:MOVA_WEB_BASE_URL } else { "http://127.0.0.1:3000" }
$jar = Join-Path $env:TEMP "mova-smoke-cookies.txt"
Remove-Item $jar -ErrorAction SilentlyContinue
$envMap = @{}
Get-Content ".env" | ForEach-Object {
    if ($_ -match "^([^#=]+)=(.*)$") { $envMap[$matches[1].Trim()] = $matches[2].Trim() }
}
$email = $envMap["MOVA_DEV_ADMIN_EMAIL"]
$password = $envMap["MOVA_DEV_ADMIN_PASSWORD"]
if (-not $email -or -not $password) { throw "MOVA_DEV_ADMIN_EMAIL/PASSWORD missing from .env" }
$script:failures = 0
function Step($name, $actual, $expected) {
    if ("$actual" -eq "$expected") { "PASS $name (got $actual)" }
    else { "FAIL $name (got $actual, expected $expected)"; $script:failures++ }
}
function JarToken {
    $line = Get-Content $jar | Where-Object { $_ -match "csrftoken" } | Select-Object -Last 1
    return ($line -split "`t")[-1]
}
function Invoke-Step($method, $path, $body, $extraHeaders) {
    $args = @("-sS", "-o", "$env:TEMP\mova-smoke-body.json", "-w", "%{http_code}",
        "-b", $jar, "-c", $jar, "-X", $method, "-H", "Origin: $base")
    foreach ($h in $extraHeaders) { $args += @("-H", $h) }
    if ($body) {
        # Write the body to a file: PowerShell strips embedded double quotes
        # when passing JSON to native executables.
        $bodyFile = Join-Path $env:TEMP "mova-smoke-req.json"
        Set-Content -Path $bodyFile -Value $body -NoNewline -Encoding ascii
        $args += @("-H", "Content-Type: application/json", "--data-binary", "@$bodyFile")
    }
    $status = & curl.exe @args "$base$path"
    return $status
}
$loginBody = @{ email = $email; password = $password } | ConvertTo-Json -Compress

# 1. Anonymous session bootstrap issues the CSRF cookie.
$status = Invoke-Step "GET" "/api/v1/auth/session" $null @()
$session = Get-Content "$env:TEMP\mova-smoke-body.json" -Raw | ConvertFrom-Json
Step "1 anon session" $status 200
Step "1 authenticated=false" $session.authenticated $false
Step "1 csrftoken cookie issued" ([bool](JarToken)) $true

# 2. Login without CSRF token is rejected (trusted origin alone is not enough).
$status = Invoke-Step "POST" "/api/v1/auth/login" $loginBody @()
Step "2 login without token" $status 403

# 3. Login with CSRF token through the web origin succeeds and sets sessionid.
$status = Invoke-Step "POST" "/api/v1/auth/login" $loginBody @("X-CSRFToken: $(JarToken)")
Step "3 login with token" $status 200
$hasSession = [bool](Get-Content $jar | Where-Object { $_ -match "sessionid" })
Step "3 sessionid cookie set via proxy" $hasSession $true

# 4. Session bootstrap now reports the authenticated context.
$status = Invoke-Step "GET" "/api/v1/auth/session" $null @()
$session = Get-Content "$env:TEMP\mova-smoke-body.json" -Raw | ConvertFrom-Json
Step "4 session authenticated" $session.authenticated $true
$orgId = $session.active_organization.id
Step "4 organization context present" ([bool]$orgId) $true

# 5. State-changing request through the proxy with token + membership-matched org.
$siteBody = @{ name = "Smoke Site"; code = "SMK-" + (Get-Random -Maximum 999999) } | ConvertTo-Json -Compress
$status = Invoke-Step "POST" "/api/v1/sites" $siteBody @("X-CSRFToken: $(JarToken)", "X-Organization-ID: $orgId")
Step "5 create site via proxy" $status 201

# 6. Same request without CSRF token is rejected.
$status = Invoke-Step "POST" "/api/v1/sites" $siteBody @("X-Organization-ID: $orgId")
Step "6 create site without token" $status 403

# 7. Foreign organization selector is denied by membership validation.
$status = Invoke-Step "GET" "/api/v1/sites" $null @("X-Organization-ID: $([guid]::NewGuid())")
Step "7 foreign organization selector" $status 403

# 8. Logout with token ends the session server-side.
$status = Invoke-Step "POST" "/api/v1/auth/logout" "{}" @("X-CSRFToken: $(JarToken)")
Step "8 logout" $status 204
$status = Invoke-Step "GET" "/api/v1/auth/session" $null @()
$session = Get-Content "$env:TEMP\mova-smoke-body.json" -Raw | ConvertFrom-Json
Step "8 session after logout" $session.authenticated $false

if ($script:failures -gt 0) { "SMOKE FAILED ($($script:failures) failures)"; exit 1 }
"SMOKE PASSED (8/8 steps)"
