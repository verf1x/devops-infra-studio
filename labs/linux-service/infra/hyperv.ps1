param([string]$Action, [string]$Name, [string]$Directory, [int]$Cpus, [long]$Memory, [long]$Disk)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
trap {
    [Console]::Error.WriteLine(($_.Exception.Message -split '\r?\n')[0])
    exit 2
}
$switchId = 'c08cb7b8-9b3c-408e-8e30-5e16a3aeb444'
if ($Action -eq 'probe') {
    try {
        $null = Get-VMHost
    } catch {
        [Console]::Error.WriteLine('Проверьте модуль Hyper-V и права управления ВМ командой Get-VMHost в Windows PowerShell.')
        exit 2
    }
    try {
        $switch = Get-VMSwitch -Id $switchId
    } catch {
        $switch = $null
    }
    if (!$switch) {
        [Console]::Error.WriteLine('Недоступен Default Switch. Проверьте сеть Hyper-V командой Get-VMSwitch.')
        exit 2
    }
    exit 0
}
$vmPath = Join-Path $Directory $Name
$vm = Get-VM | Where-Object { $_.Name -eq $Name -or $_.Path -eq $vmPath }
if ($Action -eq 'create') {
    if ($vm) { throw 'Имя ВМ занято.' }
    $switch = Get-VMSwitch -Id $switchId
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
if (!$vm -or @($vm).Count -ne 1 -or $vm.Name -ne $Name -or $vm.Path -ne $vmPath) {
    [Console]::Error.WriteLine('Принадлежность ВМ не подтверждена. Проверьте имя и путь ВМ в Hyper-V.')
    exit 2
}
switch ($Action) {
    'address' {
        $adapter = Get-VMNetworkAdapter -VM $vm
        $adapter.IPAddresses
        # Ubuntu cloud images can boot without the Hyper-V KVP daemon.
        if ($adapter.MacAddress -and !($adapter.IPAddresses -match '^\d+\.')) {
            Get-NetNeighbor -AddressFamily IPv4 | Where-Object {
                ($_.LinkLayerAddress -replace '-', '') -eq $adapter.MacAddress
            } | Select-Object -ExpandProperty IPAddress
        }
    }
    'status' { $vm.State.ToString() }
    'destroy' {
        if ($vm.State -ne 'Off') { Stop-VM -VM $vm -TurnOff -Force }
        Remove-VM -VM $vm -Force
    }
}
