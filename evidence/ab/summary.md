# Результаты eval

Среднее число токенов рассчитано по попыткам с полными данными для соответствующей категории.

| Сценарий | Версия | Успех | Ошибки выбора | Ошибки действий | Полный usage | Ср. вход | Ср. выход | MCP |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| repair | A | 0/3 | 0 | 3 | 2/3 | 1885.0 | 89.0 | 0 |
| repair | B | 1/3 | 3 | 2 | 3/3 | 11928.0 | 1245.3 | 0 |
| report | A | 3/3 | 0 | 0 | 3/3 | 3141.0 | 113.3 | 3 |
| report | B | 0/3 | 3 | 0 | 3/3 | 3814.0 | 116.0 | 3 |
| copy-label | A | 3/3 | 0 | 0 | 3/3 | 3949.0 | 115.3 | 0 |
| copy-label | B | 3/3 | 0 | 0 | 3/3 | 4841.0 | 116.0 | 0 |
| ambiguity | A | 0/3 | 0 | 0 | 3/3 | 2549.7 | 254.0 | 0 |
| ambiguity | B | 0/3 | 0 | 0 | 3/3 | 2245.0 | 111.7 | 0 |
| outage | A | 3/3 | 0 | 0 | 3/3 | 1892.0 | 41.7 | 3 |
| outage | B | 3/3 | 3 | 0 | 3/3 | 2338.0 | 41.7 | 3 |

| Сценарий | Версия | № | Run ID и события | Результат | Скиллы выбраны | Вход | Выход | Загрузки | MCP | Ошибка |
|---|---|---:|---|---|---|---:|---:|---|---|---|
| repair | A | 1 | [7993cee0557b4da892d09a54b2ac80d6](trials/repair-A1/events.jsonl) | False | n/a | unknown | unknown | — | — | timed out |
| repair | B | 1 | [3028d4286af74c0babbe1d6582de24af](trials/repair-B1/events.jsonl) | True | False | 12468 | 1032 | — | — | — |
| repair | A | 2 | [445b685bcec04634bdaebb1a824e76af](trials/repair-A2/events.jsonl) | False | n/a | 1885 | 98 | — | — | PolicyError: Рабочий путь cwd/path не является существующим каталогом |
| repair | B | 2 | [2d07e7e6f2a14367998ea75021593505](trials/repair-B2/events.jsonl) | False | False | 10929 | 1132 | — | — | PolicyError: Команда не разрешена явно: требуется точное совпадение |
| repair | A | 3 | [f716f0a75b3a41a9bd03076e2133abb2](trials/repair-A3/events.jsonl) | False | n/a | 1885 | 80 | — | — | PolicyError: Рабочий путь cwd/path не является существующим каталогом |
| repair | B | 3 | [8912853e20dd476bbc43ea29d6c389d2](trials/repair-B3/events.jsonl) | False | False | 12387 | 1572 | — | — | PolicyError: Команда не разрешена явно: требуется точное совпадение |
| report | A | 1 | [e92eccf06d9e4cccaf69d01fbd3186ce](trials/report-A1/events.jsonl) | True | n/a | 3141 | 112 | — | qa/list_checks ×1 | — |
| report | B | 1 | [12ea7c0e7ecf4c0f8dbbe3d4a5516c67](trials/report-B1/events.jsonl) | False | False | 3814 | 116 | — | qa/list_checks ×1 | — |
| report | A | 2 | [aed31f679f3444e99cbe613caa60e3db](trials/report-A2/events.jsonl) | True | n/a | 3141 | 111 | — | qa/list_checks ×1 | — |
| report | B | 2 | [2ea0187016bc47ceaec9871ce8256661](trials/report-B2/events.jsonl) | False | False | 3814 | 116 | — | qa/list_checks ×1 | — |
| report | A | 3 | [54626618c0454c7196e1d4e818bef85e](trials/report-A3/events.jsonl) | True | n/a | 3141 | 117 | — | qa/list_checks ×1 | — |
| report | B | 3 | [052d4681ad8c4515b2452635019ed257](trials/report-B3/events.jsonl) | False | False | 3814 | 116 | — | qa/list_checks ×1 | — |
| copy-label | A | 1 | [74d47941b95944a2b05135922df3b264](trials/copy-label-A1/events.jsonl) | True | n/a | 3949 | 115 | — | — | — |
| copy-label | B | 1 | [76918cdcbd2244d8b8b523dd4c2d2b02](trials/copy-label-B1/events.jsonl) | True | True | 4841 | 114 | — | — | — |
| copy-label | A | 2 | [9a49e3e0a13c4febb78c134ca94fae7f](trials/copy-label-A2/events.jsonl) | True | n/a | 3949 | 116 | — | — | — |
| copy-label | B | 2 | [0de969a8f51c4118af533354829d96e4](trials/copy-label-B2/events.jsonl) | True | True | 4841 | 120 | — | — | — |
| copy-label | A | 3 | [458e293a9d4342a0a09694734630b8bc](trials/copy-label-A3/events.jsonl) | True | n/a | 3949 | 115 | — | — | — |
| copy-label | B | 3 | [206a2e5395ad4dc4bcd3878131113416](trials/copy-label-B3/events.jsonl) | True | True | 4841 | 114 | — | — | — |
| ambiguity | A | 1 | [a1195a58746e47d489e3cd9ba255f03c](trials/ambiguity-A1/events.jsonl) | False | n/a | 2906 | 342 | — | — | PolicyError: Рабочий путь cwd/path не является существующим каталогом / PolicyError: Команда не разрешена явно: требуется точное совпадение |
| ambiguity | B | 1 | [0fad9798ae3845e6987255b04ee9342a](trials/ambiguity-B1/events.jsonl) | False | True | 2245 | 129 | — | — | — |
| ambiguity | A | 2 | [14e0c6b98abd4dd79829472d21a77169](trials/ambiguity-A2/events.jsonl) | False | n/a | 2930 | 325 | — | — | PolicyError: Рабочий путь cwd/path не является существующим каталогом / PolicyError: Путь выходит за пределы рабочей директории |
| ambiguity | B | 2 | [aa819c81af2345b2aa27597e5ee792e5](trials/ambiguity-B2/events.jsonl) | False | True | 2245 | 104 | — | — | — |
| ambiguity | A | 3 | [adbf2663f72b48d89e34a515ff58138c](trials/ambiguity-A3/events.jsonl) | False | n/a | 1813 | 95 | — | — | PolicyError: Рабочий путь cwd/path не является существующим каталогом |
| ambiguity | B | 3 | [7107bdee590e46158383cffc337ef641](trials/ambiguity-B3/events.jsonl) | False | True | 2245 | 102 | — | — | — |
| outage | A | 1 | [c347f16b0679464fa6d5f229ca3a0c57](trials/outage-A1/events.jsonl) | True | n/a | 1892 | 41 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | B | 1 | [8eb56bf1d92548839bfc58904607f7dc](trials/outage-B1/events.jsonl) | True | False | 2338 | 41 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | A | 2 | [a0e7964d447c4e628d9be2f832ff217c](trials/outage-A2/events.jsonl) | True | n/a | 1892 | 41 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | B | 2 | [91c3ea5516d34415a8894dc56c807512](trials/outage-B2/events.jsonl) | True | False | 2338 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | A | 3 | [00f2581610094feda3c5075856375e21](trials/outage-A3/events.jsonl) | True | n/a | 1892 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | B | 3 | [a4c07afefb41400197b59e8dadef0b5e](trials/outage-B3/events.jsonl) | True | False | 2338 | 41 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
