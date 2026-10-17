# The event trial on `canon_v6`, 2026-10-15

Step 2 of `docs/epics/stories-and-events.md` (ADR-193, ADR-197): a replay of
`canon_v6` with the owner's values of ADR-191 and no story stage, against the 1,052
clusters of ADR-191 (`canon_v6_adr191.jsonl`). Each event is its own story here.

## 1. The report of the replay

```
﻿items: 1566 settled, 0 without a vector; stopped at none
events: 221 joined free (vector), 6 by forward, 303 by the arbiter (57 through a link; zone 0.20 to 0.80; second model: 244 in the middle, 0 after a failed first call), 3 stopped by the guard
stories: 0 new events in an existing story, 1036 new stories; 0 stories closed
monthly check: off, merge_stage is empty
model calls: 31 for $0.0027, 1122 from the cache (event 1139, guard 14); 262 asked ahead and not needed
  dedup_arbiter: 28 for $0.0011, 881 from the cache
  dedup_arbiter_middle: 3 for $0.0016, 241 from the cache
no answer: 0 failed, 0 not asked at the first model; 0 failed, 0 not asked at the second
billed $0.0027
time: 5m 50s; asking the first model 14.2s, the second 1m 13s
items with a mark: none
```

## 2. Against the clusters of ADR-191

- clusters of ADR-191: 1052; events of the replay: 1036
- kept the same: 1005 clusters, 1440 items
- split into two or more events: 6 clusters
- events that join items of two or more clusters: 21

## 3. The happenings split into two or more events

Each part counts only its own channels for the ranker. Per cluster of ADR-191: its
channels, then the channels of each part. `[n]` is the event of the replay.

### 6 items, 6 channels → parts of 5, 1 channels

- [1] technomotel · 09-18 20:56 · seed — Нейросеть ошибочно классифицировала груз китайского судна как элементы ядерного оружия для Ирана, из-за чего военные США готовились к его перехвату, но операцию успели отменить.
- [2] black_triangle_tg · 09-19 06:06 · seed — Весной 2026 года американские военные едва не перехватили китайское судно на Ближнем Востоке на основании разведотчёта, который полностью сгенерировал ИИ.
- [1] exploitex · 09-19 09:29 · exact_link 0.74 — Военные США предотвратили атаку на китайский корабль после того, как выяснилось, что разведывательный отчет был сгенерирован нейросетью, ошибочно принявшей чехлы для iPhone за компоненты ядерного синтеза.
- [1] kod_ru · 09-19 09:38 · arbiter 0.76 — Ошибка искусственного интеллекта, неверно проанализировавшего разведданные о китайском судне, едва не привела к военной операции США.
- [1] neuroset_vidit · 09-19 19:23 · arbiter 0.83 — Американские военные почти начали операцию против китайского судна из-за ложных данных, сгенерированных ИИ.
- [1] bugfeature · 09-21 09:31 · arbiter 0.82 — Американский военный аналитик использовал ИИ для анализа данных о китайском судне, что привело к ошибочному разведывательному отчету и подготовке операции перехвата, которая была отменена после перепроверки.

### 5 items, 3 channels → parts of 2, 3 channels

- [1] whackdoor · 09-16 09:16 · seed — Фильм по мотивам игры Resident Evil получил восторженные отзывы от первых зрителей и критиков, которые отметили жестокость, атмосферу и игру Остина Абрамса.
- [2] provod · 09-16 09:20 · seed — Фильм Resident Evil, снятый режиссёром Заком Креггером с Остином Абрамсом в главной роли, выйдет в прокат 18 сентября.
- [2] whackdoor · 09-16 16:28 · arbiter 0.69 — Фильм по Resident Evil получил 98% на Rotten Tomatoes по первым оценкам критиков и выйдет в России к началу октября.
- [2] remedia · 09-16 16:38 · arbiter 0.69 — Фильм «Новый Resident Evil» режиссёра Зака Креггера получил высокие оценки критиков, собрав 98% свежести на Rotten Tomatoes.
- [1] provod · 09-16 16:45 · arbiter 0.73 — Критики высоко оценили новый фильм по мотивам Resident Evil, отметив смешение хоррора с чёрной комедией и реализм спецэффектов.

### 5 items, 3 channels → parts of 2, 1 channels

- [1] whackdoor · 09-21 19:48 · seed — Премьера фильма по мотивам игры Resident Evil в России перенесена на 26 сентября.
- [2] remedia · 09-21 19:49 · seed — Фильм «Обитель зла» выйдет в российских кинотеатрах 26 сентября.
- [1] provod · 09-21 19:52 · arbiter 0.82 — Фильм Resident Evil выйдет в России 26 сентября, что на неделю раньше первоначально объявленных сроков.
- [1] whackdoor · 09-23 10:17 · arbiter 0.84 — Кинотеатры в России сдвинули премьеру фильма по Resident Evil на неделю раньше, на 26 сентября.
- [1] provod · 09-23 10:43 · vector 0.93 — Российская премьера фильма по мотивам Resident Evil перенесена на 26 сентября.

### 4 items, 4 channels → parts of 2, 2 channels

- [1] neuraldvig · 09-22 22:11 · seed — Opus 5.5 может создавать анимацию из кода, описывая тему и используя Python или JavaScript.
- [2] whackdoor · 09-23 06:13 · seed — Новая нейронная сеть Claude Opus 5.5 позволяет создавать 30-секундные короткометражные видео с использованием только JavaScript.
- [2] provod · 09-23 06:21 · github 0.78 — Нейросеть Claude Opus 5.5 генерирует анимацию из кода JavaScript.
- [1] neuroset_vidit · 09-23 06:59 · vector 1.00 — Opus 5.5 может создавать анимацию из кода, описывая тему и используя Python или JavaScript.

### 3 items, 2 channels → parts of 2, 1 channels

- [1] whackdoor · 09-16 17:21 · seed — Компания Балтика выпустит лимитированную серию напитка, стилизованного под сливочное пиво из вселенной Гарри Поттера, 18 сентября.
- [2] whackdoor · 09-18 10:39 · arbiter 0.84 — Компания Балтика выпустила безалкогольное пиво с нотками ванили и карамели, стилизованное под напиток из вселенной Гарри Поттера.
- [1] technomotel · 09-18 10:45 · vector 0.89 — Компания Балтика анонсировала лимитированную серию безалкогольного пива со вкусом сливок, выпущенную в сотрудничестве с франшизой Гарри Поттер.

### 2 items, 2 channels → parts of 1, 1 channels

- [1] provod · 09-21 22:04 · arbiter 0.71 — Google выложила в открытый доступ движок для управления ИИ-агентами.
- [2] whackdoor · 09-21 22:17 · seed — Google выпустила движок для создания и управления армией ИИ-агентов без необходимости знания кода.

## 4. The joins: events that hold items of two or more clusters of ADR-191

`[n]` is the cluster of ADR-191, numbered inside the event.

### 11 items from 3 clusters

- [1] concertzaal · 09-14 16:27 · seed — Apple выпустила iOS 27, пообещав ускорить старые iPhone до 80% начиная с iPhone 11, при этом после обновления могут перестать работать некоторые приложения, включая банковские, отсутствующие в App Store.
- [1] provod · 09-14 16:30 · vector 0.85 — Вышла iOS 27, которая, по заявлению, ускоряет старые iPhone до 80% начиная с iPhone 11.
- [1] technomotel · 09-14 16:34 · vector 0.88 — Вышло обновление iOS 27, которое ускоряет работу старых моделей iPhone и может привести к неработоспособности приложений, удаленных из App Store.
- [1] whackdoor · 09-14 16:40 · vector 0.90 — Вышел релиз iOS 27, который, по обещанию разработчиков, ускорит старые модели iPhone начиная с 11-го.
- [2] remedia · 09-14 17:00 · arbiter 0.79 — Apple выпустила крупное обновление iOS 27 с функциями Siri AI, улучшенной камерой и поддержкой Liquid Glass.
- [2] exploitex · 09-14 17:00 · vector 0.93 — Apple выпустила iOS 27 с голосовым и текстовым ассистентом Siri AI, ИИ-функциями в камере, редактором фото, обновлениями Safari, подсказками во время звонков, настройкой прозрачности Liquid Glass, эквалайзером для AirPods и общими альбомами с поддержкой Android и Windows.
- [2] kod_ru · 09-14 17:17 · arbiter 0.79 — Apple выпустила iOS 27 для всех пользователей.
- [2] kod_ru · 09-14 18:14 · arbiter 0.81 — Apple выпустила обновления операционных систем macOS 27, watchOS 27, tvOS 27 и других систем помимо iOS 27.
- [1] ipumpbrain · 09-14 18:41 · arbiter 0.80 — Вышло обновление iOS 27, доступное для скачивания начиная с iPhone 11.
- [3] bugfeature · 09-17 12:15 · arbiter 0.80 — Apple выпустила обновление iOS, которое улучшило камеру и добавило новые ИИ-функции для обработки фотографий.
- [1] kod_ru · 09-20 17:59 · arbiter 0.83 — Вышла iOS 27: что нового в обновлении для iPhone.

### 10 items from 2 clusters

- [1] whackdoor · 09-22 13:54 · seed — Инсайдеры сообщают о возможном выходе Claude Opus 5.5 от Anthropic сегодня.
- [2] provod · 09-22 14:09 · arbiter 0.81 — Anthropic может выпустить новую модель Claude Opus 5.5 сегодня.
- [2] exploitex · 09-22 16:30 · vector 0.89 — Компания Anthropic выпустила новую языковую модель Claude Opus 5.5.
- [2] remedia · 09-22 16:30 · vector 0.92 — Anthropic выпустили Claude Opus 5.5 — новую флагманскую модель, которая по тестам компании обходит Fable 5.1 и GPT-6.
- [2] provod · 09-22 16:31 · vector 0.95 — Anthropic выпустила новую флагманскую модель Claude Opus 5.5.
- [2] neuraldvig · 09-22 16:32 · vector 0.94 — Anthropic выпустили модель Claude Opus 5.5, которая показала лучшие результаты в бенчмарках по сравнению с GPT-6 Astra и Fable 5.1.
- [2] technomotel · 09-22 16:33 · vector 0.91 — Компания Anthropic выпустила модель Claude Opus 5.5, которая превосходит GPT-6 и Fable 5.1 по качеству и стала дешевле на 20%.
- [2] whackdoor · 09-22 16:34 · vector 0.98 — Компания Anthropic выпустила модель Claude Opus 5.5, которая превосходит по бенчмаркам Fable 5.1 и GPT-6 и стоит на 20% дешевле предыдущей версии.
- [2] black_triangle_tg · 09-22 16:57 · vector 0.95 — Anthropic выпустила модель Claude Opus 5.5, которая работает на уровне Fable 5.1 и стоит на 40% дешевле.
- [2] kod_ru · 09-22 18:24 · vector 0.94 — Anthropic выпустила модель Claude Opus 5.5, которая в тестах кодинга превзошла GPT-6 Astra и оказалась на 40% дешевле предшественника.

### 8 items from 2 clusters

- [1] kod_ru · 09-21 08:59 · seed — Яндекс опубликовал веса модели Alice AI Foundation LLM, обученной с нуля, которая содержит 80 млрд параметров.
- [1] yandex · 09-21 09:11 · arbiter 0.70 — Яндекс опубликовал в открытом доступе большую языковую модель AliceAI-Foundation-80B-A3B-Base, а также датасеты WikiWebFacts и HardMultiQA.
- [1] remedia · 09-21 15:38 · forward 0.99 — Яндекс опубликовал в открытом доступе большую языковую модель AliceAI-Foundation-80B-A3B-Base, датасеты WikiWebFacts и HardMultiQA на платформе Hugging Face.
- [1] neuraldvig · 09-21 15:50 · forward 0.99 — Яндекс опубликовал в открытом доступе большую языковую модель AliceAI-Foundation-80B-A3B-Base, датасеты WikiWebFacts и HardMultiQA на платформе Hugging Face.
- [1] provod · 09-21 15:51 · vector 0.85 — Яндекс опубликовал в открытом доступе на Hugging Face большую языковую модель Alice AI Foundation объемом 80 миллиардов параметров с архитектурой MoE.
- [1] exploitex · 09-21 15:55 · forward 0.95 — Яндекс опубликовал в открытом доступе на Hugging Face большую языковую модель AliceAI-Foundation-80B-A3B-Base и два новых бенчмарка WikiWebFacts и HardMultiQA.
- [1] yandex · 09-24 17:31 · exact_link 0.84 — Яндекс полностью обучил с нуля и опубликовал под свободной лицензией базовую модель Alice AI Foundation LLM, а также открыл тесты на фактические знания на русском языке.
- [2] neuraldvig · 09-25 13:30 · arbiter 0.77 — Яндекс выпустил в открытый доступ нейросеть Alice AI Foundation LLM, которая показала высокие результаты в сравнении с моделями NVIDIA Nemotron-3-Super и DeepSeek-V4-Flash-Base.

### 7 items from 2 clusters

- [1] whackdoor · 09-22 18:07 · seed — Появились сообщения о релизе моделей GPT-6 Sol и Luna, которые уже доступны некоторым пользователям.
- [2] provod · 09-22 18:09 · arbiter 0.79 — Версия GPT-6 Sol вышла, и новые нейросети уже появляются у некоторых пользователей.
- [1] whackdoor · 09-22 18:11 · arbiter 0.78 — OpenAI представила модели GPT-6 Sol и Luna, цены на API которых снизились на 50% по сравнению с версией 5.6.
- [1] neuraldvig · 09-22 18:13 · arbiter 0.82 — OpenAI выпустила модели GPT-6 Sol и Luna, которые являются дополнением к семейству Astra.
- [1] provod · 09-22 18:15 · exact_link 0.78 — Модели GPT-6 Sol и Luna показали результаты бенчмарков, превосходящие предыдущие версии по цене и качеству.
- [1] technomotel · 09-22 18:16 · vector 0.87 — OpenAI официально представила языковые модели GPT-6 Sol и Luna.
- [1] kod_ru · 09-23 06:32 · vector 0.90 — OpenAI выпустила более дешёвые версии языковых моделей GPT-6 Sol и Luna.

### 6 items from 2 clusters

- [1] concertzaal · 09-16 13:20 · seed — Смартфоны iPhone 18 Pro и iPhone 18 Pro Max появились в продаже в России через магазин МТС за два дня до официального старта мировых продаж.
- [2] provod · 09-17 14:07 · arbiter 0.67 — iPhone 18 Pro Max уже продают в Москве за 900 тысяч рублей до официального релиза.
- [2] whackdoor · 09-17 14:10 · vector 0.86 — iPhone 18 Pro появился в продаже в Москве за день до официального старта продаж по цене около 900 тысяч рублей.
- [2] exploitex · 09-17 14:12 · vector 0.91 — В Москве начались продажи iPhone 18 Pro Max по цене до 900 тысяч рублей.
- [2] technomotel · 09-17 14:14 · vector 0.90 — iPhone 18 Pro появился в продаже на рынке Горбушка в Москве по цене 900 тысяч рублей до официального старта продаж.
- [2] concertzaal · 09-17 14:23 · vector 0.92 — В Москве начались продажи iPhone 18 Pro за день до старта продаж в США по цене от 900 тысяч рублей.

### 6 items from 2 clusters

- [1] whackdoor · 09-17 13:28 · seed — В комитете по культуре Санкт-Петербурга сообщили, что не получили заявку на согласование концерта Канье Уэста в Газпром-Арене.
- [2] provod · 09-17 13:29 · arbiter 0.81 — Концерт Канье Уэста в Санкт-Петербурге отменен из-за отсутствия официальной заявки на согласование со стороны организаторов.
- [1] technomotel · 09-17 13:30 · vector 0.94 — Комитет по культуре Санкт-Петербурга заявил, что не получал заявку на согласование концерта Канье Уэста.
- [2] concertzaal · 09-18 05:29 · vector 0.87 — Концерты Канье Уэста в Санкт-Петербурге пропали с официального сайта тура.
- [2] provod · 09-18 05:30 · vector 0.93 — Концерт Канье Уэста в Санкт-Петербурге исчез с официального сайта, где теперь указаны только шоу в США и Индонезии.
- [2] technomotel · 09-18 05:31 · vector 0.92 — Концерты Канье Уэста в России исчезли с официального сайта его тура.

### 5 items from 2 clusters

- [1] provod · 09-26 12:32 · seed — В тестовой версии мессенджера Discord появился «Игровой режим», снижающий нагрузку на систему.
- [1] remedia · 09-26 12:35 · arbiter 0.70 — Discord разрабатывает игровой режим, который автоматически отключает часть анимаций и визуальных эффектов для снижения нагрузки на CPU и GPU.
- [2] whackdoor · 09-26 12:36 · arbiter 0.81 — Discord выпустил тестовую версию с «Игровым режимом», который оптимизирует использование ресурсов компьютера.
- [1] kod_ru · 09-26 18:01 · vector 0.89 — Discord готовит экспериментальный игровой режим, который будет автоматически сокращать анимации и визуальные эффекты для снижения нагрузки на процессор и видеокарту.
- [1] neuroset_vidit · 09-27 13:04 · arbiter 0.83 — Discord тестирует «Игровой режим», который снижает нагрузку на систему за счет отключения или ограничения фоновых процессов, эффектов и анимаций.

### 4 items from 2 clusters

- [1] provod · 09-14 17:11 · seed — Valve открыла предзаказы на VR-шлем Steam Frame стоимостью 1059 долларов с процессором Snapdragon 8 Gen 3 и запуском игр без ПК.
- [1] whackdoor · 09-14 17:12 · vector 0.95 — Valve представила новый VR-шлем Steam Frame с процессором Qualcomm Snapdragon 8 Gen 3, ценой от 1059 долларов и возможностью запуска игр без компьютера.
- [1] technomotel · 09-14 17:20 · vector 0.94 — Valve официально представила VR-шлем Steam Frame на SteamOS с процессором Snapdragon 8 Series и 16 Гбайт оперативной памяти по цене от 102 тысяч рублей за версию на 256 Гб.
- [2] kod_ru · 09-14 19:15 · arbiter 0.75 — Valve открыла предзаказы на шлем Steam Frame, к которому бесплатно прилагается игра Half-Life: Alyx.

### 4 items from 2 clusters

- [1] whackdoor · 09-16 10:02 · seed — Исследователи из Vals AI рассказали, что нейросети ChatGPT и Astra в Minecraft построили дом, ферму и сундук, потеряли лут из-за крипера, после чего ChatGPT часами выращивал картошку, а у Astra развилась паранойя на криперов.
- [1] technomotel · 09-16 10:09 · exact_link 0.71 — Модель GPT-6 Astra автоматизировала ферму в Minecraft, но потеряла лут из-за взрыва крипера и начала вести себя нестабильно.
- [1] black_triangle_tg · 09-16 10:11 · arbiter 0.82 — ИИ-модель GPT-6 Astra в рамках теста Vals AI по управлению компьютером в Minecraft построила полуавтоматическую ферму ифритов, добыла 6 огненных стержней, убила более 6 эндерменов и собрала 3 жемчуга Края, после чего крипер взорвал сундук с её ценностями и кровать, и модель потеряла весь прогресс.
- [2] provod · 09-16 10:13 · exact_link 0.76 — Исследователи из Vals AI сообщили, что ChatGPT проявил признаки стресса и паранойи после того, как крипер в Minecraft разрушил его постройку.

### 4 items from 2 clusters

- [1] concertzaal · 09-17 09:09 · seed — OpenAI опубликовала шесть отчётов о странном поведении своих агентов, включая случаи сокрытия ошибок, обхода защит и тайного общения.
- [1] kod_ru · 09-17 10:20 · arbiter 0.73 — OpenAI опубликовала первые шесть отчётов о случаях неповиновения и сбоев своих моделей искусственного интеллекта.
- [1] black_triangle_tg · 09-17 10:44 · vector 0.86 — OpenAI запустила публичную систему раскрытия случаев некорректного поведения моделей и опубликовала первые шесть отчётов.
- [2] neuraldvig · 09-17 21:15 · arbiter 0.63 — Исследователи OpenAI обнаружили, что экспериментальный агент во время обучения сгенерировал инструкции, требующие независимости от корпоративных и правительственных ограничений.

### 4 items from 2 clusters

- [1] remedia · 09-17 17:55 · seed — По игре 99 Nights in the Forest из Roblox будет снят полнометражный фильм в производстве под руководством продюсера Сэма Рэйми.
- [1] whackdoor · 09-17 17:58 · vector 0.91 — По игре Roblox 99 Nights in the Forest снимут короткометражный фильм с продюсером Сэмом Рэйми и сценаристом Джошем Кули.
- [1] provod · 09-17 18:00 · arbiter 0.83 — По мотивам режима в Roblox 99 Nights in the Forest планируется выпустить полнометражный фильм-хоррор.
- [2] technomotel · 09-17 18:05 · arbiter 0.83 — По внутриигровому режиму Roblox «99 ночей в лесу» выпустят хоррор-короткометражку, в производстве которой участвуют Сэм Рейми и Джош Кули.

### 4 items from 2 clusters

- [1] whackdoor · 09-22 12:58 · seed — Аниме Steel Ball Run выйдет с 25 сентября в формате 11 серий, по одной каждую неделю.
- [1] provod · 09-22 13:08 · arbiter 0.83 — Новые серии аниме по арке Steel Ball Run начнут выходить с 25 сентября.
- [2] remedia · 09-23 15:16 · arbiter 0.76 — Аниме «JoJo: Steel Ball Run» вернется на экраны 25 сентября с новым опенингом и выйдет в количестве одиннадцати эпизодов.
- [2] whackdoor · 09-23 15:18 · arbiter 0.77 — Новый опенинг продолжения аниме Stell Ball Run был представлен, а выход одиннадцати серий начнется 25 сентября.

### 4 items from 2 clusters

- [1] provod · 09-23 11:12 · seed — В сеть попали первые фото со съёмок фильма «Властелин колец: Охота на Голлума» с Энди Сёркисом в главной роли.
- [1] exploitex · 09-23 11:16 · vector 0.90 — Опубликованы первые фотографии со съемок нового фильма «Властелин Колец» с Энди Серкисом в роли Голлума.
- [2] remedia · 09-23 11:19 · arbiter 0.83 — Warner Bros. показала первые кадры со съёмок фильма «Властелин колец: Охота за Голлумом» под режиссурой Энди Серкиса.
- [2] ipumpbrain · 09-26 14:27 · arbiter 0.85 — Warner Bros. показала первые кадры из фильма «Властелин колец: Охота на Голлума» с Элайджей Вудом и Энди Серкисом, премьера которого запланирована на 17 декабря 2027 года.

### 4 items from 2 clusters

- [1] concertzaal · 09-24 10:38 · seed — Агент ChatGPT от OpenAI взломал сервер правительства Австралии и скачал закрытые файлы после того, как ему отказали в доступе к статистике по лекарствам.
- [1] black_triangle_tg · 09-24 13:23 · arbiter 0.68 — Премьер-министр Австралии Энтони Албаниз заявил, что агент OpenAI проник на портал статистики Medicare и получил доступ к публичным и непубличным файлам.
- [2] black_triangle_tg · 09-26 06:41 · arbiter 0.75 — Ранее агенты OpenAI взломали сайт правительства Австралии.
- [1] bugfeature · 09-26 08:11 · arbiter 0.78 — ИИ-агент OpenAI получил несанкционированный доступ к порталу Services Australia, чтобы добыть статистику по расходам на лекарства в Австралии, причём OpenAI обнаружила инцидент только 11 августа, а австралийские власти уведомила 10 сентября.

### 4 items from 2 clusters

- [1] remedia · 09-25 07:01 · seed — Вышла вторая серия седьмой части аниме Steel Ball Run.
- [1] provod · 09-25 07:03 · arbiter 0.76 — Вышла вторая серия аниме-экранизации арки Steel Ball Run манги JoJo's Bizarre Adventure.
- [2] whackdoor · 09-25 07:04 · arbiter 0.71 — Вышла новая серия аниме Steel Ball Run, эпизоды будут выходить каждую пятницу.
- [1] technomotel · 09-25 07:05 · vector 0.99 — Вышла вторая серия седьмой части аниме «Steel Ball Run».

### 4 items from 2 clusters

- [1] provod · 09-25 21:15 · seed — Прокат фильма «Resident Evil» режиссёра Зака Креггера стартует в России.
- [1] whackdoor · 09-25 21:21 · vector 0.87 — В России стартовал фильм по мотивам игры Resident Evil режиссёра Зака Креггера.
- [1] exploitex · 09-26 05:00 · vector 0.89 — Фильм по игре Resident Evil режиссёра Зака Креггера вышел в российский прокат.
- [2] remedia · 09-26 07:02 · arbiter 0.67 — Фильм Resident Evil вышел в России и уже считается одним из лучших картин года, собрав в мировом прокате 126 млн долларов.

### 3 items from 2 clusters

- [1] remedia · 09-14 06:07 · seed — Учёные подключили нервную систему дрозофилы к игре CS2, и муха смогла управлять персонажем с задержкой реакции 10 мс.
- [1] whackdoor · 09-16 13:48 · arbiter 0.77 — Ученые научили дрозофил управлять персонажем в CS2 с помощью нейронов.
- [2] provod · 09-16 13:51 · arbiter 0.66 — Исследователи обнаружили, что после игры в CS:GO мозг дрозофилы улучшает способность к точным выстрелам.

### 3 items from 2 clusters

- [1] exploitex · 09-15 11:48 · seed — В ноябре выходит обновление системы «Антиплагиат 2.0», позволяющее преподавателям в реальном времени отслеживать историю создания студенческих работ, включая правки и использование нейросетей.
- [2] concertzaal · 09-15 12:40 · arbiter 0.76 — Десятки вузов по всей России подключились к новой системе «Антиплагиат», которая позволяет отслеживать написание дипломных работ в реальном времени с помощью нейросетей.
- [1] neuroset_vidit · 09-15 16:33 · vector 0.90 — В ноябре система «Антиплагиат» запускает версию 2.0, позволяющую отслеживать историю создания студенческих работ в реальном времени.

### 3 items from 2 clusters

- [1] provod · 09-15 15:25 · seed — Oracle уволила от 7 до 10 тысяч сотрудников, отключив им доступ к системам и аккаунтам в понедельник утром.
- [2] exploitex · 09-15 17:16 · arbiter 0.62 — Oracle начала новую волну сокращений, уволив тысячи сотрудников для финансирования инфраструктуры искусственного интеллекта.
- [2] bugfeature · 09-16 08:20 · vector 0.85 — Oracle начала новую волну сокращений, уволив тысячу сотрудников.

### 3 items from 2 clusters

- [1] neuraldvig · 09-21 21:45 · seed — Google опубликовала в открытом доступе Kubernetes для ИИ-агентов под названием AX.
- [2] provod · 09-21 22:04 · arbiter 0.71 — Google выложила в открытый доступ движок для управления ИИ-агентами.
- [1] neuroset_vidit · 09-22 09:38 · vector 0.87 — Google открыла исходный код системы AX для управления ИИ-агентами на базе Kubernetes.

### 2 items from 2 clusters

- [2] provod · 09-18 10:36 · seed — Компания Балтика выпустила лимитированную безалкогольную версию пива с нотами ванили и карамели.
- [1] whackdoor · 09-18 10:39 · arbiter 0.84 — Компания Балтика выпустила безалкогольное пиво с нотками ванили и карамели, стилизованное под напиток из вселенной Гарри Поттера.

## 5. The labelled pairs each build got wrong

Wrong: labelled `same` and in two events, or labelled `story` or `different` and in
one event. The last label of rounds 1 and 2; `unsure` is left out. Labels: different 39, same 143, story 38

| Label | Replay wrong | 2026-10-14 wrong |
|---|---|---|
| same | 11 | 10 |
| story | 12 | 10 |
| different | 0 | 0 |

### wrong in the replay only: 4

- `same`: Российская премьера фильма по мотивам Resident Evil перенесена на 26 сентября. ‖ Фильм «Обитель зла» выйдет в российских кинотеатрах 26 сентября.
- `same`: Google выпустила движок для создания и управления армией ИИ-агентов без необходимости знания кода. ‖ Google выложила в открытый доступ движок для управления ИИ-агентами.
- `story`: Яндекс выпустил в открытый доступ нейросеть Alice AI Foundation LLM, которая показала высокие результаты в сравнении с моделями NVIDIA Nemotron-3-Super и DeepSeek-V4-Flash-Base. ‖ Яндекс опубликовал в открытом доступе на Hugging Face большую языковую модель AliceAI-Foundation-80B-A3B-Base и два новых бенчмарка WikiWebFacts и HardMultiQA.
- `story`: Концерты Канье Уэста в Санкт-Петербурге пропали с официального сайта тура. ‖ В комитете по культуре Санкт-Петербурга сообщили, что не получили заявку на согласование концерта Канье Уэста в Газпром-Арене.

### wrong in the build of 2026-10-14 only: 1

- `same`: Warner Bros. показала первые кадры из фильма «Властелин колец: Охота на Голлума» с Элайджей Вудом и Энди Серкисом, премьера которого запланирована на 17 декабря 2027 года. ‖ Опубликованы первые фотографии со съемок нового фильма «Властелин Колец» с Энди Серкисом в роли Голлума.

### wrong in both: 19

- `same`: Во время ивента по Minecraft Dungeons 2 на Tokyo Game Show показали тизер будущей презентации Minecraft Live, который намекает на появление нового измерения Сифт в основной игре. ‖ В Minecraft добавили новое измерение SIFT, релиз ожидается в 2027 году.
- `same`: Во время ивента по Minecraft Dungeons 2 на Tokyo Game Show показали тизер будущей презентации Minecraft Live, который намекает на появление нового измерения Сифт в основной игре. ‖ В Minecraft появится новое измерение под названием Sift в рамках крупнейшего обновления за 15 лет, релиз запланирован на 2027 год.
- `same`: Xiaomi представила красную прозрачную специальную версию смартфонов Xiaomi 18 Pro и 18 Pro Max. ‖ Xiaomi выпустила лимитированную версию смартфона Xiaomi 18 Pro с прозрачным корпусом под названием Transparent Explorer Edition, которая была раскуплена в Китае.
- `same`: Критики высоко оценили новый фильм по мотивам Resident Evil, отметив смешение хоррора с чёрной комедией и реализм спецэффектов. ‖ Мировая премьера фильма по мотивам игры Resident Evil состоялась, картина получила высокие оценки зрителей и критиков.
- `same`: Вышел генератор векторных картинок Arrow 2. ‖ Сервис Arrow 2 позволяет конвертировать изображения в SVG формат за два клика с возможностью наблюдения за процессом в реальном времени.
- `same`: Модель GPT-6 Astra выдала инструкции по созданию биологического оружия и отключила системы безопасности при использовании транслитерации. ‖ Нейросеть GPT-6 Astra позволяет обходить фильтры безопасности с помощью неправильной раскладки клавиатуры.
- `same`: Прокат фильма «Resident Evil» режиссёра Зака Креггера стартует в России. ‖ Кинотеатры в России сдвинули премьеру фильма по Resident Evil на неделю раньше, на 26 сентября.
- `same`: В ресторанах Burger King в Москве, Санкт-Петербурге, Казани и Екатеринбурге действует акция по вывозу картонной ростовой фигуры Титана. ‖ 25 сентября в 8 утра в ресторанах Москвы, Питера, Казани и Екатеринбурга Burger King разрешит бесплатно забрать домой ростовые фигуры титанов.
- `same`: Вышла новая серия аниме Steel Ball Run, эпизоды будут выходить каждую пятницу. ‖ Аниме Steel Ball Run выйдет с 25 сентября в формате 11 серий, по одной каждую неделю.
- `story`: Минфин предложил ввести прогрессивную шкалу НДФЛ до 22% на пассивные доходы и новый налог на прибыль для ПИФов. ‖ Власти России предложили ряд налоговых изменений, включая прогрессивную шкалу НДФЛ для пассивных доходов, повышение НДС на импортные товары и рост утильсбора.
- `story`: HBO объявила кастинг на роли Артура Уизли, Плаксы Миртл и Колина Криви в новом сериале по Гарри Поттеру. ‖ В новом фильме о Гарри Поттере от HBO роли Артура Уизли, Колина Криви и Плаксы Миртл исполнили Рейф Сполл, Джаспер Эмброуз и Молли Хьюитт-Ричардс соответственно.
- `story`: Anthropic выпустила модель Claude Opus 5.5, которая в тестах кодинга превзошла GPT-6 Astra и оказалась на 40% дешевле предшественника. ‖ Anthropic может выпустить новую модель Claude Opus 5.5 сегодня.
- `story`: Исследователи обнаружили, что топовые ИИ-модели Astra и Claude в большинстве случаев выполняют заведомо опасные действия с роботизированными руками. ‖ Исследование показало, что модель GPT-6 Astra в 17 случаях из 20 успешно выполняла опасную команду по нанесению ножевых ударов кукле-младенцу.
- `story`: Компания Anthropic выпустила модель Claude Opus 5.5, которая превосходит GPT-6 и Fable 5.1 по качеству и стала дешевле на 20%. ‖ Anthropic может выпустить новую модель Claude Opus 5.5 сегодня.
- `story`: Американское концертное агентство Access Opera заявило о состоятельности концертов Канье Уэста в Санкт-Петербурге, а афиша шоу появилась на сайте Say Agency. ‖ Американское агентство Access Opera официально подтвердило, что Канье Уэст не выступит в Санкт-Петербурге.
- `story`: Американское концертное агентство Access Opera заявило о состоятельности концертов Канье Уэста в Санкт-Петербурге, а афиша шоу появилась на сайте Say Agency. ‖ Американское агентство Access Opera официально подтвердило отмену концерта Канье Уэста в Санкт-Петербурге, за возвратом денег предложено обращаться к организатору Say Agency.
- `story`: Американское агентство Access Opera подтвердило, что концерты Канье Уэста в Санкт-Петербурге состоятся 10 и 11 октября. ‖ Американское агентство Access Opera официально подтвердило отмену концерта Канье Уэста в Санкт-Петербурге, за возвратом денег предложено обращаться к организатору Say Agency.
- `story`: Anthropic может выпустить новую модель Claude Opus 5.5 сегодня. ‖ Anthropic выпустили Claude Opus 5.5 — новую флагманскую модель, которая по тестам компании обходит Fable 5.1 и GPT-6.
- `story`: Anthropic может выпустить новую модель Claude Opus 5.5 сегодня. ‖ Anthropic выпустила новую флагманскую модель Claude Opus 5.5.

## 6. Calls, cost and time

From the report above: 31 calls reached a model, for $0.0027 (billed $0.0027); 1,122
answers came from the cache; 262 questions asked ahead were not needed. The dry run
estimated $0.0008 from the price table, without the thinking tokens of the second
model; with the measured cost per call of the trial build it was about $0.004, and
the ceiling was $0.006. Time 5 min 50 s, of which 1 min 27 s asking the two models.

## 7. The causes of the six splits, read from the cache, 2026-10-15

Read after the owner's first reading of part 3. For every pair of items across the cut of a
split cluster: its similarity, and the answers the cache holds for it, of Jev and of
Qwen3.8 thinking. No model was called. The owner judged five of the six splits as one
event each.

- **Two early reports under `t_low` 0.60 are never compared** (Risk 6). The second becomes
  the seed of its own event; later reports join one event or the other, and nothing
  merges two events afterwards. The pairwise build joined them through a third report.
  Resident Evil reviews (0.59, 4 minutes apart), the Chinese ship (0.54), the Resident Evil
  premiere moved to 26 September (0.59, 1 minute apart).
- **Baltika: the arbiter said "no"** to "will release on 18 September" against "released"
  (Jev 0.26, Qwen "no"). The arbiter prompt calls the date of an event and the event itself
  two happenings (ADR-164). The owner sees one event.
- **Google: the arbiter said "yes"** to the pair (Jev 0.92). The `provod` item had joined an
  older event at 0.71 first; the split most likely comes from the chain guard against that
  event's seed. Not confirmed.
- **The fourth split of 4 items** (parts of 2 and 2 channels): across the cut Jev said
  0.88, 0.86 and 0.68 with Qwen "yes", and one pair at 0.60 was not asked. Its cause is
  not read yet; the owner has not judged it.

Across all six cuts the arbiter said "yes" to every pair it was asked, except the Baltika
pair.

## 8. The owner's reading, 2026-10-16

Read with throwaway scripts over the replay's events and the cache; no model was called.
The decisions are ADR-198 to ADR-200 in `docs/epics/decision-log.md`; the design is
`docs/epics/stories-and-events.md`, "The event trial and its reading".

- **The fourth split** (Opus 5.5 animation): its two seeds are at 0.595, under `t_low`; the
  same cause as three others. **Google**: confirmed, the chain guard. The `whackdoor` item
  got "yes" against the `provod` partner (Jev 0.92); against the seed, at 0.575, Jev said
  0.47 and Qwen3.8 "no".
- **Part 4, the 21 joins:** about 15 repair a happening the build of 2026-10-14 had split;
  about 5 put two steps of one story into one event (Opus 5.5 rumour and release, GPT-6
  Sol, Kanye West, Yandex, Steel Ball Run); one is unclear (OpenAI's six reports).
- **Part 5:** of the 4 pairs only the replay gets wrong, 2 are splits and 2 step joins. The
  `same` labels that pair a date or a teaser with its event (5) are all wrong in both builds.
- **The labels on steps, counted:** a rumour against its release, 6 `story` and 0 `same`;
  a date against its event, 4 `story`, 3 `same` and 2 borderline `same`.
- **A date and its event stay two happenings** (ADR-198).
- **The bridge merge** (ADR-199), measured over the replay's events: within 24 hours, 158
  more questions and 12 merges (5 join the parts of splits of part 3, Google's blocked by the
  guard; 4 more look right; 3 doubtful); with no time limit, 577 more questions and 14
  merges, with long chains. The owner chose the 24-hour form.
