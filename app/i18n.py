"""The texts of the server in English, Russian and Kazakh.

The code writes every text in English. The pages say in which language they are shown
(the X-Language header, see public/common.js), and the server answers in that language:
error messages, the lines of a request's history, the automatic question to a student,
the workflows and automations of the AI model page. Emails to a student are written in
the language the student used to send the request.

translate(text, language) looks the English text up in TEXTS. A text with a name or a
number inside is a template such as "Sent to {department}": the line "Sent to IT" is
recognised by its template, and the name inside is translated as well (NAMES). This is
why the history lines that are already in the database are translated too.

tr(language, template, **values) is for texts the code writes right now: the template
is translated first and then filled in.

The Kazakh texts still have to be checked by a native speaker. The texts of the pages
themselves are in public/lang/ru.js and public/lang/kk.js.
"""

import re

LANGUAGES = ("en", "ru", "kk")

# Names inside the texts. The name of a placeholder says which list it comes from:
# {department}, {department_from} ... -> "department"; {category} -> "category" and so on.
# {categories} and {signals} hold several names separated by commas.
NAMES: dict[str, dict[str, dict[str, str]]] = {
    "department": {      # the usual names; a name changed by an admin stays as it was typed
        "Academic": {"ru": "Учебный отдел", "kk": "Оқу бөлімі"},
        "Finance": {"ru": "Финансовый отдел", "kk": "Қаржы бөлімі"},
        "IT": {"ru": "IT-отдел", "kk": "IT бөлімі"},
        "Student Affairs": {"ru": "Отдел по работе со студентами", "kk": "Студенттермен жұмыс бөлімі"},
        "Accommodation": {"ru": "Отдел общежитий", "kk": "Жатақхана бөлімі"},
        "Student Support": {"ru": "Служба поддержки студентов", "kk": "Студенттерді қолдау қызметі"},
    },
    "category": {
        "Academic": {"ru": "Учёба", "kk": "Оқу"},
        "Finance": {"ru": "Финансы", "kk": "Қаржы"},
        "IT": {"ru": "IT", "kk": "IT"},
        "Student Affairs": {"ru": "Студенческая жизнь", "kk": "Студенттік өмір"},
        "Accommodation": {"ru": "Общежитие", "kk": "Жатақхана"},
        "Other": {"ru": "Другое", "kk": "Басқа"},
    },
    "priority": {
        "Low": {"ru": "Низкий", "kk": "Төмен"},
        "Medium": {"ru": "Средний", "kk": "Орташа"},
        "High": {"ru": "Высокий", "kk": "Жоғары"},
        "Urgent": {"ru": "Срочный", "kk": "Шұғыл"},
    },
    "status": {
        "New": {"ru": "Новая", "kk": "Жаңа"},
        "In Progress": {"ru": "В работе", "kk": "Жұмыста"},
        "Waiting for student": {"ru": "Ждёт ответа студента", "kk": "Студенттің жауабын күтуде"},
        "Resolved": {"ru": "Решена", "kk": "Шешілді"},
    },
    "signal": {          # why the urgency rules raised the priority (app/ai/priority_rules.py)
        "safety risk": {"ru": "угроза безопасности", "kk": "қауіпсіздікке қатер"},
        "damage that can get worse": {"ru": "поломка, которая может стать хуже", "kk": "ушығуы мүмкін бұзылыс"},
        "sensitive case": {"ru": "деликатная ситуация", "kk": "нәзік жағдай"},
        "student says it is urgent": {"ru": "студент пишет, что это срочно", "kk": "студент шұғыл екенін айтады"},
        "exam or deadline within 24 hours": {"ru": "экзамен или срок в ближайшие 24 часа",
                                             "kk": "24 сағат ішінде емтихан не мерзім"},
        "deadline within days": {"ru": "срок через несколько дней", "kk": "бірнеше күннен кейін мерзім"},
        "exam or deadline this week": {"ru": "экзамен или срок на этой неделе", "kk": "осы аптада емтихан не мерзім"},
    },
}

# English text -> {"ru": ..., "kk": ...}. Keep the {placeholders} as they are.
TEXTS: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------ sign-in, accounts
    "Please sign in.": {"ru": "Пожалуйста, войдите в систему.", "kk": "Жүйеге кіріңіз."},
    "Please sign in to continue.": {"ru": "Войдите, чтобы продолжить.", "kk": "Жалғастыру үшін жүйеге кіріңіз."},
    "Please sign in to see this request.": {"ru": "Войдите, чтобы увидеть это обращение.",
                                            "kk": "Бұл өтінішті көру үшін жүйеге кіріңіз."},
    "Please choose your own password first.": {"ru": "Сначала придумайте свой пароль.",
                                               "kk": "Алдымен өз құпия сөзіңізді ойлап табыңыз."},
    "Only an admin can do this.": {"ru": "Это может сделать только администратор.",
                                   "kk": "Мұны тек әкімші жасай алады."},
    "Incorrect email or password.": {"ru": "Неверная почта или пароль.", "kk": "Пошта немесе құпия сөз қате."},
    "The current password is not correct.": {"ru": "Текущий пароль неверный.", "kk": "Қазіргі құпия сөз дұрыс емес."},
    "The new password must differ from the current one.": {
        "ru": "Новый пароль должен отличаться от текущего.", "kk": "Жаңа құпия сөз қазіргісінен өзгеше болуы керек."},
    "Account not found.": {"ru": "Аккаунт не найден.", "kk": "Аккаунт табылмады."},
    'Change your own password on the "My account" page.': {
        "ru": "Свой пароль меняйте на странице «Мой аккаунт».",
        "kk": "Өз құпия сөзіңізді «Менің аккаунтым» бетінде өзгертіңіз."},
    "An account with this email already exists.": {"ru": "Аккаунт с этой почтой уже существует.",
                                                   "kk": "Бұл поштамен аккаунт бұрыннан бар."},
    "An account with this email already exists. Please sign in.": {
        "ru": "Аккаунт с этой почтой уже существует. Войдите в него.",
        "kk": "Бұл поштамен аккаунт бұрыннан бар. Жүйеге кіріңіз."},
    "Choose the department of the person.": {"ru": "Выберите отдел сотрудника.", "kk": "Қызметкердің бөлімін таңдаңыз."},
    "Please enter your name.": {"ru": "Введите имя.", "kk": "Атыңызды енгізіңіз."},
    "Please enter the name of the person.": {"ru": "Введите имя сотрудника.", "kk": "Қызметкердің атын енгізіңіз."},
    # a forgotten password (app/passwords.py)
    "This link does not work any more. Ask for a new one on the sign-in page.": {
        "ru": "Эта ссылка больше не работает. Запросите новую на странице входа.",
        "kk": "Бұл сілтеме енді жұмыс істемейді. Кіру бетінде жаңасын сұраңыз."},
    "[Helping Desk] Set a new password": {"ru": "[Helping Desk] Смена пароля",
                                          "kk": "[Helping Desk] Құпия сөзді өзгерту"},
    "Somebody asked to set a new password for your Helping Desk account ({email}). If it was you, open this link "
    "within {minutes} minutes and choose a new password:\n{link}\n\nIf it was not you, do nothing: your password "
    "stays as it is.": {
        "ru": "Кто-то попросил задать новый пароль для вашего аккаунта Helping Desk ({email}). Если это были вы, "
              "откройте ссылку в течение {minutes} минут и придумайте новый пароль:\n{link}\n\nЕсли это были не вы, "
              "ничего не делайте: ваш пароль останется прежним.",
        "kk": "Біреу Helping Desk аккаунтыңыз ({email}) үшін жаңа құпия сөз орнатуды сұрады. Егер бұл сіз болсаңыз, "
              "{minutes} минут ішінде мына сілтемені ашып, жаңа құпия сөз ойлап табыңыз:\n{link}\n\nЕгер бұл сіз "
              "болмасаңыз, ештеңе істемеңіз: құпия сөзіңіз өзгермейді."},
    "(the link is not kept in the log)": {"ru": "(ссылка не хранится в журнале)",
                                          "kk": "(сілтеме журналда сақталмайды)"},
    # sign in with Google (app/google_auth.py)
    "Sign in with Google is not set up.": {"ru": "Вход через Google не настроен.",
                                           "kk": "Google арқылы кіру бапталмаған."},
    "Please sign in with Google again.": {"ru": "Войдите через Google ещё раз.",
                                          "kk": "Google арқылы қайта кіріңіз."},
    "You can not switch off your own account or give up your own admin rights.": {
        "ru": "Нельзя отключить свой аккаунт или отказаться от своих прав администратора.",
        "kk": "Өз аккаунтыңызды өшіруге немесе әкімші құқығыңыздан бас тартуға болмайды."},
    "This account does not exist or is switched off.": {"ru": "Такого аккаунта нет, или он отключён.",
                                                        "kk": "Мұндай аккаунт жоқ немесе ол өшірілген."},
    "This person does not work in the department of the request.": {
        "ru": "Этот сотрудник не работает в отделе обращения.", "kk": "Бұл қызметкер өтініш бөлімінде жұмыс істемейді."},
    "Too many requests. Please wait a minute and try again.": {
        "ru": "Слишком много запросов. Подождите минуту и попробуйте снова.",
        "kk": "Сұраулар тым көп. Бір минут күтіп, қайталап көріңіз."},

    # --------------------------------------------------------------- the forms
    "Please fill in: {field}.": {"ru": "Заполните поле: {field}.", "kk": "Мына өрісті толтырыңыз: {field}."},
    "Please fill in all fields.": {"ru": "Заполните все поля.", "kk": "Барлық өрістерді толтырыңыз."},
    "The request could not be read. Please check the form and try again.": {
        "ru": "Не удалось прочитать запрос. Проверьте форму и попробуйте снова.",
        "kk": "Сұрауды оқу мүмкін болмады. Пішінді тексеріп, қайталап көріңіз."},
    "Subject": {"ru": "Тема", "kk": "Тақырып"},
    "Description": {"ru": "Описание", "kk": "Сипаттама"},
    "Additional details": {"ru": "Дополнительные сведения", "kk": "Қосымша мәліметтер"},
    "Name": {"ru": "Имя", "kk": "Аты"},
    "Email": {"ru": "Почта", "kk": "Пошта"},
    "Password": {"ru": "Пароль", "kk": "Құпия сөз"},
    "Message": {"ru": "Сообщение", "kk": "Хабарлама"},
    "Not found.": {"ru": "Не найдено.", "kk": "Табылмады."},
    "The demo student of this example does not exist or is switched off.": {
        "ru": "Демо-студента этого примера нет, или его аккаунт выключен.",
        "kk": "Бұл мысалдың демо-студенті жоқ немесе оның аккаунты өшірілген."},
    "Please enter a valid email address.": {"ru": "Введите правильный адрес почты.",
                                            "kk": "Дұрыс пошта мекенжайын енгізіңіз."},
    "Please use your university email address.": {"ru": "Используйте университетскую почту.",
                                                  "kk": "Университет поштасын пайдаланыңыз."},
    "Please agree to the processing of your personal data.": {
        "ru": "Дайте согласие на обработку персональных данных.",
        "kk": "Дербес деректеріңізді өңдеуге келісім беріңіз."},
    "The name is too long (max {n} characters).": {"ru": "Имя слишком длинное (максимум {n} символов).",
                                                   "kk": "Аты тым ұзын (ең көбі {n} таңба)."},
    "The password must have at least {n} characters.": {"ru": "Пароль должен быть не короче {n} символов.",
                                                        "kk": "Құпия сөз кемінде {n} таңбадан тұруы керек."},
    "The password is too long (max {n} characters).": {"ru": "Пароль слишком длинный (максимум {n} символов).",
                                                       "kk": "Құпия сөз тым ұзын (ең көбі {n} таңба)."},
    "Please enter a subject.": {"ru": "Укажите тему.", "kk": "Тақырыпты жазыңыз."},
    "The subject is too long (max {n} characters).": {"ru": "Тема слишком длинная (максимум {n} символов).",
                                                      "kk": "Тақырып тым ұзын (ең көбі {n} таңба)."},
    "Please describe your problem.": {"ru": "Опишите вашу проблему.", "kk": "Мәселеңізді сипаттаңыз."},
    "Please describe your problem in a little more detail.": {"ru": "Опишите проблему чуть подробнее.",
                                                              "kk": "Мәселені сәл толығырақ сипаттаңыз."},
    "The description is too long (max {n} characters).": {"ru": "Описание слишком длинное (максимум {n} символов).",
                                                          "kk": "Сипаттама тым ұзын (ең көбі {n} таңба)."},
    "The additional details are too long (max {n} characters).": {
        "ru": "Дополнительные сведения слишком длинные (максимум {n} символов).",
        "kk": "Қосымша мәліметтер тым ұзын (ең көбі {n} таңба)."},
    "We could not understand the description. Please describe the problem in words: what happened, where and since when.": {
        "ru": "Мы не поняли описание. Опишите проблему словами: что случилось, где и с какого времени.",
        "kk": "Сипаттаманы түсіне алмадық. Мәселені сөзбен сипаттаңыз: не болды, қай жерде және қашаннан бері."},
    "Please write a message.": {"ru": "Напишите сообщение.", "kk": "Хабарлама жазыңыз."},
    "Please write an answer.": {"ru": "Напишите ответ.", "kk": "Жауап жазыңыз."},
    "Please write the text of the template.": {"ru": "Напишите текст шаблона.", "kk": "Үлгінің мәтінін жазыңыз."},
    "The text is too long (max {n} characters).": {"ru": "Текст слишком длинный (максимум {n} символов).",
                                                   "kk": "Мәтін тым ұзын (ең көбі {n} таңба)."},
    "The rating must be from 1 to 5.": {"ru": "Оценка должна быть от 1 до 5.", "kk": "Баға 1-ден 5-ке дейін болуы керек."},
    "The comment is too long (max 1000 characters).": {"ru": "Комментарий слишком длинный (максимум 1000 символов).",
                                                       "kk": "Пікір тым ұзын (ең көбі 1000 таңба)."},
    "Please give the template a title.": {"ru": "Дайте шаблону название.", "kk": "Үлгіге атау беріңіз."},
    "The title is too long (max {n} characters).": {"ru": "Название слишком длинное (максимум {n} символов).",
                                                    "kk": "Атауы тым ұзын (ең көбі {n} таңба)."},
    "Choose English, Russian or Kazakh.": {"ru": "Выберите английский, русский или казахский.",
                                           "kk": "Ағылшын, орыс немесе қазақ тілін таңдаңыз."},
    "Choose a category from the list.": {"ru": "Выберите категорию из списка.", "kk": "Санатты тізімнен таңдаңыз."},
    "Choose a department from the list.": {"ru": "Выберите отдел из списка.", "kk": "Бөлімді тізімнен таңдаңыз."},
    "Please write the question.": {"ru": "Напишите вопрос.", "kk": "Сұрақты жазыңыз."},
    "The question is too long (max {n} characters).": {"ru": "Вопрос слишком длинный (максимум {n} символов).",
                                                       "kk": "Сұрақ тым ұзын (ең көбі {n} таңба)."},
    "Please write the answer.": {"ru": "Напишите ответ.", "kk": "Жауапты жазыңыз."},
    "The answer is too long (max {n} characters).": {"ru": "Ответ слишком длинный (максимум {n} символов).",
                                                     "kk": "Жауап тым ұзын (ең көбі {n} таңба)."},
    "Unknown source.": {"ru": "Неизвестный источник.", "kk": "Белгісіз дереккөз."},
    "Type a request to classify.": {"ru": "Введите текст обращения.", "kk": "Өтініш мәтінін жазыңыз."},

    # ------------------------------------------------------- requests and the desk
    "We could not find a request with this code.": {"ru": "Обращение с таким кодом не найдено.",
                                                    "kk": "Мұндай коды бар өтініш табылмады."},
    "Request not found.": {"ru": "Обращение не найдено.", "kk": "Өтініш табылмады."},
    "This answer does not exist any more.": {"ru": "Этого ответа больше нет.", "kk": "Бұл жауап енді жоқ."},
    "Only the admin can add templates for all departments.": {
        "ru": "Шаблоны для всех отделов может добавлять только администратор.",
        "kk": "Барлық бөлімге арналған үлгілерді тек әкімші қоса алады."},
    "Template not found.": {"ru": "Шаблон не найден.", "kk": "Үлгі табылмады."},
    "Answer not found.": {"ru": "Ответ не найден.", "kk": "Жауап табылмады."},
    "You can only add answers for your own department.": {"ru": "Можно добавлять ответы только для своего отдела.",
                                                          "kk": "Тек өз бөліміңізге жауап қоса аласыз."},
    "You can only keep answers in your own department.": {"ru": "Ответы можно хранить только в своём отделе.",
                                                          "kk": "Жауаптарды тек өз бөліміңізде сақтай аласыз."},
    "This answer is a machine translation. Translate the original answer instead.": {
        "ru": "Этот ответ — машинный перевод. Переводите исходный ответ.",
        "kk": "Бұл жауап — машиналық аударма. Түпнұсқа жауапты аударыңыз."},
    "Machine translation is not installed on this computer. See the README.": {
        "ru": "Машинный перевод не установлен на этом компьютере. См. README.",
        "kk": "Бұл компьютерде машиналық аударма орнатылмаған. README файлын қараңыз."},
    "Machine translation failed. Try again or translate by hand.": {
        "ru": "Машинный перевод не удался. Попробуйте ещё раз или переведите вручную.",
        "kk": "Машиналық аударма орындалмады. Қайталап көріңіз немесе қолмен аударыңыз."},
    "Unknown follow-up action.": {"ru": "Неизвестное действие.", "kk": "Белгісіз әрекет."},
    'This request is closed. To continue, press "The problem is not solved".': {
        "ru": "Это обращение закрыто. Чтобы продолжить, нажмите «Проблема не решена».",
        "kk": "Бұл өтініш жабылған. Жалғастыру үшін «Мәселе шешілмеді» батырмасын басыңыз."},
    "You can rate the answer after the request is resolved.": {
        "ru": "Оценить ответ можно после того, как обращение решено.",
        "kk": "Өтініш шешілгеннен кейін жауапты бағалай аласыз."},
    "This request already has a rating.": {"ru": "Это обращение уже оценено.", "kk": "Бұл өтініш бағаланып қойған."},
    "Only a resolved request can be reopened.": {"ru": "Открыть заново можно только решённое обращение.",
                                                 "kk": "Тек шешілген өтінішті қайта ашуға болады."},
    "This request was closed more than {days} days ago. Please send a new request.": {
        "ru": "Это обращение закрыто больше {days} дн. назад. Отправьте новое обращение.",
        "kk": "Бұл өтініш {days} күннен бұрын жабылған. Жаңа өтініш жіберіңіз."},
    "Unknown department.": {"ru": "Неизвестный отдел.", "kk": "Белгісіз бөлім."},
    "Invalid priority.": {"ru": "Неверный приоритет.", "kk": "Басымдық дұрыс емес."},
    "Invalid status.": {"ru": "Неверный статус.", "kk": "Мәртебе дұрыс емес."},

    # ----------------------------------------------------------- routing rules
    "Choose a department for: {categories}.": {"ru": "Выберите отдел для категорий: {categories}.",
                                               "kk": "Мына санаттар үшін бөлімді таңдаңыз: {categories}."},
    "Choose departments from the list.": {"ru": "Выберите отделы из списка.", "kk": "Бөлімдерді тізімнен таңдаңыз."},
    "Every department needs a name.": {"ru": "У каждого отдела должно быть название.",
                                       "kk": "Әр бөлімнің атауы болуы керек."},
    "A department name is too long (max {n} characters).": {
        "ru": "Название отдела слишком длинное (максимум {n} символов).", "kk": "Бөлім атауы тым ұзын (ең көбі {n} таңба)."},
    "Two departments can not have the same name.": {"ru": "У двух отделов не может быть одинакового названия.",
                                                    "kk": "Екі бөлімнің атауы бірдей болмауы керек."},
    "The threshold must be between {low} and {high}.": {"ru": "Порог должен быть от {low} до {high}.",
                                                        "kk": "Шек {low} мен {high} аралығында болуы керек."},

    # ------------------------------------------------- lines of the request history
    "Student": {"ru": "Студент", "kk": "Студент"},
    "AI": {"ru": "ИИ", "kk": "ЖИ"},
    "System": {"ru": "Система", "kk": "Жүйе"},
    "Helping Desk (automatic message)": {"ru": "Helping Desk (автоматическое сообщение)",
                                         "kk": "Helping Desk (автоматты хабарлама)"},
    "Request submitted": {"ru": "Обращение отправлено", "kk": "Өтініш жіберілді"},
    "AI triage: {category} ({confidence} confident), priority {priority}": {
        "ru": "Разбор ИИ: {category} (уверенность {confidence}), приоритет {priority}",
        "kk": "ЖИ талдауы: {category} (сенімділік {confidence}), басымдық {priority}"},
    "AI triage: {category} ({confidence} confident), priority {priority} - {signals}": {
        "ru": "Разбор ИИ: {category} (уверенность {confidence}), приоритет {priority} — {signals}",
        "kk": "ЖИ талдауы: {category} (сенімділік {confidence}), басымдық {priority} — {signals}"},
    "AI triage of the explanation: {category} ({confidence} confident), priority {priority}": {
        "ru": "Разбор ИИ по объяснению: {category} (уверенность {confidence}), приоритет {priority}",
        "kk": "Түсіндірмені ЖИ талдауы: {category} (сенімділік {confidence}), басымдық {priority}"},
    "AI triage of the explanation: {category} ({confidence} confident), priority {priority} - {signals}": {
        "ru": "Разбор ИИ по объяснению: {category} (уверенность {confidence}), приоритет {priority} — {signals}",
        "kk": "Түсіндірмені ЖИ талдауы: {category} (сенімділік {confidence}), басымдық {priority} — {signals}"},
    "LLM second opinion: {category}, priority {priority}": {"ru": "Второе мнение LLM: {category}, приоритет {priority}",
                                                           "kk": "LLM екінші пікірі: {category}, басымдық {priority}"},
    "Sent to {department}": {"ru": "Передано: {department}", "kk": "Жіберілді: {department}"},
    "Sent to {department} to check which department should handle it": {
        "ru": "Передано на ручную проверку: {department}",
        "kk": "Қай бөлім қарайтынын тексеруге жіберілді: {department}"},
    "Marked as urgent and sent to {department}": {"ru": "Отмечено как срочное и передано: {department}",
                                                  "kk": "Шұғыл деп белгіленіп, жіберілді: {department}"},
    "Moved from {department_from} to {department_to}": {"ru": "Перенесено: {department_from} → {department_to}",
                                                        "kk": "Ауыстырылды: {department_from} → {department_to}"},
    "Category confirmed after manual review": {"ru": "Категория подтверждена после ручной проверки",
                                               "kk": "Санат қолмен тексерілгеннен кейін расталды"},
    "Priority changed from {priority_from} to {priority_to}": {"ru": "Приоритет изменён: {priority_from} → {priority_to}",
                                                              "kk": "Басымдық өзгертілді: {priority_from} → {priority_to}"},
    "Request moved back to the queue": {"ru": "Обращение возвращено в очередь", "kk": "Өтініш кезекке қайтарылды"},
    "Request reopened": {"ru": "Обращение открыто заново", "kk": "Өтініш қайта ашылды"},
    "Back in progress": {"ru": "Снова в работе", "kk": "Қайта жұмыста"},
    "{department} started working on it": {"ru": "Обращение в работе: {department}", "kk": "{department} жұмысты бастады"},
    "{department} is waiting for the student's answer": {"ru": "Ждём ответа студента ({department})",
                                                         "kk": "{department} студенттің жауабын күтуде"},
    "Request resolved": {"ru": "Обращение решено", "kk": "Өтініш шешілді"},
    "Back in progress after the student's answer": {"ru": "Снова в работе после ответа студента",
                                                    "kk": "Студент жауап бергеннен кейін қайта жұмыста"},
    "The student reopened the request: the problem is not solved": {
        "ru": "Обращение открыто заново студентом: проблема не решена",
        "kk": "Студент өтінішті қайта ашты: мәселе шешілмеді"},
    # confirming the email of a new student account (app/confirmations.py)
    "This link does not work any more. Sign in to ask for a new one.": {
        "ru": "Эта ссылка больше не работает. Войдите, чтобы запросить новую.",
        "kk": "Бұл сілтеме енді жұмыс істемейді. Жаңасын сұрау үшін кіріңіз."},
    "Please confirm your email first: open the link in the letter we sent to {email}.": {
        "ru": "Сначала подтвердите почту: откройте ссылку из письма, которое мы отправили на {email}.",
        "kk": "Алдымен поштаны растаңыз: {email} мекенжайына жіберілген хаттағы сілтемені ашыңыз."},
    "[Helping Desk] Confirm your email": {
        "ru": "[Helping Desk] Подтвердите почту", "kk": "[Helping Desk] Поштаны растаңыз"},
    "Please confirm that this address is yours: open this link within {hours} hours, and your Helping Desk account starts working:\n{link}\n\nIf you did not register, do nothing: without the link the account does not work.": {
        "ru": "Подтвердите, что это ваш адрес: откройте ссылку в течение {hours} ч, и ваш аккаунт Helping Desk заработает:\n{link}\n\nЕсли вы не регистрировались, ничего не делайте: без ссылки аккаунт не работает.",
        "kk": "Бұл сіздің мекенжайыңыз екенін растаңыз: сілтемені {hours} сағат ішінде ашыңыз, сонда Helping Desk аккаунтыңыз жұмыс істей бастайды:\n{link}\n\nЕгер тіркелмеген болсаңыз, ештеңе істемеңіз: сілтемесіз аккаунт жұмыс істемейді."},
    "[Helping Desk] You already have an account": {
        "ru": "[Helping Desk] У вас уже есть аккаунт", "kk": "[Helping Desk] Сізде аккаунт бар"},
    "Somebody tried to create a new Helping Desk account with your address ({email}). You already have one: sign in, or choose a new password with \"Forgot your password?\" on the sign-in page.\n\nIf it was not you, do nothing.": {
        "ru": "Кто-то пытался создать новый аккаунт Helping Desk с вашим адресом ({email}). У вас уже есть аккаунт: войдите или задайте новый пароль через «Забыли пароль?» на странице входа.\n\nЕсли это были не вы, ничего не делайте.",
        "kk": "Біреу сіздің мекенжайыңызбен ({email}) жаңа Helping Desk аккаунтын ашуға тырысты. Сізде аккаунт бар: кіріңіз немесе кіру бетіндегі «Құпия сөзді ұмыттыңыз ба?» арқылы жаңа құпия сөз орнатыңыз.\n\nЕгер бұл сіз болмасаңыз, ештеңе істемеңіз."},
    # files in a conversation (app/attachments.py)
    "Choose a file to attach.": {"ru": "Выберите файл.", "kk": "Файлды таңдаңыз."},
    "The file is larger than {mb} MB.": {"ru": "Файл больше {mb} МБ.", "kk": "Файл {mb} МБ-тан үлкен."},
    "The file is empty.": {"ru": "Файл пустой.", "kk": "Файл бос."},
    "Only PNG, JPG and PDF files can be attached.": {
        "ru": "Можно прикрепить только файлы PNG, JPG и PDF.",
        "kk": "Тек PNG, JPG және PDF файлдарын тіркеуге болады."},
    "A request can have at most {n} files.": {
        "ru": "К одному обращению можно прикрепить не больше {n} файлов.",
        "kk": "Бір өтінішке {n} файлдан артық тіркеуге болмайды."},
    "File not found.": {"ru": "Файл не найден.", "kk": "Файл табылмады."},
    "The student attached a file": {"ru": "Получен файл от студента", "kk": "Студент файл тіркеді"},
    "{department} attached a file": {"ru": "Файл от отдела: {department}", "kk": "{department} файл тіркеді"},
    "Closed automatically: no answer from the student for {hours} hours": {
        "ru": "Закрыто автоматически: студент не отвечал {hours} ч",
        "kk": "Автоматты түрде жабылды: студент {hours} сағат жауап бермеді"},
    "{name} took the request": {"ru": "Обращение взято в работу. Ответственный: {name}",
                                "kk": "{name} өтінішті өзіне алды"},
    "Assigned to {name}": {"ru": "Ответственный: {name}", "kk": "Жауапты: {name}"},
    "Free again: nobody owns the request": {"ru": "Снова свободно: у обращения нет ответственного",
                                            "kk": "Қайта бос: өтініштің жауаптысы жоқ"},
    "Free again: {reason}": {"ru": "Снова свободно: {reason}", "kk": "Қайта бос: {reason}"},
    "the account of {name} was switched off": {"ru": "аккаунт сотрудника {name} отключён", "kk": "{name} аккаунты өшірілді"},
    "{name} now works in another department": {"ru": "{name} теперь работает в другом отделе",
                                               "kk": "{name} енді басқа бөлімде жұмыс істейді"},
    "Internal note added": {"ru": "Добавлена внутренняя заметка", "kk": "Ішкі жазба қосылды"},
    "{department} answered": {"ru": "Ответ отдела: {department}", "kk": "{department} жауап берді"},
    "The student answered": {"ru": "Получен ответ студента", "kk": "Студент жауап берді"},
    "The student rated the answer: {rating} of 5": {"ru": "Оценка студента: {rating} из 5",
                                                    "kk": "Студенттің бағасы: 5-тен {rating}"},
    "Response deadline passed - escalated to the help desk admin": {
        "ru": "Срок ответа прошёл — передано администратору", "kk": "Жауап беру мерзімі өтті — әкімшіге жіберілді"},
    "Reminder sent: the desk is waiting for the student's answer": {
        "ru": "Отправлено напоминание: отдел ждёт ответа студента",
        "kk": "Еске салу жіберілді: бөлім студенттің жауабын күтуде"},
    "Personal data removed after the retention period": {
        "ru": "Персональные данные удалены после срока хранения", "kk": "Дербес деректер сақтау мерзімі өткен соң жойылды"},
    "Text check: the description does not look like real words. The AI's guess ({category}, {confidence} confident) was not used": {
        "ru": "Проверка текста: описание не похоже на настоящие слова. Догадка ИИ ({category}, уверенность {confidence}) не использована",
        "kk": "Мәтінді тексеру: сипаттама нақты сөздерге ұқсамайды. ЖИ болжамы ({category}, сенімділік {confidence}) қолданылмады"},
    "We could not understand the description: the student was asked to describe the problem": {
        "ru": "Описание не удалось понять: студента попросили описать проблему",
        "kk": "Сипаттаманы түсіну мүмкін болмады: студенттен мәселені сипаттауды сұрадық"},
    "The answer could not be understood either: a person will look at the request": {
        "ru": "Ответ тоже не удалось понять: обращение посмотрит сотрудник",
        "kk": "Жауапты да түсіну мүмкін болмады: өтінішті қызметкер қарайды"},

    # ------------------------------------------- the automatic question and emails
    "Hello {name}! We could not understand the description of your request, so no department has it yet. Please describe the problem in a few words: what happened, where and since when. Just reply here. Without an answer the request will be closed in {days} days.": {
        "ru": "Здравствуйте, {name}! Мы не поняли описание вашего обращения, поэтому оно пока не передано ни в один отдел. Опишите проблему в нескольких словах: что случилось, где и с какого времени. Просто ответьте здесь. Без ответа обращение закроется через {days} дн.",
        "kk": "Сәлеметсіз бе, {name}! Өтінішіңіздің сипаттамасын түсіне алмадық, сондықтан ол әзірге ешбір бөлімге жіберілген жоқ. Мәселені бірнеше сөзбен сипаттаңыз: не болды, қай жерде және қашаннан бері. Осы жерге жауап жазыңыз. Жауап болмаса, өтініш {days} күннен кейін жабылады."},
    "Hello {name},\n\n{text}\n\nHelping Desk\n": {
        "ru": "Здравствуйте, {name}!\n\n{text}\n\nHelping Desk\n",
        "kk": "Сәлеметсіз бе, {name}!\n\n{text}\n\nHelping Desk\n"},
    "[Helping Desk] We received your request ({code})": {"ru": "[Helping Desk] Ваше обращение получено ({code})",
                                                         "kk": "[Helping Desk] Өтінішіңіз қабылданды ({code})"},
    'Your request "{title}" has been received and sent to {department}.\n\nRequest ID: {code}\nExpected answer: by {due}\nFollow the status and read the answers here: {link}': {
        "ru": "Ваше обращение «{title}» получено и передано: {department}.\n\nID обращения: {code}\nОжидаемый ответ: до {due}\nСтатус и ответы: {link}",
        "kk": "Сіздің «{title}» өтінішіңіз қабылданып, жіберілді: {department}.\n\nӨтініш ID: {code}\nКүтілетін жауап: {due} дейін\nМәртебе мен жауаптар: {link}"},
    "[Helping Desk] Please describe your request ({code})": {"ru": "[Helping Desk] Опишите, пожалуйста, ваше обращение ({code})",
                                                             "kk": "[Helping Desk] Өтінішіңізді сипаттаңыз ({code})"},
    'We could not understand the description of your request "{title}", so no department has it yet.\nPlease describe the problem in a few words: what happened, where and since when.\n\nReply here: {link}\nWithout an answer the request will be closed automatically in {days} days.': {
        "ru": "Мы не поняли описание вашего обращения «{title}», поэтому оно пока не передано ни в один отдел.\nОпишите проблему в нескольких словах: что случилось, где и с какого времени.\n\nОтветить: {link}\nБез ответа обращение закроется автоматически через {days} дн.",
        "kk": "«{title}» өтінішіңіздің сипаттамасын түсіне алмадық, сондықтан ол әзірге ешбір бөлімге жіберілген жоқ.\nМәселені бірнеше сөзбен сипаттаңыз: не болды, қай жерде және қашаннан бері.\n\nЖауап беру: {link}\nЖауап болмаса, өтініш {days} күннен кейін автоматты түрде жабылады."},
    "[Helping Desk] New answer to your request {code}": {"ru": "[Helping Desk] Новый ответ на ваше обращение {code}",
                                                         "kk": "[Helping Desk] {code} өтінішіңізге жаңа жауап"},
    "{department} answered your request:\n\n{answer}\n\nRead and reply here: {link}": {
        "ru": "Ответ на ваше обращение ({department}):\n\n{answer}\n\nПрочитать и ответить: {link}",
        "kk": "{department} өтінішіңізге жауап берді:\n\n{answer}\n\nОқу және жауап беру: {link}"},
    "{department} answered your request:\n\n{answer}\n\nThe request is now marked as resolved. Please rate the answer: {link}": {
        "ru": "Ответ на ваше обращение ({department}):\n\n{answer}\n\nОбращение отмечено как решённое. Оцените, пожалуйста, ответ: {link}",
        "kk": "{department} өтінішіңізге жауап берді:\n\n{answer}\n\nӨтініш шешілді деп белгіленді. Жауапты бағалаңыз: {link}"},
    "[Helping Desk] Your request {code} is resolved": {"ru": "[Helping Desk] Ваше обращение {code} решено",
                                                       "kk": "[Helping Desk] {code} өтінішіңіз шешілді"},
    "{department} marked your request as resolved.\nPlease rate the answer, or tell us if the problem is not solved: {link}": {
        "ru": "Ваше обращение отмечено как решённое ({department}).\nОцените ответ или сообщите, если проблема не решена: {link}",
        "kk": "{department} өтінішіңізді шешілді деп белгіледі.\nЖауапты бағалаңыз немесе мәселе шешілмесе, хабарлаңыз: {link}"},
    "[Helping Desk] We are waiting for your answer ({code})": {"ru": "[Helping Desk] Ждём вашего ответа ({code})",
                                                               "kk": "[Helping Desk] Жауабыңызды күтеміз ({code})"},
    "{department} asked you a question and is waiting for your answer.\nWithout an answer the request will be closed automatically.\n\nReply here: {link}": {
        "ru": "Вам задали вопрос ({department}) и ждут ответа.\nБез ответа обращение закроется автоматически.\n\nОтветить: {link}",
        "kk": "{department} сізге сұрақ қойып, жауабыңызды күтуде.\nЖауап болмаса, өтініш автоматты түрде жабылады.\n\nЖауап беру: {link}"},
    "[Helping Desk] Your request {code} was closed": {"ru": "[Helping Desk] Ваше обращение {code} закрыто",
                                                      "kk": "[Helping Desk] {code} өтінішіңіз жабылды"},
    "We did not get an answer to our question, so the request was closed.\nIf you still need help, reopen it here: {link}": {
        "ru": "Мы не получили ответа на наш вопрос, поэтому обращение закрыто.\nЕсли помощь всё ещё нужна, откройте его заново: {link}",
        "kk": "Сұрағымызға жауап алмадық, сондықтан өтініш жабылды.\nКөмек әлі керек болса, оны қайта ашыңыз: {link}"},

    # ------------------------------------------------- workflows (AI model page)
    "Standard": {"ru": "Обычный", "kk": "Қалыпты"},
    "Sent straight to the responsible department with the normal deadline.": {
        "ru": "Сразу передаётся ответственному отделу с обычным сроком.",
        "kk": "Жауапты бөлімге қалыпты мерзіммен бірден жіберіледі."},
    "Notify the department by email": {"ru": "Сообщить отделу по почте", "kk": "Бөлімге поштамен хабарлау"},
    "Send the student a confirmation with a tracking code": {"ru": "Отправить студенту подтверждение с кодом обращения",
                                                             "kk": "Студентке өтініш коды бар растау жіберу"},
    "Escalate to the admin if the deadline passes": {"ru": "Передать администратору, если срок прошёл",
                                                     "kk": "Мерзім өтсе, әкімшіге жіберу"},
    "Urgent escalation": {"ru": "Срочная эскалация", "kk": "Шұғыл эскалация"},
    "Urgent request: shortest deadline, shown first, admin is notified at once.": {
        "ru": "Срочное обращение: самый короткий срок, показывается первым, администратор узнаёт сразу.",
        "kk": "Шұғыл өтініш: ең қысқа мерзім, бірінші көрсетіледі, әкімші бірден хабардар болады."},
    "Notify the department by email with an [URGENT] mark": {"ru": "Сообщить отделу по почте с пометкой [URGENT]",
                                                             "kk": "Бөлімге [URGENT] белгісімен поштамен хабарлау"},
    "Notify the help desk admin immediately": {"ru": "Сразу сообщить администратору", "kk": "Әкімшіге бірден хабарлау"},
    "Manual review": {"ru": "Ручная проверка", "kk": "Қолмен тексеру"},
    "The model was not confident, so the support desk checks the category first.": {
        "ru": "Модель не уверена, поэтому служба поддержки сначала проверяет категорию.",
        "kk": "Модель сенімді емес, сондықтан қолдау қызметі алдымен санатты тексереді."},
    "Send the request to the support desk instead of guessing": {"ru": "Передать обращение в службу поддержки, а не угадывать",
                                                                  "kk": "Болжаудың орнына өтінішті қолдау қызметіне жіберу"},
    "Show the model's best guess so a person can confirm or correct it": {
        "ru": "Показать лучшую догадку модели, чтобы сотрудник подтвердил или исправил её",
        "kk": "Қызметкер растауы не түзетуі үшін модельдің ең жақсы болжамын көрсету"},
    "Save the correction as feedback for the next training run": {
        "ru": "Сохранить исправление для следующего обучения модели",
        "kk": "Түзетуді модельді келесі оқыту үшін сақтау"},
    "Unclear text": {"ru": "Непонятный текст", "kk": "Түсініксіз мәтін"},
    "The description does not look like real words. No department works on it until the student explains the problem.": {
        "ru": "Описание не похоже на настоящие слова. Ни один отдел не работает с ним, пока студент не объяснит проблему.",
        "kk": "Сипаттама нақты сөздерге ұқсамайды. Студент мәселені түсіндірмейінше, ешбір бөлім онымен жұмыс істемейді."},
    "Ask the student automatically to describe the problem": {"ru": "Автоматически попросить студента описать проблему",
                                                              "kk": "Студенттен мәселені сипаттауды автоматты түрде сұрау"},
    "Keep the request out of the statistics while it is not understood": {
        "ru": "Не учитывать обращение в статистике, пока оно непонятно",
        "kk": "Өтініш түсініксіз болғанда, оны статистикаға қоспау"},
    "Route it with the AI as soon as the student explains; close it if nobody answers": {
        "ru": "Направить его с помощью ИИ, как только студент объяснит; закрыть, если ответа нет",
        "kk": "Студент түсіндіре салысымен ЖИ арқылы бағыттау; жауап болмаса, жабу"},

    # ------------------------------------------- automations (AI model page)
    "A student is typing a request": {"ru": "Студент пишет обращение", "kk": "Студент өтініш жазып жатыр"},
    "Similar answers from the FAQ are suggested; if one helps, no request is needed.": {
        "ru": "Предлагаются похожие ответы из FAQ; если какой-то помог, обращение не нужно.",
        "kk": "FAQ-тан ұқсас жауаптар ұсынылады; біреуі көмектессе, өтініш қажет емес."},
    "A request arrives": {"ru": "Пришло обращение", "kk": "Өтініш келді"},
    "AI sets the category, priority, department, workflow and deadline; the department and the student get an email.": {
        "ru": "ИИ определяет категорию, приоритет, отдел, процесс и срок; отдел и студент получают письмо.",
        "kk": "ЖИ санатты, басымдықты, бөлімді, процесті және мерзімді анықтайды; бөлім мен студент хат алады."},
    "The priority is Urgent": {"ru": "Приоритет «Срочный»", "kk": "Басымдық «Шұғыл»"},
    "Shortest deadline, [URGENT] mark, the admin is notified at once.": {
        "ru": "Самый короткий срок, пометка [URGENT], администратор узнаёт сразу.",
        "kk": "Ең қысқа мерзім, [URGENT] белгісі, әкімші бірден хабардар болады."},
    "The model is not sure about the category": {"ru": "Модель не уверена в категории", "kk": "Модель санатқа сенімді емес"},
    "The request goes to Student Support for a manual check instead of a guess.": {
        "ru": "Обращение уходит в службу поддержки студентов на ручную проверку, а не наугад.",
        "kk": "Өтініш болжаудың орнына қолмен тексеруге студенттерді қолдау қызметіне жіберіледі."},
    "The description does not look like real words": {"ru": "Описание не похоже на настоящие слова",
                                                      "kk": "Сипаттама нақты сөздерге ұқсамайды"},
    "Before sending, the student is asked to describe the problem in words; the text can still be sent as it is.": {
        "ru": "До отправки студента просят описать проблему словами; отправить текст как есть всё равно можно.",
        "kk": "Жібермес бұрын студенттен мәселені сөзбен сипаттау сұралады; мәтінді сол күйінде де жіберуге болады."},
    "Such a text is sent anyway": {"ru": "Такой текст всё же отправлен", "kk": "Мұндай мәтін бәрібір жіберілді"},
    "No department gets it: the student receives an automatic question, the request waits for the answer and stays out of the statistics.": {
        "ru": "Ни один отдел его не получает: студенту приходит автоматический вопрос, обращение ждёт ответа и не входит в статистику.",
        "kk": "Оны ешбір бөлім алмайды: студентке автоматты сұрақ келеді, өтініш жауапты күтеді және статистикаға кірмейді."},
    "The student explains an unclear request": {"ru": "Студент объясняет непонятное обращение",
                                                "kk": "Студент түсініксіз өтінішті түсіндіреді"},
    "The AI reads the explanation and routes the request like a new one; an explanation that is not clear either goes to a person of Student Support.": {
        "ru": "ИИ читает объяснение и направляет обращение как новое; если и объяснение непонятно, его смотрит сотрудник службы поддержки студентов.",
        "kk": "ЖИ түсіндірмені оқып, өтінішті жаңасы сияқты бағыттайды; түсіндірме де түсініксіз болса, оны студенттерді қолдау қызметінің қызметкері қарайды."},
    "Somebody starts working on a request that nobody owns": {"ru": "Кто-то начал работать с обращением без ответственного",
                                                              "kk": "Біреу жауаптысы жоқ өтініш бойынша жұмыс бастады"},
    "That person becomes the owner of the request; colleagues see who has it.": {
        "ru": "Этот сотрудник становится ответственным; коллеги видят, у кого обращение.",
        "kk": "Сол қызметкер өтінішке жауапты болады; әріптестер өтініш кімде екенін көреді."},
    "Staff answers the student": {"ru": "Сотрудник отвечает студенту", "kk": "Қызметкер студентке жауап береді"},
    "The student gets the answer by email; the time of the first answer is recorded.": {
        "ru": "Студент получает ответ по почте; время первого ответа сохраняется.",
        "kk": "Студент жауапты поштамен алады; бірінші жауаптың уақыты жазылады."},
    "Staff asks the student a question": {"ru": "Сотрудник задаёт студенту вопрос", "kk": "Қызметкер студентке сұрақ қояды"},
    'Status becomes "Waiting for student" and the deadline clock stops.': {
        "ru": "Статус становится «Ждёт ответа студента», и отсчёт срока останавливается.",
        "kk": "Мәртебе «Студенттің жауабын күтуде» болады және мерзім есебі тоқтайды."},
    "The student answers": {"ru": "Студент отвечает", "kk": "Студент жауап береді"},
    'Status returns to "In Progress", the deadline moves by the waiting time, the department gets an email.': {
        "ru": "Статус снова «В работе», срок сдвигается на время ожидания, отдел получает письмо.",
        "kk": "Мәртебе қайта «Жұмыста» болады, мерзім күту уақытына жылжиды, бөлім хат алады."},
    "The student is silent for {hours} hours": {"ru": "Студент молчит {hours} ч", "kk": "Студент {hours} сағат үндемейді"},
    "A reminder is sent to the student.": {"ru": "Студенту отправляется напоминание.", "kk": "Студентке еске салу жіберіледі."},
    "The request is closed automatically.": {"ru": "Обращение закрывается автоматически.",
                                             "kk": "Өтініш автоматты түрде жабылады."},
    "The deadline passes": {"ru": "Срок прошёл", "kk": "Мерзім өтті"},
    "The request is escalated to the admin.": {"ru": "Обращение передаётся администратору.", "kk": "Өтініш әкімшіге жіберіледі."},
    "A request is moved to another department, or the account of its owner is switched off": {
        "ru": "Обращение перенесли в другой отдел, или аккаунт ответственного отключили",
        "kk": "Өтініш басқа бөлімге ауыстырылды немесе жауаптының аккаунты өшірілді"},
    "The request becomes free again, so that it does not hang on a person who can not answer.": {
        "ru": "Обращение снова свободно, чтобы оно не зависло у того, кто не может ответить.",
        "kk": "Өтініш жауап бере алмайтын адамда қалып қоймауы үшін қайта бос болады."},
    "A request is resolved": {"ru": "Обращение решено", "kk": "Өтініш шешілді"},
    "The student is asked to rate the answer and can reopen the request for {days} days.": {
        "ru": "Студента просят оценить ответ; открыть обращение заново можно в течение {days} дн.",
        "kk": "Студенттен жауапты бағалау сұралады; өтінішті {days} күн ішінде қайта ашуға болады."},
    "{days} days after a request is resolved": {"ru": "Через {days} дн. после решения обращения",
                                                "kk": "Өтініш шешілгеннен кейін {days} күн өткенде"},
    "Name, email and texts are removed; only anonymous statistics stay.": {
        "ru": "Имя, почта и тексты удаляются; остаётся только анонимная статистика.",
        "kk": "Аты, поштасы және мәтіндері жойылады; тек анонимді статистика қалады."},
}

# Placeholders whose value is a name from a list, or several names separated by commas.
_LIST_PLACEHOLDERS = {"categories": "category", "signals": "signal"}
# Placeholders whose value is itself a text of this file ("Free again: {reason}").
_TEXT_PLACEHOLDERS = {"field", "reason"}


def language_of(request) -> str:
    """The language of the page that sent the request (X-Language header), English by default."""
    value = (request.headers.get("x-language") or "").strip().lower()
    return value if value in LANGUAGES else "en"


def name(kind: str, value: str, language: str) -> str:
    """A department, category, priority, status or urgency signal in the language."""
    return NAMES.get(kind, {}).get(value, {}).get(language, value)


def _value(placeholder: str, value, language: str) -> str:
    text = str(value)
    if language == "en":
        return text
    if placeholder in _LIST_PLACEHOLDERS:
        kind = _LIST_PLACEHOLDERS[placeholder]
        return ", ".join(name(kind, part, language) for part in text.split(", "))
    if placeholder in _TEXT_PLACEHOLDERS:
        return translate(text, language)
    for kind in NAMES:
        if placeholder == kind or placeholder.startswith(kind + "_"):
            return name(kind, text, language)
    return text


def tr(language: str, template: str, **values) -> str:
    """A text of the code in the language: the template is translated, then filled in."""
    text = TEXTS.get(template, {}).get(language, template) if language != "en" else template
    return text.format(**{key: _value(key, value, language) for key, value in values.items()})


def _pattern(template: str) -> re.Pattern:
    parts = re.split(r"\{(\w+)\}", template)
    regex = "".join(re.escape(part) if index % 2 == 0 else f"(?P<{part}>.+?)" for index, part in enumerate(parts))
    return re.compile(regex, re.DOTALL)


# Templates with placeholders, the most specific first ("Sent to {department} to check ..." before "Sent to {department}").
_PATTERNS = sorted(((_pattern(template), template) for template in TEXTS if "{" in template),
                   key=lambda item: -len(re.sub(r"\{\w+\}", "", item[1])))


def translate(text: str, language: str) -> str:
    """A finished English text (an error, a history line) in the language; unknown texts stay as they are."""
    if language == "en" or not text:
        return text
    if text in TEXTS:
        return TEXTS[text].get(language, text)
    for pattern, template in _PATTERNS:
        match = pattern.fullmatch(text)
        if match:
            return tr(language, template, **match.groupdict())
    return text
