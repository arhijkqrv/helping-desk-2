"""Rule-based urgency signals for English, Russian and Kazakh.

The trained model gives the base priority. These rules can only RAISE it,
never lower it. They cover the cases where a miss is expensive: safety risks
and hard deadlines. Every rule that fires is returned as a readable "signal"
so staff can see why a request was marked urgent.

The word lists follow a checklist of hazards (violence, self-harm, fire, gas,
electricity, flooding, medical emergency, no place to stay). Add your own
words to the lists below - no retraining is needed.
"""

import re
from dataclasses import dataclass, field

from .text import normalize

LEVELS = ["Low", "Medium", "High", "Urgent"]

_WEEKDAYS_EN = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_WEEKDAYS_RU = r"(понедельник\w*|вторник\w*|сред[уыае]|четверг\w*|пятниц\w*|суббот\w*|воскресень\w*)"
_WEEKDAYS_KK = r"(дүйсенбі|сейсенбі|сәрсенбі|бейсенбі|жұма|сенбі|жексенбі)"


def _compile(*patterns: str) -> re.Pattern:
    return re.compile("|".join(patterns))


# "not urgent", "не срочно", "шұғыл емес": removed before looking for urgency words.
NEGATED_URGENCY = _compile(
    r"\bnot (very |really |that |so )?urgent\b", r"\bisn'?t urgent\b", r"\bnothing urgent\b",
    r"\bno rush\b", r"\bno hurry\b",
    r"не (очень |особо |так )?срочн\w*", r"несрочн\w*", r"не горит",
    r"шұғыл емес", r"асығыс емес",
)

# Danger to a person or to property -> Urgent.
DANGER = _compile(
    # violence, threats, personal safety
    r"\bthreat", r"\bviolen", r"\bassault", r"\battack", r"\bweapon", r"\bknife\b", r"\bstalk",
    r"\bfollow(s|ing|ed)? me\b", r"\b(beat|beats|beating|hit|hits|hitting) me\b", r"\brape", r"\brobbed\b",
    r"\b(afraid|scared) to (go|walk|come|return|leave|stay|be)\b", r"\bin danger\b", r"\bunsafe\b",
    r"\b(do not|don'?t|does not|doesn'?t) feel safe\b",
    r"угрож", r"угроз[аыу]", r"насили", r"избил|избива|ударил|бь[её]т меня", r"напал|набросил",
    r"\bнож\w*", r"оружи", r"преследу", r"следит за мной", r"изнасил", r"ограбил",
    r"боюсь (одна |один )?(идти|ходить|выходить|возвращаться|оставаться)", r"в опасности",
    r"небезопасно", r"не чувству\w+ себя в безопасности",
    r"қоқан-лоқы", r"қорқытып|қорқытады", r"зорлық", r"\bұрып|\bұрды|\bұрады", r"шабуыл", r"пышақ",
    r"\bқару", r"аңдып", r"соңымнан қалмай", r"тонап",
    r"(жүруге|қайтуға|баруға|шығуға|қалуға) қорқамын", r"қауіп төн", r"қауіпсіз сезінбей",
    # self-harm
    r"\bsuicid", r"\bself[- ]harm", r"\b(kill|hurt) (myself|himself|herself)\b",
    r"\bend (my|his|her) life\b", r"\b(doesn'?t|don'?t|do not|does not) want to live\b",
    r"суицид", r"покончить с собой", r"не хоч\w+ (больше )?жить", r"навредить себе",
    r"свести сч[её]ты с жизнью",
    r"өз-өзіне қол жұмса", r"өмір сүргі\w* келмей", r"өзіме зиян",
    # fire, gas, electricity
    r"\bon fire\b", r"\bcaught fire\b", r"\bfire in\b", r"\bsmoke (is )?coming\b", r"\bburning smell\b",
    r"\bsmell (of )?(gas|burning)\b", r"\bgas (leak|smell)\b", r"\bsparks?\b", r"\bsparking\b",
    r"\belectric shock\b", r"\bshort circuit\b", r"\bexposed wire",
    # smoke as a thing, not "my roommate smokes" (defect D-15)
    r"\bfire alarm", r"\bthere('s| is| was) (a lot of |some |thick |black )?smoke\b",
    r"\b(full of|filled with) smoke\b", r"\bsmell(s|ed|ing)? (of )?smoke\b", r"\bsmoky\b",
    r"пожар", r"загорел", r"ид[её]т дым|дымит", r"запах гари|пахнет гарью|пахнет горелым",
    r"(?<![а-я])дым(?![а-я])", r"задымл",
    r"пахнет газом|запах газа|утечк\w+ газа", r"искрит|искры", r"ударило током|бь[её]т током",
    r"коротк\w+ замыкан", r"огол[её]нн\w+ провод",
    r"\bөрт", r"түтін шығ", r"(?<![а-яәғқңөұүһі])түтін(?![а-яәғқңөұүһі])", r"күйік иісі", r"газ иісі",
    r"ұшқын", r"тоқ соқ", r"қысқа тұйықтал",
    r"ашық сым",
    # flooding
    r"\bflood", r"\bpipe (has )?burst\b", r"\bburst pipe\b",
    r"затоп", r"заливает", r"прорвало",
    r"су басып|су басты", r"құбыр жарыл",
    # medical emergency
    r"\bunconscious\b", r"\bbleeding\b", r"\b(can'?t|cannot) breathe\b", r"\bseizure\b", r"\bfainted\b",
    r"\bambulance\b", r"\bpoison",
    r"без сознания", r"кровотечени", r"не может дышать|задыха", r"в обморок|потерял\w* сознание",
    r"скор\w+ помощ", r"отрав",
    r"есінен танып", r"қан кетіп", r"тыныс ала алмай|тұншығып", r"\bталып қал", r"жедел жәрдем",
    r"уланып|уланды",
    # no place to stay
    r"\bnowhere to (live|stay|sleep)\b", r"негде (жить|ночевать|спать)",
    r"(тұратын|түнейтін|жататын) жерім жоқ",
)

# Damage that gets worse with time -> at least High.
DAMAGE = _compile(
    r"\bleak", r"\bdripping\b",
    r"протека", r"(капает|теч[её]т) с потолка",
    r"төбеден су", r"су ағып тұр",
)

# Sensitive wellbeing cases -> at least High.
SENSITIVE = _compile(
    r"\bharass", r"\bbully", r"\bbullie", r"\bdiscriminat", r"\babus(e|ed|ing|ive)\b",
    r"\bhumiliat", r"\binsult",
    r"домога", r"травят|травл", r"буллинг", r"дискриминац", r"издева", r"унижа", r"оскорбл",
    r"кемсіт", r"қысым көрсет", r"қорла", r"мазақ", r"балағат",
)

# Words with which a student says that the matter is urgent.
EXPLICIT = _compile(
    r"\burgent", r"\basap\b", r"\bas soon as possible\b", r"\bimmediately\b", r"\bemergency\b",
    r"срочн", r"как можно (скорее|быстрее)", r"немедленно", r"экстренн",
    r"шұғыл", r"тез арада", r"жедел", r"дереу",
)

# Within roughly 24 hours.
NOW = _compile(
    r"\btoday\b", r"\btonight\b", r"\btomorrow\b", r"\bright now\b",
    r"\bin (an|one|two|three|a few|\d+) (hour|hours|minutes)\b",
    r"\bсегодня", r"\bзавтра\b", r"прямо сейчас",
    r"через (час|полчаса|пару часов|два часа|три часа|\d+ ?(час|минут)\w*)",
    r"\bбүгін", r"\bертең", r"дәл қазір", r"(бір|екі|үш|\d+) сағаттан кейін",
)

# A deadline within a few days.
DEADLINE_SOON = _compile(
    rf"\b(by|until|before) {_WEEKDAYS_EN}\b", r"\bby the end of (the|this) week\b",
    r"\bin (two|three|a few|several|2|3) days\b", r"\bday after tomorrow\b",
    rf"до {_WEEKDAYS_RU}", r"до конца (этой )?недели", r"через (два|три|пару|несколько|2|3) (дня|дней)",
    r"послезавтра", r"на днях",
    rf"{_WEEKDAYS_KK}\w* дейін", r"апта\w* соңына дейін", r"(екі|үш|бірнеше|2|3) күннен кейін", r"бүрсігүні",
)

# "this Thursday", "в эту пятницу", "келесі сәрсенбіде"
NAMED_DAY = _compile(
    rf"\b(this|next|coming) {_WEEKDAYS_EN}\b",
    rf"в (этот|эту|это|следующ\w+|ближайш\w+) {_WEEKDAYS_RU}",
    rf"(осы|келесі) {_WEEKDAYS_KK}",
)

# Exams, deadlines, expulsion, eviction.
EVENT = _compile(
    r"\bexams?\b", r"\bmidterms?\b", r"\bfinals\b", r"\bdefen[cs]e\b", r"\bdeadline\b",
    r"\bis due\b", r"\bdue (date|by|on|today|tomorrow|tonight)\b", r"\blast day\b",
    r"\bexpel", r"\bexpulsion\b", r"\bevict",
    r"экзамен", r"рубежк|рубежн", r"сесси", r"защит[аыу]", r"дедлайн", r"последний день",
    r"срок (истекает|заканчивается|сдачи)", r"отчисл", r"высел",
    r"емтихан", r"аралық бақылау", r"сессия", r"қорғау", r"дедлайн", r"мерзім", r"соңғы күн",
    r"оқудан шығар",
)


@dataclass
class RuleResult:
    level: str | None = None          # minimum priority demanded by the rules
    signals: list[str] = field(default_factory=list)

    def raise_to(self, level: str, signal: str) -> None:
        if signal not in self.signals:
            self.signals.append(signal)
        if self.level is None or LEVELS.index(level) > LEVELS.index(self.level):
            self.level = level


def detect(text: str) -> RuleResult:
    """Find urgency signals in a request."""
    clean = NEGATED_URGENCY.sub(" ", normalize(text))
    result = RuleResult()

    now = bool(NOW.search(clean))
    event = bool(EVENT.search(clean))

    if DANGER.search(clean):
        result.raise_to("Urgent", "safety risk")
    if DAMAGE.search(clean):
        result.raise_to("High", "damage that can get worse")
    if SENSITIVE.search(clean):
        result.raise_to("High", "sensitive case")
    if EXPLICIT.search(clean):
        result.raise_to("Urgent" if now else "High", "student says it is urgent")
    if now and event:
        result.raise_to("Urgent", "exam or deadline within 24 hours")
    if DEADLINE_SOON.search(clean):
        result.raise_to("High", "deadline within days")
    if event and NAMED_DAY.search(clean):
        result.raise_to("High", "exam or deadline this week")
    return result


def combine(model_priority: str, rule_level: str | None) -> str:
    """Final priority: the higher of the model's answer and the rules' answer."""
    if rule_level is None:
        return model_priority
    return max(model_priority, rule_level, key=LEVELS.index)
