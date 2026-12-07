"""Example FAQ answers for demos, in English, Russian and Kazakh.

They are deliberately general and mostly explain how to use the help desk
itself. Replace them with the real answers of your university: add yours on
the FAQ page of the staff area, then remove these with

    python -m scripts.seed_demo --clear
"""

# (category, {language: (question, answer)})
DEMO_FAQ = [
    ("Academic", {
        "en": ("How do I get a certificate of enrollment?",
               "Send a request and write where you need the certificate. The Academic office prepares it "
               "and tells you in the same request when it is ready."),
        "ru": ("Как получить справку с места учёбы?",
               "Отправьте обращение и напишите, куда нужна справка. Академический офис подготовит её "
               "и сообщит в этом же обращении, когда она будет готова."),
        "kk": ("Оқу орнынан анықтаманы қалай аламын?",
               "Өтініш жіберіп, анықтама қайда керек екенін жазыңыз. Академиялық кеңсе оны дайындап, "
               "дайын болғанда осы өтініште хабарлайды."),
    }),
    ("Academic", {
        "en": ("How do I sign up for an exam retake?",
               "Send a request with the name of the course and the date of the exam you missed or did not "
               "pass. The Academic office answers with the date of the retake."),
        "ru": ("Как записаться на пересдачу экзамена?",
               "Отправьте обращение с названием дисциплины и датой экзамена, который вы пропустили или "
               "не сдали. Академический офис ответит, когда будет пересдача."),
        "kk": ("Емтиханды қайта тапсыруға қалай жазыламын?",
               "Пәннің атауын және өткізіп алған немесе тапсыра алмаған емтиханның күнін жазып, өтініш "
               "жіберіңіз. Академиялық кеңсе қайта тапсыру күнін хабарлайды."),
    }),
    ("Finance", {
        "en": ("I paid the tuition fee but the system still shows a debt",
               "A payment can take a few working days to appear. If the debt is still there after that, "
               "send a request with the date and the amount of the payment so that Finance can find it."),
        "ru": ("Я оплатил обучение, но в системе всё ещё долг",
               "Платёж может отображаться не сразу, а через несколько рабочих дней. Если долг остался и "
               "после этого, отправьте обращение с датой и суммой платежа, чтобы бухгалтерия его нашла."),
        "kk": ("Оқу ақысын төледім, бірақ жүйеде әлі қарыз тұр",
               "Төлем жүйеде бірден емес, бірнеше жұмыс күнінен кейін көрінуі мүмкін. Одан кейін де қарыз "
               "тұрса, төлем күні мен сомасын жазып өтініш жіберіңіз, бухгалтерия оны тауып береді."),
    }),
    ("Finance", {
        "en": ("My scholarship has not arrived",
               "The day of payment can differ from month to month. If your groupmates already received "
               "the scholarship and you did not, send a request to Finance."),
        "ru": ("Мне не пришла стипендия",
               "День выплаты может меняться от месяца к месяцу. Если одногруппники уже получили "
               "стипендию, а вы нет, отправьте обращение в бухгалтерию."),
        "kk": ("Маған шәкіртақы түскен жоқ",
               "Төлем күні ай сайын өзгеруі мүмкін. Топтастарыңыз шәкіртақысын алып, сізге түспесе, "
               "бухгалтерияға өтініш жіберіңіз."),
    }),
    ("IT", {
        "en": ("I forgot my password for the student portal",
               "Use the \"Forgot password\" link on the login page. If the letter does not come, look in "
               "the spam folder. If it is not there either, send a request to IT."),
        "ru": ("Я забыл пароль от студенческого портала",
               "Нажмите «Забыли пароль» на странице входа. Если письмо не приходит, проверьте папку "
               "«Спам». Если и там его нет, отправьте обращение в IT."),
        "kk": ("Студенттік порталдың паролін ұмытып қалдым",
               "Кіру бетіндегі «Парольді ұмыттыңыз ба» сілтемесін басыңыз. Хат келмесе, «Спам» қалтасын "
               "тексеріңіз. Онда да болмаса, IT бөліміне өтініш жіберіңіз."),
    }),
    ("IT", {
        "en": ("Wi-Fi does not connect on campus",
               "Forget the network on your device and connect again with your university login. If it "
               "still does not work, send a request and write the building and the device."),
        "ru": ("Wi-Fi в кампусе не подключается",
               "Забудьте сеть на устройстве и подключитесь заново с университетским логином. Если не "
               "помогло, отправьте обращение и укажите корпус и устройство."),
        "kk": ("Кампуста Wi-Fi қосылмайды",
               "Құрылғыңызда желіні ұмыттырып, университеттік логинмен қайта қосылыңыз. Көмектеспесе, "
               "корпус пен құрылғыны жазып өтініш жіберіңіз."),
    }),
    ("Student Affairs", {
        "en": ("I lost my student ID card",
               "Send a request to Student Affairs. In the answer you will get the list of what to bring "
               "and the day when the new card is ready."),
        "ru": ("Я потерял студенческий билет",
               "Отправьте обращение в отдел по работе со студентами. В ответе вам напишут, что принести "
               "и когда будет готов новый билет."),
        "kk": ("Студенттік билетімді жоғалтып алдым",
               "Студенттермен жұмыс бөліміне өтініш жіберіңіз. Жауапта не әкелу керегін және жаңа билет "
               "қашан дайын болатынын жазады."),
    }),
    ("Student Affairs", {
        "en": ("How can I talk to a psychologist?",
               "Send a request and write that you want to talk to a psychologist. Such requests get a "
               "high priority. If you or somebody else is in danger right now, call the emergency "
               "service first."),
        "ru": ("Как записаться к психологу?",
               "Отправьте обращение и напишите, что хотите поговорить с психологом. Такие обращения "
               "получают высокий приоритет. Если вам или кому-то рядом угрожает опасность прямо сейчас, "
               "сначала позвоните в экстренную службу."),
        "kk": ("Психологқа қалай жазыламын?",
               "Өтініш жіберіп, психологпен сөйлескіңіз келетінін жазыңыз. Мұндай өтініштер жоғары "
               "басымдық алады. Егер дәл қазір сізге немесе жаныңыздағы адамға қауіп төнсе, алдымен "
               "жедел қызметке қоңырау шалыңыз."),
    }),
    ("Accommodation", {
        "en": ("How do I apply for a place in the dormitory?",
               "Send a request with your year of study and your home city. Accommodation answers with "
               "the list of documents and the dates."),
        "ru": ("Как подать заявление на место в общежитии?",
               "Отправьте обращение и укажите курс и город, из которого вы приехали. Отдел размещения "
               "пришлёт список документов и сроки."),
        "kk": ("Жатақханадан орын алуға қалай өтініш беремін?",
               "Курсыңыз бен келген қалаңызды жазып өтініш жіберіңіз. Орналастыру бөлімі құжаттар "
               "тізімі мен мерзімдерін жібереді."),
    }),
    ("Accommodation", {
        "en": ("Something is broken in my dormitory room",
               "Send a request and name the dormitory, the room and what is broken. If water is flooding "
               "the room or you smell gas, write it in the first sentence: such requests are marked as "
               "urgent automatically."),
        "ru": ("В комнате общежития что-то сломалось",
               "Отправьте обращение и укажите общежитие, комнату и что сломалось. Если комнату заливает "
               "или пахнет газом, напишите об этом в первом предложении: такие обращения автоматически "
               "помечаются как срочные."),
        "kk": ("Жатақханадағы бөлмемде бір нәрсе бұзылды",
               "Жатақхананы, бөлмені және не бұзылғанын жазып өтініш жіберіңіз. Бөлмені су басып жатса "
               "немесе газ иісі шықса, оны бірінші сөйлемде жазыңыз: мұндай өтініштер автоматты түрде "
               "шұғыл деп белгіленеді."),
    }),
    ("Other", {
        "en": ("I lost something on campus",
               "Describe the thing and the place where you last saw it in a request. If somebody handed "
               "it in, the support desk tells you where to pick it up."),
        "ru": ("Я потерял вещь в кампусе",
               "Опишите в обращении вещь и место, где вы видели её в последний раз. Если её кто-то "
               "принёс, служба поддержки подскажет, где забрать."),
        "kk": ("Кампуста затымды жоғалтып алдым",
               "Өтініште затты және оны соңғы рет көрген жеріңізді сипаттаңыз. Егер оны біреу тауып "
               "әкелсе, қолдау қызметі қайдан алуға болатынын айтады."),
    }),
    ("Other", {
        "en": ("I do not know which department I need",
               "Just describe the problem in your own words in the request form. The system finds the "
               "department itself, and when it is not sure, a person checks the request."),
        "ru": ("Я не знаю, в какой отдел обращаться",
               "Просто опишите проблему своими словами в форме обращения. Система сама определит отдел, "
               "а если не уверена — обращение проверит человек."),
        "kk": ("Қай бөлімге жүгіну керегін білмеймін",
               "Өтініш формасында мәселені өз сөзіңізбен сипаттаңыз. Жүйе бөлімді өзі анықтайды, ал "
               "сенімді болмаса, өтінішті адам тексереді."),
    }),
]
