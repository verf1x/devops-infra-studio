param([string]$Action, [string]$Name, [string]$Directory, [int]$Cpus, [long]$Memory, [long]$Disk)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
if ($Action -eq 'probe') {
    try {
        $null = Get-VMHost
        $null = Get-VMSwitch -Id 'c08cb7b8-9b3c-408e-8e30-5e16a3aeb444'
    } catch {
        [Console]::Error.WriteLine('Нет доступа к Hyper-V или недоступен Default Switch.')
        exit 2
    }
    exit 0
}
$vm = Get-VM | Where-Object { $_.Name -eq $Name }
if ($Action -eq 'create') {
    if ($vm) { throw 'Имя ВМ занято.' }
    $switch = Get-VMSwitch -Id 'c08cb7b8-9b3c-408e-8e30-5e16a3aeb444'
    Resize-VHD -Path (Join-Path $Directory 'disk.vhdx') -SizeBytes ($Disk * 1MB)
    $vm = New-VM -Name $Name -Path $Directory -Generation 1 -MemoryStartupBytes ($Memory * 1MB) -SwitchName $switch.Name -VHDPath (Join-Path $Directory 'disk.vhdx')
    Set-VM -VM $vm -ProcessorCount $Cpus -AutomaticStartAction Nothing -AutomaticCheckpointsEnabled $false
    if (Get-VMDvdDrive -VMName $Name) {
        Set-VMDvdDrive -VMName $Name -Path (Join-Path $Directory 'seed.iso')
    } else {
        Add-VMDvdDrive -VMName $Name -Path (Join-Path $Directory 'seed.iso')
    }
    Start-VM -VM $vm
    exit 0
}
if (!$vm -and $Action -eq 'destroy') { exit 0 }
if (!$vm -or @($vm).Count -ne 1 -or $vm.Path -ne (Join-Path $Directory $Name)) {
    throw 'Принадлежность ВМ не подтверждена.'
}
switch ($Action) {
    'address' { (Get-VMNetworkAdapter -VM $vm).IPAddresses }
    'status' { $vm.State.ToString() }
    'destroy' {
        if ($vm.State -ne 'Off') { Stop-VM -VM $vm -TurnOff -Force }
        Remove-VM -VM $vm -Force
    }
}
