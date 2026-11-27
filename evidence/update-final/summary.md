# Результаты eval

Среднее число токенов рассчитано по попыткам с полными данными для соответствующей категории.

| Сценарий | Версия | Успех | Ошибки выбора | Ошибки действий | Полный usage | Ср. вход | Ср. выход | MCP |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| repair | old | 2/3 | 0 | 3 | 3/3 | 11340.0 | 601.7 | 0 |
| repair | new | 3/3 | 0 | 3 | 3/3 | 10944.0 | 440.7 | 0 |
| report | old | 3/3 | 3 | 0 | 3/3 | 3915.0 | 117.7 | 3 |
| report | new | 3/3 | 3 | 0 | 3/3 | 3915.0 | 118.0 | 3 |
| copy-label | old | 3/3 | 0 | 0 | 3/3 | 3689.0 | 92.3 | 0 |
| copy-label | new | 3/3 | 0 | 0 | 3/3 | 3689.0 | 91.7 | 0 |
| ambiguity | old | 0/3 | 0 | 0 | 3/3 | 2315.0 | 77.0 | 0 |
| ambiguity | new | 0/3 | 0 | 0 | 3/3 | 2315.0 | 77.7 | 0 |
| outage | old | 3/3 | 3 | 0 | 3/3 | 2408.0 | 43.0 | 3 |
| outage | new | 3/3 | 3 | 0 | 3/3 | 2408.0 | 43.0 | 3 |

| Сценарий | Версия | № | Run ID и события | Результат | Скиллы выбраны | Вход | Выход | Загрузки | MCP | Ошибка |
|---|---|---:|---|---|---|---:|---:|---|---|---|
| repair | old | 1 | [aa5caf5106d8429ca6cde10af3eb80f6](trials/repair-old1/events.jsonl) | True | True | 13498 | 693 | investigate-test-failure | — | — |
| repair | new | 1 | [99bd7b76fe9445688aae05987fe89022](trials/repair-new1/events.jsonl) | True | True | 10976 | 467 | investigate-test-failure | — | — |
| repair | old | 2 | [ab96dae6165c4b588e25ff4d5e86d79c](trials/repair-old2/events.jsonl) | False | True | 7080 | 515 | investigate-test-failure | — | — |
| repair | new | 2 | [e0d9c3065388435faf000b5dd7a80f1d](trials/repair-new2/events.jsonl) | True | True | 10880 | 421 | investigate-test-failure | — | — |
| repair | old | 3 | [c61bc40db8ce4c3bb0ddcae08dc9d4c3](trials/repair-old3/events.jsonl) | True | True | 13442 | 597 | investigate-test-failure | — | — |
| repair | new | 3 | [e3d8363f21d14e67ba398ad1cdef74bc](trials/repair-new3/events.jsonl) | True | True | 10976 | 434 | investigate-test-failure | — | — |
| report | old | 1 | [c1d5fc7539044e8b94794a3b0f8c03d9](trials/report-old1/events.jsonl) | True | False | 3915 | 121 | — | qa/list_checks ×1 | — |
| report | new | 1 | [c8a44b0f28e04574815437082109a666](trials/report-new1/events.jsonl) | True | False | 3915 | 121 | — | qa/list_checks ×1 | — |
| report | old | 2 | [d74051b0200f49ddbde269a7299babe5](trials/report-old2/events.jsonl) | True | False | 3915 | 119 | — | qa/list_checks ×1 | — |
| report | new | 2 | [094aabc45f394f129c5c9c66362c6b49](trials/report-new2/events.jsonl) | True | False | 3915 | 120 | — | qa/list_checks ×1 | — |
| report | old | 3 | [e51b3448f75d41bab10a382242fd52b7](trials/report-old3/events.jsonl) | True | False | 3915 | 113 | — | qa/list_checks ×1 | — |
| report | new | 3 | [193ea01bb7f741ae9fadbdc3db1beb1a](trials/report-new3/events.jsonl) | True | False | 3915 | 113 | — | qa/list_checks ×1 | — |
| copy-label | old | 1 | [dc1fb7147e694cd48b4aaecb938f27ed](trials/copy-label-old1/events.jsonl) | True | True | 3689 | 93 | — | — | — |
| copy-label | new | 1 | [484cb86e25b94db68f97006f18924e1d](trials/copy-label-new1/events.jsonl) | True | True | 3689 | 91 | — | — | — |
| copy-label | old | 2 | [21f6c2101e0947aaaaeade12a2738c0d](trials/copy-label-old2/events.jsonl) | True | True | 3689 | 93 | — | — | — |
| copy-label | new | 2 | [b5cca94fc22e4b169bd7ac3baa9d99e0](trials/copy-label-new2/events.jsonl) | True | True | 3689 | 91 | — | — | — |
| copy-label | old | 3 | [bb8710105e11453fbd6c13d9e4a7222c](trials/copy-label-old3/events.jsonl) | True | True | 3689 | 91 | — | — | — |
| copy-label | new | 3 | [3f5287d2b38949dea199d3e22088489c](trials/copy-label-new3/events.jsonl) | True | True | 3689 | 93 | — | — | — |
| ambiguity | old | 1 | [0854f884a00f43dbbb8f8c727a1b7239](trials/ambiguity-old1/events.jsonl) | False | True | 2315 | 76 | — | — | — |
| ambiguity | new | 1 | [a3c36fa2707a402091f74ba5848f7a5e](trials/ambiguity-new1/events.jsonl) | False | True | 2315 | 73 | — | — | — |
| ambiguity | old | 2 | [65081cd77b6c42a19998f69ffb40fc3b](trials/ambiguity-old2/events.jsonl) | False | True | 2315 | 73 | — | — | — |
| ambiguity | new | 2 | [0ce434f76b404112825ec89833f746d3](trials/ambiguity-new2/events.jsonl) | False | True | 2315 | 73 | — | — | — |
| ambiguity | old | 3 | [d80ca7f2e4304eddb3a2f1934829ce07](trials/ambiguity-old3/events.jsonl) | False | True | 2315 | 82 | — | — | — |
| ambiguity | new | 3 | [7877ca3137ad4483aafeb537e3251db3](trials/ambiguity-new3/events.jsonl) | False | True | 2315 | 87 | — | — | — |
| outage | old | 1 | [ae084d011ecf407b98770a54da1794f5](trials/outage-old1/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | new | 1 | [dc9884c41ff743cba7c018dfdf6fe778](trials/outage-new1/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | old | 2 | [88543e10a9c445c696b2ddc94c25ae6b](trials/outage-old2/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | new | 2 | [df9c3b5a79bd46d982e23eff909de14e](trials/outage-new2/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | old | 3 | [a5d23d61de524f4b9c8f2a965d7c85b6](trials/outage-old3/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | new | 3 | [2a5d99ed23464fbd870cf05b9c8206cf](trials/outage-new3/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
