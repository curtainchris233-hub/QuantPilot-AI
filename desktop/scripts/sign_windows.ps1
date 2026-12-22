#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$TargetPath,
    [switch]$DryRun,
    [string]$TimestampUrl = 'https://timestamp.acs.microsoft.com'
)

$ErrorActionPreference = 'Stop'
# Inspect presence only. Never expand certificate settings in command output.
$pfx = ![string]::IsNullOrWhiteSpace($env:WIN_CSC_LINK) -and
    ![string]::IsNullOrWhiteSpace($env:WIN_CSC_KEY_PASSWORD)
$azure = ![string]::IsNullOrWhiteSpace($env:AZURE_TRUSTED_SIGNING_DLIB_PATH) -and
    ![string]::IsNullOrWhiteSpace($env:AZURE_TRUSTED_SIGNING_METADATA_PATH)

if (!$DryRun) {
    if (!$pfx -and !$azure) {
        [Console]::Error.WriteLine('缺少签名配置。证书文件需设置 WIN_CSC_LINK 和 WIN_CSC_KEY_PASSWORD，Azure 需设置 AZURE_TRUSTED_SIGNING_DLIB_PATH 和 AZURE_TRUSTED_SIGNING_METADATA_PATH。')
    }
    [Console]::Error.WriteLine('INTERNAL_TEST_BUILD 禁止签名。仅可使用 -DryRun 查看计划，未修改文件。')
    exit 1
}

$uri = $null
if (![Uri]::TryCreate($TimestampUrl, [UriKind]::Absolute, [ref]$uri) -or
    $uri.Scheme -ne 'https' -or $uri.UserInfo -or $uri.Query -or $uri.Fragment -or
    $TimestampUrl -match '[\r\n]' -or $TargetPath -match '[\r\n]') {
    [Console]::Error.WriteLine('请使用单行文件路径和不含凭据、查询参数或片段的 HTTPS 时间戳地址。')
    exit 1
}

# Quote the two explicit inputs as PowerShell literals. No file access or tool invocation.
$target = "'" + $TargetPath.Replace("'", "''") + "'"
$timestamp = "'" + $TimestampUrl.Replace("'", "''") + "'"
Write-Output 'DryRun | INTERNAL_TEST_BUILD 仅预览，以下签名方式二选一，不执行命令。'
if ($pfx -or !$azure) {
    Write-Output ('signtool.exe sign /fd SHA256 /tr {0} /td SHA256 /f $env:WIN_CSC_LINK /p $env:WIN_CSC_KEY_PASSWORD {1}' -f $timestamp, $target)
}
if ($azure -or !$pfx) {
    Write-Output ('signtool.exe sign /fd SHA256 /tr {0} /td SHA256 /dlib $env:AZURE_TRUSTED_SIGNING_DLIB_PATH /dmdf $env:AZURE_TRUSTED_SIGNING_METADATA_PATH {1}' -f $timestamp, $target)
}
Write-Output ("signtool.exe verify /pa /all /tw /v " + $target)
exit 0
