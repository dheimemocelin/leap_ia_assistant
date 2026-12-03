"""Store-visit funnel: the single owner of invite, slot capture and closing.

The graph answers what the customer asked. After it, this module decides how the turn
moves toward a store visit or test drive: it reads schedule details from any turn,
invites on interest signals, collects only what is missing and closes with the seller
store confirmation, without promising a response time. It never books a slot.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from app.catalog.media_library import norm

WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
WEEKDAY_KEYS = [norm(d) for d in WEEKDAYS]
ABBREVIATIONS = {"seg": 0, "ter": 1, "qua": 2, "qui": 3, "sex": 4, "sab": 5, "dom": 6}
PERIODS = {"manhã": (6 * 60, 12 * 60), "tarde": (12 * 60, 18 * 60), "noite": (18 * 60, 24 * 60)}
PERIOD_PHRASES = {"manhã": "de manhã", "tarde": "à tarde", "noite": "à noite"}

SHORTHAND = {
    "qro": "quero", "qr": "quero", "kero": "quero", "vc": "voce", "vcs": "voces",
    "tb": "tambem", "tbm": "tambem", "blz": "beleza", "pq": "porque", "ss": "sim",
    "sss": "sim", "simm": "sim", "nn": "nao", "naum": "nao", "td": "tudo", "msm": "mesmo",
    "hj": "hoje", "amn": "amanha", "amnh": "amanha", "q": "que", "obg": "obrigado",
    "vlw": "valeu", "dps": "depois", "fds": "fim de semana", "sab": "sabado",
}


def expand_shorthand(text: str) -> str:
    """WhatsApp abbreviations ("qro sim", "vc", "blz") read as the words they stand for."""
    return re.sub(
        r"\b(" + "|".join(sorted(map(re.escape, SHORTHAND), key=len, reverse=True)) + r")\b",
        lambda m: SHORTHAND[m[1].lower()] if m[1].lower() in SHORTHAND else m[1],
        text,
        flags=re.IGNORECASE,
    )


YES = re.compile(
    r"(?:sim|s|pode|pode ser|pode sim|quero|quero sim|claro|com certeza|bora|vamos|fechado|"
    r"ok|okay|beleza|blz|legal|show|otimo|perfeito|gostaria|combinado|isso|certo|vou sim|"
    r"sim quero|sim claro|sim pode|quero ir|fica bom|ta bom|esta bom)(?: sim)?(?: obrigad[oa])?"
)
# Clear acceptance even when the invite was a few messages ago ("legal"/"ok" are not enough).
STRONG_YES = re.compile(
    r"(?:sim|pode|pode ser|pode sim|quero|quero sim|quero ir|bora|vamos|fechado|com certeza|"
    r"claro|gostaria|vou sim|sim quero|sim claro|sim pode|combinado|fica bom)(?: sim)?(?: obrigad[oa])?"
)
NO = re.compile(r"(?:nao|n|agora nao|prefiro nao|talvez depois|nao quero|nao precisa)\b.*")
POSITIVE = re.compile(
    r"\b(?:gostei|adorei|amei|curti|bonit[oa]|lind[oa]|top|show|massa|maravilhos[oa]|"
    r"sensacional|incrivel|muito bom|que carro|chamou (?:a|minha) atencao)\b"
)
BUYING = re.compile(
    r"\b(?:quero|pretendo|vou|estou pensando em|to pensando em|preciso) comprar\b"
)
ECONOMY = re.compile(
    r"\becon[oô]mic|\beconomi|gasta menos|\bconsumo\b|mais barato de (?:manter|rodar)|custo de uso"
    r"|custo[ -]?benef|vale (?:mais )?a pena"
)
FRUSTRATED = re.compile(
    r"\b(?:piorou|nao entendi|nao ajudou|que resposta|ta dificil|esta dificil|fala direito"
    r"|nao foi isso|nada a ver|robo)\b"
)
CONTEXT_PROMPTS = [
    "Quer ver mais fotos {of} ou prefere tirar alguma dúvida?",
    "O que mais te interessa {in_car}: espaço, recarga ou como ele anda?",
]
THINK_LATER = re.compile(
    r"\b(?:vou pensar|pensar melhor|vou ver ainda|vou analisar|depois eu vejo|preciso pensar)\b"
)
LIVE_DOUBT = re.compile(
    r"\b(?:espaco|porta.malas|acabamento|bancos?|conforto|dirigir|dirigibilidade|tamanho|"
    r"cabe|interior|silencios[oa]|altura|ergonomia)\b"
)
VISIT_REQUEST = re.compile(
    r"(?:quero|queria|gostaria de|posso|vou|da pra|dá pra|pretendo)\s+"
    r"(?:ir|passar|conhecer|visitar|ver)\b.*\b(?:loja|shopping|pessoalmente|presencial|de perto)"
    r"|\b(?:agendar|marcar)\b.*\bvisita\b|\bvisitar a loja\b"
)
TEST_DRIVE = re.compile(r"\btest[ -]?drive\b|\btestar o carro\b")
IRRITATED = re.compile(
    r"\b(?:horrivel|pessim[oa]|absurdo|ridicul[oa]|lixo|palhacada|descaso|vergonha|"
    r"que demora|cansad[oa] de esperar|ninguem (?:me )?responde|ja perguntei)\b"
)
NO_GARAGE = re.compile(
    r"\bsem garagem\b|\bnao tenho garagem\b|\bmoro em (?:um )?(?:apartamento|ape)\b(?!.*com garagem)"
)
CHARGING_DOUBT = re.compile(
    r"(?:medo|receio|preocup|inseguranc).*(?:bateria|acabar|carga|recarga|carregar)"
    r"|onde (?:eu )?(?:vou )?(?:carregar|recarregar)|e se (?:a bateria )?acabar"
)
TRADE_VEHICLE = (
    re.compile(r"\b(?:tenho|e|eh)\s+(?:um |uma |o |a )?([a-z][a-z0-9-]*(?: [a-z0-9-]+){0,2}?) ((?:19|20)\d{2})\b"),
    re.compile(r"(?:um |uma |o |a )?([a-z][a-z0-9-]*(?: [a-z0-9-]+){0,2}?) ((?:19|20)\d{2})\b.*"),
)
HYBRID_INQUIRY = re.compile(r"\b(?:ultra[- ]?)?hibrid[oa]s?\b|\breev\b")
ROUTINE = re.compile(r"\btod[oa]s? (?:o |a |os |as )?|\baos? (?:sabados|domingos)\b|fins? de semana")
NOT_SCHEDULE = re.compile(
    r"recarga|carreg|autonomia|bateria|\bkm\b|quilometr|"
    r"\b(?:dia a dia|pego estrada|uso o carro|preco|valor|usado|troca|viajo|rodo|trabalho)\b"
)
NAME_STOPWORDS = {
    "oi", "ola", "sim", "nao", "ok", "legal", "bonito", "gostei", "quero", "pode", "show",
    "obrigado", "obrigada", "valeu", "bom", "dia", "boa", "tarde", "noite", "b10", "c10",
    "eletrico", "hibrido", "ultra", "fotos", "foto", "preco", "carro", "loja", "visita",
    "amanha", "hoje", "beleza", "claro", "top", "massa", "manda", "isso", "certo", "tudo",
    "uber", "familia", "trabalho", "cidade", "estrada", "viagem", "viagens", "ambos", "dois",
    "rodovia", "apartamento", "ape", "casa", "garagem", "talvez", "depois", "nada", "ninguem",
    *WEEKDAY_KEYS,
}

# Sentences the funnel owns or forbids; the graph may still produce them on older paths.
GENERIC = [
    "pode me contar o que voce quer saber sobre o carro?",
    "estou acompanhando o que voce esta contando.",
    "pode seguir no seu ritmo.",
    "tudo bem.",
    "podemos seguir no seu ritmo e pelo que faz sentido para voce.",
    "certo, seguimos a partir do que voce ja me contou.",
    "podemos continuar explorando as versoes por aqui.",
    "podemos continuar vendo os veiculos por aqui.",
    "podemos continuar explorando o que chamou sua atencao no carro.",
    "vamos continuar a partir do seu interesse e das suas prioridades.",
    "podemos partir do que voce precisa para decidir sobre o carro.",
    "podemos olhar a escolha a partir da sua rotina.",
    "podemos continuar explorando o carro por aqui.",
    "entendi o papel do carro na sua rotina.",
    "o que mais importa para voce nesse uso?",
    "vamos considerar o que voce precisa nesse uso.",
]
FORBIDDEN = re.compile(
    r"(?:qual|em que|que|sua) cidade|o que voce ainda quer esclarecer|nao esta agendada|precisa confirmar o horario"
    r"|consultor confirme|falar com um consultor|anotei (?:seu interesse|sua preferencia)"
    r"|obrigada por me contar como voce quer conhecer"
)
VISIT_QUESTION = re.compile(
    r"\bloja\b|test drive|visit|\bdia\b|periodo|horario|conhecer o carro de perto"
)


# R10: questions about data the lead profile already holds.
KNOWN_FACT_QUESTIONS = [
    (re.compile(r"como (?:posso te|prefere ser|voce prefere ser) chamad|prefere que eu te chame"
               r"|qual (?:e )?(?:o )?seu nome"),
     "display_name"),
    (re.compile(r"(?:dar|incluir|colocar).*(?:carro|usado).*troca"), "trade_in_interest"),
    (re.compile(r"pagar a vista, financiar|forma de pagamento"), "payment_method"),
    (re.compile(r"pra quando .*compra|prazo em mente"), "purchase_timeline"),
    (re.compile(r"como voce (?:pretende|imagina) usar|vai usar mais na cidade|roda mais na cidade"),
     "usage"),
    (re.compile(r"qual modelo"), "interest_model"),
]


class VisitNotifier(Protocol):
    """Server-selected seller channel. The model never chooses or calls it."""

    async def notify(self, payload: dict) -> None: ...


class LocalVisitNotifier:
    """Local event only. It does not reach a person: the full request stays in the local
    opportunity (lead_summary) until an operator or a Syonet/alert adapter reads it."""

    async def notify(self, payload: dict) -> None:
        import logging

        logging.getLogger(__name__).info(
            "visit_request_ready",
            extra={
                "idempotency_key": payload["idempotency_key"][:12],
                "tipo": payload["tipo"],
                "modelo": payload["modelo"],
                "data": payload["data"],
                "periodo": payload["periodo"],
            },
        )


@dataclass(frozen=True)
class StoreHours:
    windows: dict[int, tuple[int, int]]  # weekday -> (open, close) in minutes

    @classmethod
    def parse(cls, spec: str) -> StoreHours:
        windows: dict[int, tuple[int, int]] = {}
        text = norm(spec).replace("–", "-").replace("—", "-")
        for segment in filter(None, (p.strip() for p in re.split(r"[;\n]", text))):
            match = re.fullmatch(
                r"([a-z]{3})[a-z]*(?:\s*(?:-|a)\s*([a-z]{3})[a-z]*)?\s*:?\s*"
                r"(\d{1,2})(?::(\d{2})|h(\d{2})?)?\s*(?:-|as)\s*(\d{1,2})(?::(\d{2})|h(\d{2})?)?",
                segment,
            )
            if not match or match[1] not in ABBREVIATIONS:
                raise ValueError("Invalid store hours")
            first = ABBREVIATIONS[match[1]]
            last = ABBREVIATIONS.get(match[2] or match[1])
            if last is None or last < first:
                raise ValueError("Invalid store hours")
            start = int(match[3]) * 60 + int(match[4] or match[5] or 0)
            end = int(match[6]) * 60 + int(match[7] or match[8] or 0)
            if not 0 <= start < end <= 24 * 60:
                raise ValueError("Invalid store hours")
            for day in range(first, last + 1):
                windows[day] = (start, end)
        if not windows:
            raise ValueError("Invalid store hours")
        return cls(windows)

    def window(self, day: date) -> tuple[int, int] | None:
        return self.windows.get(day.weekday())

    def describe(self) -> str:
        groups: list[list] = []
        for day in range(7):
            window = self.windows.get(day)
            if window is None:
                continue
            if groups and groups[-1][1] == day - 1 and groups[-1][2] == window:
                groups[-1][1] = day
            else:
                groups.append([day, day, window])
        parts = [
            (
                f"de {WEEKDAYS[a]} a {WEEKDAYS[b]}" if a != b else WEEKDAYS[a]
            ) + f", das {clock(w[0])} às {clock(w[1])}"
            for a, b, w in groups
        ]
        return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", e " + parts[-1]

    def next_opening(self, now: datetime) -> datetime:
        minutes = now.hour * 60 + now.minute
        for offset in range(8):
            day = now.date() + timedelta(days=offset)
            window = self.window(day)
            if window and (offset or minutes < window[0]):
                return datetime.combine(day, datetime.min.time(), now.tzinfo) + timedelta(
                    minutes=window[0]
                )
        raise ValueError("Store never opens")


@dataclass(frozen=True)
class Slot:
    day: date | None = None
    period: str | None = None
    time: str | None = None
    minutes: int | None = None


@dataclass(frozen=True)
class SlotIssue:
    text: str
    suggested_period: str | None = None


@dataclass(frozen=True)
class FunnelConfig:
    hours: StoreHours | None
    timezone: str = "America/Porto_Velho"
    notifier: VisitNotifier | None = None
    location: str = ""

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@dataclass
class FunnelOutcome:
    """What the funnel decided for this turn; the service applies it to the response."""

    text: str | None = None
    replace: bool = False
    sources: list[str] = field(default_factory=list)
    notify: dict | None = None
    keep_session_open: bool = False
    keep_evidence: bool = False
    opening: bool = False  # the text already carries greeting and introduction  # the graph's answer (and its photos/sources) stays in the text


def clock(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return f"{hours}h" + (f"{rest:02d}" if rest else "")


def day_label(day: date, now: datetime) -> str:
    return f"{WEEKDAYS[day.weekday()]} ({day:%d/%m})"


def spoken_day(day: date, now: datetime) -> str:
    if day == now.date():
        return "hoje"
    if day == now.date() + timedelta(days=1):
        return "amanhã"
    return ("no " if day.weekday() >= 5 else "na ") + WEEKDAYS[day.weekday()]


def bare_day(day: date, now: datetime) -> str:
    return spoken_day(day, now).removeprefix("no ").removeprefix("na ")


def parse_schedule(text: str, now: datetime) -> Slot:
    t = re.sub(r"\b(?:bom dia|boa tarde|boa noite)\b", " ", norm(expand_shorthand(text)))
    if ROUTINE.search(t) or NOT_SCHEDULE.search(t):
        return Slot()
    today = now.date()
    day = None
    if re.search(r"\bdepois de amanha\b", t):
        day = today + timedelta(days=2)
    elif re.search(r"\bamanha\b", t):
        day = today + timedelta(days=1)
    elif re.search(r"\bhoje\b", t):
        day = today
    elif match := re.search(r"\b(" + "|".join(WEEKDAY_KEYS) + r")(?:-feira)?\b", t):
        delta = (WEEKDAY_KEYS.index(match[1]) - today.weekday()) % 7
        if delta == 0 and re.search(r"que vem|proxim", t):
            delta = 7
        day = today + timedelta(days=delta)
    elif match := re.search(r"\bdia (\d{1,2})(?:/(\d{1,2}))?\b|\b(\d{1,2})/(\d{1,2})\b", t):
        number, month = int(match[1] or match[3]), match[2] or match[4]
        year, month = today.year, int(month) if month else today.month
        try:
            day = date(year, month, number)
            if day < today:
                day = (
                    date(year + 1, month, number)
                    if match[2] or match[4]
                    else date(year + (month == 12), month % 12 + 1, number)
                )
        except ValueError:
            day = None
    minutes = None
    if match := re.search(r"\b([01]?\d|2[0-3])(?:h([0-5]\d)?|:([0-5]\d)|\s?horas?)(?![\w])", t):
        hour, minute = int(match[1]), int(match[2] or match[3] or 0)
        minutes = hour * 60 + minute
    elif match := re.search(r"\bas ([01]?\d|2[0-3])\b", t):
        minutes = int(match[1]) * 60
    if minutes is not None and minutes < 12 * 60 and re.search(r"da (?:tarde|noite)", t):
        minutes += 12 * 60
    period = None
    if minutes is not None:
        period = next(p for p, (a, b) in PERIODS.items() if a <= minutes < b or p == "noite")
        if minutes < PERIODS["manhã"][0]:
            period = "manhã"
    elif re.search(r"\bmanha\b|\bcedo\b", t):
        period = "manhã"
    elif re.search(r"\btarde\b|depois do almoco", t):
        period = "tarde"
    elif re.search(r"\bnoite\b", t):
        period = "noite"
    return Slot(day, period, clock(minutes) if minutes is not None else None, minutes)


def validate_slot(slot: Slot, hours: StoreHours | None, now: datetime) -> SlotIssue | None:
    if hours is None or slot.day is None:
        return None
    today, now_minutes = now.date(), now.hour * 60 + now.minute
    if slot.day < today:
        return SlotIssue("Essa data já passou. Qual outro dia fica bom pra você?")
    window = hours.window(slot.day)
    spoken = spoken_day(slot.day, now)
    if window is None:
        following = hours.next_opening(
            datetime.combine(slot.day, datetime.max.time(), now.tzinfo)
        )
        return SlotIssue(
            f"{spoken.capitalize()} a loja não abre. "
            f"Pode ser {spoken_day(following.date(), now)}?"
        )
    start, end = window
    if slot.minutes is not None:
        if not start <= slot.minutes < end:
            return SlotIssue(
                f"{spoken.capitalize()} a loja funciona das {clock(start)} às {clock(end)}. "
                "Que horário nesse intervalo fica bom pra você?"
            )
        if slot.day == today and slot.minutes <= now_minutes:
            return SlotIssue("Esse horário de hoje já passou. Que outro horário fica bom pra você?")
        return None
    if slot.period is None:
        return None
    period_start, period_end = PERIODS[slot.period]
    earliest = max(start, now_minutes) if slot.day == today else start
    if max(period_start, earliest) < min(period_end, end):
        return None
    options = [
        p for p, (a, b) in PERIODS.items() if max(a, earliest) < min(b, end)
    ]
    if slot.day == today and not options:
        return SlotIssue(
            f"Hoje a loja já está fechando. Pode ser {spoken_day(today + timedelta(days=1), now)}?"
        )
    suggested = options[0] if options else None
    reason = (
        "esse período de hoje já passou"
        if slot.day == today and period_end <= now_minutes
        else f"a loja abre às {clock(start)}"
        if period_end <= start
        else f"a loja fecha às {clock(end)}"
    )
    lead = spoken.capitalize() if slot.day != today else "Hoje"
    return SlotIssue(
        f"{lead} {reason}. Pode ser {bare_day(slot.day, now)} {PERIOD_PHRASES[suggested]}"
        + (f", a partir das {clock(start)}" if period_end <= start else "")
        + "?",
        suggested,
    )


# --- Turn logic --------------------------------------------------------------------------


def vehicle_phrase(profile) -> str:
    if not profile.interest_model:
        return "os modelos"
    suffix = {"BEV": " elétrico", "REEV": " ultra-híbrido"}.get(profile.powertrain or "", "")
    return f"o {profile.interest_model}{suffix}"


def sentences(text: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p]


RESTART_GREETING = re.compile(
    r"^(?:(?:oi|ola)(?:, [^!]+)?! )?(?:como posso te ajudar(?: hoje)?\?"
    r"|o que voce gostaria de conhecer hoje\?|me conta o que esta buscando desta vez\.)$"
)


def brief(text: str, limit: int = 2) -> str:
    """Keep at most `limit` sentences, keeping the closing question: WhatsApp, not reports."""
    parts = sentences(text)
    if len(parts) <= limit:
        return " ".join(parts)
    if parts[-1].endswith("?"):
        return " ".join([*parts[: limit - 1], parts[-1]])
    return " ".join(parts[:limit])


def clean_graph_text(text: str, profile=None) -> str:
    """Keep the graph's answer, without questions the funnel owns, forbids or already knows."""
    kept = []
    for sentence in sentences(text):
        low = norm(sentence)
        if low in GENERIC or FORBIDDEN.search(low) or is_identity(low):
            continue
        if sentence.endswith("?") and VISIT_QUESTION.search(low):
            continue
        if (
            sentence.endswith("?")
            and profile is not None
            and "display_name" in profile.asked
            and re.search(r"como posso te chamar|prefere (?:ser chamad|que eu te chame)|com quem eu falo", low)
        ):
            continue
        if sentence.endswith("?") and profile is not None and any(
            pattern.search(low) and getattr(profile, key) not in (None, "", [])
            for pattern, key in KNOWN_FACT_QUESTIONS
        ):
            continue
        kept.append(sentence)
    return brief(" ".join(kept))


def is_identity(low: str) -> bool:
    return low in {"ola!", "oi!", "opa!", "bom dia!", "boa tarde!", "boa noite!"} or low.startswith("sou a lia")


def without_identity(text: str) -> str:
    return " ".join(p for p in sentences(text) if not is_identity(norm(p)))


def looks_like_name(raw: str) -> str | None:
    words = raw.strip(" !.,").split()
    if not 1 <= len(words) <= 3 or not all(re.fullmatch(r"[A-Za-zÀ-ÿ'-]{2,30}", w) for w in words):
        return None
    if any(norm(w) in NAME_STOPWORDS for w in words):
        return None
    return " ".join(w[:1].upper() + w[1:] for w in words)


def notification_payload(profile, config: FunnelConfig, now: datetime, owner: str, cid: str):
    key = f"{owner}:{cid}:{profile.visit_date}:{profile.visit_period}:{profile.visit_time}"
    return {
        "idempotency_key": hashlib.sha256(key.encode()).hexdigest(),
        "tipo": "test_drive" if profile.next_step == "test drive" else "visita",
        "modelo": profile.interest_model,
        "versao": profile.powertrain,
        "data": profile.visit_date,
        "periodo": profile.visit_period,
        "horario": profile.visit_time,
        "nome": profile.display_name,
        "uso": profile.use_contexts or ([profile.usage] if profile.usage else []),
        "garagem": profile.has_garage,
        "pagamento": profile.payment_method,
        "troca": {
            "tem_usado": profile.trade_in_interest,
            "modelo": profile.trade_in_model,
            "ano": profile.trade_in_year,
        },
        "prazo_compra": profile.purchase_timeline,
    }


def closing(profile, config: FunnelConfig, now: datetime) -> str:
    when = day_label(date.fromisoformat(profile.visit_date), now)
    when += f" às {profile.visit_time}" if profile.visit_time else f" {PERIOD_PHRASES[profile.visit_period]}"
    model = vehicle_phrase(profile).removeprefix("o ") if profile.interest_model else ""
    what = (
        f"seu test drive{' do ' + model if model else ''}"
        if profile.next_step == "test drive"
        else f"sua visita{' pra ver o ' + model if model else ''}"
    )
    place = f", {config.location}" if config.location else ""
    article = "no" if date.fromisoformat(profile.visit_date).weekday() >= 5 else "na"
    text = f"Fechado! Anotei {what} {article} {when}{place}."
    return text + " O horário ainda precisa ser confirmado pela equipe da loja."


def advance(
    profile,
    before: dict,
    raw: str,
    response_text: str,
    now: datetime,
    config: FunnelConfig,
    *,
    reev_note: tuple[str, str] | None = None,
    bev_note: tuple[str, str] | None = None,
    price_invite: bool = False,
    ending: bool = False,
) -> FunnelOutcome:
    """Apply R1-R13 to the profile after the graph turn and decide the funnel's words."""
    raw = expand_shorthand(raw)
    t = norm(raw).strip(" !.?")
    pending = before.get("pending_question")
    profile.funnel_turn += 1
    outcome = FunnelOutcome()
    acks: list[str] = []

    opening = first_contact(profile, before, t)
    if opening:
        outcome.text, outcome.replace, outcome.opening = opening, True, True
        return outcome

    if IRRITATED.search(t):
        profile.handoff_offer_made = profile.handoff_offer_pending = True
        profile.pending_question = "handoff_offer"
        outcome.text = (
            "Desculpa, você tem razão. "
            "Quer que eu peça pra um vendedor te chamar aqui?"
        )
        outcome.replace = True
        return outcome

    if FRUSTRATED.search(t):
        outcome.text = "Desculpa, me expressei mal. " + context_prompt(profile)
        outcome.replace = True
        return outcome

    # 1. Answers to the funnel's own questions.
    # An invite stays open for a few turns: a clear "bora"/"quero" or a day still accepts it.
    open_invite = (
        profile.visit_interest is None
        and profile.last_invite_turn is not None
        and profile.funnel_turn - profile.last_invite_turn <= 3
    )
    if (
        open_invite
        and pending not in {"visit", "test_drive"}
        and STRONG_YES.fullmatch(t)
    ):
        profile.visit_interest = True
        if profile.visit_invite_kind == "test drive":
            profile.next_step = "test drive"
    if pending in {"visit", "test_drive"} and profile.visit_interest is not False:
        if YES.fullmatch(t) or t.startswith("sim"):
            profile.visit_interest = True
            if pending == "test_drive" or profile.visit_invite_kind == "test drive":
                profile.next_step = "test drive"
        elif NO.fullmatch(t) and not parse_schedule(raw, now).day:
            profile.visit_interest = False
    if pending in {"visit", "test_drive"} and NO.fullmatch(t) and before.get("visit_interest") is not False:
        profile.visit_interest = False
    refused = profile.visit_interest is False and before.get("visit_interest") is not False
    if refused:
        acks.append("Tranquilo! Qualquer coisa, tô por aqui.")
        profile.visit_refusals += 1
        profile.pending_question = None
        profile.next_step = None if profile.next_step in {"visita", "test drive"} else profile.next_step
    if pending == "visit_period_suggestion" and (YES.fullmatch(t) or t.startswith("sim")):
        profile.visit_period = profile.visit_suggested_period
    requested_visit = bool(
        (TEST_DRIVE.search(t) or VISIT_REQUEST.search(t)) and not re.search(r"\bnao\b", t)
    )
    if requested_visit and TEST_DRIVE.search(t):
        profile.visit_interest, profile.next_step = True, "test drive"
    elif requested_visit:
        profile.visit_interest = True
        if profile.next_step not in {"visita", "test drive"}:
            profile.next_step = "visita"

    # 2. Schedule details from any turn once a visit is on the table (R5).
    slot = parse_schedule(raw, now)
    on_table = (
        profile.visit_interest is True
        or pending in {"visit", "test_drive", "visit_preference", "visit_period_suggestion"}
        or open_invite
    )
    if (slot.day or slot.period) and on_table and profile.visit_interest is not False:
        profile.visit_interest = True
        if slot.day and slot.day.isoformat() != profile.visit_date:
            profile.visit_date = slot.day.isoformat()
            profile.visit_period = profile.visit_time = None
        if slot.period:
            profile.visit_period, profile.visit_time = slot.period, slot.time
    if profile.visit_interest is True and profile.next_step not in {"visita", "test drive"}:
        profile.next_step = "visita"

    # 3. Other customer-owned facts.
    name = looks_like_name(raw) if not profile.display_name and profile.name_prompted else None
    lead_name = re.match(
        r"\s*(?:me chamo|meu nome (?:e|é)|sou (?:o|a)|aqui (?:e|é) (?:o|a))?\s*"
        r"([A-Za-zÀ-ÿ]{2,20})\s*[,.!]",
        raw,
        flags=re.IGNORECASE,
    ) or re.match(r"\s*(?:me chamo|meu nome (?:e|é))\s+([A-Za-zÀ-ÿ]{2,20})\b", raw, re.IGNORECASE)
    if (
        not name
        and lead_name
        and not profile.display_name
        and profile.name_prompted
        and norm(lead_name[1]) not in NAME_STOPWORDS
    ):
        name = lead_name[1][:1].upper() + lead_name[1][1:]
        pending = "display_name"
    # Outside the name question, only a capitalized standalone word counts as a name.
    if name and (pending == "display_name" or raw.strip()[:1].isupper() and not slot.day):
        profile.display_name = name
        if profile.pending_question == "display_name":
            profile.pending_question = None
        acks.append(f"Prazer, {name}!")
    trade = TRADE_VEHICLE[0].search(t) or TRADE_VEHICLE[1].fullmatch(t)
    if trade and ("troca" in t or pending in {"trade_in", "trade_in_vehicle"}):
        year = int(trade[2])
        if 1950 <= year <= now.year + 1 and not profile.trade_in_model:
            profile.trade_in_interest = True
            profile.trade_in_model = trade[1].title()
            profile.trade_in_year = year
    fact_question = ""
    decision_moment = False  # a resolved doubt is an interest signal (R3)
    if pending == "home_charging":
        decision_moment = True
        profile.pending_question = None
        if YES.fullmatch(t) or t.startswith(("sim", "tenho")):
            profile.has_garage, profile.charging_access = True, "home"
            acks.append("Boa! Então o elétrico encaixa bem.")
        elif NO.fullmatch(t):
            t = "sem garagem"
    no_garage = bool(NO_GARAGE.search(t))
    if no_garage:
        profile.has_garage = False
        profile.charging_access = profile.charging_access or "none"
    if (no_garage or CHARGING_DOUBT.search(t)) and reev_note and profile.powertrain != "REEV":
        decision_moment = True
        lead = "Sem garagem" if no_garage else "Pra não depender só da tomada"
        if "reev_presented" not in profile.signals:
            profile.signals.append("reev_presented")
            acks.append(
                f"{lead}, vale olhar o ultra-híbrido: "
                "ele tem um motor a combustão para estender a autonomia."
            )
            outcome.sources.append(reev_note[1])
        else:
            acks.append(f"{lead}, o ultra-híbrido é o mais indicado.")
    elif ECONOMY.search(t) and reev_note and bev_note:
        # Ask first, explain the fitting version after; never claims which one is cheaper.
        if profile.has_garage is None and profile.charging_access is None:
            acks.append("Boa pergunta! Pra economia, o que mais pesa é onde você vai carregar.")
            profile.pending_question = "home_charging"
            fact_question = "Você tem onde carregar em casa?"
        else:
            home = profile.has_garage or profile.charging_access == "home"
            note = bev_note if home else reev_note
            acks.append(
                "Como você tem onde carregar em casa, o elétrico encaixa bem."
                if home
                else "Sem recarga em casa, vale olhar o ultra-híbrido: "
                "ele tem um motor a combustão para estender a autonomia."
            )
            outcome.sources.append(note[1])
    elif HYBRID_INQUIRY.search(t) and reev_note and not profile.interest_model and "?" in raw:
        if "reev_presented" in profile.signals:
            acks.append("O ultra-híbrido tem no B10 e no C10.")
        else:
            profile.signals.append("reev_presented")
            acks.append(
                "Tem no B10 e no C10. O ultra-híbrido tem um motor a combustão "
                "para estender a autonomia."
            )
            outcome.sources.append(reev_note[1])

    scheduling_turn = bool(
        requested_visit
        or on_table and (slot.day or slot.period)
        or pending in {"visit", "test_drive", "visit_period_suggestion"}
        and (YES.fullmatch(t) or t.startswith("sim"))
    )
    if (
        profile.visit_interest is True
        and not scheduling_turn
        and profile.visit_booking_status != "confirmation_required"
        and response_text.strip()
    ):
        # Side questions while scheduling keep the graph's answer, never a generic line.
        kept = clean_graph_text(response_text, profile)
        if not kept:
            day = "Que dia fica bom pra você?" if not profile.visit_date else (
                "Qual período fica melhor pra você?"
            )
            outcome.text = (
                f"Esse detalhe eu te mostro melhor na visita. {day}" if "?" in raw else day
            )
            outcome.replace = True
        elif norm(kept) != norm(without_identity(response_text)):
            outcome.text, outcome.replace, outcome.keep_evidence = kept, True, True
        return outcome

    if profile.visit_interest is True and profile.visit_date and profile.visit_period:
        issue = validate_slot(
            Slot(
                date.fromisoformat(profile.visit_date),
                profile.visit_period,
                profile.visit_time,
                None
                if not profile.visit_time
                else int(profile.visit_time.split("h")[0]) * 60
                + int(profile.visit_time.split("h")[1] or 0),
            ),
            config.hours,
            now,
        )
        if issue:
            profile.visit_period = profile.visit_time = None
            profile.visit_suggested_period = issue.suggested_period
            profile.pending_question = (
                "visit_period_suggestion" if issue.suggested_period else "visit_preference"
            )
            if issue.text.startswith(("Hoje a loja já está fechando", "Essa data")) or (
                "não abre" in issue.text
            ):
                profile.visit_date = None
            outcome.text, outcome.replace = issue.text, True
            return outcome
        key = f"{profile.next_step}|{profile.visit_date}|{profile.visit_period}|{profile.visit_time}"
        if profile.visit_closed_key != key:
            profile.visit_closed_key = key
            profile.visit_booking_status = "confirmation_required"
            profile.visit_preference = " / ".join(
                filter(None, [profile.visit_date, profile.visit_period, profile.visit_time])
            )
            profile.next_action = "await_visit_confirmation"
            profile.pending_question = None
            text = closing(profile, config, now)
            # On the very first message the introduction already fills the bubble.
            if (
                not profile.display_name
                and "display_name" not in profile.asked
                and before.get("greeted")
            ):
                profile.asked.append("display_name")
                profile.pending_question = "display_name"
                text += " Qual seu nome, pra eu deixar anotado?"
            outcome.text, outcome.replace = text, True
            outcome.notify = {}
            return outcome
        # Already closed: acknowledge new details without repeating the closing.
        if profile.trade_in_model and profile.trade_in_model != before.get("trade_in_model"):
            acks.append(
                f"Anotei o {profile.trade_in_model} {profile.trade_in_year or ''}".rstrip()
                + " para a avaliação, que é feita presencialmente na loja."
            )
        if profile.pending_question in {"display_name"} and profile.display_name:
            profile.pending_question = None
        kept = clean_graph_text(response_text, profile)
        outcome.keep_evidence = bool(kept) and not acks
        outcome.text = " ".join(filter(None, [*acks, "" if acks else kept])) or (
            "Fica tudo anotado para o vendedor."
        )
        outcome.text = re.sub(r"\s*[^.!?]*\?$", "", outcome.text) or outcome.text
        outcome.replace = True
        return outcome

    # 4. Collect what is missing once the customer wants to come (R7).
    if profile.visit_interest is True:
        if profile.visit_date and not profile.visit_period:
            day = date.fromisoformat(profile.visit_date)
            window = config.hours.window(day) if config.hours else None
            options = [
                p
                for p, (a, b) in PERIODS.items()
                if not window or max(a, window[0]) < min(b, window[1])
            ]
            suggested = "tarde" if "tarde" in options else options[0]
            profile.visit_suggested_period = suggested
            profile.pending_question = "visit_period_suggestion"
            question = (
                f"Fica bom {bare_day(day, now)} {PERIOD_PHRASES[suggested]}, "
                "ou prefere outro período?"
            )
        else:
            profile.pending_question = "visit_preference"
            if "visit_preference" not in profile.asked:
                profile.asked.append("visit_preference")
            question = "Que dia e horário fica bom pra você?"
            if profile.visit_period:
                question = "Qual dia fica melhor pra você?"
        lead = ""
        if before.get("visit_interest") is not True:
            if not (TEST_DRIVE.search(t) or VISIT_REQUEST.search(t)):
                lead = "Ótimo!"
            else:
                lead = "Boa!"
        outcome.text = " ".join(filter(None, [*acks, lead, question]))
        outcome.replace = True
        return outcome

    if (
        not refused and not acks and not price_invite
        # A positive reaction is an invite signal (R3), even after a discovery question.
        and not (POSITIVE.search(t) and not re.search(r"\bnao\b", t))
        and profile.pending_question in {"usage", "charging_context", "trade_in_vehicle"}
        and profile.pending_question != pending
        and response_text.rstrip().endswith("?")
        and norm(without_identity(response_text))
        == norm(clean_graph_text(response_text, profile))
    ):
        return outcome

    # 5. Invite on any interest signal (R3), at most once more after a refusal (R9).
    invite = None
    if price_invite:
        profile.last_invite_turn = profile.funnel_turn
        profile.visit_invites += 1
        profile.visit_invite_kind = "visita"
        profile.pending_question = "visit"
        if profile.visit_interest is False:
            profile.visit_reinvited = True
        return outcome
    can_invite = profile.visit_refusals == 0 or (
        profile.visit_refusals == 1 and not profile.visit_reinvited
    )
    # A good seller invites at the right moment, not every message.
    invited_last_turn = pending in {"visit", "test_drive"} or not invite_gap_ok(profile, 2)
    timeline_hot = profile.purchase_timeline in {"este mês", "até 3 meses"} and before.get(
        "purchase_timeline"
    ) != profile.purchase_timeline
    trade_signal = profile.trade_in_interest is True and before.get("trade_in_interest") is not True
    target = vehicle_phrase(profile)
    negative = bool(re.search(r"\bnao\b", t))
    if can_invite and not invited_last_turn:
        if THINK_LATER.search(t):
            invite = (
                "visita",
                (
                    f"Claro, sem pressa! Se quiser, dá pra ver {target} na loja, "
                    "sem compromisso. Quer que eu anote um dia?"
                ),
            )
            outcome.keep_session_open = True
        elif POSITIVE.search(t) and not negative:
            invite = (
                "visita",
                "Que bom que você gostou! Pessoalmente dá pra sentir o espaço e o acabamento. "
                + invite_line(profile, target),
            )
        elif (
            timeline_hot
            or profile.payment_method and not before.get("payment_method")
            or BUYING.search(t) and not negative
        ):
            invite = (
                "test drive",
                f"Quer fazer um test drive {('do ' + profile.interest_model) if profile.interest_model else ''}"
                .rstrip() + " na loja?",
            )
        elif trade_signal:
            invite = (
                "visita",
                (
                    "Quer passar na loja com ele pra fazer a avaliação e conhecer "
                    f"{target} de perto?"
                ),
            )
        elif LIVE_DOUBT.search(t) and "?" in raw:
            invite = ("visita", f"Isso dá pra sentir melhor ao vivo. Quer ver {target} de perto na loja?")
    if invite:
        if profile.visit_interest is False:
            profile.visit_reinvited = True
            profile.visit_interest = None
        profile.visit_invites += 1
        profile.last_invite_turn = profile.funnel_turn
        profile.visit_invite_kind = invite[0]
        profile.pending_question = "test_drive" if invite[0] == "test drive" else "visit"
        for key in ("visit", "test_drive"):
            if key not in profile.asked:
                profile.asked.append(key)
        body = "" if POSITIVE.search(t) or THINK_LATER.search(t) else clean_graph_text(response_text, profile)
        body = re.sub(r"\s*[^.!?]*\?$", "", body)
        outcome.keep_evidence = bool(body)
        outcome.text = " ".join(filter(None, [*acks, body, invite[1]]))
        outcome.replace = True
        return outcome

    kept = clean_graph_text(response_text, profile)
    if before.get("greeted") and profile.interest_model and RESTART_GREETING.match(
        norm(response_text)
    ):
        # Mid-conversation "oi": re-ask the open question instead of changing the subject.
        name = f", {profile.display_name}" if profile.display_name else ""
        open_question = {
            "home_charging": "Você tem onde carregar em casa?",
            "usage": "Vai usar mais na cidade, na estrada ou nos dois?",
            "visit_preference": "Que dia e horário fica bom pra você?",
            "visit": f"Quer passar na loja pra conhecer {vehicle_phrase(profile)} de perto?",
            "test_drive": f"Quer fazer um test drive {('do ' + profile.interest_model)} na loja?",
            "display_name": "Como você prefere ser chamado?",
        }.get(pending or "")
        if open_question:
            profile.pending_question = pending
        question = (
            open_question
            or next_step_question(profile, invited_last_turn)
            or "Quer ver mais fotos ou prefere tirar alguma dúvida?"
        )
        again = "greeted_again" in profile.asked
        if not again:
            profile.asked.append("greeted_again")
        outcome.text = (
            f"Tô aqui! {question}"
            if again
            else f"Oi{name}! Seguimos com {vehicle_phrase(profile)}. {question}"
        )
        outcome.replace = True
        return outcome
    if profile.usage and not before.get("usage") and not kept and not acks:
        # Usage just captured: a short human reaction and a seller's discovery question.
        acks.append(
            {"urbano": "Boa, mais na cidade!", "viagens": "Boa, pra estrada!"}.get(
                profile.usage, "Anotado!"
            )
        )
        fact_question = fact_question or "O que pesa mais pra você: espaço, conforto ou economia?"
    graph_was_generic = norm(without_identity(response_text)) != norm(kept)
    if not acks and not kept and POSITIVE.search(t) and not re.search(r"\bnao\b", t):
        acks.append("Que bom que você gostou!")
    if acks:
        question = ""
        if refused:
            kept = ""
        elif fact_question:
            question, kept = fact_question, ""
        elif "?" in kept:
            pass  # the graph already asks something; one question per turn
        elif not profile.usage and "usage" not in profile.asked and not outcome.sources:
            profile.asked.append("usage")
            profile.pending_question = "usage"
            question = "Vai usar mais na cidade, na estrada ou nos dois?"
        elif not profile.interest_model and "model" not in profile.asked:
            profile.asked.append("model")
            question = "Você está olhando mais o B10 ou o C10?"
        keep = kept
        outcome.keep_evidence = bool(keep)
        outcome.text = " ".join(filter(None, [*acks, keep, question]))
        outcome.replace = True
    elif graph_was_generic:
        outcome.text = kept or None
        outcome.replace = outcome.keep_evidence = bool(kept)
    final = outcome.text if outcome.replace else kept
    if not refused and not ending and "?" not in (final or ""):
        question = (
            reask_open_question(profile, pending)
            or next_step_question(profile, invited_last_turn, signal=decision_moment and can_invite)
            or context_prompt(profile, photos_sent="fotos" in norm(final or ""))
        )
        if question:
            if not outcome.replace:
                outcome.keep_evidence = bool(kept)
            outcome.text, outcome.replace = f"{final or ''} {question}".strip(), True
    return outcome


INVITE_LINES = [
    "Quer passar na loja pra conhecer {target} de perto?",
    "Que tal ver {target} ao vivo na loja?",
    "Bora marcar pra você ver {target} na loja?",
    "Quer que eu anote uma visita na loja pra você ver {target}?",
]


def invite_gap_ok(profile, gap: int) -> bool:
    last = profile.last_invite_turn
    return last is None or profile.funnel_turn - last >= gap


def invite_line(profile, target: str) -> str:
    """Rotate the wording so a repeated invite never reads as a copy of the last one."""
    used = sum(1 for key in profile.asked if key.startswith("invite_line:"))
    profile.asked.append(f"invite_line:{used}")
    return INVITE_LINES[used % len(INVITE_LINES)].format(target=target)


OPEN_QUESTIONS = {
    # Re-asked with different words: a repeated line is what reads as a bot.
    "usage": ("E no dia a dia, você roda mais na cidade ou pega estrada?", "usage"),
    "home_charging": ("E aí, tem onde carregar em casa?", "has_garage"),
    # The name is not re-asked mid-conversation; the closing asks for it once.
}


def reask_open_question(profile, pending: str | None) -> str:
    """An unanswered question stays the next step (once) before the funnel moves on."""
    entry = OPEN_QUESTIONS.get(pending or "")
    if not entry or getattr(profile, entry[1]) not in (None, "", []) or profile.use_contexts and (
        pending == "usage"
    ):
        return ""
    marker = f"reask:{pending}"
    if marker in profile.asked:
        return ""
    profile.asked.append(marker)
    profile.pending_question = pending
    return entry[0]


GREETING_ONLY = re.compile(
    r"(?:(?:oi+|ola|opa|e ai|eai|salve|hey)[ ,!]*)?"
    r"(?:(?P<period>bom dia|boa tarde|boa noite)[ ,!]*)?"
    r"(?:(?:lia|leapmotor)[ ,!]*)?"
    r"(?P<how>tudo (?:bem|bom|certo|joia|tranquilo)|td bem|como vai(?: voce)?)?[ ?!]*"
)


def first_contact(profile, before: dict, t: str) -> str:
    """Open like a person on WhatsApp: mirror the greeting, one easy question."""
    match = GREETING_ONLY.fullmatch(t)
    if before.get("greeted") or not t or not match:
        return ""  # later greetings keep the thread (see RESTART_GREETING)
    salutation = (match["period"] or "oi").capitalize()
    profile.greeted = True
    if profile.display_name:  # returning customer
        follow = (
            f"Continua de olho no {profile.interest_model}?"
            if profile.interest_model
            else "Tá procurando carro novo?"
        )
        return f"{salutation}, {profile.display_name}! Que bom falar com você de novo 😊 {follow}"
    profile.name_prompted = True
    profile.pending_question = "display_name"
    if "display_name" not in profile.asked:
        profile.asked.append("display_name")
    if match["how"]:
        return f"{salutation}! Tudo ótimo por aqui 😊 Aqui é a Lia, da Leapmotor. Com quem eu falo?"
    return f"{salutation}! Tudo bem? Aqui é a Lia, da Leapmotor 😊 Com quem eu falo?"


def context_prompt(profile, photos_sent: bool = False) -> str:
    """Fallback that keeps the car in focus instead of a generic 'what do you want to know'."""
    if not profile.interest_model:
        return "Você está olhando mais o B10 ou o C10?"
    used = sum(1 for key in profile.asked if key.startswith("context_prompt:"))
    if photos_sent and "fotos" in CONTEXT_PROMPTS[used % len(CONTEXT_PROMPTS)]:
        used += 1  # never offer more photos in the message that just sent them
    profile.asked.append(f"context_prompt:{used}")
    # The last question asked is the one a short "legal"/"sim" answers, not an older invite.
    profile.pending_question = None
    model = profile.interest_model
    return CONTEXT_PROMPTS[used % len(CONTEXT_PROMPTS)].format(
        of=f"do {model}", in_car=f"no {model}"
    )


def next_step_question(profile, invited_last_turn: bool, *, signal: bool = False) -> str:
    """Model -> usage -> one unprompted invite; afterwards only interest signals invite."""
    if not profile.interest_model and "model" not in profile.asked:
        profile.asked.append("model")
        return "Você está olhando mais o B10 ou o C10?"
    if not (profile.usage or profile.use_contexts) and "usage" not in profile.asked:
        profile.asked.append("usage")
        profile.pending_question = "usage"
        return "Vai usar mais na cidade, na estrada ou nos dois?"
    if (
        profile.interest_model
        and profile.visit_interest is None
        and (profile.visit_invites == 0 and profile.visit_refusals == 0 or signal)
        and not invited_last_turn
        and invite_gap_ok(profile, 2 if signal else 3)
        # Unprompted, the first invite waits for a few exchanges: help first, then invite.
        and (signal or profile.funnel_turn >= 5)
    ):
        profile.last_invite_turn = profile.funnel_turn
        profile.visit_invites += 1
        profile.visit_invite_kind = "visita"
        profile.pending_question = "visit"
        for key in ("visit", "test_drive"):
            if key not in profile.asked:
                profile.asked.append(key)
        return invite_line(profile, vehicle_phrase(profile))
    return ""
