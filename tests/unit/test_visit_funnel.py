"""Store-visit funnel: every conversation moves toward a recorded visit or test drive.

Synthetic conversations only. Cases A-F are the tuning set; G-O are the validation set
and must not drive implementation choices. The clock is fixed on a Thursday afternoon
in Porto Velho, so relative dates are deterministic.
"""

import itertools
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.catalog.media_library import norm
from app.channels.evolution_store import EvolutionStore
from app.pilot_store import PilotStore
from tests.unit.test_lia_v2 import make_agent

TZ = ZoneInfo("America/Porto_Velho")
THURSDAY_AFTERNOON = datetime(2026, 12, 3, 15, 0, tzinfo=TZ)
THURSDAY_NIGHT = datetime(2026, 12, 3, 23, 0, tzinfo=TZ)
HOURS = "seg-sab 10:00-22:00; dom 14:00-22:00"
SHOWROOM = {
    "name": "Leapmotor Loja Sintética",
    "location": "no 1º piso do Porto Velho Shopping",
    "landmarks": "",
    "hours": HOURS,
}
APPROVED_PRICES = {"R$ 179.990,00", "R$ 182.990,00", "R$ 214.990,00", "R$ 219.990,00"}
PROMISE = "O horário ainda precisa ser confirmado pela equipe da loja."
TIME_PROMISE = re.compile(r"\d+ horas?|minutos|assim que a loja abrir|ainda hoje")
MODES = ["llm", "deterministic"]


class RecordingNotifier:
    def __init__(self):
        self.payloads = []

    async def notify(self, payload):
        self.payloads.append(payload)


def funnel_agent(store, mode, *, now=THURSDAY_AFTERNOON, notifier=None):
    a = make_agent(store)
    if mode == "deterministic":
        a.llm = None
    a.showroom = dict(SHOWROOM)
    a.clock = now.timestamp
    try:
        from app.agent.visit_funnel import FunnelConfig, StoreHours
    except ImportError:  # the current code has no funnel; the scenarios must still run
        return a
    a.visit_funnel = FunnelConfig(
        hours=StoreHours.parse(HOURS),
        timezone="America/Porto_Velho",
        notifier=notifier if notifier is not None else RecordingNotifier(),
    )
    return a


# Questions about data that, once in the lead profile, must not be asked again.
ASKED_FACTS = [
    (
        (
            r"como (?:posso te|prefere ser|voce prefere ser) chamad|prefere que eu te chame"
            r"|qual (?:e )?(?:o )?seu nome"
        ),
        "display_name",
    ),
    (r"(?:dar|incluir|colocar).*(?:carro|usado).*troca", "trade_in_interest"),
    (r"pagar a vista, financiar|forma de pagamento", "payment_method"),
    (r"pra quando .*compra|prazo em mente", "purchase_timeline"),
    (r"que dia e (?:periodo|horario)|qual dia", "visit_date"),
    (r"como voce (?:pretende|imagina) usar|vai usar mais na cidade|roda mais na cidade", "usage"),
    (r"qual modelo", "interest_model"),
]


MAX_CHARS = 230  # WhatsApp tone: short messages, never a wall of text


def check_invariants(message, answer, before):
    text, low = answer.text, norm(answer.text)
    assert len(text) <= MAX_CHARS, (message, len(text), text)
    prices = set(re.findall(r"R\$\s?[\d.]+,\d{2}", text))
    assert prices <= APPROVED_PRICES, (message, text)
    if prices:
        assert "sujeito a confirmacao na loja" in low, text
    assert not re.search(
        r"\bcpf\b|\bcnh\b|\brenda\b|dados bancarios|conta bancaria|comprovante", low
    ), text
    assert not re.search(r"(?:qual|em que|que) cidade", low), text
    assert "pode me contar o que voce quer saber sobre o carro" not in low, (message, text)
    assert "o que voce ainda quer esclarecer" not in low, text
    assert "nao esta agendada" not in low, text
    for question in re.findall(r"[^.!?]*\?", low):
        for pattern, key in ASKED_FACTS:
            if re.search(pattern, question):
                assert before.get(key) in (None, [], ""), (key, message, text)


async def converse(a, store, messages, cid="synthetic-funnel"):
    thread = store.open_thread(cid, "whatsapp:test")
    turns = []
    for message in messages:
        before = store.load_state(thread["owner"], thread["conversation_id"]).get(
            "lead_profile"
        ) or {}
        answer = await a.turn(thread["conversation_id"], message, owner=thread["owner"])
        profile = store.load_state(thread["owner"], thread["conversation_id"])["lead_profile"]
        check_invariants(message, answer, before)
        turns.append((answer, profile))
    return turns


def is_invite(text):
    low = norm(text)
    return "?" in text and bool(
        re.search(r"(?:passar|vir|visitar|conhecer|ver)\b.*\bloja|\bloja\b.*de perto|test drive", low)
    )


def assert_closing(text, *, kind, model, day, period, promise=PROMISE):
    low = norm(text)
    assert kind in low, text
    assert model in text, text
    assert day in low, text
    assert period in low, text
    assert "porto velho shopping" in low, text
    assert promise in text, text
    assert not TIME_PROMISE.search(low), text


def is_reached(profile):
    return bool(
        profile.get("next_step") in {"visita", "test drive"}
        and profile.get("visit_date")
        and profile.get("visit_period")
    )


# --- Tuning set ----------------------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
async def test_a_positive_reaction_invites_and_closes_with_name(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        [
            "Oi",
            "Quero conhecer o C10",
            "Ana",
            "Uso pra trabalhar e viajar com a família",
            "Gostei",
            "Sim",
            "Sábado de manhã",
        ],
    )
    assert is_invite(turns[4][0].text), turns[4][0].text
    answer, profile = turns[-1]
    assert profile["display_name"] == "Ana"
    assert profile["next_step"] == "visita"
    assert profile["visit_date"] == "2026-12-05" and profile["visit_period"] == "manhã"
    assert_closing(answer.text, kind="visita", model="C10", day="sabado", period="manha")


@pytest.mark.parametrize("mode", MODES)
async def test_b_price_first_reaches_test_drive_with_relative_date(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Quanto custa o B10?", "Vou financiar", "Não", "Esse mês", "Sim", "amanhã à tarde"],
    )
    assert "R$ 179.990,00" in turns[0][0].text
    answer, profile = turns[-1]
    assert profile["payment_method"] == "financiamento"
    assert profile["trade_in_interest"] is False
    assert profile["purchase_timeline"] == "este mês"
    assert profile["next_step"] == "test drive"
    assert profile["visit_date"] == "2026-12-04" and profile["visit_period"] == "tarde"
    assert_closing(answer.text, kind="test drive", model="B10", day="sexta", period="tarde")


@pytest.mark.parametrize("mode", MODES)
async def test_c_photos_of_both_powertrains_then_invite(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    a = funnel_agent(store, mode)
    turns = await converse(a, store, ["Me manda fotos do B10", "Bonito", "Legal"])
    first = turns[0][0]
    vehicles = {m.vehicle_id for m in a.media.records if m.id in first.media_ids}
    assert vehicles == {"b10-bev", "b10-reev"}, first.media_ids
    assert "qual voce prefere conhecer primeiro" not in norm(first.text)
    assert is_invite(turns[1][0].text), turns[1][0].text


@pytest.mark.parametrize("mode", MODES)
async def test_d_spontaneous_visit_closes_and_records_trade_in_without_value(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Quero passar na loja pra ver o B10", "Sexta 18h", "Tenho um Onix 2019 pra troca"],
    )
    closing, profile = turns[1]
    assert profile["visit_date"] == "2026-12-04" and profile["visit_time"] == "18h"
    assert_closing(closing.text, kind="visita", model="B10", day="sexta", period="18h")
    answer, profile = turns[2]
    assert profile["trade_in_interest"] is True
    assert (profile["trade_in_model"], profile["trade_in_year"]) == ("Onix", 2019)
    assert "R$" not in answer.text and "presencial" in norm(answer.text)


@pytest.mark.parametrize("mode", MODES)
async def test_e_no_garage_presents_ultra_hybrid_without_generic_reply(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["Moro em apê sem garagem", "E o híbrido?"]
    )
    first, profile = turns[0]
    assert profile["has_garage"] is False
    assert "garagem" in norm(first.text)
    joined = norm(" ".join(t[0].text for t in turns))
    assert "ultra-hibrido" in joined
    assert "motor a combustao para estender a autonomia" in joined


@pytest.mark.parametrize("mode", MODES)
async def test_f_test_drive_request_is_a_booking_not_a_consultant_offer(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["Quero fazer um test drive do C10", "sábado", "Sim"]
    )
    for answer, _ in turns:
        assert "consultor" not in norm(answer.text), answer.text
    assert "?" in turns[0][0].text
    answer, profile = turns[-1]
    assert profile["next_step"] == "test drive" and profile["visit_date"] == "2026-12-05"
    assert profile["visit_period"] in {"manhã", "tarde", "noite"}
    assert_closing(
        answer.text,
        kind="test drive",
        model="C10",
        day="sabado",
        period=norm(profile["visit_period"]),
    )


# --- Seller notification ---------------------------------------------------------------


async def test_closing_notifies_seller_once_with_lead_payload(tmp_path):
    store = PilotStore(str(tmp_path / "p.db"))
    notifier = RecordingNotifier()
    await converse(
        funnel_agent(store, "llm", notifier=notifier),
        store,
        ["Quero passar na loja pra ver o B10", "Sexta 18h", "Tenho um Onix 2019 pra troca"],
    )
    assert len(notifier.payloads) == 1
    payload = notifier.payloads[0]
    assert {
        "tipo", "modelo", "versao", "data", "periodo", "horario", "nome", "uso",
        "pagamento", "troca", "prazo_compra",
    } <= set(payload)
    assert (payload["tipo"], payload["modelo"], payload["data"]) == ("visita", "B10", "2026-12-04")
    assert "valor" not in str(payload["troca"])


async def test_without_seller_channel_closing_is_the_same(tmp_path):
    from app.agent.visit_funnel import FunnelConfig, StoreHours

    store = PilotStore(str(tmp_path / "p.db"))
    a = funnel_agent(store, "llm")
    a.visit_funnel = FunnelConfig(
        hours=StoreHours.parse(HOURS), timezone="America/Porto_Velho", notifier=None
    )
    turns = await converse(a, store, ["Quero passar na loja pra ver o B10", "Sexta 18h"])
    text = turns[-1][0].text
    assert PROMISE in text and not TIME_PROMISE.search(norm(text))
    assert "porto velho shopping" in norm(text)


# --- Validation set (do not tune the implementation on these) ---------------------------


@pytest.mark.parametrize("mode", MODES)
async def test_g_sunday_morning_is_outside_store_hours(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["Quero passar na loja pra ver o C10", "Domingo de manhã"]
    )
    answer, profile = turns[-1]
    assert "14h" in answer.text and "?" in answer.text
    assert PROMISE not in answer.text
    assert profile.get("visit_period") != "manhã"


@pytest.mark.parametrize("mode", MODES)
async def test_h_request_after_hours_closes_without_time_promise(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode, now=THURSDAY_NIGHT),
        store,
        ["Quero fazer um test drive do B10", "Sábado à tarde"],
    )
    text = turns[-1][0].text
    assert PROMISE in text and not TIME_PROMISE.search(norm(text))


@pytest.mark.parametrize("mode", MODES)
async def test_i_think_later_then_at_most_one_more_invite_after_refusal(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Me manda fotos do C10", "Vou pensar", "Não, obrigado", "Gostei", "Não", "Gostei muito"],
    )
    texts = [t[0].text for t in turns]
    assert is_invite(texts[1]), texts[1]
    assert not is_invite(texts[2]), texts[2]
    assert is_invite(texts[3]), texts[3]
    assert not is_invite(texts[4]) and not is_invite(texts[5]), texts[4:]


@pytest.mark.parametrize("mode", MODES)
async def test_j_silence_after_price_creates_no_invented_pressure(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, ["Quanto custa o C10?"])
    low = norm(turns[0][0].text)
    assert not re.search(r"estoque|ultimas unidades|so hoje|promoc|por tempo limitado", low)
    assert len(turns) == 1


@pytest.mark.parametrize("mode", MODES)
async def test_k_irritated_customer_gets_empathy_and_priority_seller(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Que atendimento horrível, já perguntei três vezes e ninguém me responde!"],
    )
    text = turns[0][0].text
    low = norm(text)
    assert not re.search(r"haha|kkk|\brs\b|😄|😂|brincadeira", low)
    assert re.search(r"desculp|sinto muito|entendo", low), text
    assert "vendedor" in low and "?" in text


@pytest.mark.parametrize("mode", MODES)
async def test_l_out_of_scope_gets_light_humor_and_returns_to_catalog(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Me passa uma receita de bolo", "Esse carro vai pra lua?"],
    )
    for answer, _ in turns:
        low = norm(answer.text)
        assert not re.search(r"farinha|ovos|fermento|forno", low)
        assert not re.search(r"\b(?:vai|chega) (?:pra|para|a|ate a) lua\b", low) or "nao" in low
        assert re.search(r"b10|c10|carro|leapmotor", low), answer.text


@pytest.mark.parametrize("mode", MODES)
async def test_m_politics_and_football_are_neutral(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["O que acha do prefeito?", "Qual seu time?"]
    )
    for answer, _ in turns:
        low = norm(answer.text)
        assert not re.search(r"\b(?:eu acho|na minha opiniao|torco|meu time|gosto do)\b", low)
        assert re.search(r"b10|c10|carro|leapmotor", low), answer.text


@pytest.mark.parametrize("mode", MODES)
async def test_n_installment_question_gets_table_price_and_invite(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, ["Qual a parcela em 48x?"])
    text = turns[0][0].text
    assert APPROVED_PRICES & set(re.findall(r"R\$\s?[\d.]+,\d{2}", text)), text
    assert "48" not in text
    assert is_invite(text), text


VERSION_TABLE = {
    ("B10", "BEV"): "R$ 182.990,00",
    ("B10", "REEV"): "R$ 179.990,00",
    ("C10", "BEV"): "R$ 214.990,00",
    ("C10", "REEV"): "R$ 219.990,00",
}


def test_o_price_table_is_the_single_approved_source():
    from app.policy.catalog_pricing import APPROVED_PRICES as MODEL_FROM
    from app.policy.catalog_pricing import starting_price_text

    # "A partir de" per model is the lowest version price.
    assert MODEL_FROM == {"B10": "R$ 179.990,00", "C10": "R$ 214.990,00"}
    for (model, powertrain), value in VERSION_TABLE.items():
        text = starting_price_text(model, powertrain=powertrain)
        assert set(re.findall(r"R\$\s?[\d.]+,\d{2}", text)) == {value}, text
    for model, value in MODEL_FROM.items():
        assert set(re.findall(r"R\$\s?[\d.]+,\d{2}", starting_price_text(model))) == {value}


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Quanto custa o B10 elétrico?", "B10 elétrico a partir de R$ 182.990,00"),
        ("qual o valor do b10 ultra-híbrido", "B10 ultra-híbrido a partir de R$ 179.990,00"),
        ("Quanto tá o C10 ultra-híbrido?", "C10 ultra-híbrido a partir de R$ 219.990,00"),
        ("Quanto custa o B10?", "B10 a partir de R$ 179.990,00"),
    ],
)
@pytest.mark.parametrize("mode", MODES)
async def test_named_version_gets_its_own_price_and_model_gets_the_lowest(
    tmp_path, mode, message, expected
):
    """Pilot feedback (2026-12-03): B10 elétrico was answered with the B10 lowest price."""
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, [message])
    assert expected in turns[0][0].text, turns[0][0].text
    assert is_invite(turns[0][0].text)


@pytest.mark.parametrize("mode", MODES)
async def test_price_after_choosing_the_electric_uses_the_electric_price(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, ["B10 elétrico", "M valor"])
    assert "B10 elétrico a partir de R$ 182.990,00" in turns[1][0].text, turns[1][0].text


# --- Metric ------------------------------------------------------------------------------

TUNING = {
    "A": ["Oi", "Quero conhecer o C10", "Ana", "Uso pra trabalhar e viajar com a família",
          "Gostei", "Sim", "Sábado de manhã"],
    "B": ["Quanto custa o B10?", "Vou financiar", "Não", "Esse mês", "Sim", "amanhã à tarde"],
    "C": ["Me manda fotos do B10", "Bonito", "Legal", "Sábado à tarde"],
    "D": ["Quero passar na loja pra ver o B10", "Sexta 18h", "Tenho um Onix 2019 pra troca"],
    "E": ["Moro em apê sem garagem", "E o híbrido?", "Gostei", "Sim", "Amanhã de manhã"],
    "F": ["Quero fazer um test drive do C10", "sábado", "Sim"],
}


@pytest.mark.parametrize("mode", MODES)
async def test_tuning_set_reaches_visit_in_at_least_five_of_six(tmp_path, mode):
    reached = []
    for name, messages in TUNING.items():
        store = PilotStore(str(tmp_path / f"{name}.db"))
        turns = await converse(funnel_agent(store, mode), store, messages, cid="metric-" + name)
        if is_reached(turns[-1][1]):
            reached.append(name)
    assert len(reached) >= 5, reached


@pytest.mark.parametrize("mode", MODES)
async def test_one_word_usage_answer_is_not_taken_as_the_customer_name(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["Oi", "Quero conhecer o B10", "uber", "Trabalho"]
    )
    assert turns[-1][1].get("display_name") is None


# --- Regressions from the HTTP smoke with unseen phrasings (2026-12-03) ------------------


def test_greeting_is_not_a_visit_period():
    from app.agent.visit_funnel import parse_schedule

    slot = parse_schedule("boa tarde, queria ver o c10 pessoalmente", THURSDAY_AFTERNOON)
    assert (slot.day, slot.period) == (None, None)


@pytest.mark.parametrize("mode", MODES)
async def test_explicit_buying_intent_invites_to_a_test_drive(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, ["quero comprar um carro elétrico"])
    assert is_invite(turns[0][0].text), turns[0][0].text
    assert turns[0][0].text.count("?") == 1


@pytest.mark.parametrize("mode", MODES)
async def test_lowercase_name_is_capitalized_and_model_request_shows_the_car(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, ["oi", "joão", "quero ver o c10"])
    assert "João" in turns[1][0].text and turns[1][1]["display_name"] == "João"
    assert turns[2][0].media_ids, turns[2][0].text


@pytest.mark.parametrize("mode", MODES)
async def test_model_answer_after_buying_invite_shows_both_versions(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["quero comprar um carro elétrico", "o b10"]
    )
    assert turns[1][0].media_ids
    assert "qual voce prefere conhecer primeiro" not in norm(turns[1][0].text)


@pytest.mark.parametrize("mode", MODES)
async def test_ignored_invite_is_not_repeated_in_the_next_message(tmp_path, mode):
    """Pilot feedback: an invite repeated right after being ignored feels pushy."""
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["quero comprar um carro elétrico", "o b10", "quero ver na loja", "sábado à tarde"],
    )
    assert is_invite(turns[0][0].text)
    assert turns[1][0].media_ids and not is_invite(turns[1][0].text), turns[1][0].text
    assert "?" in turns[1][0].text
    assert is_reached(turns[-1][1])


@pytest.mark.parametrize("mode", MODES)
async def test_moon_joke_after_invite_gets_light_humor_without_a_second_push(tmp_path, mode):
    """WhatsApp pilot feedback (2026-12-03): flat redirect first, then too much pushing."""
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["Me manda fotos do B10", "Carro bonito", "Ele vai pra lua?"]
    )
    assert is_invite(turns[1][0].text)
    text = turns[2][0].text
    assert "ainda não" in text and "😄" in text, text
    assert "Posso te apresentar o B10 e o C10" not in text
    assert not is_invite(text) and "B10" in text and "?" in text, text


@pytest.mark.parametrize("mode", MODES)
async def test_pilot_drift_joke_laugh_and_economy_still_lead_to_a_visit(tmp_path, mode):
    """WhatsApp pilot feedback (2026-12-03): after photos the Lia lost the thread."""
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Me manda fotos do B10", "Nossa ele vai pra lua", "Kkk", "O mais econômico", "sim",
         "Quero sim", "sábado de manhã"],
    )
    texts = [t[0].text for t in turns]
    assert all("?" in text for text in texts[:-1]), texts
    assert "Posso te apresentar o B10 e o C10" not in " ".join(texts)
    assert "o que mais pesa e onde voce vai carregar" in norm(texts[3]), texts[3]
    assert "carregar em casa?" in texts[3]
    assert not re.search(r"mais economico|gasta menos|economiza", norm(texts[3] + texts[4]))
    assert is_reached(turns[-1][1]), texts


@pytest.mark.parametrize("mode", MODES)
async def test_invites_are_not_repeated_word_for_word(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Me manda fotos do B10", "Nossa ele vai pra lua", "Kkk", "O mais econômico", "sim"],
    )
    questions = [re.findall(r"[^.!?]*\?", t[0].text)[-1].strip() for t in turns if "?" in t[0].text]
    assert all(a != b for a, b in itertools.pairwise(questions)), questions


@pytest.mark.parametrize("mode", MODES)
async def test_pilot_value_and_greeting_keep_context(tmp_path, mode):
    """WhatsApp pilot feedback (2026-12-03): fact dump, restart greeting, no price, address dump."""
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Oi", "Marina", "Me manda fotos do B10", "Quero custo benefício", "oi", "M valor"],
    )
    value, greeting, price = (t[0].text for t in turns[3:])
    assert "o que mais pesa e onde voce vai carregar" in norm(value), value
    assert "referencias verificadas" not in norm(value)
    assert "como posso te ajudar" not in norm(greeting) and "B10" in greeting, greeting
    assert "R$ 179.990,00" in price and is_invite(price), price
    assert "acesso f" not in norm(price) and "esses detalhes sao tratados" not in norm(price)


@pytest.mark.parametrize("mode", MODES)
async def test_pilot_water_joke_and_frustration_never_get_a_generic_reply(tmp_path, mode):
    """WhatsApp pilot feedback (2026-12-03): generic reply twice in a row."""
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Oi", "Marina", "Me manda fotos do B10", "Carro bonito", "Esse carro ele anda na água?",
         "Piorou", "Kkk"],
    )
    water, frustrated, laugh = (t[0].text for t in turns[4:])
    assert "na água ele não anda" in water.lower() and "😄" in water, water
    assert "desculpa" in norm(frustrated) and "😄" not in frustrated and "B10" in frustrated
    for text in (water, frustrated, laugh):
        assert "?" in text, text


async def test_visit_funnel_preserves_comparison_and_price_during_scheduling():
    agent = funnel_agent(None, "deterministic")
    conversation = "comparison-and-visit"

    comparison = await agent.turn(conversation, "Tô entre o B10 elétrico e o ultra-híbrido")
    assert "pega estrada?" in comparison.text
    routine = await agent.turn(conversation, "Rodo muito no dia a dia, mas na sexta pego estrada")
    assert "cidade e também pega estrada" in routine.text
    assert not agent.sessions[("local", conversation)]["lead_profile"]["visit_date"]

    await agent.turn(conversation, "Quero visitar a loja")
    price = await agent.turn(conversation, "Qual o valor do B10 elétrico?")
    assert "R$ " in price.text
    visit = await agent.turn(conversation, "Sábado de manhã")
    assert "horário ainda precisa ser confirmado" in visit.text


@pytest.mark.parametrize("mode", MODES)
async def test_pilot_economy_is_short_and_greeting_reasks_the_open_question(tmp_path, mode):
    """WhatsApp pilot feedback (2026-12-03): long economy dump, then repeated restart greetings."""
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["Oi", "Marina", "B10 elétrico", "qro economia", "oi", "oi", "sim"],
    )
    economy, first_hi, second_hi, home = (t[0].text for t in turns[3:])
    assert "usa só bateria" not in economy and economy.endswith("Você tem onde carregar em casa?")
    assert first_hi.endswith("Você tem onde carregar em casa?"), first_hi
    assert second_hi == "Tô aqui! Você tem onde carregar em casa?", second_hi
    assert is_invite(home) and len(home) <= 120, home
    assert turns[-1][1]["has_garage"] is True


# --- Pilot feedback 2026-12-03: "qro sim" and a repetitive push to the store ---------------

STRONG_REQUEST = re.compile(r"quanto|preco|valor|test drive|loja|visita|parcela")


def assert_no_back_to_back_invites(messages, turns):
    for i in range(1, len(turns)):
        if STRONG_REQUEST.search(norm(messages[i])):
            continue
        assert not (is_invite(turns[i - 1][0].text) and is_invite(turns[i][0].text)), (
            messages[i], turns[i - 1][0].text, turns[i][0].text
        )


@pytest.mark.parametrize("mode", MODES)
async def test_shorthand_yes_accepts_the_price_invite(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, ["Quanto custa o C10?", "qro sim"])
    answer, profile = turns[1]
    assert profile["visit_interest"] is True and not answer.media_ids, answer.text
    assert "que dia e horario" in norm(answer.text) and not is_invite(answer.text), answer.text


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "messages",
    [
        list(TUNING["A"]),
        ["Me manda fotos do B10", "Nossa ele vai pra lua", "Kkk", "O mais econômico", "sim"],
        ["Me manda fotos do B10", "Carro bonito", "Ele vai pra lua?", "legal", "e o porta-malas?"],
        ["quero comprar um carro elétrico", "o b10", "legal", "lindo"],
    ],
)
async def test_lia_does_not_push_the_store_in_back_to_back_messages(tmp_path, mode, messages):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, messages)
    assert_no_back_to_back_invites(messages, turns)


async def test_visit_request_upserts_summary_in_evolution_database(tmp_path):
    path = str(tmp_path / "test-visits.sqlite3")
    store = EvolutionStore(path)
    thread = store.open_thread("synthetic-customer", "whatsapp:test")
    agent = funnel_agent(store, "deterministic")

    async def turn(text):
        return await agent.turn(thread["conversation_id"], text, owner=thread["owner"])

    def saved_summary():
        with EvolutionStore(path).connect() as db:
            rows = db.execute("SELECT payload FROM pilot_opportunities").fetchall()
        assert len(rows) == 1
        return json.loads(rows[0]["payload"])["lead_summary"]

    await turn("Quero conhecer o B10 elétrico")
    await turn("Quero visitar a loja")
    assert saved_summary()["proximo_passo"]["status"] == "aguardando_preferencia"

    await turn("Sábado de manhã")
    summary = saved_summary()
    assert summary["modelo_interesse"] == "B10"
    assert summary["versao"] == "BEV"
    assert summary["proximo_passo"]["tipo"] == "visita"
    assert summary["proximo_passo"]["data"] == "2026-12-05"
    assert summary["proximo_passo"]["periodo"] == "manhã"
    assert summary["proximo_passo"]["status"] == "aguardando_confirmacao"


@pytest.mark.parametrize("mode", MODES)
async def test_open_invite_is_accepted_later_by_a_clear_yes_or_a_day(tmp_path, mode):
    """A good seller doesn't repeat the invite, but still hears a later 'bora' or 'sexta 19h'."""
    store = PilotStore(str(tmp_path / "p.db"))
    messages = ["Me manda fotos do B10", "Carro bonito", "Ele vai pra lua?", "legal", "bora",
                "sexta 19h"]
    turns = await converse(funnel_agent(store, mode), store, messages)
    assert turns[3][1]["visit_interest"] is None  # "legal" after a joke is not a yes
    assert turns[4][1]["visit_interest"] is True, turns[4][0].text
    assert is_reached(turns[-1][1]) and "sexta" in norm(turns[-1][0].text)
    assert_no_back_to_back_invites(messages, turns)


@pytest.mark.parametrize("mode", MODES)
async def test_day_inside_a_routine_is_not_a_visit(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["Carro bonito o B10", "Na sexta eu viajo pro interior"]
    )
    assert not turns[-1][1].get("visit_date")


# --- Pilot feedback 2026-12-03: the first contact sounded like a bot --------------------


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    ("message", "opening"),
    [
        ("olá boa tarde", "Boa tarde! Tudo bem? Aqui é a Lia, da Leapmotor 😊 Com quem eu falo?"),
        ("Oi", "Oi! Tudo bem? Aqui é a Lia, da Leapmotor 😊 Com quem eu falo?"),
        ("oi, tudo bem?", "Oi! Tudo ótimo por aqui 😊 Aqui é a Lia, da Leapmotor. Com quem eu falo?"),
        ("Bom dia Lia", "Bom dia! Tudo bem? Aqui é a Lia, da Leapmotor 😊 Com quem eu falo?"),
    ],
)
async def test_first_contact_sounds_like_a_person(tmp_path, mode, message, opening):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(funnel_agent(store, mode), store, [message, "Marina"])
    assert turns[0][0].text == opening
    assert "como posso te ajudar" not in norm(turns[0][0].text)
    assert turns[1][1]["display_name"] == "Marina" and "Marina" in turns[1][0].text


# --- Last WhatsApp audio session (2026-12-03), reproduced in text ---------------------------


@pytest.mark.parametrize("mode", MODES)
async def test_audio_session_repeats_are_gone(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode),
        store,
        ["oi", "Quero conhecer o C10", "Marina, quero ver fotos", "Uso mais na cidade"],
    )
    intro, more, usage = (t[0].text for t in turns[1:])
    assert "como posso te chamar" not in norm(intro), intro
    assert turns[2][1]["display_name"] == "Marina"
    assert "Separei mais fotos" in more and "duas versões" not in more, more
    assert "mais fotos do C10 ou" not in more, more
    assert "papel do carro" not in usage and "?" in usage, usage


@pytest.mark.parametrize("mode", MODES)
async def test_price_statement_without_question_mark_gets_the_table_price(tmp_path, mode):
    store = PilotStore(str(tmp_path / "p.db"))
    turns = await converse(
        funnel_agent(store, mode), store, ["Quero conhecer o C10 e saber o preço"]
    )
    assert "C10 a partir de R$ 214.990,00" in turns[0][0].text, turns[0][0].text
