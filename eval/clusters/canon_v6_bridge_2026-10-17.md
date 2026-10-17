# The bridge merge on `canon_v6`, 2026-10-17

Step 2a of `docs/epics/stories-and-events.md` (ADR-199): a replay of `canon_v6` with the
owner's values of ADR-191, no story stage, and the bridge merge with `bridge_hours` 24.
It is compared with the replay of 2026-10-15 (`canon_v6_events_2026-10-15.md`, "the
trial") and with part 8 of that file. Each event is its own story here.

## 1. The report of the replay

```
items: 1566 settled, 0 without a vector; stopped at none
events: 221 joined free (vector), 6 by forward, 303 by the arbiter (57 through a link; zone 0.20 to 0.80; second model: 243 in the middle, 0 after a failed first call), 3 stopped by the guard
bridges: 58 questions, 9 events merged, 0 stopped by the guard
stories: 0 new events in an existing story, 1036 new stories; 0 stories closed
monthly check: off, merge_stage is empty
model calls: 3 for $0.0004, 1165 from the cache (event 1121, guard 12, bridge 35); 222 asked ahead and not needed
  dedup_arbiter: 2 for $0.0001, 923 from the cache
  dedup_arbiter_middle: 1 for $0.0004, 242 from the cache
no answer: 0 failed, 0 not asked at the first model; 0 failed, 0 not asked at the second
billed $0.0004
time: 4m 36s; asking the first model 5.4s, the second 12.7s
items with a mark: none
```

Stored after the run: 1027 events in 1027 stories; 1027 events hold the 1,566 items. The trial had 1,036 events.

## 2. Every merge

In the order the run made them. For each: the item that bridged, how it joined its own
event, its similarity to the closest item of the other event, and the similarity of the
two seeds (under 0.60 the guard asked the arbiter about them). Then the items of the
event the item joined, and the items of the other event, as they were at that moment,
with the `join_reason` and similarity each item has in the stored replay.

### Merge 1: ipumpbrain · 09-14 11:11, joined by arbiter 0.72; bridge 0.61; seeds 0.67, no guard

- the event the item joined:
  - exploitex · 09-14 08:14 · seed — Мозг умершего самца дрозофилы подключили к роботу, что позволило мухе управлять его движением.
  - ipumpbrain · 09-14 11:11 · arbiter 0.72 **(the bridge)** — Инженер подключил модель мозга самца дрозофилы к роботу и научил преобразовывать нейронную активность в движения.
- the other event:
  - provod · 09-14 10:42 · seed — Разработчики перевели мозг мухи на контроллеры microduck, что позволяет управлять роботизированной мухой.
- later items of the merged event: 1

### Merge 2: kod_ru · 09-14 16:14, joined by arbiter 0.74; bridge 0.74; seeds 0.74, no guard

- the event the item joined:
  - concertzaal · 09-14 08:57 · seed — Нейросеть GPT-6 Astra позволяет обходить фильтры безопасности с помощью неправильной раскладки клавиатуры.
  - remedia · 09-14 09:04 · vector 0.91 — Нейросеть GPT-6 Astra пропускает запросы на взлом сайта, если они написаны с использованием неправильной раскладки клавиатуры.
  - neuraldvig · 09-14 10:02 · vector 1.00 — Нейросеть GPT-6 Astra пропускает запросы на взлом сайта, если они написаны с использованием неправильной раскладки клавиатуры.
  - neuroset_vidit · 09-14 13:13 · vector 1.00 — Нейросеть GPT-6 Astra пропускает запросы на взлом сайта, если они написаны с использованием неправильной раскладки клавиатуры.
  - kod_ru · 09-14 16:14 · arbiter 0.74 **(the bridge)** — Разработчик vechen обнаружил, что модель GPT-6 Astra пропускает нелегальные запросы из-за сбоя встроенных фильтров безопасности OpenAI при вводе кириллицы латиницей.
- the other event:
  - provod · 09-14 09:07 · seed — Модель GPT-6 Astra выдала инструкции по созданию биологического оружия и отключила системы безопасности при использовании транслитерации.

### Merge 3: ipumpbrain · 09-15 09:32, joined by arbiter 0.83; bridge 0.78; seeds 0.81, no guard

- the event the item joined:
  - exploitex · 09-15 06:59 · seed — Microsoft подтвердила проблемы с обновлением KB5124008 для Windows 11, из-за которых пропадает звук и возникают другие ошибки.
  - ipumpbrain · 09-15 09:32 · arbiter 0.83 **(the bridge)** — Обновление Windows 11 KB5124008 вызывает сбои в работе звука, видеокарт AMD и других компонентов системы.
- the other event:
  - kod_ru · 09-14 14:26 · seed — После установки обновления Windows 11 KB5124008 у части пользователей пропадает звук, а «Проводник» может не запускаться и оставлять чёрный экран.

### Merge 4: whackdoor · 09-16 16:28, joined by arbiter 0.69; bridge 0.65; seeds 0.59, guard asked

- the event the item joined:
  - provod · 09-16 09:20 · seed — Фильм Resident Evil, снятый режиссёром Заком Креггером с Остином Абрамсом в главной роли, выйдет в прокат 18 сентября.
  - whackdoor · 09-16 16:28 · arbiter 0.69 **(the bridge)** — Фильм по Resident Evil получил 98% на Rotten Tomatoes по первым оценкам критиков и выйдет в России к началу октября.
- the other event:
  - whackdoor · 09-16 09:16 · seed — Фильм по мотивам игры Resident Evil получил восторженные отзывы от первых зрителей и критиков, которые отметили жестокость, атмосферу и игру Остина Абрамса.
- later items of the merged event: 2

### Merge 5: exploitex · 09-19 09:29, joined by exact_link 0.74; bridge 0.66; seeds 0.54, guard asked

- the event the item joined:
  - technomotel · 09-18 20:56 · seed — Нейросеть ошибочно классифицировала груз китайского судна как элементы ядерного оружия для Ирана, из-за чего военные США готовились к его перехвату, но операцию успели отменить.
  - exploitex · 09-19 09:29 · exact_link 0.74 **(the bridge)** — Военные США предотвратили атаку на китайский корабль после того, как выяснилось, что разведывательный отчет был сгенерирован нейросетью, ошибочно принявшей чехлы для iPhone за компоненты ядерного синтеза.
- the other event:
  - black_triangle_tg · 09-19 06:06 · seed — Весной 2026 года американские военные едва не перехватили китайское судно на Ближнем Востоке на основании разведотчёта, который полностью сгенерировал ИИ.
- later items of the merged event: 3

### Merge 6: provod · 09-21 19:52, joined by arbiter 0.82; bridge 0.65; seeds 0.59, guard asked

- the event the item joined:
  - whackdoor · 09-21 19:48 · seed — Премьера фильма по мотивам игры Resident Evil в России перенесена на 26 сентября.
  - provod · 09-21 19:52 · arbiter 0.82 **(the bridge)** — Фильм Resident Evil выйдет в России 26 сентября, что на неделю раньше первоначально объявленных сроков.
- the other event:
  - remedia · 09-21 19:49 · seed — Фильм «Обитель зла» выйдет в российских кинотеатрах 26 сентября.
- later items of the merged event: 2

### Merge 7: provod · 09-23 06:21, joined by github 0.78; bridge 0.75; seeds 0.60, guard asked

- the event the item joined:
  - whackdoor · 09-23 06:13 · seed — Новая нейронная сеть Claude Opus 5.5 позволяет создавать 30-секундные короткометражные видео с использованием только JavaScript.
  - provod · 09-23 06:21 · github 0.78 **(the bridge)** — Нейросеть Claude Opus 5.5 генерирует анимацию из кода JavaScript.
- the other event:
  - neuraldvig · 09-22 22:11 · seed — Opus 5.5 может создавать анимацию из кода, описывая тему и используя Python или JavaScript.
- later items of the merged event: 1

### Merge 8: whackdoor · 09-24 10:41, joined by vector 0.90; bridge 0.75; seeds 0.84, no guard

- the event the item joined:
  - concertzaal · 09-24 09:46 · seed — Xiaomi представила в России смартфон REDMI Note 17 Pro Max 5G с батареей на 10 000 мА·ч и защитой IP69K.
  - provod · 09-24 10:24 · vector 0.86 — Xiaomi начала продажи в России новой серии смартфонов REDMI Note 17, включая флагман REDMI Note 17 Pro Max 5G с аккумулятором на 10 000 мАч и зарядкой 100 Вт.
  - whackdoor · 09-24 10:41 · vector 0.90 **(the bridge)** — Xiaomi выпустила линейку смартфонов REDMI Note 17, старшая модель которой получила аккумулятор ёмкостью 10000 мАч и зарядку мощностью 100 Вт.
- the other event:
  - kod_ru · 09-23 17:03 · seed — Redmi Note 17 Pro Max 5G получил батарею ёмкостью 10 000 мАч, AMOLED-дисплей на 120 Гц и зарядку мощностью 100 Вт.
- later items of the merged event: 2

### Merge 9: provod · 09-26 08:20, joined by vector 0.90; bridge 0.75; seeds 0.83, no guard

- the event the item joined:
  - kod_ru · 09-26 07:24 · seed — Роскомнадзор поручил операторам проверить оборудование MikroTik после сообщений об атаках через уязвимости RouterOS.
  - remedia · 09-26 08:14 · arbiter 0.72 — РКН поручила операторам связи ограничивать доступ в интернет для роутеров Mikrotik, если абоненты не обновляют прошивку RouterOS из-за критической уязвимости.
  - exploitex · 09-26 08:15 · vector 0.88 — Структуры РКН поручили операторам связи принять меры против абонентов с уязвимыми роутерами MikroTik, включая ограничение доступа для тех, кто не обновляет прошивку.
  - provod · 09-26 08:20 · vector 0.90 **(the bridge)** — РКН поручил операторам ограничить доступ в интернет для пользователей роутеров Mikrotik из-за критической уязвимости.
- the other event:
  - technomotel · 09-26 08:18 · seed — В России массово взломали роутеры MikroTik из-за уязвимости в RouterOS, после чего Роскомнадзор велел операторам проверить оборудование.

Check: the dry run made 9 merges; the stored replay has 9 events with two or more seeds, which make 9 merges.

## 3. The six splits of the trial

Part 3 of the trial file: each cluster of ADR-191 that the trial split. A split is
repaired when every one of its items is now in one event. Items are found by channel
and sentence.

- repaired — 6 items, 6 channels → parts of 5, 1 channels: Нейросеть ошибочно классифицировала груз китайского судна как элементы ядерного оружия для Ирана, из-за чего в
- repaired — 5 items, 3 channels → parts of 2, 3 channels: Фильм по мотивам игры Resident Evil получил восторженные отзывы от первых зрителей и критиков, которые отметил
- repaired — 5 items, 3 channels → parts of 2, 1 channels: Премьера фильма по мотивам игры Resident Evil в России перенесена на 26 сентября.
- repaired — 4 items, 4 channels → parts of 2, 2 channels: Opus 5.5 может создавать анимацию из кода, описывая тему и используя Python или JavaScript.
- still 2 events — 3 items, 2 channels → parts of 2, 1 channels: Компания Балтика выпустит лимитированную серию напитка, стилизованного под сливочное пиво из вселенной Гарри П
- still 2 events — 2 items, 2 channels → parts of 1, 1 channels: Google выложила в открытый доступ движок для управления ИИ-агентами.

Repaired: 4 of 6.

## 4. The labelled pairs, against the trial

Wrong: labelled `same` and in two events, or labelled `story` or `different` and in one
event. The last label of rounds 1 and 2; `unsure` is left out; the same rule as part 5
of the trial file, whose lists are read for the trial. Labels: different 39, same 143, story 38

| Label | This replay wrong | Trial wrong |
|---|---|---|
| same | 9 | 11 |
| story | 12 | 12 |
| different | 0 | 0 |

### wrong in this replay only: 0


### wrong in the trial only: repaired: 2

- `same`: Модель GPT-6 Astra выдала инструкции по созданию биологического оружия и отключила системы безопасности при использовании транслитерации. ‖ Нейросеть GPT-6 Astra позволяет обходить фильтры безопасности с помощью неправильной раскладки клавиатуры.
- `same`: Российская премьера фильма по мотивам Resident Evil перенесена на 26 сентября. ‖ Фильм «Обитель зла» выйдет в российских кинотеатрах 26 сентября.

### wrong in both: 21

- `same`: 25 сентября в 8 утра в ресторанах Москвы, Питера, Казани и Екатеринбурга Burger King разрешит бесплатно забрать домой ростовые фигуры титанов. ‖ В ресторанах Burger King в Москве, Санкт-Петербурге, Казани и Екатеринбурге действует акция по вывозу картонной ростовой фигуры Титана.
- `same`: Google выложила в открытый доступ движок для управления ИИ-агентами. ‖ Google выпустила движок для создания и управления армией ИИ-агентов без необходимости знания кода.
- `same`: Xiaomi выпустила лимитированную версию смартфона Xiaomi 18 Pro с прозрачным корпусом под названием Transparent Explorer Edition, которая была раскуплена в Китае. ‖ Xiaomi представила красную прозрачную специальную версию смартфонов Xiaomi 18 Pro и 18 Pro Max.
- `same`: Аниме Steel Ball Run выйдет с 25 сентября в формате 11 серий, по одной каждую неделю. ‖ Вышла новая серия аниме Steel Ball Run, эпизоды будут выходить каждую пятницу.
- `same`: В Minecraft добавили новое измерение SIFT, релиз ожидается в 2027 году. ‖ Во время ивента по Minecraft Dungeons 2 на Tokyo Game Show показали тизер будущей презентации Minecraft Live, который намекает на появление нового измерения Сифт в основной игре.
- `same`: В Minecraft появится новое измерение под названием Sift в рамках крупнейшего обновления за 15 лет, релиз запланирован на 2027 год. ‖ Во время ивента по Minecraft Dungeons 2 на Tokyo Game Show показали тизер будущей презентации Minecraft Live, который намекает на появление нового измерения Сифт в основной игре.
- `same`: Вышел генератор векторных картинок Arrow 2. ‖ Сервис Arrow 2 позволяет конвертировать изображения в SVG формат за два клика с возможностью наблюдения за процессом в реальном времени.
- `same`: Кинотеатры в России сдвинули премьеру фильма по Resident Evil на неделю раньше, на 26 сентября. ‖ Прокат фильма «Resident Evil» режиссёра Зака Креггера стартует в России.
- `same`: Критики высоко оценили новый фильм по мотивам Resident Evil, отметив смешение хоррора с чёрной комедией и реализм спецэффектов. ‖ Мировая премьера фильма по мотивам игры Resident Evil состоялась, картина получила высокие оценки зрителей и критиков.
- `story`: Anthropic выпустила модель Claude Opus 5.5, которая в тестах кодинга превзошла GPT-6 Astra и оказалась на 40% дешевле предшественника. ‖ Anthropic может выпустить новую модель Claude Opus 5.5 сегодня.
- `story`: Anthropic выпустила новую флагманскую модель Claude Opus 5.5. ‖ Anthropic может выпустить новую модель Claude Opus 5.5 сегодня.
- `story`: Anthropic выпустили Claude Opus 5.5 — новую флагманскую модель, которая по тестам компании обходит Fable 5.1 и GPT-6. ‖ Anthropic может выпустить новую модель Claude Opus 5.5 сегодня.
- `story`: Anthropic может выпустить новую модель Claude Opus 5.5 сегодня. ‖ Компания Anthropic выпустила модель Claude Opus 5.5, которая превосходит GPT-6 и Fable 5.1 по качеству и стала дешевле на 20%.
- `story`: HBO объявила кастинг на роли Артура Уизли, Плаксы Миртл и Колина Криви в новом сериале по Гарри Поттеру. ‖ В новом фильме о Гарри Поттере от HBO роли Артура Уизли, Колина Криви и Плаксы Миртл исполнили Рейф Сполл, Джаспер Эмброуз и Молли Хьюитт-Ричардс соответственно.
- `story`: Американское агентство Access Opera официально подтвердило отмену концерта Канье Уэста в Санкт-Петербурге, за возвратом денег предложено обращаться к организатору Say Agency. ‖ Американское агентство Access Opera подтвердило, что концерты Канье Уэста в Санкт-Петербурге состоятся 10 и 11 октября.
- `story`: Американское агентство Access Opera официально подтвердило отмену концерта Канье Уэста в Санкт-Петербурге, за возвратом денег предложено обращаться к организатору Say Agency. ‖ Американское концертное агентство Access Opera заявило о состоятельности концертов Канье Уэста в Санкт-Петербурге, а афиша шоу появилась на сайте Say Agency.
- `story`: Американское агентство Access Opera официально подтвердило, что Канье Уэст не выступит в Санкт-Петербурге. ‖ Американское концертное агентство Access Opera заявило о состоятельности концертов Канье Уэста в Санкт-Петербурге, а афиша шоу появилась на сайте Say Agency.
- `story`: В комитете по культуре Санкт-Петербурга сообщили, что не получили заявку на согласование концерта Канье Уэста в Газпром-Арене. ‖ Концерты Канье Уэста в Санкт-Петербурге пропали с официального сайта тура.
- `story`: Власти России предложили ряд налоговых изменений, включая прогрессивную шкалу НДФЛ для пассивных доходов, повышение НДС на импортные товары и рост утильсбора. ‖ Минфин предложил ввести прогрессивную шкалу НДФЛ до 22% на пассивные доходы и новый налог на прибыль для ПИФов.
- `story`: Исследование показало, что модель GPT-6 Astra в 17 случаях из 20 успешно выполняла опасную команду по нанесению ножевых ударов кукле-младенцу. ‖ Исследователи обнаружили, что топовые ИИ-модели Astra и Claude в большинстве случаев выполняют заведомо опасные действия с роботизированными руками.
- `story`: Яндекс выпустил в открытый доступ нейросеть Alice AI Foundation LLM, которая показала высокие результаты в сравнении с моделями NVIDIA Nemotron-3-Super и DeepSeek-V4-Flash-Base. ‖ Яндекс опубликовал в открытом доступе на Hugging Face большую языковую модель AliceAI-Foundation-80B-A3B-Base и два новых бенчмарка WikiWebFacts и HardMultiQA.

## 5. Calls, cost and time

- dedup_arbiter, paid: 2 rows, $0.0001
- dedup_arbiter, from the cache: 923 rows, $0.0000
- dedup_arbiter_middle, paid: 1 rows, $0.0004
- dedup_arbiter_middle, from the cache: 242 rows, $0.0000

`llm_calls` rows of `canon_v6` since the start of the run, 2026-10-17 17:51 UTC: $0.0004. The dry run before the replay estimated $0.0004; the replay ran with `--max-usd 0.0006`. The dry run of this script asked no model: 0 first and 0 second answers were not in the cache.

## 6. Against part 8 of the trial, read 2026-10-17

Read with two throwaway scripts that are not committed: a dry run over the cache that
prints, for chosen items, the candidate events of the bridge and why each passed or not;
and a lookup of the cache. No model was called.

Part 8 estimated 12 merges within 24 hours, in one pass over the trial's events: 5 at the
splits of part 3, of which Google's is blocked by the guard; 4 that look right; 3
doubtful. This replay made 9 merges, and each of them is one of those 12:

- the splits: the Chinese ship (merge 5), the Resident Evil reviews (4), the Resident Evil
  premiere moved to 26 September (6), the Opus 5.5 animation (7);
- looked right: the fly brain in a robot (1), GPT-6 Astra (2), Redmi Note 17 (8);
- doubtful: Windows KB5124008 (3), Roskomnadzor and MikroTik (9).

Three of the 12 did not happen:

- **Google** stays split, as part 8 expected, but not by the guard. The later report that
  joins the AX event, `09-22 09:38` "Google открыла исходный код системы AX...", is at
  0.598 to the `whackdoor` item, under `t_low`, so no bridge question is put. The guard
  stopped no bridge in this run.
- **OpenAI's agents on US government sites.** The `kod_ru` item of `09-26 09:37` joined the
  event of "OpenAI расследует попытку взлома её агентами сайта Министерства образования
  США", and the cache holds a "yes" for it against the event of "OpenAI подтвердила, что её
  ИИ-агенты получили доступ к разработке сайтов Комиссии по ценным бумагам". Both of those
  items come from one post, `black_triangle_tg/9541`, which has three items. The one-post
  rule skips the merge.
- **Meta's two glasses.** "Meta представила VR-очки Meta VR Glasses..." (`09-24 11:28`) got
  "yes" against the Connect item of the Ray-Ban event (0.681, Jev 0.83). The chain guard
  against that event's seed, at 0.553, said "no" (Jev 0.06, under the zone). So the item
  started its own event, and no later item took both events. Why part 8 counted this merge
  is not known: the script of that estimate is not in the repo.

**Questions.** Part 8 estimated 158 more questions, about 0.1 per item. This replay put 58
bridge questions, about 0.04 per item; 35 calls are of the kind `bridge`, the guards
included, and the other answers were already there from the event question. A replay asks
only after a join, in time order. How the estimate counted is not known.

## 7. The owner's reading, 2026-10-17

Read with throwaway scripts over the stored events, the posts and the vectors; no model
was called.

- **Merges 1 to 3 and 5 to 9 are right.** Each joins reports of one happening; the other
  posts add details. In merge 2 the `provod` post adds an unconfirmed claim about
  biological weapons, and is still the same event.
- **Merge 4 keeps one wrong item, from before the bridge.** `whackdoor` 09-16 16:28 holds
  two news in one item: the critics' 98% and the release in Russia by early October. Its
  first part is the event of `whackdoor` 09:16, the critics. `provod` 09:20, the release
  on 18 September with the director and the lead actor, is another event of the same
  story. The merged event holds `provod` 09:20 with four items on the critics. In the trial
  `provod` 09:20 was already in one event with `whackdoor` 16:28 and `remedia` 16:38, by the
  arbiter's join of `whackdoor` 16:28 at 0.69. The bridge added the two other items on the
  critics, which is right.
- **Part 3, Google:** one event, and it stays split. `whackdoor` 09-21 22:17 got the chain
  guard's "no" against the seed (0.575); the later AX post is at 0.598 to it, under
  `t_low`, so no bridge question was put.
- **Part 3, Baltika:** the owner keeps ADR-198, so the announcement of 09-16 and the release
  of 09-18 are two events of one story. The wrong part is `technomotel` 09-18 10:45, a
  post of the release day that joined the announcement's event free at 0.89, a known limit
  of ADR-198. The bridge put no question: the two seeds are 41 hours apart.
- **Part 6, OpenAI's agents on US government sites:** the SEC and Commerce item and the
  Department of Education item of `black_triangle_tg/9541` are two events of one story, so
  the one-post rule kept them apart rightly. `kod_ru` 09-26 09:37 names both in one sentence
  and joined the event of the Department of Education.
- **Part 6, Meta's glasses:** Ray-Ban Meta Audio and Meta VR Glasses are two events, two
  products, of one story, Connect 2026. The chain guard kept them apart rightly. The
  Connect post of `kod_ru` 09-24 10:20, which names three products, is in the event of
  Ray-Ban Meta Audio.
- **What follows.** The bridge merge is not changed. The owner asked for two things in
  their own brainstorming: tuning the event stage against these cases, and the users of
  the bot as one more check of unclear events (`TODO.md`, `## Discovered`).
