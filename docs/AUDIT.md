# Технический аудит и план улучшений `decky-neural-rendering`

- **Репозиторий:** `https://github.com/5vi5t/decky-neural-rendering`
- **Проанализированная версия:** `v0.9.2` (базовый коммит `80a017c`)
- **Статус реализации:** **Все 4 фазы выполнены** (исправлены баги BUG-01..BUG-17, внедрены оптимизации I/O и CPU, улучшения UI/UX и модульный рефакторинг бэкенда и фронтенда; подтверждено 65 Python-тестами и 30 JS/UI-тестами в EN и RU локалях).
- **Объём аудита:** 100% исходного кода (`main.py`, `py_modules/*.py`, `src/*.ts(x)`), конфигурации, скрипты сборки, CI workflow и все тестовые наборы (`tests/*`).

---

## 1. Общая оценка и сильные стороны

Проект находится на высоком инженерном уровне для плагина Decky Loader. В версиях `0.8.x–0.9.2` проделана большая работа по надёжности, которую важно сохранить при дальнейших доработках:

- **Журналируемые файловые транзакции (`py_modules/dnr_files.py`):** фиксация намерений в `transaction.json`, идемпотентное восстановление (`recover`), проверка `inode` корневой папки игры и контрольных сумм до/после замены.
- **Идемпотентность RPC и оптимистичные блокировки:** operation receipts, fencing запоздалых запросов (`operation_status(..., fence=True)`) и проверка `revision`.
- **Безопасность цепочки поставок:** проверка SHA-256 и размеров для всех архивов, модели и обновлений плагина; проверка подписанного GitHub-коммита с трейлером `DNR-Catalog-SHA256` для удалённого `engines.json`.
- **Аккуратная работа со Steam Launch Options (`src/steam.ts`):** защита пользовательских опций, сохранение аргументов игры при миграции, откаты при ошибке `reconnect`.
- **Качественное тестирование:** тесты прогоняют реальный собранный Rollup-бандл `dist/index.js`, проверяют все 39 привязок INI и имеют опциональные Wine-пробы для реального C++-парсера upstream.

Вместе с тем глубокий построчный аудит выявил **ряд критических и серьёзных ошибок**, архитектурных ограничений, узких мест производительности и проблем UI/UX для Gaming Mode / геймпада.

---

## 2. Сводная матрица проблем

| ID | Приоритет | Область | Краткое описание |
|---|---|---|---|
| **BUG-01** | **P0** | INI-парсер / Данные | `render()` портит INI при пустом значении ключа (`lstrip()` съедает `\n`), падение на UTF-8 BOM, рассинхрон `parse()`/`neural_switch()`, `-0.0` → `'-0'` |
| **BUG-02** | **P0** | ФС / Транзакции | `os.link()` падает на ФС без hard links (exFAT/FAT32/часть FUSE), нет `fsync` в `atomic_file()` и на директориях, потеря исходной ошибки в `recover()` |
| **BUG-03** | **P0** | Обновления | `verify_update()` хардкодит внутренние файлы `py_modules/*` — любой будущий рефакторинг сломает автообновление у пользователей |
| **BUG-04** | **P0** | Отказоустойчивость | Один повреждённый JSON в `installs/*.json` или `engine-job.json` роняет `_main()`, `list_games()` и блокирует `_attach()` для всех игр |
| **BUG-05** | **P0** | UI / RPC / Зависание | Бесконечный `while (true)` в `mutate()` без проверки unmount/лимита; 15-секундный таймаут на `attach_game` вызывает преждевременный `fence` и `Result unknown` |
| **BUG-06** | **P1** | Бэкапы / Данные | Потеря оригинального бэкапа изменённого `ReShade.ini` при смене `ReShade` → `OptiScaler` или переносе |
| **BUG-07** | **P1** | Concurrency / Движок | Общий `self._progress` для параллельных операций, зависание `running=True` при ошибке записи `engine-job.json`, прогресс > 100% |
| **BUG-08** | **P1** | UI / Статус | `Session` никогда не показывает `Game running: No` — при закрытой игре всегда отображается `Unknown` |
| **BUG-09** | **P1** | Runtime-монитор | Лог `dlssnr-amd.log` > 1 MiB ломает `evidence()` и `previous_size`; потоконебезопасный единый `self._monitor`; ложный `other-exe` на helper-процессах |
| **BUG-10** | **P1** | Библиотека Steam | Парсер `shortcuts.vdf` отбрасывает ВСЕ non-Steam игры аккаунта при встрече любого Binary VDF тега кроме `0, 1, 2, 8` |
| **BUG-11** | **P1** | Steam Launch / UX | `Retry Steam only` и отключение `outside` non-Steam shortcut не очищают параметры запуска Steam |
| **BUG-12** | **P1** | UI / Состояние | Stale closure и non-null assertion `status!` в `change()` / `useEffect([visible])`; не сбрасывается `plan`; кнопка `recoverFiles` без защиты от повторных нажатий |
| **BUG-13** | **P1** | Процессы / Proton | `require_closed()` пропускает 64-битный `SteamGameId` у shortcuts, ложно срабатывает на остаточном `wineserver`, регистрозависим к `z:\` |
| **BUG-14** | **P2** | INI / Логика | `RenoDX.Enabled = 0` молча принимается при `Use game INI` без предупреждения в UI |
| **BUG-15** | **P2** | Сеть / Версии | 5-минутная CDN-рассинхронизация `raw.githubusercontent.com` vs `api.github.com/commits` в `check_catalog`; краш `latest_release` на prerelease |
| **BUG-16** | **P2** | Утечка диска | Неограниченный рост `data/receipts/`, осиротевшие `data/tmp*` (2–6 ГБ), старые `engine-*` и `backups/<appid>/*` |
| **BUG-17** | **P2** | Безопасность / Логи | TOCTOU в `dnr_files.fingerprint()` (нет `O_NOFOLLOW | O_NONBLOCK`); полное отсутствие логирования через `decky.logger` |

---

## 3. Подробный разбор ошибок и уязвимостей

### BUG-01 [P0]: Порча `dlssnr-amd.ini` при пустом значении, краш на UTF-8 BOM и расхождение двух парсеров

- **Файлы:** `py_modules/dnr.py:39, 55-68, 86-103, 141`, `main.py:701, 718, 768`
- **Суть проблемы:**
  1. **Склеивание строк INI (`dnr.py:141`):**
     ```python
     suffix = lines[i].partition('=')[2].lstrip()[len(values[key]):]
     lines[i] = f"{key.split('.')[-1]} = {value}{suffix}"
     ```
     Метод `.lstrip()` без аргументов удаляет не только пробелы/табы, но и символы переноса строки `\r\n`! Если у ключа в INI пустое значение (`NRIntensity = \n`), `.lstrip()` съедает `\n`, и `render()` склеивает две строки в одну:
     `NRIntensity = 1NRLocalTone = 1` (подтверждено воспроизведением).
  2. **Слом на UTF-8 BOM (`main.py:701, 718`):** файлы декодируются через `.decode('utf-8')`, а не `'utf-8-sig'`. Если Windows/Wine-редактор сохранил INI с BOM (`\ufeff[Network]`), `raw.startswith('[')` возвращает `False` — вся секция `[Network]` теряется, и парсер падает с `Incomplete NR configuration: Network.History Precision`.
  3. **Два несогласованных парсера INI (`dnr.py:55-68` vs `dnr.py:86-103`):** `neural_switch()` и `parse()` по-разному разбирают заголовки секций (`line[1:].partition(']')[0]` vs `raw.strip('[]')`). Более того, если в INI записано нестандартное значение `NeuralUplift` (например, `1.0`), `parse()` его принимает, `neural_switch()` возвращает `None`, `render()` не трогает `NeuralUplift` при изменении другого поля (например, `Intensity`), а затем `verify()` (`main.py:768`) падает с вводящей в заблуждение ошибкой `Neural rendering INI readback failed`, блокируя сохранение всех настроек.
  4. **Отрицательный ноль (`dnr.py:39`):** `format(float('-0.0'), '.5f').rstrip('0').rstrip('.')` возвращает `'-0'` вместо `'0'`.
- **Решение:**
  - Заменить `.lstrip()` в `dnr.py:141` на `.lstrip(' \t')` и гарантировать сохранение оригинального line ending (`\r\n` / `\n`).
  - Декодировать INI с корректной обработкой BOM (сохранять префикс BOM отдельно или снимать при чтении) и безопасным fallback/сообщением при не-UTF-8 комментариях.
  - Унифицировать парсинг секций/ключей в один общий парсер, из которого работает и `neural_switch()`.
  - Нормализовать `-0.0` в `0.0` (`val = 0.0 if num == 0 else num`).

---

### BUG-02 [P0]: Сбой `os.link()` на exFAT/FAT32/FUSE и неполная гарантия устойчивости к отключению питания (`fsync`)

- **Файлы:** `py_modules/dnr_files.py:153-177`, `main.py:92-100`
- **Суть проблемы:**
  1. В `dnr_files.py:161-162`:
     ```python
     if source and path.suffix in ('.ini', '.profile'):
         os.link(path, row['saved'])  # no gap for the live INI reader
     ```
     На файловых системах без поддержки жёстких ссылок (exFAT, FAT32, часть FUSE/NTFS-3G/сетевых монтирований, часто используемых на внешних накопителях и SD-картах) `os.link()` выбрасывает `OSError` (`EPERM` / `ENOTSUP` / `EXDEV`). Это **полностью блокирует** сохранение любых настроек профиля, сброс профиля и `resolve_ini` для игр на таком диске.
  2. В `main.py:92-100` (`atomic_file`) и `copy_to()` отсутствует `os.fsync()` для записываемого файла и для родительской директории после `temp.replace(path)`. В `dnr_files.py:153-156` `os.fsync()` делается для `transaction.json`, но не для его родительской директории. При реальном отключении питания (power cut) метаданные переименования или содержимое манифеста могут не сброситься на диск.
  3. В `dnr_files.py:173-175`: если в `except Exception:` функция `recover(plugin, journal)` сама выбросит исключение, исходная ошибка теряется (нет `raise ... from orig` / контекста первичного сбоя).
- **Решение:**
  - Сделать fallback для `os.link`:
    ```python
    try:
        os.link(path, row['saved'])
    except OSError:
        copy(path, Path(row['saved']))
    ```
    (При этом для live INI reader файл `path` по-прежнему не пропадает ни на миллисекунду, т.к. `copy_to` заменяет его атомарно через `replace`.)
  - Добавить `fsync` файла (и опционально `fsync` директории через `os.open(parent, os.O_RDONLY)`) в `atomic_file()`.
  - Логировать исходное исключение и сохранять его причину при падении `recover()`.

---

### BUG-03 [P0]: `verify_update()` блокирует будущие автообновления при любом изменении структуры `py_modules`

- **Файлы:** `main.py:155-171`, `scripts/package-plugin.sh:16`
- **Суть проблемы:**
  ```python
  if (...
      or prefix + "py_modules/dnr.py" not in names or prefix + "engines.json" not in names
      or prefix + "py_modules/dnr_library.py" not in names
      or prefix + "py_modules/dnr_runtime.py" not in names
      or prefix + "settings.json" not in names or prefix + "py_modules/dnr_files.py" not in names
      or prefix + "dist/index.js" not in names or prefix + "main.py" not in names
      or archive.testzip() is not None):
      raise ValueError("Incomplete or mismatched plugin update")
  ```
  Во время обновления плагина **старая установленная версия** исполняет свой `verify_update()` на новом ZIP. Если в будущей версии `v1.0.0` переименовать, объединить или удалить любой внутренний файл (например, разбить `dnr.py` или перенести модули в пакет `py_modules/dnr/`), встроенное обновление у всех пользователей на `v0.9.2` гарантированно упадёт с `Incomplete or mismatched plugin update`.
- **Решение:**
  - В `verify_update()` проверять только стабильный внешний контракт Decky-плагина: `plugin.json` (`name`), `package.json` (`version`), `main.py`, `dist/index.js`, безопасность путей и `archive.testzip() is None`. Целостность полного состава архива уже гарантируется SHA-256 релизного ZIP.
  - В `scripts/package-plugin.sh` упаковывать каталог `py_modules` целиком (исключая `__pycache__` и `*.pyc`), а не ручным списком файлов.

---

### BUG-04 [P0]: Один повреждённый JSON-файл роняет весь плагин (`_main`, `list_games`, `_attach`)

- **Файлы:** `main.py:553-556, 579-586, 1080-1081`
- **Суть проблемы:**
  1. `_main()` (`main.py:553-556`): `self._engine_job = json.loads(last.read_text())` не обёрнут в `try/except`. Если `engine-job.json` повреждён/пуст после сбоя питания, **весь плагин падает на старте** в Decky Loader.
  2. `_library()` (`main.py:579-586`): обходит `(self._data() / 'installs').glob('*.json')` и вызывает `self._installed(appid)` без обработки ошибок. Один повреждённый файл или посторонний `*.json` ломает `list_games()` целиком — пользователь не видит ни одной игры.
  3. `_attach()` (`main.py:1080-1081`): `json.loads(record.read_text())['directory']` без `try/except` — один повреждённый манифест блокирует подключение всех остальных игр.
- **Решение:**
  - В `_main()` при невалидном `engine-job.json` логировать ошибку, переименовывать повреждённый файл в `.corrupt` и выставлять безопасное состояние `Interrupted`.
  - В `_library()` и `_attach()` обрабатывать `(OSError, ValueError, KeyError, TypeError)` для каждой записи отдельно, логировать проблемный `appid` и при необходимости помечать запись как `corrupted` в UI, не ломая остальные игры.

---

### BUG-05 [P0]: Зависание `mutate()` в бесконечном `while (true)` и преждевременный fencing `attach_game` после 15 секунд

- **Файлы:** `src/index.tsx:522-562`, `main.py:617-627`
- **Суть проблемы:**
  1. **Таймаут 15 сек для тяжёлой файловой операции (`src/index.tsx:526`):** `mutate()` ограничивает любой вызов `send(id, rev)` жёстким таймаутом `within(..., 15)`, включая `attach_game` (которая копирует ~600–900 МБ весов с 3-кратным пересчётом SHA-256 и на SD-карте/HDD легко идёт 30–90+ секунд; при этом даже `filePlan` имеет таймаут 120 сек!).
     - После 15 сек UI преждевременно переходит в пугающее состояние `Result unknown. Reconciling…`.
     - Если RPC-запрос задержался в очереди и ещё не попал в `self._tasks`, вызов `operationStatus(id, true)` немедленно записывает на диск fence-заглушку (`Request not received`) и отменяет операцию, когда она доходит до бэкенда.
  2. **Бесконечный цикл без выхода и проверки unmount (`src/index.tsx:539-550`):**
     ```tsx
     while (true) {
       try {
         const current = await within(getStatus(appid), 15);
         ...
         break;
       } catch {
         await wait(1500);
       }
     }
     ```
     Если `getStatus(appid)` стабильно возвращает ошибку (например, игра удалена/битый манифест) или компонент размонтировался, цикл крутится **вечно**, навечно оставляя `uncertain = true` и блокируя весь интерфейс плагина (а `dnr.pending` остаётся в `localStorage`).
- **Решение:**
  - Передавать в `mutate(send, timeoutSeconds)` адекватный таймаут для типа операции (15s для `save_settings`, 120–180s для `attach_game` / `remove`) либо сделать `attach_game` фоновой задачей по паттерну `start_engine` + polling прогресса.
  - Не ставить `fence=true` на первом же опросе `operationStatus` после локального таймаута — сначала делать 2–3 безопасных опроса `fence=false` (как уже сделано в `engine-recovery` для `start_engine`).
  - Добавить ref `mountedRef`, ограничение попыток реконсиляции `getStatus` (например, 5 попыток с exponential backoff) и корректное освобождение UI при ошибке.

---

### BUG-06 [P1]: Потеря бэкапа оригинала `ReShade.ini` при смене `ReShade` → `OptiScaler` или переносе

- **Файлы:** `main.py:878-892`
- **Суть проблемы:**
  Если у игры до подключения существовал оригинальный `ReShade.ini` (сохранён в `old['backup']`), пользователь затем отредактировал установленный `ReShade.ini` (`edited == True`), а позже переключился на `OptiScaler` (`rel is None`), то файл пропускается и не попадает в новый `manifest['files']`, а его оригинал не копируется в новый `manifest['backup']`. Связь со старым бэкапом навсегда теряется из манифеста.
- **Решение:**
  - При `edited and rel is None`: либо явно предупреждать пользователя, что кастомный `ReShade.ini` остался в папке (и переносить запись о его `original` в поле вроде `detached_backups` / сохранять копию оригинала в новый `backup`), либо сохранять его запись в манифесте с флагом `preserved: true`.

---

### BUG-07 [P1]: Гонки состояний в `start_engine`/`_run_engine`, общий `self._progress` и прогресс > 100%

- **Файлы:** `main.py:668, 953-956, 1032-1055`
- **Суть проблемы:**
  1. **Один `self._progress` на весь плагин (`main.py:668`):** `install_engine` (под `_engine_lock`) и `attach_game`/`_deploy` (под `_lock`) могут выполняться параллельно, но обе пишут в один `self._progress`. Прогресс одной операции перезаписывает статус и даже текст ошибки (`stage = self._progress['stage']`) другой.
  2. **Зависание `running=True` в `start_engine` (`main.py:1034-1039`):** `self._engine_job = {'running': True, ...}` присваивается **до** `atomic_file(... / 'engine-job.json')`. Если запись на диск упадёт (например, `ENOSPC`), задача не создаётся, но `self._engine_job['running']` навсегда останется `True` до перезапуска Decky.
  3. **Необработанное исключение в фоновом `Task` (`main.py:1049-1050`):** финальная запись `engine-job.json` в `_run_engine()` находится вне `try/except`. При нехватке места на диске задача падает с "Task exception was never retrieved", а на диске остаётся `running: true`.
  4. **Выход процента за 100% (`main.py:956`):** `2 + i * 32 + int(percent * .38)` при `i=2, percent=100` даёт `104%`.
- **Решение:**
  - Разделить `self._engine_progress` и `self._game_progress` (или хранить прогресс внутри конкретного job/operation объекта).
  - В `start_engine()` и `_run_engine()` выполнять запись `engine-job.json` через `asyncio.to_thread` внутри `try/except`, выставлять `self._engine_job` только после успешного создания задачи и зажимать процент через `min(100, max(0, ...))`.

---

### BUG-08 [P1]: `Session` никогда не показывает `Game running: No`

- **Файлы:** `src/session.tsx:99-101`
- **Суть проблемы:**
  ```tsx
  const state = (value?: boolean | null) =>
    value ? tr("Yes", "Да") : value === false ? tr("No", "Нет") : tr("Unknown", "Нет данных");
  const game = sample?.game ? `${state(true)} · EXE` : steam ? `${state(true)} · Steam` : state(undefined);
  ```
  В третьей ветке тернарного оператора передаётся `state(undefined)` вместо `state(steam)`. В результате даже когда `Router.RunningApps` точно доступен и игра закрыта (`steam === false`), пользователь всегда видит **`Game running: Unknown` / `Игра запущена: Нет данных`**.
- **Решение:**
  Заменить `state(undefined)` на `state(steam)`.

---

### BUG-09 [P1]: Поломка мониторинга при логе > 1 MiB, потоконебезопасность `Monitor` и ложный `other-exe`

- **Файлы:** `py_modules/dnr_runtime.py:173-197, 201-277`, `main.py:345, 714`
- **Суть проблемы:**
  1. **Лог `dlssnr-amd.log` > 1 MiB (`dnr_runtime.py:255-270`):**
     - При чтении последнего 1 MiB заголовок сессии (`HEADER`) в начале файла отрезается -> `matching` остаётся `False` -> возвращается `{'reason': 'no-log'}` с обманчивым советом «проверить запись журнала», хотя лог активно пишется.
     - Даже если `HEADER` попал в последний MiB, `len(data)` фиксируется на `LIMIT (1048576)`, `before = samples[0][2] == LIMIT`, и условие `report_end > previous_size` (`dnr_runtime.py:187`) **никогда не выполнится** (работает только когда отчёт строго на последней строке файла).
  2. **Гонка потоков в `self._monitor` (`main.py:345, 714`):** `runtime_status` намеренно не берёт `self._lock` и запускает `self._monitor.inspect` в пуле потоков. Единственный экземпляр `Monitor` без `threading.Lock` мутирует `self.samples` и `self.last` из разных потоков одновременно; кроме того, переключение между двумя играми стирает `self.samples` для первой.
  3. **Ложный `other-exe` (`dnr_runtime.py:228-233`):** если одновременно с подключённым `exe` запущен вспомогательный бинарник в `Binaries/Win64/` (например, `UnrealCEFSubProcess.exe`, `EpicWebHelper.exe`, `ShaderCompileWorker.exe`, не попавшие в короткий стоп-лист `unreal_targets`), цикл `for path in matches: if path != exe:` перехватывает его и скрывает статус реально работающей игры.
  4. **Погрешность `info.st_mtime < started` (`dnr_runtime.py:251`):** `started` вычисляется из `SC_CLK_TCK` (шаг 10 мс) + `time.time()`; на ФС с грубым `mtime` (FAT32 — шаг 2 с) или coarse kernel time возможен ложный `no-log` сразу после старта игры.
- **Решение:**
  - Хранить состояние `Monitor` по `appid` под `threading.Lock`.
  - Для `samples` хранить **абсолютное смещение от начала файла** (`info.st_size`), а не `len(data)`. При `info.st_size > LIMIT` отдельно проверять начало файла (первые 4–8 КБ) на наличие `HEADER` или возвращать явную причину `'log-too-large'` с понятным объяснением в UI.
  - Расширить стоп-лист вспомогательных EXE (`cef`, `webhelper`, `overlay`, `worker`, `updater`, `helper`, `eos`) и при наличии точного совпадения подключённого `exe` с загруженным `dxgi.dll` отдавать приоритет ему.
  - Допускать небольшой допуск (например, `info.st_mtime + 2.0 < started`) для грубых ФС.

---

### BUG-10 [P1]: Парсер `shortcuts.vdf` скрывает ВСЕ non-Steam игры аккаунта при нестандартных Binary KeyValues тегах

- **Файлы:** `py_modules/dnr_library.py:39-61, 70-87`
- **Суть проблемы:**
  1. В `read_shortcuts()` обрабатываются только теги `0` (dict), `1` (string), `2` (uint32), `8` (end). Формат Steam Binary KeyValues также включает `3` (float32, 4 байта), `5` (ptr, 4 байта), `6` (color, 4 байта), `7` (uint64, 8 байт), `10` (int64, 8 байт) — их регулярно пишут сторонние утилиты (Steam ROM Manager, BoilR, Lutris, Heroic) и новые версии клиента Steam. При встрече любого из них парсер бросает `ValueError`, а `shortcut_games()` молча глотает ошибку (`continue`) — **все non-Steam игры этого аккаунта исчезают из списка без предупреждения**.
  2. В `dnr_library.py:84` тильда `~` раскрывается только для `exe`, но не для `StartDir`. Если `exe` содержит аргументы в строке (`"/path/game.exe" -dx12`), `strip('"')` ломает путь.
- **Решение:**
  - Поддержать все стандартные типы Binary KeyValues (пропускать 4 байта для `3, 5, 6`, 8 байт для `7, 10`, NUL-строку UTF-16 для `4`, и т.д.).
  - Логировать ошибку парсинга `shortcuts.vdf` через `decky.logger` и передавать предупреждение в UI (`warnings` в ответе `list_games`).
  - Раскрывать `~` также в `StartDir` и аккуратно извлекать путь в кавычках из `exe`.

---

### BUG-11 [P1]: `Retry Steam only` и отключение `outside` non-Steam shortcut не очищают параметры запуска Steam

- **Файлы:** `main.py:582-586`, `src/steam.ts:86-87, 199-203`, `src/index.tsx:614, 1286-1305`
- **Суть проблемы:**
  1. Для игр из `installs/*.json`, отсутствующих в библиотеке Steam (`outside: true`), `_library()` создаёт объект `dict(appid=..., name=..., install_dir=..., outside=True)` **без поля `shortcut`**.
  2. После `uninstall()` `outside`-игра сразу удаляется из массива `games` (`src/index.tsx:614`).
  3. В `configureLaunch()` (`src/steam.ts:86`): `if (shortcut && !game?.shortcut) return ... fallback;`. В результате ни при отключении `outside` shortcut-а, ни при нажатии `Retry Steam only` для него `SteamClient.Apps.SetShortcutLaunchOptions` **никогда не вызывается**!
- **Решение:**
  - Сохранять в `SteamReceipt` (и в манифесте) флаг `directShortcut: boolean` (или `shortcut`), чтобы при `installing === false` (удаление) `configureLaunch` мог проверить наличие `owned` записи в хранилище и корректно очистить опции запуска shortcut-а даже если `game` отсутствует в `games`.

---

### BUG-12 [P1]: Stale closures, non-null assertion `status!`, устаревший `plan` и незащищённая кнопка `recoverFiles`

- **Файлы:** `src/index.tsx:414-471, 629-676, 678-685, 1049-1061`
- **Суть проблемы:**
  1. **`change()` (`src/index.tsx:633, 643`):** обращение `status!.settings` без проверки на `undefined` — если коллбэк от popup/слайдера придёт во время смены игры, компонент упадёт с `TypeError`. При падении и `saveSettings`, и fallback `getStatus` переменная `confirmed` из замыкания может перезаписать более свежее состояние.
  2. **`useEffect([visible])` (`src/index.tsx:454-467`):** сравнение `revision.current !== status?.revision` при `status === undefined` тихо отбрасывает результат. При переоткрытии панели обновляются `status` и `settings`, но **не сбрасывается устаревший `plan`** и не синхронизируются `exe`/`mode`.
  3. **Кнопка `recoverFiles` (`src/index.tsx:1049-1061`):** нет `disabled`, нет обёртки `run(...)`, нет таймаута `within(...)` — многократные клики отправляют параллельные RPC.
  4. **`recall()` для пресетов A/B (`src/index.tsx:678-685`):** не проверяет `uncertain`, не сохраняет текущие настройки в `undo` перед применением, а последующий `select(appid)` вообще стирает `undo` — отменить применение пресета невозможно.
  5. **`Retry Steam only` (`src/index.tsx:1291`):** вызывает `getStatus(receipt.id)` без `within(...)`.
- **Решение:**
  - Убрать non-null assertions (`status!`), использовать ref для актуального `status`/`revision`.
  - При обновлении `status` на переоткрытии сбрасывать `plan`, если `revision` изменился.
  - Обернуть `recoverFiles` в `run(...)` + `within(...)` и `disabled={!!activity || uncertain}`.
  - В `recall()` сохранять `undo` до применения и обновлять состояние напрямую из результата `saveSettings` вместо полного `select(appid)`.

---

### BUG-13 [P1]: Неточности и ложные срабатывания `require_closed()`

- **Файлы:** `main.py:178-196`
- **Суть проблемы:**
  1. Для non-Steam shortcuts Steam записывает в `SteamGameId` 64-битный идентификатор `(uint64(appid) << 32) | 0x02000000`, а `SteamAppId` часто равен `0`. Проверка `SteamGameId=<32bit_appid>` в `main.py:183` их не ловит.
  2. После выхода из игры фоновые процессы `wineserver` / `reaper` ещё некоторое время хранят в `environ` старый `SteamAppId`, вызывая ложную блокировку «Close the game, then try again» (сам автор отмечает это в `tests/test_toggle.py:19`).
  3. В `cmdline` Wine часто передаёт `z:\...` в нижнем регистре, а `paths` (`main.py:184`) проверяет только `'Z:'`.
- **Решение:**
  - Для `shortcut-<account>-<id>` дополнительно добавлять в `ids` 64-битный `SteamGameId = (int(id) << 32) | 0x02000000`.
  - Исключать `wineserver` из проверки `environ` (если сама игра и `*.exe` уже не запущены) или делать короткий retry 1–2 сек.
  - Сравнивать пути в `cmdline` регистронезависимо для `Z:` / `z:`.

---

### BUG-14 [P2]: `RenoDX.Enabled = 0` не диагностируется при `Use game INI`

- **Файлы:** `py_modules/dnr.py:109`, `main.py:703, 727-734`
- **Суть проблемы:** При внешнем `RenoDX.Enabled = 0` выбор `Use game INI` пропускает ключ `RenoDX.Enabled`, сохраняя `Enabled = 0` в файле и `snapshot`, и сбрасывая `external`. Пользователь видит `Neural rendering: ON`, но RenoDX полностью отключён. (Для аналогичного `Inspect.ApplyModel = false` в UI есть отдельное предупреждение `status.bypass`, а для `RenoDX.Enabled = 0` — нет.)
- **Решение:** Добавить проверку `RenoDX.Enabled` в `status` (аналогично `bypass`), показывать предупреждение в UI и автоматически включать `Enabled = 1` при `NeuralUplift = 1` (или предлагать кнопку исправления).

---

### BUG-15 [P2]: CDN-рассинхронизация `check_catalog` и падение `latest_release` на prerelease-версиях

- **Файлы:** `py_modules/dnr.py:209-256`, `main.py:136`
- **Суть проблемы:**
  1. `latest_entry()` скачивает `engines.json` с `raw.githubusercontent.com` (кешируется CDN до 5 минут), а затем сверяет его SHA-256 с последним коммитом из `api.github.com/commits` (без кеша). В течение ~5 минут после публикации нового каталога хэши расходятся -> ложная ошибка `Unverified catalog signature or digest`. Кроме того, `check_catalog` делает анонимный запрос к `api.github.com` без fallback при rate-limit (60 req/hr на CGNAT).
  2. `main.py:136`: `tuple(map(int, current.split(".")))` упадёт с `ValueError`, если текущая версия в `package.json` содержит prerelease-суффикс (например, `0.10.0-beta.1`), хотя рядом уже есть `dnr.version_key()`.
- **Решение:**
  - В `check_catalog` сначала получать метаданные последнего подписанного коммита (`sha` коммита + трейлер `DNR-Catalog-SHA256`), а затем запрашивать `raw.githubusercontent.com/.../<commit_sha>/engines.json` по **неизменяемому SHA коммита** — это полностью устраняет окно CDN-рассинхронизации!
  - В `main.py:136` использовать `dnr.version_key()`.

---

### BUG-16 [P2]: Бесконтрольное накопление временных файлов, квитанций и старых бэкапов на диске

- **Файлы:** `main.py:559-565, 655, 869, 1013-1019`
- **Суть проблемы:**
  1. **`data/receipts/*`:** каждое сохранение настройки (включая каждое движение слайдера!) создаёт файл в `receipts/`. Очистка происходит **только** при перезапуске Decky и только для файлов старше 30 дней. За месяц активной настройки накапливаются сотни/тысячи файлов.
  2. **`data/tmp*`:** при внезапном выключении питания или `kill -9` во время установки движка или подключения игры временные директории `TemporaryDirectory(dir=self._data())` размером **2–6 ГБ** никогда не очищаются.
  3. **`data/engine-*`:** `_prune()` не вызывается в `_main()` — при сбое сразу после записи `engine.json` старая копия движка (~1–2 ГБ) висит до следующей установки.
  4. **`data/backups/<appid>/*`:** каждый `reconnect`/`upgrade` создаёт новую папку `mkdtemp`, а предыдущие папки бэкапов после успешного коммита никогда не удаляются.
- **Решение:**
  - Ограничить `receipts/` кольцевым буфером (например, хранить не более 100 последних или 7 дней + периодическая чистка при записи, а не только в `_main()`).
  - В `_main()` (только если `transaction.json` отсутствует и нет активного `engine_job`) удалять осиротевшие `tmp*` директории и вызывать `_prune()`.
  - После успешного коммита в `_deploy()` (когда `old` заменён на `manifest` и старые оригиналы верифицированно скопированы в новый `backup`) безопасно удалять `old['backup']` (если `old['backup'] != str(backup)`).

---

### BUG-17 [P2]: TOCTOU при хешировании файлов и полное отсутствие серверного логирования

- **Файлы:** `py_modules/dnr_files.py:15-26`, `py_modules/dnr.py:278-283`, `main.py` (весь файл)
- **Суть проблемы:**
  1. В `dnr_runtime.digest()` правильно используется `os.open(..., os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)` + `os.fstat()`, но в `dnr_files.fingerprint()` делается раздельные `lstat()` + `path.open('rb')` (классическое окно TOCTOU и потенциальная блокировка на FIFO).
  2. `decky.logger` **ни разу не вызывается** во всём проекте. Исключения в `_main()`, `_backfill_installs()`, `shortcut_games()`, `processes()`, `require_closed()` глотаются бесшумно — при баг-репортах от пользователей в `homebrew/logs/decky-neural-rendering` пусто.
- **Решение:**
  - Перевести `dnr_files.fingerprint()` на `os.open(..., O_RDONLY | O_NONBLOCK | O_NOFOLLOW)` + `os.fstat()`.
  - Внедрить структурированное логирование через `decky.logger` (с безопасной заглушкой `logging.getLogger('dnr')` для unit-тестов) на всех ключевых этапах: старт/миграция, транзакции, сетевые ошибки, ошибки парсинга VDF/JSON, причины отказов `require_closed`.

---

## 4. Архитектурный анализ и рекомендации

### 4.1. Декомпозиция монолитных файлов

Сейчас 65% логики сосредоточено в двух God-файлах:
- `src/index.tsx` — **1440 строк**, один компонент `Content()` с 30+ `useState`/`useRef`, 6 `useEffect`, бизнес-логикой транзакций, локальным хранилищем и рендерингом всех 5 разделов меню.
- `main.py` — **1196 строк**, класс `Plugin` совмещает RPC-роутинг, блокировки, сканер Steam, установщик движка, автообновление, 3-way merge INI, деплой файлов и миграции.

**Рекомендуемая целевая структура:**

```text
py_modules/
  dnr_config.py      # Единый INI-парсер/рендерер, валидация settings.json, 3-way merge
  dnr_store.py       # ManifestStore, ProfileStore, ReceiptStore, Presets & SteamLaunchStore
  dnr_files.py       # Транзакционный журнал (работает через ManifestStore, без доступа к _private Plugin)
  dnr_engine.py      # Каталог, загрузка, кеш движка, фоновая задача engine_job, прогресс
  dnr_deploy.py      # Планирование (file_plan), деплой, переподключение, удаление, бэкапы
  dnr_library.py     # Steam roots, ACF/VDF парсер, shortcuts.vdf, ранжирование EXE
  dnr_runtime.py     # Монитор процессов/логов (thread-safe, per-appid), require_closed
  dnr_updater.py     # Проверка и подготовка обновлений плагина
main.py              # Тонкий RPC-фасад Plugin + жизненный цикл Decky (_main/_unload)

src/
  api/rpc.ts         # Типизированные DTO-контракты и обёртка within()
  state/
    useOperation.ts  # Логика mutate(), receipts, pending recovery, abort/unmount safety
    useProfile.ts    # Очередь записей, дебаунс слайдеров, undo, пресеты
    useEngineJob.ts  # Поллинг engine_job, draft store
  components/
    GameSelector.tsx # Выбор игры, поиск, auto-select, индикатор запущенной игры
    SessionCard.tsx  # Статус процесса и NR (без ререндера родителя каждые 3 сек)
    ProfilePanel.tsx # Быстрые и расширенные настройки, пресеты A/B, Diff INI
    ConnectionPanel.tsx # Выбор EXE/режима, план файлов, legacy review, удаление, Steam retry
    MaintenancePanel.tsx # Установка/обновление движка и плагина
    ui.tsx           # Badge, CollapsibleButton, StatusNote, ConfirmBlock, formatBytes
  i18n/              # Словарь EN/RU + маппинг кодов ошибок бэкенда
  index.tsx          # Композиция экранов и definePlugin
```

### 4.2. Контракты RPC и типизация

- **Убрать полиморфный возврат `_write()` (`main.py:648-657`):** сейчас при `operation=""` метод возвращает `T`, а при `operation="id"` — `Receipt<T>`. Это скрытая мина для клиентов и тестов. Нужно разделить на явный внутренний метод и единый RPC-контракт `Receipt<T>`.
- **Заменить длинные позиционные сигнатуры на DTO-объекты:** `attachGame` принимает **8 позиционных аргументов** (`src/rpc.ts:62-64`). Переход на объект `{ appid, exe, mode, planToken, version, expectedLaunch, operation, revision }` сделает API самодокументируемым и расширяемым.
- **Синхронизировать типы `src/rpc.ts` с Python:** убрать мёртвое поле `Release.layers`, добавить `refresh?: boolean` в `listGames`, описать `TypedDict`/`dataclass` на стороне Python.
- **Убрать обратную зависимость `dnr_files.py` → приватные методы `Plugin`:** передавать в `commit()` / `recover()` минимальный протокол `ManifestStore` (`read`, `save`, `delete`, `data_dir`).

### 4.3. Хранение критичного состояния: `localStorage` → бэкенд

Сейчас критически важные данные лежат в CEF `localStorage` (`src/steam.ts`, `src/index.tsx`):
- `dnr.launch.<appid>` и `.account` (учёт того, какие Steam Launch Options принадлежат плагину — при потере плагин перестаёт удалять свои флаги при отключении игры!);
- `dnr.presets.<appid>` (именованные пользовательские пресеты A/B);
- `dnr.receipt.<account>` (квитанции Steam).

При очистке веб-кеша Steam, переустановке SteamOS или сбое профиля CEF всё это безвозвратно теряется, даже если пользователь сохранил бэкап `~/homebrew/data/decky-neural-rendering/`.
**Рекомендация:** хранить пресеты A/B и метаданные `ownedLaunch` в `DECKY_PLUGIN_RUNTIME_DIR` на бэкенде (с прозрачной миграцией из `localStorage` при первом запуске).

### 4.4. Единый источник правды (Single Source of Truth)

- **Размеры движков:** убрать захардкоженные `~382 MB` / `~232 MB` (`src/index.tsx:871-876`) — отдавать суммарные `size` прямо из `engines.json` через `engine_status()`.
- **Правила настроек:** вынести ограничение «`CC_SMALL_FP8_OPTIMIZED` не поддерживает `ModelQuality=1`» в `settings.json` (сейчас оно продублировано в 5 местах: `dnr.py:43, 76, 114`, `profile.tsx:128`, `index.tsx:637`).
- **Коды ошибок и локализация:** вместо возврата сырых английских строк с бэкенда возвращать `{ code, params, message }`, чтобы фронтенд мог локализовать все сообщения на русский/английский без «винегрета» языков в одной строке.

---

## 5. Анализ интерфейсов (UI/UX в Decky QAM и геймпад-навигация)

Quick Access Menu в Steam Gaming Mode — это узкая панель (~320px), управляемая геймпадом (D-pad / A / B).

### Выявленные проблемы UX и рекомендации:

1. **Стены однородного текста без визуальной иерархии:**
   - Все сообщения, пути, ошибки, статусы и подсказки рендерятся одинаковым `<Note>` (`14px` plain text).
   - **Решение:** ввести 4 визуальных стиля сообщений (нейтральный, успех/зелёный, предупреждение/жёлтый, ошибка/красный) и краткую статус-шапку вверху `Game` (`● NR Active · Silver Aardwold` / `○ NR Off` / `▲ Needs attention`).

2. **Простыни 64-символьных SHA-256 хешей и длинных путей в узкой колонке:**
   - В `conflicts`, `external INI`, `legacy backups` полные 64-значные хеши рвутся на 3–4 строки на каждый файл.
   - **Решение:** по умолчанию показывать короткий префикс хеша (`a1b2c3d4…9f0e`) и относительные пути от папки игры, с кнопкой «Показать полные хеши и пути» при необходимости ручной сверки.

3. **Чрезмерная вертикальная длина `Game profile`:**
   - Перед каждым контролом в `src/profile.tsx:108` вставлен отдельный `<Row><Note>{tips[key]}</Note></Row>` — это почти удваивает число элементов и высоту списка.
   - **Решение:** передавать подсказки через встроенный проп `description` компонентов `SliderField`, `ToggleField`, `DropdownItem` из `@decky/ui` — это нативный стиль Steam Big Picture и вдвое меньше прокрутки D-pad-ом.

4. **Проблемы навигации геймпадом:**
   - Кнопки-аккордеоны (`Diagnostics`, `Profile & comparison`, `Connection & files`, `Maintenance`) не показывают состояние раскрытия (`▸ / ▾`), пользователь не видит, открыт раздел или закрыт.
   - Кнопка `Connection & files` (`src/index.tsx:1175`) рендерится **вне `<PanelSection>`** — это нарушает стандартные отступы и focus-контекст Decky UI.
   - При нажатии `Restore intensity · 1` (`src/profile.tsx:144`) кнопка мгновенно исчезает из DOM -> фокус геймпада сбрасывается. Лучше оставлять её видимой в состоянии `disabled` либо явно возвращать фокус на слайдер `Intensity`.
   - При перетаскивании слайдеров геймпадом запись в INI происходит на каждом шаге без дебаунса — нужно добавить **debounce 250–350 мс** для слайдеров (сохраняя мгновенный отклик UI и немедленную запись для переключателей/выпадающих списков).

5. **Трение в частых сценариях пользователя:**
   - **Пресеты A/B:** сейчас нельзя сохранить пресет без ввода имени на экранной клавиатуре SteamOS (`!presetName.trim()`). Нужно подставлять авто-имя по умолчанию (например, `Small Opt · 1.00`), показывать краткую сводку сохранённого слота и добавить кнопку удаления слота.
   - **Кастомные Steam Launch Options:** в Gaming Mode без клавиатуры нереально перепечатать 100-символьный `VK_ADD_LAYER_PATH=...`. Добавить безопасный мастер слияния (предпросмотр `Старая строка` → `Новая строка с переменными перед %command%` + кнопка подтверждения) и/или кнопку копирования.
   - **Отмена загрузки движка:** добавить кнопку `Cancel` для отмены многоминутной загрузки/сборки `start_engine` (с корректным `cancel()` subprocess и очисткой `tmp`).
   - **Единицы измерения и проверка диска:** заменить `512000 MiB` в `space()` на адаптивное форматирование (`MiB` / `GiB`), проверять нехватку места ДО запуска скачивания или копирования и показывать явное предупреждение.
   - **Детекция железа (RDNA 4 / Mesa):** вместо статичного текстового баннера (который сейчас скрыт внутри `Maintenance`) читать `/sys/class/drm/card*/device/{vendor,device}` на бэкенде и показывать раннее предупреждение прямо на главном экране, если обнаружен не-AMD или не-RDNA 4 GPU.
   - **Шум в списке Non-Steam игр (`src/index.tsx:763-765`):** не загромождать название игры номером `account` и полным путём, когда активный аккаунт один — показывать `Non-Steam · <Имя>`, а путь выносить в подзаголовок выбранной игры.

---

## 6. Оптимизация производительности и ресурсов

1. **Ускорение `attach_game` в 2–3 раза и снижение износа диска на 50%:**
   - Сейчас при `attach_game` файлы кеша (~500–800 МБ весов `.bin`) проходят путь:
     1. Чтение `template` + запись в `stage` + SHA-256 (`main.py:1098-1100`);
     2. Повторное чтение `stage` + SHA-256 (`main.py:888`);
     3. Чтение `stage` + запись в папку игры (`dnr_files.py:165`);
     4. Чтение из папки игры + SHA-256 (`dnr_files.py:166`).
   - **Итого:** 4 чтения, 2 полные записи, 3 полных SHA-256 на каждые 500–800 МБ!
   - **Оптимизация:**
     - Не пересчитывать `sha256(assets[rel])` в `_deploy()` для неизменённых файлов (кроме отрендеренных INI), использовать проверенные хеши.
     - Для неизменяемых `.bin`-файлов копировать напрямую из `template` во временный файл в папке игры с потоковым подсчётом SHA-256 (проверяя соответствие `entry['sha256']` в процессе записи) + атомарный `replace` — **1 чтение, 1 запись, 1 SHA-256** и вдвое меньше требуемого свободного места!

2. **Устранение многократного рекурсивного сканирования папки игры (`root.rglob`):**
   - `_targets()` (`main.py:432, 444`) делает **два** полных `rglob` по всей папке игры (`*.dll` и `*.exe`), а при `attach_game` `_target()` вызывается дважды без кеша (итого до 4–8 полных обходов десятков тысяч файлов игры).
   - **Оптимизация:** объединить поиск `.exe` и upscaler-подсказок `.dll` в **один** проход `os.walk` с пропуском очевидно нерелевантных директорий (`Content/Paks`, `__pycache__`, `.git`, `shadercache`), и переиспользовать кеш `_games()` внутри `_target()`.

3. **Оптимизация 3-секундного поллинга на фронтенде и бэкенде:**
   - **Frontend (`src/index.tsx:118-123`):** `setInterval(() => refreshRunning(n => n + 1), 3000)` перерендеривает весь 1440-строчный `Content()` каждые 3 секунды, включая пересортировку `choices` (`O(N log N)` с `recent.indexOf` внутри компаратора). Нужно вынести индикатор запущенного статуса в изолированный хук, обновляющий стейт только при реальном изменении списка `runningIds`, и обернуть `choices` в `useMemo`.
   - **Backend (`py_modules/dnr_runtime.py`):**
     - В `mapped()` перевести множество `files` (inodes) в `set[bytes]` (`{str(i).encode()}`), избежав тысяч вызовов `int()` каждые 3 сек.
     - Кэшировать PID найденного процесса игры и на следующем тике сначала проверять только его (`/proc/<pid>/stat` + `start_ticks`), делая полный обход `/proc` только если процесс исчез/сменился.
     - Кэшировать результат `evidence()` для `dlssnr-amd.log` по ключу `(st_dev, st_ino, st_size, st_mtime_ns)` — при неизменном файле не читать 1 MiB с диска и не прогонять regex каждые 3 секунды, а лишь пересчитывать `age` и `fresh < 25s`.

4. **Убрать блокирующий I/O с `asyncio` event loop:**
   - Перевести все файловые операции в `_main()`, `operation_status()`, `_write()` (запись receipts), `runtime_status()` (`self._installed`), `start_engine()` и `_run_engine()` в `asyncio.to_thread()`.

5. **Постоянный кеш проверенных базовых моделей (`310.9.16`):**
   - Сейчас при ошибке на 2-м или 3-м маршруте в `_build_cache()` временная директория удаляется, и при повторе нужно снова скачивать ~185 МБ модель и несколько минут распаковывать веса. Сохранение уже проверенных по SHA-256 `CC_SMALL_FP8.bin` и `CC_SILVER_AARDWOLD.bin` в `data/models/` избавит пользователя от повторных загрузок и экстракции.

---

## 7. Качество тестирования, сборки и CI/CD

1. **Автономность Python-тестов:** сейчас 3 теста в `tests/test_plugin.py` (`test_release`, `test_update_without_api_quota`, `test_update_staging_and_downgrade_guard`) падают с `FileNotFoundError`, если заранее не выполнен `pnpm build && pnpm package`. Лучше собирать фиктивный/временный ZIP в `setUp` для юнит-тестов апдейтера, а проверку готового релизного ZIP выделить в отдельный smoke-тест (`RELEASE_ZIP=...`).
2. **Кроссплатформенность прогона тестов:** в `tests/test_plugin.py:406` (`test_running_game_must_close_first`) отсутствует декоратор `@unittest.skipUnless(sys.platform == 'linux', 'requires Linux procfs')` (в отличие от `tests/test_runtime.py:114`), из-за чего тест падает на macOS.
3. **Усиление CI (`.github/workflows/build.yml`):** добавить:
   - `ruff check` + `mypy` (или `pyright`) для Python-бэкенда;
   - `eslint` с плагином `react-hooks` (`react-hooks/exhaustive-deps` поймал бы проблему в `useEffect([visible])` в `src/index.tsx:471`).
4. **Зависимости (`package.json`):** проверить необходимость явного `@rollup/rollup-linux-x64-musl` в `devDependencies` и учитывать, что `react-test-renderer` объявлен deprecated в React 19 (для будущего переезда на `@testing-library/react`).
5. **Обязательные новые регрессионные тесты (после фиксов):**
   - `dnr.render()` на ключе с пустым значением (`NRIntensity = \n`), UTF-8 BOM и `'-0.0'`.
   - `dnr_files.commit()` с симуляцией `os.link` → `OSError(errno.EPERM)` (fallback для exFAT/FAT32).
   - Устойчивость `_main()`, `list_games()`, `_attach()` к повреждённому JSON в `installs/` и `engine-job.json`.
   - `verify_update()` на ZIP с новой структурой `py_modules/`.
   - `dnr_library.read_shortcuts()` на файле с полями типов `0x03`, `0x05`, `0x06`, `0x07`.
   - `dnr_runtime.Monitor` при логе > 1 MiB, при одновременном запуске `UnrealCEFSubProcess.exe`, и при параллельных потоках.
   - `Session`: отображение `Game running: No` при закрытой игре.
   - `mutate()`: выход из реконсиляции после N ошибок `getStatus` и при размонтировании компонента.
   - `Retry Steam only` для удалённого `outside` non-Steam shortcut.
   - Смена `ReShade` (с отредактированным `ReShade.ini`, имеющим оригинал) → `OptiScaler`.
   - Очистка осиротевших `tmp*`, старых `backups/<appid>/*` и лимит `receipts/`.

---

## 8. План исправлений (Roadmap) — статус выполнения

### Фаза 1 — Хотфикс критических багов (`v0.9.3`, приоритет P0) — ✅ Выполнено

**Цель:** устранить риск порчи файлов, зависаний UI, падений на не-ext4 дисках и блокировки будущих автообновлений.

1. **Починить INI-парсер и валидацию (`py_modules/dnr.py`, `main.py`):** ✅
   - Заменено `.lstrip()` на `.lstrip(' \t')` в `dnr.render()`.
   - Добавлена поддержка UTF-8 BOM, безопасное декодирование `decode_ini()` и нормализация `-0.0` → `0`.
   - Объединена логика `neural_switch()` с общим парсером `_iter_ini_entries()`, добавлена явная ошибка при невалидном `NeuralUplift`.
2. **Укрепить файловые транзакции (`py_modules/dnr_files.py`, `py_modules/dnr_store.py`):** ✅
   - Добавлен fallback `copy()` при отказе `os.link()` (поддержка exFAT/FAT32/FUSE).
   - Добавлен `os.fsync()` в `atomic_file()` (файл + родительская директория) и сохранение исходной ошибки при сбое `recover()`.
3. **Ослабить жёсткую проверку состава ZIP в `verify_update()` (`py_modules/dnr_updater.py`, `scripts/package-plugin.sh`):** ✅
   - Проверяется только внешний контракт Decky (`plugin.json`, `package.json`, `main.py`, `dist/index.js`, безопасность путей, `testzip()`).
   - `scripts/package-plugin.sh` упаковывает `py_modules/` динамически (без `__pycache__`) и проверяет байткод через `compileall`.
4. **Изолировать битые JSON (`py_modules/dnr_store.py`, `py_modules/dnr_engine.py`, `main.py`):** ✅
   - Защищены `_main()` (`engine-job.json`), `_library()` и `_attach()` от одного повреждённого файла.
5. **Починить `mutate()` и `Session` (`src/hooks/useOperation.ts`, `src/session.tsx`):** ✅
   - Таймаут 120s для `attachGame`/`remove`, 15s для быстрых операций; первые 2 проверки `operationStatus` с `fence=false`.
   - Ограничен цикл реконсиляции `getStatus` (5 попыток) с проверкой `mounted`.
   - Исправлено `state(undefined)` → `state(steam)` в `src/session.tsx`.

---

### Фаза 2 — Стабилизация, диагностика и очистка диска (`v0.9.4`, приоритет P1–P2) — ✅ Выполнено

1. **Движок и прогресс (`py_modules/dnr_engine.py`, `main.py`):** ✅ Разделены `_engine_progress` и `_progress`, процент зажат в `[0, 100]`, запись `engine-job.json` вынесена в `to_thread` с `try/except`, `running=True` ставится после записи.
2. **Runtime-монитор и процессы (`py_modules/dnr_runtime.py`):** ✅ `Monitor` потокобезопасен (`threading.Lock`) и per-appid, починен парсинг `dlssnr-amd.log` > 1 MiB (абсолютные смещения + чтение `HEADER` в начале файла + статус `log-too-large`), расширен фильтр helper-EXE, починен `require_closed()` для 64-битного `SteamGameId` shortcuts, `wineserver` и `z:\`.
3. **Библиотека, бэкапы и Steam Launch (`py_modules/dnr_library.py`, `py_modules/dnr_deploy.py`, `src/steam.ts`):** ✅ Поддержаны все Binary KeyValues теги (`0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11`), `~` в `StartDir`, кавычки с аргументами; сохранён `directShortcut` для `Retry Steam only` и `outside` shortcuts; сохраняется оригинал отредактированного `ReShade.ini` при смене режима; добавлена диагностика `RenoDX.Enabled = 0`; починен CDN-лаг `check_catalog` через pinned SHA коммита и `dnr.version_key()` в `latest_release()`.
4. **Гигиена диска, безопасность и логи (`py_modules/dnr_store.py`, `py_modules/dnr_files.py`, `py_modules/dnr_log.py`):** ✅ Ротация `data/receipts/` (лимит 100 / 7 дней), очистка `data/tmp*` и `_prune()` в `_main()`, удаление устаревшего `old['backup']` после коммита; `fingerprint()` переведён на `O_NOFOLLOW | O_NONBLOCK`; подключён `dnr_log` (`decky.logger`).
5. **Фронтенд-гонки (`src/index.tsx`):** ✅ Убраны `status!`, защищена кнопка `recoverFiles`, сбрасывается `plan` при смене `revision` на переоткрытии, сохраняется `undo` при `recall()`.

---

### Фаза 3 — Оптимизация производительности и UX для Gaming Mode (`v0.10.0`) — ✅ Выполнено

1. **Оптимизация I/O и CPU:** ✅ Однопроходное потоковое копирование + SHA-256 неизменяемых файлов шаблона (`verified_copy_to`), один `os.walk` в `scan_targets()`, кэш PID + `set[bytes]` для inodes + кэш `dlssnr-amd.log` в `Monitor`, вынос файлового I/O с `asyncio` event loop, постоянный кеш проверенных базовых моделей (`data/models/`).
2. **Улучшения UI/UX и геймпада:** ✅ `useRunningApps` (ререндер только при изменении запущенных ID + `setTimeout`), `useMemo` для списка игр, визуальные тона `Note`, сворачиваемые SHA-256 (`shortHash`), подсказки контролов в `description`, `SectionToggle` (`▾/▸`), `Connection & files` внутри `PanelSection`, пресеты A/B в один клик с авто-именем и удалением, кнопка отмены загрузки `cancel_engine`, адаптивные `MiB`/`GiB` и проверка нехватки места, автоопределение GPU (`detect_gpu`), `localizeText` для RU/EN и мастер безопасного слияния кастомных опций Steam (`mergeCustomLaunch`).

---

### Фаза 4 — Архитектурный рефакторинг и усиление CI (`v1.0.0`) — ✅ Выполнено

1. `main.py` декомпозирован на модули `py_modules/{dnr_log,dnr_store,dnr_updater,dnr_engine,dnr_deploy,dnr_library,dnr_runtime,dnr_files,dnr}.py`, а `src/index.tsx` — на `src/{i18n,ui,rpc,steam,profile,session}`, `src/hooks/{useRunningApps,useOperation}` и `src/components/{MaintenancePanel,ProfilePanel,ConnectionPanel}`. ✅
2. `attach_game` поддерживает структурированный DTO (с обратной совместимостью позиционных аргументов), `dnr_files.py` работает через `ManifestStore`-протокол. ✅
3. Добавлено серверное хранение пресетов A/B и owned Steam launch options в `DECKY_PLUGIN_RUNTIME_DIR` с прозрачной синхронизацией и fallback на `localStorage`. ✅
4. Реальные размеры движков отдаются из `engines.json`, ограничения `ModelQuality` — из `settings.json`. ✅
5. Обновлены `.github/workflows/build.yml` (`ruff` + `compileall`), `package.json` (`LC_ALL=C` для независимых от локали JS-тестов), автономность `tests/test_plugin.py`, добавлены регрессионные наборы `tests/test_audit_fixes.py` и `tests/audit-fixes.test.mjs` (включая проверку UI в EN и RU локалях). ✅
