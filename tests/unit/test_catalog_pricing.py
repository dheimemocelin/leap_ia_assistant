import pytest

from app.domain.response import AssistantResponse
from app.policy.catalog_pricing import PRICE_SOURCE, starting_price_text
from tests.unit.test_lia_v2 import make_agent


async def test_explicit_model_price_uses_table_without_overwriting_vehicle_context():
    agent = make_agent()
    await agent.turn("price", "B10 BEV")
    answer = await agent.turn("price", "Quanto tá o C10?")
    assert "R$ 214.990,00" in answer.text and "R$ 219.990,00" not in answer.text
    assert "confirmação na loja" in answer.text
    assert "à vista" in answer.text and "consultor" not in answer.text
    assert not answer.handoff_required
    assert agent.sessions["local", "price"]["lead_profile"]["vehicle_id"] == "b10-bev"


async def test_spontaneous_travel_and_chat_preference_preserve_context_without_new_offer():
    agent = make_agent()
    first = await agent.turn("journey", "Quero ver fotos do B10 elétrico")
    assert first.media_ids
    travel = await agent.turn("journey", "Viajo todo fim de semana")
    assert "338 km" not in travel.text
    assert "288 km" in travel.text and travel.source_ids
    assert agent.sessions["local", "journey"]["lead_profile"]["usage"] == "viagens"
    price = await agent.turn("journey", "E quanto custa?")
    assert "R$ 182.990,00" in price.text and "R$ 179.990,00" not in price.text
    preference = await agent.turn("journey", "Prefiro continuar por aqui")
    assert "seguimos por aqui" in preference.text and "B10 elétrico" in preference.text
    answer = await agent.turn("journey", "Quanto tá o C10?")
    assert "R$ 214.990,00" in answer.text and "consultor" not in answer.text
    profile = agent.sessions["local", "journey"]["lead_profile"]
    assert profile["prefers_chat"] and profile["consent"] == "not_requested"


@pytest.mark.parametrize("message", ["Qual o preço do B10 REEV com desconto?", "Quanto tá o B99?"])
async def test_no_price_for_discount_request_or_unknown_model(message):
    answer = await make_agent().turn("unlisted", message)
    assert "R$" not in answer.text
    assert PRICE_SOURCE not in answer.source_ids


async def test_financing_only_gives_the_approved_starting_price():
    answer = await make_agent().turn("finance", "Qual a parcela do B10 em 48x?")
    assert "A simulação de parcelas é feita na loja" in answer.text
    assert "R$ 179.990,00" in answer.text and "48" not in answer.text
    assert not answer.handoff_required


@pytest.mark.parametrize(
    "text",
    [
        starting_price_text("B10").replace("179.990", "179.000"),
        starting_price_text("C10") + " Posso dar desconto.",
        "O B10 custa R$ 179.990,00.",
    ],
)
def test_monetary_exception_rejects_noncanonical_response_even_with_source(text):
    answer = AssistantResponse(text=text, confidence="grounded", source_ids=[PRICE_SOURCE])
    assert "R$" not in answer.text
    assert not answer.source_ids


def test_approved_starting_price_survives_serialization():
    text = starting_price_text("B10", offer=True)
    answer = AssistantResponse(text=text, confidence="grounded", source_ids=[PRICE_SOURCE])
    assert AssistantResponse.model_validate_json(answer.model_dump_json()).text == text


@pytest.mark.parametrize(
    ("message", "expected", "other"),
    [
        ("Quanto custa o B10 elétrico?", "R$ 182.990,00", "R$ 179.990,00"),
        ("Qual o preço do B10 REEV?", "R$ 179.990,00", "R$ 182.990,00"),
        ("Qual o valor do C10 elétrico?", "R$ 214.990,00", "R$ 219.990,00"),
        ("Quanto tá o C10 ultra-híbrido?", "R$ 219.990,00", "R$ 214.990,00"),
    ],
)
async def test_explicit_powertrain_returns_only_its_approved_starting_price(message, expected, other):
    answer = await make_agent().turn("variant-price", message)
    assert expected in answer.text and other not in answer.text
    assert answer.source_ids == [PRICE_SOURCE] and not answer.handoff_required


@pytest.mark.parametrize("question", ["qual o valor dele?", "e o valor dela?", "quanto custa dele?"])
async def test_price_followup_with_pronoun_uses_the_selected_powertrain(question):
    agent = make_agent()
    await agent.turn("contextual-price", "B10 REEV")
    await agent.turn("contextual-price", "poxa que carro legal")
    answer = await agent.turn("contextual-price", question)
    assert "B10 ultra-híbrido a partir de R$ 179.990,00" in answer.text
    assert answer.source_ids == [PRICE_SOURCE]
    assert not answer.handoff_required
