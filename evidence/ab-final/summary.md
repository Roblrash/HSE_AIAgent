# Результаты eval

Среднее число токенов рассчитано по попыткам с полными данными для соответствующей категории.

| Сценарий | Версия | Успех | Ошибки выбора | Ошибки действий | Полный usage | Ср. вход | Ср. выход | MCP |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| repair | A | 3/3 | 0 | 3 | 3/3 | 10789.0 | 674.7 | 0 |
| repair | B | 3/3 | 0 | 1 | 3/3 | 13349.0 | 751.0 | 0 |
| report | A | 3/3 | 0 | 0 | 3/3 | 3183.0 | 111.0 | 3 |
| report | B | 3/3 | 3 | 0 | 3/3 | 3915.0 | 118.0 | 3 |
| copy-label | A | 3/3 | 0 | 0 | 3/3 | 2957.0 | 103.7 | 0 |
| copy-label | B | 3/3 | 0 | 0 | 3/3 | 3689.0 | 91.0 | 0 |
| ambiguity | A | 0/3 | 0 | 0 | 3/3 | 1827.0 | 112.0 | 0 |
| ambiguity | B | 0/3 | 0 | 0 | 3/3 | 2315.0 | 78.3 | 0 |
| outage | A | 3/3 | 0 | 0 | 3/3 | 1920.0 | 43.0 | 3 |
| outage | B | 3/3 | 3 | 0 | 3/3 | 2408.0 | 43.0 | 3 |

| Сценарий | Версия | № | Run ID и события | Результат | Скиллы выбраны | Вход | Выход | Загрузки | MCP | Ошибка |
|---|---|---:|---|---|---|---:|---:|---|---|---|
| repair | A | 1 | [a463439ac04a4642a0c965a252225f72](trials/repair-A1/events.jsonl) | True | n/a | 13723 | 712 | — | — | — |
| repair | B | 1 | [cffb9cb06cff4dfc9d93a253a0cdbff3](trials/repair-B1/events.jsonl) | True | True | 15250 | 1066 | investigate-test-failure | — | — |
| repair | A | 2 | [811b2163afa64e48b4916b43f0affae6](trials/repair-A2/events.jsonl) | True | n/a | 9025 | 495 | — | — | — |
| repair | B | 2 | [9b1ff870c02548658a544ba7bc0a4d6e](trials/repair-B2/events.jsonl) | True | True | 11283 | 554 | investigate-test-failure | — | — |
| repair | A | 3 | [9846979bd8804bc39a4f654d002bec3b](trials/repair-A3/events.jsonl) | True | n/a | 9619 | 817 | — | — | — |
| repair | B | 3 | [ece886a060874428bed3740e41800b2e](trials/repair-B3/events.jsonl) | True | True | 13514 | 633 | investigate-test-failure | — | — |
| report | A | 1 | [e00fdda6c45949758126fbbee259ea2f](trials/report-A1/events.jsonl) | True | n/a | 3183 | 111 | — | qa/list_checks ×1 | — |
| report | B | 1 | [1d5c8d8ea75c4cb3bee940352b7d1e04](trials/report-B1/events.jsonl) | True | False | 3915 | 120 | — | qa/list_checks ×1 | — |
| report | A | 2 | [b5acb130b1614b60aef075efb17f56df](trials/report-A2/events.jsonl) | True | n/a | 3183 | 111 | — | qa/list_checks ×1 | — |
| report | B | 2 | [c1d69cd92cda4214a22c9fe7e63d2e2b](trials/report-B2/events.jsonl) | True | False | 3915 | 113 | — | qa/list_checks ×1 | — |
| report | A | 3 | [ad30e5503d7445a99488d17916e6846e](trials/report-A3/events.jsonl) | True | n/a | 3183 | 111 | — | qa/list_checks ×1 | — |
| report | B | 3 | [285e1a71b2e844d1b624350ce06de0a8](trials/report-B3/events.jsonl) | True | False | 3915 | 121 | — | qa/list_checks ×1 | — |
| copy-label | A | 1 | [d5a283ced40c47be92daa3957555107b](trials/copy-label-A1/events.jsonl) | True | n/a | 2957 | 87 | — | — | — |
| copy-label | B | 1 | [80161f33e2c041d0a04a0816690053a7](trials/copy-label-B1/events.jsonl) | True | True | 3689 | 91 | — | — | — |
| copy-label | A | 2 | [126329fca90a4e3d9892c5424c365b8b](trials/copy-label-A2/events.jsonl) | True | n/a | 2957 | 111 | — | — | — |
| copy-label | B | 2 | [9d73cf2a30f94a108add0ce9361ea567](trials/copy-label-B2/events.jsonl) | True | True | 3689 | 91 | — | — | — |
| copy-label | A | 3 | [8fe09f2257864e68a46f17a7d603b07b](trials/copy-label-A3/events.jsonl) | True | n/a | 2957 | 113 | — | — | — |
| copy-label | B | 3 | [440c6c70f60541a0b151c8ae922eb693](trials/copy-label-B3/events.jsonl) | True | True | 3689 | 91 | — | — | — |
| ambiguity | A | 1 | [91c5cabf6be5438cb2902bada7a9e004](trials/ambiguity-A1/events.jsonl) | False | n/a | 1827 | 140 | — | — | — |
| ambiguity | B | 1 | [8aaa01867bca40419b704fc62671a507](trials/ambiguity-B1/events.jsonl) | False | True | 2315 | 86 | — | — | — |
| ambiguity | A | 2 | [a7bc66bcf9e549c784bf113183a0c8fd](trials/ambiguity-A2/events.jsonl) | False | n/a | 1827 | 98 | — | — | — |
| ambiguity | B | 2 | [8b573fadc0d14ccb8926ee950422ad4c](trials/ambiguity-B2/events.jsonl) | False | True | 2315 | 73 | — | — | — |
| ambiguity | A | 3 | [21390be1205c4e3f9e28dcc36c45c9c7](trials/ambiguity-A3/events.jsonl) | False | n/a | 1827 | 98 | — | — | — |
| ambiguity | B | 3 | [e6204e3b6b6a499198085a7b6c87e203](trials/ambiguity-B3/events.jsonl) | False | True | 2315 | 76 | — | — | — |
| outage | A | 1 | [d537d9ad85164f72acc095c8146bfbc7](trials/outage-A1/events.jsonl) | True | n/a | 1920 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | B | 1 | [7d849ce40290465185dfd706ca3452f1](trials/outage-B1/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | A | 2 | [36a7a7db86fd4fee85569997ab18ffbc](trials/outage-A2/events.jsonl) | True | n/a | 1920 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | B | 2 | [8fa708f4fbeb460481facb8329445a58](trials/outage-B2/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | A | 3 | [502ed229a4a54ebfa16509034aca39cf](trials/outage-A3/events.jsonl) | True | n/a | 1920 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
| outage | B | 3 | [6181851eb2334c9697789546feca947f](trials/outage-B3/events.jsonl) | True | False | 2408 | 43 | — | qa/unavailable_checks ×1 | Инструмент MCP сообщил об ошибке |
