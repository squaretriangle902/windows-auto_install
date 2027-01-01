# windows-auto-install

Автоматическая установка Windows 11 с загрузочной флешки: answer-файл,
постустановочные доработки и автоматизация их развёртывания.

**Этот репозиторий — единственный источник правды.** Флешка является только
целью деплоя: её перезаписывает Rufus при обновлении медиа, поэтому история
изменений живёт здесь.

Текущая целевая сборка Windows 11 — **26300**, медиа: GPT + UEFI, NTFS
(Rufus, схема UEFI:NTFS), метка тома `Win11_26H2`.

## Поток работы

```
autounattend.template.xml  +  config/settings.toml
              |
              v  tools/build_unattend.py
      dist/autounattend.xml        (генерируется, в git не попадает)
              |
              v  tools/deploy_to_usb.py
   флешка:  \autounattend.xml
            \sources\$OEM$\$$\Setup\Scripts\*.cmd|*.reg|*.ps1
```

## Структура

| Путь | Назначение |
|---|---|
| `autounattend.template.xml` | Шаблон answer-файла с токенами `{{...}}`. Правки вносим сюда |
| `config/settings.toml` | Все изменяемые значения: диск, редакция, учётка, языки, часовой пояс |
| `payload/oem/` | Доработки, копируемые в `sources\$OEM$` на медиа |
| `payload/oem/$$/Setup/Scripts/` | `SetupComplete.cmd` + `10-tweaks.reg` (HKLM), `20-remove-appx.ps1`, `30-user-tweaks.reg` (хайв DefaultUser). `$$` → `%windir%` установленной системы |
| `payload/winpe-drivers/` | Драйверы для WinPE (Intel RST/VMD и подобное) → `$WinPEDriver$` в корне медиа |
| `payload/oem/$1/Drivers/` | Драйверы для установленной системы → `C:\Drivers`, ставятся `pnputil` в `SetupComplete.cmd` |
| `tools/build_unattend.py` | Рендер шаблона → `dist/autounattend.xml` (UTF-8 with BOM) |
| `tools/test_unattend.py` | Проверка XML и сверка с реальной флешкой |
| `tools/deploy_to_usb.py` | Поиск флешки по метке тома и раскладка файлов |
| `docs/usage.md` | Инструкция по использованию флешки: загрузка, ход установки, что проверить после |
| `docs/settings-reference.md` | Справка по токенам и допустимым значениям |
| `docs/troubleshooting.md` | Грабли: `BypassNRO`, `disk 0`, `$OEM$`, Secure Boot |
| `dist/` | Результат сборки, в git не попадает |

## Быстрый старт

```powershell
# 1. Подправить значения под себя
notepad .\config\settings.toml

# 2. Собрать answer-файл
python tools\build_unattend.py

# 3. Проверить: сначала сам файл, затем сверка с флешкой
python tools\test_unattend.py
python tools\test_unattend.py --drive E

# 4. Разложить на флешку (сначала примерка)
python tools\deploy_to_usb.py --dry-run
python tools\deploy_to_usb.py
```

`deploy_to_usb.py` без параметров находит флешку по метке тома из
`settings.toml`. Если меток несколько или нужен конкретный диск:
`--drive E`. Для теста без флешки — `--target <путь> --force`,
для смонтированного ISO — так же.

Дальше — инструкция по самой установке: **`docs/usage.md`** (загрузка с флешки,
что произойдёт по шагам, что проверить после, разбор типовых сбоев).

## Что делает answer-файл

- **windowsPE** — без диалогов: разметка диска (ESP 300 МБ + MSR + остальное
  под `C:`, полное стирание), установка образа с заданным индексом,
  generic-ключ редакции, `DynamicUpdate` выключен, `LabConfig`-обход проверок
  TPM / Secure Boot / RAM / CPU.
- **specialize** — имя компьютера, часовой пояс, владелец, `BypassNRO`.
- **oobeSystem** — язык и раскладки, скрытие экранов OOBE, локальная
  учётка-администратор, `net accounts /maxpwage:unlimited`.
- **после образа** — `SetupComplete.cmd` из `$OEM$`, до первого входа: машинные
  твики реестра (`HKLM`), удаление лишних Appx, правка хайва `DefaultUser`
  (твики интерфейса наследует каждый новый профиль) и установка драйверов
  из `C:\Drivers` через `pnputil`.
- **драйверы для установщика** — `$WinPEDriver$` в корне медиа: оттуда Setup
  сам подгружает `*.inf`, что решает проблему «не вижу диск» при Intel RST/VMD.

## Что и куда попадает на флешке

```
<флешка>\autounattend.xml                        <- dist\autounattend.xml
<флешка>\sources\$OEM$\$$\Setup\Scripts\*        <- payload\oem\$$\Setup\Scripts\
<флешка>\sources\$OEM$\$1\Drivers\*              <- payload\oem\$1\Drivers\  (→ C:\Drivers)
<флешка>\$WinPEDriver$\*                         <- payload\winpe-drivers\    (драйверы для WinPE)
```

Если флешка сделана Rufus по схеме **UEFI:NTFS**, `autounattend.xml` кладётся
ещё и в корень маленького FAT-раздела с меткой `RUFUS_BOOT`: часть прошивок
ищет answer-файл только на загрузочном разделе и без этой копии начинает
установку с экрана выбора языка. Метка задаётся ключом `BootPartitionLabel`
в `config/settings.toml`, отключается флагом `--no-boot-copy`.

`$OEM$\$$\` копируется в `%windir%`, `$OEM$\$1\` — в корень системного диска.
Пустые каталоги в git не хранятся, поэтому в `payload/winpe-drivers/` и
`payload/oem/$1/Drivers/` лежат только заглушки `.gitkeep` — деплой их
пропускает. Скопируйте туда нужные `*.inf`/`*.sys`/`*.cat`, и они уедут на
носитель при следующем `deploy_to_usb.py`.

## Почему payload не на Python

Python — инструмент машины сборки, а не целевой системы:

| Файл в `payload/` | Почему остаётся как есть |
|---|---|
| `SetupComplete.cmd` | Windows Setup запускает из `%windir%\Setup\Scripts\` только файл с этим именем и только до первого входа |
| `20-remove-appx.ps1` | выполняется оттуда же от имени SYSTEM, когда Python в системе ещё нет |
| `10-tweaks.reg`, `30-user-tweaks.reg` | данные для `reg.exe`, а не скрипты |

Альтернатива — везти с собой embeddable-дистрибутив Python в `$OEM$`, но
это десятки мегабайт ради двух десятков строк логики в `SetupComplete.cmd`.

## Требования

- Windows 10/11 на машине сборки, **Python 3.11+** (нужен `tomllib` из
  stdlib: сторонних пакетов, `pip install` и виртуальных окружений нет);
- git;
- флешка с распакованным ISO Windows 11: `sources\install.wim`,
  `sources\boot.wim`, `efi\boot\bootx64.efi`, `bootmgr`.

## Предупреждения

- `WillWipeDisk=true` **уничтожает все данные** на диске с номером `DiskNumber`.
  Номер `0` не гарантированно системный SSD.
- Учётная запись создаётся **без пароля** (намеренно). Локальный вход без пароля
  работает; сетевой (RDP/SMB) с пустым паролем по умолчанию запрещён политикой
  `LimitBlankPasswordUse` — пароль задаётся позже командой `net user Denis *`.
- Язык интерфейса ограничен языками медиа (`sources\lang.ini`).
  `test_unattend.py --drive X` проверяет это автоматически.
- `HideLocalAccountScreen` действует только в Windows Server; в клиентской
  Win11 этот параметр игнорируется и в шаблон не включён.

## Проверено

`build_unattend.py`, `test_unattend.py` и `deploy_to_usb.py` прогнаны на
текущей медиа: сборка даёт валидный XML, тест находит `ImageIndex 6 =
Windows 11 Pro` прямо из `install.wim` (без DISM и прав администратора) и
подтверждает, что `en-US` есть в `sources\lang.ini`.

## Идеи на потом

- профиль Wi-Fi через `WLANProfile` (ноутбуки) — файл кладётся в `$OEM$`;
- `AutoLogon` + `FirstLogonCommands` для донастройки под пользователем;
- закрепления на панели задач через `LayoutModification.xml` (провижининг).
