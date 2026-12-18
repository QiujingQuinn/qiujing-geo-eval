# Reviewed stable PowerShell builds on an ephemeral hosted runner.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Assert-AssetFile($Path, $Pin) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint -or
        $item.Length -ne $Pin.size -or
        (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ne $Pin.sha256) {
        throw "Asset verification failed: $($item.Name)"
    }
}

function Receive-Asset($Name, $Pin, $Folder) {
    if ($Name -cnotmatch '^[a-zA-Z0-9][a-zA-Z0-9_.-]+$') { throw 'Invalid filename' }
    $wheel = $Name.EndsWith('.whl')
    $url = [uri]$Pin.url
    $valid = if ($wheel) {
        $Pin.url -cmatch '^https://files\.pythonhosted\.org/packages/[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60}/[^/]+$'
    } else {
        $Pin.url -ceq "https://github.com/actions/python-versions/releases/download/3.14.11-48195171397/$Name"
    }
    if (!$valid -or $url.Segments[-1] -cne $Name) { throw 'Unapproved URL' }
    $handler = [Net.Http.HttpClientHandler]::new()
    $handler.AllowAutoRedirect = $false
    $handler.UseCookies = $false
    $handler.UseDefaultCredentials = $false
    $handler.UseProxy = $false
    $handler.SslProtocols = [Security.Authentication.SslProtocols]'Tls12,Tls13'
    $client = [Net.Http.HttpClient]::new($handler)
    $client.DefaultRequestVersion = [version]'1.1'
    $client.DefaultVersionPolicy = [Net.Http.HttpVersionPolicy]::RequestVersionExact
    $client.Timeout = [TimeSpan]::FromSeconds(120)
    $client.MaxResponseContentBufferSize = $Pin.size
    $client.DefaultRequestHeaders.UserAgent.ParseAdd('Qualification/1.0')
    $path = Join-Path $Folder $Name
    try {
        if (!$wheel) {
            $redirect = $client.GetAsync($url,[Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
            try {
                $url = $redirect.Headers.Location
                if ([int]$redirect.StatusCode -ne 302 -or !$url.IsAbsoluteUri -or
                    $url.Scheme -ne 'https' -or !$url.IsDefaultPort -or $url.UserInfo -or
                    $url.Host -ne 'release-assets.githubusercontent.com') { throw 'Unexpected redirect' }
            } finally { $redirect.Dispose() }
        }
        $output = [IO.File]::Open($path,'CreateNew','Write','None')
        try {
            $step = 4194304
            for ($start=0; $start -lt $Pin.size; $start+=$step) {
                $end = [Math]::Min([long]$Pin.size-1,[long]$start+$step-1)
                if (!$wheel) {
                    $client.DefaultRequestHeaders.Range = [Net.Http.Headers.RangeHeaderValue]::new($start,$end)
                }
                $response = $client.GetAsync($url).GetAwaiter().GetResult()
                try {
                    if ($wheel) {
                        if ([int]$response.StatusCode -ne 200) { throw 'Unexpected wheel response' }
                    } elseif ([int]$response.StatusCode -ne 206 -or
                              "$($response.Content.Headers.ContentRange)" -cne "bytes $start-$end/$($Pin.size)") {
                        throw 'Invalid range'
                    }
                    $part = $response.Content.ReadAsByteArrayAsync().GetAwaiter().GetResult()
                    if ($part.Length -ne $end-$start+1) { throw 'Incorrect length' }
                    $output.Write($part,0,$part.Length)
                } finally { $response.Dispose() }
            }
        } finally { $output.Dispose() }
    } catch { throw "Download failed for $Name ($($_.Exception.GetType().Name))" }
    finally { $client.Dispose() }
    Assert-AssetFile $path $Pin
    Write-Host "Verified $Name $($Pin.size) $($Pin.sha256)"
}
function Assert-ToolRuntime([version]$Version) {
    # Include the December fixes for TLS (Linux OCSP) and ZIP validation.
    if (!(($Version.Major -eq 10 -and $Version.Minor -eq 0 -and $Version.Build -ge 16) -or
          ($Version.Major -eq 11 -and $Version.Minor -eq 0 -and $Version.Build -ge 1))) {
        throw "Unreviewed .NET runtime $Version"
    }
}

function Read-WindowsAsset($Archive, $Pin, $Folder) {
    Assert-AssetFile $Archive $Pin
    $name = 'python-3.14.11-amd64.exe'
    $exe = Join-Path $Folder $name
    $zip = [IO.Compression.ZipFile]::OpenRead($Archive)
    try {
        if ($zip.Entries.Count -ne 2 -or !$zip.GetEntry($name) -or !$zip.GetEntry('setup.ps1')) {
            throw 'Unexpected Windows archive'
        }
        foreach ($entry in $zip.Entries) {
            if ($entry.ExternalAttributes -ne 32) { throw 'Not an ordinary file' }
        }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($zip.GetEntry($name), $exe)
    } finally { $zip.Dispose() }
    Assert-AssetFile $exe @{ size=33396784; sha256='6151191bc5710e215e92edd214056313415330105e563c8028b78054539dabae' }
    $sig = Get-AuthenticodeSignature -LiteralPath $exe
    if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or
        $sig.SignerCertificate.Thumbprint -ne '08A33A287CA01E05C03351222BA1A5DDCC7B6AD5') {
        throw 'PSF installer signature mismatch'
    }
    Write-Host $sig.Status $sig.SignerCertificate.Subject
    return $exe
}

function Assert-TarName([string]$Name) {
    if (!$Name.StartsWith('./') -or $Name.Contains('\') -or $Name.Contains(':') -or
        $Name.Contains('//') -or $Name.Substring(2) -match '(^|/)\.{1,2}(/|$)' -or
        $Name -match '[\x00-\x1f]') { throw 'Unsafe archive path' }
}

function Read-LinuxAsset($Archive, $Pin, [string]$Destination='') {
    Assert-AssetFile $Archive $Pin
    $links = @{
        './bin/idle3'='idle3.14'
        './bin/pydoc3'='pydoc3.14'
        './bin/python3'='python3.14'
        './bin/python3-config'='python3.14-config'
        './share/man/man1/python3.1'='python3.14.1'
        './lib/pkgconfig/python3.pc'='python-3.14.pc'
        './lib/pkgconfig/python3-embed.pc'='python-3.14-embed.pc'
        './lib/libpython3.14.so'='libpython3.14.so.1.0'
    }
    $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    $gzip = [IO.Compression.GZipStream]::new([IO.File]::OpenRead($Archive),[IO.Compression.CompressionMode]::Decompress)
    $reader = [System.Formats.Tar.TarReader]::new($gzip)
    try {
        while ($null -ne ($entry = $reader.GetNextEntry())) {
            $name = $entry.Name.TrimEnd('/')
            $type = $entry.EntryType.ToString()
            if ($name -ceq '.' -and $type -eq 'Directory') { continue }
            Assert-TarName $entry.Name
            if (!$seen.Add($name)) { throw 'Duplicate archive entry' }
            if ($links.ContainsKey($name)) {
                if ($type -ne 'SymbolicLink' -or $entry.LinkName -cne $links[$name]) {
                    throw 'Unexpected link target'
                }
                continue
            }
            if ($type -notin 'Directory','RegularFile') { throw 'Unexpected archive type' }
            # Only materialize ordinary entries from the approved digest into a fresh root.
            if ($Destination -and $name -cne './setup.sh') {
                $path = Join-Path $Destination $name.Substring(2)
                if ($type -eq 'Directory') {
                    [void][IO.Directory]::CreateDirectory($path)
                } else {
                    $entry.ExtractToFile($path, $false)
                }
            }
        }
    } finally { $reader.Dispose() }
    if ($seen.Count -ne 9886) { throw "Unexpected Linux inventory $($seen.Count)" }
    foreach ($key in $links.Keys) {
        $target = $key.Substring(0,$key.LastIndexOf('/')+1) + $links[$key]
        if (!$seen.Contains($key) -or !$seen.Contains($target)) { throw 'Missing link or target' }
        if ($Destination) {
            [void][IO.File]::CreateSymbolicLink((Join-Path $Destination $key.Substring(2)), $links[$key])
        }
    }
    Write-Host "Linux inventory $($seen.Count) plus archive root, 8 approved links"
}

function New-LinuxRuntime($Archive, $Pin) {
    $root = '/opt/hostedtoolcache/Python/3.14.11/x64'
    if ($env:RUNNER_TOOL_CACHE -cne '/opt/hostedtoolcache' -or
        !(Select-String -LiteralPath /etc/os-release -Pattern '^ID=ubuntu$' -Quiet) -or
        !(Select-String -LiteralPath /etc/os-release -Pattern '^VERSION_ID="24\.04"$' -Quiet)) {
        throw 'Expected Ubuntu 24.04 hosted toolcache'
    }
    foreach ($parent in '/opt','/opt/hostedtoolcache','/opt/hostedtoolcache/Python') {
        if ((Get-Item -LiteralPath $parent -Force).LinkTarget) { throw 'Redirected prefix' }
    }
    # Never replace or trust an existing version directory or completion marker.
    if (Test-Path -LiteralPath (Split-Path $root)) { throw 'Existing cache not attested' }
    [void](New-Item -ItemType Directory -Path (Split-Path $root))
    [void](New-Item -ItemType Directory -Path $root)
    Read-LinuxAsset $Archive $Pin $root
    foreach ($link in @{'python'='bin/python3.14';'bin/python'='python3.14';'bin/python314'='python3.14'}.GetEnumerator()) {
        [void][IO.File]::CreateSymbolicLink("$root/$($link.Key)", $link.Value)
    }
    if ((Get-FileHash "$root/bin/python3.14").Hash -ne '03c1602da5a72ef0dab6898677f3a3a3fc98cb020506d1c6aa69d64c5d066ebd' -or
        (Get-FileHash "$root/lib/libpython3.14.so.1.0").Hash -ne '5031f41599dd6597e878d132aeaa5f6bbbe3fea993adf8eec1025a1d94174c86') {
        throw 'Linux binary mismatch'
    }
    $env:LD_LIBRARY_PATH = "$root/lib"
    $dependencies = & /usr/bin/ldd "$root/bin/python3.14"
    Write-Host ($dependencies -join "`n")
    if ($LASTEXITCODE -or $dependencies -match 'not found' -or
        !($dependencies -like "*=> $root/lib/libpython3.14.so.1.0 *")) { throw 'Wrong library resolution' }
    return "$root/bin/python3.14"
}

function New-WindowsRuntime($Archive, $Pin, $Work) {
    $exe = Read-WindowsAsset $Archive $Pin $Work
    if (Test-Path -LiteralPath 'HKCU:\Software\Python\PythonCore\3.14') {
        throw 'Refusing to replace an existing user installation'
    }
    $root = Join-Path $Work 'runtime'
    if (Test-Path -LiteralPath $root) { throw 'Existing runtime' }
    $options = @('/quiet','InstallAllUsers=0',('TargetDir="{0}"' -f $root),
        'Include_launcher=0','InstallLauncherAllUsers=0','Include_pip=0',
        'Include_freethreaded=0','PrependPath=0','AppendPath=0','AssociateFiles=0',
        'Shortcuts=0','Include_test=0','Include_doc=0','Include_tcltk=0',
        'Include_debug=0','Include_symbols=0')
    $proc = Start-Process -FilePath $exe -ArgumentList $options -WorkingDirectory $Work -WindowStyle Hidden -Wait -PassThru
    if ($proc.ExitCode -ne 0 -or (Get-Item -LiteralPath $root).LinkTarget) { throw 'Installation failed' }
    if ((Get-FileHash "$root/python.exe").Hash -ne 'fc50e7da042c5afdf66de615ddeb8aeea12bbfe098edd81b82340dbd9d8d0da6' -or
        (Get-FileHash "$root/python314.dll").Hash -ne 'b197419fe856549a3615d2040de386aca089b8c4a76905079dd2fed2bad528b4') {
        throw 'Windows binary mismatch'
    }
    return "$root/python.exe"
}

function Assert-QualificationRuntime([string]$ShellVersion, [version]$RuntimeVersion) {
    # Review new PowerShell releases separately from .NET servicing updates.
    $branches = @{ '7.6.11' = 10; '7.7.1' = 11 }
    if (!$branches.ContainsKey($ShellVersion)) {
        throw "Unreviewed PowerShell $ShellVersion"
    }
    Assert-ToolRuntime $RuntimeVersion
    if ($RuntimeVersion.Major -ne $branches[$ShellVersion]) {
        throw "Unexpected runtime pairing: PowerShell $ShellVersion and .NET $RuntimeVersion"
    }
}

function Invoke-Qualification {
    Write-Host "PowerShell $($PSVersionTable.PSVersion) .NET $([Environment]::Version)"
    Assert-QualificationRuntime ($PSVersionTable.PSVersion.ToString()) ([Environment]::Version)
    if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
        $env:RUNNER_ARCH -ne 'X64') {
        throw 'Reviewed hosted x64 runner required'
    }
    foreach ($key in 'HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','SSL_CERT_FILE','SSL_CERT_DIR',
                     'LD_PRELOAD','LD_LIBRARY_PATH','PYTHONPATH','PYTHONHOME') {
        if ([Environment]::GetEnvironmentVariable($key) -or
            [Environment]::GetEnvironmentVariable($key.ToLowerInvariant())) { throw "Review environment: $key" }
    }
    if ($IsWindows) {
        $platform = 'win'
        $parent = $env:QUALIFICATION_PARENT
    } elseif ($IsLinux) {
        $platform = 'linux'
        $parent = $env:RUNNER_TEMP
    } else { throw 'Unexpected platform' }
    if (![IO.Path]::IsPathFullyQualified($parent) -or (Get-Item -LiteralPath $parent).LinkTarget) {
        throw 'Untrusted staging parent'
    }
    $work = Join-Path $parent ([guid]::NewGuid().ToString('N'))
    [void](New-Item -ItemType Directory -Path $work)
    $wheels = (New-Item -ItemType Directory -Path "$work/wheels").FullName
    $pins = Get-Content -LiteralPath "$PSScriptRoot/bootstrap.json" -Raw | ConvertFrom-Json -AsHashtable
    $archives = @()
    foreach ($name in $pins.Keys) {
        $pin = $pins[$name]
        if ($pin.target -notin 'all',$platform) { continue }
        if ($name.EndsWith('.whl')) { Receive-Asset $name $pin $wheels }
        else {
            Receive-Asset $name $pin $work
            $archives += $name
        }
    }
    if ($archives.Count -ne 1 -or @(Get-ChildItem -LiteralPath $wheels -Force).Count -ne 7) {
        throw 'Incomplete asset set'
    }
    $name = $archives[0]
    $python = if ($IsWindows) {
        New-WindowsRuntime "$work/$name" $pins[$name] $work
    } else {
        New-LinuxRuntime "$work/$name" $pins[$name]
    }
    $env:QUALIFICATION_WHEELS = $wheels
    $prefix = if ($IsWindows) { Join-Path $work 'runtime' } else { '/opt/hostedtoolcache/Python/3.14.11/x64' }
    $probe = @'
from pathlib import Path
import sys, sysconfig, platform, ssl, zlib, venv
root = Path(sys.argv[1]).resolve(strict=True)
assert Path(sys.prefix).resolve() == Path(sys.base_prefix).resolve() == root
assert Path(sys.executable).resolve().is_relative_to(root)
assert sys.implementation.name == "cpython" and sys.version_info[:3] == (3,14,11)
assert not sysconfig.get_config_var("Py_GIL_DISABLED") and sys.maxsize == 2**63-1
assert platform.machine().lower() in ("amd64","x86_64")
assert all(Path(m.__file__).resolve().is_relative_to(root) for m in (ssl, venv, sysconfig))
print(sys.version, sys.executable, sys.prefix, ssl.OPENSSL_VERSION, zlib.ZLIB_RUNTIME_VERSION)
'@
    & $python -IBS -c $probe $prefix
    if ($LASTEXITCODE) { throw 'Runtime probe failed' }
    & $python -IB -X utf8 -u "$PSScriptRoot/qualify.py"
    if ($LASTEXITCODE) { throw "Qualification failed ($LASTEXITCODE)" }
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-Qualification }
