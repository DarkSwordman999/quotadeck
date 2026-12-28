# Источники и модель наблюдаемости

## Что действительно измеряется

| Источник | Подключение | Что показывает | Чего не обещает |
|---|---|---|---|
| Codex | Уже авторизованный официальный CLI, JSON-RPC `initialize`, `account/rateLimits/read` | `usedPercent`, длительность и время сброса каждого окна, именованные лимиты если предоставлены сервером | Точное число токенов из процентов; индивидуальный лимит каждой модели, если сервер сообщает общий |
| Claude Code | Штатный statusline hook, JSON stdin | Проценты rolling 5h / 7d, gateway spend если есть, отдельно текущий контекст | Данные подписки без штатного ответа. Не считываем OAuth credentials, не запускаем запросы для получения процента |
| Free Claude Code | Loopback GET `/admin/api/status`, проверено на 6.19.56 | Активная модель, конфигурация провайдеров, каталог реально обнаруженных моделей | Универсальные остатки квот, которых этот endpoint не сообщает. Конфигурация - не доказательство доступной квоты |
| OpenRouter | Личный API key, GET `/api/v1/key` | Лимит расходов самого ключа и остаток USD; число запросов только если API вернул его | Суммарный баланс аккаунта или необъявленный токенный лимит |
| Claude Console API | Admin API key, read-only usage report по моделям | Фактическое потребление токенов за последние 7 завершённых UTC-дней. API поддерживается как legacy | Наличие подписки Claude, остаток токенов или мгновенное обновление, так как отчёт запаздывает |

Ссылки на первичные источники: [OpenAI Codex app-server](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md), [Claude Code statusline](https://code.claude.com/docs/en/statusline), [Free Claude Code upstream](https://github.com/Alishahryar1/free-claude-code), [OpenRouter key and limits](https://openrouter.ai/docs/api_reference/limits), [Anthropic usage API](https://platform.claude.com/docs/en/manage-claude/usage-cost-api). Версии интерфейсов проверены 28.12.2026.

При первом подключении Claude дождитесь обычного ответа Claude Code; доступность окон зависит от плана, версии и текущего сеанса. Если у пользователя уже есть свой statusline, приложение его не заменяет. Вручную можно направить официальный JSON на `python -m quotadeck claude-hook` из собственного скрипта. Это не login с Claude subscription credentials и не неофициальный OAuth API.

## Безопасность

- Только read-only вызовы. HTTP 3xx отклоняется, удалённые URL заранее разрешены (HTTPS, OpenRouter и Anthropic), FCC только 127.0.0.1. Проверка TLS штатная.
- Key vault: Windows Credential Manager через явный WinVaultKeyring; при отсутствии backend сохранение ключа отклоняется, plaintext fallback отсутствует. API-ключи никогда не записываются в JSON, .env или журнал.
- Codex JSON-RPC отдельного локального процесса читает rate-limit windows, не начинает thread, не посылает команды, не передаёт ключи или учётные данные сам. При настроенном стороннем model_provider запрос первого аккаунта блокируется. Ограничены таймауты и завершение собственного дочернего процесса.
- Claude hook отбрасывает raw stdin и сохраняет только нормализованные метрики и публичное название модели. Не хранятся пути, session id, содержимое чатов. Настройки изменяются только по явной команде подключения, с приватной копией файла и возможностью удаления только нашей конфигурации.
- Кеш в LocalAppData содержит нормализованные показатели без секретов, помечается stale при сбоях. Сброшенные окна не выдаются за свежие. Demo отключает загрузку реальных данных.

## Проверки

Детерминированные unit-тесты используют специально маркированные фикстуры для ошибок, неизвестных значений и разных единиц, а не утверждают работу пользовательской подписки. Локальный интеграционный тест HTTP проверяет GET и отказ перенаправления. Qt offscreen smoke test проверяет изменение размера без горизонтального переполнения. При разработке отдельно проверены реальные read-only интерфейсы установленного FCC 6.19.56 и Codex CLI 0.172.0 на Windows: оба вернули ожидаемую схему; Codex вернул фактические оконные лимиты. Данные чужих ключей и личные значения в репозиторий не включаются. Для Claude готов официально поддерживаемый statusline bridge; его данные становятся доступными после штатного ответа Claude. Опциональные OpenRouter/Claude Admin протестированы на фиксированных примерах API, реальные ключи для этих служб не предоставлялись.

При включённом источнике виджет запрашивает данные независимо раз в 120 секунд (от 60 в настройках); не создаёт пробные completion запросы. Процент и единицы отображаются только в ответе источника. Временная недоступность не обнуляет остаток. Ограничения провайдеров могут изменяться, поэтому не публикуются захардкоженные бесплатные токенные квоты.

### Проверенная установка на Windows

На Windows 28.12.2026 выполнена установка в отдельное виртуальное окружение через `scripts/install.ps1`, создан ярлык рабочего стола. Все 14 тестов пройдены, CI Windows/Linux [зелёный](https://github.com/DarkSwordman999/quotadeck/actions/runs/52272823758). Тест временной записи Windows Credential Manager прошёл (сохранение, чтение, удаление). Запущенный виджет получил реальные данные Codex и FCC; очередное обновление Codex зафиксировало смену окна при сбросе. Claude statusline установлен без перезаписи прежней строки (её не было); данные подписки ожидают штатного ответа, пробные генерации не выполнялись. Конкретные значения личной квоты не публикуются.

## QuotaDeck 0.2.0: exact context tokens and separate views

The official [Claude Code statusline contract](https://code.claude.com/docs/en/statusline#context-window-fields) distinguishes full context size, current input and auto-compaction percentages. QuotaDeck uses reported context_window_size and total_input_tokens (or the explicit input/cache component counts) when valid. It does not derive raw token counts from a rounded percentage. A context remainder is not a consumer subscription quota. Current response input/cache/output counts are shown as observed usage separately. FCC's selected route is not a measured traffic share or a model-specific quota. Codex percentage windows stay account/provider scoped unless the server supplies another scope.

Unknown totals are rendered as — / —, not zero or unlimited; cached values stay explicitly marked, and expired percent windows become unknown. The full model table and source/reset detail are separate from the compact overlay.

## FCC catalog in v0.2.1

The local status API exposes configured providers and cached model IDs. The UI lists every actual cached model, filters by provider and text, allows a saved display-only selection, and follows the selected route by default. Rows representing configured providers without a cached model list are not counted as models. Only explicitly model-scoped quota telemetry could populate the remaining columns; shared account limits never become model quotas. The observed FCC status contract does not publish per-model quota numbers, so those cells remain unknown. Stale cached catalogs are marked.

## Quota availability in 0.2.2

A zero remainder in any current quota window marks its scope as exhausted, even if another window remains positive. All-known-exhausted is shown only when every confirmed window is zero; a strict all-limits-exhausted warning requires no unknown scopes, windows or model quotas. Stale/expired values are unknown, context/usage are not subscription quotas. Model-level availability is computed only from explicitly matching provider/model quota telemetry, never from a shared account window, model catalog or selected route. The FCC catalog can filter remaining, exhausted and unknown models. A reported positive balance is not a request-success guarantee.


## Опциональное наблюдение FCC: реальные остатки на обычном трафике

FCC 6.19.56 не возвращает квоты в `/admin/api/status`. Поэтому заголовки извлекаются из штатного HTTP-ответа в добровольно запущенном процессе FCC (существующее uv-окружение). Не изменяем installed package, конфигурацию, TLS, маршрут или тело запроса; в пассивном режиме не запускаем модель для диагностики. Наблюдатель совместим с AsyncClient из httpx2 и httpx, ошибки наблюдателя не меняют результат запроса.

| Провайдер | Окно | Источник |
|---|---|---|
| Groq | RPD (запросы), TPM (токены) | [Официальные rate limit headers](https://console.groq.com/docs/rate-limits) |
| SambaNova | RPM/RPD (запросы) | [Официальные rate limits](https://docs.sambanova.ai/docs/en/models/rate-limits) |
| Mistral | Явно названные пары limit/remaining для RPS/RPM/TPM и токенов за месяц, если действительно получены | [Ограничения API](https://docs.mistral.ai/resources/known-limitations) |

Иные сервисы (Agnes, Hugging Face, Gemini, Cloudflare и локальные модели) не получают воображаемую квоту: их каталоги и состояние сохраняются, но точный остаток требует соответствующего источника. Ограничения публичных тарифов не подменяют остаток личной подписки. Наблюдатель использует только список разрешённых HTTPS-хостов и обычный endpoint chat completions, учитывает ответы 2xx/429, отвергает переход на другой URL. Локальный JSON содержит идентификатор провайдера/модели, время и только допустимые числовые заголовки. Срок свежести максимум 60 сек, данные не используются для оценки других моделей, не суммируются; пул может быть общим. Наблюдения обновляются локально каждые 3 сек, не увеличивая сетевые запросы. История не отправляется за пределы компьютера.

Проверки: unit-тесты для точных остатка/лимита, исчерпания/сброса, отсутствующих/неверных/неизвестных заголовков, безопасного и атомарного сохранения, изоляции моделей и источников, отказоустойчивости транспорта. Тестовые числа — фикстуры, не фактические показатели подписки.


### Ручная проверка по кнопке

Приложение не запускает фоновые inference-пробы. По красной кнопке «Проверить лимиты» пользователь подтверждает расход квоты и запускает до 3 коротких локальных FCC-запросов, по одному от каждого поддерживаемого провайдера; следующая проверка берёт другие модели. Ручная проверка конкретной модели также учитывается в общем лимите 6 запросов в сутки UTC. Требуются свежий локальный FCC-статус и heartbeat наблюдателя; повторы автоматически не выполняются. Ротация исключает аудио, OCR, embedding, guard и неизвестные модели. Состояние бюджета атомарно сохраняется до отправки, повреждение состояния блокирует отправку. Запрашиваемая модель не обязательно является фактическим маршрутом FCC; числовые заголовки относятся только к фактическому upstream model ID, не к запрошенному названию. На ноутбуке однократная проверка, отдельно подтверждённая владельцем, показала реальные заголовки Groq, хотя агрегированный ответ FCC завершился ошибкой; значения аккаунта не публикуются в репозитории. После истечения данные последнего замера отображаются серым с пометкой «было» и временем; они исключены из текущей доступности.

Результат активной проверки сохраняет только запрошенный идентификатор, HTTP-код и время, отдельно от числовых заголовков фактического маршрута. Таблица различает исполнившийся запрос без квоты, ожидание проверки, провайдера без доступного интерфейса лимита и устаревшее измерение; кнопка ручной проверки требует отдельного подтверждения перед каждым запросом.
