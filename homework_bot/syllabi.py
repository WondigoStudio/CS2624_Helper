"""Short, practical facts from each course syllabus (2026-2027) and the grade
structure the Mini App calculator uses.

Scoring model (same in every syllabus except PE):
    course = 0.3 * 1st attestation + 0.3 * 2nd attestation + 0.4 * final exam
Each attestation is worth 100 points and is split into
  * "reg" — the ongoing work before the exam of that attestation (assignments,
    quizzes, practice…), shown as РегМид / РегЭнд,
  * "exam" — the midterm / endterm itself, shown as Мид / Энд.
A component has `max` points inside its attestation; the student enters the
score out of `outof` (equal to `max` unless the syllabus grades it out of 100).
"""

THIRD = 100 / 3


def _c(k, label, mx, outof=None):
    # Every score is entered as a percentage (0–100), exactly like the LMS gradebook shows it;
    # `max` is only the weight of the item inside its attestation.
    return {"k": k, "l": label, "max": mx, "outof": outof if outof is not None else 100}


_STD_WEIGHTS = [0.3, 0.3, 0.4]

SYLLABI = {
    "ict": {
        "title": "Information Communication Technologies",
        "credits": 5,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final Project (сдача, презентация, защита)", "outof": 100},
        "min_att": 25,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("a1", "Assignment 1 — ICT, компьютерные системы и архитектура", 25),
                _c("a2", "Assignment 2 — Human-Computer Interaction", 25),
                _c("q1", "Quiz 1 (MCQ)", 10),
                _c("w1", "Еженедельные тесты на learn.astanait", 10),
            ], "exam": [_c("m", "Midterm — проект, этап 1", 30)]},
            {"name": "2-я аттестация", "reg": [
                _c("a3", "Assignment 3 — базы данных и кибербезопасность", 25),
                _c("a4", "Assignment 4 — умные технологии и анализ данных", 25),
                _c("q2", "Quiz 2 (MCQ)", 10),
                _c("w2", "Еженедельные тесты на learn.astanait", 10),
            ], "exam": [_c("e", "Endterm — проект, этап 2", 30)]},
        ],
        "facts": [
            "Midterm — проект, этап 1 (≈5-я неделя); Endterm — этап 2 (≈9-я неделя); финал — защита проекта.",
            "Практические задания сдаются с защитой; сдача после срока не засчитывается.",
            "Минимум 25% в каждой аттестации, иначе нельзя продолжать.",
            "Пропуски: не больше 30% занятий (иначе F или повтор летом). Опоздание больше 5 минут = пропуск.",
            "ИИ-инструменты только с явного разрешения преподавателя; плагиат = 0 за работу.",
        ],
    },
    "itp": {
        "title": "Introduction to Programming (C++)",
        "credits": 5,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — квиз в смешанном формате (Moodle)", "outof": 100},
        "min_att": 25,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("p1", "Assignment 1 — синтаксис, if/else", 20),
                _c("p2", "Assignment 2 — циклы", 20),
                _c("p3", "Assignment 3 — массивы", 20),
            ], "exam": [_c("mq", "Midterm — одна оценка в LMS (квиз 15 + практика 25)", 40)]},
            {"name": "2-я аттестация", "reg": [
                _c("p4", "Assignment 4 — функции", 20),
                _c("p5", "Assignment 5 — указатели и ссылки", 20),
                _c("p6", "Assignment 6 — структуры и строки", 20),
            ], "exam": [_c("eq", "Endterm — одна оценка в LMS (квиз 15 + практика 25)", 40)]},
        ],
        "facts": [
            "Задания сдаются устной защитой: пишешь/объясняешь код перед преподавателем. Не смог объяснить — работа не принимается.",
            "Midterm/Endterm = квиз (15) + практика (25); в LMS это одна общая оценка. Практика: код пишешь сам, учитываются ошибки и непокрытые случаи.",
            "Минимум 25% в каждой аттестации, иначе нельзя продолжать.",
            "Пропуски: не больше 30% (даже по справке) — иначе F или повтор летом. Опоздание больше 5 минут = пропуск.",
            "Поздние сдачи не принимаются; ИИ только с разрешения преподавателя.",
            "Учебник: Deitel, C++ How to Program (10th ed.).",
        ],
    },
    "psy": {
        "title": "Psychology (for IT professionals)",
        "credits": None,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — квиз (офлайн в кампусе)", "outof": 100},
        "min_att": None,
        "atts": [
            {"name": "Mid Term", "reg": [
                _c("i1", "Independent study (SIS)", 20),
                _c("s1", "Practice session", 40),
            ], "exam": [_c("m", "Mid Term exam (квиз)", 40)]},
            {"name": "End Term", "reg": [
                _c("i2", "Independent study (SIS)", 20),
                _c("s2", "Practice session", 40),
            ], "exam": [_c("e", "End Term exam (квиз)", 40)]},
        ],
        "facts": [
            "Квиз 1 — 4-я неделя; Mid Term exam — 5-я (темы 1–5); case study — 9-я; End Term exam — 10-я (темы 6–10).",
            "SIS-задания открыты с первой недели и не продлеваются.",
            "Опоздание: −10% за день, работы позже 72 часов могут не принять.",
            "Пропуски: до 30% только по уважительной причине. Опоздание больше 10 минут могут засчитать как пропуск.",
            "Пересдавать итоговый экзамен ради повышения оценки нельзя. Почта — только Outlook, ответ в течение 3 рабочих дней.",
        ],
    },
    "soc": {
        "title": "Sociology",
        "credits": 2,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — тест (PBT, выбор ответа)", "outof": 100},
        "min_att": None,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("a1", "Assignment 1", 30),
                _c("a2", "Assignment 2", 30),
            ], "exam": [_c("m", "Mid Term quiz (PBT) / устная проверка глоссария", 40)]},
            {"name": "2-я аттестация", "reg": [
                _c("a3", "Assignment 3", 30),
                _c("a4", "Assignment 4", 30),
            ], "exam": [_c("e", "End Term quiz (PBT) / устная проверка глоссария", 40)]},
        ],
        "facts": [
            "Посещаемость минимум 70%, иначе статус «not graded» и недопуск к финалу.",
            "Опоздание 15 минут и больше = пропуск. Пропущенное задание нужно защитить в течение недели (при уважительной причине).",
            "Текст работ проверяют на плагиат (уникальность не ниже 70%).",
        ],
    },
    "dm": {
        "title": "Discrete Mathematics",
        "credits": 5,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — тест (выбор ответа)", "outof": 100},
        "min_att": 25,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("h1", "Homework 1", 20),
                _c("q1", "Quiz 1 (бумажный, 30 мин)", 20),
            ], "exam": [_c("m", "Mid Term Exam (открытые вопросы, 50–80 мин)", 60)]},
            {"name": "2-я аттестация", "reg": [
                _c("h2", "Homework 2", 20),
                _c("q2", "Quiz 2 (бумажный, 30 мин)", 20),
            ], "exam": [_c("e", "End Term Exam (открытые вопросы, 50–80 мин)", 60)]},
        ],
        "facts": [
            "Если меньше 25% за аттестацию — курс провален.",
            "Пропустил больше 30% занятий — «not graded» и недопуск к экзамену. Опоздание = пропуск.",
            "Поздние домашки не принимаются (0%). Summative-работы можно писать позже только по договорённости.",
            "Лектор: Sultan Abylkairov (s.abylkairov@astanait.edu.kz).",
        ],
    },
    "flb2": {
        "title": "English for Academic Purposes B2",
        "credits": 3,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — устный экзамен (case study cards)", "outof": 100},
        "min_att": None,
        "min_exam": 25,
        "min_final": 50,
        "min_total": 50,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("art", "Research article analysis (до 2-й нед., вс)", THIRD * 2 / 3, 100),
                _c("pres", "Case study presentation (до 4-й нед., вс)", THIRD * 2 / 3, 100),
                _c("wq1", "Недельные квизы 1–5 нед. (все оценки через пробел — возьму среднее)", THIRD * 2 / 3, 100),
            ], "exam": [_c("m", "Midterm Quiz 1 (5-я нед., урок 3)", THIRD, 100)]},
            {"name": "2-я аттестация", "reg": [
                _c("pod", "Podcast (до 7-й нед., вс)", THIRD * 2 / 3, 100),
                _c("press", "Press Conference (до 9-й нед., вс)", THIRD * 2 / 3, 100),
                _c("wq2", "Недельные квизы 6–9 нед. (все оценки через пробел — возьму среднее)", THIRD * 2 / 3, 100),
            ], "exam": [_c("e", "Endterm Quiz 2 (10-я нед., урок 3)", THIRD, 100)]},
        ],
        "facts": [
            "По силлабусу 6 работ по 10% итога. Недельные квизы в LMS тоже оцениваются; их вес внутри РегМид подобран приблизительно (поровну с работами) — для точности используй режим «Итоги из LMS».",
            "Провал, если Midterm или Endterm меньше 25%, итог меньше 50% или финал меньше 50%.",
            "Финал — устный, 5 минут на студента; прийти надо за 15 минут до своего времени.",
            "Опоздание со сдачей: −5% за день, больше 3 дней — не принимают. Три опоздания до 15 минут = один пропуск.",
            "ИИ-текст — не больше 15% работы и с указанием источника.",
        ],
    },
    "ic": {
        "title": "Introduction to Cybersecurity",
        "credits": 5,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — paper-based: MCQ (80) + открытые вопросы (20)", "outof": 100},
        "min_att": None,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("a1", "Assignment 1", 25),
                _c("a2", "Assignment 2", 25),
                _c("a3", "Assignment 3", 25),
                _c("a4", "Assignment 4", 25),
            ], "exam": []},
            {"name": "2-я аттестация", "reg": [
                _c("a5", "Assignment 5", 25),
                _c("a6", "Assignment 6", 25),
                _c("a7", "Assignment 7", 20),
                _c("a8", "Assignment 8", 20),
                _c("cert", "Certificate submission", 10),
            ], "exam": []},
        ],
        "facts": [
            "В силлабусе нет отдельной оценки за Midterm/Endterm — это просто среднее по заданиям своей аттестации "
            "(1-я: Assignment 1–4; 2-я: Assignment 5–8 + Certificate submission).",
            "Допуск к финалу — посещение не менее 70% занятий; пропуски больше 30% = «not graded», к финалу не допускают.",
            "Сдача после дедлайна в Moodle — автоматически −20 баллов; поздняя защита задания (лабораторной) — 0%.",
            "ИИ-инструменты (ChatGPT, Copilot и т.п.) — только если явно разрешил преподаватель, иначе это плагиат.",
            "Опоздание больше 15 минут = пропуск занятия.",
        ],
    },
    "pe": {
        "title": "Физическая культура",
        "credits": None,
        "weights": [0.5, 0.5],
        "final": None,
        "min_att": None,
        "note": "В силлабусе есть только Midterm и Endterm по 100 баллов; итоговая формула не указана — считаю как среднее двух.",
        "scale_fx": 30,
        "atts": [
            {"name": "Midterm (5-я неделя)", "reg": [],
             "exam": [_c("m", "Сдача контрольных нормативов (ОФП + вид спорта)", 100)]},
            {"name": "Endterm (10-я неделя)", "reg": [],
             "exam": [_c("e", "Сдача контрольных нормативов (ОФП + вид спорта)", 100)]},
        ],
        "facts": [
            "Одно занятие в неделю по 100 минут; вид спорта выбираешь сам в начале триместра (места ограничены).",
            "Посещать нужно не меньше 70% занятий. Опоздание больше 10 минут — преподаватель вправе не допустить.",
            "Нормативы на 5-й и 10-й неделе сдают все, кроме освобождённых по здоровью; участие в соревнованиях вуза может дать доп. балл.",
            "Освобождение от занятий (сборные, мастера спорта, секции вне вуза) — со справками, но нормативы всё равно обязательны.",
            "Телефон — только для учебных целей (самоконтроль, видео упражнений).",
        ],
    },
    "chn": {
        "title": "Китайский язык",
        "credits": None,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final", "outof": 100},
        "min_att": None,
        "generic": True,
        "note": "Силлабуса по этому предмету нет — стандартная схема университета 30% + 30% + 40%. Распределение баллов внутри аттестации условное: поправь под свои критерии.",
        "atts": [
            {"name": "1-я аттестация", "reg": [_c("r1", "Текущие работы", 60)],
             "exam": [_c("m", "Midterm", 40)]},
            {"name": "2-я аттестация", "reg": [_c("r2", "Текущие работы", 60)],
             "exam": [_c("e", "Endterm", 40)]},
        ],
        "facts": [
            "Общие правила университета: пропуски не больше 30% занятий.",
        ],
    },
}

def _generic(title, credits=None):
    """Standard university scheme for a course whose syllabus isn't entered yet.
    The split of points inside an attestation is a placeholder: replace this
    call with a full entry (like "ict" above) once the real syllabus is known."""
    return {
        "title": title,
        "credits": credits,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final", "outof": 100},
        "min_att": None,
        "generic": True,
        "note": "Силлабус этого предмета ещё не внесён — стандартная схема университета 30% + 30% + 40%. "
                "Распределение баллов внутри аттестации условное: поправь под свои критерии.",
        "atts": [
            {"name": "1-я аттестация", "reg": [_c("r1", "Текущие работы", 60)],
             "exam": [_c("m", "Midterm", 40)]},
            {"name": "2-я аттестация", "reg": [_c("r2", "Текущие работы", 60)],
             "exam": [_c("e", "Endterm", 40)]},
        ],
        "facts": [
            "Общие правила университета: пропуски не больше 30% занятий.",
        ],
    }


# Second semester. (The first-semester entries above — ict, itp, psy, soc, dm,
# flb2, chn — are no longer offered, but stay here so already saved scores remain valid.)
SYLLABI.update({
    "fl2": {
        "title": "Foreign Language 2: C1 level",
        "credits": 5,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — защита сравнительного анализа Tech A vs Tech B (презентация + отчёт)", "outof": 100},
        "min_att": None,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("tr", "Assignment 1 — Technology review (анализ 3 статей)", 33),
                _c("vt", "Assignment 2 — Video tutorial (в парах, защита на 5-й неделе)", 33),
                _c("mq1", "Midterm test — Reading/Vocabulary", 17),
                _c("ef1314", "Efekta Level 13 + Level 14 (сертификаты)", 17),
            ], "exam": []},
            {"name": "2-я аттестация", "reg": [
                _c("rep", "Assignment 3 — Tech report (в группах, защита на 7-й неделе)", 33),
                _c("rd", "Assignment 4 — Redesign chosen technology (презентация на 9-й неделе)", 33),
                _c("mq2", "Endterm test — Reading/Vocabulary", 17),
                _c("ef15it", "Efekta Level 15 + IT Industry English (сертификаты)", 17),
            ], "exam": []},
        ],
        "facts": [
            "Меньше 25% за Midterm или Endterm — автоматический провал курса (так и написано в силлабусе).",
            "Нужно посещать минимум 70% занятий — иначе failing grade; опоздание больше 10 минут = пропуск занятия.",
            "Домашние задания сдаются на LMS в срок: −5% за каждые сутки просрочки, после 3 дней просрочки работа не принимается; "
            "устная защита тоже должна быть в срок — поздняя защита штрафуется.",
            "Нужны все 4 сертификата EFEKTA (Level 13, 14, 15, IT Industry English) — по 2 на каждую аттестацию, вместе дают 5% "
            "(каждый сертификат 2.5%, итог — среднее двух шкалировано на 5 баллов).",
            "Финал — защита сравнительного анализа Tech A vs Tech B (2 студента, 10 минут): отчёт на основе минимум 3 статей "
            "(450-500 слов) + презентация ppt/Canva (шаблон дают на 10-й неделе).",
            "Генеративный ИИ разрешён только для брейншторминга идей и подсказок по грамматике/словарю — не для написания самих работ.",
        ],
    },
    "hok": {
        "title": "History of Kazakhstan",
        "credits": 5,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — state exam: MCQ, 40 вопросов, 50 минут (через lms.moodle, на английском)", "outof": 100},
        "min_att": None,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("lec1", "Вовлечённость на лекциях + MCQ (1–5 недели)", 20),
                _c("s1", "Активность на семинаре 1", 10),
                _c("s2", "Активность на семинаре 2", 10),
                _c("s3", "Активность на семинаре 3", 10),
                _c("s4", "Активность на семинаре 4", 10),
            ], "exam": [_c("mid", "Mid Term — подготовка и защита research project (1–5 недели)", 40)]},
            {"name": "2-я аттестация", "reg": [
                _c("lec2", "Вовлечённость на лекциях + тест (6–10 недели)", 20),
                _c("s6", "Активность на семинаре 6", 10),
                _c("s7", "Активность на семинаре 7", 10),
                _c("s8", "Активность на семинаре 8", 10),
                _c("s9", "Активность на семинаре 9", 10),
            ], "exam": [_c("end", "End Term — подготовка и защита project presentation (6–10 недели)", 40)]},
        ],
        "facts": [
            "Меньше 25% за 1-ю аттестацию без уважительной причины и без защиты research project — недопуск к финалу "
            "(не разрешат сдавать защиту медиа-презентации и сам финал).",
            "Нужно посещать минимум 70% занятий в каждой аттестации — пропуски ≥30% = «Not Graded» и автоматический недопуск к финалу.",
            "Опоздание больше 10 минут три раза подряд засчитывается как один пропуск занятия.",
            "В курс входят 10 часов обязательных музейных визитов (часть семинарских занятий) — формально не оцениваются баллами, но входят в посещаемость.",
            "Поздняя сдача задания в Moodle — минус 10% в день; просрочка больше 3 дней — работа вообще не принимается.",
        ],
    },
    "ads": {
        "title": "Algorithms and Data Structures",
        "credits": 5,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — mixed-format quiz (очно, 50 минут)", "outof": 100},
        "min_att": None,
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("a1", "Assignment 1 — Recursive functions and algorithms", 25),
                _c("a2", "Assignment 2 — Physical and Logical Data Structures", 25),
                _c("q1", "Quiz 1 — Recursion and Big-O notation", 20),
            ], "exam": [_c("m", "Midterm — mixed-format quiz", 30)]},
            {"name": "2-я аттестация", "reg": [
                _c("a3", "Assignment 3 — Sorting and Searching algorithms", 25),
                _c("a4", "Assignment 4 — Graph, BFS and DFS algorithms", 25),
                _c("q2", "Quiz 2 — Sorting and Searching", 20),
            ], "exam": [_c("e", "Endterm — mixed-format quiz", 30)]},
        ],
        "facts": [
            "Нужно минимум 25% в каждой аттестации (Midterm/Endterm), иначе нельзя продолжать.",
            "Пропуски больше 30% занятий = F или пересдача курса летом — правило действует даже при официальных "
            "справках (тогда нужно отдельно договариваться с деканатом об академической адаптации).",
            "Опоздание больше 15 минут = пропуск занятия.",
            "Дедлайны жёсткие: поздняя сдача не принимается; исключения — только по предварительному согласованию "
            "в исключительных обстоятельствах.",
            "Assignment'ы сдаются с устной защитой кода: если не можешь объяснить своё решение — работа не "
            "засчитывается.",
            "ИИ (ChatGPT, GitHub Copilot и т.п.) разрешён только для брейншторминга, отладки и подсказок по коду — "
            "использование нужно явно указывать; несанкционированная сдача ИИ-кода без изменений/упоминания — "
            "академическая нечестность.",
            "Финал — очный mixed-format quiz на 50 минут, без права сдачи позже установленного времени.",
        ],
    },
    "calc1": _generic("Calculus 1"),
    "chn2": {
        "title": "Китайский язык 2 (FCL2)",
        "credits": 5,
        "weights": _STD_WEIGHTS,
        "final": {"l": "Final — устный экзамен (1,5 часа)", "outof": 100},
        "min_att": None,
        "min_exam": 25,
        "min_total": 50,
        "lates_per_absence": 3,  # used by the attendance tracker
        "atts": [
            {"name": "1-я аттестация", "reg": [
                _c("t1", "Task 1 (2-я нед.) — монолог «明天有什么课？»", 30),
                _c("t2", "Task 2 (4-я нед.) — диалог «打电话»", 20),
            ], "exam": [_c("m", "Midterm test (5-я нед., письменный)", 50)]},
            {"name": "2-я аттестация", "reg": [
                _c("t3", "Task 1 (7-я нед.) — диалог «在商店»", 30),
                _c("t4", "Task 2 (9-я нед.) — монолог «我的家庭»", 20),
            ], "exam": [_c("e", "Endterm test (10-я нед., письменный)", 50)]},
        ],
        "facts": [
            "Посещать нужно минимум 70% занятий: пропустил больше 30% — к финалу не допускают.",
            "Три опоздания до 10 минут = один пропуск.",
            "Уважительный пропуск — только со справкой от школы твоей специальности.",
            "Допуск к финалу: посещаемость от 70% и Midterm от 50%; меньше 25% за Midterm или Endterm — недопуск. Чтобы сдать курс, нужен итог от 50%.",
            "Сдача после дедлайна: −5% за каждый день, позже 3 дней работу не принимают.",
            "ИИ на мидтерме и экзаменах запрещён; списанная или неоригинальная работа = 0.",
            "На финал приходить за 15 минут; телефоны и другие гаджеты запрещены.",
            "В неделю 3 часа в аудитории и 2 часа асинхронно. Учебник: Boya Chinese, ступень I (уроки 7–11).",
            "Преподаватели: Kalamkas Yessimova (k.yessimova@astanait.edu.kz), Liza Tuyakova (l.tuyakova@astanait.edu.kz), "
            "Alisher Muldagaliyev (a.muldagaliyev@astanait.edu.kz), офис C1.1.269.",
        ],
    },
})


# Letter scale (same in all syllabi; FX/F boundary differs for PE).
SCALE = [(95, "A", 4.0), (90, "A-", 3.67), (85, "B+", 3.33), (80, "B", 3.0), (75, "B-", 2.67),
         (70, "C+", 2.33), (65, "C", 2.0), (60, "C-", 1.67), (55, "D+", 1.33), (50, "D", 1.0)]


def valid_scores(code: str, raw) -> dict:
    """{key: number} — only known components, clamped to 0..outof; anything else dropped."""
    sy = SYLLABI.get(code)
    if sy is None or not isinstance(raw, dict):
        return {}
    limits = {}
    for att in sy["atts"]:
        for c in att["reg"] + att["exam"]:
            limits[c["k"]] = c["outof"]
    if sy.get("final"):
        limits["final"] = sy["final"]["outof"]
    limits.update({"_cr": 30, "_at": 500, "_am": 500})  # credits, lessons in total / missed (for the risk check)
    for i in range(len(sy["atts"])):
        limits[f"att{i + 1}"] = 100  # "from the LMS" mode: Register Midterm / Register Endterm as shown there
    out = {}
    for k, v in raw.items():
        if k not in limits or isinstance(v, bool):
            continue
        try:
            num = float(v)
        except (TypeError, ValueError):
            continue
        if num != num or num in (float("inf"), float("-inf")):
            continue
        out[k] = round(min(max(num, 0.0), float(limits[k])), 2)
    return out


def card_text(code: str) -> str:
    """Compact HTML card for the bot's /syllabus command."""
    import html

    sy = SYLLABI.get(code)
    if sy is None:
        return "Такого предмета нет."
    e = html.escape
    head = f"<b>{e(sy['title'])}</b>"
    if sy.get("credits"):
        head += f" · {sy['credits']} кр."
    lines = [head, ""]
    w = sy["weights"]
    if sy.get("final"):
        lines.append(f"<b>Итог:</b> {int(w[0]*100)}% 1-я аттестация + {int(w[1]*100)}% 2-я + {int(w[2]*100)}% финал")
    else:
        lines.append(f"<b>Итог:</b> {int(w[0]*100)}% Midterm + {int(w[1]*100)}% Endterm")
    for att in sy["atts"]:
        parts = [f"{e(c['l'])} — {c['max']:.0f}" if c["max"] == int(c["max"]) else f"{e(c['l'])} — 1/{len(att['reg'] + att['exam'])}"
                 for c in att["reg"] + att["exam"]]
        lines.append(f"\n<b>{e(att['name'])}</b> (всего 100):")
        lines.extend("• " + p for p in parts)
    if sy.get("final"):
        lines.append(f"\n<b>Финал:</b> {e(sy['final']['l'])}")
    if sy.get("note"):
        lines.append(f"\n<i>{e(sy['note'])}</i>")
    lines.append("\n<b>Важно:</b>")
    lines.extend("• " + e(f) for f in sy["facts"])
    lines.append("\n🎓 Посчитать баллы и прогноз — вкладка «Баллы» в приложении (/app).")
    return "\n".join(lines)
