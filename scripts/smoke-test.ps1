Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$BaseUrl = "http://localhost:8000"
$AdminUser = if ($env:ADMIN_USERNAME) { $env:ADMIN_USERNAME } else { "admin" }
$AdminPassword = if ($env:ADMIN_PASSWORD) { $env:ADMIN_PASSWORD } else { "dev-only-admin-password-1234" }
$BucketName = if ($env:R2_BUCKET_NAME) { $env:R2_BUCKET_NAME } else { "contact-formatter-dev" }

$TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("br-contact-smoke-" + [System.Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TempDir | Out-Null
$CookieJar = Join-Path $TempDir "cookies.txt"

function Assert-Condition {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) {
        throw "SMOKE TEST FAILED: $Message"
    }
}

function Invoke-CurlStatus {
    param([string[]]$CurlArgs)
    $status = & curl.exe -sS @CurlArgs -w "%{http_code}"
    if ($LASTEXITCODE -ne 0) {
        throw "curl.exe failed with exit code $LASTEXITCODE"
    }
    return [int]$status.Trim()
}

try {
    Write-Host "==> Starting clean Docker Compose stack (app + RustFS S3)..." -ForegroundColor Cyan
    docker compose down -v | Out-Null
    docker compose up --build -d
    Assert-Condition ($LASTEXITCODE -eq 0) "docker compose up failed"

    Write-Host "==> Waiting for GET /health to return UP..." -ForegroundColor Cyan
    $healthy = $false
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $resp = Invoke-RestMethod -Uri "$BaseUrl/health" -TimeoutSec 2
            if ($resp.status -eq "UP") {
                $healthy = $true
                break
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    Assert-Condition $healthy "Application did not report status UP on /health"

    Write-Host "==> Ensuring local S3 bucket '$BucketName' exists inside RustFS..." -ForegroundColor Cyan
    $bucketScript = @"
import os, boto3
from botocore.config import Config
from botocore.exceptions import ClientError

s3 = boto3.client(
    's3',
    endpoint_url=os.environ['R2_ENDPOINT_URL'],
    region_name='auto',
    aws_access_key_id=os.environ['R2_ACCESS_KEY_ID'],
    aws_secret_access_key=os.environ['R2_SECRET_ACCESS_KEY'],
    config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}),
)
bucket = os.environ['R2_BUCKET_NAME']
try:
    s3.head_bucket(Bucket=bucket)
except ClientError:
    s3.create_bucket(Bucket=bucket)
print('BUCKET_READY', bucket)
"@
    $bucketOut = docker compose exec -T app python -c $bucketScript
    Assert-Condition ($LASTEXITCODE -eq 0 -and ($bucketOut -match "BUCKET_READY")) "Failed to prepare RustFS bucket: $bucketOut"

    Write-Host "==> Checking auth protection (401 on API, 200 on /login and logo)..." -ForegroundColor Cyan
    $unauthBody = Join-Path $TempDir "unauth.json"
    $code = Invoke-CurlStatus @("-o", $unauthBody, "$BaseUrl/api/r2/tags")
    Assert-Condition ($code -eq 401) "Expected 401 on unauthenticated /api/r2/tags, got $code"

    $loginHtml = Join-Path $TempDir "login.html"
    $code = Invoke-CurlStatus @("-o", $loginHtml, "$BaseUrl/login")
    Assert-Condition ($code -eq 200) "Expected 200 on /login, got $code"
    Assert-Condition ((Get-Content $loginHtml -Raw) -match "logo.svg") "Login page missing logo"

    $logoOut = Join-Path $TempDir "logo.svg"
    $code = Invoke-CurlStatus @("-o", $logoOut, "$BaseUrl/static/assets/logo.svg")
    Assert-Condition ($code -eq 200 -and (Get-Item $logoOut).Length -gt 200) "Static logo failed to load"

    Write-Host "==> Authenticating via POST /login..." -ForegroundColor Cyan
    $code = Invoke-CurlStatus @(
        "-c", $CookieJar,
        "-X", "POST",
        "-d", "username=$AdminUser&password=$AdminPassword",
        "-o", (Join-Path $TempDir "login-post.txt"),
        "$BaseUrl/login"
    )
    Assert-Condition ($code -eq 303) "Expected 303 on POST /login, got $code"

    $dashHtml = Join-Path $TempDir "dash.html"
    $code = Invoke-CurlStatus @("-b", $CookieJar, "-o", $dashHtml, "$BaseUrl/")
    Assert-Condition ($code -eq 200) "Expected 200 on authenticated GET /, got $code"
    Assert-Condition ((Get-Content $dashHtml -Raw) -match "Limpar telefones") "Dashboard missing expected UI"

    Write-Host "==> Testing POST /api/preview (semicolon CSV)..." -ForegroundColor Cyan
    $csv1 = Join-Path $TempDir "lote1.csv"
    [System.IO.File]::WriteAllText($csv1, "Nome;WhatsApp;Valor`nAlice Exemplo;5511900001001;R$ 1.234,56`nFixo;(34) 3234-5678;10.5`n", [System.Text.UTF8Encoding]::new($false))
    $previewOut = Join-Path $TempDir "preview.json"
    $code = Invoke-CurlStatus @("-b", $CookieJar, "-F", "file=@$csv1", "-o", $previewOut, "$BaseUrl/api/preview")
    Assert-Condition ($code -eq 200) "Expected 200 on /api/preview, got $code"
    $preview = Get-Content $previewOut -Raw | ConvertFrom-Json
    Assert-Condition ($preview.delimiter -eq ";" -and $preview.phone_column -eq 1 -and $preview.currency_column -eq 2) "Unexpected preview detection"

    Write-Host "==> Testing POST /api/process (phones mode -> ZIP)..." -ForegroundColor Cyan
    $zip1 = Join-Path $TempDir "result1.zip"
    $headers1 = Join-Path $TempDir "headers1.txt"
    $code = Invoke-CurlStatus @(
        "-b", $CookieJar,
        "-D", $headers1,
        "-F", "primary_file=@$csv1",
        "-F", "export_format=csv",
        "-F", "currency_column=-1",
        "-o", $zip1,
        "$BaseUrl/api/process"
    )
    Assert-Condition ($code -eq 200) "Expected 200 on phone /api/process, got $code"
    Assert-Condition ((Get-Item $zip1).Length -gt 50) "Expected non-empty ZIP result"

    Write-Host "==> Testing R2/S3 Parquet save, list, preview, direct tag cross-reference, and download..." -ForegroundColor Cyan
    $save1 = Join-Path $TempDir "save1.json"
    $code = Invoke-CurlStatus @(
        "-b", $CookieJar,
        "-F", "file=@$zip1",
        "-F", "tag=Clientes VIP 2026",
        "-F", "file_type=zip",
        "-F", "has_header=true",
        "-o", $save1,
        "$BaseUrl/api/r2/save"
    )
    Assert-Condition ($code -eq 200) "Expected 200 on /api/r2/save, got $code"
    $saveData = Get-Content $save1 -Raw | ConvertFrom-Json
    Assert-Condition ($saveData.tag -eq "clientes-vip-2026") "Expected normalized tag 'clientes-vip-2026'"

    $tagsOut = Join-Path $TempDir "tags.json"
    $code = Invoke-CurlStatus @("-b", $CookieJar, "-o", $tagsOut, "$BaseUrl/api/r2/tags")
    Assert-Condition ($code -eq 200) "Expected 200 on /api/r2/tags, got $code"
    $tagsData = Get-Content $tagsOut -Raw | ConvertFrom-Json
    Assert-Condition ($tagsData.tags -contains "clientes-vip-2026") "Saved tag not returned by /api/r2/tags"

    $tagPrevOut = Join-Path $TempDir "tag-preview.json"
    $code = Invoke-CurlStatus @("-b", $CookieJar, "-o", $tagPrevOut, "$BaseUrl/api/r2/tags/clientes-vip-2026/preview")
    Assert-Condition ($code -eq 200) "Expected 200 on tag preview, got $code"

    # Cross-reference new list directly against saved tag clientes-vip-2026
    $csv2 = Join-Path $TempDir "lote2.csv"
    [System.IO.File]::WriteAllText($csv2, "Nome,Telefone`nAlice Exemplo,5511900001001`nCarlos,5511900001002`n", [System.Text.UTF8Encoding]::new($false))
    $zip2 = Join-Path $TempDir "result2.zip"
    $headers2 = Join-Path $TempDir "headers2.txt"
    $code = Invoke-CurlStatus @(
        "-b", $CookieJar,
        "-D", $headers2,
        "-F", "primary_file=@$csv2",
        "-F", "contacted_tag=clientes-vip-2026",
        "-F", "export_format=csv",
        "-F", "currency_column=-1",
        "-o", $zip2,
        "$BaseUrl/api/process"
    )
    Assert-Condition ($code -eq 200) "Expected 200 on tag cross-reference /api/process, got $code"
    $statsLine = (Get-Content $headers2 | Where-Object { $_ -match "^(?i)x-statistics:" } | Select-Object -First 1)
    Assert-Condition ([bool]$statsLine) "Missing X-Statistics header"
    $statsJson = ($statsLine -replace "^(?i)x-statistics:\s*", "").Trim() | ConvertFrom-Json
    Assert-Condition ($statsJson.primary.new -eq 1 -and $statsJson.primary.already_contacted_removed -eq 1) "Tag cross-reference counts did not match expected (new=1, removed=1)"

    $dlCsv = Join-Path $TempDir "downloaded-tag.csv"
    $code = Invoke-CurlStatus @("-b", $CookieJar, "-o", $dlCsv, "$BaseUrl/api/r2/tags/clientes-vip-2026/download")
    Assert-Condition ($code -eq 200) "Expected 200 on tag download, got $code"
    Assert-Condition ((Get-Content $dlCsv -Raw) -match "5511900001001") "Downloaded consolidated tag CSV missing expected number"

    Write-Host "==> Testing POST /api/process (currency mode preserving semicolon)..." -ForegroundColor Cyan
    $currOut = Join-Path $TempDir "valores.csv"
    $code = Invoke-CurlStatus @(
        "-b", $CookieJar,
        "-F", "primary_file=@$csv1",
        "-F", "export_format=csv",
        "-F", "currency_column=2",
        "-o", $currOut,
        "$BaseUrl/api/process"
    )
    Assert-Condition ($code -eq 200) "Expected 200 on currency /api/process, got $code"
    $currText = Get-Content $currOut -Raw
    Assert-Condition ($currText -match "Alice Exemplo;5511900001001;1\.234,56" -and $currText -match "10,50") "Currency output did not preserve semicolon or format values"

    Write-Host "==> Testing invalid legacy .xls file returns 400 ErrorResponse..." -ForegroundColor Cyan
    $badXls = Join-Path $TempDir "old.xls"
    [System.IO.File]::WriteAllBytes($badXls, [byte[]](0xD0, 0xCF, 0x11, 0xE0, 0x00, 0x00, 0x00, 0x00))
    $errOut = Join-Path $TempDir "err.json"
    $code = Invoke-CurlStatus @("-b", $CookieJar, "-F", "file=@$badXls", "-o", $errOut, "$BaseUrl/api/preview")
    Assert-Condition ($code -eq 400) "Expected 400 on invalid .xls file, got $code"
    $errData = Get-Content $errOut -Raw | ConvertFrom-Json
    Assert-Condition ($errData.status -eq 400 -and $errData.error -eq "Bad Request") "Unexpected ErrorResponse payload"

    Write-Host "==> Container memory snapshot:" -ForegroundColor Cyan
    docker stats --no-stream --format "{{.Name}}: {{.MemUsage}}"

    Write-Host "`nALL E2E SMOKE TESTS PASSED!" -ForegroundColor Green
}
finally {
    docker compose down -v | Out-Null
    if (Test-Path $TempDir) {
        Remove-Item -Recurse -Force $TempDir
    }
}
