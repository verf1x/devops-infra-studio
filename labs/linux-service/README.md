# Восстановление HTTP-службы Linux

После перезагрузки учебный сервис перестал отвечать. Восстановите на ВМ ответ `HTTP 200` с текстом `studio-ready` по адресу `http://127.0.0.1:8080/`. Служба должна работать и после следующей перезагрузки. Сохраните исходное приложение и доступ по SSH. Все изменения делайте внутри гостя под `learner` с правами sudo.

## Подготовка хоста

Нужны x86-64, 1 vCPU для VirtualBox на Windows или 2 vCPU для остальных сочетаний, 2 ГиБ памяти и 10 ГиБ диска для ВМ, плюс место под образ и промежуточную копию. Подготовьте OpenSSH с `ssh-keygen`, Python 3.10+ и один вариант из таблицы. Docker не нужен.

Установите зависимости в выбранное окружение Python. Используйте тот же интерпретатор, что и при запуске. В Windows скрипт выбирает `py -3` при наличии, в Bash — `python3`.

```powershell
py -3 -m pip install -r labs/linux-service/requirements.txt
```

```bash
python3 -m pip install -r labs/linux-service/requirements.txt
```

Скачайте один образ Ubuntu 24.04 для своей среды из [выпуска 20261213](https://cloud-images.ubuntu.com/releases/noble/release-20261213/). Поместите файл без переименования в `~/.devops-infra-studio/images` либо укажите абсолютный путь к каталогу через `STUDIO_IMAGE_DIR`. При запуске сверяется [SHA-256](spec.md). Загружать образ для каждого повтора не нужно.

| Значение `--provider` | Целевой хост | Инструменты и условия | Формат |
| --- | --- | --- | --- |
| `vmware` | Windows, Linux | Workstation, vmrun, vmware-vdiskmanager и NAT | [VMDK](https://cloud-images.ubuntu.com/releases/noble/release-20261213/ubuntu-24.04-server-cloudimg-amd64.vmdk) |
| `virtualbox` | Windows, Linux, macOS | VirtualBox 7 с VBoxManage, NAT с локальным портом SSH | VMDK |
| `kvm` | Linux | Доступ к /dev/kvm, virsh и virt-install для qemu:///system, qemu-img, сеть default с NAT и DHCP. Службе libvirt нужен доступ к пути рабочей копии. | [QCOW2 с расширением .img](https://cloud-images.ubuntu.com/releases/noble/release-20261213/ubuntu-24.04-server-cloudimg-amd64.img) |
| `hyperv` | Windows | Модуль Hyper-V в Windows PowerShell, Default Switch, права управления ВМ, qemu-img и штатная утилита fsutil | .img |
| `fusion` | macOS Intel | Fusion, vmrun, vmware-vdiskmanager и NAT | VMDK |
| `parallels` | macOS Intel | Parallels Desktop с prlctl и prl_convert, общая сеть, qemu-img | VMDK |

Для Hyper-V проверьте доступ командой `Get-VMHost` в Windows PowerShell. Если она сообщает о нехватке прав, откройте PowerShell от имени администратора. Убедитесь, что `Get-VMSwitch` показывает Default Switch, а `qemu-img --version` выводит версию. При запуске `fsutil` снимает атрибут разреженного файла с копии диска VHDX, иначе Hyper-V может отклонить её с кодом `0xC03A001A`.

На Windows 11 с VirtualBox 7.1.8 гостевая ОС с двумя vCPU периодически зависала при загрузке. Поэтому этот вариант выделяет один виртуальный процессор. Настройки процессора хоста остаются прежними.

**Границы проверки.** Список целевых хостов шире фактически проверенных. Результат полного прогона для каждой среды показывает `list`. Остальные сочетания экспериментальные. Apple Silicon и другие ARM-хосты для этой версии не заявлены.

## VirtualBox

Установите VirtualBox 7 или новее на хосте x86-64. Проверьте `VBoxManage --version` и `VBoxManage list hostinfo`. На Linux должен быть загружен модуль `vboxdrv`. На macOS нужен Mac с процессором Intel. Если команды нет в PATH, скрипт также ищет её в стандартном каталоге установки на Windows и macOS.

Для запуска только через VirtualBox выполните `./lab.sh start linux-service --provider virtualbox` или `.\lab.ps1 start linux-service --provider virtualbox`. Другие гипервизоры не нужны. Выберите VMDK по ссылке в таблице. Проверка версии, ресурсов и SHA-256 проходит до создания ВМ.

Если запуск прерван, дождитесь выхода команды и выполните `./lab.sh destroy linux-service` или `.\lab.ps1 destroy linux-service` из той же копии. При подключении постороннего диска очистка остановится до выключения ВМ. Проверьте подключённые носители в VirtualBox и верните исходную конфигурацию попытки, сохранив посторонние файлы.

## Прохождение

В корне репозитория запустите одну из командных оболочек.

| Действие | PowerShell | Bash |
| --- | --- | --- |
| Каталог | `.\lab.ps1 list` | `./lab.sh list` |
| Начать или продолжить | `.\lab.ps1 start linux-service` | `./lab.sh start linux-service` |
| Узнать команду входа | `.\lab.ps1 status linux-service` | `./lab.sh status linux-service` |
| Подсказка | `.\lab.ps1 hint linux-service` | `./lab.sh hint linux-service` |
| Самопроверка | `.\lab.ps1 check linux-service` | `./lab.sh check linux-service` |
| Начать заново | `.\lab.ps1 reset linux-service` | `./lab.sh reset linux-service` |
| Удаление | `.\lab.ps1 destroy linux-service` | `./lab.sh destroy linux-service` |

1. При первом запуске команда проверит ОС, архитектуру, доступ к гипервизору, ресурсы и образ. Единственный подходящий вариант запустится сразу. Если вариантов несколько, введите номер из меню или название, например `virtualbox`. Без интерактивного терминала команда завершится с кодом 2 и покажет аргументы для повторного запуска, например `--provider virtualbox`. Если ничего не подходит, вы увидите причину для каждого варианта.
   При явном выборе проверяется только указанный гипервизор. Повторный запуск возвращает текущую попытку. Для смены гипервизора сначала удалите стенд командой `destroy`.
2. Дождитесь подготовки гостя и контрольной перезагрузки. Выполните напечатанную команду `ssh -F … studio` из корня этой же копии. Внутри ВМ проверьте ответ через `curl -i http://127.0.0.1:8080/`.
3. Устраните отказ. Сохраните работу и выйдите через `exit`. Запустите самопроверку на хосте. **Если сервис отвечает, проверка перезагрузит ВМ и закроет SSH-сеансы.** Успех требует работающей службы и ожидаемого ответа до и после новой загрузки. Выход 0 означает зачёт, 1 — невыполненное условие, 2 — проверка недоступна.
4. `reset` удаляет изменения и возвращает исходный симптом. При прерывании запуска выполните `destroy` из той же копии и повторите `start`. Сохраняйте доступ к гипервизору до очистки. Не трогайте `.state` и не переносите туда посторонние файлы. Удаление сохраняет базовый образ.

## Проверка пакета

По умолчанию `python -X utf8 labs/linux-service/tests/test_vm.py -v` проверяет команды, выбор и ошибки. Для реального цикла задайте `STUDIO_IMAGE_DIR` и `STUDIO_TEST_PROVIDER`, например `virtualbox`, в окружении и повторите команду. Тест создаёт отдельную попытку, проверяет обход, две успешные проверки, сброс, очистку и неизменность образа. Предусмотрите время для нескольких перезагрузок.
