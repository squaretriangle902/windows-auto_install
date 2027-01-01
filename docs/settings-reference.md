# Справка по настройкам

Все значения задаются в `config/settings.toml` и подставляются в шаблон
токенами вида `{{Token}}` при запуске `tools/build_unattend.py`.

Это TOML: строки — в двойных кавычках, числа и `*` — без них. Комментарии —
с `#`. Парсер — `tomllib` из stdlib Python 3.11+, неизвестный ключ в файле
не мешает сборке, но и не используется, а вот отсутствующий ключ из списка
ниже роняет сборку с перечислением того, чего не хватает.

## Параметры

| Ключ | Токен | Значение по умолчанию | Комментарий |
|---|---|---|---|
| `MediaLabel` | — | `Win11_26H2` | Метка тома флешки для авто-поиска цели деплоя |
| `BootPartitionLabel` | — | `RUFUS_BOOT` | Метка загрузочного FAT-раздела Rufus, куда кладётся вторая копия answer-файла |
| `DiskNumber` | `{{DiskNumber}}` | `0` | Номер диска, который будет **полностью очищен** |
| `ImageIndex` | `{{ImageIndex}}` | `6` | Редакция из `sources\install.wim` (см. таблицу ниже) |
| `ProductKey` | `{{ProductKey}}` | `VK7JG-NPHTM-C97JM-9MPGT-3V66T` | Generic-ключ: задаёт редакцию, не активирует |
| `UILanguage` | `{{UILanguage}}` | `en-US` | **Обязан** совпадать с `sources\lang.ini` |
| `SystemLocale` | `{{SystemLocale}}` | `en-US` | Язык системных сообщений ядра |
| `UserLocale` | `{{UserLocale}}` | `ru-RU` | Форматы даты/чисел/валюты пользователя |
| `InputLocales` | `{{InputLocales}}` | `0409:00000409;0419:00000419` | Раскладки: `язык:раскладка`, через `;` |
| `ComputerName` | `{{ComputerName}}` | `*` | `*` = случайное `DESKTOP-XXXXXXX`, либо литерал |
| `TimeZone` | `{{TimeZone}}` | `Russian Standard Time` | Имя зоны Windows, не `UTC+3` |
| `Organization` | `{{Organization}}` | `Denis` | Owner/Organization в answer-файле |
| `UserName` | `{{UserName}}` | `Denis` | Имя локальной учётной записи |
| `UserDisplayName` | `{{UserDisplayName}}` | `Denis` | Отображаемое имя |


Пароль не задаётся: учётная запись создаётся без пароля, токены
`{{PasswordValue}}` и `{{PasswordPlainText}}` из шаблона удалены.

## Индексы редакций в `sources\install.wim`

Для текущей медиа (build 26300, 11 образов):

| Индекс | Редакция |
|---|---|
| 1 | Windows 11 Home |
| 2 | Windows 11 Home N |
| 3 | Windows 11 Home Single Language |
| 4 | Windows 11 Education |
| 5 | Windows 11 Education N |
| **6** | **Windows 11 Pro** |
| 7 | Windows 11 Pro N |
| 8 | Windows 11 Pro Education |
| 9 | Windows 11 Pro Education N |
| 10 | Windows 11 Pro for Workstations |
| 11 | Windows 11 Pro N for Workstations |

Список читается скриптом напрямую из XML-манифеста WIM, поэтому
`test_unattend.py --drive X` показывает реальное имя для выбранного
индекса и падает, если индекса нет.

## Раскладки клавиатуры

Формат `<LCID языка>:<ID раскладки>`:

| Код | Что это |
|---|---|
| `0409:00000409` | Английский (США), US |
| `0419:00000419` | Русский, стандартная раскладка |
| `0409:00000409;0419:00000419` | Английский первым, русский вторым |

Раскладка не требует наличия языкового пакета: файлы `kbd*.dll` входят в
базовый образ. А вот `UILanguage = ru-RU` потребует языковой пакет в медиа.

## Часовые пояса (Россия)

| Зона | Значение |
|---|---|
| Калининград (UTC+2) | `Kaliningrad Standard Time` |
| Москва (UTC+3) | `Russian Standard Time` |
| Саратов (UTC+4) | `Saratov Standard Time` |
| Самара (UTC+4) | `Russia Time Zone 3` |
| Екатеринбург (UTC+5) | `Ekaterinburg Standard Time` |
| Омск (UTC+6) | `Omsk Standard Time` |
| Красноярск (UTC+7) | `North Asia Standard Time` |
| Иркутск (UTC+8) | `North Asia East Standard Time` |
| Якутск (UTC+9) | `Yakutsk Standard Time` |
| Владивосток (UTC+10) | `Vladivostok Standard Time` |
| Магадан (UTC+11) | `Magadan Standard Time` |
| Камчатка (UTC+12) | `Russia Time Zone 11` |

`Saratov Standard Time` есть в Windows 11 24H2+ (проверено на 26300:
UTC+04:00, DST поддерживается). В более старых сборках этой зоны может не
быть — тогда используйте `Russia Time Zone 3` (тот же UTC+4).

## Как добавить свои файлы в установку

| Куда положить в `payload/oem/` | Куда попадёт на целевой системе |
|---|---|
| `$$\Setup\Scripts\МойСкрипт.ps1` | `%windir%\Setup\Scripts\МойСкрипт.ps1` |
| `$1\Drivers\<vendor>\*.inf` | `C:\Drivers\...` — ставится `pnputil /add-driver /subdirs /install` |

Драйверы для WinPE (видимость диска при Intel RST/VMD) кладутся не в `payload/oem`,
а в `payload/winpe-drivers/`: деплой копирует их в `$WinPEDriver$` в корне медиа,
откуда Setup загружает `*.inf` автоматически.

Запуск своих шагов добавляйте в `payload/oem/$$/Setup/Scripts/SetupComplete.cmd`
(выполняется один раз, от имени SYSTEM, до первого входа).
Твики под пользователя лежат в `30-user-tweaks.reg` и применяются не к `HKCU`,
а к хайву `HKU\DefaultUser` (`C:\Users\Default\NTUSER.DAT`) — тогда значения
наследует каждый новый профиль. Файл уже вызывается из `SetupComplete.cmd`.
