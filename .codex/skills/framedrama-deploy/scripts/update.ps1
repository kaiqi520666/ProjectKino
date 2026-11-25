[CmdletBinding()]
param(
    [ValidateSet('Status', 'Deploy')]
    [string]$Mode = 'Status',
    [switch]$BuildOnServer,
    [switch]$SkipTests
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$projectRoot = 'E:\App\codex\FrameDrama'
$sshKeyPath = 'D:\Soft\阿里云访问pem\tencent_hk01.pem'
$sshTarget = 'ubuntu@43.161.251.55'
$remoteDeployDir = '/opt/framedrama/deploy'
$composeProject = 'framedrama'
$healthUrl = 'https://framedrama.nodepass.net/api/v1/health/ready'
$sshOptions = @(
    '-o', 'ProxyCommand=none',
    '-o', 'ProxyJump=none',
    '-o', 'ConnectTimeout=15',
    '-o', 'ServerAliveInterval=15',
    '-o', 'ServerAliveCountMax=3',
    '-o', 'StrictHostKeyChecking=accept-new',
    '-i', $sshKeyPath
)

function Invoke-Native {
    param(
        [Parameter(Mandatory)]
        [string]$FilePath,
        [string[]]$ArgumentList = @(),
        [switch]$Capture
    )

    if ($Capture) {
        $previousErrorAction = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $output = & $FilePath @ArgumentList 2>&1
            $exitCode = $LASTEXITCODE
        }
        finally {
            $ErrorActionPreference = $previousErrorAction
        }
        if ($exitCode -ne 0) {
            throw "$FilePath failed with exit code $exitCode`n$($output -join [Environment]::NewLine)"
        }
        return ($output -join [Environment]::NewLine).Trim()
    }

    & $FilePath @ArgumentList
    if ($LASTEXITCODE -ne 0) {
        throw "$FilePath failed with exit code $LASTEXITCODE"
    }
}

function Invoke-Ssh {
    param(
        [Parameter(Mandatory)]
        [string]$Command,
        [switch]$Capture
    )

    $sshArguments = @($sshOptions) + @($sshTarget, $Command)
    Invoke-Native -FilePath 'ssh.exe' -ArgumentList $sshArguments -Capture:$Capture
}

function Test-PublicHealth {
    $output = & curl.exe --noproxy '*' --fail --silent --show-error $healthUrl 2>&1
    if ($LASTEXITCODE -ne 0 -or ($output -join '') -notmatch '"code"\s*:\s*"ok"') {
        throw "Public health check failed: $($output -join [Environment]::NewLine)"
    }
    $output
}

function Show-ProductionStatus {
    Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker compose -p '$composeProject' ps"
    Test-PublicHealth
}

if (-not (Test-Path -LiteralPath $projectRoot -PathType Container)) {
    throw "Project directory not found: $projectRoot"
}
if (-not (Test-Path -LiteralPath $sshKeyPath -PathType Leaf)) {
    throw "SSH key not found: $sshKeyPath"
}

if ($Mode -eq 'Status') {
    Show-ProductionStatus
    exit 0
}

$gitStatus = Invoke-Native -FilePath 'git.exe' -ArgumentList @('-C', $projectRoot, 'status', '--porcelain') -Capture
if ($gitStatus) {
    throw 'The Git worktree is not clean. Commit or resolve local changes before deploying.'
}

$commitSha = Invoke-Native -FilePath 'git.exe' -ArgumentList @('-C', $projectRoot, 'rev-parse', 'HEAD') -Capture
$revision = $commitSha.Substring(0, 8)
$backendImage = "framedrama-backend:$revision"
$frontendImage = "framedrama-frontend:$revision"
$temporaryDirectory = Join-Path ([System.IO.Path]::GetTempPath()) "framedrama-deploy-$([guid]::NewGuid().ToString('N'))"
$localArchive = Join-Path $temporaryDirectory "images-$revision.tar"
$remoteArchive = "$remoteDeployDir/images-$revision.tar"
$localSourceArchive = Join-Path $temporaryDirectory "source-$revision.tar"
$remoteSourceArchive = "$remoteDeployDir/source-$revision.tar"
$remoteBuildDirectory = "$remoteDeployDir/build-$revision-$([guid]::NewGuid().ToString('N'))"
$archiveUploaded = $false
$sourceUploaded = $false
$deploymentSwitched = $false
$oldBackendImage = $null
$oldFrontendImage = $null

New-Item -ItemType Directory -Path $temporaryDirectory | Out-Null

try {
    if (-not $SkipTests) {
        Push-Location (Join-Path $projectRoot 'backend')
        try {
            Invoke-Native -FilePath 'uv.exe' -ArgumentList @('run', '--locked', 'ruff', 'check', 'app', 'alembic', 'tests', 'scripts/create_admin.py')
            Invoke-Native -FilePath 'uv.exe' -ArgumentList @('run', '--locked', 'pytest', '-q')
        }
        finally {
            Pop-Location
        }

        Push-Location (Join-Path $projectRoot 'frontend')
        try {
            Invoke-Native -FilePath 'npm.cmd' -ArgumentList @('run', 'lint')
            Invoke-Native -FilePath 'npm.cmd' -ArgumentList @('test')
            Invoke-Native -FilePath 'npm.cmd' -ArgumentList @('run', 'build')
        }
        finally {
            Pop-Location
        }
    }

    $currentCommitSha = Invoke-Native -FilePath 'git.exe' -ArgumentList @('-C', $projectRoot, 'rev-parse', 'HEAD') -Capture
    $currentGitStatus = Invoke-Native -FilePath 'git.exe' -ArgumentList @('-C', $projectRoot, 'status', '--porcelain') -Capture
    if ($currentCommitSha -ne $commitSha -or $currentGitStatus) {
        throw 'The Git worktree changed during deployment validation. Stop and review the changes.'
    }

    if ($BuildOnServer) {
        Invoke-Native -FilePath 'git.exe' -ArgumentList @(
            '-C', $projectRoot, 'archive', '--format=tar', "--output=$localSourceArchive",
            $commitSha, 'backend', 'frontend'
        )
        $sourceUploaded = $true
        $sourceScpArguments = @($sshOptions) + @($localSourceArchive, "${sshTarget}:$remoteSourceArchive")
        Invoke-Native -FilePath 'scp.exe' -ArgumentList $sourceScpArguments
        Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo mkdir '$remoteBuildDirectory' && sudo tar -xf '$remoteSourceArchive' -C '$remoteBuildDirectory'"
        Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker build -t '$backendImage' '$remoteBuildDirectory/backend'"
        Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker build -t '$frontendImage' '$remoteBuildDirectory/frontend'"
    }
    else {
        Invoke-Native -FilePath 'docker.exe' -ArgumentList @('build', '-t', $backendImage, (Join-Path $projectRoot 'backend'))
        Invoke-Native -FilePath 'docker.exe' -ArgumentList @('build', '-t', $frontendImage, (Join-Path $projectRoot 'frontend'))
    }

    Invoke-Ssh -Command 'sudo /opt/framedrama/backup.sh'
    $oldBackendImage = Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo sed -n 's/^BACKEND_IMAGE=//p' .env" -Capture
    $oldFrontendImage = Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo sed -n 's/^FRONTEND_IMAGE=//p' .env" -Capture
    if (-not $oldBackendImage -or -not $oldFrontendImage) {
        throw 'Could not read the current production image tags.'
    }

    if (-not $BuildOnServer) {
        Invoke-Native -FilePath 'docker.exe' -ArgumentList @('image', 'save', '--output', $localArchive, $backendImage, $frontendImage)
        $scpArguments = @($sshOptions) + @($localArchive, "${sshTarget}:$remoteArchive")
        $archiveUploaded = $true
        Invoke-Native -FilePath 'scp.exe' -ArgumentList $scpArguments
        Invoke-Ssh -Command "sudo docker load --input '$remoteArchive'"
    }

    $deploymentSwitched = $true
    Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo sed -i -E 's|^BACKEND_IMAGE=.*$|BACKEND_IMAGE=$backendImage|' .env && sudo sed -i -E 's|^FRONTEND_IMAGE=.*$|FRONTEND_IMAGE=$frontendImage|' .env"

    # Run the one-shot Alembic migration separately so its exit code and output are
    # unambiguous. Stop API and both Taskiq workers first so old code cannot race new constraints.
    Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker compose -p '$composeProject' stop backend ai-worker media-worker frontend"
    Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker compose -p '$composeProject' up -d --wait db redis"
    $migrationOutput = Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker compose -p '$composeProject' run --rm --no-deps migrate" -Capture
    if ($migrationOutput) {
        Write-Output $migrationOutput
    }
    Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker compose -p '$composeProject' run --rm --no-deps migrate /app/.venv/bin/alembic current"
    Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker compose -p '$composeProject' up -d --no-deps --wait --wait-timeout 90 backend ai-worker media-worker"
    Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker compose -p '$composeProject' up -d --no-deps --wait --wait-timeout 90 frontend"

    # Verify both Taskiq workers stay alive after startup
    for ($attempt = 1; $attempt -le 10; $attempt++) {
        $aiState = Invoke-Ssh -Command "sudo docker inspect --format '{{.State.Status}}' framedrama-ai-worker-1" -Capture
        $mediaState = Invoke-Ssh -Command "sudo docker inspect --format '{{.State.Status}}' framedrama-media-worker-1" -Capture
        if ($aiState -eq 'running' -and $mediaState -eq 'running') {
            if ($attempt -ge 2) {
                break
            }
            Start-Sleep -Seconds 3
            continue
        }
        if ($attempt -eq 10) {
            throw "Workers did not stabilize: ai-worker=$aiState, media-worker=$mediaState"
        }
        Start-Sleep -Seconds 2
    }

    $runningBackendImage = Invoke-Ssh -Command "sudo docker inspect --format '{{.Config.Image}}' framedrama-backend-1" -Capture
    $runningAiWorkerImage = Invoke-Ssh -Command "sudo docker inspect --format '{{.Config.Image}}' framedrama-ai-worker-1" -Capture
    $runningMediaWorkerImage = Invoke-Ssh -Command "sudo docker inspect --format '{{.Config.Image}}' framedrama-media-worker-1" -Capture
    $runningFrontendImage = Invoke-Ssh -Command "sudo docker inspect --format '{{.Config.Image}}' framedrama-frontend-1" -Capture
    if (
        $runningBackendImage -ne $backendImage -or
        $runningAiWorkerImage -ne $backendImage -or
        $runningMediaWorkerImage -ne $backendImage -or
        $runningFrontendImage -ne $frontendImage
    ) {
        throw 'Production containers are not running the requested image tags.'
    }

    $healthy = $false
    for ($attempt = 1; $attempt -le 20; $attempt++) {
        try {
            Test-PublicHealth | Out-Null
            $healthy = $true
            break
        }
        catch {
            if ($attempt -eq 20) {
                throw
            }
            Start-Sleep -Seconds 3
        }
    }
    if (-not $healthy) {
        throw 'Production did not become healthy.'
    }

    Show-ProductionStatus
    Write-Output "DEPLOYED_REVISION=$revision"
}
catch {
    if ($deploymentSwitched -and $oldBackendImage -and $oldFrontendImage) {
        Write-Warning 'Deployment failed. Restoring the previous image tags; database migrations are not reversed.'
        try {
            Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo sed -i -E 's|^BACKEND_IMAGE=.*$|BACKEND_IMAGE=$oldBackendImage|' .env && sudo sed -i -E 's|^FRONTEND_IMAGE=.*$|FRONTEND_IMAGE=$oldFrontendImage|' .env && sudo docker compose -p '$composeProject' up -d --no-deps backend ai-worker media-worker frontend"
        }
        catch {
            Write-Warning "Automatic image rollback also failed: $($_.Exception.Message)"
        }
        try {
            Invoke-Ssh -Command "cd '$remoteDeployDir' && sudo docker compose -p '$composeProject' logs --tail 120 backend ai-worker media-worker"
        }
        catch {
            Write-Warning "Could not read deployment logs: $($_.Exception.Message)"
        }
    }
    throw
}
finally {
    if ($sourceUploaded) {
        try {
            Invoke-Ssh -Command "cd '$remoteDeployDir' && case '$remoteBuildDirectory' in '$remoteDeployDir'/build-*) sudo rm -f -- '$remoteSourceArchive' && sudo rm -rf -- '$remoteBuildDirectory' ;; *) exit 1 ;; esac"
        }
        catch {
            Write-Warning "Could not remove the temporary source archive and build directory: $($_.Exception.Message)"
        }
    }
    if ($archiveUploaded) {
        try {
            Invoke-Ssh -Command "sudo rm -f '$remoteArchive'"
        }
        catch {
            Write-Warning "Could not remove the remote image archive: $($_.Exception.Message)"
        }
    }
    if (Test-Path -LiteralPath $temporaryDirectory) {
        $resolvedTemporaryDirectory = [System.IO.Path]::GetFullPath($temporaryDirectory)
        $temporaryRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
        if (-not $resolvedTemporaryDirectory.StartsWith($temporaryRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw 'Refusing to remove a deployment directory outside the temporary root.'
        }
        Remove-Item -LiteralPath $temporaryDirectory -Recurse -Force
    }
}
