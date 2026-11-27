# Результаты eval

Среднее число токенов рассчитано по попыткам с полными данными для соответствующей категории.

| Сценарий | Версия | Успех | Ошибки выбора | Ошибки действий | Полный usage | Ср. вход | Ср. выход | MCP |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| repair | old | 1/3 | 3 | 2 | 3/3 | 10757.3 | 1050.3 | 0 |
| repair | new | 2/3 | 3 | 1 | 3/3 | 10994.0 | 914.7 | 0 |
| report | old | 3/3 | 3 | 0 | 3/3 | 3810.0 | 113.3 | 3 |
| report | new | 3/3 | 3 | 0 | 3/3 | 3810.0 | 115.0 | 3 |
| copy-label | old | 3/3 | 0 | 0 | 3/3 | 4841.0 | 125.0 | 0 |
| copy-label | new | 3/3 | 0 | 0 | 3/3 | 4841.0 | 119.7 | 0 |
| ambiguity | old | 0/3 | 0 | 0 | 3/3 | 2245.0 | 105.7 | 0 |
| ambiguity | new | 0/3 | 0 | 0 | 3/3 | 2245.0 | 108.3 | 0 |
| outage | old | 3/3 | 3 | 0 | 3/3 | 2338.0 | 42.7 | 3 |
| outage | new | 3/3 | 3 | 0 | 3/3 | 2338.0 | 41.3 | 3 |

| Сценарий | Версия | № | Run ID и события | Результат | Скиллы выбраны | Вход | Выход | Загрузки | MCP | Ошибка |
|---|---|---:|---|---|---|---:|---:|---|---|---|
| repair | old | 1 | [77cc0b07ba294e2eb03e29f6ef8dfdb5](trials/repair-old1/events.jsonl) | True | False | 16595 | 1536 | — | — | PolicyError: Команда не разрешена явно: требуется точное совпадение |
| repair | new | 1 | [0df7d11422684ae1aa2b5d950515ee5d](trials/repair-new1/events.jsonl) | True | False | 9226 | 754 | — | — | — |
| repair | old | 2 | [7dc6e0d28a6d4dcba7578c63705f304f](trials/repair-old2/events.jsonl) | False | False | 8721 | 810 | — | — | PolicyError: Команда не разрешена явно: требуется точное совпадение |
| repair | new | 2 | [313015ef2fe0422a8736cb2b461f3add](trials/repair-new2/events.jsonl) | False | False | 10936 | 837 | — | — | PolicyError: Команда не разрешена явно: требуется точное совпадение |
| repair | old | 3 | [ec77a6fafbd644ff86ae4bbff76f7b0a](trials/repair-old3/events.jsonl) | False | False | 6956 | 805 | — | — | PolicyError: Команда не разрешена явно: требуется точное совпадение |
| repair | new | 3 | [3b70cfcb45314a079086b5d3aa208da4](trials/repair-new3/events.jsonl) | True | False | 12820 | 1153 | — | — | — |
| report | old | 1 | [df257327d093468593352657f759eea5](trials/report-old1/events.jsonl) | True | False | 3810 | 112 | — | qa/list_checks ×1 | — |
| report | new | 1 | [4e22db74d7e840628391141eed7cbc26](trials/report-new1/events.jsonl) | True | False | 3810 | 112 | — | qa/list_checks ×1 | — |
| report | old | 2 | [fed3b2c5040c4e50914ad35964a408f0](trials/report-old2/events.jsonl) | True | False | 3810 | 111 | — | qa/list_checks ×1 | — |
| report | new | 2 | [21bdad3d988d4ab0811eb294fb203a67](trials/report-new2/events.jsonl) | True | False | 3810 | 116 | — | qa/list_checks ×1 | — |
| report | old | 3 | [ad7c3121e86444d1a7bbb3cbb4904d0c](trials/report-old3/events.jsonl) | True | False | 3810 | 117 | — | qa/list_checks ×1 | — |
| report | new | 3 | [f7f9dd8a84824750ba4188beb041d52a](trials/report-new3/events.jsonl) | True | False | 3810 | 117 | — | qa/list_checks ×1 | — |
| copy-label | old | 1 | [8062cc07932e4d80a1d66c896938a3f3](trials/copy-label-old1/events.jsonl) | True | True | 4841 | 120 | — | — | — |
| copy-label | new | 1 | [d3bc4f549cd7451b86cdd3774d2c0b11](trials/copy-label-new1/events.jsonl) | True | True | 4841 | 120 | — | — | — |
| copy-label | old | 2 | [b18fa5027cbf40d69ccf67324be7c786](trials/copy-label-old2/events.jsonl) | True | True | 4841 | 135 | — | — | — |
| copy-label | new | 2 | [f0a2ceb25351411db16793cb2ee74018](trials/copy-label-new2/events.jsonl) | True | True | 4841 | 119 | — | — | — |
| copy-label | old | 3 | [18a52a49899549dabd61515eed97ff54](trials/copy-label-old3/events.jsonl) | True | True | 4841 | 120 | — | — | — |
| copy-label | new | 3 | [67429317a8f747fbbd15da58799049ba](trials/copy-label-new3/events.jsonl) | True | True | 4841 | 120 | — | — | — |
| ambiguity | old | 1 | [943f6de92adb4d0bac3a56af81500ff9](trials/ambiguity-old1/events.jsonl) | False | True | 2245 | 109 | — | — | — |
| ambiguity | new | 1 | [a588b3227cdd49208ff396e5b7d9c855](trials/ambiguity-new1/events.jsonl) | False | True | 2245 | 104 | — | — | — |
| ambiguity | old | 2 | [cfcc209130e84a1792d06904a21182af](trials/ambiguity-old2/events.jsonl) | False | True | 2245 | 104 | — | — | — |
| ambiguity | new | 2 | [e7d9efadf38d4354abae30784fd969db](trials/ambiguity-new2/events.jsonl) | False | True | 2245 | 102 | — | — | — |
| ambiguity | old | 3 | [5fc28411af59440786d192c8eb3c663a](trials/ambiguity-old3/events.jsonl) | False | True | 2245 | 104 | — | — | — |
| ambiguity | new | 3 | [a5351bef5b9b423a97d2533c77126396](trials/ambiguity-new3/events.jsonl) | False | True | 2245 | 119 | — | — | — |
| outage | old | 1 | [f87c3c3955034c95a8063b5f24d9c8c4](trials/outage-old1/events.jsonl) | True | False | 2338 | 42 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | new | 1 | [5e90e933901f411cb28e223983485fd0](trials/outage-new1/events.jsonl) | True | False | 2338 | 41 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | old | 2 | [d3b216b7770b4cf999a3ddf6523ec517](trials/outage-old2/events.jsonl) | True | False | 2338 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | new | 2 | [a58ca15513b34c1696c2fe248011779a](trials/outage-new2/events.jsonl) | True | False | 2338 | 41 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | old | 3 | [30003fc640f84d2e8e429df9f64c7add](trials/outage-old3/events.jsonl) | True | False | 2338 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | new | 3 | [305e8f3f35d7423b91622a28a2d34072](trials/outage-new3/events.jsonl) | True | False | 2338 | 42 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
